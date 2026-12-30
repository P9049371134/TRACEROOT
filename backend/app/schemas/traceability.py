"""Pydantic schemas for Phase 1E.2 material genealogy, traceability, timeline & recall."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

GraphNodeType = Literal[
    "SUPPLIER",
    "MATERIAL_BATCH",
    "RAW_MATERIAL",
    "MATERIAL_ITEM",
    "MANUFACTURING_OPERATION",
    "CUTTING_OPERATION",
    "COMPONENT",
    "REUSABLE_REMNANT",
    "SCRAP",
    "QUARANTINE",
    "INSPECTION",
    "CERTIFICATE",
    "NCR",
    "PRODUCT",
    "PRODUCT_INSTANCE",
    "ASSEMBLY",
]

EdgeCategory = Literal["RECEIPT", "TRANSFORMATION", "EVIDENCE", "QUALITY", "ASSEMBLY"]

GraphEdgeType = Literal[
    "SUPPLIED_BY",
    "RECEIVED_IN_BATCH",
    "DERIVED_FROM",
    "CONSUMED_BY",
    "PRODUCED_BY",
    "REMNANT_OF",
    "SCRAPPED_FROM",
    "INSPECTED_BY",
    "CERTIFIED_BY",
    "AFFECTED_BY_NCR",
    "INSTALLED_IN",
    "REMOVED_FROM",
    "REPLACED_BY",
]


class GraphNodeDTO(BaseModel):
    id: str  # e.g. "item:<uuid>", "batch:<uuid>"
    entity_type: GraphNodeType
    entity_id: uuid.UUID
    label: str  # Display code (e.g. MAT-000001)
    subtitle: str | None = None
    shape_type: str | None = None
    grade_name: str | None = None
    dimensions_label: str | None = None
    quantity: str | None = None
    unit: str | None = None
    quality_status: str | None = None
    stock_status: str | None = None
    is_root: bool = False
    provenance_label: str | None = None  # e.g. DIRECT, INHERITED_BATCH, INHERITED_ANCESTOR
    route_href: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class GraphEdgeDTO(BaseModel):
    id: str
    source: str
    target: str
    edge_type: GraphEdgeType
    category: EdgeCategory
    label: str
    depth: int = 1
    metadata: dict[str, Any] = Field(default_factory=dict)


class GenealogyGraphDTO(BaseModel):
    root_entity_type: str
    root_entity_id: uuid.UUID
    root_code: str
    direction: Literal["forward", "reverse", "both"]
    max_depth: int
    node_limit: int
    truncated: bool = False
    depth_limit_reached: bool = False
    node_limit_reached: bool = False
    cycle_detected: bool = False
    has_multi_input_uncertainty: bool = False
    incomplete_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    nodes: list[GraphNodeDTO]
    edges: list[GraphEdgeDTO]


class TreeNodeDTO(BaseModel):
    id: str
    entity_type: GraphNodeType
    entity_id: uuid.UUID
    code: str
    label: str
    relationship_label: str | None = None
    quality_status: str | None = None
    stock_status: str | None = None
    quantity: str | None = None
    unit: str | None = None
    has_children: bool = False
    route_href: str | None = None


class TimelineEventDTO(BaseModel):
    event_id: str
    event_type: str
    timestamp_utc: str
    timestamp_local: str
    actor_name: str | None = None
    reference_code: str | None = None
    quantity: str | None = None
    unit: str | None = None
    summary: str
    entity_type: str
    entity_id: uuid.UUID | None = None


class SearchHitDTO(BaseModel):
    entity_type: str
    entity_id: uuid.UUID
    code: str
    title: str
    subtitle: str | None = None
    status: str | None = None
    route_href: str


class TraceabilitySearchResponse(BaseModel):
    query: str
    total_hits: int
    groups: dict[str, list[SearchHitDTO]]


class RecallBatchOptionDTO(BaseModel):
    batch_id: uuid.UUID
    batch_code: str
    heat_number: str
    supplier_id: uuid.UUID | None
    supplier_name: str | None
    grade_name: str
    received_date: str


class RecallAffectedItemDTO(BaseModel):
    material_item_id: uuid.UUID
    material_code: str
    batch_code: str
    heat_number: str
    grade_name: str
    shape_type: str
    impact_class: Literal["CONFIRMED_DIRECT", "POTENTIALLY_AFFECTED", "AMBIGUOUS_MULTI_INPUT"]
    depth: int
    quality_status: str
    stock_status: str
    available_qty: str
    reserved_qty: str
    issued_qty: str
    quarantined_qty: str
    rejected_qty: str
    scrapped_qty: str
    consumed_qty: str
    unit: str


class RecallAffectedProductDTO(BaseModel):
    assignment_id: uuid.UUID
    product_id: uuid.UUID
    product_code: str
    product_name: str
    serial_number: str | None
    material_item_id: uuid.UUID
    material_code: str
    position_label: str
    assignment_status: str
    is_current: bool
    installed_at: str | None
    removed_at: str | None


class RecallImpactRequest(BaseModel):
    source_type: Literal[
        "SUPPLIER",
        "SUPPLIER_LOT",
        "HEAT_NUMBER",
        "MATERIAL_BATCH",
        "MATERIAL_ITEM",
        "CERTIFICATE",
        "NCR",
    ]
    source_id: uuid.UUID | None = None
    source_value: str | None = None
    selected_batch_id: uuid.UUID | None = None
    max_depth: int = Field(default=12, ge=1, le=32)
    max_nodes: int = Field(default=250, ge=10, le=1000)


class RecallImpactResponse(BaseModel):
    source_type: str
    source_label: str
    read_only_notice: str = (
        "READ-ONLY IMPACT ANALYSIS: No inventory, quality, product, or supplier "
        "records were modified."
    )
    ambiguous_heat_number: bool = False
    matching_batches: list[RecallBatchOptionDTO] = Field(default_factory=list)
    has_multi_input_uncertainty: bool = False
    truncated: bool = False
    depth_limit_reached: bool = False
    node_limit_reached: bool = False
    cycle_detected: bool = False
    incomplete_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary_counts: dict[str, int]
    stock_totals_by_unit: dict[str, dict[str, str]]
    affected_items: list[RecallAffectedItemDTO]
    affected_products: list[RecallAffectedProductDTO]
    quality_records: list[dict[str, Any]]
    graph: GenealogyGraphDTO | None = None


class IntegrityIssueDTO(BaseModel):
    check_type: str
    severity: Literal["WARNING", "CRITICAL"]
    entity_type: str
    entity_id: uuid.UUID
    message: str


class GenealogyIntegrityReportDTO(BaseModel):
    generated_at: str
    edges_checked: int
    is_healthy: bool
    issue_count: int
    issues: list[IntegrityIssueDTO]


ExplorerCategory = Literal[
    "all",
    "raw",
    "batches",
    "components",
    "remnants",
    "finished_products",
    "consumed",
    "quarantined",
    "rejected",
]


class ExplorerSummaryDTO(BaseModel):
    all_materials: int
    raw_materials: int
    batches: int
    components: int
    remnants: int
    finished_products: int
    consumed: int
    quarantined: int
    rejected: int


class ExplorerItemDTO(BaseModel):
    entity_type: Literal["MATERIAL_ITEM", "MATERIAL_BATCH", "PRODUCT_INSTANCE"]
    entity_id: uuid.UUID
    code: str
    description: str
    material_type: str
    shape_type: str | None = None
    grade_name: str | None = None
    dimensions: str | None = None
    geometry_json: dict[str, Any] | None = None
    length_mm: float | None = None
    width_mm: float | None = None
    diameter_mm: float | None = None
    inner_diameter_mm: float | None = None
    thickness_mm: float | None = None
    batch_code: str | None = None
    heat_number: str | None = None
    status: str
    quality_status: str
    storage_location: str | None = None
    is_demo: bool = False
    has_lineage: bool = False
    created_date: str | None = None
    detail_href: str
    recall_href: str | None = None


class TraceabilityExplorerResponse(BaseModel):
    category: ExplorerCategory
    sample_filter: Literal["all", "sample", "operational"]
    summary: ExplorerSummaryDTO
    items: list[ExplorerItemDTO]
    total: int
    page: int
    page_size: int
