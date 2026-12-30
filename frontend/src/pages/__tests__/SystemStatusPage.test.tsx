import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SystemStatusPage } from '../SystemStatusPage';

function renderWithProviders() {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SystemStatusPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('SystemStatusPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('displays live backend connectivity, database readiness, and version info', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/health')) {
        return new Response(
          JSON.stringify({
            status: 'ok',
            service: 'TRACEROOT 2.0',
            timestamp_utc: '2026-12-28T17:15:00+00:00',
            request_id: 'req-test-123',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/ready')) {
        return new Response(
          JSON.stringify({
            status: 'ready',
            service: 'TRACEROOT 2.0',
            timestamp_utc: '2026-12-28T17:15:00+00:00',
            request_id: 'req-test-124',
            database: {
              connected: true,
              migration_status: 'current',
              current_revision: '0001_phase_1a_baseline',
              expected_revision: '0001_phase_1a_baseline',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/version')) {
        return new Response(
          JSON.stringify({
            name: 'TRACEROOT 2.0',
            version: '2.0.0-alpha.1',
            api_version: 'v1',
            environment: 'development',
            build_commit: 'abc1234',
            business_defaults: {
              currency: 'INR',
              length_unit: 'mm',
              weight_unit: 'kg',
              area_unit: 'mm2',
              display_timezone: 'Asia/Kolkata',
              storage_timezone: 'UTC',
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response('Not found', { status: 404 });
    });

    renderWithProviders();

    await waitFor(() => {
      expect(screen.getByText('2.0.0-alpha.1')).toBeInTheDocument();
    });
    expect(screen.getAllByText('Connected')).toHaveLength(2);
    expect(screen.getByText('Ready')).toBeInTheDocument();
    expect(screen.getByText(/0001_phase_1a_baseline/)).toBeInTheDocument();
    expect(screen.getByText(/INR · mm · kg · mm2/)).toBeInTheDocument();
    expect(screen.getByText(/req-test-123/)).toBeInTheDocument();
  });

  it('shows database not ready when /ready returns 503 with structured details', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/health')) {
        return new Response(
          JSON.stringify({
            status: 'ok',
            service: 'TRACEROOT 2.0',
            timestamp_utc: '2026-12-28T17:15:00+00:00',
            request_id: 'req-h',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/ready')) {
        return new Response(
          JSON.stringify({
            status: 'not_ready',
            service: 'TRACEROOT 2.0',
            timestamp_utc: '2026-12-28T17:15:00+00:00',
            request_id: 'req-r',
            database: {
              connected: false,
              migration_status: 'unknown',
              current_revision: null,
              expected_revision: '0001_phase_1a_baseline',
            },
            reason: 'PostgreSQL database is unreachable.',
          }),
          { status: 503, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({
          name: 'TRACEROOT 2.0',
          version: '2.0.0-alpha.1',
          api_version: 'v1',
          environment: 'development',
          build_commit: 'local',
          business_defaults: {
            currency: 'INR',
            length_unit: 'mm',
            weight_unit: 'kg',
            area_unit: 'mm2',
            display_timezone: 'Asia/Kolkata',
            storage_timezone: 'UTC',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });

    renderWithProviders();

    await waitFor(() => {
      expect(screen.getByText('Not Ready')).toBeInTheDocument();
    });
    expect(screen.getByText('Disconnected')).toBeInTheDocument();
    expect(screen.getByText('PostgreSQL database is unreachable.')).toBeInTheDocument();
  });

  it('clearly reports when the backend API is unreachable', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));

    renderWithProviders();

    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeInTheDocument();
    });
    expect(screen.getByText(/Backend API is unavailable/i)).toBeInTheDocument();
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Not yet connected')).toBeInTheDocument();
  });
});
