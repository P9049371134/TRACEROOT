import { API_BASE_URL, apiRequest } from './client';
import type { PageResponse } from '../types/inventory';
import type {
  ChecksumVerifyDTO,
  DocumentDTO,
  InspectionTemplateDTO,
  NcrDTO,
  PendingQualityItemDTO,
  QualityDashboardDTO,
  QualityInspectionDTO,
  RejectedMaterialDTO,
  TemplateCriterion,
} from '../types/quality';

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  };
}

export async function fetchQualityDashboard(): Promise<QualityDashboardDTO> {
  const { data } = await apiRequest<QualityDashboardDTO>('/quality/dashboard');
  return data;
}

export async function fetchPendingQuality(): Promise<PendingQualityItemDTO[]> {
  const { data } = await apiRequest<PendingQualityItemDTO[]>('/quality/pending');
  return data;
}

export async function fetchRejectedMaterial(): Promise<RejectedMaterialDTO[]> {
  const { data } = await apiRequest<RejectedMaterialDTO[]>('/quality/rejected');
  return data;
}

export async function scrapFromRejected(payload: {
  material_item_id: string;
  source_location_id?: string;
  quantity: string;
  remarks: string;
  expected_version?: number;
  idempotency_key: string;
}): Promise<{ code: string }> {
  const { data } = await apiRequest<{ code: string }>(
    '/inventory/scrap-rejected',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchInspectionTemplates(activeOnly = false): Promise<InspectionTemplateDTO[]> {
  const sp = new URLSearchParams();
  if (activeOnly) sp.set('active_only', 'true');
  const { data } = await apiRequest<InspectionTemplateDTO[]>(`/quality/templates?${sp.toString()}`);
  return data;
}

export async function createInspectionTemplate(payload: {
  name: string;
  material_grade_id?: string;
  inspection_type: string;
  description?: string;
  criteria: TemplateCriterion[];
  mandatory_remarks: boolean;
  requires_evidence: boolean;
}): Promise<InspectionTemplateDTO> {
  const { data } = await apiRequest<InspectionTemplateDTO>(
    '/quality/templates',
    jsonInit('POST', payload),
  );
  return data;
}

export async function createTemplateVersion(
  templateId: string,
  payload: {
    name?: string;
    description?: string;
    criteria: TemplateCriterion[];
    mandatory_remarks?: boolean;
    requires_evidence?: boolean;
  },
): Promise<InspectionTemplateDTO> {
  const { data } = await apiRequest<InspectionTemplateDTO>(
    `/quality/templates/${encodeURIComponent(templateId)}/versions`,
    jsonInit('POST', payload),
  );
  return data;
}

export async function createQualityInspection(payload: {
  material_item_id?: string;
  batch_id?: string;
  template_id?: string;
  inspection_type: string;
  decision: string;
  inspection_date: string;
  checks: Array<{
    name: string;
    unit: string;
    expected?: string | null;
    lower_tol?: string | null;
    upper_tol?: string | null;
    measured?: string | null;
    required: boolean;
    inclusive: boolean;
  }>;
  remarks?: string;
  corrective_action_ref?: string;
  document_ids?: string[];
}): Promise<QualityInspectionDTO> {
  const { data } = await apiRequest<QualityInspectionDTO>(
    '/quality/inspections',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchDocuments(params: {
  category?: 'certificates' | 'documents';
  documentType?: string;
  verificationStatus?: string;
  search?: string;
  page?: number;
} = {}): Promise<PageResponse<DocumentDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '30' });
  if (params.category) sp.set('category', params.category);
  if (params.documentType) sp.set('document_type', params.documentType);
  if (params.verificationStatus) sp.set('verification_status', params.verificationStatus);
  if (params.search) sp.set('search', params.search);
  const { data } = await apiRequest<PageResponse<DocumentDTO>>(`/documents?${sp.toString()}`);
  return data;
}

export async function fetchItemDocuments(itemId: string): Promise<DocumentDTO[]> {
  const { data } = await apiRequest<DocumentDTO[]>(
    `/inventory/items/${encodeURIComponent(itemId)}/documents`,
  );
  return data;
}

export async function uploadDocument(formData: FormData): Promise<DocumentDTO> {
  const { data } = await apiRequest<DocumentDTO>('/documents/upload', {
    method: 'POST',
    body: formData,
  });
  return data;
}

export async function verifyDocument(
  docId: string,
  payload: { decision: 'VERIFIED' | 'REJECTED'; remarks?: string },
): Promise<DocumentDTO> {
  const { data } = await apiRequest<DocumentDTO>(
    `/documents/${encodeURIComponent(docId)}/verify`,
    jsonInit('POST', payload),
  );
  return data;
}

export async function revokeDocument(docId: string, reason: string): Promise<DocumentDTO> {
  const { data } = await apiRequest<DocumentDTO>(
    `/documents/${encodeURIComponent(docId)}/revoke`,
    jsonInit('POST', { reason }),
  );
  return data;
}

export async function supersedeDocument(docId: string, formData: FormData): Promise<DocumentDTO> {
  const { data } = await apiRequest<DocumentDTO>(
    `/documents/${encodeURIComponent(docId)}/supersede`,
    { method: 'POST', body: formData },
  );
  return data;
}

export async function verifyDocumentChecksum(docId: string): Promise<ChecksumVerifyDTO> {
  const { data } = await apiRequest<ChecksumVerifyDTO>(
    `/documents/${encodeURIComponent(docId)}/verify-checksum`,
  );
  return data;
}

export function documentDownloadUrl(docId: string, inline = false): string {
  return `${API_BASE_URL}/documents/${encodeURIComponent(docId)}/download${inline ? '?inline=true' : ''}`;
}

export async function fetchNcrs(params: {
  status?: string;
  severity?: string;
  materialItemId?: string;
  search?: string;
  page?: number;
} = {}): Promise<PageResponse<NcrDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '30' });
  if (params.status) sp.set('status', params.status);
  if (params.severity) sp.set('severity', params.severity);
  if (params.materialItemId) sp.set('material_item_id', params.materialItemId);
  if (params.search) sp.set('search', params.search);
  const { data } = await apiRequest<PageResponse<NcrDTO>>(`/quality/ncrs?${sp.toString()}`);
  return data;
}

export async function createNcr(payload: Record<string, unknown>): Promise<NcrDTO> {
  const { data } = await apiRequest<NcrDTO>('/quality/ncrs', jsonInit('POST', payload));
  return data;
}

export async function updateNcr(ncrId: string, payload: Record<string, unknown>): Promise<NcrDTO> {
  const { data } = await apiRequest<NcrDTO>(
    `/quality/ncrs/${encodeURIComponent(ncrId)}`,
    jsonInit('PATCH', payload),
  );
  return data;
}

export async function closeNcr(
  ncrId: string,
  payload: { version: number; resolution: string; disposition_decision?: string },
): Promise<NcrDTO> {
  const { data } = await apiRequest<NcrDTO>(
    `/quality/ncrs/${encodeURIComponent(ncrId)}/close`,
    jsonInit('POST', payload),
  );
  return data;
}
