"""Commercial costing/quotations, orders/scheduling/job cards/dispatch & feedback tables.

Revision ID: 0014_commercial_production
Revises: 0013_engineering_dxf_and_nesting
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_commercial_production"
down_revision = "0013_engineering_dxf_and_nesting"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "machine_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("machine_type", sa.String(length=32), nullable=False, server_default="LASER"),
        sa.Column("bed_length_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("bed_width_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("supported_materials_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("min_thickness_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("max_thickness_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("hourly_operating_cost_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("setup_cost_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("cutting_speeds_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("piercing_time_sec", sa.Numeric(10, 3), nullable=False, server_default="0"),
        sa.Column("piercing_cost_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("electricity_cost_per_hr_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("labour_cost_per_hr_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("consumables_cost_per_hr_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("maintenance_cost_per_hr_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("includes_in_hourly_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("capacity_hours_per_day", sa.Numeric(5, 2), nullable=False, server_default="8.00"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="AVAILABLE"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_machine_profiles_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_machine_profiles_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_machine_profiles_org_status", "machine_profiles", ["org_id", "status"])

    op.create_table(
        "material_rates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("material_grade_id", sa.Uuid(), nullable=False),
        sa.Column("thickness_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("pricing_basis", sa.String(length=24), nullable=False, server_default="PER_KG"),
        sa.Column("rate_inr", sa.Numeric(14, 2), nullable=False),
        sa.Column("scrap_recovery_rate_per_kg_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_material_rates_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_material_rates_org_grade",
        ),
    )

    op.create_table(
        "quotations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("parent_quotation_id", sa.Uuid(), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("enquiry_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="DRAFT"),
        sa.Column("validity_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("valid_until", sa.Date(), nullable=True),
        sa.Column("delivery_estimate", sa.String(length=160), nullable=True),
        sa.Column("payment_terms", sa.String(length=200), nullable=True),
        sa.Column("discount_type", sa.String(length=16), nullable=False, server_default="NONE"),
        sa.Column("discount_value", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("tax_name", sa.String(length=64), nullable=True),
        sa.Column("tax_rate_pct", sa.Numeric(6, 3), nullable=False, server_default="0"),
        sa.Column("hsn_sac_code", sa.String(length=32), nullable=True),
        sa.Column("subtotal_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("discount_amount_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("taxable_amount_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("tax_amount_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("grand_total_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("internal_total_cost_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("internal_profit_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("internal_margin_pct", sa.Numeric(8, 3), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("conditions", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", "revision_number", name="uq_quotations_org_code_rev"),
        sa.UniqueConstraint("org_id", "id", name="uq_quotations_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_quotations_org_customer",
        ),
    )
    op.create_index("ix_quotations_org_status", "quotations", ["org_id", "status"])

    op.create_table(
        "quotation_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("component_design_id", sa.Uuid(), nullable=True),
        sa.Column("drawing_revision_id", sa.Uuid(), nullable=True),
        sa.Column("material_grade_id", sa.Uuid(), nullable=True),
        sa.Column("thickness_mm", sa.Numeric(14, 4), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(length=16), nullable=False, server_default="pcs"),
        sa.Column("supply_mode", sa.String(length=24), nullable=False, server_default="FACTORY_INVENTORY"),
        sa.Column("machine_profile_id", sa.Uuid(), nullable=True),
        sa.Column("cost_breakdown_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("unit_internal_cost_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("pricing_mode", sa.String(length=16), nullable=False, server_default="MARGIN"),
        sa.Column("target_pct", sa.Numeric(7, 3), nullable=False, server_default="20"),
        sa.Column("unit_price_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("line_total_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("hsn_sac_code", sa.String(length=32), nullable=True),
        sa.Column("adjustment_reason", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "quotation_id"],
            ["quotations.org_id", "quotations.id"],
            ondelete="CASCADE",
            name="fk_quotation_lines_org_quote",
        ),
    )

    op.create_table(
        "customer_enquiries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("requirements", sa.Text(), nullable=True),
        sa.Column("material_spec", sa.String(length=200), nullable=True),
        sa.Column("required_quantity", sa.Numeric(14, 4), nullable=True),
        sa.Column("required_delivery_date", sa.Date(), nullable=True),
        sa.Column("drawing_id", sa.Uuid(), nullable=True),
        sa.Column("converted_quotation_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="NEW"),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_cust_enq_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_cust_enq_org_customer",
        ),
    )

    op.create_table(
        "sales_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("quotation_id", sa.Uuid(), nullable=True),
        sa.Column("customer_po_ref", sa.String(length=120), nullable=True),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="NORMAL"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="CONFIRMED"),
        sa.Column("delivery_date", sa.Date(), nullable=True),
        sa.Column("payment_terms", sa.String(length=200), nullable=True),
        sa.Column("total_amount_inr", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("progress_pct", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("lines_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_sales_orders_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_sales_orders_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_sales_orders_org_customer",
        ),
    )

    op.create_table(
        "production_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("sales_order_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="NORMAL"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="PLANNED"),
        sa.Column("material_plan_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("estimated_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost_inr", sa.Numeric(14, 2), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_production_orders_org_code"),
        sa.UniqueConstraint("org_id", "id", name="uq_production_orders_org_id_id"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
    )

    op.create_table(
        "job_cards",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("production_order_id", sa.Uuid(), nullable=True),
        sa.Column("sales_order_id", sa.Uuid(), nullable=True),
        sa.Column("machine_profile_id", sa.Uuid(), nullable=True),
        sa.Column("assigned_operator_id", sa.Uuid(), nullable=True),
        sa.Column("material_item_id", sa.Uuid(), nullable=True),
        sa.Column("drawing_revision_id", sa.Uuid(), nullable=True),
        sa.Column("operation_name", sa.String(length=200), nullable=False),
        sa.Column("required_qty", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("completed_qty", sa.Numeric(14, 4), nullable=False, server_default="0"),
        sa.Column("estimated_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("actual_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("scheduled_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scheduled_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="ASSIGNED"),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="NORMAL"),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("quality_notes", sa.Text(), nullable=True),
        sa.Column("issue_report", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_job_cards_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "production_order_id"],
            ["production_orders.org_id", "production_orders.id"],
            ondelete="RESTRICT",
            name="fk_job_cards_org_po",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "machine_profile_id"],
            ["machine_profiles.org_id", "machine_profiles.id"],
            ondelete="RESTRICT",
            name="fk_job_cards_org_machine",
        ),
    )
    op.create_index("ix_job_cards_org_status", "job_cards", ["org_id", "status"])
    op.create_index("ix_job_cards_org_schedule", "job_cards", ["org_id", "machine_profile_id", "scheduled_start"])

    op.create_table(
        "dispatch_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("sales_order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("product_instance_ids_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("vehicle_number", sa.String(length=64), nullable=True),
        sa.Column("transporter_name", sa.String(length=160), nullable=True),
        sa.Column("dispatch_date", sa.Date(), nullable=True),
        sa.Column("delivery_challan_ref", sa.String(length=120), nullable=True),
        sa.Column("proof_of_delivery_notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="PREPARING"),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_dispatch_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "sales_order_id"],
            ["sales_orders.org_id", "sales_orders.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_org_so",
        ),
    )

    op.create_table(
        "factory_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("module_ref", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False, server_default="USABILITY"),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="MEDIUM"),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="OPEN"),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("submitted_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_factory_feedback_org_code"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
    )


def downgrade() -> None:
    op.drop_table("factory_feedback")
    op.drop_table("dispatch_records")
    op.drop_index("ix_job_cards_org_schedule", table_name="job_cards")
    op.drop_index("ix_job_cards_org_status", table_name="job_cards")
    op.drop_table("job_cards")
    op.drop_table("production_orders")
    op.drop_table("sales_orders")
    op.drop_table("customer_enquiries")
    op.drop_table("quotation_lines")
    op.drop_index("ix_quotations_org_status", table_name="quotations")
    op.drop_table("quotations")
    op.drop_table("material_rates")
    op.drop_index("ix_machine_profiles_org_status", table_name="machine_profiles")
    op.drop_table("machine_profiles")
