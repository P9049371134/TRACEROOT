import { apiRequest } from './client';
import type {
  AssemblyVisualizationDTO,
  AssemblyWorkOrderDTO,
  AssignmentHistoryDTO,
  BomAvailabilityResponse,
  BomItemInput,
  BomRevisionDTO,
  ProductDTO,
  ProductInstanceDTO,
} from '../types/assembly';

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (typeof init?.body === 'string' && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await apiRequest<T>(path, { ...init, headers });
  return res.data;
}

export function fetchProducts(params?: {
  q?: string;
  includeArchived?: boolean;
  sampleFilter?: 'all' | 'sample' | 'operational';
}): Promise<ProductDTO[]> {
  const sp = new URLSearchParams();
  if (params?.q) sp.set('q', params.q);
  if (params?.includeArchived) sp.set('include_archived', 'true');
  if (params?.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const qs = sp.toString();
  return req<ProductDTO[]>(`/products${qs ? `?${qs}` : ''}`);
}

export function createProduct(body: {
  name: string;
  product_type: string;
  description?: string;
  customer_id?: string;
  drawing_number?: string;
  engineering_revision?: string;
  unit?: string;
  expected_weight_kg?: string;
  quality_requirements?: string;
  remarks?: string;
}): Promise<ProductDTO> {
  return req<ProductDTO>('/products', { method: 'POST', body: JSON.stringify(body) });
}

export function archiveProduct(id: string): Promise<ProductDTO> {
  return req<ProductDTO>(`/products/${id}/archive`, { method: 'POST' });
}

export function fetchBoms(params?: {
  productId?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
}): Promise<BomRevisionDTO[]> {
  const sp = new URLSearchParams();
  if (params?.productId) sp.set('product_id', params.productId);
  if (params?.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const qs = sp.toString();
  return req<BomRevisionDTO[]>(`/boms${qs ? `?${qs}` : ''}`);
}

export function createBom(body: {
  product_id: string;
  revision_label?: string;
  notes?: string;
  items: BomItemInput[];
}): Promise<BomRevisionDTO> {
  return req<BomRevisionDTO>('/boms', { method: 'POST', body: JSON.stringify(body) });
}

export function approveBom(id: string): Promise<BomRevisionDTO> {
  return req<BomRevisionDTO>(`/boms/${id}/approve`, { method: 'POST' });
}

export function cloneBom(id: string): Promise<BomRevisionDTO> {
  return req<BomRevisionDTO>(`/boms/${id}/clone`, { method: 'POST' });
}

export function fetchBomAvailability(
  id: string,
  targetQuantity = 1,
  includeAlternatives = false,
): Promise<BomAvailabilityResponse> {
  return req<BomAvailabilityResponse>(
    `/boms/${id}/availability?target_quantity=${targetQuantity}&include_alternatives=${includeAlternatives}`,
  );
}

export function fetchAssemblyWorkOrders(params?: {
  status?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
}): Promise<AssemblyWorkOrderDTO[]> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set('status', params.status);
  if (params?.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const qs = sp.toString();
  return req<AssemblyWorkOrderDTO[]>(`/assemblies/work-orders${qs ? `?${qs}` : ''}`);
}

export function createAssemblyWorkOrder(body: {
  product_id: string;
  bom_revision_id: string;
  target_quantity: number;
  customer_id?: string;
  production_ref?: string;
  remarks?: string;
}): Promise<AssemblyWorkOrderDTO> {
  return req<AssemblyWorkOrderDTO>('/assemblies/work-orders', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function approveAssemblyWorkOrder(id: string): Promise<AssemblyWorkOrderDTO> {
  return req<AssemblyWorkOrderDTO>(`/assemblies/work-orders/${id}/approve`, {
    method: 'POST',
  });
}

export function fetchProductInstances(params?: {
  status?: string;
  productId?: string;
  sampleFilter?: 'all' | 'sample' | 'operational';
}): Promise<ProductInstanceDTO[]> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set('status', params.status);
  if (params?.productId) sp.set('product_id', params.productId);
  if (params?.sampleFilter) sp.set('sample_filter', params.sampleFilter);
  const qs = sp.toString();
  return req<ProductInstanceDTO[]>(`/product-instances${qs ? `?${qs}` : ''}`);
}

export function fetchProductInstance(id: string): Promise<ProductInstanceDTO> {
  return req<ProductInstanceDTO>(`/product-instances/${id}`);
}

export function installComponent(
  instanceId: string,
  body: {
    material_item_id: string;
    bom_item_id?: string;
    position_label: string;
    quantity: string;
    idempotency_key: string;
    expected_item_version: number;
    expected_instance_version: number;
    allow_approved_alternative?: boolean;
    remarks?: string;
  },
): Promise<ProductInstanceDTO> {
  return req<ProductInstanceDTO>(`/product-instances/${instanceId}/install`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function removeComponent(
  instanceId: string,
  assignmentId: string,
  body: {
    reason: string;
    expected_assignment_version: number;
    expected_instance_version: number;
    idempotency_key: string;
    quarantine_location_id?: string | null;
  },
): Promise<ProductInstanceDTO> {
  return req<ProductInstanceDTO>(
    `/product-instances/${instanceId}/assignments/${assignmentId}/remove`,
    { method: 'POST', body: JSON.stringify(body) },
  );
}

export function replaceComponent(
  instanceId: string,
  assignmentId: string,
  body: {
    new_material_item_id: string;
    new_quantity: string;
    reason: string;
    expected_assignment_version: number;
    expected_new_item_version: number;
    expected_instance_version: number;
    idempotency_key: string;
    allow_approved_alternative?: boolean;
  },
): Promise<ProductInstanceDTO> {
  return req<ProductInstanceDTO>(
    `/product-instances/${instanceId}/assignments/${assignmentId}/replace`,
    { method: 'POST', body: JSON.stringify(body) },
  );
}

export function inspectProductInstance(
  instanceId: string,
  body: {
    inspection_type: 'FINAL_INSPECTION' | 'VISUAL' | 'DIMENSIONAL' | 'REINSPECTION';
    decision: 'PASS' | 'CONDITIONAL' | 'FAIL';
    remarks?: string;
  },
): Promise<ProductInstanceDTO> {
  return req<ProductInstanceDTO>(`/product-instances/${instanceId}/inspect`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export function markReadyForDispatch(instanceId: string): Promise<ProductInstanceDTO> {
  return req<ProductInstanceDTO>(`/product-instances/${instanceId}/ready-for-dispatch`, {
    method: 'POST',
  });
}

export function fetchAssemblyVisualization(instanceId: string): Promise<AssemblyVisualizationDTO> {
  return req<AssemblyVisualizationDTO>(`/product-instances/${instanceId}/visualization`);
}

export function fetchAssignmentHistory(params?: {
  instanceId?: string;
  materialItemId?: string;
}): Promise<AssignmentHistoryDTO[]> {
  const sp = new URLSearchParams();
  if (params?.instanceId) sp.set('instance_id', params.instanceId);
  if (params?.materialItemId) sp.set('material_item_id', params.materialItemId);
  const qs = sp.toString();
  return req<AssignmentHistoryDTO[]>(`/assemblies/history${qs ? `?${qs}` : ''}`);
}
