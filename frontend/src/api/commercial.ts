import { API_BASE_URL, apiRequest } from './client';

export interface MachineProfileDTO {
  id: string;
  code: string;
  name: string;
  machine_type: string;
  bed_length_mm: string | null;
  bed_width_mm: string | null;
  hourly_operating_cost_inr: string;
  setup_cost_inr: string;
  piercing_time_sec: string;
  piercing_cost_inr: string;
  electricity_cost_per_hr_inr: string;
  labour_cost_per_hr_inr: string;
  consumables_cost_per_hr_inr: string;
  maintenance_cost_per_hr_inr: string;
  includes_in_hourly: Record<string, boolean>;
  capacity_hours_per_day: string;
  status: string;
  notes: string | null;
}

export interface CostEstimateResultDTO {
  quantity: string;
  supply_mode: string;
  material_cost_inr: string;
  scrap_recovery_credit_inr: string;
  setup_cost_inr: string;
  total_run_minutes: string;
  machine_operating_cost_inr: string;
  electricity_cost_inr: string;
  labour_cost_inr: string;
  consumables_cost_inr: string;
  maintenance_cost_inr: string;
  piercing_cost_inr: string;
  excluded_double_count_categories: string[];
  overhead_inr: string;
  total_internal_cost_inr: string;
  unit_internal_cost_inr: string;
  pricing_mode: string;
  unit_price_inr: string;
  line_total_inr: string;
  profit_inr: string;
  actual_margin_pct: string | null;
  actual_markup_pct: string | null;
}

export interface QuotationDTO {
  id: string;
  code: string;
  revision_number: number;
  customer_id: string;
  customer_name: string | null;
  status: string;
  validity_days: number;
  valid_until: string | null;
  subtotal_inr: string;
  discount_amount_inr: string;
  taxable_amount_inr: string;
  tax_amount_inr: string;
  grand_total_inr: string;
  internal_total_cost_inr?: string;
  internal_profit_inr?: string;
  internal_margin_pct?: string | null;
  created_at: string;
}

export interface JobCardDTO {
  id: string;
  code: string;
  operation_name: string;
  machine_profile_id: string | null;
  assigned_operator_id?: string | null;
  production_order_id?: string | null;
  required_qty: string;
  completed_qty: string;
  estimated_minutes: number;
  actual_minutes: number;
  scheduled_start: string | null;
  scheduled_end: string | null;
  status: string;
  priority: string;
  instructions: string | null;
  issue_report: string | null;
}

export async function fetchMachines(): Promise<MachineProfileDTO[]> {
  const { data } = await apiRequest<MachineProfileDTO[]>('/commercial/machines');
  return data;
}

export async function createMachine(payload: Record<string, unknown>): Promise<MachineProfileDTO> {
  const { data } = await apiRequest<MachineProfileDTO>('/commercial/machines', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function estimateCost(payload: Record<string, unknown>): Promise<CostEstimateResultDTO> {
  const { data } = await apiRequest<CostEstimateResultDTO>('/commercial/estimate-cost', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export interface NestingCostComponentDTO {
  part_id: string;
  label: string;
  quantity: number;
  unit_area_mm2: string;
  unit_perimeter_mm: string;
  holes_total: number;
  pierces_per_unit: number;
  estimate: CostEstimateResultDTO;
}

export interface NestingCostEstimateDTO {
  source: {
    nesting_job_id: string;
    nesting_job_code: string;
    candidate_index: number;
    strategy: string | null;
    is_demo: boolean;
    machine_profile_id: string | null;
    machine_name: string | null;
    material_item_ids: string[];
    has_unknown_material_cost: boolean;
  };
  sheet_summary: {
    sheets_used: number;
    utilization_pct: string;
    total_stock_area_mm2: string;
    total_parts_area_mm2: string;
    total_remaining_area_mm2: string;
  };
  components: NestingCostComponentDTO[];
  totals: {
    quantity: string;
    total_run_minutes: string;
    material_cost_inr: string;
    scrap_recovery_credit_inr: string;
    setup_cost_inr: string;
    machine_operating_cost_inr: string;
    electricity_cost_inr: string;
    labour_cost_inr: string;
    consumables_cost_inr: string;
    maintenance_cost_inr: string;
    piercing_cost_inr: string;
    overhead_inr: string;
    total_internal_cost_inr: string;
    total_price_inr: string;
    profit_inr: string;
    actual_margin_pct: string | null;
    actual_markup_pct: string | null;
  };
}

export async function estimateFromNesting(payload: Record<string, unknown>): Promise<NestingCostEstimateDTO> {
  const { data } = await apiRequest<NestingCostEstimateDTO>('/commercial/estimate-from-nesting', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function fetchQuotations(): Promise<QuotationDTO[]> {
  const { data } = await apiRequest<QuotationDTO[]>('/commercial/quotations');
  return data;
}

export async function createQuotation(payload: Record<string, unknown>): Promise<QuotationDTO> {
  const { data } = await apiRequest<QuotationDTO>('/commercial/quotations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export function quotationPdfUrl(id: string): string {
  return `${API_BASE_URL}/commercial/quotations/${encodeURIComponent(id)}/pdf`;
}

export async function convertQuotationToSO(id: string): Promise<{ id: string; code: string }> {
  const { data } = await apiRequest<{ id: string; code: string }>(
    `/ops/sales-orders/from-quotation/${encodeURIComponent(id)}`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ priority: 'NORMAL' }),
    },
  );
  return data;
}

export async function fetchJobCards(): Promise<JobCardDTO[]> {
  const { data } = await apiRequest<JobCardDTO[]>('/ops/job-cards');
  return data;
}

export async function transitionJobCard(
  id: string,
  targetStatus: string,
  issueReport?: string,
): Promise<{ id: string; code: string; status: string }> {
  const { data } = await apiRequest<{ id: string; code: string; status: string }>(
    `/ops/job-cards/${encodeURIComponent(id)}/transition`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_status: targetStatus, issue_report: issueReport }),
    },
  );
  return data;
}

export async function fetchSalesOrders(): Promise<Array<Record<string, unknown>>> {
  const { data } = await apiRequest<Array<Record<string, unknown>>>('/ops/sales-orders');
  return data;
}

export async function fetchFeedback(): Promise<Array<Record<string, unknown>>> {
  const { data } = await apiRequest<Array<Record<string, unknown>>>('/ops/feedback');
  return data;
}

export async function submitFeedback(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  const { data } = await apiRequest<Record<string, unknown>>('/ops/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function transitionQuotation(id: string, targetStatus: string): Promise<QuotationDTO> {
  const { data } = await apiRequest<QuotationDTO>(
    `/commercial/quotations/${encodeURIComponent(id)}/transition`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_status: targetStatus }),
    },
  );
  return data;
}

