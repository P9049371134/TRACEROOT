import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { fetchInventoryItems } from '../api/inventory';
import { closeNcr, createNcr, fetchNcrs, updateNcr } from '../api/quality';
import { PaginationBar } from '../components/PaginationBar';
import { ReasonPromptModal } from '../components/ReasonPromptModal';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { NcrDTO } from '../types/quality';

const NEXT_NCR_STATUS: Record<string, { status: string; label: string }> = {
  OPEN: { status: 'UNDER_REVIEW', label: 'Start Review' },
  UNDER_REVIEW: { status: 'CORRECTIVE_ACTION', label: 'Corrective Action' },
  CORRECTIVE_ACTION: { status: 'AWAITING_REINSPECTION', label: 'Await Reinspection' },
  AWAITING_REINSPECTION: { status: 'RESOLVED', label: 'Mark Resolved' },
};

export function NcrPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const canCreate = hasPermission('ncr.create');
  const canManage = hasPermission('ncr.manage');
  const canClose = hasPermission('ncr.close');

  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);
  const [showCreate, setShowCreate] = useState(false);
  const [itemSearch, setItemSearch] = useState('');
  const [itemPage, setItemPage] = useState(1);
  const [materialItemId, setMaterialItemId] = useState('');
  const [category, setCategory] = useState('SURFACE_DEFECT');
  const [severity, setSeverity] = useState('MEDIUM');
  const [description, setDescription] = useState('');
  const [blocksProd, setBlocksProd] = useState(true);
  const [closingNcr, setClosingNcr] = useState<NcrDTO | null>(null);
  const [closeErr, setCloseErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['ncrs', orgId, statusFilter, page],
    queryFn: () => fetchNcrs({ status: statusFilter || undefined, page }),
  });
  const invQ = useQuery({
    queryKey: ['inventory', orgId, 'ncr-picker', itemSearch, itemPage],
    queryFn: () => fetchInventoryItems({ search: itemSearch || undefined, page: itemPage }),
    enabled: showCreate,
  });

  const invalidateAll = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['ncrs', orgId] }),
      qc.invalidateQueries({ queryKey: ['item-ncrs', orgId] }),
      qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
      qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
      qc.invalidateQueries({ queryKey: ['product-instance', orgId] }),
      qc.invalidateQueries({ queryKey: ['product-instances', orgId] }),
    ]);
  };

  const createMut = useMutation({
    mutationFn: () =>
      createNcr({
        material_item_id: materialItemId || undefined,
        problem_category: category.trim(),
        severity,
        description: description.trim(),
        blocks_production: blocksProd,
      }),
    onSuccess: async (res) => {
      setErr(null);
      setMsg(`NCR ${res.code} created${res.blocks_production ? ' (production blocked).' : '.'}`);
      setShowCreate(false);
      setMaterialItemId('');
      setDescription('');
      await invalidateAll();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to create NCR.'),
  });

  const advanceMut = useMutation({
    mutationFn: (p: { ncr: NcrDTO; status: string }) =>
      updateNcr(p.ncr.id, { version: p.ncr.version, status: p.status }),
    onSuccess: async (res) => {
      setErr(null);
      setMsg(`NCR ${res.code} moved to ${res.status.replace(/_/g, ' ')}.`);
      await invalidateAll();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to update NCR.'),
  });

  const closeMut = useMutation({
    mutationFn: ({ ncr, resolution }: { ncr: NcrDTO; resolution: string }) =>
      closeNcr(ncr.id, { version: ncr.version, resolution }),
    onSuccess: async (res) => {
      setClosingNcr(null);
      setCloseErr(null);
      setErr(null);
      setMsg(`NCR ${res.code} closed.`);
      await invalidateAll();
    },
    onError: (e) => {
      const m = e instanceof Error ? e.message : 'Closure failed.';
      setCloseErr(m);
      setErr(m);
    },
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy">Non-Conformance Reports (NCR)</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Track quality defects, corrective actions, production holds, and explicit closure approvals.
          </p>
        </div>
        {canCreate && (
          <button
            type="button"
            onClick={() => setShowCreate((s) => !s)}
            className="rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            {showCreate ? 'Cancel' : '+ Create NCR'}
          </button>
        )}
      </div>

      {msg && <div className="rounded border border-[#10b981]/40 bg-[#ecfdf5] px-4 py-2 text-sm text-[#065f46]">{msg}</div>}
      {err && <div className="rounded border border-status-err/40 bg-[#fde8e8] px-4 py-2 text-sm text-[#8f1d1d]">{err}</div>}

      {showCreate && (
        <section className="space-y-3 rounded-md border border-navy/30 bg-white p-4 text-xs">
          <h2 className="text-sm font-bold text-navy">New Non-Conformance Report</h2>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="search"
              placeholder="Search material item code, heat, or grade…"
              value={itemSearch}
              onChange={(e) => {
                setItemSearch(e.target.value);
                setItemPage(1);
              }}
              className="flex-1 min-w-[220px] rounded border border-steel-strong px-2.5 py-1.5 text-sm"
            />
            <button
              type="button"
              disabled={itemPage <= 1}
              onClick={() => setItemPage((p) => p - 1)}
              className="rounded border border-steel-strong px-2 py-1 disabled:opacity-40"
            >
              Prev
            </button>
            <span className="text-ink-muted">
              {invQ.isError
                ? 'Failed to load stock'
                : invQ.data
                  ? `Pg ${itemPage} · ${invQ.data.total} items`
                  : 'Loading…'}
            </span>
            <button
              type="button"
              disabled={!invQ.data || itemPage * invQ.data.page_size >= invQ.data.total}
              onClick={() => setItemPage((p) => p + 1)}
              className="rounded border border-steel-strong px-2 py-1 disabled:opacity-40"
            >
              Next
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label>
              <span className="font-semibold text-ink">Material Item</span>
              <select value={materialItemId} onChange={(e) => setMaterialItemId(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                <option value="">Optional…</option>
                {(invQ.data?.items ?? []).map((i) => (
                  <option key={i.id} value={i.id}>{i.code} — {i.grade_name}</option>
                ))}
              </select>
            </label>
            <label>
              <span className="font-semibold text-ink">Problem Category *</span>
              <input value={category} onChange={(e) => setCategory(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
            </label>
            <label>
              <span className="font-semibold text-ink">Severity</span>
              <select value={severity} onChange={(e) => setSeverity(e.target.value)} className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5 text-sm">
                <option value="LOW">Low</option>
                <option value="MEDIUM">Medium</option>
                <option value="HIGH">High</option>
                <option value="CRITICAL">Critical</option>
              </select>
            </label>
          </div>
          <label className="block">
            <span className="font-semibold text-ink">Description *</span>
            <textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5 text-sm" />
          </label>
          <label className="inline-flex items-center gap-2 font-medium text-[#8f1d1d]">
            <input type="checkbox" checked={blocksProd} onChange={(e) => setBlocksProd(e.target.checked)} />
            Block material reservation &amp; issue until NCR is resolved/closed
          </label>
          <div>
            <button
              type="button"
              disabled={description.trim().length < 5 || createMut.isPending}
              onClick={() => createMut.mutate()}
              className="rounded bg-navy px-4 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {createMut.isPending ? 'Saving…' : 'Create NCR'}
            </button>
          </div>
        </section>
      )}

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
          <option value="UNDER_REVIEW">Under Review</option>
          <option value="CORRECTIVE_ACTION">Corrective Action</option>
          <option value="AWAITING_REINSPECTION">Awaiting Reinspection</option>
          <option value="RESOLVED">Resolved</option>
          <option value="CLOSED">Closed</option>
        </select>
      </div>

      <div className="overflow-x-auto rounded-md border border-steel-line bg-white">
        {q.isLoading ? (
          <p className="p-4 text-sm text-ink-muted">Loading NCRs…</p>
        ) : q.isError ? (
          <p role="alert" className="p-4 text-sm text-status-err">Unable to load non-conformance reports.</p>
        ) : (q.data?.items ?? []).length === 0 ? (
          <p className="p-6 text-sm text-ink-muted">No non-conformance reports recorded.</p>
        ) : (
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-steel-line bg-steel uppercase text-[#3a4558]">
                <th className="px-3 py-2.5">NCR</th>
                <th className="px-3 py-2.5">Material</th>
                <th className="px-3 py-2.5">Category</th>
                <th className="px-3 py-2.5">Severity</th>
                <th className="px-3 py-2.5">Hold</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Actions</th>
              </tr>
            </thead>
            <tbody>
              {(q.data?.items ?? []).map((n) => (
                <tr key={n.id} className="border-b border-steel-bg">
                  <td className="px-3 py-2.5 font-mono font-semibold text-navy">{n.code}</td>
                  <td className="px-3 py-2.5 font-mono">
                    {n.material_item_id ? (
                      <Link to={`/inventory/items/${n.material_item_id}`} className="text-accent hover:underline">
                        {n.material_code}
                      </Link>
                    ) : n.batch_code ?? '—'}
                  </td>
                  <td className="px-3 py-2.5">{n.problem_category}</td>
                  <td className="px-3 py-2.5">
                    <StatusBadge tone={n.severity === 'CRITICAL' || n.severity === 'HIGH' ? 'err' : 'warn'}>
                      {n.severity}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2.5">
                    {n.blocks_production && !['RESOLVED', 'CLOSED'].includes(n.status) ? (
                      <span className="font-semibold text-[#8f1d1d]">BLOCKED</span>
                    ) : (
                      <span className="text-ink-muted">—</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5">
                    <StatusBadge tone={n.status === 'CLOSED' || n.status === 'RESOLVED' ? 'ok' : 'warn'}>
                      {n.status.replace(/_/g, ' ')}
                    </StatusBadge>
                  </td>
                  <td className="px-3 py-2.5 space-x-2 whitespace-nowrap">
                    {canManage && (() => {
                      const nextStep = NEXT_NCR_STATUS[n.status];
                      return nextStep ? (
                        <button
                          type="button"
                          disabled={advanceMut.isPending || closeMut.isPending}
                          onClick={() => advanceMut.mutate({ ncr: n, status: nextStep.status })}
                          className="font-semibold text-accent hover:underline disabled:opacity-40"
                        >
                          {nextStep.label}
                        </button>
                      ) : null;
                    })()}
                    {canClose && n.status !== 'CLOSED' && (
                      <button
                        type="button"
                        disabled={advanceMut.isPending || closeMut.isPending}
                        onClick={() => {
                          setCloseErr(null);
                          setClosingNcr(n);
                        }}
                        className="font-semibold text-[#065f46] hover:underline disabled:opacity-40"
                      >
                        Close
                      </button>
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

      {closingNcr && (
        <ReasonPromptModal
          title={`Close ${closingNcr.code}`}
          description="Record the final corrective action / closure resolution for audit history."
          label="Closure Resolution *"
          placeholder="Describe root cause resolution and verification…"
          confirmLabel="Close NCR"
          minLength={5}
          submitting={closeMut.isPending}
          error={closeErr}
          onClose={() => {
            setClosingNcr(null);
            setCloseErr(null);
          }}
          onConfirm={(resolution) => closeMut.mutate({ ncr: closingNcr, resolution })}
        />
      )}
    </div>
  );
}
