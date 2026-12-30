import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { createProduct } from '../../api/assembly';
import { PendingInspectionsPage } from '../PendingInspectionsPage';
import { planDxf } from '../../utils/planDxf';

const apiSpy = vi.fn().mockResolvedValue({ data: { id: 'p-1' } });
vi.mock('../../api/client', () => ({
  API_BASE_URL: '/api/v1',
  apiRequest: (...args: unknown[]) => apiSpy(...args),
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      active_organization: { org_id: 'org-1', org_name: 'TRACEROOT Industries' },
      permissions: ['quality.read', 'quality.inspect'],
      roles: ['QUALITY_INSPECTOR'],
    },
    hasPermission: (p: string) => ['quality.read', 'quality.inspect'].includes(p),
  }),
}));

vi.mock('../../api/quality', () => ({
  fetchPendingQuality: vi.fn().mockResolvedValue([
    {
      target_type: 'BATCH',
      target_id: 'bat-123',
      code: 'BAT-000010',
      batch_code: 'BAT-000010',
      heat_number: 'HT-10',
      grade_name: 'SS 304',
      received_date: '2026-12-29',
      quantity: '5',
      unit: 'pcs',
      quality_disposition: 'PENDING',
    },
  ]),
}));

describe('Full-platform audit remediation checks', () => {
  it('sends Content-Type: application/json for assembly POST mutations', async () => {
    await createProduct({ name: 'Bracket', product_type: 'ASSEMBLY' });
    expect(apiSpy).toHaveBeenCalledTimes(1);
    const init = apiSpy.mock.calls[0]?.[1] as RequestInit;
    const headers = new Headers(init.headers);
    expect(headers.get('Content-Type')).toBe('application/json');
  });

  it('routes BATCH pending inspection rows to batch detail and batchId query param', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <PendingInspectionsPage />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole('link', { name: 'BAT-000010' })).toHaveAttribute(
      'href',
      '/inventory/batches/bat-123',
    );
    expect(screen.getByRole('link', { name: 'Inspect' })).toHaveAttribute(
      'href',
      '/quality/inspect?batchId=bat-123',
    );
  });

  it('exports R12 DXF with LAYER tables, Y-up coordinates, fixed decimals, and MultiPolygon', () => {
    const dxf = planDxf({
      valid: true,
      errors: [],
      warnings: [],
      input_area_mm2: '100000',
      component_area_mm2: '10000',
      kerf_loss_area_mm2: '0',
      reusable_remnant_area_mm2: '90000',
      scrap_area_mm2: '0',
      discrepancy_area_mm2: '0',
      utilization_pct: '10.00',
      recoverable_pct: '100.00',
      remnant_regions: [],
      placed_summary: [
        {
          index: 1,
          name: 'MP',
          shape_type: 'RECTANGLE',
          area_mm2: '10000',
          x_mm: 0,
          y_mm: 0,
          rotation_deg: 0,
          geometry_json: {
            type: 'MultiPolygon',
            coordinates: [
              [[[0, 0], [100, 0], [100, 50], [0, 50], [0, 0]]],
              [[[1e-7, 100], [50, 100], [50, 150], [1e-7, 150], [1e-7, 100]]],
            ],
          } as unknown as { type: string; coordinates: number[][][] },
        },
      ],
    });
    expect(dxf).toContain('TABLES');
    expect(dxf).toContain('LAYER');
    expect(dxf).toContain('PART_1_1_OUTER');
    expect(dxf).toContain('PART_1_2_OUTER');
    expect(dxf).toContain('CAD Y-up');
    expect(dxf).not.toMatch(/e-\d/i);
    // Top of second polygon (y=150) flips to 0.0000 in CAD Y-up
    expect(dxf).toContain('0.0000');
    expect(dxf).toContain('150.0000');
  });
});
