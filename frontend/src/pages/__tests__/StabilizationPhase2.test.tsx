import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ReasonPromptModal } from '../../components/ReasonPromptModal';
import { AssemblyWorkspacePage } from '../AssemblyWorkspacePage';
import { BomPage } from '../BomPage';
import { InspectionTemplatesPage } from '../InspectionTemplatesPage';
import { NcrPage } from '../NcrPage';
import { WarehousesPage } from '../WarehousesPage';

const mockPerms = new Set([
  'products.read',
  'bom.read',
  'bom.manage',
  'bom.approve',
  'grades.read',
  'quality.read',
  'quality.templates',
  'quality.templates.manage',
  'quality.inspect',
  'ncr.read',
  'ncr.create',
  'ncr.manage',
  'ncr.close',
  'warehouses.read',
  'warehouses.manage',
  'assemblies.read',
  'assemblies.execute',
  'assemblies.replace',
  'assemblies.approve',
  'inventory.read',
  'financial.read',
]);

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      active_organization: { org_id: 'org-1', org_name: 'TRACEROOT', timezone: 'Asia/Kolkata' },
      factory_today: '2026-12-29',
      permissions: [...mockPerms],
      roles: ['FACTORY_ADMIN'],
    },
    hasPermission: (p: string) => mockPerms.has(p),
  }),
}));

const createBomSpy = vi.fn().mockResolvedValue({
  id: 'bom-1',
  code: 'BOM-000001',
  revision_label: 'Rev 1',
  status: 'DRAFT',
});
const createTemplateVersionSpy = vi.fn().mockResolvedValue({
  id: 'tpl-2',
  code: 'TPL-000001',
  version_num: 2,
});
const updateWarehouseSpy = vi.fn().mockResolvedValue({ id: 'wh-1' });
const removeComponentSpy = vi.fn().mockResolvedValue({ id: 'inst-1' });
const inspectInstanceSpy = vi.fn().mockResolvedValue({ id: 'ins-1' });
const updateNcrSpy = vi.fn().mockResolvedValue({ id: 'ncr-1', code: 'NCR-000001', status: 'CORRECTIVE_ACTION' });
const closeNcrSpy = vi.fn().mockResolvedValue({ id: 'ncr-1', code: 'NCR-000001', status: 'CLOSED' });

vi.mock('../../api/assembly', () => ({
  fetchProducts: vi.fn().mockResolvedValue([{ id: 'prod-1', code: 'PRD-001', name: 'Valve Mount' }]),
  fetchBoms: vi.fn().mockResolvedValue([]),
  createBom: (...args: unknown[]) => createBomSpy(...args),
  approveBom: vi.fn(),
  fetchProductInstance: vi.fn().mockResolvedValue({
    id: 'inst-1',
    serial_number: 'SER-000001',
    product_code: 'PRD-001',
    product_name: 'Valve Mount',
    bom_code: 'BOM-001',
    bom_revision_label: 'Rev 1',
    quality_disposition: 'PENDING',
    status: 'ASSEMBLY',
    version: 2,
    active_component_count: 1,
    required_bom_line_count: 1,
    missing_required_lines: [],
    blocking_ncr_count: 0,
    dispatch_blocked: true,
    assignments: [
      {
        id: 'asg-1',
        material_item_id: 'mat-1',
        material_code: 'CMP-000001',
        grade_name: 'SS 304',
        heat_number: 'HT-1',
        position_label: 'Main Flange',
        quantity: '1',
        unit: 'pcs',
        status: 'INSTALLED',
        version: 1,
        total_cost_snapshot: '1000.00',
      },
    ],
  }),
  fetchAssemblyVisualization: vi.fn().mockResolvedValue({
    serial_number: 'SER-000001',
    disclaimer: 'Schematic view',
    schematic_parts: [],
    bom_tree: [],
    graph_nodes: [],
    graph_edges: [],
  }),
  inspectProductInstance: (...args: unknown[]) => inspectInstanceSpy(...args),
  removeComponent: (...args: unknown[]) => removeComponentSpy(...args),
  replaceComponent: vi.fn(),
  installComponent: vi.fn(),
  markReadyForDispatch: vi.fn(),
}));

vi.mock('../../api/inventory', () => ({
  fetchGrades: vi.fn().mockResolvedValue({
    items: [{ id: 'gr-1', code: 'GRD-001', grade_name: 'SS 304', density_kg_m3: '7930', is_active: true }],
    total: 1,
    page: 1,
    page_size: 25,
  }),
  fetchWarehouses: vi.fn().mockResolvedValue({
    items: [{ id: 'wh-1', code: 'WH-01', name: 'Raw Store', address: 'Pune', is_active: true, version: 1 }],
    total: 1,
    page: 1,
    page_size: 100,
  }),
  fetchLocations: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 200 }),
  fetchInventoryItems: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 25 }),
  createWarehouse: vi.fn(),
  updateWarehouse: (...args: unknown[]) => updateWarehouseSpy(...args),
  createLocation: vi.fn(),
  updateLocation: vi.fn(),
}));

vi.mock('../../api/analytics', () => ({
  fetchWarehouseTree: vi.fn().mockResolvedValue([
    {
      id: 'wh-1',
      code: 'WH-01',
      name: 'Raw Store',
      address: 'Pune',
      is_active: true,
      direct_balances: [],
      subtree_balances: [],
      locations: [],
    },
  ]),
}));

