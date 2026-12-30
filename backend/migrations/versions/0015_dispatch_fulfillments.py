"""Add dispatch_fulfillments table for strict per-line SO fulfillment traceability."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_dispatch_fulfillments"
down_revision = "0014_commercial_production"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_dispatch_records_org_id_id",
        "dispatch_records",
        ["org_id", "id"],
    )
    op.create_table(
        "dispatch_fulfillments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("dispatch_record_id", sa.Uuid(), nullable=False),
        sa.Column("sales_order_id", sa.Uuid(), nullable=False),
        sa.Column("sales_order_line_index", sa.Integer(), nullable=False),
        sa.Column("product_instance_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("product_spec_snapshot", sa.String(length=300), nullable=False),
        sa.Column("revision_ref", sa.String(length=120), nullable=True),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False, server_default="1"),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "org_id",
            "product_instance_id",
            name="uq_dispatch_fulfill_org_instance",
        ),
        sa.CheckConstraint("sales_order_line_index >= 0", name="ck_dispatch_fulfill_line_nonneg"),
        sa.CheckConstraint("quantity > 0", name="ck_dispatch_fulfill_qty_pos"),
        sa.ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["org_id", "dispatch_record_id"],
            ["dispatch_records.org_id", "dispatch_records.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_dispatch",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "sales_order_id"],
            ["sales_orders.org_id", "sales_orders.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_so",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "product_instance_id"],
            ["product_instances.org_id", "product_instances.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_pi",
        ),
        sa.ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_dispatch_fulfill_org_product",
        ),
    )
    op.create_index(
        "ix_dispatch_fulfill_org_so_line",
        "dispatch_fulfillments",
        ["org_id", "sales_order_id", "sales_order_line_index"],
    )


def downgrade() -> None:
    op.drop_index("ix_dispatch_fulfill_org_so_line", table_name="dispatch_fulfillments")
    op.drop_table("dispatch_fulfillments")
    op.drop_constraint("uq_dispatch_records_org_id_id", "dispatch_records", type_="unique")
