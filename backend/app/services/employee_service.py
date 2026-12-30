"""Organization-scoped employee management, onboarding, and last-admin protection."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import Settings
from app.core.permissions import ROLE_DEFINITIONS, permissions_for_role_codes
from app.core.security import (
    generate_opaque_token,
    hash_password,
    hash_token,
    normalize_email,
)
from app.db.base import utc_now
from app.models.auth import EmployeeInvitation
from app.models.enums import AccountStatus, RoleCode
from app.models.organization import (
    Organization,
    OrganizationMembership,
    Role,
    RoleAssignment,
    User,
)
from app.services.auth_service import (
    AuthError,
    revoke_org_membership_sessions,
    validate_password_policy,
)


def _lock_organization_for_admin_change(db: Session, org_id: uuid.UUID) -> None:
    """Serialize admin-role and membership mutations per org to prevent race conditions."""
    db.execute(
        select(Organization.id).where(Organization.id == org_id).with_for_update()
    ).scalar_one()


def _count_active_factory_admins(db: Session, org_id: uuid.UUID) -> int:
    count = db.scalar(
        select(func.count(func.distinct(OrganizationMembership.id)))
        .join(RoleAssignment, RoleAssignment.membership_id == OrganizationMembership.id)
        .join(Role, Role.id == RoleAssignment.role_id)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.org_id == org_id,
            OrganizationMembership.is_active.is_(True),
            User.is_active.is_(True),
            User.account_status == AccountStatus.ACTIVE.value,
            Role.code == RoleCode.FACTORY_ADMIN.value,
        )
    )
    return int(count or 0)


def _membership_role_codes(
    db: Session, org_id: uuid.UUID, membership_id: uuid.UUID
) -> list[str]:
    return list(
        db.scalars(
            select(Role.code)
            .join(RoleAssignment, RoleAssignment.role_id == Role.id)
            .where(
                RoleAssignment.org_id == org_id,
                RoleAssignment.membership_id == membership_id,
            )
            .order_by(Role.code.asc())
        ).all()
    )


def get_membership_or_404(
    db: Session, org_id: uuid.UUID, membership_id: uuid.UUID
) -> tuple[OrganizationMembership, User]:
    row = db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.org_id == org_id,
            OrganizationMembership.id == membership_id,
        )
    ).first()
    if row is None:
        raise AuthError(404, "EMPLOYEE_NOT_FOUND", "Employee membership not found.")
    return row[0], row[1]


def list_roles_with_permissions(db: Session) -> list[dict[str, object]]:
    roles = db.scalars(select(Role).order_by(Role.code.asc())).all()
    out: list[dict[str, object]] = []
    for role in roles:
        try:
            perms = sorted(ROLE_DEFINITIONS[RoleCode(role.code)].permissions)
        except (ValueError, KeyError):
            perms = []
        out.append(
            {
                "id": role.id,
                "code": role.code,
                "name": role.name,
                "description": role.description,
                "permissions": perms,
            }
        )
    return out


def create_employee_invitation(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    email: str,
    full_name: str,
    role_codes: list[str],
    employee_code: str | None,
    job_title: str | None,
    notes: str | None,
    settings: Settings,
    request_id: str | None,
) -> tuple[EmployeeInvitation, str, bool]:
    """Create a one-time offline-compatible invitation (never resets another org's account)."""
    norm_email = normalize_email(email)
    if not role_codes:
        raise AuthError(422, "ROLE_REQUIRED", "Assign at least one role.")

    roles = list(db.scalars(select(Role).where(Role.code.in_(role_codes))).all())
    if len(roles) != len(set(role_codes)):
        raise AuthError(422, "INVALID_ROLE", "One or more specified roles do not exist.")

    existing_user = db.scalar(select(User).where(func.lower(User.email) == norm_email))
    if existing_user is not None:
        existing_mem = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.org_id == org_id,
                OrganizationMembership.user_id == existing_user.id,
            )
        )
        if existing_mem is not None:
            raise AuthError(
                409,
                "EMPLOYEE_EXISTS",
                "This user already has a membership in the organization.",
            )

    dup_inv = db.scalar(
        select(EmployeeInvitation.id).where(
            EmployeeInvitation.org_id == org_id,
            func.lower(EmployeeInvitation.email) == norm_email,
            EmployeeInvitation.status == "PENDING",
            EmployeeInvitation.expires_at > utc_now(),
        )
    )
    if dup_inv is not None:
        raise AuthError(
            409,
            "INVITATION_EXISTS",
            "A pending invitation already exists for this email in this organization.",
        )

    raw_token = generate_opaque_token(32)
    inv = EmployeeInvitation(
        org_id=org_id,
        email=norm_email,
        full_name=full_name.strip(),
        target_user_id=existing_user.id if existing_user is not None else None,
        employee_code=employee_code.strip() if employee_code else None,
        job_title=job_title.strip() if job_title else None,
        role_ids_json=[str(r.id) for r in roles],
        token_hash=hash_token(raw_token),
        invited_by_user_id=actor_user_id,
        status="PENDING",
        expires_at=utc_now() + timedelta(hours=settings.invitation_ttl_hours),
        notes=notes.strip() if notes else None,
    )
    db.add(inv)
    db.flush()

    record_audit_event(
        db,
        action="EMPLOYEE_INVITED",
        entity_type="employee_invitation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=inv.id,
        request_id=request_id,
        after_state={
            "email": norm_email,
            "roles": sorted(r.code for r in roles),
        },
    )
    db.commit()
    return inv, raw_token, existing_user is not None


