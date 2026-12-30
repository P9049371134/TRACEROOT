export type IdentifierTargetType =
  | 'MATERIAL_BATCH'
  | 'MATERIAL_ITEM'
  | 'PRODUCT'
  | 'PRODUCT_INSTANCE'
  | 'ASSEMBLY';

export type CodeFormat = 'QR' | 'DATA_MATRIX';
export type LabelLayoutMode = 'AUTO' | 'VERTICAL' | 'HORIZONTAL' | 'CODE_ONLY';
export type PrinterDpi = 203 | 300 | 600;
export type PayloadMode = 'INTERNAL' | 'PUBLIC_URL' | 'LEGACY';
export type ErrorLevel = 'L' | 'M' | 'Q' | 'H';
export type ScanSource = 'CAMERA' | 'WEBCAM' | 'USB_SCANNER' | 'MANUAL' | 'IMAGE_UPLOAD';

export interface IdentifierDTO {
  id: string;
  human_code: string | null;
  target_type: IdentifierTargetType;
  target_id: string;
  target_display_code: string;
  code_format: CodeFormat;
  payload_mode: PayloadMode;
  payload: string;
  legacy_payload: string | null;
  public_token: string | null;
  status: 'ACTIVE' | 'REVOKED' | 'REPLACED';
  label_revision: number;
  is_published: boolean;
  published_at: string | null;
  public_display_name: string | null;
  public_notes: string | null;
  replaced_by_id: string | null;
  revoked_at: string | null;
  revocation_reason: string | null;
  warnings: string[];
  created_at: string;
}

export interface LabelTemplateDTO {
  id: string;
  code: string;
  name: string;
  template_category: string;
  code_format: CodeFormat;
  width_mm: number;
  height_mm: number;
  symbol_size_mm: number;
  margin_mm: number;
  font_size_pt: number;
  alignment: 'LEFT' | 'CENTER' | 'RIGHT';
  orientation: 'LANDSCAPE' | 'PORTRAIT';
  show_border: boolean;
  fields: string[];
  is_active: boolean;
  created_at: string;
}

export interface LabelPreviewLineDTO {
  field_key: string;
  text: string;
  x_mm: number;
  y_top_mm: number;
  baseline_mm: number;
  font_size_pt: number;
  bold: boolean;
  align: 'left' | 'center' | 'right';
}

export interface LabelPreviewResponse {
  is_valid: boolean;
  is_sample: boolean;
  payload_preview: string;
  code_format: CodeFormat;
  resolved_layout: 'VERTICAL' | 'HORIZONTAL' | 'CODE_ONLY';
  width_mm: number;
  height_mm: number;
  margin_mm: number;
  symbol_x_mm: number;
  symbol_y_mm: number;
  symbol_size_mm: number;
  symbol_svg: string;
  module_count: number;
  quiet_zone_modules: number;
  total_modules: number;
  module_size_mm: number;
  dots_per_module: number;
  dpi: number;
  effective_font_pt: number;
  lines: LabelPreviewLineDTO[];
  errors: string[];
  warnings: string[];
  recommendations: string[];
}

export interface ScanResolveResponse {
  scan_event_id: string;
  scan_result: 'VALID' | 'REVOKED' | 'REPLACED' | 'UNKNOWN' | 'UNPUBLISHED';
  is_anomaly_flagged: boolean;
  warnings: string[];
  identifier: IdentifierDTO | null;
  resolved_target: Record<string, unknown> | null;
  message: string;
}

export interface ScanEventDTO {
  id: string;
  qr_identifier_id: string | null;
  identifier_code: string | null;
  target_display_code: string | null;
  scan_source: string;
  scan_result: string;
  is_public_scan: boolean;
  is_anomaly_flagged: boolean;
  review_notes: string | null;
  actor_name: string | null;
  scanned_at: string;
}

export interface PublicVerifyResponse {
  status: 'VERIFIED' | 'REVOKED' | 'REPLACED' | 'UNAVAILABLE';
  verification_notice: string;
  authenticity_disclaimer: string;
  manufacturer_display_name: string | null;
  component_code: string | null;
  material_grade: string | null;
  manufacturing_date: string | null;
  quality_status: string | null;
  certificate_summary: string | null;
  public_notes: string | null;
  last_updated: string | null;
}

export interface PageResult<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}
