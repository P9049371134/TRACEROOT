import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchInspections, fetchQuarantineLots, resolveQuarantineLot } from '../api/analytics';
import { makeIdempotencyKey } from '../api/inventoryOps';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import type { QuarantineLotDTO } from '../types/analytics';
import { useAuth } from '../context/AuthContext';
import { formatIndianDate } from '../utils/factoryDate';
import { formatINR, formatNumber } from '../utils/format';

export function InspectionsPage() {
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const [resultFilter, setResultFilter] = useState('');
  const [page, setPage] = useState(1);

  const q = useQuery({
    queryKey: ['inspections', orgId, resultFilter, page],
    queryFn: () => fetchInspections({ result: resultFilter || undefined, page }),
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Quality Inspections</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Complete history of batch and material inspection decisions.
        </p>
      </div>

      <div className="flex items-center gap-3 rounded-md border border-steel-line bg-white p-3">
        <select
          value={resultFilter}
          onChange={(e) => {
            setResultFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
        >
          <option value="">All results</option>
          <option value="PASS">Pass</option>
          <option value="CONDITIONAL">Conditional</option>
          <option value="PENDING">On Hold / Pending</option>
          <option value="FAIL">Fail / Reject</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading inspections…</p>
        ) : q.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load quality inspections.</p>
        ) : (q.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No quality inspections recorded yet.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Inspection</th>
                <th className="px-3 py-2.5">Date</th>
                <th className="px-3 py-2.5">Target</th>
                <th className="px-3 py-2.5">Type</th>
                <th className="px-3 py-2.5">Result</th>
                <th className="px-3 py-2.5">Inspector</th>
                <th className="px-3 py-2.5">Remarks</th>
              </tr>
            </thead>
            <tbody>
              {(q.data?.items ?? []).map((ins) => (
                <tr key={ins.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy">{ins.code}</td>
                  <td className="px-3 py-2.5 font-mono">{formatIndianDate(ins.inspection_date)}</td>
                  <td className="px-3 py-2.5">
                    {ins.batch_id ? (
                      <Link to={`/inventory/batches/${ins.batch_id}`} className="text-accent hover:underline">
                        Batch
                      </Link>
                    ) : ins.material_item_id ? (
                      <Link to={`/inventory/items/${ins.material_item_id}`} className="text-accent hover:underline">
                        Material
                      </Link>
                    ) : '—'}
                  </td>
                  <td className="px-3 py-2.5">{ins.inspection_type.replace(/_/g, ' ')}</td>
                  <td className="px-3 py-2.5">
                    <StatusBadge tone={ins.result === 'PASS' ? 'ok' : ins.result === 'FAIL' ? 'err' : 'warn'}>
                      {ins.result}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2.5">{ins.inspector_name ?? '—'}</td>
                  <td className="px-3 py-2.5 text-ink-muted">{ins.remarks ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {q.data && q.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={q.data.page_size}
            total={q.data.total}
            onPageChange={setPage}
            disabled={q.isFetching}
          />
        )}
      </div>
    </div>
  );
}

export function QualityHoldsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const canInspect = hasPermission('quality.inspect');
  const canApprove = hasPermission('quality.approve');
  const canReject = hasPermission('quality.reject');
  const canFin = hasPermission('financial.read');

  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<QuarantineLotDTO | null>(null);
  const [decision, setDecision] = useState<'APPROVE' | 'REJECT'>('APPROVE');
  const [dispositionAction, setDispositionAction] = useState<string>('REMAIN_ON_HOLD');
  const [qty, setQty] = useState('');
  const [remarks, setRemarks] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['quarantine', orgId, statusFilter, page],
    queryFn: () => fetchQuarantineLots({ status: statusFilter || undefined, page }),
  });

  const resolveMut = useMutation({
    mutationFn: (ql: QuarantineLotDTO) =>
      resolveQuarantineLot(ql.id, {
        decision,
        ...(decision === 'REJECT' ? { disposition_action: dispositionAction } : {}),
        quantity: qty.trim() || ql.remaining_qty,
        remarks: remarks.trim(),
        expected_version: ql.version,
        idempotency_key: makeIdempotencyKey('qrn'),
      }),
    onSuccess: async (res) => {
      setErr(null);
      setMsg(`Quarantine lot ${res.code} updated (${res.status}).`);
      setTarget(null);
      setRemarks('');
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['quarantine', orgId] }),
        qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
        qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['quality-rejected', orgId] }),
        qc.invalidateQueries({ queryKey: ['inspections', orgId] }),
        qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Resolution failed.'),
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Quality Holds &amp; Quarantined Returns</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Returned material awaiting inspection is isolated here so approved stock stays safe for production.
        </p>
      </div>

      {msg && <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2 text-sm text-[#065f46]">{msg}</div>}
      {err && <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}

      <div className="flex items-center gap-3 rounded-md border border-steel-line bg-white p-3">
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
        >
          <option value="">All statuses</option>
          <option value="OPEN">Open</option>
          <option value="PARTIALLY_RESOLVED">Partially Resolved</option>
          <option value="APPROVED">Approved</option>
          <option value="REJECTED">Rejected</option>
          <option value="MIXED">Mixed</option>
        </select>
      </div>

      {target && (
        <section className="rounded-md border border-[#10b981] bg-[#f8fafc] p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy">
              Resolve {target.code} ({target.material_code}) — Remaining: {formatNumber(target.remaining_qty)} {target.unit}
            </h2>
            <button type="button" onClick={() => setTarget(null)} className="text-ink-muted hover:underline">
              Cancel
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label>
              <span className="font-medium text-ink">Decision</span>
              <select
                value={decision}
                onChange={(e) => setDecision(e.target.value as 'APPROVE' | 'REJECT')}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
              >
                {canApprove && <option value="APPROVE">Approve (Release to Usable Stock)</option>}
                {canReject && <option value="REJECT">Reject (Move to Rejected Stock)</option>}
              </select>
            </label>
            {decision === 'REJECT' && (
              <label>
                <span className="font-medium text-ink">Disposition Action</span>
                <select
                  value={dispositionAction}
                  onChange={(e) => setDispositionAction(e.target.value)}
                  className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm"
                >
                  <option value="REMAIN_ON_HOLD">Remain on Hold</option>
                  <option value="RETURN_TO_SUPPLIER">Return to Supplier</option>
                  <option value="REWORK_REQUIRED">Rework Required</option>
                  <option value="REINSPECTION_REQUIRED">Reinspection Required</option>
                  <option value="APPROVED_FOR_SCRAP">Approved for Scrap</option>
                </select>
              </label>
            )}
            <label>
              <span className="font-medium text-ink">Quantity ({target.unit})</span>
              <input
                type="number"
                step="any"
                min="0"
                value={qty}
                onChange={(e) => setQty(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
            <label>
              <span className="font-medium text-ink">Inspection Remarks *</span>
              <input
                required
                value={remarks}
                onChange={(e) => setRemarks(e.target.value)}
                placeholder="Document inspection finding…"
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
          </div>
          <button
            type="button"
            disabled={remarks.trim().length < 3 || resolveMut.isPending}
            onClick={() => resolveMut.mutate(target)}
            className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
          >
            {resolveMut.isPending ? 'Saving…' : 'Confirm Disposition'}
          </button>
        </section>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading quarantine lots…</p>
        ) : q.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load quarantine lots.</p>
        ) : (q.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No quarantined returns found.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Quarantine ID</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Location</th>
                <th className="px-3 py-2.5">Remaining / Original</th>
                <th className="px-3 py-2.5">Approved / Rejected</th>
                {canFin && <th className="px-3 py-2.5">Cost Allocation</th>}
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Action</th>
              </tr>
            </thead>
            <tbody>
              {(q.data?.items ?? []).map((ql) => (
                <tr key={ql.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy">{ql.code}</td>
                  <td className="px-3 py-2.5 font-mono">
                    <Link to={`/inventory/items/${ql.material_item_id}`} className="text-accent hover:underline">
                      {ql.material_code}
                    </Link>
                  </td>
                  <td className="px-3 py-2.5 font-mono">{ql.storage_location_code}</td>
                  <td className="px-3 py-2.5 font-mono">
                    {formatNumber(ql.remaining_qty)} / {formatNumber(ql.original_qty)} {ql.unit}
                  </td>
                  <td className="px-3 py-2.5 font-mono">
                    {formatNumber(ql.approved_qty)} / {formatNumber(ql.rejected_qty)}
                  </td>
                  {canFin && <td className="px-3 py-2.5 font-mono">{formatINR(ql.allocated_cost_inr)}</td>}
                  <td className="px-3 py-2.5">
                    <StatusBadge
                      tone={
                        ql.status === 'APPROVED'
                          ? 'ok'
                          : ql.status === 'REJECTED'
                            ? 'err'
                            : 'warn'
                      }
                    >
                      {ql.status.replace(/_/g, ' ')}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2.5">
                    {canInspect && (ql.status === 'OPEN' || ql.status === 'PARTIALLY_RESOLVED') ? (
                      <button
                        type="button"
                        onClick={() => {
                          setTarget(ql);
                          setQty(ql.remaining_qty);
                          setDecision(canApprove ? 'APPROVE' : 'REJECT');
                          setRemarks('');
                        }}
                        className="font-semibold text-accent hover:underline"
                      >
                        Resolve
                      </button>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {q.data && q.data.total > 0 && (
          <PaginationBar
            page={page}
            pageSize={q.data.page_size}
            total={q.data.total}
            onPageChange={setPage}
            disabled={q.isFetching}
          />
        )}
      </div>
    </div>
  );
}
