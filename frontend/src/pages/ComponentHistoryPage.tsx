import { useQuery } from '@tanstack/react-query';
import { fetchAssignmentHistory } from '../api/assembly';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatDateTimeIST } from '../utils/format';

export function ComponentHistoryPage() {
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const tz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';
  const histQ = useQuery({
    queryKey: ['assembly-history', orgId],
    queryFn: () => fetchAssignmentHistory(),
  });
  const rows = histQ.data ?? [];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-navy">Component Assignment & Replacement History</h1>
        <p className="mt-0.5 text-xs text-ink-muted">
          Immutable append-only history of every component installation, removal, quarantine transfer, and replacement.
        </p>
      </div>

      {histQ.isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900">
          Unable to load component assignment history.
        </div>
      )}

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="min-w-full divide-y divide-steel-line text-left text-xs">
          <thead className="bg-steel/50 text-[11px] uppercase tracking-wide text-ink-muted">
            <tr>
              <th className="px-3 py-2">Recorded</th>
              <th className="px-3 py-2">Product / Serial</th>
              <th className="px-3 py-2">Component</th>
              <th className="px-3 py-2">Position</th>
              <th className="px-3 py-2">Transition</th>
              <th className="px-3 py-2">Replaced By</th>
              <th className="px-3 py-2">Actor</th>
              <th className="px-3 py-2">Notes</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-3 py-6 text-center text-ink-muted">
                  {histQ.isLoading ? 'Loading component history…' : 'No component assignment history recorded.'}
                </td>
              </tr>
            ) : (
              rows.map((h) => (
                <tr key={h.id} className="hover:bg-steel/20">
                  <td className="px-3 py-2 font-mono text-[11px] whitespace-nowrap">
                    {formatDateTimeIST(h.recorded_at, tz)}
                  </td>
                  <td className="px-3 py-2 font-mono font-semibold text-navy">
                    {h.product_code}
                    {h.serial_number && <div className="text-[10px] text-ink-muted">{h.serial_number}</div>}
                  </td>
                  <td className="px-3 py-2 font-mono">{h.material_code}</td>
                  <td className="px-3 py-2">{h.position_label}</td>
                  <td className="px-3 py-2">
                    <StatusBadge tone={h.to_status === 'INSTALLED' ? 'ok' : h.to_status === 'REMOVED' ? 'warn' : 'neutral'}>
                      {h.from_status ? `${h.from_status} → ` : ''}
                      {h.to_status}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2 font-mono">{h.replaced_by_material_code ?? '—'}</td>
                  <td className="px-3 py-2">{h.actor_name ?? '—'}</td>
                  <td className="px-3 py-2 text-[11px] text-ink-muted">{h.notes ?? '—'}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
