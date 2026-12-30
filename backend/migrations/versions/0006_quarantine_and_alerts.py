"""Phase 1D.3 quarantine lots, stock bucket conservation update, low-stock thresholds,
and optional storage location capacity fields.

Revision ID: 0006_quarantine_and_alerts
Revises: 0005_inventory_transactions
Create Date: 2026-12-29 01:05:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_quarantine_and_alerts"
down_revision: str | None = "0005_inventory_transactions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Add quarantined_qty to material_items & update conservation constraint.
    op.add_column(
        "material_items",
        sa.Column("quarantined_qty", sa.Numeric(precision=14, scale=4), nullable=False, server_default="0"),
    )
    op.alter_column("material_items", "quarantined_qty", server_default=None)
    op.create_check_constraint(
        "quarantined_qty_non_negative",
        "material_items",
        "quarantined_qty >= 0",
    )
    op.drop_constraint("stock_buckets_conserved", "material_items", type_="check")
    op.create_check_constraint(
        "stock_buckets_conserved",
        "material_items",
        "available_qty + reserved_qty + issued_qty + installed_qty "
        "+ removed_qty + scrapped_qty + consumed_by_cutting_qty + quarantined_qty "
        "= original_qty",
    )

    # 2. Add QUARANTINED bucket to stock_ledger check constraints.
    op.drop_constraint("source_bucket_valid", "stock_ledger", type_="check")
    op.drop_constraint("destination_bucket_valid", "stock_ledger", type_="check")
    op.create_check_constraint(
        "source_bucket_valid",
        "stock_ledger",
        "source_bucket IN ("
        "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
        "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING', 'QUARANTINED'"
        ")",
    )
    op.create_check_constraint(
        "destination_bucket_valid",
        "stock_ledger",
        "destination_bucket IN ("
        "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
        "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING', 'QUARANTINED'"
        ")",
    )

    # 3. Add quarantined_qty to material_location_balances.
    op.add_column(
        "material_location_balances",
        sa.Column("quarantined_qty", sa.Numeric(precision=14, scale=4), nullable=False, server_default="0"),
    )
    op.alter_column("material_location_balances", "quarantined_qty", server_default=None)
    op.create_check_constraint(
        "quarantined_non_negative",
        "material_location_balances",
        "quarantined_qty >= 0",
    )

    # 4. Optional configurable capacity on storage_locations.
    op.add_column(
        "storage_locations",
        sa.Column("capacity_qty", sa.Numeric(precision=14, scale=4), nullable=True),
    )
    op.add_column(
        "storage_locations",
        sa.Column("capacity_unit", sa.String(length=16), nullable=True),
    )
    op.create_check_constraint(
        "capacity_qty_positive",
        "storage_locations",
        "capacity_qty IS NULL OR capacity_qty > 0",
    )

    # 5. Create composite unique key on material_returns & create quarantine_lots table.
    op.create_unique_constraint("uq_mat_returns_org_id_id", "material_returns", ["org_id", "id"])
    op.create_table(
        "quarantine_lots",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("source_return_id", sa.Uuid(), nullable=False),
        sa.Column("source_issue_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("storage_location_id", sa.Uuid(), nullable=False),
        sa.Column("original_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("remaining_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("approved_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("rejected_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("allocated_cost_inr", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("condition", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("resolved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("approved_qty >= 0", name=op.f("ck_quarantine_lots_approved_non_negative")),
        sa.CheckConstraint(
            "allocated_cost_inr IS NULL OR allocated_cost_inr >= 0",
            name=op.f("ck_quarantine_lots_cost_non_negative"),
        ),
        sa.CheckConstraint("original_qty > 0", name=op.f("ck_quarantine_lots_original_qty_positive")),
        sa.CheckConstraint(
            "remaining_qty + approved_qty + rejected_qty = original_qty",
            name=op.f("ck_quarantine_lots_qty_conserved"),
        ),
        sa.CheckConstraint("remaining_qty >= 0", name=op.f("ck_quarantine_lots_remaining_non_negative")),
        sa.CheckConstraint(
            "status IN ('OPEN', 'PARTIALLY_RESOLVED', 'APPROVED', 'REJECTED')",
            name=op.f("ck_quarantine_lots_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_quarantine_lots_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_qrn_lot_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_issue_id"],
            ["material_issues.org_id", "material_issues.id"],
            name="fk_qrn_lot_org_issue",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_return_id"],
            ["material_returns.org_id", "material_returns.id"],
            name="fk_qrn_lot_org_return",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "storage_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_qrn_lot_org_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            name="fk_qrn_lot_org_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_user_id"],
            ["users.id"],
            name=op.f("fk_quarantine_lots_resolved_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quarantine_lots")),
        sa.UniqueConstraint("org_id", "code", name="uq_quarantine_lots_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_quarantine_lots_org_id_id"),
    )
    op.create_index("ix_quarantine_lots_org_item", "quarantine_lots", ["org_id", "material_item_id"])
    op.create_index("ix_quarantine_lots_org_status", "quarantine_lots", ["org_id", "status"])

    # 6. Create low_stock_thresholds table.
    op.create_table(
        "low_stock_thresholds",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("material_grade_id", sa.Uuid(), nullable=False),
        sa.Column("shape_type", sa.String(length=32), nullable=True),
        sa.Column("thickness_mm", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("warehouse_id", sa.Uuid(), nullable=True),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("min_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("min_qty > 0", name=op.f("ck_low_stock_thresholds_min_qty_positive")),
        sa.CheckConstraint(
            "thickness_mm IS NULL OR thickness_mm > 0",
            name=op.f("ck_low_stock_thresholds_thickness_positive"),
        ),
        sa.CheckConstraint("btrim(unit) <> ''", name=op.f("ck_low_stock_thresholds_unit_non_empty")),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_low_stock_thresholds_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            name="fk_low_stock_org_grade",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            name="fk_low_stock_org_wh",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_low_stock_thresholds")),
    )
    op.create_index("ix_low_stock_org_grade", "low_stock_thresholds", ["org_id", "material_grade_id"])


def downgrade() -> None:
    op.drop_index("ix_low_stock_org_grade", table_name="low_stock_thresholds")
    op.drop_table("low_stock_thresholds")
    op.drop_index("ix_quarantine_lots_org_status", table_name="quarantine_lots")
    op.drop_index("ix_quarantine_lots_org_item", table_name="quarantine_lots")
    op.drop_table("quarantine_lots")
    op.drop_constraint("uq_mat_returns_org_id_id", "material_returns", type_="unique")

    op.drop_constraint("capacity_qty_positive", "storage_locations", type_="check")
    op.drop_column("storage_locations", "capacity_unit")
    op.drop_column("storage_locations", "capacity_qty")

    op.drop_constraint("quarantined_non_negative", "material_location_balances", type_="check")
    op.drop_column("material_location_balances", "quarantined_qty")

    op.drop_constraint("destination_bucket_valid", "stock_ledger", type_="check")
    op.drop_constraint("source_bucket_valid", "stock_ledger", type_="check")
    op.create_check_constraint(
        "source_bucket_valid",
        "stock_ledger",
        "source_bucket IN ("
        "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
        "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING'"
        ")",
    )
    op.create_check_constraint(
        "destination_bucket_valid",
        "stock_ledger",
        "destination_bucket IN ("
        "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
        "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING'"
        ")",
    )

    op.drop_constraint("stock_buckets_conserved", "material_items", type_="check")
    op.drop_constraint("quarantined_qty_non_negative", "material_items", type_="check")
    op.drop_column("material_items", "quarantined_qty")
    op.create_check_constraint(
        "stock_buckets_conserved",
        "material_items",
        "available_qty + reserved_qty + issued_qty + installed_qty "
        "+ removed_qty + scrapped_qty + consumed_by_cutting_qty = original_qty",
    )
