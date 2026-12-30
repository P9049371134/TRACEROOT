"""Pydantic schemas for Phase 1E.1 quality management, templates, certificates, docs & NCR."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

ExtendedInspectionType = Literal[
    "INCOMING",
    "VISUAL",
    "DIMENSIONAL",
    "MATERIAL_VERIFICATION",
    "CERTIFICATE_VERIFICATION",
    "RETURN_INSPECTION",
    "REINSPECTION",
    "FINAL_INSPECTION",
    "ULTRASONIC",
    "MAGNETIC_PARTICLE",
    "DYE_PENETRANT",
    "HARDNESS",
    "CHEMICAL_PMI",
    "OTHER",
]

ExtendedInspectionDecision = Literal["PASS", "CONDITIONAL", "FAIL", "ON_HOLD", "REJECT"]

DocumentTypeLiteral = Literal[
    "MTC",
    "SUPPLIER_CERT",
    "MANUFACTURER_CERT",
    "CHEMICAL_REPORT",
    "MECHANICAL_REPORT",
    "INSPECTION_REPORT",
    "PURCHASE_INVOICE",
    "DELIVERY_CHALLAN",
    "ENGINEERING_DRAWING",
    "DXF_DRAWING",
    "OTHER",
]

NcrSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]

NcrStatus = Literal[
    "OPEN",
    "UNDER_REVIEW",
    "CORRECTIVE_ACTION",
    "AWAITING_REINSPECTION",
    "RESOLVED",
    "CLOSED",
]

NcrDisposition = Literal[
    "RETURN_TO_SUPPLIER",
    "REWORK_REQUIRED",
    "REINSPECTION_REQUIRED",
    "APPROVED_FOR_SCRAP",
    "REMAIN_ON_HOLD",
]


# ---------------------------------------------------------------------------
# Inspection Templates
# ---------------------------------------------------------------------------


class TemplateCriterionInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=24)
    expected: str | None = None
    lower_tol: str | None = None
    upper_tol: str | None = None
    required: bool = True
    inclusive: bool = True


class CreateInspectionTemplateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    material_grade_id: uuid.UUID | None = None
    inspection_type: ExtendedInspectionType = "INCOMING"
    description: str | None = Field(default=None, max_length=1000)
    criteria: list[TemplateCriterionInput] = Field(min_length=1)
    mandatory_remarks: bool = False
    requires_evidence: bool = False


class NewTemplateVersionRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    material_grade_id: uuid.UUID | None = None
    inspection_type: ExtendedInspectionType | None = None
    description: str | None = Field(default=None, max_length=1000)
    criteria: list[TemplateCriterionInput] = Field(min_length=1)
    mandatory_remarks: bool | None = None
    requires_evidence: bool | None = None


class InspectionTemplateDTO(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    version_num: int
    material_grade_id: uuid.UUID | None
    grade_name: str | None
    inspection_type: str
    description: str | None
    criteria: list[dict[str, Any]]
    mandatory_remarks: bool
    requires_evidence: bool
    is_active: bool
    created_at: str


# ---------------------------------------------------------------------------
# Enhanced Inspections
# ---------------------------------------------------------------------------


class DimensionalCheckInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=24)
    measured_unit: str | None = Field(default=None, max_length=24)
    expected: str | None = None
    lower_tol: str | None = None
    upper_tol: str | None = None
    measured: str | None = None
    required: bool = True
    inclusive: bool = True


class CreateQualityInspectionRequest(BaseModel):
    material_item_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None
    quarantine_lot_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None
    inspection_type: ExtendedInspectionType = "INCOMING"
    decision: ExtendedInspectionDecision
    inspection_date: date
    checks: list[DimensionalCheckInput] = Field(default_factory=list)
    remarks: str | None = Field(default=None, max_length=2000)
    corrective_action_ref: str | None = Field(default=None, max_length=120)
    supersedes_inspection_id: uuid.UUID | None = None
    document_ids: list[uuid.UUID] = Field(default_factory=list)


class InspectionEvidenceDocDTO(BaseModel):
    id: uuid.UUID
    code: str | None
    certificate_number: str | None
    document_type: str
    revision: int
    checksum_sha256: str | None
    verification_status: str
    original_filename: str | None


class QualityInspectionDTO(BaseModel):
    id: uuid.UUID
    code: str
    batch_id: uuid.UUID | None
    batch_code: str | None
    material_item_id: uuid.UUID | None
    material_code: str | None
    quarantine_lot_id: uuid.UUID | None
    template_id: uuid.UUID | None
    template_code: str | None
    template_version: int | None
    inspector_user_id: uuid.UUID | None
    inspector_name: str | None
    inspection_date: str
    inspection_type: str
    result: str
    evaluation_status: str | None
    measurements: dict[str, Any] | None
    expected_specs: dict[str, Any] | None
    corrective_action_ref: str | None
    remarks: str | None
    supersedes_inspection_id: uuid.UUID | None
    linked_document_ids: list[uuid.UUID] = Field(default_factory=list)
    linked_documents: list[InspectionEvidenceDocDTO] = Field(default_factory=list)
    recorded_at: str


# ---------------------------------------------------------------------------
# Documents & Certificates
# ---------------------------------------------------------------------------


class DocumentLinkInput(BaseModel):
    batch_id: uuid.UUID | None = None
    material_item_id: uuid.UUID | None = None
    inspection_id: uuid.UUID | None = None


class DocumentLinkDTO(BaseModel):
    id: uuid.UUID
    batch_id: uuid.UUID | None
    batch_code: str | None
    material_item_id: uuid.UUID | None
    material_code: str | None
    inspection_id: uuid.UUID | None
    inspection_code: str | None
    linked_at: str


class MetadataMismatchDTO(BaseModel):
    code: str
    severity: Literal["WARNING", "ERROR"]
    field: str
    message: str
    certificate_value: str | None
    record_value: str | None


class DocumentDTO(BaseModel):
    id: uuid.UUID
    code: str | None
    certificate_number: str | None
    document_type: str
    issuing_org: str | None
    supplier_id: uuid.UUID | None
    supplier_name: str | None
    manufacturer: str | None
    heat_number: str | None
    batch_number: str | None
    material_grade_id: uuid.UUID | None
    grade_name: str | None
    specification: str | None
    original_filename: str | None
    file_size_bytes: int | None
    mime_type: str | None
    checksum_sha256: str | None
    issue_date: str | None
    expiry_date: str | None
    verification_status: str
    verified_by_name: str | None
    verified_at: str | None
    revocation_reason: str | None
    superseded_by_id: uuid.UUID | None
    revision: int
    is_confidential_financial: bool
    test_data: dict[str, Any] | None
    uploaded_at: str | None
    uploaded_by_name: str | None
    remarks: str | None
    source: Literal["DIRECT", "INHERITED_BATCH"] | None = None
    links: list[DocumentLinkDTO] = Field(default_factory=list)
    mismatches: list[MetadataMismatchDTO] = Field(default_factory=list)


class VerifyDocumentRequest(BaseModel):
    decision: Literal["VERIFIED", "REJECTED"]
    remarks: str | None = Field(default=None, max_length=1000)


class RevokeDocumentRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ChecksumVerifyDTO(BaseModel):
    document_id: uuid.UUID
    stored_checksum_sha256: str | None
    computed_checksum_sha256: str | None
    integrity_ok: bool
    integrity_note: str


# ---------------------------------------------------------------------------
# Non-Conformance Reports (NCR)
# ---------------------------------------------------------------------------


class CreateNcrRequest(BaseModel):
    material_item_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None
    inspection_id: uuid.UUID | None = None
    problem_category: str = Field(min_length=2, max_length=80)
    description: str = Field(min_length=5, max_length=2000)
    affected_qty: Decimal | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=16)
    severity: NcrSeverity = "MEDIUM"
    responsible_user_id: uuid.UUID | None = None
    target_date: date | None = None
    disposition_decision: NcrDisposition | None = None
    blocks_production: bool = True


class UpdateNcrRequest(BaseModel):
    version: int = Field(ge=1)
    status: (
        Literal["UNDER_REVIEW", "CORRECTIVE_ACTION", "AWAITING_REINSPECTION", "RESOLVED"] | None
    ) = None
    severity: NcrSeverity | None = None
    responsible_user_id: uuid.UUID | None = None
    corrective_action: str | None = Field(default=None, max_length=2000)
    target_date: date | None = None
    disposition_decision: NcrDisposition | None = None
    blocks_production: bool | None = None


class CloseNcrRequest(BaseModel):
    version: int = Field(ge=1)
    resolution: str = Field(min_length=5, max_length=2000)
    disposition_decision: NcrDisposition | None = None


class NcrDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_item_id: uuid.UUID | None
    material_code: str | None
    batch_id: uuid.UUID | None
    batch_code: str | None
    inspection_id: uuid.UUID | None
    inspection_code: str | None
    problem_category: str
    description: str
    affected_qty: str | None
    unit: str | None
    severity: str
    responsible_user_id: uuid.UUID | None
    responsible_name: str | None
    corrective_action: str | None
    target_date: str | None
    disposition_decision: str | None
    resolution: str | None
    blocks_production: bool
    status: str
    closed_by_name: str | None
    closed_at: str | None
    created_at: str
    version: int


# ---------------------------------------------------------------------------
# Quality Dashboard & Queues
# ---------------------------------------------------------------------------


class QualityDashboardDTO(BaseModel):
    pending_items_count: int
    pending_batches_count: int
    on_hold_items_count: int
    quarantined_lots_open: int
    quarantined_qty_by_unit: dict[str, str]
    rejected_items_count: int
    rejected_qty_by_unit: dict[str, str]
    open_ncrs_count: int
    blocking_ncrs_count: int
    certificates_pending_verification: int
    certificates_verified: int
    certificates_expiring_soon: int
    certificates_expired: int
    recent_inspections: list[QualityInspectionDTO]


class PendingQualityItemDTO(BaseModel):
    target_type: Literal["ITEM", "BATCH"]
    target_id: uuid.UUID
    code: str
    batch_code: str
    heat_number: str | None
    grade_name: str
    shape_type: str | None
    received_date: str
    quality_disposition: str
    quantity: str
    unit: str


class RejectedMaterialDTO(BaseModel):
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    grade_name: str
    heat_number: str | None
    rejected_qty: str
    unit: str
    quality_disposition: str
    latest_disposition_action: str | None
    warehouse_name: str | None
    storage_location_id: uuid.UUID | None
    storage_location_code: str | None
    allocated_cost_inr: str | None
    version: int
