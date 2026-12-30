import { API_BASE_URL, apiRequest } from './client';
import type { PageResponse } from '../types/inventory';

export interface DxfLayerDTO {
  name: string;
  entity_count: number;
  selected: boolean;
}

export interface DxfValidationIssueDTO {
  code: string;
  severity: 'ERROR' | 'WARNING';
  message: string;
}

export interface DrawingRevisionDTO {
  id: string;
  drawing_id: string;
  revision_number: number;
  revision_label: string;
  original_filename: string;
  file_size_bytes: number;
  sha256_checksum: string;
  dxf_version: string | null;
  declared_units: string;
  effective_units: string;
  unit_scale_to_mm: string;
  conversion_tolerance_mm: string;
  layers: DxfLayerDTO[];
  active_layers: string[] | null;
  entities_summary: Record<string, number>;
  unsupported_entities: Array<{ entity_type: string; layer: string; reason: string }>;
  geometry_json: {
    type: string;
    features?: Array<{
      type: string;
      properties?: Record<string, unknown>;
      geometry: { type: string; coordinates: unknown };
    }>;
  };
  validation_report: {
    issues: DxfValidationIssueDTO[];
    is_valid_for_cutting: boolean;
    error_count: number;
    warning_count: number;
  };
  bbox: { min_x: number; min_y: number; max_x: number; max_y: number; width_mm: number; height_mm: number } | null;
  net_area_mm2: string | null;
  hole_area_mm2: string | null;
  cutting_perimeter_mm: string | null;
  contour_count: number;
  pierce_count: number;
  is_valid_for_cutting: boolean;
  approval_status: 'DRAFT' | 'APPROVED' | 'SUPERSEDED' | 'REJECTED';
  repaired_from_revision_id: string | null;
  notes: string | null;
  is_demo: boolean;
  approved_at: string | null;
  created_at: string;
}

export interface EngineeringDrawingDTO {
  id: string;
  code: string;
  drawing_number: string;
  title: string;
  description: string | null;
  part_number: string | null;
  customer_id: string | null;
  customer_name: string | null;
  current_revision_id: string | null;
  revision_count: number;
  status: string;
  is_demo: boolean;
  created_at: string;
  updated_at: string;
  current_revision: DrawingRevisionDTO | null;
  revisions?: DrawingRevisionDTO[];
}

export interface ComponentDesignDTO {
  id: string;
  code: string;
  name: string;
  revision_label: string;
  drawing_id: string | null;
  drawing_number: string | null;
  drawing_revision_id: string | null;
  shape_type: string;
  dimensions: Record<string, unknown>;
  geometry_json: Record<string, unknown> | null;
  material_grade_id: string | null;
  material_grade_name: string | null;
  density_kg_m3: string | null;
  thickness_mm: string | null;
  net_area_mm2: string | null;
  hole_area_mm2: string | null;
  cutting_perimeter_mm: string | null;
  estimated_weight_kg: string | null;
  tolerance_mm: string | null;
  customer_id: string | null;
  customer_name: string | null;
  status: string;
  notes: string | null;
  is_demo: boolean;
  created_at: string;
}

export async function fetchDrawings(params: {
  search?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
  page?: number;
  pageSize?: number;
} = {}): Promise<PageResponse<EngineeringDrawingDTO>> {
  const sp = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.pageSize ?? 25),
  });
  if (params.search?.trim()) sp.set('search', params.search.trim());
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const { data } = await apiRequest<PageResponse<EngineeringDrawingDTO>>(
    `/engineering/drawings?${sp.toString()}`,
  );
  return data;
}

export async function fetchDrawingDetail(drawingId: string): Promise<EngineeringDrawingDTO> {
  const { data } = await apiRequest<EngineeringDrawingDTO>(
    `/engineering/drawings/${encodeURIComponent(drawingId)}`,
  );
  return data;
}

export async function uploadDrawingDxf(formData: FormData): Promise<EngineeringDrawingDTO> {
  const { data } = await apiRequest<EngineeringDrawingDTO>('/engineering/drawings/upload', {
    method: 'POST',
    body: formData,
  });
  return data;
}

export async function reprocessRevision(
  revisionId: string,
  payload: {
    unit_override?: string;
    active_layers?: string[];
    stitch_tolerance_mm?: number;
    repair_mode?: boolean;
    notes?: string;
  },
): Promise<DrawingRevisionDTO> {
  const { data } = await apiRequest<DrawingRevisionDTO>(
    `/engineering/revisions/${encodeURIComponent(revisionId)}/reprocess`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export async function approveDrawingRevision(revisionId: string): Promise<DrawingRevisionDTO> {
  const { data } = await apiRequest<DrawingRevisionDTO>(
    `/engineering/revisions/${encodeURIComponent(revisionId)}/approve`,
    { method: 'POST' },
  );
  return data;
}

export function drawingDownloadUrl(revisionId: string): string {
  return `${API_BASE_URL}/engineering/revisions/${encodeURIComponent(revisionId)}/download`;
}

export async function fetchComponentDesigns(params: {
  search?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
  page?: number;
  pageSize?: number;
} = {}): Promise<PageResponse<ComponentDesignDTO>> {
  const sp = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.pageSize ?? 25),
  });
  if (params.search?.trim()) sp.set('search', params.search.trim());
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const { data } = await apiRequest<PageResponse<ComponentDesignDTO>>(
    `/engineering/components?${sp.toString()}`,
  );
  return data;
}

