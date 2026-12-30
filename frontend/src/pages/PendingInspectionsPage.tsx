import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { fetchPendingQuality } from '../api/quality';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatIndianDate } from '../utils/factoryDate';
import { formatNumber } from '../utils/format';

export function PendingInspectionsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const canInspect = hasPermission('quality.inspect');

  const q = useQuery({
    queryKey: ['quality-pending', orgId],
    queryFn: fetchPendingQuality,
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Pending Inspections</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Received and held materials awaiting quality approval before production use.
        </p>
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading pending queue…</p>
        ) : q.isError ? (
          <p role="alert" className="p-4 text-sm text-red-800">
            Could not load pending inspections. Please retry.
          </p>
        ) : (q.data ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">All received materials have been inspected.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Batch</th>
                <th className="px-3 py-2.5">Heat No</th>
                <th className="px-3 py-2.5">Grade</th>
                <th className="px-3 py-2.5">Received</th>
                <th className="px-3 py-2.5">Quantity</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Action</th>
              </tr>
            </thead>
            <tbody>
              {(q.data ?? []).map((row) => {
                const isBatch = row.target_type === 'BATCH';
                const detailHref = isBatch
                  ? `/inventory/batches/${row.target_id}`
                  : `/inventory/items/${row.target_id}`;
                const inspectHref = isBatch
                  ? `/quality/inspect?batchId=${encodeURIComponent(row.target_id)}`
                  : `/quality/inspect?itemId=${encodeURIComponent(row.target_id)}`;
                return (
                  <tr key={`${row.target_type}-${row.target_id}`} className="border-b border-steel-bg">
                    <td className="px-3 py-2.5 font-mono font-semibold text-navy">
                      <Link to={detailHref} className="text-accent hover:underline">
                        {row.code}
                      </Link>
                      {isBatch && (
                        <span className="ml-1.5 rounded bg-steel px-1 py-0.5 text-[9px] font-sans uppercase text-ink-muted">
                          Batch
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono">{row.batch_code}</td>
                    <td className="px-3 py-2.5 font-mono">{row.heat_number ?? '—'}</td>
                    <td className="px-3 py-2.5">{row.grade_name}</td>
                    <td className="px-3 py-2.5 font-mono">{formatIndianDate(row.received_date)}</td>
                    <td className="px-3 py-2.5 font-mono">
                      {formatNumber(row.quantity)} {row.unit}
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge tone="warn">{row.quality_disposition.replace(/_/g, ' ')}</StatusBadge>
                    </td>
                    <td className="px-3 py-2.5">
                      {canInspect ? (
                        <Link
                          to={inspectHref}
                          className="font-semibold text-accent hover:underline"
                        >
                          Inspect
                        </Link>
                      ) : (
                        <span className="text-ink-muted">View only</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
