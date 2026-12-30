"""Authentication, session, CSRF, password, and organization-switching endpoints."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_auth_context, get_db, get_settings_dep
from app.core.audit import record_audit_event
from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.core.tz import factory_today
from app.db.base import utc_now
from app.models.auth import UserSession
from app.models.organization import Organization
from app.schemas.auth import (
    AcceptInvitationRequest,
    AuthMeResponse,
    ChangePasswordRequest,
    LoginRequest,
    OrgSummaryDTO,
    SessionInfoDTO,
    SwitchOrgRequest,
    UserProfileDTO,
)
from app.services.auth_service import (
    AuthError,
    authenticate_user,
    list_user_organizations,
    revoke_all_user_sessions,
    rotate_session_token,
    validate_password_policy,
)
from app.services.employee_service import accept_employee_invitation

router = APIRouter(prefix="/auth", tags=["authentication"])


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _set_auth_cookies(
    response: Response,
    settings: Settings,
    raw_session_token: str,
    raw_csrf_token: str,
) -> None:
    max_age = settings.session_absolute_timeout_hours * 3600
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_session_token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite=settings.session_cookie_samesite,
        max_age=max_age,
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=raw_csrf_token,
        httponly=False,  # readable by JS for double-submit X-CSRF-Token header
        secure=settings.session_cookie_secure,
        samesite=settings.session_cookie_samesite,
        max_age=max_age,
        path="/",
    )


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")


def _build_me_response(
    db: Session,
    ctx: AuthContext,
) -> AuthMeResponse:
    orgs = list_user_organizations(db, ctx.user.id)
    org_tz_map = (
        dict(
            db.execute(
                select(Organization.id, Organization.timezone).where(
                    Organization.id.in_([o.org_id for o in orgs])
                )
            ).all()
        )
        if orgs
        else {}
    )
    org_dtos = [
        OrgSummaryDTO(
            org_id=o.org_id,
            org_code=o.org_code,
            org_name=o.org_name,
            membership_id=o.membership_id,
            role_codes=o.role_codes,
            permissions=o.permissions,
            is_active=o.is_active,
            timezone=org_tz_map.get(o.org_id, "Asia/Kolkata"),
        )
        for o in orgs
    ]
    active_dto = next(
        (o for o in org_dtos if ctx.active_org_id and o.org_id == ctx.active_org_id),
        None,
    )
    active_tz = active_dto.timezone if active_dto else "Asia/Kolkata"
    return AuthMeResponse(
        user=UserProfileDTO(
            id=ctx.user.id,
            email=ctx.user.email,
            full_name=ctx.user.full_name,
            phone=ctx.user.phone,
            account_status=ctx.user.account_status,
        ),
        active_organization=active_dto,
        available_organizations=org_dtos,
        role_codes=sorted(ctx.role_codes),
        permissions=sorted(ctx.permissions),
        session_id=ctx.session.id,
        factory_today=factory_today(active_tz).isoformat(),
    )


@router.post("/login", response_model=AuthMeResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> AuthMeResponse:
    ip = request.client.host if request.client else None
    ua = request.headers.get("User-Agent")
    user, created, orgs = authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        settings=settings,
        ip_address=ip,
        user_agent=ua,
        request_id=_request_id(request),
    )
    _set_auth_cookies(response, settings, created.raw_session_token, created.raw_csrf_token)

    org_tz_map = (
        dict(
            db.execute(
                select(Organization.id, Organization.timezone).where(
                    Organization.id.in_([o.org_id for o in orgs])
                )
            ).all()
        )
        if orgs
        else {}
    )
    org_dtos = [
        OrgSummaryDTO(
            org_id=o.org_id,
            org_code=o.org_code,
            org_name=o.org_name,
            membership_id=o.membership_id,
            role_codes=o.role_codes,
            permissions=o.permissions,
            is_active=o.is_active,
            timezone=org_tz_map.get(o.org_id, "Asia/Kolkata"),
        )
        for o in orgs
    ]
    active_dto = org_dtos[0] if len(org_dtos) == 1 else None
    active_tz = active_dto.timezone if active_dto else "Asia/Kolkata"
    return AuthMeResponse(
        user=UserProfileDTO(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            phone=user.phone,
            account_status=user.account_status,
        ),
        active_organization=active_dto,
        available_organizations=org_dtos,
        role_codes=active_dto.role_codes if active_dto else [],
        permissions=active_dto.permissions if active_dto else [],
        session_id=created.session.id,
        factory_today=factory_today(active_tz).isoformat(),
    )


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> dict[str, str]:
    ctx.session.revoked_at = utc_now()
    ctx.session.revocation_reason = "LOGOUT"
    record_audit_event(
        db,
        action="LOGOUT",
        entity_type="user_session",
        org_id=ctx.active_org_id,
        actor_user_id=ctx.user.id,
        entity_id=ctx.session.id,
        request_id=_request_id(request),
    )
    db.commit()
    _clear_auth_cookies(response, settings)
    return {"status": "logged_out"}


@router.post("/logout-all")
def logout_all(
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> dict[str, int | str]:
    revoked = revoke_all_user_sessions(db, user_id=ctx.user.id, reason="LOGOUT_ALL")
    record_audit_event(
        db,
        action="LOGOUT_ALL_SESSIONS",
        entity_type="user",
        org_id=ctx.active_org_id,
        actor_user_id=ctx.user.id,
        entity_id=ctx.user.id,
        request_id=_request_id(request),
        after_state={"revoked_count": revoked},
    )
    db.commit()
    _clear_auth_cookies(response, settings)
    return {"status": "logged_out", "revoked_sessions": revoked}


@router.get("/me", response_model=AuthMeResponse)
def get_me(
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AuthMeResponse:
    return _build_me_response(db, ctx)


@router.get("/organizations", response_model=list[OrgSummaryDTO])
def get_my_organizations(
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[OrgSummaryDTO]:
    return [
        OrgSummaryDTO(
            org_id=o.org_id,
            org_code=o.org_code,
            org_name=o.org_name,
            membership_id=o.membership_id,
            role_codes=o.role_codes,
            permissions=o.permissions,
            is_active=o.is_active,
        )
        for o in list_user_organizations(db, ctx.user.id)
    ]


@router.post("/switch-organization", response_model=AuthMeResponse)
def switch_organization(
    payload: SwitchOrgRequest,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> AuthMeResponse:
    allowed = list_user_organizations(db, ctx.user.id)
    target = next((o for o in allowed if o.org_id == payload.org_id), None)
    if target is None:
        record_audit_event(
            db,
            action="UNAUTHORIZED_ORG_SWITCH",
            entity_type="organization",
            org_id=ctx.active_org_id,
            actor_user_id=ctx.user.id,
            entity_id=payload.org_id,
            request_id=_request_id(request),
        )
        db.commit()
        raise AuthError(403, "ORGANIZATION_FORBIDDEN", "You do not have access to that factory.")

    prev_org_id = ctx.session.active_org_id
    ctx.session.active_org_id = target.org_id
    # Rotate session & CSRF tokens upon organization context change.
    raw_session, raw_csrf = rotate_session_token(db, ctx.session, settings)
    record_audit_event(
        db,
        action="ORGANIZATION_SWITCHED",
        entity_type="organization",
        org_id=target.org_id,
        actor_user_id=ctx.user.id,
        entity_id=target.org_id,
        request_id=_request_id(request),
        before_state={"org_id": str(prev_org_id) if prev_org_id else None},
        after_state={"org_id": str(target.org_id)},
    )
    db.commit()
    _set_auth_cookies(response, settings, raw_session, raw_csrf)

    org_tz_map = (
        dict(
            db.execute(
                select(Organization.id, Organization.timezone).where(
                    Organization.id.in_([o.org_id for o in allowed])
                )
            ).all()
        )
        if allowed
        else {}
    )
    org_dtos = [
        OrgSummaryDTO(
            org_id=o.org_id,
            org_code=o.org_code,
            org_name=o.org_name,
            membership_id=o.membership_id,
            role_codes=o.role_codes,
            permissions=o.permissions,
            is_active=o.is_active,
            timezone=org_tz_map.get(o.org_id, "Asia/Kolkata"),
        )
        for o in allowed
    ]
    active_dto = next(o for o in org_dtos if o.org_id == target.org_id)
    return AuthMeResponse(
        user=UserProfileDTO(
            id=ctx.user.id,
            email=ctx.user.email,
            full_name=ctx.user.full_name,
            phone=ctx.user.phone,
            account_status=ctx.user.account_status,
        ),
        active_organization=active_dto,
        available_organizations=org_dtos,
        role_codes=active_dto.role_codes,
        permissions=active_dto.permissions,
        session_id=ctx.session.id,
        factory_today=factory_today(active_dto.timezone).isoformat(),
    )


@router.get("/sessions", response_model=list[SessionInfoDTO])
def list_sessions(
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[SessionInfoDTO]:
    now = utc_now()
    rows = db.scalars(
        select(UserSession)
        .where(
            UserSession.user_id == ctx.user.id,
            UserSession.revoked_at.is_(None),
            UserSession.absolute_expires_at > now,
            UserSession.idle_expires_at > now,
        )
        .order_by(UserSession.last_seen_at.desc())
    ).all()
    return [
        SessionInfoDTO(
            id=s.id,
            active_org_id=s.active_org_id,
            created_at=s.created_at.isoformat(),
            last_seen_at=s.last_seen_at.isoformat(),
            idle_expires_at=s.idle_expires_at.isoformat(),
            absolute_expires_at=s.absolute_expires_at.isoformat(),
            user_agent=s.user_agent,
            ip_address=s.ip_address,
            is_current=s.id == ctx.session.id,
        )
        for s in rows
    ]


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> dict[str, str]:
    target = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id,
            UserSession.user_id == ctx.user.id,
        )
    )
    if target is None:
        raise AuthError(404, "SESSION_NOT_FOUND", "Session not found.")
    if target.revoked_at is None:
        target.revoked_at = utc_now()
        target.revocation_reason = "USER_REVOKED"
        record_audit_event(
            db,
            action="SESSION_REVOKED",
            entity_type="user_session",
            org_id=ctx.active_org_id,
            actor_user_id=ctx.user.id,
            entity_id=target.id,
            request_id=_request_id(request),
        )
        db.commit()
    if target.id == ctx.session.id:
        _clear_auth_cookies(response, settings)
    return {"status": "revoked"}


_auth_rate_hits: dict[str, deque[float]] = defaultdict(deque)


def _enforce_rate_limit(key: str, *, limit: int = 10, window_s: float = 300.0) -> None:
    now = time.monotonic()
    if len(_auth_rate_hits) > 4096:
        stale = [k for k, v in _auth_rate_hits.items() if not v or now - v[-1] > window_s]
        for k in stale:
            _auth_rate_hits.pop(k, None)
    dq = _auth_rate_hits[key]
    while dq and now - dq[0] > window_s:
        dq.popleft()
    if len(dq) >= limit:
        raise AuthError(429, "RATE_LIMITED", "Too many attempts. Please try again later.")
    dq.append(now)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> dict[str, int | str]:
    _enforce_rate_limit(f"cp:{ctx.user.id}", limit=10, window_s=300.0)
    if not verify_password(payload.current_password, ctx.user.password_hash):
        raise AuthError(400, "INVALID_CURRENT_PASSWORD", "Current password is incorrect.")
    validate_password_policy(payload.new_password, settings.password_min_length)
    if payload.new_password == payload.current_password:
        raise AuthError(
            422,
            "PASSWORD_UNCHANGED",
            "New password must differ from the current password.",
        )

    ctx.user.password_hash = hash_password(payload.new_password)
    # Invalidate ALL other sessions, rotate current session so user stays signed in safely.
    revoked = revoke_all_user_sessions(
        db,
        user_id=ctx.user.id,
        reason="PASSWORD_CHANGED",
        exclude_session_id=ctx.session.id,
    )
    raw_session, raw_csrf = rotate_session_token(db, ctx.session, settings)
    record_audit_event(
        db,
        action="PASSWORD_CHANGED",
        entity_type="user",
        org_id=ctx.active_org_id,
        actor_user_id=ctx.user.id,
        entity_id=ctx.user.id,
        request_id=_request_id(request),
        after_state={"revoked_other_sessions": revoked},
    )
    db.commit()
    _set_auth_cookies(response, settings, raw_session, raw_csrf)
    return {"status": "password_changed", "revoked_other_sessions": revoked}


@router.post("/accept-invitation")
def accept_invitation(
    payload: AcceptInvitationRequest,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> dict[str, str]:
    """Offline-compatible one-time invitation acceptance endpoint."""
    client_ip = request.client.host if request.client else "unknown"
    _enforce_rate_limit(f"inv:{client_ip}", limit=20, window_s=300.0)
    user, _, org = accept_employee_invitation(
        db,
        raw_token=payload.token,
        password=payload.password,
        settings=settings,
        request_id=_request_id(request),
    )
    return {
        "status": "accepted",
        "email": user.email,
        "organization_code": org.code,
        "organization_name": org.name,
    }