export async function reviseQuotation(id: string): Promise<QuotationDTO> {
  const { data } = await apiRequest<QuotationDTO>(
    `/commercial/quotations/${encodeURIComponent(id)}/revise`,
    { method: 'POST' },
  );
  return data;
}

export async function fetchEnquiries(): Promise<Array<Record<string, unknown>>> {
  const { data } = await apiRequest<Array<Record<string, unknown>>>('/ops/enquiries');
  return data;
}

export async function createEnquiry(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  const { data } = await apiRequest<Record<string, unknown>>('/ops/enquiries', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function fetchProductionOrders(): Promise<Array<Record<string, unknown>>> {
  const { data } = await apiRequest<Array<Record<string, unknown>>>('/ops/production-orders');
  return data;
}

export async function createProductionOrder(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  const { data } = await apiRequest<Record<string, unknown>>('/ops/production-orders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function createJobCard(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  const { data } = await apiRequest<Record<string, unknown>>('/ops/job-cards', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function rescheduleJobCard(
  id: string,
  payload: {
    machine_profile_id?: string | null;
    assigned_operator_id?: string | null;
    scheduled_start: string;
    scheduled_end: string;
    reason?: string;
  },
): Promise<Record<string, unknown>> {
  const { data } = await apiRequest<Record<string, unknown>>(
    `/ops/job-cards/${encodeURIComponent(id)}/schedule`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  );
  return data;
}

export async function fetchDispatches(): Promise<Array<Record<string, unknown>>> {
  const { data } = await apiRequest<Array<Record<string, unknown>>>('/ops/dispatches');
  return data;
}

export interface EligibleDispatchProductDTO {
  id: string;
  serial_number: string;
  product_id: string;
  product_code: string;
  product_name: string;
  bom_revision_label: string | null;
  quality_disposition: string;
  status: string;
}

export async function fetchEligibleDispatchProducts(
  salesOrderId: string,
): Promise<EligibleDispatchProductDTO[]> {
  const { data } = await apiRequest<EligibleDispatchProductDTO[]>(
    `/ops/dispatches/eligible-products?sales_order_id=${encodeURIComponent(salesOrderId)}`,
  );
  return data;
}

export async function createDispatch(payload: {
  sales_order_id: string;
  sales_order_line_index: number;
  product_instance_ids: string[];
  vehicle_number?: string;
  transporter_name?: string;
  delivery_challan_ref?: string;
}): Promise<{ id: string; code: string; status: string; delivery_challan_ref: string; dispatched_count: number }> {
  const { data } = await apiRequest<{
    id: string;
    code: string;
    status: string;
    delivery_challan_ref: string;
    dispatched_count: number;
  }>('/ops/dispatches', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return data;
}

export function deliveryChallanPdfUrl(dispatchId: string): string {
  return `${API_BASE_URL}/ops/dispatches/${encodeURIComponent(dispatchId)}/challan-pdf`;
}

export async function confirmDelivery(id: string, notes = 'Delivered and acknowledged'): Promise<Record<string, unknown>> {
  const { data } = await apiRequest<Record<string, unknown>>(
    `/ops/dispatches/${encodeURIComponent(id)}/deliver`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ proof_of_delivery_notes: notes }),
    },
  );
  return data;
}
