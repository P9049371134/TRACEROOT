"""Server-side authentication sessions, login rate limiting, and employee invitations."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class UserSession(UUIDPrimaryKeyMixin, Base):
    """Database-backed opaque server session. Only SHA-256 token hashes are stored."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_user_sessions_token_hash"),
        ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["active_org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("length(token_hash) = 64", name="token_hash_sha256_len"),
        CheckConstraint("length(csrf_token_hash) = 64", name="csrf_hash_sha256_len"),
        CheckConstraint("absolute_expires_at >= created_at", name="abs_expiry_after_create"),
        CheckConstraint("idle_expires_at >= created_at", name="idle_expiry_after_create"),
        Index("ix_user_sessions_user_active", "user_id", "revoked_at"),
        Index("ix_user_sessions_active_org", "active_org_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    active_org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    csrf_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    idle_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    absolute_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)

    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)


class LoginAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent login failure tracker (survives restarts and multi-worker deployments).

    Keys are hashed (`email:<sha256>`, `ip:<sha256>`) so raw emails are never stored here.
    """

    __tablename__ = "login_attempts"
    __table_args__ = (
        UniqueConstraint("scope_key", name="uq_login_attempts_scope_key"),
        CheckConstraint("failed_count >= 0", name="failed_count_non_negative"),
    )

    scope_key: Mapped[str] = mapped_column(String(128), nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmployeeInvitation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Offline-compatible one-time invitation for new or existing global user accounts.

    Stores only the SHA-256 hash of the activation token. Existing global accounts
    must explicitly accept the invitation; admins cannot hijack another org's user.
    """

    __tablename__ = "employee_invitations"
    __table_args__ = (
        UniqueConstraint("token_hash", name="uq_employee_invitations_token_hash"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["target_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["invited_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("length(token_hash) = 64", name="token_hash_sha256_len"),
        CheckConstraint("btrim(email) <> ''", name="email_non_empty"),
        CheckConstraint("btrim(full_name) <> ''", name="full_name_non_empty"),
        CheckConstraint(
            "status IN ('PENDING', 'ACCEPTED', 'REVOKED', 'EXPIRED')",
            name="status_valid",
        ),
        Index("ix_employee_invitations_org_status", "org_id", "status"),
        Index("ix_employee_invitations_email_status", "email", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    employee_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    role_ids_json: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)

    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
