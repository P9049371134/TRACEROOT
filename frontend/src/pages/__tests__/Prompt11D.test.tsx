import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import * as cuttingApi from '../../api/cutting';
import { ManualCuttingCanvas } from '../../components/ManualCuttingCanvas';
import { CuttingDetailPage } from '../CuttingDetailPage';
import { NewCuttingPlannerPage } from '../NewCuttingPlannerPage';
import { buildPartPreviewPolygon } from '../../utils/cuttingGeometry';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      active_organization: { org_id: 'org-1', org_name: 'TRACEROOT Industries' },
      permissions: ['cutting.read', 'cutting.create', 'cutting.plan', 'cutting.approve', 'cutting.execute', 'financial.read'],
      roles: ['FACTORY_ADMIN'],
    },
    hasPermission: () => true,
  }),
}));

vi.mock('../../api/inventory', () => ({
  fetchWarehouses: vi.fn().mockResolvedValue({ items: [] }),
  fetchLocations: vi.fn().mockResolvedValue({ items: [] }),
}));

vi.mock('../../api/cutting', () => ({
  fetchEligibleMaterials: vi.fn().mockResolvedValue({
    items: [],
    total: 25,
    page: 1,
    page_size: 20,
  }),
  fetchEligibleMaterial: vi.fn().mockResolvedValue({
    id: 'circ-99',
    open_plans: [{id: 'open-1', code: 'CUT-001', status: 'PLANNED'}],
    code: 'MAT-000120',
    description: 'Circular Blank',
    batch_code: 'BAT-000012',
    grade_name: 'Stainless Steel 304',
    heat_number: 'HT-120',
    shape_type: 'CIRCULAR_SHEET',
    material_category: 'RAW_SHEET',
    tracking_mode: 'SERIALIZED',
    status: 'AVAILABLE',
    quality_disposition: 'PASSED',
    effective_quality: 'PASSED',
    length_mm: null,
    width_mm: null,
    diameter_mm: '800',
    thickness_mm: '5',
    area_mm2: '502654.82',
    weight_kg: '19.93',
    available_qty: '1',
    reserved_qty: '0',
    geometry_json: null,
    is_demo: false,
    warehouse_name: 'WH-01',
    location_code: 'A1',
    eligible: true,
    ineligible_reason: null,
  }),
  validateCuttingLayout: vi.fn().mockResolvedValue({
    valid: true,
    errors: [],
    warnings: [],
    input_area_mm2: '502654.82',
    component_area_mm2: '70685.83',
    kerf_loss_area_mm2: '1400',
    reusable_remnant_area_mm2: '430568.99',
    scrap_area_mm2: '0',
    discrepancy_area_mm2: '0.0000',
    utilization_pct: '14.06',
    recoverable_pct: '99.72',
    remnant_regions: [],
    placed_summary: [],
  }),
  getCuttingOperation: vi.fn().mockResolvedValue({
    id: 'op-draft-1',
    code: 'CUT-000099',
    title: 'Saved Draft Rect Plan',
    status: 'DRAFT',
    cutting_method: 'LASER',
    layout_status: 'MANUAL_PLAN',
    is_demo: false,
    kerf_width_mm: '1.5',
    edge_margin_mm: '10',
    part_spacing_mm: '5',
    production_ref: null,
    reservation_id: null,
    machine_ref: null,
    drawing_revision_ref: null,
    input_material_item_id: 'sheet-1',
    input_material_code: 'MAT-000001',
    input_batch_code: 'BAT-000001',
    input_grade_name: 'Mild Steel',
    input_heat_number: 'HT-001',
    input_dimensions_label: '2500 × 1250 × 3 mm',
    input_shape_type: 'RECTANGULAR_SHEET',
    input_length_mm: '2500',
    input_width_mm: '1250',
    input_diameter_mm: null,
    input_thickness_mm: '3',
    input_geometry_json: null,
    input_area_mm2: '3125000',
    input_weight_kg: '73.59',
    component_output_area_mm2: '120000',
    component_output_weight_kg: null,
    remnant_area_mm2: '2990000',
    remnant_weight_kg: null,
    scrap_area_mm2: '0',
    scrap_weight_kg: null,
    process_loss_area_mm2: '1500',
    process_loss_weight_kg: null,
    discrepancy_area_mm2: '0',
    discrepancy_weight_kg: null,
    utilization_pct: '3.84',
    layout_json: {
      placements: [
        { name: 'Saved Bracket', shape_type: 'RECTANGLE', x_mm: 40, y_mm: 50, rotation_deg: 45, length_mm: 400, width_mm: 300 },
      ],
    },
    planned_preview: {
      valid: false,
      errors: ['Overlap warning sample'],
      warnings: [],
      input_area_mm2: '3125000',
      component_area_mm2: '120000',
      kerf_loss_area_mm2: '1500',
      reusable_remnant_area_mm2: '2990000',
      scrap_area_mm2: '0',
      discrepancy_area_mm2: '0',
      utilization_pct: '3.84',
      recoverable_pct: '99.52',
      remnant_regions: [],
      placed_summary: [
        {
          index: 1,
          name: 'Saved Bracket',
          shape_type: 'RECTANGLE',
          area_mm2: '120000.0000',
          x_mm: 40,
          y_mm: 50,
          rotation_deg: 45,
          geometry_json: {
            type: 'Polygon',
            coordinates: [[[40, 262], [252, 50], [535, 333], [323, 545], [40, 262]]],
          },
        },
      ],
    },
    outputs: [],
    operator_name: null,
    approved_by_name: null,
    approved_at: null,
    started_at: null,
    completed_at: null,
    cancelled_reason: null,
    remarks: null,
    version: 1,
    created_at: '2026-12-29T00:00:00Z',
    updated_at: '2026-12-29T00:00:00Z',
  }),
  createCuttingOperation: vi.fn(),
  updateCuttingPlan: vi.fn(),
  approveCuttingOperation: vi.fn(),
  completeCuttingOperation: vi.fn(),
  cancelCuttingOperation: vi.fn(),
}));

