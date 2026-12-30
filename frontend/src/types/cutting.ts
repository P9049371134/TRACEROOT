export type CuttingMethod =
  | 'LASER'
  | 'PLASMA'
  | 'OXY_FUEL'
  | 'WATER_JET'
  | 'BAND_SAW'
  | 'SHEARING'
  | 'MANUAL'
  | 'OTHER';

export type PartShape = 'RECTANGLE' | 'SQUARE' | 'CIRCLE' | 'RING' | 'TRIANGLE';

export interface PlannedPart {
  id: string;
  name: string;
  reference?: string;
  shape_type: PartShape;
  x_mm: number;
  y_mm: number;
  rotation_deg: number;
  length_mm?: number;
  width_mm?: number;
  diameter_mm?: number;
  inner_diameter_mm?: number;
  base_mm?: number;
  height_mm?: number;
  notes?: string;
}

export interface RemnantRegionDTO {
  geometry_json: { type: string; coordinates: number[][][] };
  area_mm2: string;
  bbox_width_mm: string;
  bbox_height_mm: string;
  is_usable_remnant: boolean;
}

export interface LayoutValidationDTO {
  valid: boolean;
  errors: string[];
  warnings: string[];
  input_area_mm2: string;
  component_area_mm2: string;
  analytical_component_area_mm2?: string | null;
  polygonal_component_area_mm2?: string | null;
  approximation_delta_mm2?: string | null;
  kerf_loss_area_mm2: string;
  reusable_remnant_area_mm2: string;
  scrap_area_mm2: string;
  discrepancy_area_mm2: string;
  utilization_pct: string;
  recoverable_pct: string;
  curve_tolerance_mm?: string | null;
  kerf_model?: string | null;
  kerf_model_note?: string | null;
  remnant_regions: RemnantRegionDTO[];
  placed_summary: Array<{
    index: number;
    name: string;
    shape_type: string;
    area_mm2: string;
    x_mm: number;
    y_mm: number;
    rotation_deg: number;
    geometry_json: { type: string; coordinates: number[][][] };
  }>;
}

export interface CuttingOutputDTO {
  id: string;
  output_class: string;
  component_name: string | null;
  material_item_id: string | null;
  material_code: string | null;
  quantity: string;
  unit: string;
  output_area_mm2: string | null;
  output_weight_kg: string | null;
  allocated_cost_inr: string | null;
  recoverable_value_inr: string | null;
  scrap_classification: string | null;
  disposal_status: string | null;
  geometry_json?: { type: string; coordinates: unknown } | null;
  remarks: string | null;
}

export interface CuttingOperationDTO {
  id: string;
  code: string;
  title: string | null;
  status: 'DRAFT' | 'PLANNED' | 'APPROVED' | 'IN_PROGRESS' | 'COMPLETED' | 'CANCELLED';
  cutting_method: CuttingMethod;
  layout_status: 'MANUAL_PLAN' | 'GEOMETRY_VALIDATED' | 'EXECUTED';
  is_demo: boolean;
  kerf_width_mm: string | null;
  edge_margin_mm: string;
  part_spacing_mm: string;
  production_ref: string | null;
  reservation_id: string | null;
  machine_ref: string | null;
  drawing_revision_ref: string | null;
  input_material_item_id: string | null;
  input_material_code: string | null;
  input_batch_code: string | null;
  input_grade_name: string | null;
  input_heat_number: string | null;
  input_dimensions_label: string | null;
  input_shape_type: string | null;
  input_length_mm: string | null;
  input_width_mm: string | null;
  input_diameter_mm?: string | null;
  input_thickness_mm: string | null;
  input_geometry_json: { type: string; coordinates: unknown } | null;
  input_area_mm2: string | null;
  input_weight_kg: string | null;
  component_output_area_mm2: string | null;
  component_output_weight_kg: string | null;
  remnant_area_mm2: string | null;
  remnant_weight_kg: string | null;
  scrap_area_mm2: string | null;
  scrap_weight_kg: string | null;
  process_loss_area_mm2: string | null;
  process_loss_weight_kg: string | null;
  discrepancy_area_mm2: string | null;
  discrepancy_weight_kg: string | null;
  utilization_pct: string | null;
  layout_json: { placements?: Array<Record<string, unknown>> } | null;
  planned_outputs_json?: Array<Record<string, unknown>> | null;
  planned_preview?: LayoutValidationDTO | null;
  outputs: CuttingOutputDTO[];
  operator_name: string | null;
  approved_by_name: string | null;
  approved_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  cancelled_reason: string | null;
  remarks: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface EligibleMaterialDTO {
  open_plans?: Array<{ id: string; code: string; status: string }>;
  id: string;
  code: string;
  description: string | null;
  batch_code: string;
  grade_name: string;
  heat_number: string | null;
  shape_type: string;
  material_category: string;
  tracking_mode: string;
  status: string;
  quality_disposition: string;
  effective_quality: string;
  length_mm: string | null;
  width_mm: string | null;
  diameter_mm: string | null;
  thickness_mm: string | null;
  area_mm2: string | null;
  weight_kg: string | null;
  available_qty: string;
  reserved_qty: string;
  geometry_json: { type: string; coordinates: unknown } | null;
  is_demo: boolean;
  warehouse_name: string | null;
  location_code: string | null;
  eligible: boolean;
  ineligible_reason: string | null;
}

export interface EligibleMaterialsPageDTO {
  items: EligibleMaterialDTO[];
  total: number;
  page: number;
  page_size: number;
}

export interface RemnantRowDTO {
  eligible: boolean;
  ineligible_reason: string | null;
  id: string;
  code: string;
  description: string;
  batch_code: string;
  heat_number: string;
  grade_name: string;
  shape_type: string;
  length_mm: string | null;
  width_mm: string | null;
  thickness_mm: string | null;
  area_mm2: string | null;
  weight_kg: string | null;
  allocated_cost_inr: string | null;
  status: string;
  quality_disposition: string;
  warehouse_name: string | null;
  location_code: string | null;
  geometry_verified: boolean;
  geometry_json?: { type: string; coordinates: unknown } | null;
  consumed_by_cutting_qty?: string;
  available_qty?: string;
  generation_depth?: number;
  parent_item_id?: string | null;
  parent_item_code?: string | null;
  root_sheet_id?: string | null;
  root_sheet_code?: string | null;
  source_cutting_op_id?: string | null;
  source_cutting_op_code?: string | null;
  previous_cutting_ops?: Array<{ id: string; code: string }>;
  consuming_cutting_op_id?: string | null;
  consuming_cutting_op_code?: string | null;
  is_demo: boolean;
  created_at: string;
}

export interface CuttingScrapRowDTO {
  id: string;
  operation_id?: string;
  operation_code: string;
  output_class: string;
  component_name: string | null;
  scrap_classification: string | null;
  disposal_status: string | null;
  area_mm2: string | null;
  weight_kg: string | null;
  allocated_cost_inr: string | null;
  recoverable_value_inr: string | null;
  completed_at: string | null;
  remarks: string | null;
}