def accept_employee_invitation(
    db: Session,
    *,
    raw_token: str,
    password: str | None,
    settings: Settings,
    request_id: str | None,
) -> tuple[User, OrganizationMembership, Organization]:
    """Accept a one-time invitation.

    - New user: sets Argon2id password and activates account + membership.
    - Existing global user: verifies their EXISTING password (never overwrites/resets it!)
      and adds membership to the inviting organization.
    """
    digest = hash_token(raw_token.strip())
    inv = db.scalar(
        select(EmployeeInvitation)
        .where(EmployeeInvitation.token_hash == digest)
        .with_for_update()
    )
    if inv is None or inv.status != "PENDING":
        raise AuthError(400, "INVITATION_INVALID", "Invitation token is invalid or already used.")

    now = utc_now()
    if inv.expires_at <= now:
        inv.status = "EXPIRED"
        db.commit()
        raise AuthError(400, "INVITATION_EXPIRED", "This invitation has expired.")

    org = db.get(Organization, inv.org_id)
    if org is None or not org.is_active:
        raise AuthError(400, "ORGANIZATION_INACTIVE", "Target organization is not active.")

    existing_user = db.scalar(select(User).where(func.lower(User.email) == inv.email))
    if existing_user is not None:
        if (
            not existing_user.is_active
            or existing_user.account_status != AccountStatus.ACTIVE.value
        ):
            raise AuthError(403, "ACCOUNT_INACTIVE", "Existing account is not active.")
        if not password:
            raise AuthError(
                422,
                "PASSWORD_REQUIRED",
                "Enter your existing account password to accept this organization membership.",
            )
        from app.core.security import verify_password

        if not verify_password(password, existing_user.password_hash):
            raise AuthError(401, "INVALID_CREDENTIALS", "Incorrect account password.")
        user = existing_user
    else:
        if not password:
            raise AuthError(422, "PASSWORD_REQUIRED", "A password is required to activate account.")
        validate_password_policy(password, settings.password_min_length)
        user = User(
            email=inv.email,
            full_name=inv.full_name,
            password_hash=hash_password(password),
            account_status=AccountStatus.ACTIVE.value,
            is_active=True,
        )
        db.add(user)
        db.flush()

    existing_mem = db.scalar(
        select(OrganizationMembership).where(
            OrganizationMembership.org_id == inv.org_id,
            OrganizationMembership.user_id == user.id,
        )
    )
    if existing_mem is not None:
        raise AuthError(409, "EMPLOYEE_EXISTS", "Membership already exists.")

    membership = OrganizationMembership(
        org_id=inv.org_id,
        user_id=user.id,
        employee_code=inv.employee_code,
        job_title=inv.job_title,
        is_active=True,
    )
    db.add(membership)
    db.flush()

    role_uuids = [uuid.UUID(r) for r in inv.role_ids_json]
    for role_id in role_uuids:
        db.add(
            RoleAssignment(
                org_id=inv.org_id,
                membership_id=membership.id,
                role_id=role_id,
                assigned_by_user_id=inv.invited_by_user_id,
            )
        )

    inv.status = "ACCEPTED"
    inv.accepted_at = now
    inv.target_user_id = user.id

    record_audit_event(
        db,
        action="EMPLOYEE_INVITATION_ACCEPTED",
        entity_type="organization_membership",
        org_id=inv.org_id,
        actor_user_id=user.id,
        entity_id=membership.id,
        request_id=request_id,
        after_state={"email": user.email},
    )
    db.commit()
    return user, membership, org


