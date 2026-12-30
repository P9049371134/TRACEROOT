import { API_BASE_URL, apiRequest } from './client';
import type {
  ExplorerCategory,
  GenealogyGraphDTO,
  GenealogyIntegrityReportDTO,
  RecallImpactResponse,
  TimelineEventDTO,
  TraceabilityExplorerResponse,
  TraceabilitySearchResponse,
  TreeNodeDTO,
} from '../types/traceability';

export async function fetchTraceabilityExplorer(params: {
  category?: ExplorerCategory;
  q?: string;
  supplierId?: string;
  gradeId?: string;
  shape?: string;
  qualityStatus?: string;
  status?: string;
  warehouseId?: string;
  dateFrom?: string;
  dateTo?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
  page?: number;
  pageSize?: number;
}): Promise<TraceabilityExplorerResponse> {
  const sp = new URLSearchParams();
  if (params.category) sp.set('category', params.category);
  if (params.q?.trim()) sp.set('q', params.q.trim());
  if (params.supplierId) sp.set('supplier_id', params.supplierId);
  if (params.gradeId) sp.set('grade_id', params.gradeId);
  if (params.shape) sp.set('shape', params.shape);
  if (params.qualityStatus) sp.set('quality_status', params.qualityStatus);
  if (params.status) sp.set('status', params.status);
  if (params.warehouseId) sp.set('warehouse_id', params.warehouseId);
  if (params.dateFrom) sp.set('date_from', params.dateFrom);
  if (params.dateTo) sp.set('date_to', params.dateTo);
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  sp.set('page', String(params.page ?? 1));
  sp.set('page_size', String(params.pageSize ?? 25));
  const { data } = await apiRequest<TraceabilityExplorerResponse>(
    `/traceability/explorer?${sp.toString()}`,
  );
  return data;
}

export async function fetchFactoryNetwork(params: {
  maxNodes?: number;
  connectedOnly?: boolean;
  sampleFilter?: 'all' | 'sample' | 'operational';
}): Promise<GenealogyGraphDTO> {
  const sp = new URLSearchParams({
    max_nodes: String(params.maxNodes ?? 100),
    connected_only: String(params.connectedOnly ?? true),
    sample_filter: params.sampleFilter ?? 'all',
  });
  const { data } = await apiRequest<GenealogyGraphDTO>(`/traceability/network?${sp.toString()}`);
  return data;
}

export async function searchTraceability(q: string): Promise<TraceabilitySearchResponse> {
  const sp = new URLSearchParams({ q });
  const { data } = await apiRequest<TraceabilitySearchResponse>(
    `/traceability/search?${sp.toString()}`,
  );
  return data;
}

export async function fetchGenealogyGraph(params: {
  rootType: 'MATERIAL_ITEM' | 'MATERIAL_BATCH' | 'PRODUCT' | 'PRODUCT_INSTANCE';
  rootId: string;
  direction?: 'forward' | 'reverse' | 'both';
  maxDepth?: number;
  maxNodes?: number;
  includeEvidence?: boolean;
  sampleFilter?: 'all' | 'sample' | 'operational';
}): Promise<GenealogyGraphDTO> {
  const sp = new URLSearchParams({
    root_type: params.rootType,
    root_id: params.rootId,
    direction: params.direction ?? 'both',
    max_depth: String(params.maxDepth ?? 8),
    max_nodes: String(params.maxNodes ?? 150),
    include_evidence: String(params.includeEvidence ?? true),
    sample_filter: params.sampleFilter ?? 'all',
  });
  const { data } = await apiRequest<GenealogyGraphDTO>(`/traceability/graph?${sp.toString()}`);
  return data;
}

export async function fetchTreeChildren(
  nodeType: string,
  entityId: string,
): Promise<TreeNodeDTO[]> {
  const sp = new URLSearchParams({ node_type: nodeType, entity_id: entityId });
  const { data } = await apiRequest<TreeNodeDTO[]>(`/traceability/tree/children?${sp.toString()}`);
  return data;
}

export async function fetchItemTimeline(
  itemId: string,
  eventType?: string,
): Promise<TimelineEventDTO[]> {
  const sp = new URLSearchParams();
  if (eventType) sp.set('event_type', eventType);
  const { data } = await apiRequest<TimelineEventDTO[]>(
    `/traceability/items/${encodeURIComponent(itemId)}/timeline?${sp.toString()}`,
  );
  return data;
}

export async function runRecallAnalysis(payload: {
  source_type: string;
  source_id?: string;
  source_value?: string;
  selected_batch_id?: string;
  max_depth?: number;
}): Promise<RecallImpactResponse> {
  const { data } = await apiRequest<RecallImpactResponse>('/traceability/recall/analyse', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function fetchGenealogyIntegrity(): Promise<GenealogyIntegrityReportDTO> {
  const { data } = await apiRequest<GenealogyIntegrityReportDTO>('/traceability/integrity');
  return data;
}

export function traceabilityExportUrl(
  reportType: 'provenance' | 'forward' | 'reverse' | 'timeline' | 'relationships' | 'recall',
  rootType: string,
  rootId: string,
  format: 'csv' | 'xlsx' | 'pdf' | 'svg' | 'png',
): string {
  const sp = new URLSearchParams({ root_type: rootType, root_id: rootId, format });
  return `${API_BASE_URL}/traceability/reports/${reportType}/export?${sp.toString()}`;
}
