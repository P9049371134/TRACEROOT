"""Pydantic schemas for Phase 1E.4B Products, Versioned BOMs, Assembly & Component History."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

BomStatusLiteral = Literal["DRAFT", "IN_REVIEW", "APPROVED", "SUPERSEDED", "ARCHIVED"]
AssemblyWoStatusLiteral = Literal[
    "DRAFT",
    "PLANNED",
    "APPROVED",
    "IN_PROGRESS",
    "AWAITING_INSPECTION",
    "COMPLETED",
    "CANCELLED",
]


# ---------------------------------------------------------------------------
# Product Master
# ---------------------------------------------------------------------------


class CreateProductRequest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    product_type: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    customer_id: uuid.UUID | None = None
    work_order_ref: str | None = Field(default=None, max_length=120)
    drawing_number: str | None = Field(default=None, max_length=120)
    engineering_revision: str = Field(default="A", min_length=1, max_length=32)
    unit: str = Field(default="pcs", min_length=1, max_length=16)
    expected_weight_kg: Decimal | None = Field(default=None, gt=0)
    quality_requirements: str | None = Field(default=None, max_length=2000)
    start_date: date | None = None
    remarks: str | None = Field(default=None, max_length=2000)


class UpdateProductRequest(BaseModel):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    product_type: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    customer_id: uuid.UUID | None = None
    work_order_ref: str | None = Field(default=None, max_length=120)
    drawing_number: str | None = Field(default=None, max_length=120)
    engineering_revision: str | None = Field(default=None, min_length=1, max_length=32)
    unit: str | None = Field(default=None, min_length=1, max_length=16)
    expected_weight_kg: Decimal | None = Field(default=None, gt=0)
    quality_requirements: str | None = Field(default=None, max_length=2000)
    remarks: str | None = Field(default=None, max_length=2000)


class ProductDTO(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None
    product_type: str
    customer_id: uuid.UUID | None
    customer_name: str | None
    work_order_ref: str | None
    drawing_number: str | None
    engineering_revision: str
    unit: str
    expected_weight_kg: str | None
    quality_requirements: str | None
    start_date: str | None
    status: str
    is_archived: bool
    is_demo: bool
    approved_bom_code: str | None = None
    approved_bom_id: uuid.UUID | None = None
    bom_count: int = 0
    instance_count: int = 0
    remarks: str | None
    version: int
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# Versioned Bill of Materials (BOM)
# ---------------------------------------------------------------------------


class BomItemInput(BaseModel):
    component_name: str = Field(min_length=1, max_length=200)
    component_ref: str | None = Field(default=None, max_length=120)
    required_qty: Decimal = Field(gt=0)
    unit: str = Field(default="pcs", min_length=1, max_length=16)
    material_grade_id: uuid.UUID | None = None
    sub_product_id: uuid.UUID | None = None
    shape_type: str | None = Field(default=None, max_length=32)
    required_length_mm: Decimal | None = Field(default=None, gt=0)
    required_width_mm: Decimal | None = Field(default=None, gt=0)
    required_thickness_mm: Decimal | None = Field(default=None, gt=0)
    required_diameter_mm: Decimal | None = Field(default=None, gt=0)
    required_inner_diameter_mm: Decimal | None = Field(default=None, gt=0)
    tolerance_mm: Decimal | None = Field(default=None, ge=0)
    drawing_ref: str | None = Field(default=None, max_length=120)
    required_quality: Literal["PENDING", "PASSED", "CONDITIONAL"] = "PASSED"
    certificate_required: bool = False
    installation_position: str | None = Field(default=None, max_length=160)
    is_optional: bool = False
    alt_material_grade_ids: list[uuid.UUID] = Field(default_factory=list)
    schematic_x_mm: Decimal | None = None
    schematic_y_mm: Decimal | None = None
    schematic_rot_deg: Decimal | None = None
    notes: str | None = Field(default=None, max_length=1000)


class CreateBomRevisionRequest(BaseModel):
    product_id: uuid.UUID
    revision_label: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=2000)
    items: list[BomItemInput] = Field(default_factory=list)


class UpdateBomRevisionRequest(BaseModel):
    expected_version: int = Field(ge=1)
    revision_label: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=2000)
    items: list[BomItemInput] | None = None


class BomItemDTO(BaseModel):
    id: uuid.UUID
    line_number: int
    component_name: str
    component_ref: str | None
    required_qty: str
    unit: str
    material_grade_id: uuid.UUID | None
    material_grade_name: str | None
    sub_product_id: uuid.UUID | None
    sub_product_code: str | None
    sub_product_name: str | None
    shape_type: str | None
    required_length_mm: str | None
    required_width_mm: str | None
    required_thickness_mm: str | None
    required_diameter_mm: str | None
    required_inner_diameter_mm: str | None
    tolerance_mm: str | None
    drawing_ref: str | None
    required_quality: str
    certificate_required: bool
    installation_position: str | None
    is_optional: bool
    alt_material_grade_ids: list[str] = Field(default_factory=list)
    schematic_x_mm: str | None
    schematic_y_mm: str | None
    schematic_rot_deg: str | None
    notes: str | None


class BomRevisionDTO(BaseModel):
    id: uuid.UUID
    code: str
    product_id: uuid.UUID
    product_code: str
    product_name: str
    revision_number: int
    revision_label: str
    status: str
    notes: str | None
    superseded_by_id: uuid.UUID | None
    approved_by_name: str | None
    approved_at: str | None
    is_demo: bool
    version: int
    items: list[BomItemDTO] = Field(default_factory=list)
    created_at: str
    updated_at: str


class BomCompareLineDTO(BaseModel):
    key: str
    change_type: Literal["ADDED", "REMOVED", "MODIFIED", "UNCHANGED"]
    component_name: str
    rev_a_qty: str | None = None
    rev_b_qty: str | None = None
    rev_a_grade: str | None = None
    rev_b_grade: str | None = None
    differences: list[str] = Field(default_factory=list)


class BomCompareResponse(BaseModel):
    bom_a_code: str
    bom_b_code: str
    lines: list[BomCompareLineDTO]


# ---------------------------------------------------------------------------
# Availability / Shortage Check
# ---------------------------------------------------------------------------


class BomAvailabilityCandidateDTO(BaseModel):
    material_item_id: uuid.UUID
    code: str
    description: str
    grade_name: str
    match_type: Literal["EXACT_GRADE", "APPROVED_ALTERNATIVE"]
    shape_type: str
    dimensions_label: str | None
    available_qty: str
    unit: str
    quality_status: str
    batch_code: str
    heat_number: str
    certificate_count: int
    is_demo: bool


class BomAvailabilityLineDTO(BaseModel):
    bom_item_id: uuid.UUID
    line_number: int
    component_name: str
    component_ref: str | None
    material_grade_name: str | None
    required_qty_per_unit: str
    total_required_qty: str
    unit: str
    available_matching_qty: str
    shortage_qty: str
    is_optional: bool
    is_satisfied: bool
    sub_product_code: str | None = None
    block_reasons: list[str] = Field(default_factory=list)
    matching_candidates: list[BomAvailabilityCandidateDTO] = Field(default_factory=list)


class BomAvailabilityResponse(BaseModel):
    bom_revision_id: uuid.UUID
    bom_code: str
    product_code: str
    target_quantity: int
    all_required_available: bool
    shortage_line_count: int
    lines: list[BomAvailabilityLineDTO]


# ---------------------------------------------------------------------------
# Assembly Work Orders & Product Instances
# ---------------------------------------------------------------------------


class CreateAssemblyWorkOrderRequest(BaseModel):
    product_id: uuid.UUID
    bom_revision_id: uuid.UUID
    target_quantity: int = Field(default=1, ge=1, le=500)
    customer_id: uuid.UUID | None = None
    production_ref: str | None = Field(default=None, max_length=120)
    planned_start_date: date | None = None
    planned_end_date: date | None = None
    remarks: str | None = Field(default=None, max_length=2000)


class CancelAssemblyWoRequest(BaseModel):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=1000)


class ProductAssignmentDTO(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_instance_id: uuid.UUID | None
    bom_item_id: uuid.UUID | None
    bom_component_name: str | None = None
    material_item_id: uuid.UUID
    material_code: str
    material_description: str
    grade_name: str
    batch_code: str
    heat_number: str
    shape_type: str
    dimensions_label: str | None
    position_label: str
    installation_ref: str | None
    quantity: str
    unit: str
    is_serialized: bool
    status: str
    quality_status: str
    unit_cost_snapshot: str | None = None
    total_cost_snapshot: str | None = None
    installed_at: str | None
    removed_at: str | None
    removal_reason: str | None
    quarantine_lot_id: uuid.UUID | None
    is_demo: bool
    version: int


class AssignmentHistoryDTO(BaseModel):
    id: uuid.UUID
    assignment_id: uuid.UUID
    product_code: str
    serial_number: str | None
    material_code: str
    position_label: str
    from_status: str | None
    to_status: str
    replaced_by_material_code: str | None
    actor_name: str | None
    notes: str | None
    recorded_at: str


class ProductCostSummaryDTO(BaseModel):
    cost_basis: str = "MATERIAL_ONLY_EXACT_PAISE"
    cost_status: Literal["KNOWN", "PARTIAL", "UNKNOWN"]
    known_material_cost_inr: str | None = None
    installed_component_count: int
    components_with_known_cost: int
    components_with_unknown_cost: int
    note: str = (
        "Material-only cost from installed component snapshots. "
        "Labour, overhead, and machining costs are excluded. "
        "Consumed parent sheets are NOT double-counted."
    )


class ProductInstanceDTO(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    product_code: str
    product_name: str
    bom_revision_id: uuid.UUID | None
    bom_code: str | None
    bom_revision_label: str | None
    assembly_work_order_id: uuid.UUID | None
    assembly_work_order_code: str | None
    serial_number: str
    status: str
    quality_disposition: str
    assembly_date: str | None
    completed_at: str | None
    ready_for_dispatch_at: str | None
    active_component_count: int = 0
    required_bom_line_count: int = 0
    missing_required_lines: list[str] = Field(default_factory=list)
    blocking_ncr_count: int = 0
    held_component_count: int = 0
    held_component_warnings: list[str] = Field(default_factory=list)
    dispatch_blocked: bool = False
    dispatch_hold_flagged: bool = False
    is_demo: bool
    version: int
    cost_summary: ProductCostSummaryDTO | None = None
    assignments: list[ProductAssignmentDTO] = Field(default_factory=list)
    created_at: str
    updated_at: str


class AssemblyWorkOrderDTO(BaseModel):
    id: uuid.UUID
    code: str
    product_id: uuid.UUID
    product_code: str
    product_name: str
    bom_revision_id: uuid.UUID
    bom_code: str
    bom_revision_label: str
    customer_id: uuid.UUID | None
    customer_name: str | None
    production_ref: str | None
    target_quantity: int
    completed_quantity: int
    status: str
    planned_start_date: str | None
    planned_end_date: str | None
    approved_by_name: str | None
    approved_at: str | None
    started_at: str | None
    completed_at: str | None
    cancelled_reason: str | None
    is_demo: bool
    remarks: str | None
    version: int
    instances: list[ProductInstanceDTO] = Field(default_factory=list)
    created_at: str
    updated_at: str


class InstallComponentRequest(BaseModel):
    material_item_id: uuid.UUID
    bom_item_id: uuid.UUID | None = None
    position_label: str = Field(min_length=1, max_length=160)
    installation_ref: str | None = Field(default=None, max_length=120)
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    idempotency_key: str = Field(min_length=8, max_length=128)
    expected_item_version: int = Field(ge=1)
    expected_instance_version: int = Field(ge=1)
    allow_approved_alternative: bool = False
    remarks: str | None = Field(default=None, max_length=1000)


class RemoveComponentRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)
    quarantine_location_id: uuid.UUID | None = None
    expected_assignment_version: int = Field(ge=1)
    expected_instance_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)


class ReplaceComponentRequest(BaseModel):
    new_material_item_id: uuid.UUID
    new_quantity: Decimal = Field(default=Decimal("1"), gt=0)
    reason: str = Field(min_length=3, max_length=1000)
    quarantine_location_id: uuid.UUID | None = None
    expected_assignment_version: int = Field(ge=1)
    expected_new_item_version: int = Field(ge=1)
    expected_instance_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=8, max_length=128)
    allow_approved_alternative: bool = False


class InspectProductInstanceRequest(BaseModel):
    inspection_type: Literal["FINAL_INSPECTION", "VISUAL", "DIMENSIONAL", "REINSPECTION"] = (
        "FINAL_INSPECTION"
    )
    decision: Literal["PASS", "CONDITIONAL", "FAIL"]
    remarks: str | None = Field(default=None, max_length=2000)
    measurements: dict[str, Any] | None = None
    inspection_date: date | None = None


class AssemblySchematicPartDTO(BaseModel):
    key: str
    label: str
    bom_item_id: uuid.UUID | None = None
    material_item_id: uuid.UUID | None = None
    material_code: str | None = None
    shape_type: str
    x_mm: float
    y_mm: float
    rotation_deg: float
    width_mm: float
    height_mm: float
    diameter_mm: float | None = None
    inner_diameter_mm: float | None = None
    status: Literal["INSTALLED", "PLANNED", "MISSING", "REMOVED"]
    quality_status: str | None = None
    grade_name: str | None = None


class AssemblyVisualizationDTO(BaseModel):
    product_instance_id: uuid.UUID
    serial_number: str
    product_code: str
    product_name: str
    bom_code: str | None
    disclaimer: str = (
        "2D schematic assembly view derived from stored BOM positions and parametric part shapes. "
        "This is NOT a 3D CAD model, mechanical fit check, or interference simulation."
    )
    bom_tree: list[dict[str, Any]]
    graph_nodes: list[dict[str, Any]]
    graph_edges: list[dict[str, Any]]
    schematic_parts: list[AssemblySchematicPartDTO]