def set_membership_active(
    db: Session,
    *,
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    is_active: bool,
    actor_user_id: uuid.UUID,
    request_id: str | None,
) -> tuple[OrganizationMembership, User]:
    """Activate or deactivate a membership with concurrency-safe last-admin protection."""
    _lock_organization_for_admin_change(db, org_id)
    membership, user = get_membership_or_404(db, org_id, membership_id)

    if membership.is_active == is_active:
        return membership, user

    if not is_active:
        codes = _membership_role_codes(db, org_id, membership.id)
        if RoleCode.FACTORY_ADMIN.value in codes and _count_active_factory_admins(db, org_id) <= 1:
            raise AuthError(
                409,
                "LAST_ADMIN_PROTECTED",
                "Cannot deactivate the last active Factory Administrator.",
            )

    prev = membership.is_active
    membership.is_active = is_active
    if not is_active:
        revoke_org_membership_sessions(
            db,
            user_id=user.id,
            org_id=org_id,
            reason="MEMBERSHIP_DEACTIVATED",
        )

    record_audit_event(
        db,
        action="EMPLOYEE_ACTIVATED" if is_active else "EMPLOYEE_DEACTIVATED",
        entity_type="organization_membership",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=membership.id,
        request_id=request_id,
        before_state={"is_active": prev},
        after_state={"is_active": is_active},
    )
    db.commit()
    return membership, user


def assign_role_to_membership(
    db: Session,
    *,
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    role_code: str,
    actor_user_id: uuid.UUID,
    request_id: str | None,
) -> list[str]:
    _lock_organization_for_admin_change(db, org_id)
    membership, _ = get_membership_or_404(db, org_id, membership_id)
    role = db.scalar(select(Role).where(Role.code == role_code))
    if role is None:
        raise AuthError(404, "ROLE_NOT_FOUND", "Role does not exist.")

    existing = db.scalar(
        select(RoleAssignment).where(
            RoleAssignment.org_id == org_id,
            RoleAssignment.membership_id == membership.id,
            RoleAssignment.role_id == role.id,
        )
    )
    if existing is None:
        db.add(
            RoleAssignment(
                org_id=org_id,
                membership_id=membership.id,
                role_id=role.id,
                assigned_by_user_id=actor_user_id,
            )
        )
        record_audit_event(
            db,
            action="ROLE_ASSIGNED",
            entity_type="role_assignment",
            org_id=org_id,
            actor_user_id=actor_user_id,
            entity_id=membership.id,
            request_id=request_id,
            after_state={"role_code": role.code},
        )
        db.commit()

    return _membership_role_codes(db, org_id, membership.id)


def remove_role_from_membership(
    db: Session,
    *,
    org_id: uuid.UUID,
    membership_id: uuid.UUID,
    role_code: str,
    actor_user_id: uuid.UUID,
    request_id: str | None,
) -> list[str]:
    _lock_organization_for_admin_change(db, org_id)
    membership, user = get_membership_or_404(db, org_id, membership_id)
    role = db.scalar(select(Role).where(Role.code == role_code))
    if role is None:
        raise AuthError(404, "ROLE_NOT_FOUND", "Role does not exist.")

    assignment = db.scalar(
        select(RoleAssignment).where(
            RoleAssignment.org_id == org_id,
            RoleAssignment.membership_id == membership.id,
            RoleAssignment.role_id == role.id,
        )
    )
    if assignment is None:
        return _membership_role_codes(db, org_id, membership.id)

    if (
        role.code == RoleCode.FACTORY_ADMIN.value
        and membership.is_active
        and _count_active_factory_admins(db, org_id) <= 1
    ):
        raise AuthError(
            409,
            "LAST_ADMIN_PROTECTED",
            "Cannot remove the last active Factory Administrator role.",
        )

    db.delete(assignment)
    revoke_org_membership_sessions(
        db,
        user_id=user.id,
        org_id=org_id,
        reason="ROLE_CHANGED",
    )
    record_audit_event(
        db,
        action="ROLE_REMOVED",
        entity_type="role_assignment",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=membership.id,
        request_id=request_id,
        before_state={"role_code": role.code},
    )
    db.commit()
    return _membership_role_codes(db, org_id, membership.id)


def serialize_employee_summary(
    db: Session, org_id: uuid.UUID, membership: OrganizationMembership, user: User
) -> dict[str, object]:
    codes = _membership_role_codes(db, org_id, membership.id)
    return {
        "membership_id": membership.id,
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "employee_code": membership.employee_code,
        "job_title": membership.job_title,
        "account_status": user.account_status,
        "membership_active": membership.is_active,
        "role_codes": codes,
        "permissions": sorted(permissions_for_role_codes(codes)),
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": membership.created_at.isoformat(),
    }
