import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Plus } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  approveAssemblyWorkOrder,
  createAssemblyWorkOrder,
  fetchAssemblyWorkOrders,
  fetchBoms,
  fetchProducts,
} from '../api/assembly';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';

function woTone(status: string): BadgeTone {
  if (status === 'COMPLETED') return 'ok';
  if (status === 'CANCELLED') return 'err';
  if (status === 'IN_PROGRESS' || status === 'APPROVED') return 'warn';
  return 'neutral';
}

export function AssemblyWorkOrdersPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const canManage = hasPermission('assemblies.manage');
  const canApprove = hasPermission('assemblies.approve');

  const [showCreate, setShowCreate] = useState(false);
  const [productId, setProductId] = useState('');
  const [bomId, setBomId] = useState('');
  const [targetQty, setTargetQty] = useState(1);
  const [prodRef, setProdRef] = useState('');
  const [sampleFilter, setSampleFilter] = useState<'all' | 'sample' | 'operational'>('all');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const wosQ = useQuery({
    queryKey: ['assembly-wos', orgId, sampleFilter],
    queryFn: () => fetchAssemblyWorkOrders({ sampleFilter }),
  });
  const prodsQ = useQuery({
    queryKey: ['products', orgId, 'wo-pick'],
    queryFn: () => fetchProducts(),
    enabled: showCreate,
  });
  const bomsQ = useQuery({
    queryKey: ['boms', orgId, productId, 'wo-pick'],
    queryFn: () => fetchBoms({ productId }),
    enabled: showCreate && Boolean(productId),
  });

  const approvedBoms = (bomsQ.data ?? []).filter((b) => b.status === 'APPROVED');

  const createMut = useMutation({
    mutationFn: () =>
      createAssemblyWorkOrder({
        product_id: productId,
        bom_revision_id: bomId,
        target_quantity: targetQty,
        production_ref: prodRef.trim() || undefined,
      }),
    onSuccess: async (wo) => {
      setMsg(`Created assembly work order ${wo.code} with ${wo.instances.length} planned serial unit(s).`);
      setErr(null);
      setShowCreate(false);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['assembly-wos', orgId] }),
        qc.invalidateQueries({ queryKey: ['product-instances', orgId] }),
        qc.invalidateQueries({ queryKey: ['products', orgId] }),
        qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
        qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Failed to create work order.'),
  });

  const approveMut = useMutation({
    mutationFn: (id: string) => approveAssemblyWorkOrder(id),
    onSuccess: async (wo) => {
      setErr(null);
      setMsg(`Approved work order ${wo.code}.`);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['assembly-wos', orgId] }),
        qc.invalidateQueries({ queryKey: ['product-instances', orgId] }),
        qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
      ]);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Approval failed.'),
  });

  const wos = wosQ.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-navy">Assembly Work Orders</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Plan multi-unit assemblies from approved BOM revisions. Planning does not consume stock.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <select
            value={sampleFilter}
            onChange={(e) => setSampleFilter(e.target.value as 'all' | 'sample' | 'operational')}
            className="rounded border border-steel-strong px-2 py-1.5"
          >
            <option value="all">All records</option>
            <option value="operational">Operational only</option>
            <option value="sample">Sample records</option>
          </select>
          {canManage && (
            <button
              type="button"
              onClick={() => setShowCreate((s) => !s)}
              className="inline-flex items-center gap-1 rounded bg-navy px-3 py-1.5 font-semibold text-white hover:bg-navy-hover"
            >
              <Plus className="h-3.5 w-3.5" /> New Work Order
            </button>
          )}
        </div>
      </div>

      {msg && <div className="rounded border border-emerald-300 bg-emerald-50 p-2 text-xs text-emerald-900">{msg}</div>}
      {wosQ.isError && <div className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900" role="alert">Unable to load assembly work orders.</div>}
      {(prodsQ.isError || bomsQ.isError) && showCreate && <div className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900" role="alert">Unable to load products or approved BOMs.</div>}
      {err && <div className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900" role="alert">{err}</div>}

      {showCreate && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMut.mutate();
          }}
          className="grid gap-3 rounded border border-steel-line bg-white p-4 text-xs md:grid-cols-4"
        >
          <label>
            <span className="font-semibold text-navy">Product *</span>
            <select
              required
              value={productId}
              onChange={(e) => {
                setProductId(e.target.value);
                setBomId('');
              }}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            >
              <option value="">Select product…</option>
              {(prodsQ.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.code} — {p.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="font-semibold text-navy">Approved BOM *</span>
            <select
              required
              value={bomId}
              onChange={(e) => setBomId(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            >
              <option value="">Select approved BOM…</option>
              {approvedBoms.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.code} ({b.revision_label})
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="font-semibold text-navy">Target Quantity *</span>
            <input
              type="number"
              min={1}
              max={100}
              value={targetQty}
              onChange={(e) => setTargetQty(Number(e.target.value))}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5 font-mono"
            />
          </label>
          <label>
            <span className="font-semibold text-navy">Production Ref</span>
            <input
              value={prodRef}
              onChange={(e) => setProdRef(e.target.value)}
              placeholder="WO-2026-..."
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <div className="md:col-span-4">
            <button
              type="submit"
              disabled={!bomId || createMut.isPending}
              className="rounded bg-accent px-4 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
            >
              Create Work Order
            </button>
          </div>
        </form>
      )}

      <div className="space-y-3">
        {wos.length === 0 ? (
          <div className="rounded border border-steel-line bg-white p-6 text-center text-xs text-ink-muted">
            {wosQ.isLoading ? 'Loading assembly work orders…' : 'No assembly work orders found.'}
          </div>
        ) : (
          wos.map((wo) => (
            <section key={wo.id} className="rounded border border-steel-line bg-white p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono text-sm font-bold text-navy">{wo.code}</span>
                  <span className="ml-2 font-semibold">{wo.product_code} — {wo.product_name}</span>
                  <span className="ml-2 text-ink-muted">({wo.bom_code} · {wo.bom_revision_label})</span>
                  {wo.is_demo && (
                    <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[9px] font-bold text-amber-800">
                      SAMPLE
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-ink-muted">
                    {wo.completed_quantity}/{wo.target_quantity} completed
                  </span>
                  <StatusBadge tone={woTone(wo.status)}>{wo.status}</StatusBadge>
                  {canApprove && (wo.status === 'DRAFT' || wo.status === 'PLANNED') && (
                    <button
                      type="button"
                      disabled={approveMut.isPending}
                      onClick={() => approveMut.mutate(wo.id)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-700 px-2.5 py-1 font-semibold text-white disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3 w-3" /> Approve
                    </button>
                  )}
                </div>
              </div>
              <div className="mt-2 flex flex-wrap gap-2">
                {wo.instances.map((inst) => (
                  <Link
                    key={inst.id}
                    to={`/manufacturing/assembly/${inst.id}`}
                    className="rounded border border-steel-strong bg-steel/20 px-2.5 py-1.5 hover:border-accent hover:bg-accent/5"
                  >
                    <div className="font-mono font-bold text-navy">{inst.serial_number}</div>
                    <div className="text-[10px] text-ink-muted">
                      {inst.status} · {inst.active_component_count}/{inst.required_bom_line_count} parts
                    </div>
                  </Link>
                ))}
              </div>
            </section>
          ))
        )}
      </div>
    </div>
  );
}
