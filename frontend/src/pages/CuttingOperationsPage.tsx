import { useQuery } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { listCuttingOperations } from '../api/cutting';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

function statusTone(st: string): BadgeTone {
  if (st === 'COMPLETED') return 'ok';
  if (st === 'CANCELLED') return 'err';
  if (st === 'APPROVED' || st === 'IN_PROGRESS') return 'neutral';
  return 'warn';
}

export function CuttingOperationsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const [statusFilter, setStatusFilter] = useState('');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');

  const q = useQuery({
    queryKey: ['cutting-ops', orgId, statusFilter, sampleFilter],
    queryFn: () => listCuttingOperations({ status: statusFilter, sampleFilter }),
  });
  const rows = q.data ?? [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-navy">Cutting Operations</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Plan, validate, approve, and execute manual sheet-metal cutting transformations with
            authoritative Shapely geometry checking and exact-paisa cost allocation.
          </p>
        </div>
        {hasPermission('cutting.create') && (
          <Link
            to="/manufacturing/cutting/new"
            className="inline-flex items-center gap-1.5 rounded bg-navy px-3.5 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            <Plus className="h-3.5 w-3.5" />
            New Cutting Operation
          </Link>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-xs">
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
        >
          <option value="">All Statuses</option>
          <option value="DRAFT">Draft</option>
          <option value="PLANNED">Planned</option>
          <option value="APPROVED">Approved</option>
          <option value="IN_PROGRESS">In Progress</option>
          <option value="COMPLETED">Completed</option>
          <option value="CANCELLED">Cancelled</option>
        </select>
        <select
          value={sampleFilter}
          onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
        >
          <option value="all">All Records</option>
          <option value="operational">Operational Only</option>
          <option value="sample">Sample Data Only</option>
        </select>
      </div>

      {q.isError && (
        <div role="alert" className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          Unable to load cutting operations.
        </div>
      )}

      <div className="overflow-x-auto rounded border border-steel-line bg-white">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
            <tr>
              <th className="px-3 py-2">Operation</th>
              <th className="px-3 py-2">Input Sheet</th>
              <th className="px-3 py-2">Method</th>
              <th className="px-3 py-2">Status / Layout</th>
              <th className="px-3 py-2">Utilization</th>
              <th className="px-3 py-2">Outputs</th>
              <th className="px-3 py-2 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-steel-line">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-8 text-center text-ink-muted">
                  {q.isLoading ? 'Loading cutting operations…' : 'No cutting operations recorded yet.'}
                </td>
              </tr>
            ) : (
              rows.map((op) => (
                <tr key={op.id} className="hover:bg-steel/25">
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-1.5 font-mono font-bold text-navy">
                      {op.code}
                      {op.is_demo && <StatusBadge tone="warn">Sample</StatusBadge>}
                    </div>
                    <div className="text-[11px] text-ink-muted">{op.title ?? '—'}</div>
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-mono font-semibold text-navy">{op.input_material_code ?? '—'}</div>
                    <div className="text-[10px] text-ink-muted">
                      {op.input_grade_name} · {op.input_dimensions_label}
                    </div>
                  </td>
                  <td className="px-3 py-2">{op.cutting_method.replace(/_/g, ' ')}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-1">
                      <StatusBadge tone={statusTone(op.status)}>{op.status}</StatusBadge>
                      <span className="rounded bg-steel px-1.5 py-0.5 text-[10px] text-[#3a4558]">
                        {op.layout_status.replace(/_/g, ' ')}
                      </span>
                    </div>
                  </td>
                  <td className="px-3 py-2 font-mono">{op.utilization_pct ? `${op.utilization_pct}%` : '—'}</td>
                  <td className="px-3 py-2 font-mono">{op.outputs.length}</td>
                  <td className="px-3 py-2 text-right">
                    <Link
                      to={`/manufacturing/cutting/${op.id}`}
                      className="rounded border border-steel-strong px-2.5 py-1 text-[11px] font-semibold text-navy hover:bg-steel"
                    >
                      Open
                    </Link>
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
