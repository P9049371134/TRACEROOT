import { apiRequest } from './client';
import type {
  CuttingMethod,
  CuttingOperationDTO,
  CuttingScrapRowDTO,
  EligibleMaterialDTO,
  EligibleMaterialsPageDTO,
  LayoutValidationDTO,
  PlannedPart,
  RemnantRowDTO,
} from '../types/cutting';

function stripPart(p: PlannedPart) {
  return {
    name: p.name,
    reference: p.reference,
    shape_type: p.shape_type,
    x_mm: p.x_mm,
    y_mm: p.y_mm,
    rotation_deg: p.rotation_deg,
    length_mm: p.length_mm,
    width_mm: p.width_mm,
    diameter_mm: p.diameter_mm,
    inner_diameter_mm: p.inner_diameter_mm,
    base_mm: p.base_mm,
    height_mm: p.height_mm,
    notes: p.notes,
  };
}

export async function fetchEligibleMaterials(params: {
  search?: string;
  shapeType?: string;
  eligibleOnly?: boolean;
  sampleFilter?: 'all' | 'sample' | 'operational';
  page?: number;
  pageSize?: number;
} = {}): Promise<EligibleMaterialsPageDTO> {
  const sp = new URLSearchParams();
  if (params.search?.trim()) sp.set('search', params.search.trim());
  if (params.shapeType) sp.set('shape_type', params.shapeType);
  if (params.eligibleOnly !== undefined) sp.set('eligible_only', String(params.eligibleOnly));
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  if (params.page) sp.set('page', String(params.page));
  if (params.pageSize) sp.set('page_size', String(params.pageSize));
  const { data } = await apiRequest<EligibleMaterialsPageDTO>(
    `/cutting/eligible-materials?${sp.toString()}`,
  );
  return data;
}

export async function fetchEligibleMaterial(itemId: string): Promise<EligibleMaterialDTO> {
  const { data } = await apiRequest<EligibleMaterialDTO>(
    `/cutting/eligible-materials/${encodeURIComponent(itemId)}`,
  );
  return data;
}

export async function listCuttingOperations(params: {
  status?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
} = {}): Promise<CuttingOperationDTO[]> {
  const sp = new URLSearchParams();
  if (params.status) sp.set('status', params.status);
  if (params.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const { data } = await apiRequest<CuttingOperationDTO[]>(`/cutting/operations?${sp.toString()}`);
  return data;
}

export async function getCuttingOperation(opId: string): Promise<CuttingOperationDTO> {
  const { data } = await apiRequest<CuttingOperationDTO>(
    `/cutting/operations/${encodeURIComponent(opId)}`,
  );
  return data;
}

export async function validateCuttingLayout(payload: {
  auto_arrange?: boolean;
  input_material_item_id: string;
  kerf_width_mm: number;
  edge_margin_mm: number;
  part_spacing_mm: number;
  placements: PlannedPart[];
}): Promise<LayoutValidationDTO> {
  const { data } = await apiRequest<LayoutValidationDTO>('/cutting/validate-layout', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...payload, placements: payload.placements.map(stripPart) }),
  });
  return data;
}

export async function createCuttingOperation(payload: {
  title: string;
  input_material_item_id: string;
  cutting_method: CuttingMethod;
  kerf_width_mm: string;
  edge_margin_mm: string;
  part_spacing_mm: string;
  production_ref?: string;
  remarks?: string;
  placements: PlannedPart[];
}): Promise<CuttingOperationDTO> {
  const { data } = await apiRequest<CuttingOperationDTO>('/cutting/operations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...payload, placements: payload.placements.map(stripPart) }),
  });
  return data;
}

export async function updateCuttingPlan(
  opId: string,
  payload: {
    expected_version: number;
    title?: string;
    cutting_method?: CuttingMethod;
    kerf_width_mm?: string;
    edge_margin_mm?: string;
    part_spacing_mm?: string;
    remarks?: string;
    placements: PlannedPart[];
  },
): Promise<CuttingOperationDTO> {
  const { data } = await apiRequest<CuttingOperationDTO>(
    `/cutting/operations/${encodeURIComponent(opId)}/plan`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, placements: payload.placements.map(stripPart) }),
    },
  );
  return data;
}

export async function approveCuttingOperation(opId: string): Promise<CuttingOperationDTO> {
  const { data } = await apiRequest<CuttingOperationDTO>(
    `/cutting/operations/${encodeURIComponent(opId)}/approve`,
    { method: 'POST' },
  );
  return data;
}

export async function completeCuttingOperation(
  opId: string,
  payload: {
    idempotency_key: string;
    expected_version: number;
    component_warehouse_id: string;
    component_location_id: string;
    remnant_warehouse_id?: string;
    remnant_location_id?: string;
    scrap_location_id?: string;
    remarks?: string;
  },
): Promise<CuttingOperationDTO> {
  const { data } = await apiRequest<CuttingOperationDTO>(
    `/cutting/operations/${encodeURIComponent(opId)}/complete`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export async function cancelCuttingOperation(
  opId: string,
  expectedVersion: number,
  reason: string,
): Promise<CuttingOperationDTO> {
  const { data } = await apiRequest<CuttingOperationDTO>(
    `/cutting/operations/${encodeURIComponent(opId)}/cancel`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ expected_version: expectedVersion, reason }),
    },
  );
  return data;
}

export async function listReusableRemnantsPage(params: {
  sampleFilter?: 'all' | 'sample' | 'operational';
  page?: number;
  pageSize?: number;
} = {}): Promise<{ items: RemnantRowDTO[]; total: number }> {
  const sp = new URLSearchParams({
    sample_filter: params.sampleFilter ?? 'all',
    page: String(params.page ?? 1),
    page_size: String(params.pageSize ?? 25),
  });
  const { data, headers } = await apiRequest<RemnantRowDTO[]>(
    `/cutting/remnants?${sp.toString()}`,
  );
  const totalHeader = Number(headers?.get('X-Total-Count'));
  return {
    items: data,
    total: Number.isFinite(totalHeader) && totalHeader >= 0 ? totalHeader : data.length,
  };
}

export async function listReusableRemnants(
  sampleFilter: 'all' | 'sample' | 'operational' = 'all',
): Promise<RemnantRowDTO[]> {
  const res = await listReusableRemnantsPage({ sampleFilter, page: 1, pageSize: 100 });
  return res.items;
}

export async function listCuttingScrapPage(params: {
  sampleFilter?: 'all' | 'sample' | 'operational';
  page?: number;
  pageSize?: number;
} = {}): Promise<{ items: CuttingScrapRowDTO[]; total: number }> {
  const sp = new URLSearchParams({
    sample_filter: params.sampleFilter ?? 'all',
    page: String(params.page ?? 1),
    page_size: String(params.pageSize ?? 25),
  });
  const { data, headers } = await apiRequest<CuttingScrapRowDTO[]>(
    `/cutting/scrap?${sp.toString()}`,
  );
  const totalHeader = Number(headers?.get('X-Total-Count'));
  return {
    items: data,
    total: Number.isFinite(totalHeader) && totalHeader >= 0 ? totalHeader : data.length,
  };
}

export async function listCuttingScrap(
  sampleFilter: 'all' | 'sample' | 'operational' = 'all',
): Promise<CuttingScrapRowDTO[]> {
  const res = await listCuttingScrapPage({ sampleFilter, page: 1, pageSize: 100 });
  return res.items;
}
