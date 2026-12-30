"""Database-backed session management, login rate limiting, and auth services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import Settings
from app.core.permissions import permissions_for_role_codes
from app.core.security import (
    generate_opaque_token,
    hash_password,
    hash_scope_key,
    hash_token,
    needs_password_rehash,
    normalize_email,
    verify_password,
)
from app.db.base import utc_now
from app.models.auth import LoginAttempt, UserSession
from app.models.enums import AccountStatus
from app.models.organization import (
    Organization,
    OrganizationMembership,
    Role,
    RoleAssignment,
    User,
)


class AuthError(Exception):
    """Domain authentication/authorization error with HTTP status and safe message."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class OrgAccessSummary:
    org_id: uuid.UUID
    org_code: str
    org_name: str
    membership_id: uuid.UUID
    role_codes: list[str]
    permissions: list[str]
    is_active: bool


@dataclass(frozen=True)
class CreatedSession:
    session: UserSession
    raw_session_token: str
    raw_csrf_token: str


def validate_password_policy(password: str, min_length: int) -> None:
    if len(password) < min_length:
        raise AuthError(
            422,
            "WEAK_PASSWORD",
            f"Password must be at least {min_length} characters long.",
        )
    if password.strip() == "":
        raise AuthError(422, "WEAK_PASSWORD", "Password cannot be blank or whitespace only.")


def _check_rate_limit(
    db: Session, scope_keys: list[str], settings: Settings
) -> None:
    _ = settings
    now = utc_now()
    for key in scope_keys:
        row = db.scalar(select(LoginAttempt).where(LoginAttempt.scope_key == key))
        if row is not None and row.locked_until is not None and row.locked_until > now:
            raise AuthError(
                429,
                "TOO_MANY_ATTEMPTS",
                "Too many failed sign-in attempts. Please wait and try again.",
            )


def _record_login_failure(
    db: Session, scope_keys: list[tuple[str, int]], settings: Settings
) -> None:
    now = utc_now()
    window_delta = timedelta(minutes=settings.login_window_minutes)
    lock_delta = timedelta(minutes=settings.login_lockout_minutes)

    for key, threshold in scope_keys:
        with db.begin_nested():
            try:
                row = db.scalar(
                    select(LoginAttempt).where(LoginAttempt.scope_key == key).with_for_update()
                )
                if row is None:
                    row = LoginAttempt(
                        scope_key=key,
                        failed_count=1,
                        window_started_at=now,
                        locked_until=None,
                    )
                    db.add(row)
                    db.flush()
                else:
                    if row.window_started_at + window_delta < now:
                        row.failed_count = 1
                        row.window_started_at = now
                        row.locked_until = None
                    else:
                        row.failed_count += 1
                    if row.failed_count >= threshold:
                        row.locked_until = now + lock_delta
            except IntegrityError:
                row = db.scalar(
                    select(LoginAttempt).where(LoginAttempt.scope_key == key).with_for_update()
                )
                if row is not None:
                    if row.window_started_at + window_delta < now:
                        row.failed_count = 1
                        row.window_started_at = now
                        row.locked_until = None
                    else:
                        row.failed_count += 1
                    if row.failed_count >= threshold:
                        row.locked_until = now + lock_delta


def _clear_login_failures(db: Session, scope_keys: list[str]) -> None:
    for key in scope_keys:
        row = db.scalar(
            select(LoginAttempt).where(LoginAttempt.scope_key == key).with_for_update()
        )
        if row is not None:
            row.failed_count = 0
            row.locked_until = None


def list_user_organizations(db: Session, user_id: uuid.UUID) -> list[OrgAccessSummary]:
    """Return active organizations and effective permissions for a user."""
    memberships = db.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.org_id)
        .where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.is_active.is_(True),
            Organization.is_active.is_(True),
        )
        .order_by(Organization.name.asc())
    ).all()

    results: list[OrgAccessSummary] = []
    for membership, org in memberships:
        role_codes = list(
            db.scalars(
                select(Role.code)
                .join(RoleAssignment, RoleAssignment.role_id == Role.id)
                .where(
                    RoleAssignment.org_id == org.id,
                    RoleAssignment.membership_id == membership.id,
                )
                .order_by(Role.code.asc())
            ).all()
        )
        perms = sorted(permissions_for_role_codes(role_codes))
        results.append(
            OrgAccessSummary(
                org_id=org.id,
                org_code=org.code,
                org_name=org.name,
                membership_id=membership.id,
                role_codes=role_codes,
                permissions=perms,
                is_active=org.is_active,
            )
        )
    return results


