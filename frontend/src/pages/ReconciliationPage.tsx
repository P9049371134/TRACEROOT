import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { fetchReconciliation } from '../api/inventoryOps';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatDateTimeIST } from '../utils/format';

export function ReconciliationPage() {
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const tz = auth?.active_organization?.timezone ?? 'Asia/Kolkata';

  const query = useQuery({
    queryKey: ['reconciliation', orgId],
    queryFn: fetchReconciliation,
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Inventory &amp; Financial Reconciliation</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Read-only audit comparing receipts, immutable stock ledger sums, active reservations, open issues, location balances, and exact batch-to-item INR allocations.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void query.refetch()}
          className="rounded border border-steel-strong bg-white px-3.5 py-2 text-xs font-semibold text-navy hover:bg-steel"
        >
          Re-run Check
        </button>
      </div>

      {query.isLoading ? (
        <p className="text-sm text-ink-muted">Running reconciliation checks…</p>
      ) : query.isError || !query.data ? (
        <div className="rounded border border-status-err/40 bg-[#fde8e8] p-4 text-sm text-[#8f1d1d]">
          Could not run reconciliation report.
        </div>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-4">
            <div className="rounded-md border border-steel-line bg-white p-4">
              <div className="text-xs uppercase text-ink-muted">Status</div>
              <div className="mt-2">
                <StatusBadge tone={query.data.is_balanced ? 'ok' : 'err'}>
                  {query.data.is_balanced ? 'BALANCED' : 'DISCREPANCIES FOUND'}
                </StatusBadge>
              </div>
            </div>
            <div className="rounded-md border border-steel-line bg-white p-4">
              <div className="text-xs uppercase text-ink-muted">Items Checked</div>
              <div className="mt-1 font-mono text-2xl font-bold text-navy">{query.data.items_checked}</div>
            </div>
            <div className="rounded-md border border-steel-line bg-white p-4">
              <div className="text-xs uppercase text-ink-muted">Batches Checked</div>
              <div className="mt-1 font-mono text-2xl font-bold text-navy">{query.data.batches_checked}</div>
            </div>
            <div className="rounded-md border border-steel-line bg-white p-4">
              <div className="text-xs uppercase text-ink-muted">Discrepancies</div>
              <div className={`mt-1 font-mono text-2xl font-bold ${query.data.discrepancy_count > 0 ? 'text-[#8f1d1d]' : 'text-[#065f46]'}`}>
                {query.data.discrepancy_count}
              </div>
            </div>
          </div>

          <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
            {query.data.discrepancies.length === 0 ? (
              <div className="p-6 text-sm text-[#065f46]">
                All stock buckets, ledger entries, reservations, open issues, location balances, and INR batch allocations reconcile with zero discrepancy.
              </div>
            ) : (
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                    <th className="px-3 py-2.5">Check</th>
                    <th className="px-3 py-2.5">Severity</th>
                    <th className="px-3 py-2.5">Record</th>
                    <th className="px-3 py-2.5">Expected</th>
                    <th className="px-3 py-2.5">Actual</th>
                    <th className="px-3 py-2.5">Diff</th>
                    <th className="px-3 py-2.5">Details</th>
                  </tr>
                </thead>
                <tbody>
                  {query.data.discrepancies.map((d, idx) => (
                    <tr key={`${d.entity_id}-${d.check_type}-${idx}`} className="border-b border-steel-bg">
                      <td className="px-3 py-2 font-mono font-semibold">{d.check_type}</td>
                      <td className="px-3 py-2"><StatusBadge tone={d.severity === 'CRITICAL' ? 'err' : 'warn'}>{d.severity}</StatusBadge></td>
                      <td className="px-3 py-2 font-mono">
                        <Link
                          to={d.entity_type === 'material_batch' ? `/inventory/batches/${d.entity_id}` : `/inventory/items/${d.entity_id}`}
                          className="text-accent hover:underline"
                        >
                          {d.entity_code}
                        </Link>
                      </td>
                      <td className="px-3 py-2 font-mono">{d.expected_value}</td>
                      <td className="px-3 py-2 font-mono">{d.actual_value}</td>
                      <td className="px-3 py-2 font-mono font-semibold text-[#8f1d1d]">{d.difference}</td>
                      <td className="px-3 py-2 text-ink-muted">{d.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <p className="text-xs text-ink-muted">
            Generated {formatDateTimeIST(query.data.generated_at, tz)} ({tz}). This report is strictly read-only and never silently modifies historical records.
          </p>
        </>
      )}
    </div>
  );
}
