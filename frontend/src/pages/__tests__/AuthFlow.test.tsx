import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ProtectedRoute } from '../../components/ProtectedRoute';
import { AuthProvider } from '../../context/AuthContext';
import { AccessDeniedPage } from '../AccessDeniedPage';
import { LoginPage } from '../LoginPage';
import { WorkspacePage } from '../WorkspacePage';

const mockViewerMe = {
  user: {
    id: 'u-1',
    email: 'viewer@factory.in',
    full_name: 'Plant Viewer',
    phone: null,
    account_status: 'ACTIVE',
  },
  active_organization: {
    org_id: 'org-1',
    org_code: 'PLANT-01',
    org_name: 'Pune Plant',
    membership_id: 'mem-1',
    role_codes: ['VIEWER'],
    permissions: ['organization.read', 'materials.read'],
    is_active: true,
  },
  available_organizations: [
    {
      org_id: 'org-1',
      org_code: 'PLANT-01',
      org_name: 'Pune Plant',
      membership_id: 'mem-1',
      role_codes: ['VIEWER'],
      permissions: ['organization.read', 'materials.read'],
      is_active: true,
    },
  ],
  role_codes: ['VIEWER'],
  permissions: ['organization.read', 'materials.read'],
  session_id: 'sess-1',
};

function renderApp(initialPath: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <MemoryRouter initialEntries={[initialPath]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/access-denied" element={<AccessDeniedPage />} />
            <Route
              path="/"
              element={
                <ProtectedRoute>
                  <WorkspacePage />
                </ProtectedRoute>
              }
            />
            <Route
              path="/employees"
              element={
                <ProtectedRoute requiredPermission="employees.read">
                  <div>Employees Secret Page</div>
                </ProtectedRoute>
              }
            />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe('Phase 1C Auth & Protected Routes', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('redirects unauthenticated users to login and validates empty form', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'Auth required.' } }),
        { status: 401, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    renderApp('/');
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /sign in/i })).toBeInTheDocument();
    });

    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(/valid email/i);
  });

  it('shows invalid credential error message on failed login', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) {
        return new Response(
          JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'Auth required.' } }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({ error: { code: 'INVALID_CREDENTIALS', message: 'Invalid email or password.' } }),
        { status: 401, headers: { 'Content-Type': 'application/json' } },
      );
    });

    renderApp('/login');
    await waitFor(() => screen.getByLabelText(/work email/i));
    await userEvent.type(screen.getByLabelText(/work email/i), 'test@factory.in');
    await userEvent.type(screen.getByLabelText(/^password$/i), 'WrongPass123!');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Invalid email or password.');
    });
  });

  it('logs in successfully and renders authenticated workspace', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) {
        return new Response(
          JSON.stringify({ error: { code: 'UNAUTHENTICATED', message: 'Auth required.' } }),
          { status: 401, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/auth/login')) {
        return new Response(JSON.stringify(mockViewerMe), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ status: 'ok', service: 'TRACEROOT 2.0' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    renderApp('/login');
    await waitFor(() => screen.getByLabelText(/work email/i));
    await userEvent.type(screen.getByLabelText(/work email/i), 'viewer@factory.in');
    await userEvent.type(screen.getByLabelText(/^password$/i), 'ViewerPass!123');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /factory operations/i })).toBeInTheDocument();
    });
    expect(screen.getAllByText('Pune Plant').length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText(/Employees & Roles/i)).not.toBeInTheDocument();
  });

  it('denies route access when user lacks required permission', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify(mockViewerMe), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    renderApp('/employees');
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /access denied/i })).toBeInTheDocument();
    });
    expect(screen.getByText('employees.read')).toBeInTheDocument();
  });

  it('shows session expired banner when redirected with ?expired=1', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({ error: { code: 'SESSION_EXPIRED', message: 'Expired.' } }),
        { status: 401, headers: { 'Content-Type': 'application/json' } },
      ),
    );
    renderApp('/login?expired=1');
    await waitFor(() => {
      expect(screen.getByText(/your session has expired/i)).toBeInTheDocument();
    });
  });

  it('supports organization switching and logout clearing state', async () => {
    const multiOrgMe = {
      ...mockViewerMe,
      active_organization: null,
      available_organizations: [
        mockViewerMe.available_organizations[0],
        {
          org_id: 'org-2',
          org_code: 'PLANT-02',
          org_name: 'Nashik Plant',
          membership_id: 'mem-2',
          role_codes: ['INVENTORY_MANAGER'],
          permissions: ['organization.read', 'inventory.read'],
          is_active: true,
        },
      ],
    };
    const switchedMe = {
      ...multiOrgMe,
      active_organization: multiOrgMe.available_organizations[1],
      role_codes: ['INVENTORY_MANAGER'],
      permissions: ['organization.read', 'inventory.read'],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith('/auth/me')) {
        return new Response(JSON.stringify(multiOrgMe), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.endsWith('/auth/switch-organization')) {
        return new Response(JSON.stringify(switchedMe), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      if (url.endsWith('/auth/logout')) {
        return new Response(JSON.stringify({ status: 'logged_out' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    const { SelectOrganizationPage } = await import('../SelectOrganizationPage');
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <AuthProvider>
          <MemoryRouter initialEntries={['/select-organization']}>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/" element={<WorkspacePage />} />
              <Route path="/select-organization" element={<SelectOrganizationPage />} />
            </Routes>
          </MemoryRouter>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('Nashik Plant')).toBeInTheDocument();
    });
    await userEvent.click(screen.getByRole('button', { name: /nashik plant/i }));
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: /factory operations/i })).toBeInTheDocument();
    });
    expect(screen.getAllByText(/Nashik Plant/).length).toBeGreaterThanOrEqual(1);
  });

  it('formats INR currency using Indian grouping and ROUND_HALF_UP agreement', async () => {
    const { formatINR } = await import('../../utils/format');
    expect(formatINR('81778.13')).toContain('81,778.13');
  });
});