def create_server_session(
    db: Session,
    *,
    user_id: uuid.UUID,
    active_org_id: uuid.UUID | None,
    settings: Settings,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> CreatedSession:
    now = utc_now()
    raw_session = generate_opaque_token(32)
    raw_csrf = generate_opaque_token(24)
    session = UserSession(
        user_id=user_id,
        active_org_id=active_org_id,
        token_hash=hash_token(raw_session),
        csrf_token_hash=hash_token(raw_csrf),
        created_at=now,
        last_seen_at=now,
        idle_expires_at=now + timedelta(minutes=settings.session_idle_timeout_minutes),
        absolute_expires_at=now + timedelta(hours=settings.session_absolute_timeout_hours),
        user_agent=(user_agent or "")[:255] or None,
        ip_address=(ip_address or "")[:64] or None,
    )
    db.add(session)
    db.flush()
    return CreatedSession(
        session=session,
        raw_session_token=raw_session,
        raw_csrf_token=raw_csrf,
    )


def rotate_session_token(
    db: Session,
    session: UserSession,
    settings: Settings,
) -> tuple[str, str]:
    """Rotate opaque session & CSRF tokens (e.g., on org switch / privilege change)."""
    now = utc_now()
    raw_session = generate_opaque_token(32)
    raw_csrf = generate_opaque_token(24)
    session.token_hash = hash_token(raw_session)
    session.csrf_token_hash = hash_token(raw_csrf)
    session.last_seen_at = now
    session.idle_expires_at = min(
        session.absolute_expires_at,
        now + timedelta(minutes=settings.session_idle_timeout_minutes),
    )
    db.flush()
    return raw_session, raw_csrf


def authenticate_user(
    db: Session,
    *,
    email: str,
    password: str,
    settings: Settings,
    ip_address: str | None,
    user_agent: str | None,
    request_id: str | None,
) -> tuple[User, CreatedSession, list[OrgAccessSummary]]:
    """Verify credentials with persistent rate limiting and constant-time password check."""
    norm_email = normalize_email(email)
    email_key = hash_scope_key("email", norm_email)
    scope_limits: list[tuple[str, int]] = [(email_key, settings.login_max_attempts)]
    if ip_address:
        scope_limits.append(
            (
                hash_scope_key("email_ip", f"{norm_email}|{ip_address}"),
                settings.login_max_attempts,
            )
        )
        # Higher ceiling on pure IP avoids locking out an entire factory LAN behind one NAT.
        scope_limits.append((hash_scope_key("ip", ip_address), settings.login_max_attempts * 4))
    scope_keys = [k for k, _ in scope_limits]

    try:
        _check_rate_limit(db, scope_keys, settings)
    except AuthError:
        record_audit_event(
            db,
            action="LOGIN_RATE_LIMITED",
            entity_type="auth",
            request_id=request_id,
            after_state={"email_hash": email_key},
        )
        db.commit()
        raise

    user = db.scalar(select(User).where(func.lower(User.email) == norm_email))
    password_ok = verify_password(password, user.password_hash if user else None)

    if user is None or not password_ok:
        _record_login_failure(db, scope_limits, settings)
        record_audit_event(
            db,
            action="LOGIN_FAILED",
            entity_type="auth",
            actor_user_id=None,
            org_id=None,
            request_id=request_id,
            after_state={"email_hash": email_key},
        )
        db.commit()
        raise AuthError(401, "INVALID_CREDENTIALS", "Invalid email or password.")

    if not user.is_active or user.account_status != AccountStatus.ACTIVE.value:
        record_audit_event(
            db,
            action="LOGIN_DENIED_INACTIVE_ACCOUNT",
            entity_type="user",
            actor_user_id=user.id,
            entity_id=user.id,
            request_id=request_id,
        )
        db.commit()
        raise AuthError(403, "ACCOUNT_INACTIVE", "This account is not active.")

    orgs = list_user_organizations(db, user.id)
    if not orgs:
        record_audit_event(
            db,
            action="LOGIN_DENIED_NO_ACTIVE_ORG",
            entity_type="user",
            actor_user_id=user.id,
            entity_id=user.id,
            request_id=request_id,
        )
        db.commit()
        raise AuthError(
            403,
            "NO_ACTIVE_ORGANIZATION",
            "No active factory membership is available for this account.",
        )

    _clear_login_failures(db, scope_keys)
    if user.password_hash and needs_password_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = utc_now()

    # Auto-select active org only when user belongs to exactly one active factory.
    active_org_id = orgs[0].org_id if len(orgs) == 1 else None
    created = create_server_session(
        db,
        user_id=user.id,
        active_org_id=active_org_id,
        settings=settings,
        user_agent=user_agent,
        ip_address=ip_address,
    )
    record_audit_event(
        db,
        action="LOGIN_SUCCEEDED",
        entity_type="user_session",
        org_id=active_org_id,
        actor_user_id=user.id,
        entity_id=created.session.id,
        request_id=request_id,
        after_state={"org_count": len(orgs)},
    )
    db.commit()
    return user, created, orgs


def revoke_all_user_sessions(
    db: Session,
    *,
    user_id: uuid.UUID,
    reason: str,
    exclude_session_id: uuid.UUID | None = None,
) -> int:
    """Revoke all active sessions for a user (password change, logout-all, deactivation)."""
    now = utc_now()
    stmt = (
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now, revocation_reason=reason)
    )
    if exclude_session_id is not None:
        stmt = stmt.where(UserSession.id != exclude_session_id)
    result = db.execute(stmt)
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


def revoke_org_membership_sessions(
    db: Session,
    *,
    user_id: uuid.UUID,
    org_id: uuid.UUID,
    reason: str,
) -> int:
    """Revoke active sessions scoped to one deactivated organization membership."""
    now = utc_now()
    result = db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user_id,
            UserSession.active_org_id == org_id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now, revocation_reason=reason)
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
