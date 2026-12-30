"""Pydantic schemas for Phase 1D.2 atomic inventory transactions, QC, ledger & reconciliation."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

ScrapReasonCode = Literal[
    "PHYSICAL_DAMAGE",
    "CORROSION",
    "QUALITY_REJECTION",
    "MANUFACTURING_DEFECT",
    "WRONG_DIMENSIONS",
    "OTHER",
]

ReversalTargetType = Literal["RESERVATION", "ISSUE", "TRANSFER", "SCRAP"]

InspectionDecision = Literal["PASS", "CONDITIONAL", "FAIL", "ON_HOLD", "REJECT"]

InspectionTypeLiteral = Literal[
    "VISUAL",
    "DIMENSIONAL",
    "ULTRASONIC",
    "MAGNETIC_PARTICLE",
    "DYE_PENETRANT",
    "HARDNESS",
    "CHEMICAL_PMI",
    "OTHER",
]


class ReserveMaterialRequest(BaseModel):
    material_item_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    source_location_id: uuid.UUID | None = None
    production_ref: str = Field(min_length=1, max_length=120)
    expires_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ReleaseReservationRequest(BaseModel):
    quantity: Decimal | None = Field(default=None, gt=0)
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class IssueMaterialRequest(BaseModel):
    material_item_id: uuid.UUID
    reservation_id: uuid.UUID | None = None
    source_location_id: uuid.UUID | None = None
    quantity: Decimal = Field(gt=0)
    production_ref: str = Field(min_length=1, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    recipient_name: str = Field(min_length=1, max_length=160)
    issue_date: date
    notes: str | None = Field(default=None, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ReturnMaterialRequest(BaseModel):
    issue_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)
    condition: str = Field(min_length=1, max_length=64)
    destination_warehouse_id: uuid.UUID
    destination_location_id: uuid.UUID
    requires_inspection: bool = False
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class TransferLocationRequest(BaseModel):
    material_item_id: uuid.UUID
    source_location_id: uuid.UUID | None = None
    destination_warehouse_id: uuid.UUID
    destination_location_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ScrapMaterialRequest(BaseModel):
    material_item_id: uuid.UUID
    source_location_id: uuid.UUID | None = None
    quantity: Decimal = Field(gt=0)
    weight_kg: Decimal | None = Field(default=None, gt=0)
    reason_code: ScrapReasonCode
    remarks: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ReverseTransactionRequest(BaseModel):
    target_type: ReversalTargetType
    target_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=1000)
    idempotency_key: str = Field(min_length=8, max_length=128)


class RecordInspectionRequest(BaseModel):
    inspection_type: InspectionTypeLiteral = "VISUAL"
    decision: InspectionDecision
    inspection_date: date
    measurements: dict[str, Any] | None = None
    remarks: str | None = Field(default=None, max_length=1500)
    supersedes_inspection_id: uuid.UUID | None = None


class LocationBalanceDTO(BaseModel):
    id: uuid.UUID
    material_item_id: uuid.UUID
    warehouse_id: uuid.UUID
    warehouse_name: str
    storage_location_id: uuid.UUID
    storage_location_code: str
    available_qty: str
    reserved_qty: str
    quarantined_qty: str
    rejected_qty: str = "0"
    unit: str
    version: int


class ReservationDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    source_location_id: uuid.UUID | None
    source_location_code: str | None
    quantity: str
    remaining_qty: str
    unit: str
    production_ref: str
    reserved_by_user_id: uuid.UUID | None
    reserved_by_name: str | None
    reserved_at: str
    expires_at: str | None
    status: str
    notes: str | None
    version: int
    replayed: bool = False


class MaterialIssueDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    reservation_id: uuid.UUID | None
    source_location_id: uuid.UUID | None
    source_location_code: str | None
    quantity: str
    returned_qty: str
    outstanding_qty: str
    unit: str
    production_ref: str
    department: str | None
    recipient_name: str
    issue_date: str
    issued_by_user_id: uuid.UUID | None
    issued_by_name: str | None
    issued_at: str
    status: str
    notes: str | None
    version: int
    replayed: bool = False


class MaterialReturnDTO(BaseModel):
    id: uuid.UUID
    code: str
    issue_id: uuid.UUID
    issue_code: str
    material_item_id: uuid.UUID
    material_code: str
    quantity: str
    unit: str
    reason: str
    condition: str
    destination_warehouse_id: uuid.UUID
    destination_warehouse_name: str
    destination_location_id: uuid.UUID
    destination_location_code: str
    requires_inspection: bool
    returned_by_user_id: uuid.UUID | None
    returned_by_name: str | None
    returned_at: str
    replayed: bool = False


class LocationTransferDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    source_warehouse_id: uuid.UUID
    source_warehouse_name: str
    source_location_id: uuid.UUID
    source_location_code: str
    destination_warehouse_id: uuid.UUID
    destination_warehouse_name: str
    destination_location_id: uuid.UUID
    destination_location_code: str
    quantity: str
    unit: str
    reason: str
    status: str
    transferred_by_user_id: uuid.UUID | None
    transferred_by_name: str | None
    transferred_at: str
    replayed: bool = False


class ScrapRecordDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    quantity: str
    unit: str
    weight_kg: str | None
    reason_code: str
    remarks: str
    allocated_cost_inr: str | None
    scrapped_by_user_id: uuid.UUID | None
    scrapped_by_name: str | None
    scrapped_at: str
    replayed: bool = False


class TransactionReversalDTO(BaseModel):
    id: uuid.UUID
    code: str
    target_type: str
    target_id: uuid.UUID
    reason: str
    restored_cost_inr: str | None
    reversed_by_user_id: uuid.UUID | None
    reversed_by_name: str | None
    reversed_at: str
    replayed: bool = False


class InspectionDTO(BaseModel):
    id: uuid.UUID
    code: str
    batch_id: uuid.UUID | None
    material_item_id: uuid.UUID | None
    inspector_user_id: uuid.UUID | None
    inspector_name: str | None
    inspection_date: str
    inspection_type: str
    result: str
    resulting_disposition: str
    measurements: dict[str, Any] | None
    remarks: str | None
    supersedes_inspection_id: uuid.UUID | None
    recorded_at: str


class StockLedgerEntryDTO(BaseModel):
    id: uuid.UUID
    tx_group_id: uuid.UUID
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    source_bucket: str
    destination_bucket: str
    quantity: str
    unit: str
    reason: str
    operation_type: str | None
    operation_id: uuid.UUID | None
    notes: str | None
    actor_user_id: uuid.UUID | None
    actor_name: str | None
    reversal_of_id: uuid.UUID | None
    created_at: str


class MaterialHistoryDTO(BaseModel):
    material_item_id: uuid.UUID
    material_code: str
    effective_quality_disposition: str
    quality_block_reason: str | None
    batch_quality_disposition: str
    item_quality_disposition: str
    location_balances: list[LocationBalanceDTO]
    reservations: list[ReservationDTO]
    issues: list[MaterialIssueDTO]
    returns: list[MaterialReturnDTO]
    transfers: list[LocationTransferDTO]
    scrap_records: list[ScrapRecordDTO]
    reversals: list[TransactionReversalDTO]
    inspections: list[InspectionDTO]
    ledger_entries: list[StockLedgerEntryDTO]


class ExpireReservationsResponse(BaseModel):
    expired_count: int
    expired_reservation_codes: list[str]
    released_total_by_unit: dict[str, str]


class ReconciliationDiscrepancyDTO(BaseModel):
    check_type: str
    severity: str
    entity_type: str
    entity_id: uuid.UUID
    entity_code: str
    expected_value: str
    actual_value: str
    difference: str
    message: str


class ReconciliationReportDTO(BaseModel):
    generated_at: str
    items_checked: int
    batches_checked: int
    is_balanced: bool
    discrepancy_count: int
    discrepancies: list[ReconciliationDiscrepancyDTO]


class QuarantineLotDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    source_return_id: uuid.UUID | None = None
    source_issue_id: uuid.UUID | None = None
    source_assignment_id: uuid.UUID | None = None
    warehouse_id: uuid.UUID
    warehouse_name: str
    storage_location_id: uuid.UUID
    storage_location_code: str
    original_qty: str
    remaining_qty: str
    approved_qty: str
    rejected_qty: str
    unit: str
    allocated_cost_inr: str | None
    reason: str
    condition: str
    status: str
    resolved_by_name: str | None
    resolved_at: str | None
    created_at: str
    version: int
    replayed: bool = False


DispositionAction = Literal[
    "RETURN_TO_SUPPLIER",
    "REWORK_REQUIRED",
    "REINSPECTION_REQUIRED",
    "APPROVED_FOR_SCRAP",
    "REMAIN_ON_HOLD",
]


class ResolveQuarantineRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    disposition_action: DispositionAction | None = None
    quantity: Decimal = Field(gt=0)
    remarks: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ScrapFromRejectedRequest(BaseModel):
    material_item_id: uuid.UUID
    source_location_id: uuid.UUID | None = None
    quantity: Decimal = Field(gt=0)
    weight_kg: Decimal | None = Field(default=None, gt=0)
    remarks: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class LowStockThresholdCreate(BaseModel):
    material_grade_id: uuid.UUID
    shape_type: str | None = Field(default=None, max_length=32)
    thickness_mm: Decimal | None = Field(default=None, gt=0)
    warehouse_id: uuid.UUID | None = None
    unit: str = Field(min_length=1, max_length=16)
    min_qty: Decimal = Field(gt=0)
    notes: str | None = Field(default=None, max_length=500)


class LowStockThresholdUpdate(BaseModel):
    version: int = Field(ge=1)
    min_qty: Decimal | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class LowStockThresholdDTO(BaseModel):
    id: uuid.UUID
    material_grade_id: uuid.UUID
    grade_code: str
    grade_name: str
    shape_type: str | None
    thickness_mm: str | None
    warehouse_id: uuid.UUID | None
    warehouse_name: str | None
    unit: str
    min_qty: str
    notes: str | None
    is_active: bool
    version: int
    current_usable_qty: str
    shortfall_qty: str
    alert_status: Literal["OK", "LOW_STOCK", "OUT_OF_STOCK"]
