"""Phase 1D.2 inventory transactions, location balances, and weight precision.

Revision ID: 0005_inventory_transactions
Revises: 0004_master_data_and_receipt
Create Date: 2026-12-29 00:18:58.711797
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_inventory_transactions"
down_revision: str | None = "0004_master_data_and_receipt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY_NEW_TABLES = ("material_returns", "transaction_reversals")


def upgrade() -> None:
    op.create_table(
        "transaction_reversals",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("restored_cost_inr", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("reversed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "btrim(reason) <> ''", name=op.f("ck_transaction_reversals_reason_non_empty")
        ),
        sa.CheckConstraint(
            "target_type IN ('RESERVATION', 'ISSUE', 'TRANSFER', 'SCRAP')",
            name=op.f("ck_transaction_reversals_target_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_transaction_reversals_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reversed_by_user_id"],
            ["users.id"],
            name=op.f("fk_transaction_reversals_reversed_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transaction_reversals")),
        sa.UniqueConstraint("org_id", "code", name="uq_tx_reversals_org_code"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_tx_reversals_org_idemp"),
        sa.UniqueConstraint(
            "org_id", "target_type", "target_id", name="uq_tx_reversals_target_once"
        ),
    )

    op.create_table(
        "inventory_reservations",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("source_location_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("remaining_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("production_ref", sa.String(length=120), nullable=False),
        sa.Column("reserved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ("
            "'ACTIVE', 'PARTIALLY_FULFILLED', 'FULFILLED', 'RELEASED', 'EXPIRED', 'CANCELLED'"
            ")",
            name=op.f("ck_inventory_reservations_status_valid"),
        ),
        sa.CheckConstraint(
            "quantity > 0", name=op.f("ck_inventory_reservations_quantity_positive")
        ),
        sa.CheckConstraint(
            "remaining_qty <= quantity",
            name=op.f("ck_inventory_reservations_remaining_lte_quantity"),
        ),
        sa.CheckConstraint(
            "remaining_qty >= 0",
            name=op.f("ck_inventory_reservations_remaining_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_inv_res_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_inv_res_org_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_inventory_reservations_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reserved_by_user_id"],
            ["users.id"],
            name=op.f("fk_inventory_reservations_reserved_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_reservations")),
        sa.UniqueConstraint("org_id", "code", name="uq_inv_reservations_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_inv_reservations_org_id_id"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_inv_reservations_org_idemp"),
    )
    op.create_index(
        "ix_inv_res_org_item_status",
        "inventory_reservations",
        ["org_id", "material_item_id", "status"],
        unique=False,
    )

    op.create_table(
        "location_transfers",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("source_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("source_location_id", sa.Uuid(), nullable=False),
        sa.Column("destination_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("destination_location_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("transferred_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('COMPLETED', 'REVERSED')",
            name=op.f("ck_location_transfers_status_valid"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_location_transfers_quantity_positive")),
        sa.CheckConstraint(
            "source_location_id <> destination_location_id",
            name=op.f("ck_location_transfers_distinct_locations"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "destination_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_loc_trf_org_dst_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "destination_warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            name="fk_loc_trf_org_dst_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_loc_trf_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_loc_trf_org_src_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            name="fk_loc_trf_org_src_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_location_transfers_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["transferred_by_user_id"],
            ["users.id"],
            name=op.f("fk_location_transfers_transferred_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_location_transfers")),
        sa.UniqueConstraint("org_id", "code", name="uq_loc_transfers_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_loc_transfers_org_id_id"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_loc_transfers_org_idemp"),
    )

    op.create_table(
        "material_location_balances",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("storage_location_id", sa.Uuid(), nullable=False),
        sa.Column("available_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("reserved_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "available_qty >= 0",
            name=op.f("ck_material_location_balances_available_non_negative"),
        ),
        sa.CheckConstraint(
            "reserved_qty >= 0",
            name=op.f("ck_material_location_balances_reserved_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_mat_loc_bal_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "storage_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_mat_loc_bal_org_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            name="fk_mat_loc_bal_org_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_material_location_balances_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_location_balances")),
        sa.UniqueConstraint(
            "org_id",
            "material_item_id",
            "storage_location_id",
            name="uq_mat_loc_bal_item_loc",
        ),
    )
    op.create_index(
        "ix_mat_loc_bal_org_item",
        "material_location_balances",
        ["org_id", "material_item_id"],
        unique=False,
    )

    op.create_table(
        "scrap_records",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("source_location_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("weight_kg", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("reason_code", sa.String(length=40), nullable=False),
        sa.Column("remarks", sa.Text(), nullable=False),
        sa.Column("allocated_cost_inr", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("scrapped_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("scrapped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "reason_code IN ('PHYSICAL_DAMAGE', 'CORROSION', 'QUALITY_REJECTION', "
            "'MANUFACTURING_DEFECT', 'WRONG_DIMENSIONS', 'OTHER')",
            name=op.f("ck_scrap_records_reason_code_valid"),
        ),
        sa.CheckConstraint(
            "allocated_cost_inr IS NULL OR allocated_cost_inr >= 0",
            name=op.f("ck_scrap_records_cost_non_negative"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_scrap_records_quantity_positive")),
        sa.CheckConstraint(
            "weight_kg IS NULL OR weight_kg > 0",
            name=op.f("ck_scrap_records_weight_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_scrap_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_scrap_org_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_scrap_records_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["scrapped_by_user_id"],
            ["users.id"],
            name=op.f("fk_scrap_records_scrapped_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scrap_records")),
        sa.UniqueConstraint("org_id", "code", name="uq_scrap_records_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_scrap_records_org_id_id"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_scrap_records_org_idemp"),
    )

    op.create_table(
        "material_issues",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("reservation_id", sa.Uuid(), nullable=True),
        sa.Column("source_location_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("returned_qty", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("production_ref", sa.String(length=120), nullable=False),
        sa.Column("department", sa.String(length=120), nullable=True),
        sa.Column("recipient_name", sa.String(length=160), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("issued_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "status IN ('OPEN', 'PARTIALLY_RETURNED', 'RETURNED', 'REVERSED')",
            name=op.f("ck_material_issues_status_valid"),
        ),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_material_issues_quantity_positive")),
        sa.CheckConstraint(
            "returned_qty <= quantity",
            name=op.f("ck_material_issues_returned_lte_quantity"),
        ),
        sa.CheckConstraint(
            "returned_qty >= 0",
            name=op.f("ck_material_issues_returned_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["issued_by_user_id"],
            ["users.id"],
            name=op.f("fk_material_issues_issued_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_mat_issues_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "reservation_id"],
            ["inventory_reservations.org_id", "inventory_reservations.id"],
            name="fk_mat_issues_org_res",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_mat_issues_org_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_material_issues_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_issues")),
        sa.UniqueConstraint("org_id", "code", name="uq_mat_issues_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_mat_issues_org_id_id"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_mat_issues_org_idemp"),
    )
    op.create_index(
        "ix_mat_issues_org_item",
        "material_issues",
        ["org_id", "material_item_id"],
        unique=False,
    )

    op.create_table(
        "material_returns",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("condition", sa.String(length=64), nullable=False),
        sa.Column("destination_warehouse_id", sa.Uuid(), nullable=False),
        sa.Column("destination_location_id", sa.Uuid(), nullable=False),
        sa.Column("requires_inspection", sa.Boolean(), nullable=False),
        sa.Column("returned_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_material_returns_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["org_id", "destination_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            name="fk_mat_returns_org_loc",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "destination_warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            name="fk_mat_returns_org_wh",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "issue_id"],
            ["material_issues.org_id", "material_issues.id"],
            name="fk_mat_returns_org_issue",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_mat_returns_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_material_returns_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["returned_by_user_id"],
            ["users.id"],
            name=op.f("fk_material_returns_returned_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_returns")),
        sa.UniqueConstraint("org_id", "code", name="uq_mat_returns_org_code"),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_mat_returns_org_idemp"),
    )

    # Upgrade weight precision from Numeric(14, 4) to Numeric(18, 6).
    op.alter_column(
        "goods_receipts",
        "total_estimated_weight_kg",
        existing_type=sa.NUMERIC(precision=14, scale=4),
        type_=sa.Numeric(precision=18, scale=6),
        existing_nullable=True,
    )
    op.alter_column(
        "material_items",
        "calculated_weight_kg",
        existing_type=sa.NUMERIC(precision=14, scale=4),
        type_=sa.Numeric(precision=18, scale=6),
        existing_nullable=True,
    )
    op.alter_column(
        "material_items",
        "measured_weight_kg",
        existing_type=sa.NUMERIC(precision=14, scale=4),
        type_=sa.Numeric(precision=18, scale=6),
        existing_nullable=True,
    )

    # Backfill location balances for any existing Phase 1D.1 material items (idempotent).
    op.execute(
        """
        INSERT INTO material_location_balances (
            id, org_id, material_item_id, warehouse_id, storage_location_id,
            available_qty, reserved_qty, unit, created_at, updated_at, version
        )
        SELECT
            gen_random_uuid(),
            org_id,
            id,
            warehouse_id,
            storage_location_id,
            available_qty,
            reserved_qty,
            unit,
            now(),
            now(),
            1
        FROM material_items
        WHERE warehouse_id IS NOT NULL AND storage_location_id IS NOT NULL
        ON CONFLICT (org_id, material_item_id, storage_location_id) DO NOTHING;
        """
    )

    # Enforce database-level append-only immutability on new historical tables.
    for table_name in APPEND_ONLY_NEW_TABLES:
        op.execute(
            f"CREATE TRIGGER trg_{table_name}_immutable "
            f"BEFORE UPDATE OR DELETE ON {table_name} "
            f"FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();"
        )


def downgrade() -> None:
    for table_name in APPEND_ONLY_NEW_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table_name}_immutable ON {table_name};")

    op.alter_column(
        "material_items",
        "measured_weight_kg",
        existing_type=sa.Numeric(precision=18, scale=6),
        type_=sa.NUMERIC(precision=14, scale=4),
        existing_nullable=True,
    )
    op.alter_column(
        "material_items",
        "calculated_weight_kg",
        existing_type=sa.Numeric(precision=18, scale=6),
        type_=sa.NUMERIC(precision=14, scale=4),
        existing_nullable=True,
    )
    op.alter_column(
        "goods_receipts",
        "total_estimated_weight_kg",
        existing_type=sa.Numeric(precision=18, scale=6),
        type_=sa.NUMERIC(precision=14, scale=4),
        existing_nullable=True,
    )
    op.drop_table("material_returns")
    op.drop_index("ix_mat_issues_org_item", table_name="material_issues")
    op.drop_table("material_issues")
    op.drop_table("scrap_records")
    op.drop_index("ix_mat_loc_bal_org_item", table_name="material_location_balances")
    op.drop_table("material_location_balances")
    op.drop_table("location_transfers")
    op.drop_index("ix_inv_res_org_item_status", table_name="inventory_reservations")
    op.drop_table("inventory_reservations")
    op.drop_table("transaction_reversals")
