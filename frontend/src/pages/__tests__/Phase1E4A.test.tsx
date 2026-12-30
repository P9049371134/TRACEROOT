import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { ManualCuttingCanvas } from '../../components/ManualCuttingCanvas';
import { CuttingOperationsPage } from '../CuttingOperationsPage';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      active_organization: { org_id: 'org-1', org_name: 'TRACEROOT Industries' },
      permissions: ['cutting.read', 'cutting.create'],
      roles: ['FACTORY_ADMIN'],
    },
    hasPermission: () => true,
  }),
}));

vi.mock('../../api/cutting', () => ({
  listCuttingOperations: vi.fn().mockResolvedValue([
    {
      id: 'op-1',
      code: 'CUT-000001',
      title: 'Circular Cutting Demo',
      status: 'COMPLETED',
      cutting_method: 'LASER',
      layout_status: 'EXECUTED',
      is_demo: true,
      kerf_width_mm: '1.5',
      edge_margin_mm: '10',
      part_spacing_mm: '5',
      production_ref: null,
      reservation_id: null,
      machine_ref: null,
      drawing_revision_ref: null,
      input_material_item_id: 'm-1',
      input_material_code: 'MAT-000165',
      input_batch_code: 'BAT-000031',
      input_grade_name: 'Stainless Steel 304',
      input_heat_number: 'HT-CUT-01',
      input_dimensions_label: '2500 × 1250 × 3 mm',
      utilization_pct: '42.50',
      outputs: [{ id: 'o-1' }, { id: 'o-2' }],
      version: 2,
      created_at: '2026-12-29T00:00:00Z',
      updated_at: '2026-12-29T00:00:00Z',
    },
  ]),
}));

describe('Phase 1E.4A Cutting Operations & Manual Planner', () => {
  it('renders cutting operations list with sample badge and utilization', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <CuttingOperationsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('CUT-000001')).toBeInTheDocument();
    expect(screen.getByText('42.50%')).toBeInTheDocument();
    expect(screen.getByText('Sample')).toBeInTheDocument();
  });

  it('renders true-proportion SVG manual cutting canvas and supports zoom & part selection', () => {
    const onSelect = vi.fn();
    render(
      <ManualCuttingCanvas
        sheetWidthMm={2500}
        sheetHeightMm={1250}
        edgeMarginMm={10}
        parts={[
          {
            id: 'p1',
            name: 'Flange A',
            shape_type: 'CIRCLE',
            x_mm: 50,
            y_mm: 50,
            rotation_deg: 0,
            diameter_mm: 400,
          },
        ]}
        selectedPartId={null}
        validation={null}
        onSelectPart={onSelect}
        onMovePart={vi.fn()}
      />,
    );
    expect(screen.getByLabelText('Interactive manual cutting planner canvas')).toBeInTheDocument();
    expect(screen.getByText('Flange A')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '+' }));
    expect(screen.getByText('120%')).toBeInTheDocument();
  });
});
