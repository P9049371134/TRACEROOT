import { apiRequest } from './client';
import type {
  CalculationPreviewDTO,
  GoodsReceiptResponse,
  MaterialBatchDetailDTO,
  MaterialGradeDTO,
  MaterialItemDTO,
  PageResponse,
  PartyDTO,
  StorageLocationDTO,
  WarehouseDTO,
} from '../types/inventory';

function jsonInit(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  };
}

// Suppliers / Customers
export async function fetchParties(
  kind: 'suppliers' | 'customers',
  params: { search?: string; activeOnly?: boolean; page?: number } = {},
): Promise<PageResponse<PartyDTO>> {
  const sp = new URLSearchParams();
  if (params.search) sp.set('search', params.search);
  if (params.activeOnly) sp.set('active_only', 'true');
  sp.set('page', String(params.page ?? 1));
  const { data } = await apiRequest<PageResponse<PartyDTO>>(`/master/${kind}?${sp.toString()}`);
  return data;
}

export async function createParty(
  kind: 'suppliers' | 'customers',
  payload: Record<string, unknown>,
): Promise<PartyDTO> {
  const { data } = await apiRequest<PartyDTO>(`/master/${kind}`, jsonInit('POST', payload));
  return data;
}

export async function updateParty(
  kind: 'suppliers' | 'customers',
  id: string,
  payload: Record<string, unknown>,
): Promise<PartyDTO> {
  const { data } = await apiRequest<PartyDTO>(
    `/master/${kind}/${encodeURIComponent(id)}`,
    jsonInit('PATCH', payload),
  );
  return data;
}

// Material Grades
export async function fetchGrades(params: {
  search?: string;
  family?: string;
  activeOnly?: boolean;
  page?: number;
} = {}): Promise<PageResponse<MaterialGradeDTO>> {
  const sp = new URLSearchParams();
  if (params.search) sp.set('search', params.search);
  if (params.family) sp.set('material_family', params.family);
  if (params.activeOnly) sp.set('active_only', 'true');
  sp.set('page', String(params.page ?? 1));
  const { data } = await apiRequest<PageResponse<MaterialGradeDTO>>(
    `/master/grades?${sp.toString()}`,
  );
  return data;
}

export async function createGrade(payload: Record<string, unknown>): Promise<MaterialGradeDTO> {
  const { data } = await apiRequest<MaterialGradeDTO>('/master/grades', jsonInit('POST', payload));
  return data;
}

export async function updateGrade(
  id: string,
  payload: Record<string, unknown>,
): Promise<MaterialGradeDTO> {
  const { data } = await apiRequest<MaterialGradeDTO>(
    `/master/grades/${encodeURIComponent(id)}`,
    jsonInit('PATCH', payload),
  );
  return data;
}

// Warehouses & Locations
export async function fetchWarehouses(activeOnly = false): Promise<PageResponse<WarehouseDTO>> {
  const qs = activeOnly ? '?active_only=true&page_size=100' : '?page_size=100';
  const { data } = await apiRequest<PageResponse<WarehouseDTO>>(`/master/warehouses${qs}`);
  return data;
}

export async function createWarehouse(payload: {
  name: string;
  address?: string;
}): Promise<WarehouseDTO> {
  const { data } = await apiRequest<WarehouseDTO>('/master/warehouses', jsonInit('POST', payload));
  return data;
}

export async function updateWarehouse(
  id: string,
  payload: Record<string, unknown>,
): Promise<WarehouseDTO> {
  const { data } = await apiRequest<WarehouseDTO>(
    `/master/warehouses/${encodeURIComponent(id)}`,
    jsonInit('PATCH', payload),
  );
  return data;
}

export async function fetchLocations(params: {
  warehouseId?: string;
  activeOnly?: boolean;
} = {}): Promise<PageResponse<StorageLocationDTO>> {
  const sp = new URLSearchParams({ page_size: '200' });
  if (params.warehouseId) sp.set('warehouse_id', params.warehouseId);
  if (params.activeOnly) sp.set('active_only', 'true');
  const { data } = await apiRequest<PageResponse<StorageLocationDTO>>(
    `/master/locations?${sp.toString()}`,
  );
  return data;
}

export async function createLocation(
  payload: Record<string, unknown>,
): Promise<StorageLocationDTO> {
  const { data } = await apiRequest<StorageLocationDTO>(
    '/master/locations',
    jsonInit('POST', payload),
  );
  return data;
}

export async function updateLocation(
  id: string,
  payload: Record<string, unknown>,
): Promise<StorageLocationDTO> {
  const { data } = await apiRequest<StorageLocationDTO>(
    `/master/locations/${encodeURIComponent(id)}`,
    jsonInit('PATCH', payload),
  );
  return data;
}

// Calculations, Receipts & Inventory
export async function previewCalculation(
  payload: Record<string, unknown>,
): Promise<CalculationPreviewDTO> {
  const { data } = await apiRequest<CalculationPreviewDTO>(
    '/inventory/calculate-preview',
    jsonInit('POST', payload),
  );
  return data;
}

export async function submitGoodsReceipt(
  payload: Record<string, unknown>,
): Promise<GoodsReceiptResponse> {
  const { data } = await apiRequest<GoodsReceiptResponse>(
    '/inventory/receipts',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchInventoryItems(params: {
  search?: string;
  quality?: string;
  status?: string;
  warehouseId?: string;
  locationId?: string;
  gradeId?: string;
  shapeType?: string;
  thicknessMin?: string;
  thicknessMax?: string;
  receivedFrom?: string;
  receivedTo?: string;
  usableOnly?: boolean;
  sortBy?: string;
  sortDir?: string;
  page?: number;
} = {}): Promise<PageResponse<MaterialItemDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  if (params.search) sp.set('search', params.search);
  if (params.quality) sp.set('quality_disposition', params.quality);
  if (params.status) sp.set('status', params.status);
  if (params.warehouseId) sp.set('warehouse_id', params.warehouseId);
  if (params.locationId) sp.set('storage_location_id', params.locationId);
  if (params.gradeId) sp.set('material_grade_id', params.gradeId);
  if (params.shapeType) sp.set('shape_type', params.shapeType);
  if (params.thicknessMin) sp.set('thickness_min', params.thicknessMin);
  if (params.thicknessMax) sp.set('thickness_max', params.thicknessMax);
  if (params.receivedFrom) sp.set('received_from', params.receivedFrom);
  if (params.receivedTo) sp.set('received_to', params.receivedTo);
  if (params.usableOnly) sp.set('usable_only', 'true');
  if (params.sortBy) sp.set('sort_by', params.sortBy);
  if (params.sortDir) sp.set('sort_dir', params.sortDir);
  const { data } = await apiRequest<PageResponse<MaterialItemDTO>>(
    `/inventory/items?${sp.toString()}`,
  );
  return data;
}

export async function fetchInventoryItem(itemId: string): Promise<MaterialItemDTO> {
  const { data } = await apiRequest<MaterialItemDTO>(
    `/inventory/items/${encodeURIComponent(itemId)}`,
  );
  return data;
}

export async function fetchMaterialBatch(batchId: string): Promise<MaterialBatchDetailDTO> {
  const { data } = await apiRequest<MaterialBatchDetailDTO>(
    `/inventory/batches/${encodeURIComponent(batchId)}`,
  );
  return data;
}
