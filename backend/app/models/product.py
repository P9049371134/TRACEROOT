"""Products, versioned BOMs, assembly work orders, instances & component assignments."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    MEASURE_NUMERIC,
    MONEY_NUMERIC,
    WEIGHT_NUMERIC,
    Base,
    OptimisticLockMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    utc_now,
)
from app.models.enums import AssignmentStatus, ProductStatus


class Product(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Manufactured product or equipment definition."""

    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_products_org_code"),
        UniqueConstraint("org_id", "id", name="uq_products_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_products_org_customer",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "expected_weight_kg IS NULL OR expected_weight_kg > 0",
            name="expected_weight_positive",
        ),
        CheckConstraint(
            "status IN ("
            "'PLANNED', 'IN_FABRICATION', 'ASSEMBLY', 'INSPECTION', "
            "'COMPLETED', 'READY_FOR_DISPATCH', 'ON_HOLD', 'DISPATCHED', 'CANCELLED'"
            ")",
            name="status_valid",
        ),
        Index("ix_products_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_type: Mapped[str] = mapped_column(String(120), nullable=False)
    work_order_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    drawing_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    engineering_revision: Mapped[str] = mapped_column(
        String(32), nullable=False, default="A", server_default="A"
    )
    unit: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pcs", server_default="pcs"
    )
    expected_weight_kg: Mapped[Decimal | None] = mapped_column(WEIGHT_NUMERIC, nullable=True)
    quality_requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ProductStatus.PLANNED.value
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class BomRevision(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Versioned Bill of Materials for a Product.

    Approved revisions are immutable; engineering changes create a new revision.
    """

    __tablename__ = "bom_revisions"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_bom_revisions_org_code"),
        UniqueConstraint("org_id", "id", name="uq_bom_revisions_org_id_id"),
        UniqueConstraint(
            "org_id", "product_id", "revision_number", name="uq_bom_org_product_rev"
        ),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_bom_rev_org_product",
        ),
        ForeignKeyConstraint(
            ["org_id", "superseded_by_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_bom_rev_org_superseded",
        ),
        ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("revision_number >= 1", name="rev_num_positive"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "status IN ('DRAFT', 'IN_REVIEW', 'APPROVED', 'SUPERSEDED', 'ARCHIVED')",
            name="status_valid",
        ),
        CheckConstraint(
            "superseded_by_id IS NULL OR superseded_by_id <> id",
            name="no_self_supersede",
        ),
        Index("ix_bom_revisions_org_product", "org_id", "product_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    revision_label: Mapped[str] = mapped_column(String(32), nullable=False, default="Rev 1")
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class BomItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single component or subassembly requirement line inside a BomRevision."""

    __tablename__ = "bom_items"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_bom_items_org_id_id"),
        UniqueConstraint("org_id", "bom_revision_id", "line_number", name="uq_bom_item_line"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "bom_revision_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_bom_items_org_rev",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_bom_items_org_grade",
        ),
        ForeignKeyConstraint(
            ["org_id", "sub_product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_bom_items_org_subproduct",
        ),
        CheckConstraint("line_number >= 1", name="line_num_positive"),
        CheckConstraint("required_qty > 0", name="required_qty_positive"),
        CheckConstraint(
            "required_quality IN ('PENDING', 'PASSED', 'CONDITIONAL')",
            name="required_quality_valid",
        ),
        CheckConstraint(
            "tolerance_mm IS NULL OR tolerance_mm >= 0",
            name="tolerance_non_negative",
        ),
        Index("ix_bom_items_org_rev", "org_id", "bom_revision_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    bom_revision_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    component_name: Mapped[str] = mapped_column(String(200), nullable=False)
    component_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    required_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="pcs")
    material_grade_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    sub_product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    shape_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    required_length_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    required_width_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    required_thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    required_diameter_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    required_inner_diameter_mm: Mapped[Decimal | None] = mapped_column(
        MEASURE_NUMERIC, nullable=True
    )
    tolerance_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    drawing_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    required_quality: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PASSED", server_default="PASSED"
    )
    certificate_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    installation_position: Mapped[str | None] = mapped_column(String(160), nullable=True)
    is_optional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    alt_material_grade_ids: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    schematic_x_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    schematic_y_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    schematic_rot_deg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Assembly(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """2D assembly/subassembly grouping supporting BOM & schematic visualization."""

    __tablename__ = "assemblies"
    __table_args__ = (
        UniqueConstraint("org_id", "code", "revision", name="uq_assemblies_org_code_rev"),
        UniqueConstraint("org_id", "id", name="uq_assemblies_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_assemblies_org_product",
        ),
        ForeignKeyConstraint(
            ["org_id", "parent_assembly_id"],
            ["assemblies.org_id", "assemblies.id"],
            ondelete="RESTRICT",
            name="fk_assemblies_org_parent",
        ),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(revision) <> ''", name="revision_non_empty"),
        CheckConstraint(
            "parent_assembly_id IS NULL OR parent_assembly_id <> id",
            name="no_self_parent",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    parent_assembly_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    revision: Mapped[str] = mapped_column(String(32), nullable=False, default="A")
    layout_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class AssemblyWorkOrder(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Execution header linking a Product + approved BOM revision to built ProductInstances."""

    __tablename__ = "assembly_work_orders"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_assembly_wo_org_code"),
        UniqueConstraint("org_id", "id", name="uq_assembly_wo_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_product",
        ),
        ForeignKeyConstraint(
            ["org_id", "bom_revision_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_bom_rev",
        ),
        ForeignKeyConstraint(
            ["org_id", "assembly_id"],
            ["assemblies.org_id", "assemblies.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_assembly",
        ),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_assembly_wo_org_customer",
        ),
        ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("target_quantity >= 1", name="target_qty_positive"),
        CheckConstraint("completed_quantity >= 0", name="completed_qty_non_neg"),
        CheckConstraint("completed_quantity <= target_quantity", name="completed_le_target"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "status IN ("
            "'DRAFT', 'PLANNED', 'APPROVED', 'IN_PROGRESS', "
            "'AWAITING_INSPECTION', 'COMPLETED', 'CANCELLED'"
            ")",
            name="status_valid",
        ),
        Index("ix_assembly_wo_org_status", "org_id", "status"),
        Index("ix_assembly_wo_org_product", "org_id", "product_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    bom_revision_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assembly_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    production_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    target_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    completed_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    planned_start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    planned_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    cancelled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProductInstance(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Individual serialized unit of a manufactured product."""

    __tablename__ = "product_instances"
    __table_args__ = (
        UniqueConstraint("org_id", "serial_number", name="uq_product_instances_org_serial"),
        UniqueConstraint("org_id", "id", name="uq_product_instances_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_product_instances_org_product",
        ),
        ForeignKeyConstraint(
            ["org_id", "bom_revision_id"],
            ["bom_revisions.org_id", "bom_revisions.id"],
            ondelete="RESTRICT",
            name="fk_product_instances_org_bom_rev",
        ),
        ForeignKeyConstraint(
            ["org_id", "assembly_work_order_id"],
            ["assembly_work_orders.org_id", "assembly_work_orders.id"],
            ondelete="RESTRICT",
            name="fk_product_instances_org_wo",
        ),
        ForeignKeyConstraint(["completed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(serial_number) <> ''", name="serial_non_empty"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "status IN ("
            "'PLANNED', 'IN_FABRICATION', 'ASSEMBLY', 'INSPECTION', "
            "'COMPLETED', 'READY_FOR_DISPATCH', 'ON_HOLD', 'DISPATCHED', 'CANCELLED'"
            ")",
            name="status_valid",
        ),
        CheckConstraint(
            "quality_disposition IN ("
            "'PENDING', 'PASSED', 'CONDITIONAL', 'FAILED', 'ON_HOLD', 'REJECTED'"
            ")",
            name="quality_disposition_valid",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    bom_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    assembly_work_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    serial_number: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ProductStatus.PLANNED.value
    )
    quality_disposition: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING", server_default="PENDING"
    )
    assembly_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    ready_for_dispatch_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class ProductAssignment(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Links a physical material item/component to a product instance or product."""

    __tablename__ = "product_assignments"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_product_assignments_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_product",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_instance_id"],
            ["product_instances.org_id", "product_instances.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_instance",
        ),
        ForeignKeyConstraint(
            ["org_id", "assembly_id"],
            ["assemblies.org_id", "assemblies.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_assembly",
        ),
        ForeignKeyConstraint(
            ["org_id", "bom_item_id"],
            ["bom_items.org_id", "bom_items.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_bom_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "assembly_work_order_id"],
            ["assembly_work_orders.org_id", "assembly_work_orders.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_wo",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "quarantine_lot_id"],
            ["quarantine_lots.org_id", "quarantine_lots.id"],
            ondelete="RESTRICT",
            name="fk_product_asg_org_quarantine",
        ),
        ForeignKeyConstraint(["assigned_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["installed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["removed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "status IN ('ASSIGNED', 'ISSUED', 'INSTALLED', 'REMOVED', 'SCRAPPED', 'CANCELLED')",
            name="status_valid",
        ),
        CheckConstraint(
            "removed_at IS NULL OR installed_at IS NULL OR removed_at >= installed_at",
            name="install_remove_order",
        ),
        Index(
            "uq_product_assignments_active_serialized",
            "org_id",
            "material_item_id",
            unique=True,
            postgresql_where=text(
                "is_serialized = true AND status IN ('ASSIGNED', 'ISSUED', 'INSTALLED')"
            ),
        ),
        Index(
            "uq_product_assignments_org_idemp",
            "org_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_product_assignments_org_product", "org_id", "product_id"),
        Index("ix_product_assignments_org_item", "org_id", "material_item_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    product_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    assembly_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    bom_item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    assembly_work_order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    position_label: Mapped[str] = mapped_column(String(160), nullable=False)
    installation_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    assembly_revision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    is_serialized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Cost snapshot at install time (NULL = unknown cost, NEVER coerced to 0.00!)
    unit_cost_snapshot: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    total_cost_snapshot: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)

    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=AssignmentStatus.ASSIGNED.value
    )
    assigned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    installed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    removed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    quarantine_lot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    removal_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    installed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class AssignmentHistory(UUIDPrimaryKeyMixin, Base):
    """Append-only lifecycle transitions (install, remove, replace, scrap, cancel)."""

    __tablename__ = "product_assignment_history"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "assignment_id"],
            ["product_assignments.org_id", "product_assignments.id"],
            ondelete="RESTRICT",
            name="fk_asg_hist_org_assignment",
        ),
        ForeignKeyConstraint(
            ["org_id", "replaced_by_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_asg_hist_org_replaced_item",
        ),
        ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        Index("ix_asg_hist_org_assignment", "org_id", "assignment_id", "recorded_at"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    assignment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    replaced_by_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
