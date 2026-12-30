export interface LocationBalanceDTO {
  id: string;
  material_item_id: string;
  warehouse_id: string;
  warehouse_name: string;
  storage_location_id: string;
  storage_location_code: string;
  available_qty: string;
  reserved_qty: string;
  quarantined_qty?: string;
  unit: string;
  version: number;
}

export interface ReservationDTO {
  id: string;
  code: string;
  material_item_id: string;
  material_code: string;
  batch_code: string;
  source_location_id: string | null;
  source_location_code: string | null;
  quantity: string;
  remaining_qty: string;
  unit: string;
  production_ref: string;
  reserved_by_user_id: string | null;
  reserved_by_name: string | null;
  reserved_at: string;
  expires_at: string | null;
  status: string;
  notes: string | null;
  version: number;
  replayed?: boolean;
}

export interface MaterialIssueDTO {
  id: string;
  code: string;
  material_item_id: string;
  material_code: string;
  batch_code: string;
  reservation_id: string | null;
  source_location_id: string | null;
  source_location_code: string | null;
  quantity: string;
  returned_qty: string;
  outstanding_qty: string;
  unit: string;
  production_ref: string;
  department: string | null;
  recipient_name: string;
  issue_date: string;
  issued_by_user_id: string | null;
  issued_by_name: string | null;
  issued_at: string;
  status: string;
  notes: string | null;
  version: number;
  replayed?: boolean;
}

export interface MaterialReturnDTO {
  id: string;
  code: string;
  issue_id: string;
  issue_code: string;
  material_item_id: string;
  material_code: string;
  quantity: string;
  unit: string;
  reason: string;
  condition: string;
  destination_warehouse_id: string;
  destination_warehouse_name: string;
  destination_location_id: string;
  destination_location_code: string;
  requires_inspection: boolean;
  returned_by_user_id: string | null;
  returned_by_name: string | null;
  returned_at: string;
}

export interface LocationTransferDTO {
  id: string;
  code: string;
  material_item_id: string;
  material_code: string;
  batch_code: string;
  source_warehouse_id: string;
  source_warehouse_name: string;
  source_location_id: string;
  source_location_code: string;
  destination_warehouse_id: string;
  destination_warehouse_name: string;
  destination_location_id: string;
  destination_location_code: string;
  quantity: string;
  unit: string;
  reason: string;
  status: string;
  transferred_by_user_id: string | null;
  transferred_by_name: string | null;
  transferred_at: string;
}

export interface ScrapRecordDTO {
  id: string;
  code: string;
  material_item_id: string;
  material_code: string;
  batch_code: string;
  quantity: string;
  unit: string;
  weight_kg: string | null;
  reason_code: string;
  remarks: string;
  allocated_cost_inr: string | null;
  scrapped_by_user_id: string | null;
  scrapped_by_name: string | null;
  scrapped_at: string;
}

export interface TransactionReversalDTO {
  id: string;
  code: string;
  target_type: string;
  target_id: string;
  reason: string;
  restored_cost_inr: string | null;
  reversed_by_user_id: string | null;
  reversed_by_name: string | null;
  reversed_at: string;
}

export interface InspectionDTO {
  id: string;
  code: string;
  batch_id: string | null;
  material_item_id: string | null;
  inspector_user_id: string | null;
  inspector_name: string | null;
  inspection_date: string;
  inspection_type: string;
  result: string;
  resulting_disposition: string;
  measurements: Record<string, unknown> | null;
  remarks: string | null;
  supersedes_inspection_id: string | null;
  recorded_at: string;
}

export interface StockLedgerEntryDTO {
  id: string;
  tx_group_id: string;
  material_item_id: string;
  material_code: string;
  batch_code: string;
  source_bucket: string;
  destination_bucket: string;
  quantity: string;
  unit: string;
  reason: string;
  operation_type: string | null;
  operation_id: string | null;
  notes: string | null;
  actor_user_id: string | null;
  actor_name: string | null;
  reversal_of_id: string | null;
  created_at: string;
}

export interface MaterialHistoryDTO {
  material_item_id: string;
  material_code: string;
  effective_quality_disposition: string;
  quality_block_reason: string | null;
  batch_quality_disposition: string;
  item_quality_disposition: string;
  location_balances: LocationBalanceDTO[];
  reservations: ReservationDTO[];
  issues: MaterialIssueDTO[];
  returns: MaterialReturnDTO[];
  transfers: LocationTransferDTO[];
  scrap_records: ScrapRecordDTO[];
  reversals: TransactionReversalDTO[];
  inspections: InspectionDTO[];
  ledger_entries: StockLedgerEntryDTO[];
}

export interface ExpireReservationsResponse {
  expired_count: number;
  expired_reservation_codes: string[];
  released_total_by_unit: Record<string, string>;
}

export interface ReconciliationDiscrepancyDTO {
  check_type: string;
  severity: string;
  entity_type: string;
  entity_id: string;
  entity_code: string;
  expected_value: string;
  actual_value: string;
  difference: string;
  message: string;
}

export interface ReconciliationReportDTO {
  generated_at: string;
  items_checked: number;
  batches_checked: number;
  is_balanced: boolean;
  discrepancy_count: number;
  discrepancies: ReconciliationDiscrepancyDTO[];
}
