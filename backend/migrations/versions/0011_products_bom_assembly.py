"""Phase 1E.4B — Products, versioned BOMs, assembly work orders & component history.

Revision ID: 0011_products_bom_assembly
Revises: 0010_cutting_operations
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011_products_bom_assembly"
down_revision = "0010_cutting_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Extend products master
    op.add_column("products", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("drawing_number", sa.String(120), nullable=True))
    op.add_column(
        "products",
        sa.Column("engineering_revision", sa.String(32), nullable=False, server_default="A"),
    )
    op.add_column(
        "products",
        sa.Column("unit", sa.String(16), nullable=False, server_default="pcs"),
    )
    op.add_column(
        "products", sa.Column("expected_weight_kg", sa.Numeric(18, 6), nullable=True)
    )
    op.add_column("products", sa.Column("quality_requirements", sa.Text(), nullable=True))
    op.add_column(
        "products",
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "products", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "products",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "products", sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_products_created_by_user",
        "products",
        "users",
        ["created_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        "expected_weight_positive",
        "products",
        "expected_weight_kg IS NULL OR expected_weight_kg > 0",
    )
    op.drop_constraint("status_valid", "products", type_="check")
    op.create_check_constraint(
        "status_valid",
        "products",
        "status IN ("
        "'PLANNED', 'IN_FABRICATION', 'ASSEMBLY', 'INSPECTION', "
        "'COMPLETED', 'READY_FOR_DISPATCH', 'ON_HOLD', 'DISPATCHED', 'CANCELLED'"
        ")",
    )

    # 2. Create bom_revisions
    op.create_table(
        "bom_revisions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("revision_label", sa.String(32), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("superseded_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_bom_revisions"),
        sa.UniqueConstraint("org_id", "code", name="uq_bom_revisions_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_bom_revisions_org_id_id"),
        sa.UniqueConstraint(
            "org_id", "product_id", "revision_number", name="uq_bom_org_product_rev"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_bom_rev_org_product",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "superseded_by_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_bom_rev_org_superseded",
        ),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("revision_number >= 1", name="rev_num_positive"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'SUPERSEDED', 'ARCHIVED')",
            name="status_valid",
        ),
        sa.CheckConstraint(
            "superseded_by_id IS NULL OR superseded_by_id <> id",
            name="no_self_supersede",
        ),
    )
    op.create_index("ix_bom_revisions_org_product", "bom_revisions", ["org_id", "product_id"])

    # 3. Create bom_items
    op.create_table(
        "bom_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("bom_revision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("component_name", sa.String(200), nullable=False),
        sa.Column("component_ref", sa.String(120), nullable=True),
        sa.Column("required_qty", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(16), nullable=False),
        sa.Column("material_grade_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("sub_product_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("shape_type", sa.String(32), nullable=True),
        sa.Column("required_length_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("required_width_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("required_thickness_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("required_diameter_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("required_inner_diameter_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("tolerance_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("drawing_ref", sa.String(120), nullable=True),
        sa.Column("required_quality", sa.String(32), nullable=False, server_default="PASSED"),
        sa.Column(
            "certificate_required", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("installation_position", sa.String(160), nullable=True),
        sa.Column("is_optional", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("alt_material_grade_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("schematic_x_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("schematic_y_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("schematic_rot_deg", sa.Numeric(14, 4), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_bom_items"),
        sa.UniqueConstraint("org_id", "id", name="uq_bom_items_org_id_id"),
        sa.UniqueConstraint("org_id", "bom_revision_id", "line_number", name="uq_bom_item_line"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "bom_revision_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_bom_items_org_rev",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_bom_items_org_grade",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "sub_product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_bom_items_org_subproduct",
        ),
        sa.CheckConstraint("line_number >= 1", name="line_num_positive"),
        sa.CheckConstraint("required_qty > 0", name="required_qty_positive"),
        sa.CheckConstraint(
            "required_quality IN ('PENDING', 'PASSED', 'CONDITIONAL')",
            name="required_quality_valid",
        ),
        sa.CheckConstraint(
            "tolerance_mm IS NULL OR tolerance_mm >= 0",
            name="tolerance_non_negative",
        ),
    )
    op.create_index("ix_bom_items_org_rev", "bom_items", ["org_id", "bom_revision_id"])

    # DB-level trigger preventing circular multi-level BOM hierarchies
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_bom_cycle()
        RETURNS trigger AS $$
        DECLARE
            parent_prod uuid;
            found_cycle boolean;
        BEGIN
            IF NEW.sub_product_id IS NULL THEN
                RETURN NEW;
            END IF;
            PERFORM pg_advisory_xact_lock(hashtextextended(NEW.org_id::text, 9011));
            SELECT product_id INTO parent_prod
            FROM bom_revisions
            WHERE id = NEW.bom_revision_id AND org_id = NEW.org_id;

            IF parent_prod IS NULL THEN
                RETURN NEW;
            END IF;
            IF NEW.sub_product_id = parent_prod THEN
                RAISE EXCEPTION 'Circular BOM detected: product cannot reference itself as subassembly';
            END IF;

            WITH RECURSIVE walk(pid, depth, path) AS (
                SELECT bi.sub_product_id, 1, ARRAY[NEW.sub_product_id, bi.sub_product_id]
                FROM bom_items bi
                JOIN bom_revisions br ON br.id = bi.bom_revision_id AND br.org_id = bi.org_id
                WHERE bi.org_id = NEW.org_id
                  AND br.product_id = NEW.sub_product_id
                  AND bi.sub_product_id IS NOT NULL
                UNION ALL
                SELECT bi.sub_product_id, w.depth + 1, w.path || bi.sub_product_id
                FROM bom_items bi
                JOIN bom_revisions br ON br.id = bi.bom_revision_id AND br.org_id = bi.org_id
                JOIN walk w ON br.product_id = w.pid
                WHERE bi.org_id = NEW.org_id
                  AND bi.sub_product_id IS NOT NULL
                  AND w.depth < 32
                  AND NOT (bi.sub_product_id = ANY(w.path))
            )
            SELECT EXISTS(SELECT 1 FROM walk WHERE pid = parent_prod) INTO found_cycle;

            IF found_cycle THEN
                RAISE EXCEPTION 'Circular BOM detected: subassembly chain references parent product';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_bom_prevent_cycle
        BEFORE INSERT OR UPDATE OF bom_revision_id, sub_product_id ON bom_items
        FOR EACH ROW EXECUTE FUNCTION prevent_bom_cycle();
        """
    )

    # 4. Extend assemblies
    op.add_column(
        "assemblies",
        sa.Column("layout_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "assemblies",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    # 5. Create assembly_work_orders
    op.create_table(
        "assembly_work_orders",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("org_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("bom_revision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("assembly_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("customer_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("production_ref", sa.String(120), nullable=True),
        sa.Column("target_quantity", sa.Integer(), nullable=False),
        sa.Column("completed_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="DRAFT"),
        sa.Column("planned_start_date", sa.Date(), nullable=True),
        sa.Column("planned_end_date", sa.Date(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("cancelled_reason", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_assembly_work_orders"),
        sa.UniqueConstraint("org_id", "code", name="uq_assembly_wo_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_assembly_wo_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_product",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "bom_revision_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_bom_rev",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "assembly_id"],
            ["assemblies.org_id", "assemblies.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_assembly",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_customer",
        ),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("target_quantity >= 1", name="target_qty_positive"),
        sa.CheckConstraint("completed_quantity >= 0", name="completed_qty_non_neg"),
        sa.CheckConstraint("completed_quantity <= target_quantity", name="completed_le_target"),
        sa.CheckConstraint("version >= 1", name="version_positive"),
        sa.CheckConstraint(
            "status IN ("
            "'DRAFT', 'PLANNED', 'APPROVED', 'IN_PROGRESS', "
            "'AWAITING_INSPECTION', 'COMPLETED', 'CANCELLED'"
            ")",
            name="status_valid",
        ),
    )
    op.create_index("ix_assembly_wo_org_status", "assembly_work_orders", ["org_id", "status"])
    op.create_index("ix_assembly_wo_org_product", "assembly_work_orders", ["org_id", "product_id"])

    # 6. Extend product_instances
    op.add_column(
        "product_instances", sa.Column("bom_revision_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        "product_instances",
        sa.Column("assembly_work_order_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "product_instances",
        sa.Column("quality_disposition", sa.String(32), nullable=False, server_default="PENDING"),
    )
    op.add_column("product_instances", sa.Column("assembly_date", sa.Date(), nullable=True))
    op.add_column(
        "product_instances", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "product_instances", sa.Column("completed_by_user_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        "product_instances",
        sa.Column("ready_for_dispatch_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "product_instances",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "product_instances",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.alter_column("product_instances", "version", server_default=None)
    op.create_foreign_key(
        "fk_product_instances_org_bom_rev",
        "product_instances",
        "bom_revisions",
        ["org_id", "bom_revision_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_instances_org_wo",
        "product_instances",
        "assembly_work_orders",
        ["org_id", "assembly_work_order_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_instances_completed_by",
        "product_instances",
        "users",
        ["completed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint("version_positive", "product_instances", "version >= 1")
    op.drop_constraint("status_valid", "product_instances", type_="check")
    op.create_check_constraint(
        "status_valid",
        "product_instances",
        "status IN ("
        "'PLANNED', 'IN_FABRICATION', 'ASSEMBLY', 'INSPECTION', "
        "'COMPLETED', 'READY_FOR_DISPATCH', 'ON_HOLD', 'DISPATCHED', 'CANCELLED'"
        ")",
    )
    op.create_check_constraint(
        "quality_disposition_valid",
        "product_instances",
        "quality_disposition IN ("
        "'PENDING', 'PASSED', 'CONDITIONAL', 'FAILED', 'ON_HOLD', 'REJECTED'"
        ")",
    )

    # 7. Extend product_assignments
    op.add_column(
        "product_assignments", sa.Column("bom_item_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column(
        "product_assignments",
        sa.Column("assembly_work_order_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "product_assignments", sa.Column("installation_ref", sa.String(120), nullable=True)
    )
    op.add_column(
        "product_assignments", sa.Column("unit_cost_snapshot", sa.Numeric(14, 2), nullable=True)
    )
    op.add_column(
        "product_assignments", sa.Column("total_cost_snapshot", sa.Numeric(14, 2), nullable=True)
    )
    op.add_column(
        "product_assignments",
        sa.Column("installed_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "product_assignments",
        sa.Column("removed_by_user_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.add_column(
        "product_assignments", sa.Column("quarantine_lot_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.add_column("product_assignments", sa.Column("removal_reason", sa.Text(), nullable=True))
    op.add_column(
        "product_assignments", sa.Column("idempotency_key", sa.String(128), nullable=True)
    )
    op.add_column(
        "product_assignments",
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_foreign_key(
        "fk_product_asg_org_bom_item",
        "product_assignments",
        "bom_items",
        ["org_id", "bom_item_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_asg_org_wo",
        "product_assignments",
        "assembly_work_orders",
        ["org_id", "assembly_work_order_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_asg_org_quarantine",
        "product_assignments",
        "quarantine_lots",
        ["org_id", "quarantine_lot_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_asg_installed_by",
        "product_assignments",
        "users",
        ["installed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_asg_removed_by",
        "product_assignments",
        "users",
        ["removed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "uq_product_assignments_org_idemp",
        "product_assignments",
        ["org_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    # 8. Extend inspections & NCRs for product_instance_id
    op.add_column(
        "inspections", sa.Column("product_instance_id", sa.Uuid(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_inspections_org_product_instance",
        "inspections",
        "product_instances",
        ["org_id", "product_instance_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )
    op.drop_constraint("exactly_one_target", "inspections", type_="check")
    op.create_check_constraint(
        "exactly_one_target",
        "inspections",
        "num_nonnulls(batch_id, material_item_id, product_instance_id) = 1",
    )

    op.add_column(
        "non_conformance_reports",
        sa.Column("product_instance_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_ncr_org_product_instance",
        "non_conformance_reports",
        "product_instances",
        ["org_id", "product_instance_id"],
        ["org_id", "id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_ncr_org_product_instance", "non_conformance_reports", type_="foreignkey")
    op.drop_column("non_conformance_reports", "product_instance_id")

    op.drop_constraint("exactly_one_target", "inspections", type_="check")
    op.create_check_constraint(
        "exactly_one_target",
        "inspections",
        "num_nonnulls(batch_id, material_item_id) = 1",
    )
    op.drop_constraint("fk_inspections_org_product_instance", "inspections", type_="foreignkey")
    op.drop_column("inspections", "product_instance_id")

    op.drop_index("uq_product_assignments_org_idemp", table_name="product_assignments")
    for fk in (
        "fk_product_asg_removed_by",
        "fk_product_asg_installed_by",
        "fk_product_asg_org_quarantine",
        "fk_product_asg_org_wo",
        "fk_product_asg_org_bom_item",
    ):
        op.drop_constraint(fk, "product_assignments", type_="foreignkey")
    for col in (
        "is_demo",
        "idempotency_key",
        "removal_reason",
        "quarantine_lot_id",
        "removed_by_user_id",
        "installed_by_user_id",
        "total_cost_snapshot",
        "unit_cost_snapshot",
        "installation_ref",
        "assembly_work_order_id",
        "bom_item_id",
    ):
        op.drop_column("product_assignments", col)

    op.drop_constraint("quality_disposition_valid", "product_instances", type_="check")
    op.drop_constraint("status_valid", "product_instances", type_="check")
    op.create_check_constraint(
        "status_valid",
        "product_instances",
        "status IN ("
        "'PLANNED', 'IN_FABRICATION', 'ASSEMBLY', 'INSPECTION', "
        "'COMPLETED', 'ON_HOLD', 'DISPATCHED'"
        ")",
    )
    op.drop_constraint("version_positive", "product_instances", type_="check")
    for fk in (
        "fk_product_instances_completed_by",
        "fk_product_instances_org_wo",
        "fk_product_instances_org_bom_rev",
    ):
        op.drop_constraint(fk, "product_instances", type_="foreignkey")
    for col in (
        "version",
        "is_demo",
        "ready_for_dispatch_at",
        "completed_by_user_id",
        "completed_at",
        "assembly_date",
        "quality_disposition",
        "assembly_work_order_id",
        "bom_revision_id",
    ):
        op.drop_column("product_instances", col)

    op.drop_index("ix_assembly_wo_org_product", table_name="assembly_work_orders")
    op.drop_index("ix_assembly_wo_org_status", table_name="assembly_work_orders")
    op.drop_table("assembly_work_orders")

    op.drop_column("assemblies", "is_demo")
    op.drop_column("assemblies", "layout_json")

    op.execute("DROP TRIGGER IF EXISTS trg_bom_prevent_cycle ON bom_items;")
    op.execute("DROP FUNCTION IF EXISTS prevent_bom_cycle();")
    op.drop_index("ix_bom_items_org_rev", table_name="bom_items")
    op.drop_table("bom_items")

    op.drop_index("ix_bom_revisions_org_product", table_name="bom_revisions")
    op.drop_table("bom_revisions")

    op.drop_constraint("status_valid", "products", type_="check")
    op.create_check_constraint(
        "status_valid",
        "products",
        "status IN ("
        "'PLANNED', 'IN_FABRICATION', 'ASSEMBLY', 'INSPECTION', "
        "'COMPLETED', 'ON_HOLD', 'DISPATCHED'"
        ")",
    )
    op.drop_constraint("expected_weight_positive", "products", type_="check")
    op.drop_constraint("fk_products_created_by_user", "products", type_="foreignkey")
    for col in (
        "created_by_user_id",
        "is_demo",
        "archived_at",
        "is_archived",
        "quality_requirements",
        "expected_weight_kg",
        "unit",
        "engineering_revision",
        "drawing_number",
        "description",
    ):
        op.drop_column("products", col)
