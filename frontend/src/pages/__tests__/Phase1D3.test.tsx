import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ShapePreview } from '../../components/ShapePreview';
import { AuthProvider } from '../../context/AuthContext';
import { ReportsPage } from '../ReportsPage';
import { WarehousesPage } from '../WarehousesPage';
import { WorkspacePage } from '../WorkspacePage';
import { factoryTodayDate } from '../../utils/factoryDate';

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const adminMe = {
  user: {
    id: 'u-1',
    email: 'admin@factory.in',
    full_name: 'Factory Admin',
    phone: null,
    account_status: 'ACTIVE',
  },
  active_organization: {
    org_id: 'org-1',
    org_code: 'FAC-1',
    org_name: 'Pune Precision Works',
    membership_id: 'm-1',
    role_codes: ['FACTORY_ADMIN'],
    permissions: [
      'inventory.read',
      'inventory.receive',
      'grades.read',
      'warehouses.read',
      'warehouses.manage',
      'financial.read',
      'reports.export',
      'inventory.reconcile',
    ],
    is_active: true,
    timezone: 'Asia/Kolkata',
  },
  available_organizations: [],
  role_codes: ['FACTORY_ADMIN'],
  permissions: [
    'inventory.read',
    'inventory.receive',
    'grades.read',
    'warehouses.read',
    'warehouses.manage',
    'financial.read',
    'reports.export',
    'inventory.reconcile',
  ],
  session_id: 's-1',
  factory_today: '2026-12-29',
};

function renderPage(el: JSX.Element, path = '/', routePath = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={routePath} element={el} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe('Phase 1D.3 shape preview, timezone, dashboard, warehouse tree & reports', () => {
  afterEach(() => vi.restoreAllMocks());

  it('prefers server factory_today and handles Asia/Kolkata formatting', () => {
    expect(factoryTodayDate('Asia/Kolkata', '2026-12-29')).toBe('2026-12-29');
    expect(factoryTodayDate('Asia/Kolkata', null)).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('renders proportional SVG shapes, schematic triangle note, and irregular placeholder', () => {
    const { rerender } = render(
      <ShapePreview shapeType="RECTANGULAR_SHEET" lengthMm="2500" widthMm="1250" thicknessMm="3" />,
    );
    expect(screen.getByText('Rectangle')).toBeInTheDocument();
    expect(screen.getByText('L 2500 mm')).toBeInTheDocument();

    rerender(<ShapePreview shapeType="TRIANGULAR_PLATE" baseMm="500" heightMm="300" />);
    expect(screen.getByText(/Schematic triangle preview/i)).toBeInTheDocument();

    rerender(<ShapePreview shapeType="IRREGULAR_SHEET" />);
    expect(screen.getByText('Engineering drawing required')).toBeInTheDocument();
  });

  it('renders real dashboard metrics and setup guide without developer jargon', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/auth/me')) return jsonRes(adminMe);
      if (url.includes('/analytics/dashboard')) {
        return jsonRes({
          factory_name: 'Pune Precision Works',
          factory_code: 'FAC-1',
          timezone: 'Asia/Kolkata',
          factory_today: '2026-12-29',
          date_from: '2026-11-30',
          date_to: '2026-12-29',
          setup_checklist: [
            { key: 'warehouse', label: 'Create warehouse', completed: true, href: '/warehouses' },
            { key: 'material', label: 'Receive first material', completed: false, href: '/receive' },
          ],
          valuation: {
            total_inr: '81778.13',
            currency: 'INR',
            items_valued: 5,
            items_missing_cost: 0,
            is_partial: false,
            restricted: false,
          },
          balances_by_unit: [
            {
              unit: 'pcs',
              physical_qty: '5',
              usable_qty: '5',
              reserved_qty: '0',
              issued_qty: '0',
              quarantined_qty: '0',
              scrapped_qty: '0',
              known_weight_kg: '371.719',
              item_count: 5,
            },
          ],
          counts: {
            total_items: 5,
            pending_inspections: 0,
            quarantined_lots_open: 0,
            active_reservations: 0,
            overdue_reservations: 0,
            low_stock_alerts: 1,
            out_of_stock_alerts: 0,
          },
          receipts_vs_issues: [],
          by_grade: [],
          by_warehouse: [],
          quality_distribution: [],
          scrap_trend: [],
          movement_activity: [],
          recent_receipts: [],
          low_stock_alerts: [],
        });
      }
      if (url.includes('/master/')) return jsonRes({ items: [], total: 0, page: 1, page_size: 25 });
      return jsonRes({}, 404);
    });

    renderPage(<WorkspacePage />);
    await waitFor(() => expect(screen.getByText(/81,778\.13/)).toBeInTheDocument());
    expect(screen.getByText('Getting Started with Your Factory')).toBeInTheDocument();
    expect(screen.queryByText(/Phase 1D/i)).not.toBeInTheDocument();
  });

  it('renders warehouse hierarchy and location details on click', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/auth/me')) return jsonRes(adminMe);
      if (url.includes('/analytics/warehouse-tree')) {
        return jsonRes([
          {
            id: 'wh-1',
            code: 'WH-000001',
            name: 'Main Store',
            address: null,
            is_active: true,
            locations: [
              {
                id: 'loc-1',
                code: 'LOC-000001',
                name: 'Rack A',
                warehouse_id: 'wh-1',
                parent_location_id: null,
                location_type: 'RACK',
                rack_code: null,
                bin_code: null,
                is_active: true,
                capacity_qty: '10',
                capacity_unit: 'pcs',
                utilization_pct: '30.0',
                qty_by_unit: { pcs: '3' },
                known_weight_kg: '220',
                value_inr: '49066.88',
                items_count: 3,
                restricted_count: 0,
                reserved_count: 0,
                children: [],
              },
            ],
          },
        ]);
      }
      return jsonRes({ items: [], total: 0, page: 1, page_size: 25 });
    });

    renderPage(<WarehousesPage />, '/warehouses', '/warehouses');
    await waitFor(() => expect(screen.getByText('Rack A')).toBeInTheDocument());
    await user.click(screen.getByText('Rack A'));
    expect(screen.getByText(/30\.0% used/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /View Stored Materials/i })).toHaveAttribute(
      'href',
      '/inventory?location=loc-1',
    );
  });

  it('renders authorized report export links for CSV, Excel, and PDF', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      if (String(input).includes('/auth/me')) return jsonRes(adminMe);
      return jsonRes({});
    });

    renderPage(<ReportsPage />, '/reports', '/reports');
    await waitFor(() => expect(screen.getByText('Current Stock Report')).toBeInTheDocument());
    expect(screen.getByText('Inventory Valuation Report')).toBeInTheDocument();
    expect(screen.getAllByText('CSV').length).toBe(9);
    expect(screen.getAllByText('Excel').length).toBe(9);
    expect(screen.getAllByText('PDF').length).toBe(9);
  });
});
