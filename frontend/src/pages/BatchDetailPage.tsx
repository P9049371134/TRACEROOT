import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { fetchMaterialBatch } from '../api/inventory';
import { inspectBatch } from '../api/inventoryOps';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { factoryTodayDate } from '../utils/factoryDate';
import { formatINR, formatNumber } from '../utils/format';

export function BatchDetailPage() {
  const { batchId = '' } = useParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const canReadFinancial = hasPermission('financial.read');
  const canInspect = hasPermission('quality.inspect');
  const canApproveQC = hasPermission('quality.approve');
  const canRejectQC = hasPermission('quality.reject');

  const [showQc, setShowQc] = useState(false);
  const [decision, setDecision] = useState(canApproveQC ? 'PASS' : 'CONDITIONAL');
  const [remarks, setRemarks] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const query = useQuery({
    queryKey: ['inventory', orgId, 'batch', batchId],
    queryFn: () => fetchMaterialBatch(batchId),
    enabled: Boolean(batchId),
  });

  const qcMutation = useMutation({
    mutationFn: () =>
      inspectBatch(batchId, {
        inspection_type: 'VISUAL',
        decision,
        inspection_date: factoryTodayDate(auth?.active_organization?.timezone),
        remarks: remarks.trim() || undefined,
      }),
    onSuccess: async (res) => {
      setErr(null);
      setMsg(`Batch inspection ${res.code} recorded (${res.resulting_disposition}).`);
      setShowQc(false);
      setRemarks('');
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['quality-pending', orgId] }),
        qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
        qc.invalidateQueries({ queryKey: ['remnants', orgId] }),
        qc.invalidateQueries({ queryKey: ['eligible-cut-items', orgId] }),
        qc.invalidateQueries({ queryKey: ['inspections', orgId] }),
        qc.invalidateQueries({ queryKey: ['product-instance', orgId] }),
        qc.invalidateQueries({ queryKey: ['product-instances', orgId] }),
        qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
        qc.invalidateQueries({ queryKey: ['quarantine', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Batch inspection failed.'),
  });

  if (query.isLoading) return <p className="text-sm text-ink-muted">Loading batch…</p>;
  if (query.isError || !query.data) {
    return (
      <div className="rounded border border-status-err/40 bg-[#fde8e8] p-4 text-sm text-[#8f1d1d]">
        Batch not found.
      </div>
    );
  }
  const b = query.data;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-mono text-2xl font-bold text-navy">{b.code}</h1>
          <p className="text-sm text-ink-muted">Heat {b.heat_number} · {b.grade_name}</p>
        </div>
        {canInspect && (
          <button
            type="button"
            onClick={() => setShowQc((prev) => !prev)}
            className="rounded border border-[#10b981] bg-[#ecfdf5] px-3.5 py-2 text-xs font-semibold text-[#065f46] hover:bg-[#d1fae5]"
          >
            Record Batch QC Disposition
          </button>
        )}
      </div>

      {msg && <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2 text-sm text-[#065f46]">{msg}</div>}
      {err && <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}

      {showQc && (
        <section className="rounded-md border border-[#10b981] bg-[#f8fafc] p-4 space-y-3 text-xs">
          <p className="text-ink-muted">
            Batch-level holds, failures, or rejections immediately block every physical sheet in this batch from being reserved or issued.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <label>
              <span className="font-medium text-ink">Decision</span>
              <select value={decision} onChange={(e) => setDecision(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                {canApproveQC && <option value="PASS">PASS</option>}
                <option value="CONDITIONAL">CONDITIONAL</option>
                {canRejectQC && (
                  <>
                    <option value="ON_HOLD">ON HOLD</option>
                    <option value="FAIL">FAIL</option>
                    <option value="REJECT">REJECT</option>
                  </>
                )}
              </select>
            </label>
            <label>
              <span className="font-medium text-ink">Remarks</span>
              <input value={remarks} onChange={(e) => setRemarks(e.target.value)} placeholder="MTC review or batch hold reason…" className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
            </label>
          </div>
          <button
            type="button"
            disabled={qcMutation.isPending}
            onClick={() => qcMutation.mutate()}
            className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
          >
            {qcMutation.isPending ? 'Saving…' : 'Save Batch Disposition'}
          </button>
        </section>
      )}

      <section className="rounded-md border border-steel-line bg-white p-5">
        <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 text-sm">
          <div><dt className="text-xs text-ink-muted">Heat Number</dt><dd className="font-mono font-semibold">{b.heat_number}</dd></div>
          <div><dt className="text-xs text-ink-muted">Grade</dt><dd>{b.grade_name} ({b.grade_code})</dd></div>
          <div><dt className="text-xs text-ink-muted">Received Quantity</dt><dd className="font-mono">{formatNumber(b.original_quantity)} {b.unit}</dd></div>
          <div><dt className="text-xs text-ink-muted">Batch Quality</dt><dd><StatusBadge tone={b.quality_disposition === 'PASSED' ? 'ok' : b.quality_disposition === 'FAILED' || b.quality_disposition === 'REJECTED' ? 'err' : 'warn'}>{b.quality_disposition}</StatusBadge></dd></div>
          {b.supplier_name && <div><dt className="text-xs text-ink-muted">Supplier</dt><dd>{b.supplier_name}</dd></div>}
          {canReadFinancial && (
            <>
              <div><dt className="text-xs text-ink-muted">PO / Invoice</dt><dd className="font-mono">{[b.purchase_order_ref, b.invoice_ref].filter(Boolean).join(' / ') || '—'}</dd></div>
              <div><dt className="text-xs text-ink-muted">Total Batch Cost</dt><dd className="font-mono font-semibold">{formatINR(b.purchase_cost)}</dd></div>
            </>
          )}
        </dl>
      </section>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        <h2 className="border-b border-steel-line px-4 py-3 text-sm font-semibold text-navy">
          Physical Material Items ({b.items.length})
        </h2>
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
              <th className="px-4 py-2">Material ID</th>
              <th className="px-4 py-2">Shape</th>
              <th className="px-4 py-2">Avail / Total</th>
              <th className="px-4 py-2">Est. Weight</th>
              <th className="px-4 py-2">Location</th>
              {canReadFinancial && <th className="px-4 py-2">Allocated Cost</th>}
              <th className="px-4 py-2">Effective QC</th>
              <th className="px-4 py-2">Status</th>
            </tr>
          </thead>
          <tbody>
            {b.items.map((i) => (
              <tr key={i.id} className="border-b border-steel-bg">
                <td className="px-4 py-2 font-mono font-semibold"><Link to={`/inventory/items/${i.id}`} className="text-accent hover:underline">{i.code}</Link></td>
                <td className="px-4 py-2">{i.shape_type.replace('_', ' ')}</td>
                <td className="px-4 py-2 font-mono">{formatNumber(i.available_qty)} / {formatNumber(i.original_qty)} {i.unit}</td>
                <td className="px-4 py-2 font-mono">{i.calculated_weight_kg ? `${formatNumber(i.calculated_weight_kg)} kg` : '—'}</td>
                <td className="px-4 py-2 font-mono">{i.storage_location_code ?? '—'}</td>
                {canReadFinancial && <td className="px-4 py-2 font-mono">{formatINR(i.total_cost)}</td>}
                <td className="px-4 py-2"><StatusBadge tone={i.quality_disposition === 'PASSED' ? 'ok' : i.quality_disposition === 'FAILED' || i.quality_disposition === 'REJECTED' ? 'err' : 'warn'}>{i.quality_disposition}</StatusBadge></td>
                <td className="px-4 py-2"><StatusBadge tone="neutral">{i.status}</StatusBadge></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <Link to="/inventory" className="inline-block text-sm text-accent hover:underline">← Back to Inventory</Link>
    </div>
  );
}
