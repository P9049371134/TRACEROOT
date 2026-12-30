"""Material batches, physical material items, stock ledger, and genealogy models."""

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
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    AREA_NUMERIC,
    MEASURE_NUMERIC,
    MONEY_NUMERIC,
    WEIGHT_NUMERIC,
    Base,
    OptimisticLockMixin,
    SoftArchiveMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    utc_now,
)
from app.models.enums import (
    CreationSource,
    MaterialStatus,
    QualityDisposition,
    TrackingMode,
)


class MaterialBatch(UUIDPrimaryKeyMixin, TimestampMixin, SoftArchiveMixin, Base):
    """Receipt/heat lot identity shared by one or more physical sheets/items."""

    __tablename__ = "material_batches"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_material_batches_org_code"),
        UniqueConstraint("org_id", "id", name="uq_material_batches_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "supplier_id"],
            ["suppliers.org_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_material_batches_org_supplier",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_material_batches_org_grade",
        ),
        ForeignKeyConstraint(["received_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(heat_number) <> ''", name="heat_number_non_empty"),
        CheckConstraint("original_quantity > 0", name="original_qty_positive"),
        CheckConstraint(
            "purchase_cost IS NULL OR purchase_cost >= 0",
            name="purchase_cost_non_negative",
        ),
        CheckConstraint(
            "unit_price IS NULL OR unit_price >= 0",
            name="unit_price_non_negative",
        ),
        CheckConstraint(
            "pricing_mode IS NULL OR pricing_mode IN ('PER_KG', 'PER_ITEM', 'PER_BATCH')",
            name="pricing_mode_valid",
        ),
        CheckConstraint(
            "quality_disposition IN ("
            "'PENDING', 'PASSED', 'CONDITIONAL', 'FAILED', 'ON_HOLD', 'REJECTED'"
            ")",
            name="quality_disposition_valid",
        ),
        Index("ix_material_batches_org_heat", "org_id", "heat_number"),
        Index("ix_material_batches_org_grade", "org_id", "material_grade_id"),
        Index("ix_material_batches_org_supplier", "org_id", "supplier_id"),
        Index("ix_batches_org_heat_lower", "org_id", func.lower(text("heat_number"))),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_grade_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    heat_number: Mapped[str] = mapped_column(String(120), nullable=False)
    supplier_lot_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    purchase_order_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    invoice_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    received_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    original_quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)

    pricing_mode: Mapped[str | None] = mapped_column(String(24), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    purchase_cost: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")

    quality_disposition: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=QualityDisposition.PENDING.value,
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class MaterialItem(
    UUIDPrimaryKeyMixin,
    TimestampMixin,
    OptimisticLockMixin,
    SoftArchiveMixin,
    Base,
):
    """Individually tracked physical sheet, lot item, component, or reusable remnant.

    Unknown geometric measurements remain NULL rather than being coerced to 0.
    Geometry JSONB holds canonical mm contours (validated in Phase 2).
    """

    __tablename__ = "material_items"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_material_items_org_code"),
        UniqueConstraint("org_id", "legacy_code", name="uq_material_items_org_legacy_code"),
        UniqueConstraint("org_id", "id", name="uq_material_items_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            ondelete="RESTRICT",
            name="fk_material_items_org_batch",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_material_items_org_grade",
        ),
        ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_material_items_org_warehouse",
        ),
        ForeignKeyConstraint(
            ["org_id", "storage_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_material_items_org_location",
        ),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "tracking_mode IN ('SERIALIZED', 'LOT_QUANTITY')",
            name="tracking_mode_valid",
        ),
        CheckConstraint(
            "material_category IN ("
            "'SHEET', 'PLATE', 'PIPE', 'ROD', 'BEAM', 'COIL', 'COMPONENT', 'REMNANT', 'OTHER'"
            ")",
            name="material_category_valid",
        ),
        CheckConstraint(
            "shape_type IN ("
            "'RECTANGULAR_SHEET', 'CIRCULAR_SHEET', 'RING', 'TRIANGULAR_PLATE', "
            "'PLATE', 'PIPE', 'ROD', 'BEAM', "
            "'IRREGULAR_SHEET', 'CUT_COMPONENT', 'REUSABLE_REMNANT', 'OTHER'"
            ")",
            name="shape_type_valid",
        ),
        CheckConstraint(
            "creation_source IN ("
            "'GOODS_RECEIPT', 'CUTTING_OPERATION', 'LEGACY_IMPORT', 'MANUAL_ADJUSTMENT'"
            ")",
            name="creation_source_valid",
        ),
        CheckConstraint(
            "status IN ("
            "'AVAILABLE', 'RESERVED', 'ISSUED', 'INSTALLED', "
            "'REMOVED', 'SCRAPPED', 'CONSUMED', 'QUARANTINED'"
            ")",
            name="status_valid",
        ),
        CheckConstraint(
            "quality_disposition IN ("
            "'PENDING', 'PASSED', 'CONDITIONAL', 'FAILED', 'ON_HOLD', 'REJECTED'"
            ")",
            name="quality_disposition_valid",
        ),
        # Canonical engineering measurements: NULL means unknown; when present must be > 0.
        CheckConstraint("length_mm IS NULL OR length_mm > 0", name="length_positive"),
        CheckConstraint("width_mm IS NULL OR width_mm > 0", name="width_positive"),
        CheckConstraint("thickness_mm IS NULL OR thickness_mm > 0", name="thickness_positive"),
        CheckConstraint("diameter_mm IS NULL OR diameter_mm > 0", name="diameter_positive"),
        CheckConstraint(
            "inner_diameter_mm IS NULL OR inner_diameter_mm > 0",
            name="inner_diameter_positive",
        ),
        CheckConstraint(
            "diameter_mm IS NULL OR inner_diameter_mm IS NULL OR inner_diameter_mm < diameter_mm",
            name="inner_diameter_less_than_outer",
        ),
        CheckConstraint("base_mm IS NULL OR base_mm > 0", name="base_positive"),
        CheckConstraint("height_mm IS NULL OR height_mm > 0", name="height_positive"),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="unit_cost_non_negative"),
        CheckConstraint("total_cost IS NULL OR total_cost >= 0", name="total_cost_non_negative"),
        CheckConstraint(
            "area_provenance IS NULL OR area_provenance IN ("
            "'CALCULATED_FORMULA', 'DECLARED_MEASURED', 'DXF_DERIVED', 'UNKNOWN'"
            ")",
            name="area_provenance_valid",
        ),
        CheckConstraint(
            "weight_provenance IS NULL OR weight_provenance IN ("
            "'ESTIMATED_THEORETICAL', 'MEASURED_ACTUAL', 'UNKNOWN'"
            ")",
            name="weight_provenance_valid",
        ),
        CheckConstraint("area_mm2 IS NULL OR area_mm2 > 0", name="area_positive"),
        CheckConstraint("volume_mm3 IS NULL OR volume_mm3 > 0", name="volume_positive"),
        CheckConstraint(
            "calculated_weight_kg IS NULL OR calculated_weight_kg > 0",
            name="calc_weight_positive",
        ),
        CheckConstraint(
            "measured_weight_kg IS NULL OR measured_weight_kg > 0",
            name="measured_weight_positive",
        ),
        CheckConstraint(
            "density_snapshot_kg_m3 IS NULL OR density_snapshot_kg_m3 > 0",
            name="density_snapshot_positive",
        ),
        # Stock balance integrity (non-negative & conserved buckets).
        CheckConstraint("original_qty > 0", name="original_qty_positive"),
        CheckConstraint("available_qty >= 0", name="available_qty_non_negative"),
        CheckConstraint("reserved_qty >= 0", name="reserved_qty_non_negative"),
        CheckConstraint("issued_qty >= 0", name="issued_qty_non_negative"),
        CheckConstraint("installed_qty >= 0", name="installed_qty_non_negative"),
        CheckConstraint("removed_qty >= 0", name="removed_qty_non_negative"),
        CheckConstraint("scrapped_qty >= 0", name="scrapped_qty_non_negative"),
        CheckConstraint(
            "consumed_by_cutting_qty >= 0",
            name="consumed_cutting_qty_non_negative",
        ),
        CheckConstraint("quarantined_qty >= 0", name="quarantined_qty_non_negative"),
        CheckConstraint("rejected_qty >= 0", name="rejected_qty_non_negative"),
        CheckConstraint(
            "available_qty + reserved_qty + issued_qty + installed_qty "
            "+ removed_qty + scrapped_qty + consumed_by_cutting_qty "
            "+ quarantined_qty + rejected_qty = original_qty",
            name="stock_buckets_conserved",
        ),
        # Serialized items track exactly 1 discrete physical entity in qty buckets.
        CheckConstraint(
            "tracking_mode <> 'SERIALIZED' OR (original_qty = 1 AND unit = 'pcs')",
            name="serialized_unit_qty",
        ),
        # Geometry version required when inline geometry payload is stored.
        CheckConstraint(
            "geometry_json IS NULL OR geometry_schema_version IS NOT NULL",
            name="geometry_version_required",
        ),
        Index("ix_material_items_org_batch", "org_id", "batch_id"),
        Index("ix_material_items_org_status", "org_id", "status", "quality_disposition"),
        Index("ix_material_items_org_grade", "org_id", "material_grade_id"),
        Index("ix_material_items_org_location", "org_id", "storage_location_id"),
        Index(
            "ix_items_org_legacy_lower",
            "org_id",
            func.lower(text("legacy_code")),
            postgresql_where=text("legacy_code IS NOT NULL"),
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    legacy_code: Mapped[str | None] = mapped_column(String(120), nullable=True)

    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_grade_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    description: Mapped[str] = mapped_column(String(250), nullable=False)
    material_category: Mapped[str] = mapped_column(String(32), nullable=False)
    shape_type: Mapped[str] = mapped_column(String(32), nullable=False)
    tracking_mode: Mapped[str] = mapped_column(
        String(24), nullable=False, default=TrackingMode.SERIALIZED.value
    )
    creation_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default=CreationSource.GOODS_RECEIPT.value
    )

    # Canonical engineering dimensions in mm (NULL = unknown / not applicable).
    length_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    width_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    diameter_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    inner_diameter_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    base_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    height_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    area_provenance: Mapped[str | None] = mapped_column(String(32), nullable=True)
    volume_mm3: Mapped[Decimal | None] = mapped_column(Numeric(22, 4), nullable=True)
    calculated_weight_kg: Mapped[Decimal | None] = mapped_column(WEIGHT_NUMERIC, nullable=True)
    measured_weight_kg: Mapped[Decimal | None] = mapped_column(WEIGHT_NUMERIC, nullable=True)
    weight_provenance: Mapped[str | None] = mapped_column(String(32), nullable=True)
    density_snapshot_kg_m3: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True)
    unit_cost: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    total_cost: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)

    # Future Phase 2 DXF / polygon geometry storage.
    geometry_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    geometry_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    geometry_schema_version: Mapped[int | None] = mapped_column(Integer, nullable=True)

    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    storage_location_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    # Conserved stock-bucket balances (matching legacy TRACEROOT semantics + cutting consumption).
    original_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    available_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    reserved_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    issued_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    installed_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    removed_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    scrapped_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    consumed_by_cutting_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    quarantined_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    rejected_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    unit: Mapped[str] = mapped_column(String(16), nullable=False)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=MaterialStatus.AVAILABLE.value
    )
    quality_disposition: Mapped[str] = mapped_column(
        String(32), nullable=False, default=QualityDisposition.PENDING.value
    )
    is_demo: Mapped[bool] = mapped_column(nullable=False, default=False)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)


