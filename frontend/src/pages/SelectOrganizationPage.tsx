import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiClientError } from '../api/client';
import { useAuth } from '../context/AuthContext';

export function SelectOrganizationPage() {
  const { auth, switchOrganization, logout } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [selecting, setSelecting] = useState<string | null>(null);

  if (!auth) {
    return null;
  }

  const handleSelect = async (orgId: string) => {
    setError(null);
    setSelecting(orgId);
    try {
      await switchOrganization(orgId);
      navigate('/', { replace: true });
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : 'Unable to switch factory.');
    } finally {
      setSelecting(null);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-steel-bg p-4">
      <div className="w-full max-w-lg rounded-lg border border-steel-line bg-white p-6 shadow-sm">
        <h1 className="text-xl font-bold text-navy">Select active factory</h1>
        <p className="mt-1 text-sm text-ink-muted">
          Signed in as <strong>{auth.user.full_name}</strong> ({auth.user.email}). Choose the
          organization you want to work in.
        </p>

        {error && (
          <div role="alert" className="mt-3 rounded border border-status-err/40 bg-[#fde8e8] px-3 py-2 text-xs text-[#8f1d1d]">
            {error}
          </div>
        )}

        <div className="mt-5 space-y-2.5">
          {auth.available_organizations.map((org) => (
            <button
              key={org.org_id}
              type="button"
              disabled={selecting !== null}
              onClick={() => void handleSelect(org.org_id)}
              className="flex w-full items-center justify-between rounded-md border border-steel-line bg-white px-4 py-3 text-left transition-colors hover:border-[#10b981] hover:bg-[#f8fafc] disabled:opacity-60"
            >
              <div>
                <div className="font-semibold text-navy">{org.org_name}</div>
                <div className="mt-0.5 text-xs text-ink-muted">
                  Code: <span className="font-mono">{org.org_code}</span> · Roles:{' '}
                  {org.role_codes.join(', ') || 'None'}
                </div>
              </div>
              <span className="text-xs font-semibold text-[#059669]">
                {selecting === org.org_id ? 'Opening…' : 'Open →'}
              </span>
            </button>
          ))}
        </div>

        <div className="mt-5 border-t border-steel-line pt-4">
          <button
            type="button"
            onClick={() => void logout().then(() => navigate('/login', { replace: true }))}
            className="text-xs font-medium text-ink-muted hover:text-navy"
          >
            Sign out
          </button>
        </div>
      </div>
    </main>
  );
}
