"""Stabilization integrity: request hashes, assignment quarantine link, remnant thresholds, is_demo.

Revision ID: 0012_stabilization_integrity
Revises: 0011_products_bom_assembly
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_stabilization_integrity"
down_revision = "0011_products_bom_assembly"
branch_labels = None
depends_on = None

_REQUEST_HASH_TABLES = (
    "inventory_reservations",
    "material_issues",
    "material_returns",
    "location_transfers",
    "scrap_records",
    "transaction_reversals",
    "stock_ledger",
)


def upgrade() -> None:
    # 1. Nullable SHA-256 request_hash on inventory transaction tables for payload-bound idempotency.
    for tbl in _REQUEST_HASH_TABLES:
        op.add_column(tbl, sa.Column("request_hash", sa.String(64), nullable=True))
        op.create_check_constraint(
            f"ck_{tbl}_request_hash_sha256_len",
            tbl,
            "request_hash IS NULL OR length(request_hash) = 64",
        )

    # 2. Allow QuarantineLot to originate from either a MaterialReturn+Issue OR a ProductAssignment.
    op.alter_column("quarantine_lots", "source_return_id", existing_type=sa.Uuid(), nullable=True)
    op.alter_column("quarantine_lots", "source_issue_id", existing_type=sa.Uuid(), nullable=True)
    op.add_column("quarantine_lots", sa.Column("source_assignment_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_qrn_lot_org_assignment",
        "quarantine_lots",
        "product_assignments",
        ["org_id", "source_assignment_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "ck_quarantine_lots_source_xor",
        "quarantine_lots",
        "(source_return_id IS NOT NULL AND source_issue_id IS NOT NULL"
        " AND source_assignment_id IS NULL)"
        " OR (source_assignment_id IS NOT NULL AND source_return_id IS NULL"
        " AND source_issue_id IS NULL)",
    )
    op.create_index(
        "ix_quarantine_lots_org_assignment",
        "quarantine_lots",
        ["org_id", "source_assignment_id"],
    )

    # 3. Persist remnant classification thresholds on CuttingOperation so execute enforces plan.
    op.add_column(
        "cutting_operations",
        sa.Column("min_remnant_area_mm2", sa.Numeric(18, 4), nullable=True),
    )
    op.add_column(
        "cutting_operations",
        sa.Column("min_remnant_dim_mm", sa.Numeric(14, 4), nullable=True),
    )
    op.create_check_constraint(
        "ck_cutting_operations_min_rem_area_non_neg",
        "cutting_operations",
        "min_remnant_area_mm2 IS NULL OR min_remnant_area_mm2 >= 0",
    )
    op.create_check_constraint(
        "ck_cutting_operations_min_rem_dim_non_neg",
        "cutting_operations",
        "min_remnant_dim_mm IS NULL OR min_remnant_dim_mm >= 0",
    )

    # 4. Add is_demo on non-master operational/traceability tables where joins are ambiguous.
    for tbl in (
        "material_batches",
        "documents",
        "non_conformance_reports",
        "qr_identifiers",
    ):
        op.add_column(
            tbl,
            sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
        op.create_index(f"ix_{tbl}_org_is_demo", tbl, ["org_id", "is_demo"])

    # Backfill is_demo=true strictly when all linked records are demo records.
    op.execute(
        """
        UPDATE material_batches b
        SET is_demo = true
        WHERE EXISTS (
            SELECT 1 FROM material_items i
            WHERE i.org_id = b.org_id AND i.batch_id = b.id
        )
        AND NOT EXISTS (
            SELECT 1 FROM material_items i
            WHERE i.org_id = b.org_id AND i.batch_id = b.id AND i.is_demo = false
        );
        """
    )
    op.execute(
        """
        UPDATE documents d
        SET is_demo = true
        WHERE EXISTS (
            SELECT 1 FROM document_links dl
            LEFT JOIN material_items mi
              ON mi.org_id = dl.org_id AND mi.id = dl.material_item_id
            LEFT JOIN material_batches mb
              ON mb.org_id = dl.org_id AND mb.id = dl.batch_id
            WHERE dl.org_id = d.org_id AND dl.document_id = d.id
              AND (mi.id IS NOT NULL OR mb.id IS NOT NULL)
        )
        AND NOT EXISTS (
            SELECT 1 FROM document_links dl
            LEFT JOIN material_items mi
              ON mi.org_id = dl.org_id AND mi.id = dl.material_item_id
            LEFT JOIN material_batches mb
              ON mb.org_id = dl.org_id AND mb.id = dl.batch_id
            WHERE dl.org_id = d.org_id AND dl.document_id = d.id
              AND (
                (mi.id IS NOT NULL AND mi.is_demo = false)
                OR (mb.id IS NOT NULL AND mb.is_demo = false)
              )
        );
        """
    )
    op.execute(
        """
        UPDATE non_conformance_reports n
        SET is_demo = true
        WHERE (
            (n.material_item_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM material_items mi
                WHERE mi.org_id = n.org_id AND mi.id = n.material_item_id AND mi.is_demo = true
            ))
            OR (n.material_item_id IS NULL AND n.product_instance_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM product_instances pi
                WHERE pi.org_id = n.org_id AND pi.id = n.product_instance_id AND pi.is_demo = true
            ))
            OR (n.material_item_id IS NULL AND n.product_instance_id IS NULL
                AND n.batch_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM material_batches mb
                WHERE mb.org_id = n.org_id AND mb.id = n.batch_id AND mb.is_demo = true
            ))
        );
        """
    )
    op.execute(
        """
        UPDATE qr_identifiers q
        SET is_demo = true
        WHERE (
            (q.material_item_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM material_items mi
                WHERE mi.org_id = q.org_id AND mi.id = q.material_item_id AND mi.is_demo = true
            ))
            OR (q.batch_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM material_batches mb
                WHERE mb.org_id = q.org_id AND mb.id = q.batch_id AND mb.is_demo = true
            ))
            OR (q.product_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM products p
                WHERE p.org_id = q.org_id AND p.id = q.product_id AND p.is_demo = true
            ))
            OR (q.product_instance_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM product_instances pi
                WHERE pi.org_id = q.org_id AND pi.id = q.product_instance_id AND pi.is_demo = true
            ))
            OR (q.assembly_id IS NOT NULL AND EXISTS (
                SELECT 1 FROM assemblies a
                WHERE a.org_id = q.org_id AND a.id = q.assembly_id AND a.is_demo = true
            ))
        );
        """
    )


def downgrade() -> None:
    for tbl in (
        "qr_identifiers",
        "non_conformance_reports",
        "documents",
        "material_batches",
    ):
        op.drop_index(f"ix_{tbl}_org_is_demo", table_name=tbl)
        op.drop_column(tbl, "is_demo")

    op.drop_constraint(
        "ck_cutting_operations_min_rem_dim_non_neg", "cutting_operations", type_="check"
    )
    op.drop_constraint(
        "ck_cutting_operations_min_rem_area_non_neg", "cutting_operations", type_="check"
    )
    op.drop_column("cutting_operations", "min_remnant_dim_mm")
    op.drop_column("cutting_operations", "min_remnant_area_mm2")

    op.drop_index("ix_quarantine_lots_org_assignment", table_name="quarantine_lots")
    op.drop_constraint("ck_quarantine_lots_source_xor", "quarantine_lots", type_="check")
    op.drop_constraint("fk_qrn_lot_org_assignment", "quarantine_lots", type_="foreignkey")
    op.drop_column("quarantine_lots", "source_assignment_id")
    # Note: downgrade assumes no assignment-originated quarantine rows exist.
    op.alter_column("quarantine_lots", "source_issue_id", existing_type=sa.Uuid(), nullable=False)
    op.alter_column("quarantine_lots", "source_return_id", existing_type=sa.Uuid(), nullable=False)

    for tbl in reversed(_REQUEST_HASH_TABLES):
        op.drop_constraint(f"ck_{tbl}_request_hash_sha256_len", tbl, type_="check")
        op.drop_column(tbl, "request_hash")
