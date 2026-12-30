"""Phase 6 & 8 models: Enquiries, Sales Orders, Production Orders, Job Cards, Dispatches & Feedback."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    MEASURE_NUMERIC,
    MONEY_NUMERIC,
    Base,
    OptimisticLockMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class CustomerEnquiry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "customer_enquiries"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_cust_enq_org_code"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_cust_enq_org_customer",
        ),
        CheckConstraint(
            "status IN ('NEW', 'IN_REVIEW', 'QUOTED', 'WON', 'LOST', 'CLOSED')",
            name="status_valid",
        ),
        Index("ix_cust_enq_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    material_spec: Mapped[str | None] = mapped_column(String(200), nullable=True)
    required_quantity: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    required_delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    drawing_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    converted_quotation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="NEW")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class SalesOrder(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    __tablename__ = "sales_orders"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_sales_orders_org_code"),
        UniqueConstraint("org_id", "id", name="uq_sales_orders_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_sales_orders_org_customer",
        ),
        CheckConstraint(
            "status IN ('CONFIRMED', 'IN_PRODUCTION', 'PARTIALLY_DISPATCHED', 'COMPLETED', 'CANCELLED', 'ON_HOLD')",
            name="status_valid",
        ),
        CheckConstraint("priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')", name="priority_valid"),
        Index("ix_sales_orders_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quotation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    customer_po_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="CONFIRMED")
    delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(200), nullable=True)
    total_amount_inr: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False, default=Decimal("0"))
    progress_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0"))
    lines_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class ProductionOrder(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    __tablename__ = "production_orders"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_production_orders_org_code"),
        UniqueConstraint("org_id", "id", name="uq_production_orders_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('PLANNED', 'MATERIAL_ALLOCATED', 'SCHEDULED', 'IN_PROGRESS', 'QC_PENDING', 'COMPLETED', 'ON_HOLD', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint("priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')", name="priority_valid"),
        Index("ix_production_orders_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PLANNED")
    material_plan_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    estimated_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_inr: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class JobCard(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Digital shop-floor job card with server-side state validation & scheduling window."""

    __tablename__ = "job_cards"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_job_cards_org_code"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "production_order_id"],
            ["production_orders.org_id", "production_orders.id"],
            ondelete="RESTRICT",
            name="fk_job_cards_org_po",
        ),
        ForeignKeyConstraint(
            ["org_id", "machine_profile_id"],
            ["machine_profiles.org_id", "machine_profiles.id"],
            ondelete="RESTRICT",
            name="fk_job_cards_org_machine",
        ),
        CheckConstraint(
            "status IN ('ASSIGNED', 'MATERIAL_VERIFIED', 'READY', 'STARTED', 'PAUSED', 'COMPLETED', 'QC_PENDING', 'ACCEPTED', 'REWORK', 'CLOSED')",
            name="status_valid",
        ),
        CheckConstraint("required_qty > 0", name="qty_positive"),
        Index("ix_job_cards_org_status", "org_id", "status"),
        Index("ix_job_cards_org_schedule", "org_id", "machine_profile_id", "scheduled_start"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    production_order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    machine_profile_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    assigned_operator_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    material_item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    drawing_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    operation_name: Mapped[str] = mapped_column(String(200), nullable=False)
    required_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False, default=Decimal("1"))
    completed_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False, default=Decimal("0"))
    estimated_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    actual_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scheduled_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ASSIGNED")
    priority: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    quality_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue_report: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


class DispatchRecord(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Customer dispatch & delivery challan record with live QC/recall gate verification."""

    __tablename__ = "dispatch_records"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_dispatch_org_code"),
        UniqueConstraint("org_id", "id", name="uq_dispatch_records_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "sales_order_id"],
            ["sales_orders.org_id", "sales_orders.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_org_so",
        ),
        CheckConstraint(
            "status IN ('PREPARING', 'DISPATCHED', 'IN_TRANSIT', 'DELIVERED', 'CANCELLED')",
            name="status_valid",
        ),
        Index("ix_dispatch_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    sales_order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_instance_ids_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    vehicle_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transporter_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    dispatch_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivery_challan_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    proof_of_delivery_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PREPARING")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class FactoryFeedback(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Shop-floor and pilot feedback issue tracking."""

    __tablename__ = "factory_feedback"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_factory_feedback_org_code"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="severity_valid",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'IN_PROGRESS', 'RESOLVED', 'CLOSED')",
            name="status_valid",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    module_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="USABILITY")
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="OPEN")
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


class DispatchFulfillment(UUIDPrimaryKeyMixin, Base):
    """Structured fulfillment record linking each dispatched ProductInstance to an exact SO line."""

    __tablename__ = "dispatch_fulfillments"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "product_instance_id", name="uq_dispatch_fulfill_org_instance"
        ),
        CheckConstraint("sales_order_line_index >= 0", name="ck_dispatch_fulfill_line_nonneg"),
        CheckConstraint("quantity > 0", name="ck_dispatch_fulfill_qty_pos"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "dispatch_record_id"],
            ["dispatch_records.org_id", "dispatch_records.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_dispatch",
        ),
        ForeignKeyConstraint(
            ["org_id", "sales_order_id"],
            ["sales_orders.org_id", "sales_orders.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_so",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_instance_id"],
            ["product_instances.org_id", "product_instances.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_pi",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_product",
        ),
        Index(
            "ix_dispatch_fulfill_org_so_line",
            "org_id",
            "sales_order_id",
            "sales_order_line_index",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dispatch_record_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sales_order_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    sales_order_line_index: Mapped[int] = mapped_column(Integer, nullable=False)
    product_instance_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_spec_snapshot: Mapped[str] = mapped_column(String(300), nullable=False)
    revision_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False, default=Decimal("1"))
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
