import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../../context/AuthContext';
import { RecallImpactPage } from '../RecallImpactPage';
import { TraceabilityExplorerPage } from '../TraceabilityExplorerPage';

const perms = [
  'traceability.read',
  'traceability.forward',
  'traceability.reverse',
  'traceability.export',
  'traceability.integrity',
  'recall.analyse',
];

const mockAuth = {
  user: { id: 'u1', email: 'qa@factory.test', full_name: 'QA Lead', is_active: true },
  active_organization: {
    org_id: 'o1',
    org_code: 'FAC-1',
    org_name: 'Pune Works',
    roles: ['QUALITY_INSPECTOR'],
    permissions: perms,
    timezone: 'Asia/Kolkata',
  },
  roles: ['QUALITY_INSPECTOR'],
  permissions: perms,
  available_organizations: [],
  session_id: 's1',
  session_expires_at: '2026-12-30T00:00:00Z',
  factory_today: '2026-12-29',
};

function renderPage(ui: React.ReactElement, route = '/traceability') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Phase 1E.2 Traceability & Recall', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('auto-loads default material explorer and supports search', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const s = String(url);
      if (s.includes('/auth/me')) {
        return new Response(JSON.stringify(mockAuth), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (s.includes('/traceability/explorer')) {
        const filtered = s.includes('q=HT-88');
        return new Response(
          JSON.stringify({
            category: 'all',
            sample_filter: 'all',
            summary: {
              all_materials: 2,
              raw_materials: 1,
              batches: 1,
              components: 1,
              remnants: 0,
              finished_products: 0,
              consumed: 0,
              quarantined: 0,
              rejected: 0,
            },
            items: filtered
              ? [
                  {
                    entity_type: 'MATERIAL_ITEM',
                    entity_id: 'm1',
                    code: 'MAT-000171',
                    description: 'SS 304 Sheet',
                    material_type: 'Raw Material',
                    shape_type: 'RECTANGULAR_SHEET',
                    grade_name: 'SS 304',
                    dimensions: '2500×1250×3 mm',
                    geometry_json: null,
                    length_mm: 2500,
                    width_mm: 1250,
                    diameter_mm: null,
                    inner_diameter_mm: null,
                    thickness_mm: 3,
                    batch_code: 'BAT-000037',
                    heat_number: 'HT-88',
                    status: 'AVAILABLE',
                    quality_status: 'PASSED',
                    storage_location: 'WH-01 / A1',
                    is_demo: true,
                    has_lineage: true,
                    created_date: '2026-12-30',
                    detail_href: '/inventory/items/m1',
                    recall_href: '/traceability/recall?sourceType=MATERIAL_ITEM&q=MAT-000171',
                  },
                ]
              : [
                  {
                    entity_type: 'MATERIAL_ITEM',
                    entity_id: 'm2',
                    code: 'CMP-000021',
                    description: 'Triangular Gusset',
                    material_type: 'Component',
                    shape_type: 'TRIANGULAR_PLATE',
                    grade_name: 'SS 304',
                    dimensions: null,
                    geometry_json: null,
                    length_mm: null,
                    width_mm: null,
                    diameter_mm: null,
                    inner_diameter_mm: null,
                    thickness_mm: 3,
                    batch_code: 'BAT-000037',
                    heat_number: 'HT-88',
                    status: 'INSTALLED',
                    quality_status: 'PASSED',
                    storage_location: 'WH-01 / B1',
                    is_demo: true,
                    has_lineage: true,
                    created_date: '2026-12-30',
                    detail_href: '/inventory/items/m2',
                    recall_href: null,
                  },
                ],
            total: 1,
            page: 1,
            page_size: 25,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
    });

    renderPage(<TraceabilityExplorerPage />, '/traceability');
    await waitFor(() => expect(screen.getByText('CMP-000021')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: /View Factory Network/i })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Global traceability search'), { target: { value: 'HT-88' } });
    fireEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => expect(screen.getByText('MAT-000171')).toBeInTheDocument());
  });

  it('displays read-only recall heat-number ambiguity picker', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const s = String(url);
      if (s.includes('/auth/me')) {
        return new Response(JSON.stringify(mockAuth), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (s.includes('/traceability/recall/analyse')) {
        return new Response(
          JSON.stringify({
            source_type: 'HEAT_NUMBER',
            source_label: 'Heat Number: HT-DUP',
            read_only_notice: 'READ-ONLY IMPACT ANALYSIS: No records modified.',
            ambiguous_heat_number: true,
            matching_batches: [
              {
                batch_id: 'b1',
                batch_code: 'BAT-000001',
                heat_number: 'HT-DUP',
                supplier_id: 's1',
                supplier_name: 'Mill A',
                grade_name: 'SS 304',
                received_date: '2026-12-29',
              },
              {
                batch_id: 'b2',
                batch_code: 'BAT-000002',
                heat_number: 'HT-DUP',
                supplier_id: 's2',
                supplier_name: 'Mill B',
                grade_name: 'SS 304',
                received_date: '2026-12-29',
              },
            ],
            has_multi_input_uncertainty: false,
            truncated: false,
            warnings: ['Heat number exists across 2 different suppliers.'],
            summary_counts: { matching_batches: 2, affected_items: 0, affected_products: 0 },
            stock_totals_by_unit: {},
            affected_items: [],
            affected_products: [],
            quality_records: [],
            graph: null,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
    });

    renderPage(<RecallImpactPage />, '/traceability/recall');
    await waitFor(() => expect(screen.getByText('Recall Impact Analysis')).toBeInTheDocument());
    fireEvent.change(screen.getByPlaceholderText('e.g. HT-SMP-2617'), { target: { value: 'HT-DUP' } });
    fireEvent.click(screen.getByRole('button', { name: 'Analyse Impact' }));
    await waitFor(() => expect(screen.getByText('Select Specific Batch to Analyse')).toBeInTheDocument());
    expect(screen.getByText('Mill A')).toBeInTheDocument();
    expect(screen.getByText('Mill B')).toBeInTheDocument();
  });
});
