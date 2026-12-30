"""FastAPI dependencies for server-side session, CSRF, tenant, and RBAC enforcement."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import Settings
from app.core.permissions import permissions_for_role_codes
from app.core.security import hash_token, verify_token_hash
from app.db.base import utc_now
from app.db.session import yield_db_session
from app.models.auth import UserSession
from app.models.enums import AccountStatus
from app.models.organization import (
    Organization,
    OrganizationMembership,
    Role,
    RoleAssignment,
    User,
)
from app.services.auth_service import AuthError

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class AuthContext:
    user: User
    session: UserSession
    organization: Organization | None
    membership: OrganizationMembership | None
    role_codes: frozenset[str]
    permissions: frozenset[str]

    @property
    def active_org_id(self) -> uuid.UUID | None:
        return self.organization.id if self.organization is not None else None


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def get_db(request: Request) -> Generator[Session, None, None]:
    yield from yield_db_session(request.app.state.session_factory)


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def get_auth_context(
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings_dep),  # noqa: B008
) -> AuthContext:
    """Authenticate caller via HttpOnly opaque session cookie and validate CSRF on mutations."""
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise AuthError(401, "UNAUTHENTICATED", "Authentication is required.")

    token_digest = hash_token(raw_token)
    session = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest))
    if session is None or session.revoked_at is not None:
        raise AuthError(401, "SESSION_INVALID", "Your session is no longer valid.")

    now = utc_now()
    if session.absolute_expires_at <= now or session.idle_expires_at <= now:
        session.revoked_at = now
        session.revocation_reason = "EXPIRED"
        db.commit()
        raise AuthError(401, "SESSION_EXPIRED", "Your session has expired. Please sign in again.")

    # CSRF check on all authenticated state-changing requests.
    if request.method.upper() not in SAFE_METHODS:
        csrf_header = request.headers.get(settings.csrf_header_name, "")
        csrf_cookie = request.cookies.get(settings.csrf_cookie_name, "")
        if (
            not csrf_header
            or not csrf_cookie
            or csrf_header != csrf_cookie
            or not verify_token_hash(csrf_header, session.csrf_token_hash)
        ):
            raise AuthError(403, "CSRF_INVALID", "Invalid or missing CSRF token.")

    user = db.get(User, session.user_id)
    if user is None or not user.is_active or user.account_status != AccountStatus.ACTIVE.value:
        session.revoked_at = now
        session.revocation_reason = "ACCOUNT_INACTIVE"
        db.commit()
        raise AuthError(401, "ACCOUNT_INACTIVE", "This account is no longer active.")

    # Slide idle timeout within absolute cap.
    session.last_seen_at = now
    session.idle_expires_at = min(
        session.absolute_expires_at,
        now + timedelta(minutes=settings.session_idle_timeout_minutes),
    )

    organization: Organization | None = None
    membership: OrganizationMembership | None = None
    role_codes: frozenset[str] = frozenset()
    permissions: frozenset[str] = frozenset()

    if session.active_org_id is not None:
        org = db.get(Organization, session.active_org_id)
        mem = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.org_id == session.active_org_id,
                OrganizationMembership.user_id == user.id,
            )
        )
        if org is None or not org.is_active or mem is None or not mem.is_active:
            # Clear stale active org so user must pick another valid org (or re-login).
            session.active_org_id = None
            db.commit()
            raise AuthError(
                403,
                "ORGANIZATION_ACCESS_REVOKED",
                "Access to the active organization has been revoked.",
            )
        codes = list(
            db.scalars(
                select(Role.code)
                .join(RoleAssignment, RoleAssignment.role_id == Role.id)
                .where(
                    RoleAssignment.org_id == org.id,
                    RoleAssignment.membership_id == mem.id,
                )
            ).all()
        )
        organization = org
        membership = mem
        role_codes = frozenset(codes)
        permissions = permissions_for_role_codes(codes)

    db.commit()
    return AuthContext(
        user=user,
        session=session,
        organization=organization,
        membership=membership,
        role_codes=role_codes,
        permissions=permissions,
    )


def require_org_context(
    ctx: AuthContext = Depends(get_auth_context),  # noqa: B008
) -> AuthContext:
    """Require an active verified organization membership."""
    if ctx.organization is None or ctx.membership is None:
        raise AuthError(
            403,
            "ORGANIZATION_REQUIRED",
            "Please select an active organization to continue.",
        )
    return ctx


def require_permission(permission: str) -> Callable[..., AuthContext]:
    """Build a reusable FastAPI dependency enforcing least-privilege RBAC (deny by default)."""

    def _dependency(
        request: Request,
        ctx: AuthContext = Depends(require_org_context),  # noqa: B008
        db: Session = Depends(get_db),  # noqa: B008
    ) -> AuthContext:
        if permission not in ctx.permissions:
            record_audit_event(
                db,
                action="ACCESS_DENIED",
                entity_type="permission",
                org_id=ctx.active_org_id,
                actor_user_id=ctx.user.id,
                request_id=_request_id(request),
                after_state={"required_permission": permission, "path": request.url.path},
            )
            db.commit()
            raise AuthError(
                403,
                "FORBIDDEN",
                f"You do not have permission to perform this action ({permission}).",
            )
        return ctx

    return _dependency
