"""Organization, user, role, membership, and role assignment models."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now
from app.models.enums import AccountStatus


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Independent manufacturing factory / tenant organization."""

    __tablename__ = "organizations"
    __table_args__ = (
        UniqueConstraint("code", name="uq_organizations_code"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
        CheckConstraint(
            "gstin IS NULL OR length(btrim(gstin)) = 15",
            name="gstin_length_15",
        ),
    )

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    legal_name: Mapped[str | None] = mapped_column(String(250), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)

    address_line1: Mapped[str | None] = mapped_column(String(250), nullable=True)
    address_line2: Mapped[str | None] = mapped_column(String(250), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="India")

    contact_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)

    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    length_unit: Mapped[str] = mapped_column(String(16), nullable=False, default="mm")
    weight_unit: Mapped[str] = mapped_column(String(16), nullable=False, default="kg")
    area_unit: Mapped[str] = mapped_column(String(16), nullable=False, default="mm2")

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Global user account (authentication flows implemented in Phase 1C)."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint("btrim(email) <> ''", name="email_non_empty"),
        CheckConstraint("btrim(full_name) <> ''", name="full_name_non_empty"),
        CheckConstraint(
            "account_status IN ('ACTIVE', 'INVITED', 'SUSPENDED', 'DEACTIVATED')",
            name="account_status_valid",
        ),
    )

    email: Mapped[str] = mapped_column(String(254), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    account_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AccountStatus.INVITED.value,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """System or organization-scoped RBAC role definition."""

    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("code", name="uq_roles_code"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
    )

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class OrganizationMembership(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Associates a user with an organization."""

    __tablename__ = "organization_memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_org_memberships_org_user"),
        UniqueConstraint("org_id", "id", name="uq_org_memberships_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        Index("ix_org_memberships_user_id", "user_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    employee_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RoleAssignment(UUIDPrimaryKeyMixin, Base):
    """Assigns a role to an organization membership (org-isolated composite FK)."""

    __tablename__ = "role_assignments"
    __table_args__ = (
        UniqueConstraint("membership_id", "role_id", name="uq_role_assignments_member_role"),
        ForeignKeyConstraint(
            ["org_id", "membership_id"],
            ["organization_memberships.org_id", "organization_memberships.id"],
            ondelete="RESTRICT",
            name="fk_role_assignments_org_membership",
        ),
        ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["assigned_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        Index("ix_role_assignments_org_id", "org_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    role_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
