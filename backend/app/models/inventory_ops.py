"""Phase 1D.2 inventory operation models: location balances, reservations, issues, returns,
warehouse transfers, manual scrap records, and compensating transaction reversals.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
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


class MaterialLocationBalance(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Per-location balance for a material item (supports partial lot transfers safely)."""

    __tablename__ = "material_location_balances"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "material_item_id",
            "storage_location_id",
            name="uq_mat_loc_bal_item_loc",
        ),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_mat_loc_bal_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_mat_loc_bal_org_wh",
        ),
        ForeignKeyConstraint(
            ["org_id", "storage_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_mat_loc_bal_org_loc",
        ),
        CheckConstraint("available_qty >= 0", name="available_non_negative"),
        CheckConstraint("reserved_qty >= 0", name="reserved_non_negative"),
        CheckConstraint("quarantined_qty >= 0", name="quarantined_non_negative"),
        CheckConstraint("rejected_qty >= 0", name="rejected_non_negative"),
        Index("ix_mat_loc_bal_org_item", "org_id", "material_item_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    storage_location_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    available_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    reserved_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    quarantined_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    rejected_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    unit: Mapped[str] = mapped_column(String(16), nullable=False)


class InventoryReservation(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Tracks full/partial material reservations against a production/job reference."""

    __tablename__ = "inventory_reservations"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_inv_reservations_org_code"),
        UniqueConstraint("org_id", "id", name="uq_inv_reservations_org_id_id"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_inv_reservations_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_inv_res_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_inv_res_org_loc",
        ),
        ForeignKeyConstraint(["reserved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("remaining_qty >= 0", name="remaining_non_negative"),
        CheckConstraint("remaining_qty <= quantity", name="remaining_lte_quantity"),
        CheckConstraint(
            "status IN ("
            "'ACTIVE', 'PARTIALLY_FULFILLED', 'FULFILLED', 'RELEASED', 'EXPIRED', 'CANCELLED'"
            ")",
            name="status_valid",
        ),
        Index("ix_inv_res_org_item_status", "org_id", "material_item_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_location_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    remaining_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)

    production_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    reserved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class MaterialIssue(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Records issuing stock to the shop floor (from reservation or direct available)."""

    __tablename__ = "material_issues"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_mat_issues_org_code"),
        UniqueConstraint("org_id", "id", name="uq_mat_issues_org_id_id"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_mat_issues_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_mat_issues_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "reservation_id"],
            ["inventory_reservations.org_id", "inventory_reservations.id"],
            ondelete="RESTRICT",
            name="fk_mat_issues_org_res",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_mat_issues_org_loc",
        ),
        ForeignKeyConstraint(["issued_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("returned_qty >= 0", name="returned_non_negative"),
        CheckConstraint("returned_qty <= quantity", name="returned_lte_quantity"),
        CheckConstraint(
            "status IN ('OPEN', 'PARTIALLY_RETURNED', 'RETURNED', 'REVERSED')",
            name="status_valid",
        ),
        Index("ix_mat_issues_org_item", "org_id", "material_item_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reservation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_location_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )

    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    returned_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    unit: Mapped[str] = mapped_column(String(16), nullable=False)

    production_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    recipient_name: Mapped[str] = mapped_column(String(160), nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    issued_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class MaterialReturn(UUIDPrimaryKeyMixin, Base):
    """Append-only record of material returned from an open issue."""

    __tablename__ = "material_returns"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_mat_returns_org_code"),
        UniqueConstraint("org_id", "id", name="uq_mat_returns_org_id_id"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_mat_returns_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "issue_id"],
            ["material_issues.org_id", "material_issues.id"],
            ondelete="RESTRICT",
            name="fk_mat_returns_org_issue",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_mat_returns_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "destination_warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_mat_returns_org_wh",
        ),
        ForeignKeyConstraint(
            ["org_id", "destination_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_mat_returns_org_loc",
        ),
        ForeignKeyConstraint(["returned_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    issue_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    condition: Mapped[str] = mapped_column(String(64), nullable=False)
    destination_warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    destination_location_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    requires_inspection: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    returned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    returned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class LocationTransfer(UUIDPrimaryKeyMixin, Base):
    """Explicit warehouse/rack transfer record conserving stock buckets without fake entries."""

    __tablename__ = "location_transfers"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_loc_transfers_org_code"),
        UniqueConstraint("org_id", "id", name="uq_loc_transfers_org_id_id"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_loc_transfers_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_loc_trf_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_loc_trf_org_src_wh",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_loc_trf_org_src_loc",
        ),
        ForeignKeyConstraint(
            ["org_id", "destination_warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_loc_trf_org_dst_wh",
        ),
        ForeignKeyConstraint(
            ["org_id", "destination_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_loc_trf_org_dst_loc",
        ),
        ForeignKeyConstraint(["transferred_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(
            "source_location_id <> destination_location_id",
            name="distinct_locations",
        ),
        CheckConstraint("status IN ('COMPLETED', 'REVERSED')", name="status_valid"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_location_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    destination_warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    destination_location_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="COMPLETED")
    transferred_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    transferred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ScrapRecord(UUIDPrimaryKeyMixin, Base):
    """Manual scrap disposition record (distinct from cutting waste / reusable remnants)."""

    __tablename__ = "scrap_records"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_scrap_records_org_code"),
        UniqueConstraint("org_id", "id", name="uq_scrap_records_org_id_id"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_scrap_records_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_scrap_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_scrap_org_loc",
        ),
        ForeignKeyConstraint(["scrapped_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("weight_kg IS NULL OR weight_kg > 0", name="weight_positive"),
        CheckConstraint(
            "allocated_cost_inr IS NULL OR allocated_cost_inr >= 0",
            name="cost_non_negative",
        ),
        CheckConstraint(
            "reason_code IN ("
            "'PHYSICAL_DAMAGE', 'CORROSION', 'QUALITY_REJECTION', "
            "'MANUFACTURING_DEFECT', 'WRONG_DIMENSIONS', 'OTHER'"
            ")",
            name="reason_code_valid",
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_location_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    weight_kg: Mapped[Decimal | None] = mapped_column(WEIGHT_NUMERIC, nullable=True)
    reason_code: Mapped[str] = mapped_column(String(40), nullable=False)
    remarks: Mapped[str] = mapped_column(Text, nullable=False)
    allocated_cost_inr: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    scrapped_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    scrapped_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TransactionReversal(UUIDPrimaryKeyMixin, Base):
    """Append-only record preventing duplicate reversals of eligible transactions."""

    __tablename__ = "transaction_reversals"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_tx_reversals_org_code"),
        UniqueConstraint(
            "org_id", "target_type", "target_id", name="uq_tx_reversals_target_once"
        ),
        UniqueConstraint("org_id", "idempotency_key", name="uq_tx_reversals_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["reversed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint(
            "target_type IN ('RESERVATION', 'ISSUE', 'TRANSFER', 'SCRAP')",
            name="target_type_valid",
        ),
        CheckConstraint("btrim(reason) <> ''", name="reason_non_empty"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    restored_cost_inr: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    reversed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reversed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class QuarantineLot(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Tracks quarantined quantities from inspection-required returns without touching
    approved production-usable lot stock or mutating append-only material_returns.
    """

    __tablename__ = "quarantine_lots"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_quarantine_lots_org_code"),
        UniqueConstraint("org_id", "id", name="uq_quarantine_lots_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_qrn_lot_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_return_id"],
            ["material_returns.org_id", "material_returns.id"],
            ondelete="RESTRICT",
            name="fk_qrn_lot_org_return",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_issue_id"],
            ["material_issues.org_id", "material_issues.id"],
            ondelete="RESTRICT",
            name="fk_qrn_lot_org_issue",
        ),
        ForeignKeyConstraint(
            ["org_id", "source_assignment_id"],
            ["product_assignments.org_id", "product_assignments.id"],
            ondelete="RESTRICT",
            name="fk_qrn_lot_org_assignment",
        ),
        ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_qrn_lot_org_wh",
        ),
        ForeignKeyConstraint(
            ["org_id", "storage_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_qrn_lot_org_loc",
        ),
        ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("original_qty > 0", name="original_qty_positive"),
        CheckConstraint("remaining_qty >= 0", name="remaining_non_negative"),
        CheckConstraint("approved_qty >= 0", name="approved_non_negative"),
        CheckConstraint("rejected_qty >= 0", name="rejected_non_negative"),
        CheckConstraint(
            "remaining_qty + approved_qty + rejected_qty = original_qty",
            name="qty_conserved",
        ),
        CheckConstraint(
            "allocated_cost_inr IS NULL OR allocated_cost_inr >= 0",
            name="cost_non_negative",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'PARTIALLY_RESOLVED', 'APPROVED', 'REJECTED', 'MIXED')",
            name="status_valid",
        ),
        CheckConstraint(
            "(source_return_id IS NOT NULL AND source_issue_id IS NOT NULL"
            " AND source_assignment_id IS NULL)"
            " OR (source_assignment_id IS NOT NULL AND source_return_id IS NULL"
            " AND source_issue_id IS NULL)",
            name="source_xor",
        ),
        Index("ix_quarantine_lots_org_status", "org_id", "status"),
        Index("ix_quarantine_lots_org_item", "org_id", "material_item_id"),
        Index("ix_quarantine_lots_org_assignment", "org_id", "source_assignment_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_item_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_return_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_issue_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    source_assignment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    storage_location_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)

    original_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    remaining_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    approved_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    rejected_qty: Mapped[Decimal] = mapped_column(
        MEASURE_NUMERIC, nullable=False, default=Decimal("0")
    )
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    allocated_cost_inr: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)

    reason: Mapped[str] = mapped_column(Text, nullable=False)
    condition: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LowStockThreshold(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Configurable minimum production-usable stock rule for low-stock & out-of-stock alerts."""

    __tablename__ = "low_stock_thresholds"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_low_stock_org_grade",
        ),
        ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_low_stock_org_wh",
        ),
        CheckConstraint("min_qty > 0", name="min_qty_positive"),
        CheckConstraint("thickness_mm IS NULL OR thickness_mm > 0", name="thickness_positive"),
        CheckConstraint("btrim(unit) <> ''", name="unit_non_empty"),
        Index("ix_low_stock_org_grade", "org_id", "material_grade_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    material_grade_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    shape_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    min_qty: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class QuarantineResolution(UUIDPrimaryKeyMixin, Base):
    """Append-only record of every partial or full quarantine resolution decision.

    Ensures idempotency across retries even after the parent lot is closed,
    preserves exact minor-unit cost allocations, and tracks rejected dispositions
    separately from explicit physical scrap.
    """

    __tablename__ = "quarantine_resolutions"
    __table_args__ = (
        UniqueConstraint("org_id", "idempotency_key", name="uq_qrn_res_org_idemp"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "quarantine_lot_id"],
            ["quarantine_lots.org_id", "quarantine_lots.id"],
            ondelete="RESTRICT",
            name="fk_qrn_res_org_lot",
        ),
        ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("decision IN ('APPROVE', 'REJECT')", name="decision_valid"),
        CheckConstraint(
            "disposition_action IS NULL OR disposition_action IN ("
            "'RETURN_TO_SUPPLIER', 'REWORK_REQUIRED', 'REINSPECTION_REQUIRED', "
            "'APPROVED_FOR_SCRAP', 'REMAIN_ON_HOLD'"
            ")",
            name="disposition_action_valid",
        ),
        CheckConstraint(
            "allocated_cost_inr IS NULL OR allocated_cost_inr >= 0",
            name="cost_non_negative",
        ),
        Index("ix_qrn_res_org_lot", "org_id", "quarantine_lot_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    quarantine_lot_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    disposition_action: Mapped[str | None] = mapped_column(String(40), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(MEASURE_NUMERIC, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    allocated_cost_inr: Mapped[Decimal | None] = mapped_column(MONEY_NUMERIC, nullable=True)
    remarks: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    resolved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
