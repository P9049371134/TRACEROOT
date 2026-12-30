import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { fetchSessions, revokeSessionRequest } from '../api/auth';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatDateTimeIST } from '../utils/format';

export function SessionsPage() {
  const { auth, logoutAll } = useAuth();
  const tz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [signingOutAll, setSigningOutAll] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const sessionsQuery = useQuery({
    queryKey: ['auth', 'sessions'],
    queryFn: fetchSessions,
  });

  const revokeMutation = useMutation({
    mutationFn: revokeSessionRequest,
    onSuccess: async () => {
      setErr(null);
      await queryClient.invalidateQueries({ queryKey: ['auth', 'sessions'] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Unable to revoke session.'),
  });

  const handleLogoutAll = async () => {
    if (signingOutAll) return;
    setSigningOutAll(true);
    setErr(null);
    try {
      await logoutAll();
      navigate('/login', { replace: true });
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Sign out failed.');
      setSigningOutAll(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Active Sessions</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Server-side sessions stored securely as hashed tokens in PostgreSQL.
          </p>
        </div>
        <button
          type="button"
          disabled={signingOutAll}
          onClick={() => void handleLogoutAll()}
          className="rounded bg-status-err px-4 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
        >
          {signingOutAll ? 'Signing out…' : 'Sign out all devices'}
        </button>
      </div>

      {err && (
        <div role="alert" className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-xs text-[#8f1d1d]">
          {err}
        </div>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {sessionsQuery.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading sessions…</p>
        ) : sessionsQuery.isError ? (
          <p className="p-4 text-sm text-status-err">Unable to load active sessions.</p>
        ) : (
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-steel-line bg-steel text-xs uppercase tracking-wide text-[#3a4558]">
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Device / Agent</th>
                <th className="px-4 py-2.5">IP</th>
                <th className="px-4 py-2.5">Last Active ({tz})</th>
                <th className="px-4 py-2.5">Expires ({tz})</th>
                <th className="px-4 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody>
              {(sessionsQuery.data ?? []).map((s) => (
                <tr key={s.id} className="border-b border-steel-bg">
                  <td className="px-4 py-2.5">
                    {s.is_current ? (
                      <StatusBadge tone="ok">Current</StatusBadge>
                    ) : (
                      <StatusBadge tone="neutral">Active</StatusBadge>
                    )}
                  </td>
                  <td className="max-w-xs truncate px-4 py-2.5 text-xs text-ink-muted">
                    {s.user_agent ?? 'Unknown browser'}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-xs">{s.ip_address ?? '—'}</td>
                  <td className="px-4 py-2.5 text-xs">{formatDateTimeIST(s.last_seen_at, tz)}</td>
                  <td className="px-4 py-2.5 text-xs">
                    {formatDateTimeIST(s.absolute_expires_at, tz)}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      disabled={revokeMutation.isPending}
                      onClick={() => revokeMutation.mutate(s.id)}
                      className="rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold hover:bg-steel disabled:opacity-50"
                    >
                      Revoke
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
