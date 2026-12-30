import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { AssemblyWorkspacePage } from '../AssemblyWorkspacePage';
import { ProductsPage } from '../ProductsPage';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      user: { id: 'u1', full_name: 'Admin', email: 'a@example.invalid' },
      active_organization: { org_id: 'o1', org_code: 'TR-001', org_name: 'TRACEROOT Industries', timezone: 'Asia/Kolkata' },
      permissions: [
        'products.read', 'products.manage', 'bom.read', 'bom.manage', 'bom.approve',
        'assemblies.read', 'assemblies.manage', 'assemblies.execute', 'assemblies.approve', 'assemblies.replace',
        'quality.inspect', 'financial.read', 'traceability.read', 'inventory.read',
      ],
    },
    hasPermission: () => true,
  }),
}));

vi.mock('../../api/assembly', () => ({
  fetchProducts: vi.fn().mockResolvedValue([
    {
      id: 'p1', code: 'PRD-000001', name: 'Industrial Mounting Assembly', description: null,
      product_type: 'ASSEMBLY', customer_id: null, customer_name: 'Deccan Motors',
      work_order_ref: null, drawing_number: 'DRG-01', engineering_revision: 'A', unit: 'pcs',
      expected_weight_kg: null, quality_requirements: null, start_date: null, status: 'PLANNED',
      is_archived: false, is_demo: true, approved_bom_code: 'BOM-000001', approved_bom_id: 'b1',
      bom_count: 1, instance_count: 2, remarks: null, version: 1, created_at: '2026-12-29T00:00:00Z',
      updated_at: '2026-12-29T00:00:00Z',
    },
  ]),
  createProduct: vi.fn(),
  archiveProduct: vi.fn(),
  fetchProductInstance: vi.fn().mockResolvedValue({
    id: 'i1', product_id: 'p1', product_code: 'PRD-000001', product_name: 'Industrial Mounting Assembly',
    bom_revision_id: 'b1', bom_code: 'BOM-000001', bom_revision_label: 'Rev 1',
    assembly_work_order_id: 'w1', assembly_work_order_code: 'AWO-000001',
    serial_number: 'PRD-I-000001', status: 'INSPECTION', quality_disposition: 'PENDING',
    assembly_date: '2026-12-29', completed_at: null, ready_for_dispatch_at: null,
    active_component_count: 1, required_bom_line_count: 2, missing_required_lines: ['Mounting Bracket'],
    blocking_ncr_count: 0, is_demo: true, version: 2,
    cost_summary: {
      cost_basis: 'MATERIAL_ONLY_EXACT_PAISE', cost_status: 'PARTIAL',
      known_material_cost_inr: '2450.00', installed_component_count: 1,
      components_with_known_cost: 1, components_with_unknown_cost: 1, note: 'Material only.',
    },
    assignments: [
      {
        id: 'a1', product_id: 'p1', product_instance_id: 'i1', bom_item_id: 'bi1',
        bom_component_name: 'Base Flange', material_item_id: 'm1', material_code: 'CMP-000100',
        material_description: 'Flange', grade_name: 'SS 304', batch_code: 'BAT-000050',
        heat_number: 'HT-50', shape_type: 'CIRCLE', dimensions_label: 'Ø300 mm',
        position_label: 'Top Flange', installation_ref: null, quantity: '1', unit: 'pcs',
        is_serialized: true, status: 'INSTALLED', quality_status: 'PASSED',
        unit_cost_snapshot: '2450.00', total_cost_snapshot: '2450.00',
        installed_at: '2026-12-29T00:00:00Z', removed_at: null, removal_reason: null,
        quarantine_lot_id: null, is_demo: true, version: 1,
      },
    ],
    created_at: '2026-12-29T00:00:00Z', updated_at: '2026-12-29T00:00:00Z',
  }),
  fetchAssemblyVisualization: vi.fn().mockResolvedValue({
    product_instance_id: 'i1', serial_number: 'PRD-I-000001', product_code: 'PRD-000001',
    product_name: 'Industrial Mounting Assembly', bom_code: 'BOM-000001',
    disclaimer: '2D schematic assembly view — NOT a 3D CAD model.',
    bom_tree: [
      {
        bom_item_id: 'bi1', line_number: 1, component_name: 'Base Flange', required_qty: '1', unit: 'pcs',
        grade_name: 'SS 304', position: 'Top', is_optional: false, installed_count: 1,
        installed_codes: ['CMP-000100'], removed_count: 0,
      },
    ],
    graph_nodes: [{ id: 'item:m1', type: 'COMPONENT', label: 'CMP-000100', status: 'INSTALLED' }],
    graph_edges: [{ id: 'e1', source: 'item:m1', target: 'inst:i1', edge_type: 'INSTALLED_IN', label: 'INSTALLED' }],
    schematic_parts: [
      {
        key: 'asg:a1', label: 'Base Flange (CMP-000100)', bom_item_id: 'bi1',
        material_item_id: 'm1', material_code: 'CMP-000100', shape_type: 'CIRCLE',
        x_mm: 40, y_mm: 40, rotation_deg: 0, width_mm: 300, height_mm: 300,
        diameter_mm: 300, inner_diameter_mm: null, status: 'INSTALLED',
        quality_status: 'PASSED', grade_name: 'SS 304',
      },
    ],
  }),
}));

vi.mock('../../api/inventory', () => ({
  fetchInventoryItems: vi.fn().mockResolvedValue({ items: [] }),
}));

describe('Phase 1E.4B Manufacturing UI', () => {
  it('renders Products master table with BOM link and sample badge', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <ProductsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText('Industrial Mounting Assembly')).toBeInTheDocument());
    expect(screen.getByText('PRD-000001')).toBeInTheDocument();
    expect(screen.getByText('BOM-000001')).toBeInTheDocument();
    expect(screen.getByText('SAMPLE')).toBeInTheDocument();
  });

  it('renders Assembly Workspace with schematic disclaimer, partial cost, and missing BOM warning', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/manufacturing/assembly/i1']}>
          <Routes>
            <Route path="/manufacturing/assembly/:instanceId" element={<AssemblyWorkspacePage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText('PRD-I-000001')).toBeInTheDocument());
    expect(screen.getByText(/NOT a 3D CAD model/i)).toBeInTheDocument();
    expect(screen.getByText(/PARTIAL/i)).toBeInTheDocument();
    expect(screen.getByText(/Mounting Bracket/i)).toBeInTheDocument();
    expect(screen.getByText('CMP-000100')).toBeInTheDocument();
  });
});
