export type GraphNodeType =
  | 'SUPPLIER'
  | 'MATERIAL_BATCH'
  | 'RAW_MATERIAL'
  | 'MATERIAL_ITEM'
  | 'MANUFACTURING_OPERATION'
  | 'CUTTING_OPERATION'
  | 'COMPONENT'
  | 'REUSABLE_REMNANT'
  | 'SCRAP'
  | 'QUARANTINE'
  | 'INSPECTION'
  | 'CERTIFICATE'
  | 'NCR'
  | 'PRODUCT'
  | 'PRODUCT_INSTANCE'
  | 'ASSEMBLY';

export type EdgeCategory = 'RECEIPT' | 'TRANSFORMATION' | 'EVIDENCE' | 'QUALITY' | 'ASSEMBLY';

export interface GraphNodeDTO {
  id: string;
  entity_type: GraphNodeType;
  entity_id: string;
  label: string;
  subtitle: string | null;
  shape_type: string | null;
  grade_name: string | null;
  dimensions_label: string | null;
  quantity: string | null;
  unit: string | null;
  quality_status: string | null;
  stock_status: string | null;
  is_root: boolean;
  provenance_label: string | null;
  route_href: string | null;
  metadata: Record<string, unknown>;
}

export interface GraphEdgeDTO {
  id: string;
  source: string;
  target: string;
  edge_type: string;
  category: EdgeCategory;
  label: string;
  depth: number;
  metadata: Record<string, unknown>;
}

export interface GenealogyGraphDTO {
  root_entity_type: string;
  root_entity_id: string;
  root_code: string;
  direction: 'forward' | 'reverse' | 'both';
  max_depth: number;
  node_limit: number;
  truncated: boolean;
  depth_limit_reached?: boolean;
  node_limit_reached?: boolean;
  incomplete_reasons?: string[];
  cycle_detected: boolean;
  has_multi_input_uncertainty: boolean;
  warnings: string[];
  nodes: GraphNodeDTO[];
  edges: GraphEdgeDTO[];
}

export interface TreeNodeDTO {
  id: string;
  entity_type: GraphNodeType;
  entity_id: string;
  code: string;
  label: string;
  relationship_label: string | null;
  quality_status: string | null;
  stock_status: string | null;
  quantity: string | null;
  unit: string | null;
  has_children: boolean;
  route_href: string | null;
}

export interface TimelineEventDTO {
  event_id: string;
  event_type: string;
  timestamp_utc: string;
  timestamp_local: string;
  actor_name: string | null;
  reference_code: string | null;
  quantity: string | null;
  unit: string | null;
  summary: string;
  entity_type: string;
  entity_id: string | null;
}

export interface SearchHitDTO {
  entity_type: string;
  entity_id: string;
  code: string;
  title: string;
  subtitle: string | null;
  status: string | null;
  route_href: string;
}

export interface TraceabilitySearchResponse {
  query: string;
  total_hits: number;
  groups: Record<string, SearchHitDTO[]>;
}

export interface RecallBatchOptionDTO {
  batch_id: string;
  batch_code: string;
  heat_number: string;
  supplier_id: string | null;
  supplier_name: string | null;
  grade_name: string;
  received_date: string;
}

export interface RecallAffectedItemDTO {
  material_item_id: string;
  material_code: string;
  batch_code: string;
  heat_number: string;
  grade_name: string;
  shape_type: string;
  impact_class: 'CONFIRMED_DIRECT' | 'POTENTIALLY_AFFECTED' | 'AMBIGUOUS_MULTI_INPUT';
  depth: number;
  quality_status: string;
  stock_status: string;
  available_qty: string;
  reserved_qty: string;
  issued_qty: string;
  quarantined_qty: string;
  rejected_qty: string;
  scrapped_qty: string;
  consumed_qty: string;
  unit: string;
}

export interface RecallAffectedProductDTO {
  assignment_id: string;
  product_id: string;
  product_code: string;
  product_name: string;
  serial_number: string | null;
  material_item_id: string;
  material_code: string;
  position_label: string;
  assignment_status: string;
  is_current: boolean;
  installed_at: string | null;
  removed_at: string | null;
}

export interface RecallImpactResponse {
  source_type: string;
  source_label: string;
  read_only_notice: string;
  ambiguous_heat_number: boolean;
  matching_batches: RecallBatchOptionDTO[];
  has_multi_input_uncertainty: boolean;
  truncated: boolean;
  warnings: string[];
  summary_counts: Record<string, number>;
  stock_totals_by_unit: Record<string, Record<string, string>>;
  affected_items: RecallAffectedItemDTO[];
  affected_products: RecallAffectedProductDTO[];
  quality_records: Array<Record<string, unknown>>;
  graph: GenealogyGraphDTO | null;
}

export interface GenealogyIntegrityReportDTO {
  generated_at: string;
  edges_checked: number;
  is_healthy: boolean;
  issue_count: number;
  issues: Array<{
    check_type: string;
    severity: 'WARNING' | 'CRITICAL';
    entity_type: string;
    entity_id: string;
    message: string;
  }>;
}

export type ExplorerCategory =
  | 'all'
  | 'raw'
  | 'batches'
  | 'components'
  | 'remnants'
  | 'finished_products'
  | 'consumed'
  | 'quarantined'
  | 'rejected';

export interface ExplorerSummaryDTO {
  all_materials: number;
  raw_materials: number;
  batches: number;
  components: number;
  remnants: number;
  finished_products: number;
  consumed: number;
  quarantined: number;
  rejected: number;
}

export interface ExplorerItemDTO {
  entity_type: 'MATERIAL_ITEM' | 'MATERIAL_BATCH' | 'PRODUCT_INSTANCE';
  entity_id: string;
  code: string;
  description: string;
  material_type: string;
  shape_type: string | null;
  grade_name: string | null;
  dimensions: string | null;
  geometry_json: Record<string, unknown> | null;
  length_mm: number | null;
  width_mm: number | null;
  diameter_mm: number | null;
  inner_diameter_mm: number | null;
  thickness_mm: number | null;
  batch_code: string | null;
  heat_number: string | null;
  status: string;
  quality_status: string;
  storage_location: string | null;
  is_demo: boolean;
  has_lineage: boolean;
  created_date: string | null;
  detail_href: string;
  recall_href: string | null;
}

export interface TraceabilityExplorerResponse {
  category: ExplorerCategory;
  sample_filter: 'all' | 'sample' | 'operational';
  summary: ExplorerSummaryDTO;
  items: ExplorerItemDTO[];
  total: number;
  page: number;
  page_size: number;
}
