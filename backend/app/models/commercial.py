"""Phase 5 Commercial models: Machine profiles/rates, material rates & quotations."""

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


class MachineProfile(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Configurable manufacturing machine, capability and hourly costing profile."""

    __tablename__ = "machine_profiles"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_machine_profiles_org_code"),
        UniqueConstraint("org_id", "id", name="uq_machine_profiles_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
        CheckConstraint(
            "machine_type IN ('LASER', 'PLASMA', 'WATERJET', 'CNC_MILL', 'SHEARING', 'BENDING', 'BAND_SAW', 'MANUAL', 'OTHER')",
            name="machine_type_valid",
        ),
        CheckConstraint(
            "status IN ('AVAILABLE', 'RUNNING', 'IDLE', 'MAINTENANCE', 'BREAKDOWN', 'OFFLINE')",
            name="status_valid",
        ),
        CheckConstraint("hourly_operating_cost_inr >= 0", name="hourly_non_neg"),
        CheckConstraint("setup_cost_inr >= 0", name="setup_non_neg"),
        Index("ix_machine_profiles_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    machine_type: Mapped[str] = mapped_column(String(32), nullable=False, default="LASER")
    bed_length_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    bed_width_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    supported_materials_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    min_thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    max_thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    hourly_operating_cost_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    setup_cost_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    cutting_speeds_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    piercing_time_sec: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), nullable=False, default=Decimal("0")
    )
    piercing_cost_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    electricity_cost_per_hr_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    labour_cost_per_hr_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    consumables_cost_per_hr_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    maintenance_cost_per_hr_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    # Explicit anti-double-counting flags: true means already included inside hourly_operating_cost_inr
    includes_in_hourly_json: Mapped[dict[str, bool]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: {
            "electricity": False,
            "labour": False,
            "consumables": False,
            "maintenance": False,
        },
    )
    capacity_hours_per_day: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("8.00")
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="AVAILABLE", server_default="AVAILABLE"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class MaterialRate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Configurable material pricing and scrap recovery rates per grade & thickness."""

    __tablename__ = "material_rates"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_material_rates_org_code"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_material_rates_org_grade",
        ),
        CheckConstraint(
            "pricing_basis IN ('PER_KG', 'PER_SHEET', 'PER_COMPONENT', 'PER_METER')",
            name="pricing_basis_valid",
        ),
        CheckConstraint("rate_inr >= 0", name="rate_non_neg"),
        CheckConstraint("scrap_recovery_rate_per_kg_inr >= 0", name="scrap_rate_non_neg"),
        Index("ix_material_rates_org_grade", "org_id", "material_grade_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_grade_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    pricing_basis: Mapped[str] = mapped_column(String(24), nullable=False, default="PER_KG")
    rate_inr: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False)
    scrap_recovery_rate_per_kg_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class Quotation(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Commercial quotation with internal cost separation and customer-facing totals."""

    __tablename__ = "quotations"
    __table_args__ = (
        UniqueConstraint("org_id", "code", "revision_number", name="uq_quotations_org_code_rev"),
        UniqueConstraint("org_id", "id", name="uq_quotations_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_quotations_org_customer",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint(
            "status IN ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'SENT', 'ACCEPTED', 'REJECTED', 'EXPIRED', 'CONVERTED')",
            name="status_valid",
        ),
        CheckConstraint("discount_type IN ('NONE', 'PERCENT', 'FIXED')", name="discount_type_valid"),
        Index("ix_quotations_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_quotation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    enquiry_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT")
    validity_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    delivery_estimate: Mapped[str | None] = mapped_column(String(160), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(200), nullable=True)
    discount_type: Mapped[str] = mapped_column(String(16), nullable=False, default="NONE")
    discount_value: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    tax_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tax_rate_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), nullable=False, default=Decimal("0")
    )
    hsn_sac_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subtotal_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    discount_amount_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    taxable_amount_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    tax_amount_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    grand_total_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    internal_total_cost_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    internal_profit_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    internal_margin_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 3), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    conditions: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class QuotationLine(UUIDPrimaryKeyMixin, Base):
    """Line item belonging to a Quotation with internal costing breakdown."""

    __tablename__ = "quotation_lines"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "quotation_id"],
            ["quotations.org_id", "quotations.id"],
            ondelete="CASCADE",
            name="fk_quotation_lines_org_quote",
        ),
        CheckConstraint("quantity > 0", name="qty_positive"),
        CheckConstraint("supply_mode IN ('FACTORY_INVENTORY', 'REMNANT', 'CUSTOMER_SUPPLIED')", name="supply_mode_valid"),
        CheckConstraint("pricing_mode IN ('MARGIN', 'MARKUP', 'MANUAL')", name="pricing_mode_valid"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quotation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    component_design_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    drawing_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    material_grade_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="pcs")
    supply_mode: Mapped[str] = mapped_column(String(24), nullable=False, default="FACTORY_INVENTORY")
    machine_profile_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    cost_breakdown_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    unit_internal_cost_inr: Mapped[Decimal] = mapped_column(
        MONEY_NUMERIC, nullable=False, default=Decimal("0")
    )
    pricing_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="MARGIN")
    target_pct: Mapped[Decimal] = mapped_column(Numeric(7, 3), nullable=False, default=Decimal("20"))
    unit_price_inr: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False, default=Decimal("0"))
    line_total_inr: Mapped[Decimal] = mapped_column(MONEY_NUMERIC, nullable=False, default=Decimal("0"))
    hsn_sac_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    adjustment_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
