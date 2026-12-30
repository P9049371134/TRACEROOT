import { API_BASE_URL, apiRequest } from './client';
import type {
  CodeFormat,
  ErrorLevel,
  IdentifierDTO,
  IdentifierTargetType,
  LabelLayoutMode,
  LabelPreviewResponse,
  LabelTemplateDTO,
  PageResult,
  PayloadMode,
  PrinterDpi,
  PublicVerifyResponse,
  ScanEventDTO,
  ScanResolveResponse,
  ScanSource,
} from '../types/identifiers';

export async function listIdentifiers(params: {
  q?: string;
  status?: string;
  codeFormat?: string;
  page?: number;
  pageSize?: number;
}): Promise<PageResult<IdentifierDTO>> {
  const sp = new URLSearchParams();
  if (params.q) sp.set('q', params.q);
  if (params.status) sp.set('status', params.status);
  if (params.codeFormat) sp.set('code_format', params.codeFormat);
  sp.set('page', String(params.page ?? 1));
  sp.set('page_size', String(params.pageSize ?? 25));
  const { data } = await apiRequest<PageResult<IdentifierDTO>>(`/identifiers?${sp.toString()}`);
  return data;
}

export async function createIdentifier(payload: {
  target_type: IdentifierTargetType;
  target_id: string;
  code_format: CodeFormat;
  payload_mode: PayloadMode;
  legacy_payload?: string;
}): Promise<IdentifierDTO> {
  const { data } = await apiRequest<IdentifierDTO>('/identifiers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function revokeIdentifier(id: string, reason: string): Promise<IdentifierDTO> {
  const { data } = await apiRequest<IdentifierDTO>(`/identifiers/${encodeURIComponent(id)}/revoke`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason }),
  });
  return data;
}

