export type ExtendedInspectionType =
  | 'INCOMING'
  | 'VISUAL'
  | 'DIMENSIONAL'
  | 'MATERIAL_VERIFICATION'
  | 'CERTIFICATE_VERIFICATION'
  | 'RETURN_INSPECTION'
  | 'REINSPECTION'
  | 'FINAL_INSPECTION'
  | 'ULTRASONIC'
  | 'MAGNETIC_PARTICLE'
  | 'DYE_PENETRANT'
  | 'HARDNESS'
  | 'CHEMICAL_PMI'
  | 'OTHER';

export type DispositionAction =
  | 'RETURN_TO_SUPPLIER'
  | 'REWORK_REQUIRED'
  | 'REINSPECTION_REQUIRED'
  | 'APPROVED_FOR_SCRAP'
  | 'REMAIN_ON_HOLD';

export interface TemplateCriterion {
  name: string;
  unit: string;
  expected?: string | null;
  lower_tol?: string | null;
  upper_tol?: string | null;
  required: boolean;
  inclusive: boolean;
}

export interface InspectionTemplateDTO {
  id: string;
  code: string;
  name: string;
  version_num: number;
  material_grade_id: string | null;
  grade_name: string | null;
  inspection_type: string;
  description: string | null;
  criteria: TemplateCriterion[];
  mandatory_remarks: boolean;
  requires_evidence: boolean;
  is_active: boolean;
  created_at: string;
}

export interface QualityInspectionDTO {
  id: string;
  code: string;
  batch_id: string | null;
  batch_code: string | null;
  material_item_id: string | null;
  material_code: string | null;
  quarantine_lot_id: string | null;
  template_id: string | null;
  template_code: string | null;
  template_version: number | null;
  inspector_user_id: string | null;
  inspector_name: string | null;
  inspection_date: string;
  inspection_type: string;
  result: string;
  evaluation_status: string | null;
  measurements: {
    checks?: Array<{
      name: string;
      unit: string;
      expected: string | null;
      min_allowed: string | null;
      max_allowed: string | null;
      measured: string | null;
      deviation: string | null;
      status: string;
    }>;
  } | null;
  expected_specs: Record<string, unknown> | null;
  corrective_action_ref: string | null;
  remarks: string | null;
  supersedes_inspection_id: string | null;
  linked_document_ids: string[];
  recorded_at: string;
}

export interface DocumentLinkDTO {
  id: string;
  batch_id: string | null;
  batch_code: string | null;
  material_item_id: string | null;
  material_code: string | null;
  inspection_id: string | null;
  inspection_code: string | null;
  linked_at: string;
}

export interface MetadataMismatchDTO {
  code: string;
  severity: 'WARNING' | 'ERROR';
  field: string;
  message: string;
  certificate_value: string | null;
  record_value: string | null;
}

export interface DocumentDTO {
  id: string;
  code: string | null;
  certificate_number: string | null;
  document_type: string;
  issuing_org: string | null;
  supplier_id: string | null;
  supplier_name: string | null;
  manufacturer: string | null;
  heat_number: string | null;
  batch_number: string | null;
  material_grade_id: string | null;
  grade_name: string | null;
  specification: string | null;
  original_filename: string | null;
  file_size_bytes: number | null;
  mime_type: string | null;
  checksum_sha256: string | null;
  issue_date: string | null;
  expiry_date: string | null;
  verification_status: string;
  verified_by_name: string | null;
  verified_at: string | null;
  revocation_reason: string | null;
  superseded_by_id: string | null;
  revision: number;
  is_confidential_financial: boolean;
  test_data: Record<string, unknown> | null;
  uploaded_at: string | null;
  uploaded_by_name: string | null;
  remarks: string | null;
  source: 'DIRECT' | 'INHERITED_BATCH' | null;
  links: DocumentLinkDTO[];
  mismatches: MetadataMismatchDTO[];
}

export interface ChecksumVerifyDTO {
  document_id: string;
  stored_checksum_sha256: string | null;
  computed_checksum_sha256: string | null;
  integrity_ok: boolean;
  integrity_note: string;
}

export interface NcrDTO {
  id: string;
  code: string;
  material_item_id: string | null;
  material_code: string | null;
  batch_id: string | null;
  batch_code: string | null;
  inspection_id: string | null;
  inspection_code: string | null;
  problem_category: string;
  description: string;
  affected_qty: string | null;
  unit: string | null;
  severity: 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
  responsible_user_id: string | null;
  responsible_name: string | null;
  corrective_action: string | null;
  target_date: string | null;
  disposition_decision: string | null;
  resolution: string | null;
  blocks_production: boolean;
  status: string;
  closed_by_name: string | null;
  closed_at: string | null;
  created_at: string;
  version: number;
}

export interface QualityDashboardDTO {
  pending_items_count: number;
  pending_batches_count: number;
  on_hold_items_count: number;
  quarantined_lots_open: number;
  quarantined_qty_by_unit: Record<string, string>;
  rejected_items_count: number;
  rejected_qty_by_unit: Record<string, string>;
  open_ncrs_count: number;
  blocking_ncrs_count: number;
  certificates_pending_verification: number;
  certificates_verified: number;
  certificates_expiring_soon: number;
  certificates_expired: number;
  recent_inspections: QualityInspectionDTO[];
}

export interface PendingQualityItemDTO {
  target_type: 'ITEM' | 'BATCH';
  target_id: string;
  code: string;
  batch_code: string;
  heat_number: string | null;
  grade_name: string;
  shape_type: string | null;
  received_date: string;
  quality_disposition: string;
  quantity: string;
  unit: string;
}

export interface RejectedMaterialDTO {
  material_item_id: string;
  material_code: string;
  batch_code: string;
  grade_name: string;
  heat_number: string | null;
  rejected_qty: string;
  unit: string;
  quality_disposition: string;
  latest_disposition_action: string | null;
  warehouse_name: string | null;
  storage_location_id: string | null;
  storage_location_code: string | null;
  allocated_cost_inr: string | null;
  version: number;
}
