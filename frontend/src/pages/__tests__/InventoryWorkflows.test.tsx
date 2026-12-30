import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../../context/AuthContext';
import { MaterialDetailPage } from '../MaterialDetailPage';
import { ReconciliationPage } from '../ReconciliationPage';
import { WorkspacePage } from '../WorkspacePage';

const mockAdminMe = {
  user: {
    id: 'u-admin',
    email: 'admin@factory.in',
    full_name: 'Plant Admin',
    phone: null,
    account_status: 'ACTIVE',
  },
  active_organization: {
    org_id: 'org-1',
    org_code: 'PLANT-01',
    org_name: 'Pune Plant',
    membership_id: 'mem-1',
    role_codes: ['FACTORY_ADMIN'],
    permissions: [
      'inventory.read',
      'inventory.reserve',
      'inventory.release',
      'inventory.issue',
      'inventory.return',
      'inventory.transfer',
      'inventory.scrap',
      'inventory.reverse',
      'inventory.reconcile',
      'inventory.history',
      'quality.inspect',
      'quality.approve',
      'quality.reject',
      'financial.read',
    ],
    is_active: true,
  },
  available_organizations: [],
  role_codes: ['FACTORY_ADMIN'],
  permissions: [
    'inventory.read',
    'inventory.reserve',
    'inventory.release',
    'inventory.issue',
    'inventory.return',
    'inventory.transfer',
    'inventory.scrap',
    'inventory.reverse',
    'inventory.reconcile',
    'inventory.history',
    'quality.inspect',
    'quality.approve',
    'quality.reject',
    'financial.read',
  ],
  session_id: 'sess-admin',
};

function makeItem(quality: string, usable: boolean) {
  return {
    id: 'item-1',
    code: 'MAT-000001',
    legacy_code: null,
    batch_id: 'batch-1',
    batch_code: 'BAT-000001',
    heat_number: 'HT-9001',
    material_grade_id: 'grd-1',
    grade_name: 'SS 304',
    grade_code: 'GRD-000001',
    description: 'SS 304 3mm Sheet',
    material_category: 'SHEET',
    shape_type: 'RECTANGULAR_SHEET',
    tracking_mode: 'SERIALIZED',
    length_mm: '2500',
    width_mm: '1250',
    thickness_mm: '3',
    diameter_mm: null,
    inner_diameter_mm: null,
    base_mm: null,
    height_mm: null,
    area_mm2: '3125000',
    area_provenance: 'CALCULATED_FORMULA',
    volume_mm3: '9375000',
    calculated_weight_kg: '74.343750',
    measured_weight_kg: null,
    weight_provenance: 'ESTIMATED_THEORETICAL',
    density_snapshot_kg_m3: '7930.000',
    warehouse_id: 'wh-1',
    warehouse_name: 'Main Store',
    storage_location_id: 'loc-1',
    storage_location_code: 'LOC-000001',
    original_qty: '1',
    available_qty: '1',
    reserved_qty: '0',
    issued_qty: '0',
    installed_qty: '0',
    removed_qty: '0',
    scrapped_qty: '0',
    consumed_by_cutting_qty: '0',
    unit: 'pcs',
    status: 'AVAILABLE',
    quality_disposition: quality,
    usable_for_production: usable,
    received_date: '2026-12-28',
    unit_cost: '16355.63',
    total_cost: '16355.63',
    currency: 'INR',
    created_at: '2026-12-28T10:00:00Z',
    version: 1,
  };
}

function makeHistory(quality: string, blockReason: string | null) {
  return {
    material_item_id: 'item-1',
    material_code: 'MAT-000001',
    effective_quality_disposition: quality,
    quality_block_reason: blockReason,
    batch_quality_disposition: quality,
    item_quality_disposition: quality,
    location_balances: [
      {
        id: 'lb-1',
        material_item_id: 'item-1',
        warehouse_id: 'wh-1',
        warehouse_name: 'Main Store',
        storage_location_id: 'loc-1',
        storage_location_code: 'LOC-000001',
        available_qty: '1',
        reserved_qty: '0',
        unit: 'pcs',
        version: 1,
      },
    ],
    reservations: [],
    issues: [],
    returns: [],
    transfers: [],
    scrap_records: [],
    reversals: [],
    inspections: [],
    ledger_entries: [],
  };
}

