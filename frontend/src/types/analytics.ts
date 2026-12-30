export interface SetupChecklistItem {
  key: string;
  label: string;
  completed: boolean;
  href: string;
}

export interface UnitBalanceSummary {
  unit: string;
  physical_qty: string;
  usable_qty: string;
  reserved_qty: string;
  issued_qty: string;
  quarantined_qty: string;
  scrapped_qty: string;
  known_weight_kg: string;
  item_count: number;
}

export interface LowStockThresholdDTO {
  id: string;
  material_grade_id: string;
  grade_code: string;
  grade_name: string;
  shape_type: string | null;
  thickness_mm: string | null;
  warehouse_id: string | null;
  warehouse_name: string | null;
  unit: string;
  min_qty: string;
  notes: string | null;
  is_active: boolean;
  version: number;
  current_usable_qty: string;
  shortfall_qty: string;
  alert_status: 'OK' | 'LOW_STOCK' | 'OUT_OF_STOCK';
}

export interface DashboardAnalyticsDTO {
  factory_name: string;
  factory_code: string;
  timezone: string;
  factory_today: string;
  date_from: string;
  date_to: string;
  setup_checklist: SetupChecklistItem[];
  valuation: {
    total_inr: string | null;
    currency: string | null;
    items_valued: number;
    items_missing_cost: number;
    is_partial: boolean;
    restricted: boolean;
  };
  balances_by_unit: UnitBalanceSummary[];
  counts: {
    total_items: number;
    pending_inspections: number;
    quarantined_lots_open: number;
    active_reservations: number;
    overdue_reservations: number;
    low_stock_alerts: number;
    out_of_stock_alerts: number;
  };
  receipts_vs_issues: Array<{
    date: string;
    unit: string;
    receipt_qty: string;
    issue_qty: string;
  }>;
  by_grade: Array<{
    grade_code: string;
    grade_name: string;
    unit: string;
    usable_qty: string;
    physical_qty: string;
  }>;
  by_warehouse: Array<{
    warehouse_name: string;
    unit: string;
    usable_qty: string;
    physical_qty: string;
  }>;
  quality_distribution: Array<{ status: string; count: number }>;
  scrap_trend: Array<{ date: string; unit: string; scrap_qty: string }>;
  movement_activity: Array<{ reason: string; count: number }>;
  recent_receipts: Array<{
    receipt_id: string;
    receipt_code: string;
    batch_id: string;
    batch_code: string;
    heat_number: string;
    item_count: number;
    received_date: string;
    total_weight_kg: string | null;
    total_cost_inr: string | null;
  }>;
  recent_transactions?: Array<{
    entry_id: string;
    material_item_id: string;
    material_code: string;
    reason: string;
    quantity: string;
    unit: string;
    created_at: string;
    reference_code: string | null;
  }>;
  manufacturing?: {
    active_cutting_jobs: number;
    completed_cutting_jobs: number;
    total_completed_cutting_jobs: number;
    avg_utilization_pct: string | null;
    available_remnants_count: number;
    available_remnants_area_mm2: string;
    available_remnants_weight_kg: string;
    estimated_remnant_value_inr: string | null;
    realized_remnant_reuse_count: number;
    realized_remnant_value_inr: string | null;
    scrap_area_mm2: string;
    scrap_weight_kg: string;
    scrap_value_inr: string | null;
    active_assembly_orders: number;
    finished_products_count: number;
  };
  low_stock_alerts: LowStockThresholdDTO[];
}

export interface WarehouseTreeLocationNode {
  id: string;
  code: string;
  name: string;
  warehouse_id: string;
  parent_location_id: string | null;
  location_type: string;
  rack_code: string | null;
  bin_code: string | null;
  is_active: boolean;
  capacity_qty: string | null;
  capacity_unit: string | null;
  utilization_pct: string | null;
  qty_by_unit: Record<string, string>;
  direct_qty_by_unit?: Record<string, string>;
  aggregated_qty_by_unit?: Record<string, string>;
  aggregated_items_count?: number;
  aggregated_weight_kg?: string;
  aggregated_value_inr?: string | null;
  known_weight_kg: string;
  value_inr: string | null;
  items_count: number;
  restricted_count: number;
  reserved_count: number;
  children: WarehouseTreeLocationNode[];
}

export interface WarehouseTreeNode {
  id: string;
  code: string;
  name: string;
  address: string | null;
  is_active: boolean;
  locations: WarehouseTreeLocationNode[];
}

export interface QuarantineLotDTO {
  id: string;
  code: string;
  material_item_id: string;
  material_code: string;
  batch_code: string;
  source_return_id: string;
  source_issue_id: string;
  warehouse_id: string;
  warehouse_name: string;
  storage_location_id: string;
  storage_location_code: string;
  original_qty: string;
  remaining_qty: string;
  approved_qty: string;
  rejected_qty: string;
  unit: string;
  allocated_cost_inr: string | null;
  reason: string;
  condition: string;
  status: string;
  resolved_by_name: string | null;
  resolved_at: string | null;
  created_at: string;
  version: number;
}
