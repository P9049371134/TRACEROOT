import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { listCuttingScrapPage } from '../api/cutting';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR } from '../utils/format';

export function CuttingScrapPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [page, setPage] = useState(1);
  const canFin = hasPermission('financial.read');

  const q = useQuery({
    queryKey: ['cutting-scrap', orgId, sampleFilter, page],
    queryFn: () => listCuttingScrapPage({ sampleFilter, page, pageSize: 25 }),
  });
  const rows = q.data?.items ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy">Cutting Scrap & Process Loss</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Physical cutting offcuts and irrecoverable kerf process loss tracked separately from
            manual inventory scrap to prevent double-counting.
          </p>
        </div>
        <select
          value={sampleFilter}
          onChange={(e) => {
            setSampleFilter(e.target.value as 'all' | 'sample' | 'operational');
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="all">All Records</option>
          <option value="operational">Operational Only</option>
          <option value="sample">Sample Data Only</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
            <tr>
              <th className="px-3 py-2">Operation</th>
              <th className="px-3 py-2">Class</th>
              <th className="px-3 py-2">Description</th>
              <th className="px-3 py-2">Area (mm²)</th>
              <th className="px-3 py-2">Weight (kg)</th>
              <th className="px-3 py-2">Status</th>
              {canFin && <th className="px-3 py-2">Allocated Cost</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {q.isError ? (
              <tr>
                <td colSpan={canFin ? 7 : 6} className="px-3 py-6 text-center text-red-800">
                  Could not load cutting scrap records.
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={canFin ? 7 : 6} className="px-3 py-8 text-center text-ink-muted">
                  {q.isLoading ? 'Loading cutting scrap records…' : 'No cutting scrap or kerf loss records yet.'}
                </td>
              </tr>
            ) : (
              rows.map((r) => (
                <tr key={r.id}>
                  <td className="px-3 py-2 font-mono font-bold text-navy">
                    {r.operation_id ? (
                      <Link to={`/manufacturing/cutting/${r.operation_id}`} className="text-accent hover:underline">
                        {r.operation_code}
                      </Link>
                    ) : (
                      r.operation_code
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <StatusBadge tone={r.output_class === 'PROCESS_LOSS' ? 'neutral' : 'warn'}>
                      {r.output_class.replace(/_/g, ' ')}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2">{r.component_name ?? '—'}</td>
                  <td className="px-3 py-2 font-mono">{r.area_mm2 ?? '—'}</td>
                  <td className="px-3 py-2 font-mono">{r.weight_kg ?? '—'}</td>
                  <td className="px-3 py-2">{r.disposal_status ?? '—'}</td>
                  {canFin && (
                    <td className="px-3 py-2 font-mono">
                      {r.allocated_cost_inr !== null ? formatINR(r.allocated_cost_inr) : '—'}
                    </td>
                  )}
                </tr>
              ))
            )}
          </tbody>
        </table>
        {q.data && q.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={25}
            total={q.data.total}
            onPageChange={setPage}
            disabled={q.isFetching}
          />
        )}
      </div>
    </div>
  );
}
