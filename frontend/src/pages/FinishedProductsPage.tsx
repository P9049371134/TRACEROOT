import { useQuery } from '@tanstack/react-query';
import { QrCode } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchProductInstances } from '../api/assembly';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR } from '../utils/format';

function instTone(status: string): BadgeTone {
  if (status === 'READY_FOR_DISPATCH' || status === 'COMPLETED' || status === 'DISPATCHED') return 'ok';
  if (status === 'ON_HOLD' || status === 'CANCELLED') return 'err';
  if (status === 'INSPECTION' || status === 'ASSEMBLY') return 'warn';
  return 'neutral';
}

export function FinishedProductsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const canFin = hasPermission('financial.read');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');

  const instsQ = useQuery({
    queryKey: ['product-instances', orgId, sampleFilter],
    queryFn: () => fetchProductInstances({ sampleFilter }),
  });
  const items = instsQ.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-navy">Finished Products & Serialized Units</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Serialized product instances with BOM completeness, inspection status, material-only costing, and QR links.
          </p>
        </div>
        <select
          value={sampleFilter}
          onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
          className="rounded border border-steel-strong px-2 py-1.5 text-xs"
        >
          <option value="all">All records</option>
          <option value="operational">Operational only</option>
          <option value="sample">Sample records</option>
        </select>
      </div>

      {instsQ.isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          Unable to load finished product instances.
        </div>
      )}

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="min-w-full divide-y divide-steel-line text-left text-xs">
          <thead className="bg-steel/50 text-[11px] uppercase tracking-wide text-ink-muted">
            <tr>
              <th className="px-3 py-2">Serial Number</th>
              <th className="px-3 py-2">Product</th>
              <th className="px-3 py-2">BOM</th>
              <th className="px-3 py-2">Components</th>
              <th className="px-3 py-2">Quality</th>
              <th className="px-3 py-2">Status</th>
              {canFin && <th className="px-3 py-2">Material Cost</th>}
              <th className="px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {items.length === 0 ? (
              <tr>
                <td colSpan={canFin ? 8 : 7} className="px-3 py-6 text-center text-ink-muted">
                  {instsQ.isLoading ? 'Loading finished products…' : 'No serialized product units found.'}
                </td>
              </tr>
            ) : (
              items.map((inst) => (
                <tr key={inst.id} className="hover:bg-steel/20">
                  <td className="px-3 py-2 font-mono font-bold text-navy">
                    <Link to={`/manufacturing/assembly/${inst.id}`} className="text-accent hover:underline">
                      {inst.serial_number}
                    </Link>
                    {inst.is_demo && (
                      <span className="ml-1 rounded bg-amber-100 px-1 py-0.5 text-[9px] text-amber-800">
                        SAMPLE
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-semibold text-navy">{inst.product_name}</div>
                    <div className="font-mono text-[10px] text-ink-muted">{inst.product_code}</div>
                  </td>
                  <td className="px-3 py-2 font-mono">
                    {inst.bom_code ?? '—'}
                    {inst.bom_revision_label ? ` (${inst.bom_revision_label})` : ''}
                  </td>
                  <td className="px-3 py-2 font-mono">
                    {inst.active_component_count}/{inst.required_bom_line_count}
                    {inst.missing_required_lines.length > 0 && (
                      <span className="ml-1 text-[10px] text-amber-800">
                        ({inst.missing_required_lines.length} missing)
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <StatusBadge tone={inst.quality_disposition === 'PASSED' ? 'ok' : inst.quality_disposition === 'FAILED' ? 'err' : 'warn'}>
                      {inst.quality_disposition}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap items-center gap-1">
                      <StatusBadge tone={instTone(inst.status)}>{inst.status}</StatusBadge>
                      {inst.dispatch_hold_flagged && (
                        <span
                          className="rounded bg-red-600 px-1.5 py-0.5 text-[9px] font-bold text-white"
                          title={(inst.held_component_warnings ?? []).join(' | ') || 'Batch or component hold active'}
                        >
                          HOLD FLAGGED
                        </span>
                      )}
                      {!inst.dispatch_hold_flagged && (inst.held_component_count ?? 0) > 0 && (
                        <span
                          className="rounded bg-amber-100 px-1 py-0.5 text-[9px] font-bold text-amber-900"
                          title={(inst.held_component_warnings ?? []).join(' | ')}
                        >
                          {inst.held_component_count} HELD
                        </span>
                      )}
                      {inst.blocking_ncr_count > 0 && (
                        <span className="rounded bg-red-100 px-1 py-0.5 text-[9px] font-bold text-red-800">
                          {inst.blocking_ncr_count} NCR
                        </span>
                      )}
                    </div>
                  </td>
                  {canFin && (
                    <td className="px-3 py-2 font-mono">
                      {inst.cost_summary?.cost_status === 'UNKNOWN' ? (
                        <span className="text-ink-muted">Unavailable</span>
                      ) : (
                        <>
                          {formatINR(inst.cost_summary?.known_material_cost_inr)}
                          {inst.cost_summary?.cost_status === 'PARTIAL' && (
                            <span className="ml-1 text-[10px] text-amber-800">(partial)</span>
                          )}
                        </>
                      )}
                    </td>
                  )}
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      <Link to={`/manufacturing/assembly/${inst.id}`} className="text-accent hover:underline">
                        Open
                      </Link>
                      {hasPermission('identifiers.read') && (
                        <Link
                          to={`/identify/codes?targetType=PRODUCT_INSTANCE&targetId=${encodeURIComponent(inst.id)}`}
                          className="inline-flex items-center gap-0.5 text-ink-muted hover:text-navy"
                          title="Generate QR / Data Matrix"
                        >
                          <QrCode className="h-3.5 w-3.5" />
                        </Link>
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
