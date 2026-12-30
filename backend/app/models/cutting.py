"""Cutting operation, input, and output material transformation models."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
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
    AREA_NUMERIC,
    MEASURE_NUMERIC,
    Base,
    OptimisticLockMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class CuttingOperation(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Represents one physical cutting transformation event.

    Lifecycle: DRAFT -> PLANNED -> APPROVED -> IN_PROGRESS -> COMPLETED (or CANCELLED).
    Planning never consumes inventory; COMPLETED transforms stock atomically.
    """

    __tablename__ = "cutting_operations"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_cutting_operations_org_code"),
        UniqueConstraint("org_id", "id", name="uq_cutting_operations_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["operator_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["completed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "reservation_id"],
            ["inventory_reservations.org_id", "inventory_reservations.id"],
            ondelete="RESTRICT",
            name="fk_cutting_ops_org_reservation",
        ),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "status IN ('DRAFT', 'PLANNED', 'APPROVED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint(
            "cutting_method IN ("
            "'LASER', 'PLASMA', 'OXY_FUEL', 'WATER_JET', 'BAND_SAW', 'SHEARING', 'MANUAL', 'OTHER'"
            ")",
            name="cutting_method_valid",
        ),
        CheckConstraint(
            "layout_status IN ('MANUAL_PLAN', 'GEOMETRY_VALIDATED', 'EXECUTED')",
            name="layout_status_valid",
        ),
        CheckConstraint("kerf_width_mm IS NULL OR kerf_width_mm >= 0", name="kerf_non_negative"),
        CheckConstraint("edge_margin_mm >= 0", name="edge_margin_non_neg"),
        CheckConstraint("part_spacing_mm >= 0", name="part_spacing_non_neg"),
        CheckConstraint("input_area_mm2 IS NULL OR input_area_mm2 > 0", name="input_area_pos"),
        CheckConstraint("input_weight_kg IS NULL OR input_weight_kg > 0", name="input_weight_pos"),
        CheckConstraint(
            "component_output_area_mm2 IS NULL OR component_output_area_mm2 >= 0",
            name="comp_area_non_neg",
        ),
        CheckConstraint(
            "component_output_weight_kg IS NULL OR component_output_weight_kg >= 0",
            name="comp_weight_non_neg",
        ),
        CheckConstraint(
            "remnant_area_mm2 IS NULL OR remnant_area_mm2 >= 0",
            name="remnant_area_non_neg",
        ),
        CheckConstraint(
            "remnant_weight_kg IS NULL OR remnant_weight_kg >= 0",
            name="remnant_weight_non_neg",
        ),
        CheckConstraint("scrap_area_mm2 IS NULL OR scrap_area_mm2 >= 0", name="scrap_area_non_neg"),
        CheckConstraint(
            "scrap_weight_kg IS NULL OR scrap_weight_kg >= 0",
            name="scrap_weight_non_neg",
        ),
        CheckConstraint(
            "process_loss_area_mm2 IS NULL OR process_loss_area_mm2 >= 0",
            name="loss_area_non_neg",
        ),
        CheckConstraint(
            "process_loss_weight_kg IS NULL OR process_loss_weight_kg >= 0",
            name="loss_weight_non_neg",
        ),
        CheckConstraint(
            "completed_at IS NULL OR started_at IS NULL OR completed_at >= started_at",
            name="timestamps_ordered",
        ),
        Index("ix_cutting_operations_org_status", "org_id", "status"),
        Index(
            "uq_cutting_ops_org_idemp",
            "org_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="DRAFT")
    cutting_method: Mapped[str] = mapped_column(String(32), nullable=False)
    kerf_width_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    edge_margin_mm: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0"), server_default="0"
    )
    part_spacing_mm: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0"), server_default="0"
    )
    min_remnant_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    min_remnant_dim_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    layout_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="MANUAL_PLAN", server_default="MANUAL_PLAN"
    )
    layout_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    planned_outputs_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)

    operator_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    production_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )

    # Future integration references (FKs added in Phase 2/3/7).
    machine_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    drawing_revision_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    nesting_layout_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)

    # Physical transformation accounting (area in mm², mass in kg).
    input_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    input_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    component_output_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    component_output_weight_kg: Mapped[Decimal | None] = mapped_column(
        MEASURE_NUMERIC, nullable=True
    )
    remnant_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    remnant_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    scrap_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    scrap_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    process_loss_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    process_loss_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    discrepancy_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    discrepancy_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class CuttingInput(UUIDPrimaryKeyMixin, Base):
    """Links an input physical material item / lot consumed by a cutting operation."""

    __tablename__ = "cutting_inputs"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "cutting_operation_id",
            "material_item_id",
            name="uq_cutting_inputs_op_item",
        ),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "cutting_operation_id"],
            ["cutting_operations.org_id", "cutting_operations.id"],
            ondelete="RESTRICT",
            name="fk_cutting_inputs_org_op",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_cutting_inputs_org_item",
        ),
        CheckConstraint("consumed_qty > 0", name="consumed_qty_positive"),
        CheckConstraint("input_area_mm2 IS NULL OR input_area_mm2 > 0", name="area_positive"),
        CheckConstraint("input_weight_kg IS NULL OR input_weight_kg > 0", name="weight_positive"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    cutting_operation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    consumed_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    input_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    input_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)


class CuttingOutput(UUIDPrimaryKeyMixin, Base):
    """Links an output piece, reusable remnant, scrap, or process loss to a cutting operation.

    MaterialItem reference is nullable only for non-tracked scrap/process loss records.
    """

    __tablename__ = "cutting_outputs"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "cutting_operation_id"],
            ["cutting_operations.org_id", "cutting_operations.id"],
            ondelete="RESTRICT",
            name="fk_cutting_outputs_org_op",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_cutting_outputs_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "storage_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_cutting_outputs_org_loc",
        ),
        CheckConstraint(
            "output_class IN ("
            "'FINISHED_COMPONENT', 'INTERMEDIATE_COMPONENT', "
            "'REUSABLE_REMNANT', 'SCRAP', 'PROCESS_LOSS'"
            ")",
            name="output_class_valid",
        ),
        CheckConstraint(
            "output_class IN ('SCRAP', 'PROCESS_LOSS') OR material_item_id IS NOT NULL",
            name="tracked_output_requires_item",
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("output_area_mm2 IS NULL OR output_area_mm2 >= 0", name="area_non_neg"),
        CheckConstraint(
            "output_weight_kg IS NULL OR output_weight_kg >= 0",
            name="weight_non_neg",
        ),
        Index("ix_cutting_outputs_org_op", "org_id", "cutting_operation_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    cutting_operation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    output_class: Mapped[str] = mapped_column(String(32), nullable=False)
    component_name: Mapped[str | None] = mapped_column(String(160), nullable=True)

    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    output_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    output_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    allocated_cost_inr: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    recoverable_value_inr: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    scrap_classification: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disposal_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    storage_location_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    geometry_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
