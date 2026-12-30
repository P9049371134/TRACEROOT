"""Pydantic schemas for Phase 1E.3 QR/Data Matrix identifiers, labels, scans & public verify."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

TargetTypeLiteral = Literal[
    "MATERIAL_BATCH",
    "MATERIAL_ITEM",
    "PRODUCT",
    "PRODUCT_INSTANCE",
    "ASSEMBLY",
]
CodeFormatLiteral = Literal["QR", "DATA_MATRIX"]
PayloadModeLiteral = Literal["INTERNAL", "PUBLIC_URL", "LEGACY"]
ErrorLevelLiteral = Literal["L", "M", "Q", "H"]
LabelLayoutModeLiteral = Literal["AUTO", "VERTICAL", "HORIZONTAL", "CODE_ONLY"]
PrinterDpiLiteral = Literal[203, 300, 600]


class CreateIdentifierRequest(BaseModel):
    target_type: TargetTypeLiteral
    target_id: uuid.UUID
    code_format: CodeFormatLiteral = "QR"
    payload_mode: PayloadModeLiteral = "INTERNAL"
    legacy_payload: str | None = Field(default=None, max_length=255)


class IdentifierDTO(BaseModel):
    id: uuid.UUID
    human_code: str | None
    target_type: str
    target_id: uuid.UUID
    target_display_code: str
    code_format: str
    payload_mode: str
    payload: str
    legacy_payload: str | None
    public_token: str | None
    status: str
    label_revision: int
    is_published: bool
    published_at: str | None
    public_display_name: str | None
    public_notes: str | None
    replaced_by_id: uuid.UUID | None
    revoked_at: str | None
    revocation_reason: str | None
    warnings: list[str] = Field(default_factory=list)
    created_at: str


class RevokeIdentifierRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ReplaceIdentifierRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    code_format: CodeFormatLiteral | None = None
    payload_mode: PayloadModeLiteral | None = None


class PublishIdentifierRequest(BaseModel):
    is_published: bool
    public_display_name: str | None = Field(default=None, max_length=200)
    public_notes: str | None = Field(default=None, max_length=1000)


class LabelTemplateCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    template_category: str = Field(default="SHEET", max_length=40)
    code_format: CodeFormatLiteral = "QR"
    width_mm: float = Field(gt=5, le=300)
    height_mm: float = Field(gt=5, le=300)
    symbol_size_mm: float = Field(gt=5, le=200)
    margin_mm: float = Field(default=2.0, ge=0, le=50)
    font_size_pt: float = Field(default=8.0, ge=4, le=36)
    alignment: Literal["LEFT", "CENTER", "RIGHT"] = "LEFT"
    orientation: Literal["LANDSCAPE", "PORTRAIT"] = "LANDSCAPE"
    layout_mode: LabelLayoutModeLiteral = "AUTO"
    show_border: bool = True
    fields: list[str] = Field(default_factory=list)


class LabelTemplateUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    template_category: str | None = Field(default=None, max_length=40)
    code_format: CodeFormatLiteral | None = None
    width_mm: float | None = Field(default=None, gt=5, le=300)
    height_mm: float | None = Field(default=None, gt=5, le=300)
    symbol_size_mm: float | None = Field(default=None, gt=5, le=200)
    margin_mm: float | None = Field(default=None, ge=0, le=50)
    font_size_pt: float | None = Field(default=None, ge=4, le=36)
    alignment: Literal["LEFT", "CENTER", "RIGHT"] | None = None
    orientation: Literal["LANDSCAPE", "PORTRAIT"] | None = None
    layout_mode: LabelLayoutModeLiteral | None = None
    show_border: bool | None = None
    fields: list[str] | None = None


class LabelPreviewRequest(BaseModel):
    identifier_id: uuid.UUID | None = None
    code_format: CodeFormatLiteral = "QR"
    width_mm: float = Field(default=75.0, gt=5, le=300)
    height_mm: float = Field(default=50.0, gt=5, le=300)
    symbol_size_mm: float = Field(default=30.0, gt=5, le=200)
    margin_mm: float = Field(default=2.0, ge=0, le=50)
    font_size_pt: float = Field(default=8.0, ge=4, le=36)
    layout_mode: LabelLayoutModeLiteral = "AUTO"
    show_border: bool = True
    fields: list[str] = Field(default_factory=list)
    dpi: PrinterDpiLiteral = 300
    sample_values: dict[str, str] | None = None


class LabelPreviewLineDTO(BaseModel):
    field_key: str
    text: str
    x_mm: float
    y_top_mm: float
    baseline_mm: float
    font_size_pt: float
    bold: bool
    align: Literal["left", "center", "right"]


class LabelPreviewResponse(BaseModel):
    is_valid: bool
    is_sample: bool
    payload_preview: str
    code_format: str
    resolved_layout: str
    width_mm: float
    height_mm: float
    margin_mm: float
    symbol_x_mm: float
    symbol_y_mm: float
    symbol_size_mm: float
    symbol_svg: str
    module_count: int
    quiet_zone_modules: int
    total_modules: int
    module_size_mm: float
    dots_per_module: float
    dpi: int
    effective_font_pt: float
    lines: list[LabelPreviewLineDTO]
    errors: list[str]
    warnings: list[str]
    recommendations: list[str]


class LabelTemplateDTO(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    template_category: str
    code_format: str
    width_mm: float
    height_mm: float
    symbol_size_mm: float
    margin_mm: float
    font_size_pt: float
    alignment: str
    orientation: str
    show_border: bool
    fields: list[str]
    is_active: bool
    created_at: str


class BulkExportRequest(BaseModel):
    identifier_ids: list[uuid.UUID] = Field(default_factory=list)
    material_item_ids: list[uuid.UUID] = Field(default_factory=list)
    batch_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None
    export_format: Literal["pdf", "zip_svg", "zip_png"] = "pdf"
    code_format: CodeFormatLiteral = "QR"
    width_mm: float = Field(default=75.0, gt=5, le=300)
    height_mm: float = Field(default=50.0, gt=5, le=300)
    symbol_size_mm: float = Field(default=26.0, gt=5, le=200)
    margin_mm: float = Field(default=2.5, ge=0, le=50)
    font_size_pt: float = Field(default=8.0, ge=4, le=36)
    layout_mode: LabelLayoutModeLiteral = "AUTO"
    fields: list[str] | None = None
    dpi: PrinterDpiLiteral = 300
    cols: int = Field(default=2, ge=1, le=10)
    rows: int = Field(default=5, ge=1, le=20)
    copy_count: int = Field(default=1, ge=1, le=20)
    start_position: int = Field(default=1, ge=1, le=200)
    show_border: bool = True


class ScanResolveRequest(BaseModel):
    raw_value: str = Field(min_length=1, max_length=512)
    scan_source: Literal["CAMERA", "WEBCAM", "USB_SCANNER", "MANUAL", "IMAGE_UPLOAD"] = "MANUAL"


class ScanResolveResponse(BaseModel):
    scan_event_id: uuid.UUID
    scan_result: Literal["VALID", "REVOKED", "REPLACED", "UNKNOWN", "UNPUBLISHED"]
    is_anomaly_flagged: bool = False
    warnings: list[str] = Field(default_factory=list)
    identifier: IdentifierDTO | None = None
    resolved_target: dict[str, Any] | None = None
    message: str


class ScanEventDTO(BaseModel):
    id: uuid.UUID
    qr_identifier_id: uuid.UUID | None
    identifier_code: str | None
    target_display_code: str | None
    scan_source: str
    scan_result: str
    is_public_scan: bool
    is_anomaly_flagged: bool
    review_notes: str | None
    actor_name: str | None
    scanned_at: str


class ReviewScanRequest(BaseModel):
    review_notes: str = Field(min_length=3, max_length=1000)


class PublicVerifyResponse(BaseModel):
    status: Literal["VERIFIED", "REVOKED", "REPLACED", "UNAVAILABLE"]
    verification_notice: str
    authenticity_disclaimer: str = (
        "This verification confirms the registered digital identifier only. "
        "Physical marking integrity and product authenticity require additional verification "
        "where applicable."
    )
    manufacturer_display_name: str | None = None
    component_code: str | None = None
    material_grade: str | None = None
    manufacturing_date: str | None = None
    quality_status: str | None = None
    certificate_summary: str | None = None
    public_notes: str | None = None
    last_updated: str | None = None
