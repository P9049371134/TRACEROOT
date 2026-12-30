import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { fetchQualityDashboard } from '../api/quality';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatIndianDate } from '../utils/factoryDate';
import { formatNumber } from '../utils/format';

function fmtUnitMap(m: Record<string, string>): string {
  const entries = Object.entries(m);
  if (entries.length === 0) return '0';
  return entries.map(([u, v]) => `${formatNumber(v)} ${u}`).join(' · ');
}

export function QualityDashboardPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';

  const q = useQuery({
    queryKey: ['quality-dashboard', orgId],
    queryFn: fetchQualityDashboard,
  });

  const d = q.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Quality Dashboard</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Live inspection queues, quarantined returns, rejected stock, certificates, and non-conformances.
          </p>
        </div>
        {hasPermission('quality.inspect') && (
          <Link
            to="/quality/inspect"
            className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            + New Inspection
          </Link>
        )}
      </div>

      {q.isLoading && <p className="text-sm text-ink-muted">Loading quality overview…</p>}
      {q.isError && (
        <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">
          Unable to load quality dashboard.
        </div>
      )}

      {d && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Link to="/quality/pending" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Pending Inspections</div>
              <div className="mt-2 text-2xl font-bold text-navy">{d.pending_items_count}</div>
              <div className="mt-1 text-xs text-ink-muted">
                {d.pending_batches_count} batches · {d.on_hold_items_count} on hold
              </div>
            </Link>

            <Link to="/quality-holds" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Quarantined Lots</div>
              <div className="mt-2 text-2xl font-bold text-navy">{d.quarantined_lots_open}</div>
              <div className="mt-1 text-xs text-ink-muted">{fmtUnitMap(d.quarantined_qty_by_unit)}</div>
            </Link>

            <Link to="/quality/rejected" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Rejected Material</div>
              <div className="mt-2 text-2xl font-bold text-[#8f1d1d]">{d.rejected_items_count}</div>
              <div className="mt-1 text-xs text-ink-muted">{fmtUnitMap(d.rejected_qty_by_unit)}</div>
            </Link>

            <Link to="/quality/ncrs" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Open NCRs</div>
              <div className="mt-2 text-2xl font-bold text-navy">{d.open_ncrs_count}</div>
              <div className="mt-1 text-xs text-[#8f1d1d]">
                {d.blocking_ncrs_count} blocking production
              </div>
            </Link>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Link to="/quality/certificates" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Certs Pending Review</div>
              <div className="mt-1 text-xl font-bold text-navy">{d.certificates_pending_verification}</div>
            </Link>
            <Link to="/quality/certificates" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Verified Certificates</div>
              <div className="mt-1 text-xl font-bold text-[#065f46]">{d.certificates_verified}</div>
            </Link>
            <Link to="/quality/certificates" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Expiring (30 Days)</div>
              <div className="mt-1 text-xl font-bold text-[#92400e]">{d.certificates_expiring_soon}</div>
            </Link>
            <Link to="/quality/certificates" className="rounded-md border border-steel-line bg-white p-4 hover:border-navy">
              <div className="text-xs font-semibold uppercase text-ink-muted">Expired Certificates</div>
              <div className="mt-1 text-xl font-bold text-[#8f1d1d]">{d.certificates_expired}</div>
            </Link>
          </div>

          <section className="rounded-md border border-steel-line bg-white">
            <div className="flex items-center justify-between border-b border-steel-line px-4 py-3">
              <h2 className="text-sm font-bold text-navy">Recent Inspections</h2>
              <Link to="/inspections" className="text-xs font-semibold text-accent hover:underline">
                View all history
              </Link>
            </div>
            {d.recent_inspections.length === 0 ? (
              <p className="p-6 text-sm text-ink-muted">No inspections recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                      <th className="px-3 py-2">Code</th>
                      <th className="px-3 py-2">Date</th>
                      <th className="px-3 py-2">Target</th>
                      <th className="px-3 py-2">Type</th>
                      <th className="px-3 py-2">Eval</th>
                      <th className="px-3 py-2">Decision</th>
                      <th className="px-3 py-2">Inspector</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.recent_inspections.map((ins) => (
                      <tr key={ins.id} className="border-b border-steel-bg">
                        <td className="px-3 py-2 font-mono font-semibold text-navy">{ins.code}</td>
                        <td className="px-3 py-2 font-mono">{formatIndianDate(ins.inspection_date)}</td>
                        <td className="px-3 py-2 font-mono">
                          {ins.material_item_id ? (
                            <Link to={`/inventory/items/${ins.material_item_id}`} className="text-accent hover:underline">
                              {ins.material_code ?? 'Item'}
                            </Link>
                          ) : ins.batch_id ? (
                            <Link to={`/inventory/batches/${ins.batch_id}`} className="text-accent hover:underline">
                              {ins.batch_code ?? 'Batch'}
                            </Link>
                          ) : '—'}
                        </td>
                        <td className="px-3 py-2">{ins.inspection_type.replace(/_/g, ' ')}</td>
                        <td className="px-3 py-2">{ins.evaluation_status ?? '—'}</td>
                        <td className="px-3 py-2">
                          <StatusBadge tone={ins.result === 'PASS' ? 'ok' : ins.result === 'FAIL' ? 'err' : 'warn'}>
                            {ins.result}
                          </StatusBadge>
                        </td>
                        <td className="px-3 py-2">{ins.inspector_name ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
