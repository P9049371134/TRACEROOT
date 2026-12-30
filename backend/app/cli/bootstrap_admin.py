"""Secure interactive CLI to bootstrap the first organization and Factory Administrator.

Usage:
    python -m app.cli.bootstrap_admin

Prompts interactively with hidden password entry so secrets never hit shell history.
Never sets default passwords or creates accounts automatically.
"""

from __future__ import annotations

import getpass
import sys

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.permissions import ROLE_DEFINITIONS
from app.core.security import hash_password, normalize_email
from app.db.session import build_engine, build_session_factory
from app.models.enums import AccountStatus, RoleCode
from app.models.organization import (
    Organization,
    OrganizationMembership,
    Role,
    RoleAssignment,
    User,
)


def seed_system_roles(db: Session) -> dict[str, Role]:
    """Ensure all 7 system RBAC roles exist idempotently."""
    result: dict[str, Role] = {}
    for code, defn in ROLE_DEFINITIONS.items():
        role = db.scalar(select(Role).where(Role.code == code.value))
        if role is None:
            role = Role(
                code=code.value,
                name=defn.name,
                description=defn.description,
                is_system=True,
            )
            db.add(role)
            db.flush()
        result[code.value] = role
    return result


def bootstrap_first_admin(
    db: Session,
    *,
    factory_name: str,
    factory_code: str,
    admin_full_name: str,
    admin_email: str,
    password: str,
    min_password_length: int = 10,
) -> tuple[Organization, User]:
    """Atomically create the initial organization and Factory Administrator."""
    norm_code = factory_code.strip().upper()
    norm_name = factory_name.strip()
    norm_email = normalize_email(admin_email)
    norm_admin_name = admin_full_name.strip()

    if not norm_name or not norm_code:
        raise ValueError("Factory name and factory code are required.")
    if not norm_admin_name or "@" not in norm_email:
        raise ValueError("Administrator full name and valid email are required.")
    if len(password) < min_password_length:
        raise ValueError(f"Password must be at least {min_password_length} characters long.")

    existing_org = db.scalar(
        select(Organization).where(func.upper(Organization.code) == norm_code)
    )
    if existing_org is not None:
        raise ValueError(f"Organization with code '{norm_code}' already exists.")

    existing_user = db.scalar(select(User).where(func.lower(User.email) == norm_email))
    if existing_user is not None:
        raise ValueError(f"A user with email '{norm_email}' already exists.")

    roles = seed_system_roles(db)
    admin_role = roles[RoleCode.FACTORY_ADMIN.value]

    org = Organization(code=norm_code, name=norm_name, is_active=True)
    user = User(
        email=norm_email,
        full_name=norm_admin_name,
        password_hash=hash_password(password),
        account_status=AccountStatus.ACTIVE.value,
        is_active=True,
    )
    db.add_all([org, user])
    db.flush()

    membership = OrganizationMembership(
        org_id=org.id,
        user_id=user.id,
        job_title="Factory Administrator",
        is_active=True,
    )
    db.add(membership)
    db.flush()

    db.add(
        RoleAssignment(
            org_id=org.id,
            membership_id=membership.id,
            role_id=admin_role.id,
            assigned_by_user_id=user.id,
        )
    )
    record_audit_event(
        db,
        action="BOOTSTRAP_FACTORY_ADMIN",
        entity_type="organization",
        org_id=org.id,
        actor_user_id=user.id,
        entity_id=org.id,
        after_state={"org_code": org.code, "admin_email": user.email},
    )
    db.commit()
    return org, user


def main() -> int:
    settings = get_settings()
    print("=== TRACEROOT 2.0 — First Factory Administrator Bootstrap ===")
    factory_name = input("Factory name: ").strip()
    factory_code = input("Factory code (e.g. PLANT-01): ").strip()
    admin_full_name = input("Administrator full name: ").strip()
    admin_email = input("Administrator email: ").strip()
    password = getpass.getpass(f"Password (min {settings.password_min_length} chars): ")
    confirm = getpass.getpass("Confirm password: ")

    if password != confirm:
        print("Error: Passwords do not match.", file=sys.stderr)
        return 1

    engine = build_engine(settings)
    session_factory = build_session_factory(engine)
    try:
        with session_factory() as db:
            org, user = bootstrap_first_admin(
                db,
                factory_name=factory_name,
                factory_code=factory_code,
                admin_full_name=admin_full_name,
                admin_email=admin_email,
                password=password,
                min_password_length=settings.password_min_length,
            )
            print(f"Created organization: {org.name} ({org.code})")
            print(f"Created Factory Administrator: {user.full_name} <{user.email}>")
            return 0
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