class StockLedgerEntry(UUIDPrimaryKeyMixin, Base):
    """Immutable double-entry stock movement ledger.

    Corrections must be recorded as reversal entries referencing reversal_of_id.
    Full atomic transfer services are implemented in Phase 1D.
    """

    __tablename__ = "stock_ledger"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_stock_ledger_org_id_id"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_stock_ledger_org_idempotency"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_stock_ledger_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "reversal_of_id"],
            ["stock_ledger.org_id", "stock_ledger.id"],
            ondelete="RESTRICT",
            name="fk_stock_ledger_org_reversal",
        ),
        ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("source_bucket <> destination_bucket", name="distinct_buckets"),
        CheckConstraint(
            "source_bucket IN ("
            "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
            "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING', 'QUARANTINED', 'REJECTED'"
            ")",
            name="source_bucket_valid",
        ),
        CheckConstraint(
            "destination_bucket IN ("
            "'EXTERNAL_IN', 'AVAILABLE', 'RESERVED', 'ISSUED', "
            "'INSTALLED', 'REMOVED', 'SCRAPPED', 'CONSUMED_BY_CUTTING', 'QUARANTINED', 'REJECTED'"
            ")",
            name="destination_bucket_valid",
        ),
        CheckConstraint(
            "reversal_of_id IS NULL OR reversal_of_id <> id",
            name="no_self_reversal",
        ),
        Index("ix_stock_ledger_org_item_time", "org_id", "material_item_id", "created_at"),
        Index("ix_stock_ledger_tx_group", "org_id", "tx_group_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tx_group_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    source_bucket: Mapped[str] = mapped_column(String(32), nullable=False)
    destination_bucket: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)

    reason: Mapped[str] = mapped_column(String(48), nullable=False)
    operation_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class MaterialGenealogy(UUIDPrimaryKeyMixin, Base):
    """Directed parent -> child material lineage edge.

    Self-referencing edges are forbidden at DB level. Deeper cycle prevention
    is enforced transactionally in the Phase 1E genealogy service (and can be
    double-checked via recursive CTE).
    """

    __tablename__ = "material_genealogy"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "parent_item_id",
            "child_item_id",
            name="uq_material_genealogy_edge",
        ),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "parent_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_genealogy_org_parent",
        ),
        ForeignKeyConstraint(
            ["org_id", "child_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_genealogy_org_child",
        ),
        ForeignKeyConstraint(
            ["org_id", "cutting_operation_id"],
            ["cutting_operations.org_id", "cutting_operations.id"],
            ondelete="RESTRICT",
            name="fk_genealogy_org_cutting_op",
        ),
        CheckConstraint("parent_item_id <> child_item_id", name="no_self_reference"),
        CheckConstraint(
            "relationship_type IN ('CUT_FROM', 'REMNANT_FROM', 'SPLIT_FROM')",
            name="relationship_type_valid",
        ),
        CheckConstraint("generation_depth >= 1", name="generation_depth_positive"),
        Index("ix_genealogy_org_parent", "org_id", "parent_item_id"),
        Index("ix_genealogy_org_child", "org_id", "child_item_id"),
        Index("ix_genealogy_org_op", "org_id", "cutting_operation_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    child_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    cutting_operation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    relationship_type: Mapped[str] = mapped_column(String(32), nullable=False)
    generation_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class GoodsReceipt(UUIDPrimaryKeyMixin, Base):
    """Idempotent goods receipt header linking request hash to created batch & items."""

    __tablename__ = "goods_receipts"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_goods_receipts_org_code"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_goods_receipts_org_idempotency"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            ondelete="RESTRICT",
            name="fk_goods_receipts_org_batch",
        ),
        ForeignKeyConstraint(["received_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("length(request_hash) = 64", name="request_hash_sha256_len"),
        CheckConstraint("item_count >= 1", name="item_count_positive"),
        CheckConstraint(
            "total_estimated_weight_kg IS NULL OR total_estimated_weight_kg > 0",
            name="total_weight_positive",
        ),
        CheckConstraint(
            "total_cost_inr IS NULL OR total_cost_inr >= 0",
            name="total_cost_non_negative",
        ),
        Index("ix_goods_receipts_org_time", "org_id", "received_at"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    total_estimated_weight_kg: Mapped[Decimal | None] = mapped_column(
        WEIGHT_NUMERIC, nullable=True
    )
    total_cost_inr: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    certificate_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    inspection_required: Mapped[bool] = mapped_column(nullable=False, default=True)
    response_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    received_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
