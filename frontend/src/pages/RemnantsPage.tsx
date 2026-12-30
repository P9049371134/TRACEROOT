import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { listReusableRemnantsPage } from '../api/cutting';
import { apiRequest } from '../api/client';
import { EngineeringGeometryViewer } from '../components/EngineeringGeometryViewer';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR, formatNumber } from '../utils/format';

interface RemnantDashboardDTO {
  available_count: number;
  total_area_mm2: string;
  total_weight_kg: string;
  estimated_recoverable_value_inr: string | null;
  reused_cutting_count: number;
  reused_weight_kg: string;
  realized_remnant_value_inr: string | null;
  scrapped_remnants_count: number;
  scrapped_remnants_weight_kg: string;
  aging_buckets: { '0_30d': number; '31_90d': number; '91_180d': number; over_180d: number };
  cost_policy_notice: string;
}

export function RemnantsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [page, setPage] = useState(1);

  const dashQ = useQuery({
    queryKey: ['remnants-dashboard', orgId, sampleFilter],
    queryFn: async () => {
      const { data } = await apiRequest<RemnantDashboardDTO>(
        `/cutting/remnants/dashboard?sample_filter=${sampleFilter}`,
      );
      return data;
    },
  });

  const q = useQuery({
    queryKey: ['remnants', orgId, sampleFilter, page],
    queryFn: () => listReusableRemnantsPage({ sampleFilter, page, pageSize: 25 }),
  });
  const rows = q.data?.items ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy">Reusable Remnants</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Persisted remaining polygon geometry with previous cutouts, lineage generation,
            source/consuming cutting links, and direct planner recutting.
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

      {dashQ.data && (
        <div className="space-y-2">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-md border border-t-[3px] border-steel-line border-t-[#10b981] bg-white p-3">
              <div className="text-[11px] font-semibold uppercase text-ink-muted">Available Remnants</div>
              <div className="mt-1 font-mono text-xl font-bold text-navy">{dashQ.data.available_count}</div>
              <div className="text-[11px] text-ink-muted">
                {formatNumber(dashQ.data.total_weight_kg)} kg · {formatNumber(dashQ.data.total_area_mm2)} mm²
              </div>
            </div>
            <div className="rounded-md border border-t-[3px] border-steel-line border-t-navy bg-white p-3">
              <div className="text-[11px] font-semibold uppercase text-ink-muted">Recoverable Value</div>
              <div className="mt-1 font-mono text-xl font-bold text-navy">
                {hasPermission('financial.read') && dashQ.data.estimated_recoverable_value_inr
                  ? formatINR(dashQ.data.estimated_recoverable_value_inr)
                  : '—'}
              </div>
              <div className="text-[11px] text-ink-muted">Proportional allocated cost</div>
            </div>
            <div className="rounded-md border border-t-[3px] border-steel-line border-t-[#0ea5e9] bg-white p-3">
              <div className="text-[11px] font-semibold uppercase text-ink-muted">Reused in Cutting</div>
              <div className="mt-1 font-mono text-xl font-bold text-[#065f46]">{dashQ.data.reused_cutting_count} cut(s)</div>
              <div className="text-[11px] text-ink-muted">
                {formatNumber(dashQ.data.reused_weight_kg)} kg reused
                {hasPermission('financial.read') && dashQ.data.realized_remnant_value_inr
                  ? ` · ${formatINR(dashQ.data.realized_remnant_value_inr)}`
                  : ''}
              </div>
            </div>
            <div className="rounded-md border border-t-[3px] border-steel-line border-t-[#f59e0b] bg-white p-3">
              <div className="text-[11px] font-semibold uppercase text-ink-muted">Remnant Aging</div>
              <div className="mt-1 grid grid-cols-2 gap-x-2 font-mono text-[11px] text-navy">
                <span>0–30d: <strong>{dashQ.data.aging_buckets['0_30d']}</strong></span>
                <span>31–90d: <strong>{dashQ.data.aging_buckets['31_90d']}</strong></span>
                <span>91–180d: <strong>{dashQ.data.aging_buckets['91_180d']}</strong></span>
                <span>&gt;180d: <strong>{dashQ.data.aging_buckets.over_180d}</strong></span>
              </div>
            </div>
          </div>
          <p className="text-[11px] text-ink-muted">{dashQ.data.cost_policy_notice}</p>
        </div>
      )}

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
            <tr>
              <th className="px-3 py-2">Preview</th>
              <th className="px-3 py-2">Remnant / Gen</th>
              <th className="px-3 py-2">Lineage & Ops</th>
              <th className="px-3 py-2">Grade / Batch</th>
              <th className="px-3 py-2">Area / Weight</th>
              <th className="px-3 py-2">Status / Consumed</th>
              {hasPermission('financial.read') && <th className="px-3 py-2">Allocated Cost</th>}
              <th className="px-3 py-2 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {q.isError ? (
              <tr>
                <td colSpan={hasPermission('financial.read') ? 8 : 7} className="px-3 py-6 text-center text-red-800">
                  Could not load reusable remnants.
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={hasPermission('financial.read') ? 8 : 7} className="px-3 py-8 text-center text-ink-muted">
                  {q.isLoading ? 'Loading remnants…' : 'No reusable remnants available yet.'}
                </td>
              </tr>
            ) : (
              rows.map((r) => {
                const consumedNum = Number(r.consumed_by_cutting_qty ?? '0');
                const eligibleForRecut = r.eligible && hasPermission('cutting.create');
                return (
                  <tr key={r.id} className="hover:bg-steel/25">
                    <td className="px-3 py-2">
                      <EngineeringGeometryViewer
                        title={r.code}
                        geometryJson={r.geometry_json}
                        shapeType={r.shape_type}
                        lengthMm={r.length_mm}
                        widthMm={r.width_mm}
                        thicknessMm={r.thickness_mm}
                        compact
                      />
                    </td>
                    <td className="px-3 py-2">
                      <div className="font-mono font-bold text-navy">
                        <Link to={`/inventory/items/${r.id}`} className="text-accent hover:underline">
                          {r.code}
                        </Link>{' '}
                        {r.is_demo && <StatusBadge tone="warn">Sample</StatusBadge>}
                      </div>
                      <div className="mt-0.5 text-[10px] text-ink-muted">
                        Gen {r.generation_depth ?? 1} · {r.geometry_verified ? 'Verified Polygon' : 'Area only'}
                      </div>
                    </td>
                    <td className="px-3 py-2 text-[11px] space-y-0.5">
                      {r.parent_item_code && r.parent_item_id && (
                        <div>
                          Parent:{' '}
                          <Link to={`/inventory/items/${r.parent_item_id}`} className="font-mono text-accent hover:underline">
                            {r.parent_item_code}
                          </Link>
                        </div>
                      )}
                      {r.root_sheet_code && r.root_sheet_id && r.root_sheet_id !== r.parent_item_id && (
                        <div>
                          Root:{' '}
                          <Link to={`/inventory/items/${r.root_sheet_id}`} className="font-mono text-navy hover:underline">
                            {r.root_sheet_code}
                          </Link>
                        </div>
                      )}
                      {(r.previous_cutting_ops ?? []).length > 0 && (
                        <div className="text-[10px] text-ink-muted">
                          From:{' '}
                          {(r.previous_cutting_ops ?? []).map((op, i) => (
                            <span key={op.id}>
                              {i > 0 && ', '}
                              <Link to={`/manufacturing/cutting/${op.id}`} className="font-mono text-accent hover:underline">
                                {op.code}
                              </Link>
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-3 py-2">
                      <div>{r.grade_name}</div>
                      <div className="font-mono text-[10px] text-ink-muted">{r.batch_code} · {r.heat_number}</div>
                    </td>
                    <td className="px-3 py-2 font-mono">
                      <div>{r.area_mm2 ? `${Number(r.area_mm2).toLocaleString('en-IN')} mm²` : '—'}</div>
                      <div className="text-[10px] text-ink-muted">{r.weight_kg ?? '—'} kg</div>
                    </td>
                    <td className="px-3 py-2 space-y-0.5">
                      <div className="flex flex-wrap gap-1">
                        <StatusBadge
                          tone={
                            r.quality_disposition === 'PASSED'
                              ? 'ok'
                              : ['REJECTED', 'FAILED'].includes(r.quality_disposition)
                                ? 'err'
                                : 'warn'
                          }
                        >
                          {r.quality_disposition}
                        </StatusBadge>
                        <StatusBadge tone={r.status === 'CONSUMED' ? 'neutral' : 'ok'}>
                          {r.status}
                        </StatusBadge>
                      </div>
                      <div className="font-mono text-[10px] text-ink-muted">
                        Consumed: {r.consumed_by_cutting_qty ?? '0'}
                        {r.consuming_cutting_op_id && r.consuming_cutting_op_code && (
                          <span>
                            {' · '}
                            <Link
                              to={`/manufacturing/cutting/${r.consuming_cutting_op_id}`}
                              className="font-semibold text-accent hover:underline"
                            >
                              {r.consuming_cutting_op_code}
                            </Link>
                          </span>
                        )}
                      </div>
                    </td>
                    {hasPermission('financial.read') && (
                      <td className="px-3 py-2 font-mono">
                        {r.allocated_cost_inr !== null ? formatINR(r.allocated_cost_inr) : 'Unknown'}
                      </td>
                    )}
                    <td className="px-3 py-2 text-right">
                      <div className="flex justify-end gap-1.5">
                        <Link to={`/inventory/items/${r.id}`} className="rounded border border-steel-strong px-2 py-0.5 text-[10px] hover:bg-steel">
                          Open
                        </Link>
                        {!r.eligible && consumedNum === 0 && (
                          <span className="max-w-44 text-left text-xs text-amber-800">{r.ineligible_reason}</span>
                        )}
                        {eligibleForRecut && (
                          <Link
                            to={`/manufacturing/cutting/new?itemId=${encodeURIComponent(r.id)}`}
                            className="rounded bg-navy px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-navy-hover"
                          >
                            Open in Planner
                          </Link>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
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
