import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { makeIdempotencyKey } from '../api/inventoryOps';
import { fetchRejectedMaterial, scrapFromRejected } from '../api/quality';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { RejectedMaterialDTO } from '../types/quality';
import { formatINR, formatNumber } from '../utils/format';

export function RejectedMaterialPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const canScrap = hasPermission('inventory.scrap');
  const canFin = hasPermission('financial.read');

  const [target, setTarget] = useState<RejectedMaterialDTO | null>(null);
  const [qty, setQty] = useState('');
  const [remarks, setRemarks] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['quality-rejected', orgId],
    queryFn: fetchRejectedMaterial,
  });

  const scrapMut = useMutation({
    mutationFn: (row: RejectedMaterialDTO) =>
      scrapFromRejected({
        material_item_id: row.material_item_id,
        source_location_id: row.storage_location_id ?? undefined,
        quantity: qty.trim() || row.rejected_qty,
        remarks: remarks.trim(),
        expected_version: row.version,
        idempotency_key: makeIdempotencyKey('scrrej'),
      }),
    onSuccess: async (res) => {
      setErr(null);
      setMsg(`Authorized scrap disposal ${res.code} recorded.`);
      setTarget(null);
      setRemarks('');
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['quality-rejected', orgId] }),
        qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
        qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
        qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
        qc.invalidateQueries({ queryKey: ['quarantine', orgId] }),
        qc.invalidateQueries({ queryKey: ['tx-scrap', orgId] }),
        qc.invalidateQueries({ queryKey: ['tx-ledger', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Scrap disposal failed.'),
  });

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-navy">Rejected Material</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Quality-rejected material remains physically traceable here until authorized disposal (such as return to supplier or explicit scrap) is confirmed.
        </p>
      </div>

      {msg && <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2 text-sm text-[#065f46]">{msg}</div>}
      {err && <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}

      {target && (
        <section className="space-y-3 rounded-md border border-status-err/50 bg-[#fff5f5] p-4 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-[#8f1d1d]">
              Confirm Scrap Disposal: {target.material_code} (Rejected balance: {formatNumber(target.rejected_qty)} {target.unit})
            </h2>
            <button type="button" onClick={() => setTarget(null)} className="text-ink-muted hover:underline">
              Cancel
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <label>
              <span className="font-semibold text-ink">Quantity to Scrap ({target.unit})</span>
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
              <span className="font-semibold text-ink">Authorization Remarks *</span>
              <input
                required
                value={remarks}
                onChange={(e) => setRemarks(e.target.value)}
                placeholder="Reason for physical disposal…"
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm"
              />
            </label>
          </div>
          <button
            type="button"
            disabled={remarks.trim().length < 3 || scrapMut.isPending}
            onClick={() => scrapMut.mutate(target)}
            className="rounded bg-[#8f1d1d] px-4 py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-50"
          >
            {scrapMut.isPending ? 'Processing…' : 'Confirm Physical Scrap'}
          </button>
        </section>
      )}

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading rejected stock…</p>
        ) : q.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load rejected material.</p>
        ) : (q.data ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No rejected material currently on hand.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Batch / Heat</th>
                <th className="px-3 py-2.5">Grade</th>
                <th className="px-3 py-2.5">Rejected Qty</th>
                <th className="px-3 py-2.5">Disposition</th>
                <th className="px-3 py-2.5">Location</th>
                {canFin && <th className="px-3 py-2.5">Value</th>}
                <th className="px-3 py-2.5">Action</th>
              </tr>
            </thead>
            <tbody>
              {(q.data ?? []).map((row) => (
                <tr key={row.material_item_id} className="border-b border-steel-bg">
                  <td className="px-3 py-2.5 font-mono font-semibold">
                    <Link to={`/inventory/items/${row.material_item_id}`} className="text-accent hover:underline">
                      {row.material_code}
                    </Link>
                  </td>
                  <td className="px-3 py-2.5 font-mono">
                    {row.batch_code} {row.heat_number ? `· ${row.heat_number}` : ''}
                  </td>
                  <td className="px-3 py-2.5">{row.grade_name}</td>
                  <td className="px-3 py-2.5 font-mono font-semibold text-[#8f1d1d]">
                    {formatNumber(row.rejected_qty)} {row.unit}
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge tone="err">
                      {(row.latest_disposition_action ?? row.quality_disposition).replace(/_/g, ' ')}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2.5 font-mono">{row.storage_location_code ?? '—'}</td>
                  {canFin && <td className="px-3 py-2.5 font-mono">{formatINR(row.allocated_cost_inr)}</td>}
                  <td className="px-3 py-2.5">
                    {canScrap && Number(row.rejected_qty) > 0 ? (
                      <button
                        type="button"
                        onClick={() => {
                          setTarget(row);
                          setQty(row.rejected_qty);
                          setRemarks('');
                        }}
                        className="font-semibold text-[#8f1d1d] hover:underline"
                      >
                        Scrap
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
      </div>
    </div>
  );
}
