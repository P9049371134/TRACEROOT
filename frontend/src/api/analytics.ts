import { API_BASE_URL, apiRequest } from './client';
import type {
  DashboardAnalyticsDTO,
  LowStockThresholdDTO,
  QuarantineLotDTO,
  WarehouseTreeNode,
} from '../types/analytics';
import type { PageResponse } from '../types/inventory';
import type { InspectionDTO } from '../types/inventoryOps';

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  };
}

export async function fetchDashboardAnalytics(params: {
  preset?: string;
  dateFrom?: string;
  dateTo?: string;
  gradeId?: string;
  warehouseId?: string;
  unit?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
} = {}): Promise<DashboardAnalyticsDTO> {
  const sp = new URLSearchParams();
  if (params.preset) sp.set('preset', params.preset);
  if (params.dateFrom) sp.set('date_from', params.dateFrom);
  if (params.dateTo) sp.set('date_to', params.dateTo);
  if (params.gradeId) sp.set('material_grade_id', params.gradeId);
  if (params.warehouseId) sp.set('warehouse_id', params.warehouseId);
  if (params.unit) sp.set('unit', params.unit);
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const { data } = await apiRequest<DashboardAnalyticsDTO>(
    `/analytics/dashboard?${sp.toString()}`,
  );
  return data;
}

export async function fetchWarehouseTree(
  sampleFilter: 'all' | 'sample' | 'operational' = 'all',
): Promise<WarehouseTreeNode[]> {
  const { data } = await apiRequest<WarehouseTreeNode[]>(
    `/analytics/warehouse-tree?sample_filter=${sampleFilter}`,
  );
  return data;
}

export async function fetchThresholds(): Promise<LowStockThresholdDTO[]> {
  const { data } = await apiRequest<LowStockThresholdDTO[]>('/analytics/thresholds');
  return data;
}

export async function createThreshold(
  payload: Record<string, unknown>,
): Promise<LowStockThresholdDTO> {
  const { data } = await apiRequest<LowStockThresholdDTO>(
    '/analytics/thresholds',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchQuarantineLots(params: {
  status?: string;
  page?: number;
  sampleFilter?: 'all' | 'sample' | 'operational';
} = {}): Promise<PageResponse<QuarantineLotDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  if (params.status) sp.set('status', params.status);
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const { data } = await apiRequest<PageResponse<QuarantineLotDTO>>(
    `/inventory/quarantine?${sp.toString()}`,
  );
  return data;
}

export async function resolveQuarantineLot(
  lotId: string,
  payload: Record<string, unknown>,
): Promise<QuarantineLotDTO> {
  const { data } = await apiRequest<QuarantineLotDTO>(
    `/inventory/quarantine/${encodeURIComponent(lotId)}/resolve`,
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchInspections(params: {
  result?: string;
  page?: number;
  sampleFilter?: 'all' | 'sample' | 'operational';
} = {}): Promise<PageResponse<InspectionDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '30' });
  if (params.result) sp.set('result', params.result);
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const { data } = await apiRequest<PageResponse<InspectionDTO>>(
    `/inventory/inspections?${sp.toString()}`,
  );
  return data;
}

export function reportExportUrl(
  reportType: string,
  format: 'csv' | 'xlsx' | 'pdf',
  dateFrom?: string,
  dateTo?: string,
  sampleFilter: 'all' | 'sample' | 'operational' = 'all',
): string {
  const sp = new URLSearchParams({ format, sample_filter: sampleFilter });
  if (dateFrom) sp.set('date_from', dateFrom);
  if (dateTo) sp.set('date_to', dateTo);
  return `${API_BASE_URL}/reports/${encodeURIComponent(reportType)}/export?${sp.toString()}`;
}
