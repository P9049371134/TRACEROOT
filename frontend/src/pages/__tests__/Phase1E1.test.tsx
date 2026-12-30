import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../../context/AuthContext';
import { CertificatesPage } from '../CertificatesPage';
import { NcrPage } from '../NcrPage';
import { QualityDashboardPage } from '../QualityDashboardPage';
import { RejectedMaterialPage } from '../RejectedMaterialPage';

function renderWithProviders(ui: React.ReactElement, route = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const mockPermissions = [
  'quality.read',
  'quality.inspect',
  'quality.approve',
  'quality.reject',
  'certificates.read',
  'certificates.upload',
  'certificates.verify',
  'certificates.revoke',
  'documents.read',
  'documents.upload',
  'documents.download',
  'ncr.read',
  'ncr.create',
  'ncr.manage',
  'ncr.close',
  'inventory.scrap',
  'financial.read',
];

const mockAuth = {
  user: { id: 'u1', email: 'qa@factory.test', full_name: 'QA Lead', is_active: true },
  active_organization: {
    org_id: 'o1',
    org_code: 'FAC-1',
    org_name: 'Pune Works',
    roles: ['QUALITY_INSPECTOR'],
    permissions: mockPermissions,
    timezone: 'Asia/Kolkata',
  },
  roles: ['QUALITY_INSPECTOR'],
  permissions: mockPermissions,
  available_organizations: [],
  session_id: 's1',
  session_expires_at: '2026-12-30T00:00:00Z',
  factory_today: '2026-12-29',
};

describe('Phase 1E.1 Quality Suite', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders QualityDashboardPage with live queue counts', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const s = String(url);
      if (s.includes('/auth/me')) {
        return new Response(JSON.stringify(mockAuth), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (s.includes('/quality/dashboard')) {
        return new Response(
          JSON.stringify({
            pending_items_count: 3,
            pending_batches_count: 1,
            on_hold_items_count: 1,
            quarantined_lots_open: 2,
            quarantined_qty_by_unit: { kg: '15' },
            rejected_items_count: 1,
            rejected_qty_by_unit: { kg: '5' },
            open_ncrs_count: 1,
            blocking_ncrs_count: 1,
            certificates_pending_verification: 2,
            certificates_verified: 4,
            certificates_expiring_soon: 1,
            certificates_expired: 0,
            recent_inspections: [],
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
    });

    renderWithProviders(<QualityDashboardPage />, '/quality');
    await waitFor(() => expect(screen.getByText('Pending Inspections')).toBeInTheDocument());
    expect(screen.getByText('15 kg')).toBeInTheDocument();
    expect(screen.getByText('5 kg')).toBeInTheDocument();
    expect(screen.getByText('1 blocking production')).toBeInTheDocument();
  });

  it('renders RejectedMaterialPage separating rejection from explicit scrap', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const s = String(url);
      if (s.includes('/auth/me')) {
        return new Response(JSON.stringify(mockAuth), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (s.includes('/quality/rejected')) {
        return new Response(
          JSON.stringify([
            {
              material_item_id: 'm1',
              material_code: 'MAT-000001',
              batch_code: 'BAT-000001',
              grade_name: 'SS 304',
              heat_number: 'HT-99',
              rejected_qty: '5',
              unit: 'kg',
              quality_disposition: 'REJECTED',
              latest_disposition_action: 'RETURN_TO_SUPPLIER',
              warehouse_name: 'Main WH',
              storage_location_id: 'loc1',
              storage_location_code: 'RACK-A1',
              allocated_cost_inr: '1100.00',
              version: 2,
            },
          ]),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
    });

    renderWithProviders(<RejectedMaterialPage />, '/quality/rejected');
    await waitFor(() => expect(screen.getByText('MAT-000001')).toBeInTheDocument());
    expect(screen.getByText('RETURN TO SUPPLIER')).toBeInTheDocument();
    expect(screen.getByText('Scrap')).toBeInTheDocument();
  });

  it('renders CertificatesPage with mismatch warning badge and NcrPage with BLOCKED indicator', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const s = String(url);
      if (s.includes('/auth/me')) {
        return new Response(JSON.stringify(mockAuth), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (s.includes('/documents')) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: 'd1',
                code: 'CERT-000001',
                certificate_number: 'MTC-88',
                document_type: 'MTC',
                issuing_org: 'Mill',
                supplier_id: null,
                supplier_name: null,
                manufacturer: null,
                heat_number: 'BAD-HT',
                batch_number: null,
                material_grade_id: null,
                grade_name: null,
                specification: null,
                original_filename: 'mtc.pdf',
                file_size_bytes: 120,
                mime_type: 'application/pdf',
                checksum_sha256: 'abc',
                issue_date: null,
                expiry_date: null,
                verification_status: 'PENDING_VERIFICATION',
                verified_by_name: null,
                verified_at: null,
                revocation_reason: null,
                superseded_by_id: null,
                revision: 1,
                is_confidential_financial: false,
                test_data: null,
                uploaded_at: null,
                uploaded_by_name: null,
                remarks: null,
                source: null,
                links: [],
                mismatches: [
                  {
                    code: 'HEAT_NUMBER_MISMATCH',
                    severity: 'ERROR',
                    field: 'heat_number',
                    message: 'Heat number mismatch.',
                    certificate_value: 'BAD-HT',
                    record_value: 'HT-1',
                  },
                ],
              },
            ],
            total: 1,
            page: 1,
            page_size: 30,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (s.includes('/quality/ncrs')) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: 'n1',
                code: 'NCR-000001',
                material_item_id: 'm1',
                material_code: 'MAT-000001',
                batch_id: null,
                batch_code: null,
                inspection_id: null,
                inspection_code: null,
                problem_category: 'SURFACE_DEFECT',
                description: 'Deep scratch',
                affected_qty: '10',
                unit: 'kg',
                severity: 'HIGH',
                responsible_user_id: null,
                responsible_name: null,
                corrective_action: null,
                target_date: null,
                disposition_decision: null,
                resolution: null,
                blocks_production: true,
                status: 'OPEN',
                closed_by_name: null,
                closed_at: null,
                created_at: '2026-12-29T00:00:00Z',
                version: 1,
              },
            ],
            total: 1,
            page: 1,
            page_size: 30,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
    });

    const { unmount } = renderWithProviders(<CertificatesPage mode="certificates" />, '/quality/certificates');
    await waitFor(() => expect(screen.getByText('MTC-88')).toBeInTheDocument());
    expect(screen.getByText('1 issue(s)')).toBeInTheDocument();
    unmount();

    renderWithProviders(<NcrPage />, '/quality/ncrs');
    await waitFor(() => expect(screen.getByText('NCR-000001')).toBeInTheDocument());
    expect(screen.getByText('BLOCKED')).toBeInTheDocument();
  });
});
