"""Secure interactive CLI for administrator-assisted offline password recovery.

Usage:
    docker compose exec backend python -m app.cli.reset_password

Prompts for email and hidden new password, updates Argon2id hash, revokes ALL
active sessions for that user, and writes a redacted audit log event.
"""

from __future__ import annotations

import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.security import hash_password, normalize_email
from app.db.session import build_engine, build_session_factory
from app.models.organization import User
from app.services.auth_service import revoke_all_user_sessions


def reset_user_password(
    db: Session,
    *,
    email: str,
    new_password: str,
    min_password_length: int = 10,
) -> tuple[User, int]:
    norm_email = normalize_email(email)
    if len(new_password) < min_password_length:
        raise ValueError(f"Password must be at least {min_password_length} characters long.")
    if not new_password.strip():
        raise ValueError("Password cannot be blank.")

    user = db.scalar(select(User).where(func.lower(User.email) == norm_email))
    if user is None:
        raise ValueError(f"No user account found for '{norm_email}'.")

    user.password_hash = hash_password(new_password)
    revoked = revoke_all_user_sessions(
        db,
        user_id=user.id,
        reason="PASSWORD_RESET_BY_CLI",
    )
    record_audit_event(
        db,
        action="PASSWORD_RESET_BY_CLI",
        entity_type="user",
        org_id=None,
        actor_user_id=None,
        entity_id=user.id,
        after_state={"email": user.email, "revoked_sessions": revoked},
    )
    db.commit()
    return user, revoked


def main() -> int:
    settings = get_settings()
    print("=== TRACEROOT 2.0 — Administrator-Assisted Password Recovery ===")
    email = input("Account email: ").strip()
    new_password = getpass.getpass(f"New password (min {settings.password_min_length} chars): ")
    confirm = getpass.getpass("Confirm new password: ")
    if new_password != confirm:
        print("Error: Passwords do not match.", file=sys.stderr)
        return 1

    engine = build_engine(settings)
    sf = build_session_factory(engine)
    try:
        with sf() as db:
            user, revoked = reset_user_password(
                db,
                email=email,
                new_password=new_password,
                min_password_length=settings.password_min_length,
            )
            print(f"Password updated for {user.email}. Revoked {revoked} active session(s).")
            return 0
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
