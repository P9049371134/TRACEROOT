"""Pydantic schemas for Phase 1E.4A manual cutting operations, planning & remnants."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

CuttingMethodLiteral = Literal[
    "LASER",
    "PLASMA",
    "OXY_FUEL",
    "WATER_JET",
    "BAND_SAW",
    "SHEARING",
    "MANUAL",
    "OTHER",
]

PartShapeLiteral = Literal["RECTANGLE", "SQUARE", "CIRCLE", "RING", "TRIANGLE"]


class PlannedPartInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    reference: str | None = Field(default=None, max_length=80)
    shape_type: PartShapeLiteral
    x_mm: float = Field(ge=0, allow_inf_nan=False)
    y_mm: float = Field(ge=0, allow_inf_nan=False)
    rotation_deg: float = Field(default=0.0, ge=0, lt=360, allow_inf_nan=False)
    length_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    width_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    diameter_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    inner_diameter_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    base_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    height_mm: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    destination_warehouse_id: uuid.UUID | None = None
    destination_location_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=500)


class CreateCuttingOperationRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    input_material_item_id: uuid.UUID
    cutting_method: CuttingMethodLiteral = "LASER"
    kerf_width_mm: Decimal = Field(default=Decimal("0"), ge=0, le=50)
    edge_margin_mm: Decimal = Field(default=Decimal("0"), ge=0, le=500)
    part_spacing_mm: Decimal = Field(default=Decimal("0"), ge=0, le=500)
    min_remnant_area_mm2: Decimal | None = Field(default=None, ge=0)
    min_remnant_dim_mm: Decimal | None = Field(default=None, ge=0)
    production_ref: str | None = Field(default=None, max_length=120)
    reservation_id: uuid.UUID | None = None
    machine_ref: str | None = Field(default=None, max_length=120)
    drawing_revision_ref: str | None = Field(default=None, max_length=120)
    remarks: str | None = Field(default=None, max_length=1500)
    placements: list[PlannedPartInput] = Field(default_factory=list)


class UpdateCuttingPlanRequest(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=2, max_length=200)
    cutting_method: CuttingMethodLiteral | None = None
    kerf_width_mm: Decimal | None = Field(default=None, ge=0, le=50)
    edge_margin_mm: Decimal | None = Field(default=None, ge=0, le=500)
    part_spacing_mm: Decimal | None = Field(default=None, ge=0, le=500)
    min_remnant_area_mm2: Decimal | None = Field(default=None, ge=0)
    min_remnant_dim_mm: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = Field(default=None, max_length=1500)
    placements: list[PlannedPartInput] = Field(default_factory=list)


class ValidateLayoutRequest(BaseModel):
    auto_arrange: bool = False
    input_material_item_id: uuid.UUID
    kerf_width_mm: float = Field(default=0.0, ge=0, le=50)
    edge_margin_mm: float = Field(default=0.0, ge=0, le=500)
    part_spacing_mm: float = Field(default=0.0, ge=0, le=500)
    placements: list[PlannedPartInput] = Field(default_factory=list)
    min_remnant_area_mm2: float = Field(default=40000.0, ge=0)
    min_remnant_dim_mm: float = Field(default=100.0, ge=0)


class RemnantRegionDTO(BaseModel):
    geometry_json: dict[str, Any]
    area_mm2: str
    bbox_width_mm: str
    bbox_height_mm: str
    is_usable_remnant: bool


class LayoutValidationDTO(BaseModel):
    valid: bool
    errors: list[str]
    warnings: list[str]
    input_area_mm2: str
    component_area_mm2: str
    analytical_component_area_mm2: str | None = None
    polygonal_component_area_mm2: str | None = None
    approximation_delta_mm2: str | None = None
    kerf_loss_area_mm2: str
    reusable_remnant_area_mm2: str
    scrap_area_mm2: str
    discrepancy_area_mm2: str
    utilization_pct: str
    recoverable_pct: str
    curve_tolerance_mm: str | None = None
    kerf_model: str | None = None
    kerf_model_note: str | None = None
    remnant_regions: list[RemnantRegionDTO]
    placed_summary: list[dict[str, Any]]


class CuttingDiagnosticRowDTO(BaseModel):
    operation_id: uuid.UUID
    code: str
    status: str
    input_material_code: str | None = None
    stored_input_area_mm2: str | None = None
    stored_component_area_mm2: str | None = None
    stored_remnant_area_mm2: str | None = None
    stored_scrap_area_mm2: str | None = None
    stored_kerf_area_mm2: str | None = None
    stored_discrepancy_area_mm2: str | None = None
    recomputed_analytical_comp_area_mm2: str | None = None
    recomputed_polygonal_comp_area_mm2: str | None = None
    recomputed_approx_delta_mm2: str | None = None
    recomputed_partition_discrepancy_mm2: str | None = None
    recomputed_kerf_area_mm2: str | None = None
    recomputed_remnant_area_mm2: str | None = None
    recomputed_scrap_area_mm2: str | None = None
    unknown_input_cost_coerced_to_zero: bool = False
    diagnostic_status: Literal[
        "OK", "CURVE_APPROX_NOTICE", "DISCREPANCY_EXCEEDS_TOLERANCE", "NO_LAYOUT"
    ]
    notes: list[str] = Field(default_factory=list)


class CuttingDiagnosticsDTO(BaseModel):
    read_only_notice: str = (
        "READ-ONLY DIAGNOSTIC: Historical cutting operations were not modified."
    )
    total_completed_checked: int
    exceeding_tolerance_count: int
    unknown_cost_coercion_count: int
    items: list[CuttingDiagnosticRowDTO]


class CompleteCuttingRequest(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=128)
    expected_version: int = Field(ge=1)
    component_warehouse_id: uuid.UUID
    component_location_id: uuid.UUID
    remnant_warehouse_id: uuid.UUID | None = None
    remnant_location_id: uuid.UUID | None = None
    scrap_location_id: uuid.UUID | None = None
    min_remnant_area_mm2: float = Field(default=40000.0, ge=0)
    min_remnant_dim_mm: float = Field(default=100.0, ge=0)
    measured_scrap_weight_kg: Decimal | None = Field(default=None, gt=0)
    recoverable_scrap_value_inr: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = Field(default=None, max_length=1500)


class CancelCuttingRequest(BaseModel):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=1000)


class CuttingOutputDTO(BaseModel):
    id: uuid.UUID
    output_class: str
    component_name: str | None
    material_item_id: uuid.UUID | None
    material_code: str | None
    quantity: str
    unit: str
    output_area_mm2: str | None
    output_weight_kg: str | None
    allocated_cost_inr: str | None = None
    recoverable_value_inr: str | None = None
    scrap_classification: str | None = None
    disposal_status: str | None = None
    geometry_json: dict[str, Any] | None = None
    remarks: str | None = None


class CuttingOperationDTO(BaseModel):
    id: uuid.UUID
    code: str
    title: str | None
    status: str
    cutting_method: str
    layout_status: str
    is_demo: bool
    kerf_width_mm: str | None
    edge_margin_mm: str
    part_spacing_mm: str
    min_remnant_area_mm2: str | None = None
    min_remnant_dim_mm: str | None = None
    production_ref: str | None
    reservation_id: uuid.UUID | None
    machine_ref: str | None
    drawing_revision_ref: str | None
    input_material_item_id: uuid.UUID | None = None
    input_material_code: str | None = None
    input_batch_code: str | None = None
    input_grade_name: str | None = None
    input_heat_number: str | None = None
    input_dimensions_label: str | None = None
    input_shape_type: str | None = None
    input_length_mm: str | None = None
    input_width_mm: str | None = None
    input_diameter_mm: str | None = None
    input_thickness_mm: str | None = None
    input_geometry_json: dict[str, Any] | None = None
    input_area_mm2: str | None = None
    input_weight_kg: str | None = None
    component_output_area_mm2: str | None = None
    component_output_weight_kg: str | None = None
    remnant_area_mm2: str | None = None
    remnant_weight_kg: str | None = None
    scrap_area_mm2: str | None = None
    scrap_weight_kg: str | None = None
    process_loss_area_mm2: str | None = None
    process_loss_weight_kg: str | None = None
    discrepancy_area_mm2: str | None = None
    discrepancy_weight_kg: str | None = None
    utilization_pct: str | None = None
    layout_json: dict[str, Any] | None = None
    planned_outputs_json: list[dict[str, Any]] | None = None
    planned_preview: LayoutValidationDTO | None = None
    outputs: list[CuttingOutputDTO] = Field(default_factory=list)
    operator_name: str | None = None
    approved_by_name: str | None = None
    approved_at: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    cancelled_reason: str | None = None
    remarks: str | None = None
    version: int
    created_at: str
    updated_at: str


class OpenCutDTO(BaseModel):
    id: uuid.UUID
    code: str
    status: str


class EligibleMaterialDTO(BaseModel):
    open_plans: list[OpenCutDTO] = Field(default_factory=list)
    id: uuid.UUID
    code: str
    description: str | None = None
    batch_code: str
    grade_name: str
    heat_number: str | None = None
    shape_type: str
    material_category: str
    tracking_mode: str
    status: str
    quality_disposition: str
    effective_quality: str
    length_mm: str | None = None
    width_mm: str | None = None
    diameter_mm: str | None = None
    thickness_mm: str | None = None
    area_mm2: str | None = None
    weight_kg: str | None = None
    available_qty: str
    reserved_qty: str
    geometry_json: dict[str, Any] | None = None
    is_demo: bool
    warehouse_name: str | None = None
    location_code: str | None = None
    eligible: bool
    ineligible_reason: str | None = None


class EligibleMaterialsPageDTO(BaseModel):
    items: list[EligibleMaterialDTO]
    total: int
    page: int
    page_size: int
