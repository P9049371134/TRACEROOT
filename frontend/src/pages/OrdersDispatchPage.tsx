import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Calendar, CheckCircle2, ClipboardList, FileText, PackageCheck, Plus, QrCode, Truck } from 'lucide-react';
import { useState } from 'react';
import {
  confirmDelivery,
  createDispatch,
  createEnquiry,
  createJobCard,
  createProductionOrder,
  deliveryChallanPdfUrl,
  fetchDispatches,
  fetchEligibleDispatchProducts,
  fetchEnquiries,
  fetchJobCards,
  fetchMachines,
  fetchProductionOrders,
  fetchSalesOrders,
  rescheduleJobCard,
} from '../api/commercial';
import { fetchParties } from '../api/inventory';
import { GanttScheduleTimeline } from '../components/GanttScheduleTimeline';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR } from '../utils/format';

type Tab = 'enquiries' | 'sales_orders' | 'production_orders' | 'schedule' | 'dispatches';

export function OrdersDispatchPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>('sales_orders');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Enquiry quick create
  const [enqCust, setEnqCust] = useState('');
  const [enqTitle, setEnqTitle] = useState('');
  const [enqSpec, setEnqSpec] = useState('');

  // PO quick create
  const [poTitle, setPoTitle] = useState('');
  const [poSoId, setPoSoId] = useState('');

  // Job schedule quick create
  const [jcOp, setJcOp] = useState('');
  const [jcMachine, setJcMachine] = useState('');
  const [jcStart, setJcStart] = useState('');
  const [jcEnd, setJcEnd] = useState('');

  // Create Dispatch drawer state
  const [showCreateDispatch, setShowCreateDispatch] = useState(false);
  const [dspSoId, setDspSoId] = useState('');
  const [dspLineIdx, setDspLineIdx] = useState<number>(0);
  const [dspSelectedIds, setDspSelectedIds] = useState<string[]>([]);
  const [dspQrInput, setDspQrInput] = useState('');
  const [dspVehicle, setDspVehicle] = useState('');
  const [dspTransporter, setDspTransporter] = useState('');
  const [dspChallanRef, setDspChallanRef] = useState('');

  const custQ = useQuery({ queryKey: ['cust-ops', orgId], queryFn: () => fetchParties('customers', { page: 1 }), enabled: tab === 'enquiries' });
  const enqQ = useQuery({ queryKey: ['ops-enquiries', orgId], queryFn: fetchEnquiries, enabled: tab === 'enquiries' });
  const soQ = useQuery({ queryKey: ['ops-so', orgId], queryFn: fetchSalesOrders, enabled: tab === 'sales_orders' || tab === 'production_orders' || tab === 'dispatches' });
  const poQ = useQuery({ queryKey: ['ops-po', orgId], queryFn: fetchProductionOrders, enabled: tab === 'production_orders' });
  const jcQ = useQuery({ queryKey: ['job-cards', orgId], queryFn: fetchJobCards, enabled: tab === 'schedule' });
  const mchQ = useQuery({ queryKey: ['machines', orgId], queryFn: fetchMachines, enabled: tab === 'schedule' });
  const dspQ = useQuery({ queryKey: ['ops-dispatches', orgId], queryFn: fetchDispatches, enabled: tab === 'dispatches' });
  const eligQ = useQuery({
    queryKey: ['ops-eligible-dsp', orgId, dspSoId],
    queryFn: () => fetchEligibleDispatchProducts(dspSoId),
    enabled: tab === 'dispatches' && showCreateDispatch && Boolean(dspSoId),
  });

  const selectedSO = (soQ.data ?? []).find((s) => String(s.id) === dspSoId) ?? null;
  const soLines = (selectedSO?.lines as Array<Record<string, unknown>> | undefined) ?? [];
  const selectedLine = soLines[dspLineIdx] ?? null;

  const createDspMut = useMutation({
    mutationFn: () =>
      createDispatch({
        sales_order_id: dspSoId,
        sales_order_line_index: dspLineIdx,
        product_instance_ids: dspSelectedIds,
        vehicle_number: dspVehicle.trim() || undefined,
        transporter_name: dspTransporter.trim() || undefined,
        delivery_challan_ref: dspChallanRef.trim() || undefined,
      }),
    onSuccess: (r) => {
      setMsg(`Created dispatch ${r.code} (DC: ${r.delivery_challan_ref}) for ${r.dispatched_count} unit(s).`);
      setErr(null);
      setDspSelectedIds([]);
      setDspQrInput('');
      setDspVehicle('');
      setDspTransporter('');
      setDspChallanRef('');
      setShowCreateDispatch(false);
      void qc.invalidateQueries({ queryKey: ['ops-dispatches'] });
      void qc.invalidateQueries({ queryKey: ['ops-so'] });
      void qc.invalidateQueries({ queryKey: ['ops-eligible-dsp'] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const handleQrAdd = () => {
    const token = dspQrInput.trim().toLowerCase();
    if (!token) return;
    const match = (eligQ.data ?? []).find(
      (p) => p.serial_number.toLowerCase() === token || p.id.toLowerCase() === token,
    );
    if (!match) {
      setErr(`No eligible READY_FOR_DISPATCH product matched scan "${dspQrInput.trim()}" for this order.`);
      return;
    }
    setDspSelectedIds((prev) => (prev.includes(match.id) ? prev : [...prev, match.id]));
    setDspQrInput('');
    setErr(null);
  };

  const enqMut = useMutation({
    mutationFn: () => createEnquiry({ customer_id: enqCust, title: enqTitle.trim(), material_spec: enqSpec || null }),
    onSuccess: (r) => { setMsg(`Created enquiry ${String(r.code ?? '')}.`); setEnqTitle(''); setErr(null); void qc.invalidateQueries({ queryKey: ['ops-enquiries'] }); },
    onError: (e: Error) => setErr(e.message),
  });

  const poMut = useMutation({
    mutationFn: () => createProductionOrder({ title: poTitle.trim(), sales_order_id: poSoId || null }),
    onSuccess: (r) => { setMsg(`Created production order ${String(r.code ?? '')}.`); setPoTitle(''); setErr(null); void qc.invalidateQueries({ queryKey: ['ops-po'] }); },
    onError: (e: Error) => setErr(e.message),
  });

  const jcMut = useMutation({
    mutationFn: () =>
      createJobCard({
        operation_name: jcOp.trim(),
        machine_profile_id: jcMachine || null,
        scheduled_start: jcStart ? new Date(jcStart).toISOString() : null,
        scheduled_end: jcEnd ? new Date(jcEnd).toISOString() : null,
      }),
    onSuccess: (r) => { setMsg(`Scheduled job card ${String(r.code ?? '')}.`); setJcOp(''); setErr(null); void qc.invalidateQueries({ queryKey: ['job-cards'] }); },
    onError: (e: Error) => setErr(e.message),
  });

  const delivMut = useMutation({
    mutationFn: (id: string) => confirmDelivery(id),
    onSuccess: (r) => { setMsg(`Marked ${String(r.code ?? '')} DELIVERED.`); setErr(null); void qc.invalidateQueries({ queryKey: ['ops-dispatches'] }); },
    onError: (e: Error) => setErr(e.message),
  });

  const tabs: Array<{ id: Tab; label: string; icon: typeof ClipboardList }> = [
    { id: 'enquiries', label: 'Enquiries', icon: ClipboardList },
    { id: 'sales_orders', label: 'Sales Orders', icon: PackageCheck },
    { id: 'production_orders', label: 'Production Orders', icon: Plus },
    { id: 'schedule', label: 'Schedule / Gantt', icon: Calendar },
    { id: 'dispatches', label: 'Dispatches', icon: Truck },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold text-navy dark:text-white">Orders, Scheduling &amp; Dispatch</h1>
        <p className="mt-0.5 text-sm text-ink-muted">
          Track enquiries through sales orders, MRP production orders, conflict-checked machine schedules, and QC-gated dispatches.
        </p>
      </div>
      {msg && <div className="rounded border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{msg}</div>}
      {err && <div role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900">{err}</div>}

      <div className="flex flex-wrap gap-1.5 border-b border-steel-line pb-2 text-xs">
        {tabs.map((t) => {
          const Icon = t.icon;
          return (
            <button key={t.id} type="button" onClick={() => setTab(t.id)} className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 font-semibold ${tab === t.id ? 'bg-navy text-white' : 'bg-white text-ink-muted border border-steel-line hover:text-navy'}`}>
              <Icon className="h-3.5 w-3.5" /> {t.label}
            </button>
          );
        })}
      </div>

      {tab === 'enquiries' && (
        <div className="space-y-3 text-xs">
          {hasPermission('customers.manage') && (
            <div className="grid gap-2 rounded border border-steel-line bg-white p-3 sm:grid-cols-4">
              <select value={enqCust} onChange={(e) => setEnqCust(e.target.value)} className="rounded border px-2 py-1.5"><option value="">Customer…</option>{(custQ.data?.items ?? []).map((c) => <option key={c.id} value={c.id}>{c.company_name}</option>)}</select>
              <input placeholder="Requirement title *" value={enqTitle} onChange={(e) => setEnqTitle(e.target.value)} className="rounded border px-2 py-1.5" />
              <input placeholder="Material spec" value={enqSpec} onChange={(e) => setEnqSpec(e.target.value)} className="rounded border px-2 py-1.5" />
              <button type="button" disabled={!enqCust || !enqTitle.trim()} onClick={() => enqMut.mutate()} className="rounded bg-[#10b981] px-3 py-1.5 font-semibold text-white disabled:opacity-50">+ Create Enquiry</button>
            </div>
          )}
          <div className="overflow-x-auto rounded border border-steel-line bg-white">
            <table className="w-full text-left"><thead className="bg-steel uppercase text-[#3a4558]"><tr><th className="px-3 py-2">Code</th><th className="px-3 py-2">Title</th><th className="px-3 py-2">Material Spec</th><th className="px-3 py-2">Status</th></tr></thead>
              <tbody>{(enqQ.data ?? []).map((e) => <tr key={String(e.id)} className="border-t border-steel-bg"><td className="px-3 py-2 font-mono font-semibold">{String(e.code)}</td><td className="px-3 py-2">{String(e.title)}</td><td className="px-3 py-2">{String(e.material_spec ?? '—')}</td><td className="px-3 py-2"><StatusBadge tone="neutral">{String(e.status)}</StatusBadge></td></tr>)}</tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'sales_orders' && (
        <div className="overflow-x-auto rounded border border-steel-line bg-white text-xs">
          <table className="w-full text-left"><thead className="bg-steel uppercase text-[#3a4558]"><tr><th className="px-3 py-2">Order</th><th className="px-3 py-2">Customer</th><th className="px-3 py-2">Priority</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Total</th></tr></thead>
            <tbody>{(soQ.data ?? []).length === 0 ? <tr><td colSpan={5} className="px-3 py-8 text-center text-ink-muted">No sales orders yet. Accept a quotation and convert it to create a Sales Order.</td></tr> : (soQ.data ?? []).map((s) => <tr key={String(s.id)} className="border-t border-steel-bg"><td className="px-3 py-2 font-mono font-semibold text-navy">{String(s.code)}</td><td className="px-3 py-2">{String(s.customer_name ?? '—')}</td><td className="px-3 py-2"><StatusBadge tone="neutral">{String(s.priority)}</StatusBadge></td><td className="px-3 py-2"><StatusBadge tone="ok">{String(s.status)}</StatusBadge></td><td className="px-3 py-2 font-mono">{formatINR(String(s.total_amount_inr ?? '0'))}</td></tr>)}</tbody>
          </table>
        </div>
      )}

      {tab === 'production_orders' && (
        <div className="space-y-3 text-xs">
          {hasPermission('cutting.create') && (
            <div className="grid gap-2 rounded border border-steel-line bg-white p-3 sm:grid-cols-3">
              <input placeholder="Production order title *" value={poTitle} onChange={(e) => setPoTitle(e.target.value)} className="rounded border px-2 py-1.5" />
              <select value={poSoId} onChange={(e) => setPoSoId(e.target.value)} className="rounded border px-2 py-1.5"><option value="">Link Sales Order (optional)</option>{(soQ.data ?? []).map((s) => <option key={String(s.id)} value={String(s.id)}>{String(s.code)} — {String(s.customer_name ?? '')}</option>)}</select>
              <button type="button" disabled={!poTitle.trim()} onClick={() => poMut.mutate()} className="rounded bg-[#10b981] px-3 py-1.5 font-semibold text-white disabled:opacity-50">+ Create PO</button>
            </div>
          )}
          <div className="overflow-x-auto rounded border border-steel-line bg-white">
            <table className="w-full text-left"><thead className="bg-steel uppercase text-[#3a4558]"><tr><th className="px-3 py-2">PO</th><th className="px-3 py-2">Title</th><th className="px-3 py-2">Priority</th><th className="px-3 py-2">Status</th></tr></thead>
              <tbody>{(poQ.data ?? []).map((p) => <tr key={String(p.id)} className="border-t border-steel-bg"><td className="px-3 py-2 font-mono font-semibold">{String(p.code)}</td><td className="px-3 py-2">{String(p.title)}</td><td className="px-3 py-2">{String(p.priority)}</td><td className="px-3 py-2"><StatusBadge tone="neutral">{String(p.status)}</StatusBadge></td></tr>)}</tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'schedule' && (
        <div className="space-y-3 text-xs">
          {hasPermission('cutting.create') && (
            <div className="grid gap-2 rounded border border-steel-line bg-white p-3 sm:grid-cols-5">
              <input placeholder="Operation *" value={jcOp} onChange={(e) => setJcOp(e.target.value)} className="rounded border px-2 py-1.5" />
              <select value={jcMachine} onChange={(e) => setJcMachine(e.target.value)} className="rounded border px-2 py-1.5"><option value="">Machine…</option>{(mchQ.data ?? []).map((m) => <option key={m.id} value={m.id}>{m.name} ({m.status})</option>)}</select>
              <input type="datetime-local" value={jcStart} onChange={(e) => setJcStart(e.target.value)} className="rounded border px-2 py-1.5" />
              <input type="datetime-local" value={jcEnd} onChange={(e) => setJcEnd(e.target.value)} className="rounded border px-2 py-1.5" />
              <button type="button" disabled={!jcOp.trim()} onClick={() => jcMut.mutate()} className="rounded bg-navy px-3 py-1.5 font-semibold text-white disabled:opacity-50">Schedule Job</button>
            </div>
          )}
          <GanttScheduleTimeline
            jobs={jcQ.data ?? []}
            machines={mchQ.data ?? []}
            canEdit={hasPermission('cutting.plan')}
            onReschedule={async (job, patch) => {
              try {
                await rescheduleJobCard(job.id, patch);
                setMsg(`Rescheduled ${job.code}.`);
                setErr(null);
                await qc.invalidateQueries({ queryKey: ['job-cards'] });
              } catch (e) {
                setErr(`Schedule conflict — reverted ${job.code}: ${e instanceof Error ? e.message : 'Unable to reschedule'}`);
                await qc.invalidateQueries({ queryKey: ['job-cards'] });
              }
            }}
          />
        </div>
      )}

      {tab === 'dispatches' && (
        <div className="space-y-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-ink-muted">
              Every dispatch enforces exact Sales Order, Line Index, remaining quantity, customer match, QC pass, and zero holds.
            </div>
            {hasPermission('assemblies.approve') && (
              <button
                type="button"
                onClick={() => setShowCreateDispatch((v) => !v)}
                className="inline-flex items-center gap-1.5 rounded bg-[#10b981] px-3 py-1.5 font-semibold text-white hover:bg-emerald-600"
              >
                <Plus className="h-3.5 w-3.5" /> {showCreateDispatch ? 'Close Dispatch Form' : 'Create Dispatch'}
              </button>
            )}
          </div>

          {showCreateDispatch && (
            <section className="space-y-3 rounded-md border border-[#10b981] bg-emerald-50/30 p-4 dark:bg-slate-900">
              <h2 className="text-sm font-bold text-navy dark:text-white">Create Customer Dispatch &amp; Delivery Challan</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="font-semibold">Sales Order *</span>
                  <select
                    value={dspSoId}
                    onChange={(e) => {
                      setDspSoId(e.target.value);
                      setDspLineIdx(0);
                      setDspSelectedIds([]);
                    }}
                    className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5"
                  >
                    <option value="">Select sales order…</option>
                    {(soQ.data ?? [])
                      .filter((s) => !['CANCELLED', 'ON_HOLD', 'COMPLETED'].includes(String(s.status)))
                      .map((s) => (
                        <option key={String(s.id)} value={String(s.id)}>
                          {String(s.code)} — {String(s.customer_name ?? 'Customer')} (Rem: {String(s.total_remaining_qty ?? '?')})
                        </option>
                      ))}
                  </select>
                </label>

                <label className="block">
                  <span className="font-semibold">Sales Order Line *</span>
                  <select
                    value={dspLineIdx}
                    disabled={!dspSoId}
                    onChange={(e) => setDspLineIdx(Number(e.target.value))}
                    className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5 disabled:opacity-50"
                  >
                    {soLines.length === 0 ? (
                      <option value={0}>Select a sales order first…</option>
                    ) : (
                      soLines.map((ln) => (
                        <option key={String(ln.line_index)} value={Number(ln.line_index)}>
                          Line {Number(ln.line_index) + 1}: {String(ln.description)} — Ordered {String(ln.quantity)} · Fulfilled {String(ln.fulfilled_qty)} · Rem {String(ln.remaining_qty)}
                        </option>
                      ))
                    )}
                  </select>
                </label>
              </div>

              {selectedSO && (
                <div className="rounded border border-steel-line bg-white p-2.5 text-[11px] dark:bg-slate-950">
                  <strong>Customer:</strong> {String(selectedSO.customer_name ?? '—')}
                  {selectedSO.customer_gstin ? ` · GSTIN: ${String(selectedSO.customer_gstin)}` : ''}
                  {' · '}
                  <strong>Order Status:</strong> {String(selectedSO.status)}
                  {selectedLine && (
                    <>
                      {' · '}
                      <strong>Selected Line Remaining:</strong>{' '}
                      <span className="font-mono font-bold text-[#065f46]">{String(selectedLine.remaining_qty)} {String(selectedLine.unit ?? 'pcs')}</span>
                    </>
                  )}
                </div>
              )}

              {dspSoId && (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-end gap-2">
                    <label className="block flex-1 min-w-[220px]">
                      <span className="inline-flex items-center gap-1 font-semibold"><QrCode className="h-3.5 w-3.5" /> Scan / Enter Serial Number</span>
                      <input
                        value={dspQrInput}
                        onChange={(e) => setDspQrInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault();
                            handleQrAdd();
                          }
                        }}
                        placeholder="e.g. SN-ACC-3D-01"
                        className="mt-1 w-full rounded border border-steel-strong bg-white px-2 py-1.5 font-mono"
                      />
                    </label>
                    <button type="button" onClick={handleQrAdd} className="rounded border border-navy px-3 py-1.5 font-semibold text-navy hover:bg-steel-bg">
                      Add by Scan
                    </button>
                  </div>

                  <div className="max-h-40 overflow-y-auto rounded border border-steel-line bg-white p-2 dark:bg-slate-950">
                    <div className="mb-1 font-semibold text-navy">Eligible Finished Products (READY_FOR_DISPATCH + PASSED QC)</div>
                    {eligQ.isLoading ? (
                      <div className="py-2 text-ink-muted">Loading eligible units…</div>
                    ) : (eligQ.data ?? []).length === 0 ? (
                      <div className="py-2 text-ink-muted">No eligible READY_FOR_DISPATCH products match this sales order.</div>
                    ) : (
                      (eligQ.data ?? []).map((p) => {
                        const checked = dspSelectedIds.includes(p.id);
                        return (
                          <label key={p.id} className="flex cursor-pointer items-center justify-between border-t border-steel-bg py-1.5 text-[11px]">
                            <span className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) =>
                                  setDspSelectedIds((prev) =>
                                    e.target.checked ? [...prev, p.id] : prev.filter((x) => x !== p.id),
                                  )
                                }
                              />
                              <span className="font-mono font-bold text-navy">{p.serial_number}</span>
                              <span>{p.product_code} — {p.product_name}</span>
                            </span>
                            <StatusBadge tone="ok">{p.quality_disposition}</StatusBadge>
                          </label>
                        );
                      })
                    )}
                  </div>
                </div>
              )}

              <div className="grid gap-2 sm:grid-cols-3">
                <input placeholder="Vehicle Number (e.g. MH-12-AB-1234)" value={dspVehicle} onChange={(e) => setDspVehicle(e.target.value)} className="rounded border border-steel-strong bg-white px-2 py-1.5" />
                <input placeholder="Transporter Name" value={dspTransporter} onChange={(e) => setDspTransporter(e.target.value)} className="rounded border border-steel-strong bg-white px-2 py-1.5" />
                <input placeholder="Custom Delivery Challan Ref (optional)" value={dspChallanRef} onChange={(e) => setDspChallanRef(e.target.value)} className="rounded border border-steel-strong bg-white px-2 py-1.5" />
              </div>

              {dspSelectedIds.length > 0 && (
                <div className="rounded border border-steel-line bg-white p-2.5 text-[11px] dark:bg-slate-950">
                  <div className="font-semibold text-navy">Packing List Preview ({dspSelectedIds.length} unit(s) → SO Line {dspLineIdx + 1})</div>
                  <div className="mt-1 font-mono text-ink-muted">
                    {dspSelectedIds
                      .map((id) => (eligQ.data ?? []).find((p) => p.id === id)?.serial_number ?? id)
                      .join(', ')}
                  </div>
                </div>
              )}

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  disabled={!dspSoId || dspSelectedIds.length === 0 || createDspMut.isPending}
                  onClick={() => createDspMut.mutate()}
                  className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
                >
                  <Truck className="h-3.5 w-3.5" /> Confirm Dispatch ({dspSelectedIds.length})
                </button>
              </div>
            </section>
          )}

          <div className="overflow-x-auto rounded border border-steel-line bg-white">
            <table className="w-full text-left"><thead className="bg-steel uppercase text-[#3a4558]"><tr><th className="px-3 py-2">Dispatch / Challan</th><th className="px-3 py-2">Order / Customer</th><th className="px-3 py-2">Units</th><th className="px-3 py-2">Vehicle</th><th className="px-3 py-2">Status</th><th className="px-3 py-2">Actions</th></tr></thead>
              <tbody>{(dspQ.data ?? []).length === 0 ? <tr><td colSpan={6} className="px-3 py-8 text-center text-ink-muted">No dispatches recorded yet. Use Create Dispatch above to ship QC-passed products.</td></tr> : (dspQ.data ?? []).map((d) => (
                <tr key={String(d.id)} className="border-t border-steel-bg">
                  <td className="px-3 py-2 font-mono font-semibold text-navy">{String(d.delivery_challan_ref ?? d.code)}</td>
                  <td className="px-3 py-2">{String(d.sales_order_code ?? '—')} · {String(d.customer_name ?? '—')}</td>
                  <td className="px-3 py-2 font-mono">{String(d.product_count)}</td>
                  <td className="px-3 py-2">{String(d.vehicle_number ?? '—')}</td>
                  <td className="px-3 py-2"><StatusBadge tone={d.status === 'DELIVERED' ? 'ok' : 'warn'}>{String(d.status)}</StatusBadge></td>
                  <td className="flex flex-wrap items-center gap-1.5 px-3 py-2">
                    <a
                      href={deliveryChallanPdfUrl(String(d.id))}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 font-semibold text-navy hover:bg-steel-bg"
                    >
                      <FileText className="h-3 w-3" /> Challan PDF
                    </a>
                    {d.status === 'DISPATCHED' && hasPermission('assemblies.approve') && (
                      <button type="button" onClick={() => delivMut.mutate(String(d.id))} className="inline-flex items-center gap-1 rounded bg-[#10b981] px-2 py-1 font-semibold text-white">
                        <CheckCircle2 className="h-3 w-3" /> Confirm Delivery
                      </button>
                    )}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export default OrdersDispatchPage;
