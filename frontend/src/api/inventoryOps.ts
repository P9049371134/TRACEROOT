import { apiRequest } from './client';
import type { PageResponse } from '../types/inventory';
import type {
  ExpireReservationsResponse,
  InspectionDTO,
  LocationTransferDTO,
  MaterialHistoryDTO,
  MaterialIssueDTO,
  MaterialReturnDTO,
  ReconciliationReportDTO,
  ReservationDTO,
  ScrapRecordDTO,
  StockLedgerEntryDTO,
  TransactionReversalDTO,
} from '../types/inventoryOps';

function jsonInit(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  };
}

export function makeIdempotencyKey(prefix: string): string {
  const rand =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}-${rand}`;
}

export async function fetchReservations(params: {
  search?: string;
  status?: string;
  page?: number;
} = {}): Promise<PageResponse<ReservationDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  if (params.search) sp.set('search', params.search);
  if (params.status) sp.set('status', params.status);
  const { data } = await apiRequest<PageResponse<ReservationDTO>>(
    `/inventory/reservations?${sp.toString()}`,
  );
  return data;
}

export async function createReservation(payload: Record<string, unknown>): Promise<ReservationDTO> {
  const { data } = await apiRequest<ReservationDTO>(
    '/inventory/reservations',
    jsonInit('POST', payload),
  );
  return data;
}

export async function releaseReservation(
  reservationId: string,
  payload: Record<string, unknown>,
): Promise<ReservationDTO> {
  const { data } = await apiRequest<ReservationDTO>(
    `/inventory/reservations/${encodeURIComponent(reservationId)}/release`,
    jsonInit('POST', payload),
  );
  return data;
}

export async function expireReservations(): Promise<ExpireReservationsResponse> {
  const { data } = await apiRequest<ExpireReservationsResponse>(
    '/inventory/reservations/expire',
    jsonInit('POST'),
  );
  return data;
}

export async function fetchIssues(params: {
  search?: string;
  status?: string;
  page?: number;
} = {}): Promise<PageResponse<MaterialIssueDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  if (params.search) sp.set('search', params.search);
  if (params.status) sp.set('status', params.status);
  const { data } = await apiRequest<PageResponse<MaterialIssueDTO>>(
    `/inventory/issues?${sp.toString()}`,
  );
  return data;
}

export async function createIssue(payload: Record<string, unknown>): Promise<MaterialIssueDTO> {
  const { data } = await apiRequest<MaterialIssueDTO>(
    '/inventory/issues',
    jsonInit('POST', payload),
  );
  return data;
}

export async function createReturn(payload: Record<string, unknown>): Promise<MaterialReturnDTO> {
  const { data } = await apiRequest<MaterialReturnDTO>(
    '/inventory/returns',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchTransfers(params: {
  search?: string;
  page?: number;
} = {}): Promise<PageResponse<LocationTransferDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  if (params.search) sp.set('search', params.search);
  const { data } = await apiRequest<PageResponse<LocationTransferDTO>>(
    `/inventory/transfers?${sp.toString()}`,
  );
  return data;
}

export async function createTransfer(
  payload: Record<string, unknown>,
): Promise<LocationTransferDTO> {
  const { data } = await apiRequest<LocationTransferDTO>(
    '/inventory/transfers',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchScrapRecords(params: {
  page?: number;
} = {}): Promise<PageResponse<ScrapRecordDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  const { data } = await apiRequest<PageResponse<ScrapRecordDTO>>(
    `/inventory/scrap?${sp.toString()}`,
  );
  return data;
}

export async function createScrap(payload: Record<string, unknown>): Promise<ScrapRecordDTO> {
  const { data } = await apiRequest<ScrapRecordDTO>(
    '/inventory/scrap',
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchReversals(params: {
  page?: number;
} = {}): Promise<PageResponse<TransactionReversalDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '25' });
  const { data } = await apiRequest<PageResponse<TransactionReversalDTO>>(
    `/inventory/reversals?${sp.toString()}`,
  );
  return data;
}

export async function createReversal(
  payload: Record<string, unknown>,
): Promise<TransactionReversalDTO> {
  const { data } = await apiRequest<TransactionReversalDTO>(
    '/inventory/reversals',
    jsonInit('POST', payload),
  );
  return data;
}

export async function inspectItem(
  itemId: string,
  payload: Record<string, unknown>,
): Promise<InspectionDTO> {
  const { data } = await apiRequest<InspectionDTO>(
    `/inventory/items/${encodeURIComponent(itemId)}/inspect`,
    jsonInit('POST', payload),
  );
  return data;
}

export async function inspectBatch(
  batchId: string,
  payload: Record<string, unknown>,
): Promise<InspectionDTO> {
  const { data } = await apiRequest<InspectionDTO>(
    `/inventory/batches/${encodeURIComponent(batchId)}/inspect`,
    jsonInit('POST', payload),
  );
  return data;
}

export async function fetchStockLedger(params: {
  search?: string;
  reason?: string;
  dateFrom?: string;
  dateTo?: string;
  page?: number;
} = {}): Promise<PageResponse<StockLedgerEntryDTO>> {
  const sp = new URLSearchParams({ page: String(params.page ?? 1), page_size: '30' });
  if (params.search) sp.set('search', params.search);
  if (params.reason) sp.set('reason', params.reason);
  if (params.dateFrom) sp.set('date_from', params.dateFrom);
  if (params.dateTo) sp.set('date_to', params.dateTo);
  const { data } = await apiRequest<PageResponse<StockLedgerEntryDTO>>(
    `/inventory/ledger?${sp.toString()}`,
  );
  return data;
}

export async function fetchMaterialHistory(itemId: string): Promise<MaterialHistoryDTO> {
  const { data } = await apiRequest<MaterialHistoryDTO>(
    `/inventory/items/${encodeURIComponent(itemId)}/history`,
  );
  return data;
}

export async function fetchReconciliation(): Promise<ReconciliationReportDTO> {
  const { data } = await apiRequest<ReconciliationReportDTO>('/inventory/reconciliation');
  return data;
}