export async function createComponentDesign(
  payload: Record<string, unknown>,
): Promise<ComponentDesignDTO> {
  const { data } = await apiRequest<ComponentDesignDTO>('/engineering/components', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export interface NestingSheetResultDTO {
  sheet_index: number;
  stock_id: string | null;
  stock_label: string;
  sheet_area_mm2: number;
  parts_area_mm2: number;
  remaining_area_mm2: number;
  utilization_pct: number;
  part_count: number;
  stock_geojson: { type: string; coordinates: unknown };
  remnant_geojson: { type: string; coordinates: unknown } | null;
}

export interface NestingPlacementDTO {
  sheet_index: number;
  stock_id: string | null;
  stock_label: string;
  part_id: string;
  label: string;
  x_mm: number;
  y_mm: number;
  rotation_deg: number;
  area_mm2: number;
  perimeter_mm: number;
  polygon_geojson: { type: string; coordinates: unknown };
}

export interface NestingCandidateDTO {
  strategy: string;
  label: string;
  is_heuristic: boolean;
  placed_count: number;
  unplaced_count: number;
  sheets_used: number;
  utilization_pct: number;
  total_parts_area_mm2: number;
  total_stock_area_mm2: number;
  total_remaining_area_mm2: number;
  estimated_stock_cost_inr: number | null;
  timed_out: boolean;
  sheets: NestingSheetResultDTO[];
  placements: NestingPlacementDTO[];
}

export interface NestingRunResponseDTO {
  id: string;
  code: string;
  status: string;
  execution_ms: number;
  heuristic_notice: string;
  best_utilization_pct: number;
  sheets_used: number;
  total_parts_requested: number;
  candidates: NestingCandidateDTO[];
}

export async function runNestingJob(payload: Record<string, unknown>): Promise<NestingRunResponseDTO> {
  const { data } = await apiRequest<NestingRunResponseDTO>('/engineering/nesting/run', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function exportNestingDxf(payload: {
  stock: Record<string, unknown>;
  placements: NestingPlacementDTO[];
  title?: string;
}): Promise<Blob> {
  const res = await fetch(`${API_BASE_URL}/engineering/nesting/export-dxf`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error('Failed to export DXF layout.');
  return res.blob();
}

export interface SavedNestingJobSummaryDTO {
  id: string;
  code: string;
  title: string | null;
  mode: string;
  status: string;
  best_utilization_pct: string | null;
  sheets_used: number;
  execution_ms: number;
  cutting_operation_id: string | null;
  created_at: string;
}

export async function fetchNestingJobs(): Promise<PageResponse<SavedNestingJobSummaryDTO>> {
  const { data } = await apiRequest<PageResponse<SavedNestingJobSummaryDTO>>(
    '/engineering/nesting/jobs?page=1&page_size=20',
  );
  return data;
}

export async function fetchNestingJobDetail(jobId: string): Promise<NestingRunResponseDTO> {
  const { data } = await apiRequest<NestingRunResponseDTO>(
    `/engineering/nesting/jobs/${encodeURIComponent(jobId)}`,
  );
  return data;
}

export async function createCuttingOpsFromNesting(
  jobId: string,
  candidateIndex: number,
  cuttingMethod = 'LASER',
): Promise<{ already_created: boolean; operations: Array<{ id: string; code: string; status: string }> }> {
  const { data } = await apiRequest<{
    already_created: boolean;
    operations: Array<{ id: string; code: string; status: string }>;
  }>(`/engineering/nesting/jobs/${encodeURIComponent(jobId)}/create-cutting-operations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ candidate_index: candidateIndex, cutting_method: cuttingMethod }),
  });
  return data;
}

export interface RemnantRecommendationDTO {
  material_item_id: string;
  code: string;
  grade_name: string;
  thickness_mm: string | null;
  storage_location_code: string | null;
  age_days: number;
  full_fit: boolean;
  placed_count: number;
  unplaced_count: number;
  utilization_pct: number;
  remaining_area_mm2: number;
  proportional_allocated_cost_inr: string | null;
}

export async function recommendRemnants(payload: Record<string, unknown>): Promise<{
  evaluated_count: number;
  matching_count: number;
  recommend_new_sheet: boolean;
  cost_policy_notice: string;
  recommendations: RemnantRecommendationDTO[];
}> {
  const { data } = await apiRequest<{
    evaluated_count: number;
    matching_count: number;
    recommend_new_sheet: boolean;
    cost_policy_notice: string;
    recommendations: RemnantRecommendationDTO[];
  }>('/cutting/remnants/recommend', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}
