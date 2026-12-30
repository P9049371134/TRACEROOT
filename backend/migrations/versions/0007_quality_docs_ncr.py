"""Phase 1E.1 rejected stock separation, mixed quarantine status, quarantine resolution log,
inspection templates, extended certificates/documents metadata, and NCRs.

Revision ID: 0007_quality_docs_ncr
Revises: 0006_quarantine_and_alerts
Create Date: 2026-12-29 01:22:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_quality_docs_ncr"
down_revision: str | None = "0006_quarantine_and_alerts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Add rejected_qty to material_items & update stock_buckets_conserved
    op.add_column(
        "material_items",
        sa.Column(
            "rejected_qty",
            sa.Numeric(precision=14, scale=4),
            nullable=False,
            server_default="0",
        ),
    )
    op.alter_column("material_items", "rejected_qty", server_default=None)
    op.create_check_constraint("rejected_qty_non_negative", "material_items", "rejected_qty >= 0")
    op.drop_constraint("stock_buckets_conserved", "material_items", type_="check")
    op.create_check_constraint(
        "stock_buckets_conserved",
        "material_items",
        "available_qty + reserved_qty + issued_qty + installed_qty "
        "+ removed_qty + scrapped_qty + consumed_by_cutting_qty "
        "+ quarantined_qty + rejected_qty = original_qty",
    )

    # 2. Add REJECTED bucket to stock_ledger
    op.drop_constraint("source_bucket_valid", "stock_ledger", type_="check")
    op.drop_constraint("destination_bucket_valid", "stock_ledger", type_="check")
    op.create_check_constraint(
        "source_bucket_valid",
        "stock_ledger",
        "source_bucket IN ("
        "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
        "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING', 'QUARANTINED', 'REJECTED'"
        ")",
    )
    op.create_check_constraint(
        "destination_bucket_valid",
        "stock_ledger",
        "destination_bucket IN ("
        "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
        "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING', 'QUARANTINED', 'REJECTED'"
        ")",
    )

    # 3. Add rejected_qty to material_location_balances
    op.add_column(
        "material_location_balances",
        sa.Column(
            "rejected_qty",
            sa.Numeric(precision=14, scale=4),
            nullable=False,
            server_default="0",
        ),
    )
    op.alter_column("material_location_balances", "rejected_qty", server_default=None)
    op.create_check_constraint(
        "rejected_non_negative", "material_location_balances", "rejected_qty >= 0"
    )

    # 4. Allow MIXED status on quarantine_lots & create append-only quarantine_resolutions
    op.drop_constraint("status_valid", "quarantine_lots", type_="check")
    op.create_check_constraint(
        "status_valid",
        "quarantine_lots",
        "status IN ('OPEN', 'PARTIALLY_RESOLVED', 'APPROVED', 'REJECTED', 'MIXED')",
    )
    op.create_table(
        "quarantine_resolutions",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("quarantine_lot_id", sa.Uuid(), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("disposition_action", sa.String(length=40), nullable=True),
        sa.Column("quantity", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False),
        sa.Column("allocated_cost_inr", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("remarks", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("resolved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "allocated_cost_inr IS NULL OR allocated_cost_inr >= 0",
            name=op.f("ck_quarantine_resolutions_cost_non_negative"),
        ),
        sa.CheckConstraint(
            "decision IN ('APPROVE', 'REJECT')",
            name=op.f("ck_quarantine_resolutions_decision_valid"),
        ),
        sa.CheckConstraint(
            "disposition_action IS NULL OR disposition_action IN ("
            "'RETURN_TO_SUPPLIER', 'REWORK_REQUIRED', 'REINSPECTION_REQUIRED', "
            "'APPROVED_FOR_SCRAP', 'REMAIN_ON_HOLD'"
            ")",
            name=op.f("ck_quarantine_resolutions_disposition_action_valid"),
        ),
        sa.CheckConstraint(
            "quantity > 0",
            name=op.f("ck_quarantine_resolutions_quantity_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_quarantine_resolutions_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "quarantine_lot_id"],
            ["quarantine_lots.org_id", "quarantine_lots.id"],
            name="fk_qrn_res_org_lot",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by_user_id"],
            ["users.id"],
            name=op.f("fk_quarantine_resolutions_resolved_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quarantine_resolutions")),
        sa.UniqueConstraint("org_id", "idempotency_key", name="uq_qrn_res_org_idemp"),
    )
    op.create_index(
        "ix_qrn_res_org_lot", "quarantine_resolutions", ["org_id", "quarantine_lot_id"]
    )
    op.execute(
        "CREATE TRIGGER trg_quarantine_resolutions_immutable "
        "BEFORE UPDATE OR DELETE ON quarantine_resolutions "
        "FOR EACH ROW EXECUTE FUNCTION prevent_append_only_mutation();"
    )

    # 5. Create inspection_templates table
    op.create_table(
        "inspection_templates",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("version_num", sa.Integer(), nullable=False),
        sa.Column("material_grade_id", sa.Uuid(), nullable=True),
        sa.Column("inspection_type", sa.String(length=40), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("criteria", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("mandatory_remarks", sa.Boolean(), nullable=False),
        sa.Column("requires_evidence", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "version_num >= 1", name=op.f("ck_inspection_templates_version_num_positive")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_inspection_templates_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            name="fk_ins_tpl_org_grade",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inspection_templates")),
        sa.UniqueConstraint("org_id", "code", "version_num", name="uq_ins_templates_org_code_ver"),
        sa.UniqueConstraint("org_id", "id", name="uq_ins_templates_org_id_id"),
    )
    op.create_index("ix_ins_templates_org_active", "inspection_templates", ["org_id", "is_active"])

    # 6. Extend inspections table
    op.add_column("inspections", sa.Column("quarantine_lot_id", sa.Uuid(), nullable=True))
    op.add_column("inspections", sa.Column("template_id", sa.Uuid(), nullable=True))
    op.add_column("inspections", sa.Column("template_version", sa.Integer(), nullable=True))
    op.add_column("inspections", sa.Column("evaluation_status", sa.String(length=24), nullable=True))
    op.add_column(
        "inspections",
        sa.Column("expected_specs", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "inspections", sa.Column("corrective_action_ref", sa.String(length=120), nullable=True)
    )
    op.create_foreign_key(
        "fk_inspections_org_quarantine",
        "inspections",
        "quarantine_lots",
        ["org_id", "quarantine_lot_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_inspections_org_template",
        "inspections",
        "inspection_templates",
        ["org_id", "template_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint("inspection_type_valid", "inspections", type_="check")
    op.create_check_constraint(
        "inspection_type_valid",
        "inspections",
        "inspection_type IN ("
        "'INCOMING', 'VISUAL', 'DIMENSIONAL', 'MATERIAL_VERIFICATION', "
        "'CERTIFICATE_VERIFICATION', 'RETURN_INSPECTION', 'REINSPECTION', "
        "'FINAL_INSPECTION', 'ULTRASONIC', 'MAGNETIC_PARTICLE', 'DYE_PENETRANT', "
        "'HARDNESS', 'CHEMICAL_PMI', 'OTHER'"
        ")",
    )

    # 7. Extend documents table with certificate metadata & verification workflow
    op.add_column("documents", sa.Column("code", sa.String(length=64), nullable=True))
    op.add_column("documents", sa.Column("issuing_org", sa.String(length=200), nullable=True))
    op.add_column("documents", sa.Column("supplier_id", sa.Uuid(), nullable=True))
    op.add_column("documents", sa.Column("manufacturer", sa.String(length=200), nullable=True))
    op.add_column("documents", sa.Column("heat_number", sa.String(length=120), nullable=True))
    op.add_column("documents", sa.Column("batch_number", sa.String(length=120), nullable=True))
    op.add_column("documents", sa.Column("material_grade_id", sa.Uuid(), nullable=True))
    op.add_column("documents", sa.Column("specification", sa.String(length=160), nullable=True))
    op.add_column("documents", sa.Column("expiry_date", sa.Date(), nullable=True))
    op.add_column("documents", sa.Column("verified_by_user_id", sa.Uuid(), nullable=True))
    op.add_column(
        "documents", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("documents", sa.Column("revocation_reason", sa.Text(), nullable=True))
    op.add_column("documents", sa.Column("superseded_by_id", sa.Uuid(), nullable=True))
    op.add_column(
        "documents",
        sa.Column(
            "is_confidential_financial",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.alter_column("documents", "is_confidential_financial", server_default=None)
    op.add_column(
        "documents",
        sa.Column("test_data", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.create_foreign_key(
        "fk_documents_org_supplier",
        "documents",
        "suppliers",
        ["org_id", "supplier_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_documents_org_grade",
        "documents",
        "material_grades",
        ["org_id", "material_grade_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_documents_verified_by_user_id_users"),
        "documents",
        "users",
        ["verified_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_documents_org_superseded",
        "documents",
        "documents",
        ["org_id", "superseded_by_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_documents_org_checksum", "documents", ["org_id", "checksum_sha256"])
    op.drop_constraint("document_type_valid", "documents", type_="check")
    op.create_check_constraint(
        "document_type_valid",
        "documents",
        "document_type IN ("
        "'MTC', 'SUPPLIER_CERT', 'MANUFACTURER_CERT', 'CHEMICAL_REPORT', "
        "'MECHANICAL_REPORT', 'INSPECTION_REPORT', 'PURCHASE_INVOICE', "
        "'DELIVERY_CHALLAN', 'ENGINEERING_DRAWING', 'DXF_DRAWING', 'OTHER'"
        ")",
    )
    op.drop_constraint("verification_status_valid", "documents", type_="check")
    op.create_check_constraint(
        "verification_status_valid",
        "documents",
        "verification_status IN ("
        "'MISSING', 'UPLOADED', 'AWAITING_VERIFICATION', 'PENDING_VERIFICATION', "
        "'VERIFIED', 'REJECTED', 'EXPIRED', 'SUPERSEDED', 'REVOKED'"
        ")",
    )

    # 8. Create non_conformance_reports table
    op.create_table(
        "non_conformance_reports",
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_item_id", sa.Uuid(), nullable=True),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
        sa.Column("inspection_id", sa.Uuid(), nullable=True),
        sa.Column("problem_category", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("affected_qty", sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column("unit", sa.String(length=16), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("responsible_user_id", sa.Uuid(), nullable=True),
        sa.Column("corrective_action", sa.Text(), nullable=True),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("disposition_decision", sa.String(length=40), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("blocks_production", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("closed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "affected_qty IS NULL OR affected_qty > 0",
            name=op.f("ck_non_conformance_reports_affected_qty_positive"),
        ),
        sa.CheckConstraint(
            "disposition_decision IS NULL OR disposition_decision IN ("
            "'RETURN_TO_SUPPLIER', 'REWORK_REQUIRED', 'REINSPECTION_REQUIRED', "
            "'APPROVED_FOR_SCRAP', 'REMAIN_ON_HOLD'"
            ")",
            name=op.f("ck_non_conformance_reports_disposition_valid"),
        ),
        sa.CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name=op.f("ck_non_conformance_reports_severity_valid"),
        ),
        sa.CheckConstraint(
            "status IN ("
            "'OPEN', 'UNDER_REVIEW', 'CORRECTIVE_ACTION', "
            "'AWAITING_REINSPECTION', 'RESOLVED', 'CLOSED'"
            ")",
            name=op.f("ck_non_conformance_reports_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["closed_by_user_id"],
            ["users.id"],
            name=op.f("fk_non_conformance_reports_closed_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            name="fk_ncr_org_batch",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "inspection_id"],
            ["inspections.org_id", "inspections.id"],
            name="fk_ncr_org_inspection",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            name="fk_ncr_org_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_non_conformance_reports_org_id_organizations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["responsible_user_id"],
            ["users.id"],
            name=op.f("fk_non_conformance_reports_responsible_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_non_conformance_reports")),
        sa.UniqueConstraint("org_id", "code", name="uq_ncr_org_code"),
    )
    op.create_index("ix_ncr_org_item", "non_conformance_reports", ["org_id", "material_item_id"])
    op.create_index("ix_ncr_org_status", "non_conformance_reports", ["org_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_ncr_org_status", table_name="non_conformance_reports")
    op.drop_index("ix_ncr_org_item", table_name="non_conformance_reports")
    op.drop_table("non_conformance_reports")

    op.drop_constraint("verification_status_valid", "documents", type_="check")
    op.create_check_constraint(
        "verification_status_valid",
        "documents",
        "verification_status IN ('MISSING', 'AWAITING_VERIFICATION', 'VERIFIED', 'REJECTED')",
    )
    op.drop_constraint("document_type_valid", "documents", type_="check")
    op.create_check_constraint(
        "document_type_valid",
        "documents",
        "document_type IN ("
        "'MTC', 'SUPPLIER_CERT', 'INSPECTION_REPORT', "
        "'ENGINEERING_DRAWING', 'DXF_DRAWING', 'OTHER'"
        ")",
    )
    op.drop_index("ix_documents_org_checksum", table_name="documents")
    op.drop_constraint("fk_documents_org_superseded", "documents", type_="foreignkey")
    op.drop_constraint(op.f("fk_documents_verified_by_user_id_users"), "documents", type_="foreignkey")
    op.drop_constraint("fk_documents_org_grade", "documents", type_="foreignkey")
    op.drop_constraint("fk_documents_org_supplier", "documents", type_="foreignkey")
    for col in (
        "test_data",
        "is_confidential_financial",
        "superseded_by_id",
        "revocation_reason",
        "verified_at",
        "verified_by_user_id",
        "expiry_date",
        "specification",
        "material_grade_id",
        "batch_number",
        "heat_number",
        "manufacturer",
        "supplier_id",
        "issuing_org",
        "code",
    ):
        op.drop_column("documents", col)

    op.drop_constraint("inspection_type_valid", "inspections", type_="check")
    op.create_check_constraint(
        "inspection_type_valid",
        "inspections",
        "inspection_type IN ("
        "'VISUAL', 'DIMENSIONAL', 'ULTRASONIC', 'MAGNETIC_PARTICLE', "
        "'DYE_PENETRANT', 'HARDNESS', 'CHEMICAL_PMI', 'OTHER'"
        ")",
    )
    op.drop_constraint("fk_inspections_org_template", "inspections", type_="foreignkey")
    op.drop_constraint("fk_inspections_org_quarantine", "inspections", type_="foreignkey")
    for col in (
        "corrective_action_ref",
        "expected_specs",
        "evaluation_status",
        "template_version",
        "template_id",
        "quarantine_lot_id",
    ):
        op.drop_column("inspections", col)

    op.drop_index("ix_ins_templates_org_active", table_name="inspection_templates")
    op.drop_table("inspection_templates")

    op.execute(
        "DROP TRIGGER IF EXISTS trg_quarantine_resolutions_immutable ON quarantine_resolutions;"
    )
    op.drop_index("ix_qrn_res_org_lot", table_name="quarantine_resolutions")
    op.drop_table("quarantine_resolutions")
    op.drop_constraint("status_valid", "quarantine_lots", type_="check")
    op.create_check_constraint(
        "status_valid",
        "quarantine_lots",
        "status IN ('OPEN', 'PARTIALLY_RESOLVED', 'APPROVED', 'REJECTED')",
    )

    op.drop_constraint("rejected_non_negative", "material_location_balances", type_="check")
    op.drop_column("material_location_balances", "rejected_qty")

    op.drop_constraint("destination_bucket_valid", "stock_ledger", type_="check")
    op.drop_constraint("source_bucket_valid", "stock_ledger", type_="check")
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

    op.drop_constraint("stock_buckets_conserved", "material_items", type_="check")
    op.drop_constraint("rejected_qty_non_negative", "material_items", type_="check")
    op.drop_column("material_items", "rejected_qty")
    op.create_check_constraint(
        "stock_buckets_conserved",
        "material_items",
        "available_qty + reserved_qty + issued_qty + installed_qty "
        "+ removed_qty + scrapped_qty + consumed_by_cutting_qty + quarantined_qty "
        "= original_qty",
    )