vi.mock('../../api/quality', () => ({
  fetchInspectionTemplates: vi.fn().mockResolvedValue([
    {
      id: 'tpl-1',
      code: 'TPL-000001',
      version_num: 1,
      name: 'Sheet Thickness QC',
      inspection_type: 'DIMENSIONAL',
      is_active: true,
      mandatory_remarks: false,
      requires_evidence: false,
      criteria: [{ name: 'Thickness', unit: 'mm', expected: '3', lower_tol: '0.1', upper_tol: '0.1', required: true, inclusive: true }],
    },
  ]),
  createInspectionTemplate: vi.fn(),
  createTemplateVersion: (...args: unknown[]) => createTemplateVersionSpy(...args),
  fetchNcrs: vi.fn().mockResolvedValue({
    items: [
      {
        id: 'ncr-1',
        code: 'NCR-000001',
        material_item_id: null,
        batch_code: 'BAT-001',
        problem_category: 'SURFACE_DEFECT',
        severity: 'HIGH',
        blocks_production: true,
        status: 'UNDER_REVIEW',
        version: 1,
      },
    ],
    total: 1,
    page: 1,
    page_size: 30,
  }),
  createNcr: vi.fn(),
  updateNcr: (...args: unknown[]) => updateNcrSpy(...args),
  closeNcr: (...args: unknown[]) => closeNcrSpy(...args),
}));

function wrap(node: JSX.Element, initialEntry = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialEntry]}>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Phase 2 Stabilization UI checks', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('ReasonPromptModal enforces minLength and submits trimmed text', () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    render(
      <ReasonPromptModal
        title="Close NCR"
        minLength={5}
        confirmLabel="Confirm Close"
        onConfirm={onConfirm}
        onClose={onClose}
      />,
    );
    const submit = screen.getByRole('button', { name: 'Confirm Close' });
    expect(submit).toBeDisabled();
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '  Reworked & passed  ' } });
    expect(submit).not.toBeDisabled();
    fireEvent.click(submit);
    expect(onConfirm).toHaveBeenCalledWith('Reworked & passed');
  });

  it('BomPage creates a draft BOM revision with component rows', async () => {
    wrap(<BomPage />);
    fireEvent.click(await screen.findByRole('button', { name: /New BOM/i }));
    await screen.findByRole('option', { name: /PRD-001/i });
    fireEvent.change(screen.getByLabelText(/Product \*/i), { target: { value: 'prod-1' } });
    fireEvent.change(screen.getByPlaceholderText(/Component name \*/i), { target: { value: 'Top Cover' } });
    fireEvent.click(screen.getByRole('button', { name: /Create Draft BOM/i }));
    await waitFor(() => expect(createBomSpy).toHaveBeenCalledTimes(1));
    expect(createBomSpy.mock.calls[0]?.[0]).toMatchObject({ product_id: 'prod-1' });
  });

  it('InspectionTemplatesPage opens New Version flow from an existing template', async () => {
    wrap(<InspectionTemplatesPage />);
    fireEvent.click(await screen.findByRole('button', { name: /New Version/i }));
    fireEvent.click(screen.getByRole('button', { name: /Publish v2/i }));
    await waitFor(() => expect(createTemplateVersionSpy).toHaveBeenCalledTimes(1));
    expect(createTemplateVersionSpy.mock.calls[0]?.[0]).toBe('tpl-1');
  });

  it('WarehousesPage supports archiving a warehouse', async () => {
    wrap(<WarehousesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Archive' }));
    await waitFor(() => expect(updateWarehouseSpy).toHaveBeenCalledWith('wh-1', { version: 1, is_active: false }));
  });

  it('AssemblyWorkspacePage supports Fail Inspection and ReasonPromptModal removeComponent with idempotency_key', async () => {
    wrap(
      <Routes>
        <Route path="/manufacturing/assembly/:instanceId" element={<AssemblyWorkspacePage />} />
      </Routes>,
      '/manufacturing/assembly/inst-1',
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Fail Inspection' }));
    await waitFor(() => expect(inspectInstanceSpy).toHaveBeenCalledWith('inst-1', expect.objectContaining({ decision: 'FAIL' })));

    fireEvent.click(screen.getByRole('button', { name: /Remove/i }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: 'Surface scratch found' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove Component' }));
    await waitFor(() => expect(removeComponentSpy).toHaveBeenCalledTimes(1));
    expect(removeComponentSpy.mock.calls[0]?.[2]).toMatchObject({
      reason: 'Surface scratch found',
      idempotency_key: expect.stringMatching(/^rm-/),
    });
  });

  it('NcrPage supports intermediate transition and modal closure without window.prompt', async () => {
    wrap(<NcrPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Corrective Action' }));
    await waitFor(() => expect(updateNcrSpy).toHaveBeenCalledWith('ncr-1', { version: 1, status: 'CORRECTIVE_ACTION' }));

    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Root cause fixed & verified' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close NCR' }));
    await waitFor(() => expect(closeNcrSpy).toHaveBeenCalledWith('ncr-1', { version: 1, resolution: 'Root cause fixed & verified' }));
  });
});
