import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LabelDesignerPage } from '../LabelDesignerPage';
import { PublicVerifyPage } from '../PublicVerifyPage';
import { ScanMaterialPage } from '../ScanMaterialPage';

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    auth: {
      active_organization: { org_id: 'org-1', org_name: 'Demo Steel Works', timezone: 'Asia/Kolkata' },
      permissions: ['scans.perform', 'labels.design', 'identifiers.read', 'identifiers.create'],
      roles: ['FACTORY_ADMIN'],
    },
    hasPermission: () => true,
  }),
}));

vi.mock('../../api/identifiers', () => ({
  resolveScan: vi.fn(),
  decodeBarcodeImage: vi.fn(),
  listLabelTemplates: vi.fn().mockResolvedValue([]),
  listIdentifiers: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 }),
  previewLabelLayout: vi.fn().mockImplementation((payload) => {
    const overflows = payload.symbol_size_mm + payload.margin_mm * 2 > Math.min(payload.width_mm, payload.height_mm);
    return Promise.resolve({
      is_valid: !overflows,
      is_sample: true,
      payload_preview: 'SAMPLE-MAT-000001',
      code_format: payload.code_format,
      resolved_layout: 'VERTICAL',
      width_mm: payload.width_mm,
      height_mm: payload.height_mm,
      margin_mm: payload.margin_mm,
      symbol_x_mm: payload.margin_mm,
      symbol_y_mm: payload.margin_mm,
      symbol_size_mm: Math.min(payload.symbol_size_mm, payload.width_mm),
      symbol_svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#fff"/></svg>',
      module_count: 21,
      quiet_zone_modules: 4,
      total_modules: 29,
      module_size_mm: payload.symbol_size_mm / 29,
      dots_per_module: ((payload.symbol_size_mm / 29) / 25.4) * payload.dpi,
      dpi: payload.dpi,
      effective_font_pt: payload.font_size_pt,
      lines: [],
      errors: overflows ? [`Symbol (${payload.symbol_size_mm} mm) plus margins exceeds printable area.`] : [],
      warnings: [],
      recommendations: overflows ? ['Reduce symbol size.'] : [],
    });
  }),
  createLabelTemplate: vi.fn(),
  updateLabelTemplate: vi.fn(),
  duplicateLabelTemplate: vi.fn(),
  identifierPdfUrl: vi.fn().mockReturnValue('/api/v1/identifiers/test/label.pdf'),
  fetchPublicVerification: vi.fn(),
}));

import {
  fetchPublicVerification,
  resolveScan,
} from '../../api/identifiers';

function wrap(ui: React.ReactElement, initialEntries = ['/']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Phase 1E.3 Identification, Labels & Public Verification', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('resolves manual code entry and shows contextual links without auto-mutating', async () => {
    vi.mocked(resolveScan).mockResolvedValueOnce({
      scan_event_id: 'ev-1',
      scan_result: 'VALID',
      is_anomaly_flagged: false,
      warnings: [],
      identifier: null,
      resolved_target: {
        target_type: 'MATERIAL_ITEM',
        target_id: 'item-123',
        code: 'MAT-000001',
        batch_code: 'BAT-000001',
        heat_number: 'HT-001',
        grade_name: 'SS 304',
        quality_disposition: 'PASSED',
      },
      message: 'Identifier resolved (VALID).',
    });

    wrap(<ScanMaterialPage />);
    const input = screen.getByLabelText('Manual identifier entry');
    fireEvent.change(input, { target: { value: 'IDN-000001' } });
    fireEvent.click(screen.getByRole('button', { name: 'Resolve' }));

    await waitFor(() => expect(screen.getByText('MAT-000001')).toBeInTheDocument());
    expect(screen.getByText('Open Material Record')).toHaveAttribute('href', '/inventory/items/item-123');
    expect(resolveScan).toHaveBeenCalledWith('IDN-000001', 'MANUAL');
  });

  it('shows warning when camera API is unavailable', async () => {
    wrap(<ScanMaterialPage />);
    fireEvent.click(screen.getByRole('button', { name: /Start Camera/i }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(/Camera access is unavailable/i),
    );
  });

  it('renders label designer presets and detects overflowing symbol size', async () => {
    wrap(<LabelDesignerPage />);
    expect(screen.getByText('Industrial Label Designer')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '20 × 20 mm (Small part)' }));
    const symInput = screen.getByLabelText('Symbol Size (mm)');
    fireEvent.change(symInput, { target: { value: '25' } });
    await waitFor(() =>
      expect(screen.getByText(/exceeds printable area/i)).toBeInTheDocument(),
    );
    expect(screen.getByRole('button', { name: /Save Organization Template/i })).toBeDisabled();
  });

  it('renders allowlisted public verification details with authenticity disclaimer', async () => {
    vi.mocked(fetchPublicVerification).mockResolvedValueOnce({
      status: 'VERIFIED',
      verification_notice: 'Identifier verified against registry.',
      authenticity_disclaimer: 'This verification confirms the registered digital identifier only.',
      manufacturer_display_name: 'Demo Steel Works',
      component_code: 'MAT-000001',
      material_grade: 'SS 304',
      manufacturing_date: '2026-12-29',
      quality_status: 'PASSED',
      certificate_summary: null,
      public_notes: 'Mill certified',
      last_updated: null,
    });

    wrap(
      <Routes>
        <Route path="/verify/:token" element={<PublicVerifyPage />} />
      </Routes>,
      ['/verify/tok-abc'],
    );

    await waitFor(() => expect(screen.getByText('Demo Steel Works')).toBeInTheDocument());
    expect(screen.getByText('MAT-000001')).toBeInTheDocument();
    expect(screen.getByText(/confirms the registered digital identifier only/i)).toBeInTheDocument();
  });

  it('renders uniform unavailable state for unpublished or unknown token', async () => {
    vi.mocked(fetchPublicVerification).mockResolvedValueOnce({
      status: 'UNAVAILABLE',
      verification_notice: 'Identifier not available for public verification.',
      authenticity_disclaimer: 'This verification confirms the registered digital identifier only.',
      manufacturer_display_name: null,
      component_code: null,
      material_grade: null,
      manufacturing_date: null,
      quality_status: null,
      certificate_summary: null,
      public_notes: null,
      last_updated: null,
    });

    wrap(
      <Routes>
        <Route path="/verify/:token" element={<PublicVerifyPage />} />
      </Routes>,
      ['/verify/unknown-token'],
    );

    await waitFor(() =>
      expect(screen.getByText('Identifier not available for public verification.')).toBeInTheDocument(),
    );
  });
});
