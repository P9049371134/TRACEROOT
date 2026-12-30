export type BomStatus = 'DRAFT' | 'IN_REVIEW' | 'APPROVED' | 'SUPERSEDED' | 'ARCHIVED';
export type AssemblyWoStatus =
  | 'DRAFT'
  | 'PLANNED'
  | 'APPROVED'
  | 'IN_PROGRESS'
  | 'AWAITING_INSPECTION'
  | 'COMPLETED'
  | 'CANCELLED';

export interface ProductDTO {
  id: string;
  code: string;
  name: string;
  description: string | null;
  product_type: string;
  customer_id: string | null;
  customer_name: string | null;
  work_order_ref: string | null;
  drawing_number: string | null;
  engineering_revision: string;
  unit: string;
  expected_weight_kg: string | null;
  quality_requirements: string | null;
  start_date: string | null;
  status: string;
  is_archived: boolean;
  is_demo: boolean;
  approved_bom_code: string | null;
  approved_bom_id: string | null;
  bom_count: number;
  instance_count: number;
  remarks: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface BomItemInput {
  component_name: string;
  component_ref?: string;
  required_qty: string;
  unit: string;
  material_grade_id?: string;
  sub_product_id?: string;
  shape_type?: string;
  required_length_mm?: string;
  required_width_mm?: string;
  required_thickness_mm?: string;
  required_diameter_mm?: string;
  required_inner_diameter_mm?: string;
  tolerance_mm?: string;
  drawing_ref?: string;
  required_quality?: 'PENDING' | 'PASSED' | 'CONDITIONAL';
  certificate_required?: boolean;
  installation_position?: string;
  is_optional?: boolean;
  alt_material_grade_ids?: string[];
  schematic_x_mm?: string;
  schematic_y_mm?: string;
  schematic_rot_deg?: string;
  notes?: string;
}

export interface BomItemDTO {
  id: string;
  line_number: number;
  component_name: string;
  component_ref: string | null;
  required_qty: string;
  unit: string;
  material_grade_id: string | null;
  material_grade_name: string | null;
  sub_product_id: string | null;
  sub_product_code: string | null;
  sub_product_name: string | null;
  shape_type: string | null;
  required_length_mm: string | null;
  required_width_mm: string | null;
  required_thickness_mm: string | null;
  required_diameter_mm: string | null;
  required_inner_diameter_mm: string | null;
  tolerance_mm: string | null;
  drawing_ref: string | null;
  required_quality: string;
  certificate_required: boolean;
  installation_position: string | null;
  is_optional: boolean;
  alt_material_grade_ids: string[];
  schematic_x_mm: string | null;
  schematic_y_mm: string | null;
  schematic_rot_deg: string | null;
  notes: string | null;
}

export interface BomRevisionDTO {
  id: string;
  code: string;
  product_id: string;
  product_code: string;
  product_name: string;
  revision_number: number;
  revision_label: string;
  status: BomStatus;
  notes: string | null;
  superseded_by_id: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  is_demo: boolean;
  version: number;
  items: BomItemDTO[];
  created_at: string;
  updated_at: string;
}

export interface BomAvailabilityCandidateDTO {
  material_item_id: string;
  code: string;
  description: string;
  grade_name: string;
  match_type: 'EXACT_GRADE' | 'APPROVED_ALTERNATIVE';
  shape_type: string;
  dimensions_label: string | null;
  available_qty: string;
  unit: string;
  quality_status: string;
  batch_code: string;
  heat_number: string;
  certificate_count: number;
  is_demo: boolean;
}

export interface BomAvailabilityLineDTO {
  bom_item_id: string;
  line_number: number;
  component_name: string;
  component_ref: string | null;
  material_grade_name: string | null;
  required_qty_per_unit: string;
  total_required_qty: string;
  unit: string;
  available_matching_qty: string;
  shortage_qty: string;
  is_optional: boolean;
  is_satisfied: boolean;
  sub_product_code: string | null;
  block_reasons: string[];
  matching_candidates: BomAvailabilityCandidateDTO[];
}

export interface BomAvailabilityResponse {
  bom_revision_id: string;
  bom_code: string;
  product_code: string;
  target_quantity: number;
  all_required_available: boolean;
  shortage_line_count: number;
  lines: BomAvailabilityLineDTO[];
}

export interface ProductAssignmentDTO {
  id: string;
  product_id: string;
  product_instance_id: string | null;
  bom_item_id: string | null;
  bom_component_name: string | null;
  material_item_id: string;
  material_code: string;
  material_description: string;
  grade_name: string;
  batch_code: string;
  heat_number: string;
  shape_type: string;
  dimensions_label: string | null;
  position_label: string;
  installation_ref: string | null;
  quantity: string;
  unit: string;
  is_serialized: boolean;
  status: string;
  quality_status: string;
  unit_cost_snapshot: string | null;
  total_cost_snapshot: string | null;
  installed_at: string | null;
  removed_at: string | null;
  removal_reason: string | null;
  quarantine_lot_id: string | null;
  is_demo: boolean;
  version: number;
}

export interface ProductCostSummaryDTO {
  cost_basis: string;
  cost_status: 'KNOWN' | 'PARTIAL' | 'UNKNOWN';
  known_material_cost_inr: string | null;
  installed_component_count: number;
  components_with_known_cost: number;
  components_with_unknown_cost: number;
  note: string;
}

export interface ProductInstanceDTO {
  id: string;
  product_id: string;
  product_code: string;
  product_name: string;
  bom_revision_id: string | null;
  bom_code: string | null;
  bom_revision_label: string | null;
  assembly_work_order_id: string | null;
  assembly_work_order_code: string | null;
  serial_number: string;
  status: string;
  quality_disposition: string;
  assembly_date: string | null;
  completed_at: string | null;
  ready_for_dispatch_at: string | null;
  active_component_count: number;
  required_bom_line_count: number;
  missing_required_lines: string[];
  blocking_ncr_count: number;
  held_component_count?: number;
  held_component_warnings?: string[];
  dispatch_blocked?: boolean;
  dispatch_hold_flagged?: boolean;
  is_demo: boolean;
  version: number;
  cost_summary: ProductCostSummaryDTO | null;
  assignments: ProductAssignmentDTO[];
  created_at: string;
  updated_at: string;
}

export interface AssemblyWorkOrderDTO {
  id: string;
  code: string;
  product_id: string;
  product_code: string;
  product_name: string;
  bom_revision_id: string;
  bom_code: string;
  bom_revision_label: string;
  customer_id: string | null;
  customer_name: string | null;
  production_ref: string | null;
  target_quantity: number;
  completed_quantity: number;
  status: AssemblyWoStatus;
  planned_start_date: string | null;
  planned_end_date: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  cancelled_reason: string | null;
  is_demo: boolean;
  remarks: string | null;
  version: number;
  instances: ProductInstanceDTO[];
  created_at: string;
  updated_at: string;
}

export interface AssignmentHistoryDTO {
  id: string;
  assignment_id: string;
  product_code: string;
  serial_number: string | null;
  material_code: string;
  position_label: string;
  from_status: string | null;
  to_status: string;
  replaced_by_material_code: string | null;
  actor_name: string | null;
  notes: string | null;
  recorded_at: string;
}

export interface AssemblySchematicPartDTO {
  key: string;
  label: string;
  bom_item_id: string | null;
  material_item_id: string | null;
  material_code: string | null;
  shape_type: string;
  x_mm: number;
  y_mm: number;
  rotation_deg: number;
  width_mm: number;
  height_mm: number;
  diameter_mm: number | null;
  inner_diameter_mm: number | null;
  status: 'INSTALLED' | 'PLANNED' | 'MISSING' | 'REMOVED';
  quality_status: string | null;
  grade_name: string | null;
}

export interface AssemblyVisualizationDTO {
  product_instance_id: string;
  serial_number: string;
  product_code: string;
  product_name: string;
  bom_code: string | null;
  disclaimer: string;
  bom_tree: Array<{
    bom_item_id: string;
    line_number: number;
    component_name: string;
    required_qty: string;
    unit: string;
    grade_name: string | null;
    position: string | null;
    is_optional: boolean;
    installed_count: number;
    installed_codes: Array<string | null>;
    removed_count: number;
  }>;
  graph_nodes: Array<{
    id: string;
    type: string;
    label: string;
    subtitle?: string;
    status: string;
    quality?: string;
  }>;
  graph_edges: Array<{
    id: string;
    source: string;
    target: string;
    edge_type: string;
    label: string;
  }>;
  schematic_parts: AssemblySchematicPartDTO[];
}