describe('Prompt 11D Cutting Planner & Geometry Fixes', () => {
  it('renders circular sheet boundary and circular inset margin (never rectangular fallback)', () => {
    render(
      <ManualCuttingCanvas
        sheetWidthMm={800}
        sheetHeightMm={800}
        edgeMarginMm={15}
        inputShapeType="CIRCULAR_SHEET"
        inputDiameterMm={800}
        parts={[]}
        selectedPartId={null}
        validation={null}
        onSelectPart={vi.fn()}
        onMovePart={vi.fn()}
      />,
    );
    expect(screen.getByTestId('circular-sheet-boundary')).toBeInTheDocument();
    expect(screen.getByTestId('circular-margin-boundary')).toBeInTheDocument();
    expect(screen.queryByTestId('rectangular-sheet-boundary')).not.toBeInTheDocument();
    expect(screen.getByText('Ø800 mm')).toBeInTheDocument();
  });

  it('matches backend rotation & min-corner normalization at 0, 30, 45, 90, 180 degrees', () => {
    for (const angle of [0, 30, 45, 90, 180]) {
      const rect = buildPartPreviewPolygon({
        shape_type: 'RECTANGLE',
        x_mm: 100,
        y_mm: 120,
        rotation_deg: angle,
        length_mm: 300,
        width_mm: 150,
      });
      const rad = (angle * Math.PI) / 180;
      const expW = Math.abs(300 * Math.cos(rad)) + Math.abs(150 * Math.sin(rad));
      const expH = Math.abs(300 * Math.sin(rad)) + Math.abs(150 * Math.cos(rad));
      expect(rect.minX).toBeCloseTo(100, 3);
      expect(rect.minY).toBeCloseTo(120, 3);
      expect(rect.maxX - rect.minX).toBeCloseTo(expW, 2);
      expect(rect.maxY - rect.minY).toBeCloseTo(expH, 2);

      const tri = buildPartPreviewPolygon({
        shape_type: 'TRIANGLE',
        x_mm: 50,
        y_mm: 60,
        rotation_deg: angle,
        base_mm: 200,
        height_mm: 140,
      });
      expect(tri.minX).toBeCloseTo(50, 3);
      expect(tri.minY).toBeCloseTo(60, 3);
    }
  });

  it('displays saved planned geometry and Edit Cutting Plan button for DRAFT operations with empty outputs', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/manufacturing/cutting/op-draft-1']}>
          <Routes>
            <Route path="/manufacturing/cutting/:opId" element={<CuttingDetailPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('CUT-000099')).toBeInTheDocument();
    expect(screen.getByText('Saved Bracket')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Edit Cutting Plan/i })).toHaveAttribute(
      'href',
      '/manufacturing/cutting/new?opId=op-draft-1',
    );
    expect(screen.getByText(/Overlap warning sample/i)).toBeInTheDocument();
  });

  it('loads direct ?itemId= circular sheet outside page 1 and invalidates validation on margin edit', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/manufacturing/cutting/new?itemId=circ-99']}>
          <NewCuttingPlannerPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('MAT-000120')).toBeInTheDocument();
    expect(cuttingApi.fetchEligibleMaterial).toHaveBeenCalledWith('circ-99');
    expect(screen.getByTestId('circular-sheet-boundary')).toBeInTheDocument();

    expect(screen.getByRole('link', { name: /CUT-001/ })).toHaveAttribute('href','/manufacturing/cutting/open-1');
    const validate = screen.getByRole('button', { name: /Validate Layout/i });
    expect(validate).toBeDisabled();
    expect(screen.getByRole('button', { name: /Save Cutting Plan/i })).toBeDisabled();
    const length = screen.getByLabelText('Length (mm)');
    fireEvent.change(length, { target: { value: '900' } });
    expect(screen.getByText(/cannot fit inside/)).toBeInTheDocument();
    const add = screen.getByRole('button', { name: /Add to Sheet/i });
    expect(add).toBeDisabled();
    fireEvent.change(length, { target: { value: '100' } });
    fireEvent.click(add);
    expect(screen.getByText('Placed Parts (1)')).toBeInTheDocument();
    fireEvent.click(validate);
    await waitFor(() => expect(screen.getByText('GEOMETRY VALIDATED')).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText('Edge margin mm'), { target: { value: '20' } });
    expect(screen.queryByText('GEOMETRY VALIDATED')).not.toBeInTheDocument();
  });

  it('restores saved placements when opening Edit Cutting Plan (?opId=)', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/manufacturing/cutting/new?opId=op-draft-1']}>
          <NewCuttingPlannerPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText(/Edit Cutting Plan — CUT-000099/i)).toBeInTheDocument();
    expect(screen.getByText('Saved Bracket')).toBeInTheDocument();
    expect(screen.getByText(/RECTANGLE · \(40, 50\) · 45°/)).toBeInTheDocument();
  });
});
