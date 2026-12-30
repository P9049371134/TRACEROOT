export interface PageResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface PartyDTO {
  id: string;
  code: string;
  company_name: string;
  contact_person: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  address: string | null;
  city: string | null;
  state: string | null;
  postal_code: string | null;
  country: string;
  gstin: string | null;
  external_reference: string | null;
  notes: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface MaterialGradeDTO {
  id: string;
  code: string;
  material_family: string;
  grade_name: string;
  specification_standard: string | null;
  density_kg_m3: string;
  density_source: string | null;
  description: string | null;
  capacity_qty?: string | null;
  capacity_unit?: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface WarehouseDTO {
  id: string;
  code: string;
  name: string;
  address: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface StorageLocationDTO {
  id: string;
  code: string;
  warehouse_id: string;
  warehouse_name: string | null;
  parent_location_id: string | null;
  name: string;
  location_type: string;
  rack_code: string | null;
  bin_code: string | null;
  description: string | null;
  capacity_qty?: string | null;
  capacity_unit?: string | null;
  is_active: boolean;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface CalculationPreviewDTO {
  area_mm2: string | null;
  total_area_mm2: string | null;
  total_area_m2: string | null;
  area_provenance: string;
  volume_mm3: string | null;
  estimated_weight_kg: string | null;
  total_estimated_weight_kg: string | null;
  weight_provenance: string;
  density_kg_m3: string;
  unrounded_unit_cost_inr: string | null;
  unrounded_total_cost_inr: string | null;
  unit_cost_inr: string | null;
  total_cost_inr: string | null;
  material_ids_to_create: number;
}

export interface GoodsReceiptResponse {
  receipt_id: string;
  receipt_code: string;
  batch_id: string;
  batch_code: string;
  heat_number: string;
  item_count: number;
  material_ids: string[];
  material_codes: string[];
  total_estimated_weight_kg: string | null;
  total_cost_inr: string | null;
  currency: string | null;
  quality_disposition: string;
  replayed: boolean;
}

export interface GeoJsonGeometry {
  type: 'Polygon' | 'MultiPolygon' | string;
  coordinates: unknown;
}

export interface MaterialItemDTO {
  id: string;
  code: string;
  legacy_code: string | null;
  batch_id: string;
  batch_code: string;
  heat_number: string;
  material_grade_id: string;
  grade_name: string;
  grade_code: string;
  description: string;
  material_category: string;
  shape_type: string;
  tracking_mode: string;
  length_mm: string | null;
  width_mm: string | null;
  thickness_mm: string | null;
  diameter_mm: string | null;
  inner_diameter_mm: string | null;
  base_mm: string | null;
  height_mm: string | null;
  area_mm2: string | null;
  area_provenance: string | null;
  volume_mm3: string | null;
  calculated_weight_kg: string | null;
  measured_weight_kg: string | null;
  weight_provenance: string | null;
  density_snapshot_kg_m3: string | null;
  warehouse_id: string | null;
  warehouse_name: string | null;
  storage_location_id: string | null;
  storage_location_code: string | null;
  original_qty: string;
  available_qty: string;
  reserved_qty: string;
  issued_qty: string;
  installed_qty: string;
  removed_qty: string;
  scrapped_qty: string;
  cutting_eligible?: boolean | null;
  consumed_by_cutting_qty: string;
  quarantined_qty?: string;
  rejected_qty?: string;
  geometry_json?: GeoJsonGeometry | null;
  geometry_schema_version?: number | null;
  source_cutting_op_id?: string | null;
  source_cutting_op_code?: string | null;
  consuming_cutting_op_id?: string | null;
  consuming_cutting_op_code?: string | null;
  unit: string;
  status: string;
  quality_disposition: string;
  usable_for_production: boolean;
  received_date: string;
  unit_cost: string | null;
  total_cost: string | null;
  currency: string | null;
  created_at: string;
  version: number;
}

export interface MaterialBatchDetailDTO {
  id: string;
  code: string;
  supplier_id: string | null;
  supplier_name: string | null;
  material_grade_id: string;
  grade_code: string;
  grade_name: string;
  heat_number: string;
  supplier_lot_number: string | null;
  purchase_order_ref: string | null;
  invoice_ref: string | null;
  received_date: string;
  original_quantity: string;
  unit: string;
  quality_disposition: string;
  remarks: string | null;
  pricing_mode: string | null;
  unit_price: string | null;
  purchase_cost: string | null;
  currency: string | null;
  items: MaterialItemDTO[];
}
