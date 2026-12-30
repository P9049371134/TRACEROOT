"""Supplier and customer master models."""

from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OptimisticLockMixin, TimestampMixin, UUIDPrimaryKeyMixin


class Supplier(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Raw material supplier / vendor scoped to an organization."""

    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_suppliers_org_code"),
        UniqueConstraint("org_id", "id", name="uq_suppliers_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(company_name) <> ''", name="company_name_non_empty"),
        CheckConstraint(
            "gstin IS NULL OR length(btrim(gstin)) = 15",
            name="gstin_length_15",
        ),
        Index("ix_suppliers_org_active", "org_id", "is_active"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(160), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    external_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="India")


class Customer(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Manufacturing customer / client scoped to an organization."""

    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_customers_org_code"),
        UniqueConstraint("org_id", "id", name="uq_customers_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(company_name) <> ''", name="company_name_non_empty"),
        CheckConstraint(
            "gstin IS NULL OR length(btrim(gstin)) = 15",
            name="gstin_length_15",
        ),
        Index("ix_customers_org_active", "org_id", "is_active"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(160), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    state: Mapped[str | None] = mapped_column(String(120), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    external_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    country: Mapped[str] = mapped_column(String(80), nullable=False, default="India")