function renderRoute(element: JSX.Element, initialPath: string, routePath: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <MemoryRouter initialEntries={[initialPath]}>
          <Routes>
            <Route path={routePath} element={element} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('Phase 1D.2 inventory workflows', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('blocks Reserve and Issue with clear explanation when material is awaiting QC', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/auth/me')) return jsonRes(mockAdminMe);
      if (url.includes('/history')) {
        return jsonRes(makeHistory('PENDING', 'Material awaiting quality inspection.'));
      }
      if (url.includes('/inventory/items/item-1')) return jsonRes(makeItem('PENDING', false));
      return jsonRes({}, 404);
    });

    renderRoute(<MaterialDetailPage />, '/inventory/items/item-1', '/inventory/items/:itemId');

    await waitFor(() => expect(screen.getByText('MAT-000001')).toBeInTheDocument());
    expect(screen.getAllByText(/Material awaiting quality inspection\./i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('button', { name: 'Reserve' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Issue' })).toBeDisabled();
  });

  it('opens Reserve confirmation panel with live before/after balances for PASSED stock', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/auth/me')) return jsonRes(mockAdminMe);
      if (url.includes('/history')) return jsonRes(makeHistory('PASSED', null));
      if (url.includes('/inventory/items/item-1')) return jsonRes(makeItem('PASSED', true));
      return jsonRes({}, 404);
    });

    renderRoute(<MaterialDetailPage />, '/inventory/items/item-1', '/inventory/items/:itemId');

    await waitFor(() => expect(screen.getByRole('button', { name: 'Reserve' })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: 'Reserve' }));

    expect(screen.getByText(/Confirm reserve — MAT-000001/i)).toBeInTheDocument();
    expect(screen.getByText(/After Action:/i)).toBeInTheDocument();
    expect(screen.getByText(/Avail 0 · Res 1 · Iss 0 pcs/i)).toBeInTheDocument();
  });

  it('renders reconciliation discrepancies clearly without mutating data', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/auth/me')) return jsonRes(mockAdminMe);
      if (url.includes('/inventory/reconciliation')) {
        return jsonRes({
          generated_at: '2026-12-29T00:00:00Z',
          items_checked: 5,
          batches_checked: 1,
          is_balanced: false,
          discrepancy_count: 1,
          discrepancies: [
            {
              check_type: 'FINANCIAL_ALLOCATION_MISMATCH',
              severity: 'WARNING',
              entity_type: 'material_batch',
              entity_id: 'batch-1',
              entity_code: 'BAT-000001',
              expected_value: '81778.13',
              actual_value: '81778.15',
              difference: '0.02',
              message: 'Sum of allocated item costs does not equal batch purchase cost.',
            },
          ],
        });
      }
      return jsonRes({}, 404);
    });

    renderRoute(<ReconciliationPage />, '/reconciliation', '/reconciliation');

    await waitFor(() => expect(screen.getByText('DISCREPANCIES FOUND')).toBeInTheDocument());
    expect(screen.getByText('FINANCIAL_ALLOCATION_MISMATCH')).toBeInTheDocument();
    expect(screen.getByText('81778.15')).toBeInTheDocument();
    expect(screen.getByText('0.02')).toBeInTheDocument();
  });

  it('keeps primary Workspace free of internal phase labels', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/auth/me')) return jsonRes(mockAdminMe);
      if (url.includes('/version')) return jsonRes({ version: '2.0.0' });
      if (url.includes('/ready')) return jsonRes({ status: 'ready' });
      if (url.includes('/health')) return jsonRes({ status: 'ok' });
      return jsonRes({}, 404);
    });

    renderRoute(<WorkspacePage />, '/', '/');
    await waitFor(() => expect(screen.getByText('Factory Operations')).toBeInTheDocument());
    expect(screen.queryByText(/Phase 1D\.1/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Phase 1C/i)).not.toBeInTheDocument();
  });
});
