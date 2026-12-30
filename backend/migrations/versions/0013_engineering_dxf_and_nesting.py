"""Engineering drawings, immutable DXF revisions, component library & nesting jobs.

Revision ID: 0013_engineering_dxf_and_nesting
Revises: 0012_stabilization_integrity
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_engineering_dxf_and_nesting"
down_revision = "0012_stabilization_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "engineering_drawings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("drawing_number", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("part_number", sa.String(length=120), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("current_revision_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_eng_drawings_org_code"),
        sa.UniqueConstraint("org_id", "drawing_number", name="uq_eng_drawings_org_number"),
        sa.UniqueConstraint("org_id", "id", name="uq_eng_drawings_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_eng_drawings_org_customer",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("btrim(code) <> ''", name="ck_engineering_drawings_code_non_empty"),
        sa.CheckConstraint(
            "btrim(drawing_number) <> ''", name="ck_engineering_drawings_number_non_empty"
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ARCHIVED')", name="ck_engineering_drawings_status_valid"
        ),
    )
    op.create_index("ix_eng_drawings_org_status", "engineering_drawings", ["org_id", "status"])

    op.create_table(
        "drawing_revisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("drawing_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("revision_label", sa.String(length=32), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_checksum", sa.String(length=64), nullable=False),
        sa.Column("dxf_version", sa.String(length=32), nullable=True),
        sa.Column("declared_units", sa.String(length=32), nullable=False, server_default="unitless"),
        sa.Column("effective_units", sa.String(length=32), nullable=False, server_default="mm"),
        sa.Column("unit_scale_to_mm", sa.Numeric(18, 8), nullable=False, server_default="1"),
        sa.Column(
            "conversion_tolerance_mm", sa.Numeric(10, 5), nullable=False, server_default="0.05"
        ),
        sa.Column(
            "layers_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("active_layers_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "entities_summary_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "unsupported_entities_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "geometry_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "validation_report_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("bbox_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("net_area_mm2", sa.Numeric(18, 4), nullable=True),
        sa.Column("hole_area_mm2", sa.Numeric(18, 4), nullable=True),
        sa.Column("cutting_perimeter_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("contour_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pierce_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "is_valid_for_cutting", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("approval_status", sa.String(length=32), nullable=False, server_default="DRAFT"),
        sa.Column("repaired_from_revision_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("uploaded_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "id", name="uq_drawing_revs_org_id_id"),
        sa.UniqueConstraint(
            "org_id", "drawing_id", "revision_number", name="uq_drawing_revs_org_dwg_num"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "drawing_id"],
            ["engineering_drawings.org_id", "engineering_drawings.id"],
            ondelete="RESTRICT",
            name="fk_drawing_revs_org_drawing",
        ),
        sa.ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("revision_number >= 1", name="ck_drawing_revisions_rev_num_positive"),
        sa.CheckConstraint("file_size_bytes >= 0", name="ck_drawing_revisions_file_size_non_neg"),
        sa.CheckConstraint("length(sha256_checksum) = 64", name="ck_drawing_revisions_sha256_len"),
        sa.CheckConstraint(
            "approval_status IN ('DRAFT', 'APPROVED', 'SUPERSEDED', 'REJECTED')",
            name="ck_drawing_revisions_approval_status_valid",
        ),
    )
    op.create_index("ix_drawing_revs_org_drawing", "drawing_revisions", ["org_id", "drawing_id"])

    op.create_table(
        "component_designs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("revision_label", sa.String(length=32), nullable=False, server_default="A"),
        sa.Column("drawing_id", sa.Uuid(), nullable=True),
        sa.Column("drawing_revision_id", sa.Uuid(), nullable=True),
        sa.Column("shape_type", sa.String(length=32), nullable=False, server_default="RECTANGLE"),
        sa.Column(
            "dimensions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("geometry_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("material_grade_id", sa.Uuid(), nullable=True),
        sa.Column("thickness_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("net_area_mm2", sa.Numeric(18, 4), nullable=True),
        sa.Column("hole_area_mm2", sa.Numeric(18, 4), nullable=True),
        sa.Column("cutting_perimeter_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("estimated_weight_kg", sa.Numeric(14, 4), nullable=True),
        sa.Column("tolerance_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_component_designs_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_component_designs_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "drawing_id"],
            ["engineering_drawings.org_id", "engineering_drawings.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_drawing",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "drawing_revision_id"],
            ["drawing_revisions.org_id", "drawing_revisions.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_rev",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_grade",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_customer",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("btrim(code) <> ''", name="ck_component_designs_code_non_empty"),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_component_designs_name_non_empty"),
        sa.CheckConstraint(
            "thickness_mm IS NULL OR thickness_mm > 0",
            name="ck_component_designs_thickness_pos",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'ARCHIVED')", name="ck_component_designs_status_valid"
        ),
    )
    op.create_index("ix_component_designs_org_status", "component_designs", ["org_id", "status"])

    op.create_table(
        "nesting_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("mode", sa.String(length=24), nullable=False, server_default="AUTO"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="COMPLETED"),
        sa.Column(
            "params_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "stock_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "parts_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "candidates_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("selected_candidate_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("best_utilization_pct", sa.Numeric(7, 3), nullable=True),
        sa.Column("sheets_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("execution_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cutting_operation_id", sa.Uuid(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_nesting_jobs_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_nesting_jobs_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "cutting_operation_id"],
            ["cutting_operations.org_id", "cutting_operations.id"],
            ondelete="RESTRICT",
            name="fk_nesting_jobs_org_cut_op",
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "mode IN ('MANUAL', 'ASSISTED', 'AUTO')", name="ck_nesting_jobs_mode_valid"
        ),
        sa.CheckConstraint(
            "status IN ('COMPLETED', 'PARTIAL', 'FAILED')", name="ck_nesting_jobs_status_valid"
        ),
    )
    op.create_index("ix_nesting_jobs_org_status", "nesting_jobs", ["org_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_nesting_jobs_org_status", table_name="nesting_jobs")
    op.drop_table("nesting_jobs")
    op.drop_index("ix_component_designs_org_status", table_name="component_designs")
    op.drop_table("component_designs")
    op.drop_index("ix_drawing_revs_org_drawing", table_name="drawing_revisions")
    op.drop_table("drawing_revisions")
    op.drop_index("ix_eng_drawings_org_status", table_name="engineering_drawings")
    op.drop_table("engineering_drawings")
