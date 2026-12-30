"""Phase 1E.4A manual cutting operations, planning, validation, remnants & cost allocation.

Revision ID: 0010_cutting_operations
Revises: 0009_qr_labels_and_verification
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_cutting_operations"
down_revision: str | None = "0009_qr_labels_and_verification"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Expand status & cutting_method CHECK constraints on cutting_operations
    op.drop_constraint("status_valid", "cutting_operations", type_="check")
    op.create_check_constraint(
        "status_valid",
        "cutting_operations",
        "status IN ('DRAFT', 'PLANNED', 'APPROVED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')",
    )
    op.drop_constraint("cutting_method_valid", "cutting_operations", type_="check")
    op.create_check_constraint(
        "cutting_method_valid",
        "cutting_operations",
        "cutting_method IN ("
        "'LASER', 'PLASMA', 'OXY_FUEL', 'WATER_JET', 'BAND_SAW', 'SHEARING', 'MANUAL', 'OTHER'"
        ")",
    )

    op.add_column("cutting_operations", sa.Column("title", sa.String(200), nullable=True))
    op.add_column(
        "cutting_operations",
        sa.Column("edge_margin_mm", sa.Numeric(14, 4), nullable=False, server_default="0"),
    )
    op.add_column(
        "cutting_operations",
        sa.Column("part_spacing_mm", sa.Numeric(14, 4), nullable=False, server_default="0"),
    )
    op.add_column(
        "cutting_operations",
        sa.Column("layout_status", sa.String(32), nullable=False, server_default="MANUAL_PLAN"),
    )
    op.add_column(
        "cutting_operations", sa.Column("layout_json", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "cutting_operations", sa.Column("planned_outputs_json", postgresql.JSONB(), nullable=True)
    )
    op.add_column(
        "cutting_operations",
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "cutting_operations",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "cutting_operations",
        sa.Column("completed_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "cutting_operations",
        sa.Column("reservation_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column("cutting_operations", sa.Column("production_ref", sa.String(120), nullable=True))
    op.add_column("cutting_operations", sa.Column("idempotency_key", sa.String(128), nullable=True))
    op.add_column(
        "cutting_operations",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "cutting_operations", sa.Column("discrepancy_area_mm2", sa.Numeric(18, 4), nullable=True)
    )
    op.add_column(
        "cutting_operations", sa.Column("discrepancy_weight_kg", sa.Numeric(14, 4), nullable=True)
    )
    op.add_column("cutting_operations", sa.Column("cancelled_reason", sa.Text(), nullable=True))

    op.create_foreign_key(
        "fk_cutting_operations_approved_by_user_id_users",
        "cutting_operations",
        "users",
        ["approved_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_cutting_operations_completed_by_user_id_users",
        "cutting_operations",
        "users",
        ["completed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_cutting_ops_org_reservation",
        "cutting_operations",
        "inventory_reservations",
        ["org_id", "reservation_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "layout_status_valid",
        "cutting_operations",
        "layout_status IN ('MANUAL_PLAN', 'GEOMETRY_VALIDATED', 'EXECUTED')",
    )
    op.create_check_constraint(
        "edge_margin_non_neg", "cutting_operations", "edge_margin_mm >= 0"
    )
    op.create_check_constraint(
        "part_spacing_non_neg", "cutting_operations", "part_spacing_mm >= 0"
    )
    op.create_index(
        "uq_cutting_ops_org_idemp",
        "cutting_operations",
        ["org_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # Extend cutting_outputs
    op.add_column("cutting_outputs", sa.Column("component_name", sa.String(160), nullable=True))
    op.add_column(
        "cutting_outputs", sa.Column("allocated_cost_inr", sa.Numeric(14, 2), nullable=True)
    )
    op.add_column(
        "cutting_outputs", sa.Column("recoverable_value_inr", sa.Numeric(14, 2), nullable=True)
    )
    op.add_column(
        "cutting_outputs", sa.Column("scrap_classification", sa.String(64), nullable=True)
    )
    op.add_column("cutting_outputs", sa.Column("disposal_status", sa.String(32), nullable=True))
    op.add_column(
        "cutting_outputs", sa.Column("storage_location_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column("cutting_outputs", sa.Column("geometry_json", postgresql.JSONB(), nullable=True))
    op.create_foreign_key(
        "fk_cutting_outputs_org_loc",
        "cutting_outputs",
        "storage_locations",
        ["org_id", "storage_location_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_cutting_outputs_org_loc", "cutting_outputs", type_="foreignkey")
    for col in (
        "geometry_json",
        "storage_location_id",
        "disposal_status",
        "scrap_classification",
        "recoverable_value_inr",
        "allocated_cost_inr",
        "component_name",
    ):
        op.drop_column("cutting_outputs", col)

    op.drop_index("uq_cutting_ops_org_idemp", table_name="cutting_operations")
    op.drop_constraint("part_spacing_non_neg", "cutting_operations", type_="check")
    op.drop_constraint("edge_margin_non_neg", "cutting_operations", type_="check")
    op.drop_constraint("layout_status_valid", "cutting_operations", type_="check")
    op.drop_constraint("fk_cutting_ops_org_reservation", "cutting_operations", type_="foreignkey")
    op.drop_constraint(
        "fk_cutting_operations_completed_by_user_id_users", "cutting_operations", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_cutting_operations_approved_by_user_id_users", "cutting_operations", type_="foreignkey"
    )
    for col in (
        "cancelled_reason",
        "discrepancy_weight_kg",
        "discrepancy_area_mm2",
        "is_demo",
        "idempotency_key",
        "production_ref",
        "reservation_id",
        "completed_by_user_id",
        "approved_at",
        "approved_by_user_id",
        "planned_outputs_json",
        "layout_json",
        "layout_status",
        "part_spacing_mm",
        "edge_margin_mm",
        "title",
    ):
        op.drop_column("cutting_operations", col)

    op.drop_constraint("cutting_method_valid", "cutting_operations", type_="check")
    op.create_check_constraint(
        "cutting_method_valid",
        "cutting_operations",
        "cutting_method IN ('LASER', 'PLASMA', 'OXY_FUEL', 'WATER_JET', 'BAND_SAW', 'SHEARING', 'OTHER')",
    )
    op.drop_constraint("status_valid", "cutting_operations", type_="check")
    op.create_check_constraint(
        "status_valid",
        "cutting_operations",
        "status IN ('PLANNED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')",
    )