export async function replaceIdentifier(
  id: string,
  payload: { reason: string; code_format?: CodeFormat; payload_mode?: PayloadMode },
): Promise<IdentifierDTO> {
  const { data } = await apiRequest<IdentifierDTO>(
    `/identifiers/${encodeURIComponent(id)}/replace`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export async function publishIdentifier(
  id: string,
  payload: { is_published: boolean; public_display_name?: string; public_notes?: string },
): Promise<IdentifierDTO> {
  const { data } = await apiRequest<IdentifierDTO>(
    `/identifiers/${encodeURIComponent(id)}/publish`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export function identifierSvgUrl(
  id: string,
  opts: {
    sizeMm?: number;
    errorLevel?: ErrorLevel;
    inverse?: boolean;
    symbolOnly?: boolean;
    engraving?: boolean;
  } = {},
): string {
  const sp = new URLSearchParams({
    size_mm: String(opts.sizeMm ?? 25),
    error_level: opts.errorLevel ?? 'M',
    inverse: String(opts.inverse ?? false),
    symbol_only: String(opts.symbolOnly ?? false),
    engraving: String(opts.engraving ?? false),
  });
  return `${API_BASE_URL}/identifiers/${encodeURIComponent(id)}/svg?${sp.toString()}`;
}

export function identifierPngUrl(
  id: string,
  opts: { sizeMm?: number; dpi?: number; inverse?: boolean; symbolOnly?: boolean } = {},
): string {
  const sp = new URLSearchParams({
    size_mm: String(opts.sizeMm ?? 25),
    dpi: String(opts.dpi ?? 300),
    inverse: String(opts.inverse ?? false),
    symbol_only: String(opts.symbolOnly ?? false),
  });
  return `${API_BASE_URL}/identifiers/${encodeURIComponent(id)}/png?${sp.toString()}`;
}

export function identifierPdfUrl(
  id: string,
  opts: {
    templateId?: string;
    widthMm?: number;
    heightMm?: number;
    symbolSizeMm?: number;
    marginMm?: number;
    fontSizePt?: number;
    layoutMode?: LabelLayoutMode;
    fields?: string[];
    showBorder?: boolean;
    dpi?: PrinterDpi;
  } = {},
): string {
  const sp = new URLSearchParams();
  if (opts.templateId) sp.set('template_id', opts.templateId);
  if (opts.widthMm !== undefined) sp.set('width_mm', String(opts.widthMm));
  if (opts.heightMm !== undefined) sp.set('height_mm', String(opts.heightMm));
  if (opts.symbolSizeMm !== undefined) sp.set('symbol_size_mm', String(opts.symbolSizeMm));
  if (opts.marginMm !== undefined) sp.set('margin_mm', String(opts.marginMm));
  if (opts.fontSizePt !== undefined) sp.set('font_size_pt', String(opts.fontSizePt));
  if (opts.layoutMode !== undefined) sp.set('layout_mode', opts.layoutMode);
  if (opts.fields !== undefined) sp.set('fields', opts.fields.join(','));
  if (opts.showBorder !== undefined) sp.set('show_border', String(opts.showBorder));
  if (opts.dpi !== undefined) sp.set('dpi', String(opts.dpi));
  return `${API_BASE_URL}/identifiers/${encodeURIComponent(id)}/label.pdf?${sp.toString()}`;
}

export async function exportBulkLabels(payload: {
  identifier_ids?: string[];
  material_item_ids?: string[];
  batch_id?: string;
  export_format: 'pdf' | 'zip_svg' | 'zip_png';
  code_format: CodeFormat;
  width_mm: number;
  height_mm: number;
  symbol_size_mm: number;
  cols: number;
  rows: number;
  copy_count: number;
  start_position: number;
  show_border: boolean;
}): Promise<{ blob: Blob; filename: string; warning: string | null }> {
  const csrfMatch = document.cookie.match(/(?:^|;\s*)traceroot_csrf=([^;]*)/);
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (csrfMatch?.[1]) headers['X-CSRF-Token'] = decodeURIComponent(csrfMatch[1]);
  const res = await fetch(`${API_BASE_URL}/identifiers/bulk-export`, {
    method: 'POST',
    credentials: 'include',
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let msg = `Export failed (HTTP ${res.status})`;
    try {
      const err = (await res.json()) as { error?: { message?: string } };
      if (err.error?.message) msg = err.error.message;
    } catch {
      /* ignore non-JSON */
    }
    throw new Error(msg);
  }
  const cd = res.headers.get('Content-Disposition') ?? '';
  const m = cd.match(/filename="([^"]+)"/);
  return {
    blob: await res.blob(),
    filename: m?.[1] ?? `traceroot-labels.${payload.export_format === 'pdf' ? 'pdf' : 'zip'}`,
    warning: res.headers.get('X-Duplicate-Warning'),
  };
}

export async function previewLabelLayout(payload: {
  identifier_id?: string | null;
  code_format: CodeFormat;
  width_mm: number;
  height_mm: number;
  symbol_size_mm: number;
  margin_mm: number;
  font_size_pt: number;
  layout_mode: LabelLayoutMode;
  show_border: boolean;
  fields: string[];
  dpi: PrinterDpi;
  sample_values?: Record<string, string>;
}): Promise<LabelPreviewResponse> {
  const { data } = await apiRequest<LabelPreviewResponse>('/label-templates/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function listLabelTemplates(): Promise<LabelTemplateDTO[]> {
  const { data } = await apiRequest<LabelTemplateDTO[]>('/label-templates');
  return data;
}

export async function createLabelTemplate(payload: {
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
  layout_mode?: LabelLayoutMode;
  show_border: boolean;
  fields: string[];
}): Promise<LabelTemplateDTO> {
  const { data } = await apiRequest<LabelTemplateDTO>('/label-templates', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function updateLabelTemplate(
  id: string,
  payload: {
    name?: string;
    template_category?: string;
    code_format?: CodeFormat;
    width_mm?: number;
    height_mm?: number;
    symbol_size_mm?: number;
    margin_mm?: number;
    font_size_pt?: number;
    alignment?: 'LEFT' | 'CENTER' | 'RIGHT';
    orientation?: 'LANDSCAPE' | 'PORTRAIT';
    layout_mode?: LabelLayoutMode;
    show_border?: boolean;
    fields?: string[];
  },
): Promise<LabelTemplateDTO> {
  const { data } = await apiRequest<LabelTemplateDTO>(`/label-templates/${encodeURIComponent(id)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function duplicateLabelTemplate(id: string): Promise<LabelTemplateDTO> {
  const { data } = await apiRequest<LabelTemplateDTO>(
    `/label-templates/${encodeURIComponent(id)}/duplicate`,
    { method: 'POST' },
  );
  return data;
}

export async function resolveScan(
  rawValue: string,
  scanSource: ScanSource,
): Promise<ScanResolveResponse> {
  const { data } = await apiRequest<ScanResolveResponse>('/scans/resolve', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ raw_value: rawValue, scan_source: scanSource }),
  });
  return data;
}

export async function decodeBarcodeImage(
  file: File,
): Promise<{ count: number; results: Array<{ format: string; text: string }> }> {
  const fd = new FormData();
  fd.append('file', file);
  const { data } = await apiRequest<{
    count: number;
    results: Array<{ format: string; text: string }>;
  }>('/scans/decode-image', { method: 'POST', body: fd });
  return data;
}

export async function listScanHistory(params: {
  scanResult?: string;
  anomaliesOnly?: boolean;
  page?: number;
  pageSize?: number;
}): Promise<PageResult<ScanEventDTO>> {
  const sp = new URLSearchParams();
  if (params.scanResult) sp.set('scan_result', params.scanResult);
  if (params.anomaliesOnly) sp.set('anomalies_only', 'true');
  sp.set('page', String(params.page ?? 1));
  sp.set('page_size', String(params.pageSize ?? 30));
  const { data } = await apiRequest<PageResult<ScanEventDTO>>(`/scans/history?${sp.toString()}`);
  return data;
}

export function scanHistoryExportUrl(): string {
  return `${API_BASE_URL}/scans/history/export`;
}

export async function reviewScanEvent(scanId: string, reviewNotes: string): Promise<ScanEventDTO> {
  const { data } = await apiRequest<ScanEventDTO>(
    `/scans/${encodeURIComponent(scanId)}/review`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ review_notes: reviewNotes }),
    },
  );
  return data;
}

export async function fetchPublicVerification(token: string): Promise<PublicVerifyResponse> {
  const { data } = await apiRequest<PublicVerifyResponse>(
    `/public/verify/${encodeURIComponent(token)}`,
    { suppressAuthRedirect: true },
  );
  return data;
}
