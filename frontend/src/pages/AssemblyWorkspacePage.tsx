import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Maximize2, Minimize2, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  fetchAssemblyVisualization,
  fetchProductInstance,
  inspectProductInstance,
  installComponent,
  markReadyForDispatch,
  removeComponent,
  replaceComponent,
} from '../api/assembly';
import { fetchInventoryItems } from '../api/inventory';
import { makeIdempotencyKey } from '../api/inventoryOps';
import { Assembly3DViewer } from '../components/Assembly3DViewer';
import { ReasonPromptModal } from '../components/ReasonPromptModal';
import { StatusBadge, type BadgeTone } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { AssemblySchematicPartDTO } from '../types/assembly';
import { formatINR } from '../utils/format';

type VizMode = 'tree' | 'graph' | 'schematic' | '3d';

function statusTone(s: string): BadgeTone {
  if (s === 'INSTALLED' || s === 'COMPLETED' || s === 'READY_FOR_DISPATCH' || s === 'PASSED') return 'ok';
  if (s === 'REMOVED' || s === 'INSPECTION' || s === 'PENDING' || s === 'ASSEMBLY') return 'warn';
  if (s === 'FAILED' || s === 'ON_HOLD' || s === 'CANCELLED') return 'err';
  return 'neutral';
}

function renderSchematicShape(p: AssemblySchematicPartDTO) {
  const fill = p.status === 'INSTALLED' ? 'rgba(167,243,208,0.8)' : 'rgba(254,243,199,0.7)';
  const stroke = p.status === 'INSTALLED' ? '#059669' : '#d97706';
  const dash = p.status === 'MISSING' ? '10,6' : undefined;
  const st = p.shape_type.toUpperCase();
  if (st.includes('CIRCLE') || st === 'CIRCULAR_SHEET') {
    const r = (p.diameter_mm ?? Math.min(p.width_mm, p.height_mm)) / 2;
    return <circle cx={p.x_mm + r} cy={p.y_mm + r} r={r} fill={fill} stroke={stroke} strokeWidth={3} strokeDasharray={dash} />;
  }
  if (st.includes('RING')) {
    const ro = (p.diameter_mm ?? 160) / 2;
    const ri = (p.inner_diameter_mm ?? ro * 0.5) / 2;
    const d = `M ${p.x_mm + ro},${p.y_mm} A ${ro},${ro} 0 1,0 ${p.x_mm + ro},${p.y_mm + 2 * ro} A ${ro},${ro} 0 1,0 ${p.x_mm + ro},${p.y_mm} Z M ${p.x_mm + ro},${p.y_mm + ro - ri} A ${ri},${ri} 0 1,1 ${p.x_mm + ro},${p.y_mm + ro + ri} A ${ri},${ri} 0 1,1 ${p.x_mm + ro},${p.y_mm + ro - ri} Z`;
    return <path d={d} fill={fill} stroke={stroke} strokeWidth={3} fillRule="evenodd" strokeDasharray={dash} />;
  }
  if (st.includes('TRIANGLE')) {
    const pts = `${p.x_mm},${p.y_mm + p.height_mm} ${p.x_mm + p.width_mm},${p.y_mm + p.height_mm} ${p.x_mm},${p.y_mm}`;
    return (
      <polygon
        points={pts}
        fill={fill}
        stroke={stroke}
        strokeWidth={3}
        strokeDasharray={dash}
        transform={p.rotation_deg ? `rotate(${p.rotation_deg} ${p.x_mm + p.width_mm / 2} ${p.y_mm + p.height_mm / 2})` : undefined}
      />
    );
  }
  return (
    <rect
      x={p.x_mm}
      y={p.y_mm}
      width={p.width_mm}
      height={p.height_mm}
      rx={6}
      fill={fill}
      stroke={stroke}
      strokeWidth={3}
      strokeDasharray={dash}
      transform={p.rotation_deg ? `rotate(${p.rotation_deg} ${p.x_mm + p.width_mm / 2} ${p.y_mm + p.height_mm / 2})` : undefined}
    />
  );
}

export function AssemblyWorkspacePage() {
  const { instanceId = '' } = useParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const canExecute = hasPermission('assemblies.execute');
  const canReplace = hasPermission('assemblies.replace');
  const canInspect = hasPermission('quality.inspect');
  const canApprove = hasPermission('assemblies.approve');
  const canFin = hasPermission('financial.read');

  const [vizMode, setVizMode] = useState<VizMode>('schematic');
  const [fullscreen, setFullscreen] = useState(false);
  const [selBomItemId, setSelBomItemId] = useState('');
  const [selItemId, setSelItemId] = useState('');
  const [posLabel, setPosLabel] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reasonModal, setReasonModal] = useState<{
    mode: 'remove' | 'replace';
    asgId: string;
    materialCode: string;
    idempotencyKey: string;
    error: string | null;
  } | null>(null);

  const instQ = useQuery({
    queryKey: ['product-instance', orgId, instanceId],
    queryFn: () => fetchProductInstance(instanceId),
    enabled: Boolean(instanceId),
  });
  const vizQ = useQuery({
    queryKey: ['product-instance-viz', orgId, instanceId],
    queryFn: () => fetchAssemblyVisualization(instanceId),
    enabled: Boolean(instanceId),
  });
  const [stockSearch, setStockSearch] = useState('');
  const [stockPage, setStockPage] = useState(1);
  const invQ = useQuery({
    queryKey: ['inv-for-assembly', orgId, stockSearch, stockPage],
    queryFn: () => fetchInventoryItems({ search: stockSearch, page: stockPage, usableOnly: true, quality: 'PASSED', status: 'AVAILABLE' }),
    enabled: canExecute || canReplace,
  });

  const invalidate = async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['product-instance', orgId, instanceId] }),
      qc.invalidateQueries({ queryKey: ['product-instance-viz', orgId, instanceId] }),
      qc.invalidateQueries({ queryKey: ['inv-for-assembly', orgId] }),
      qc.invalidateQueries({ queryKey: ['product-instances', orgId] }),
      qc.invalidateQueries({ queryKey: ['assembly-wos', orgId] }),
      qc.invalidateQueries({ queryKey: ['assembly-history', orgId] }),
      qc.invalidateQueries({ queryKey: ['production-flow', orgId] }),
      qc.invalidateQueries({ queryKey: ['inventory', orgId] }),
      qc.invalidateQueries({ queryKey: ['quarantine', orgId] }),
      qc.invalidateQueries({ queryKey: ['quality-dashboard', orgId] }),
      qc.invalidateQueries({ queryKey: ['inspections', orgId] }),
      qc.invalidateQueries({ queryKey: ['dashboard', orgId] }),
      qc.invalidateQueries({ queryKey: ['reconciliation', orgId] }),
    ]);
  };

  const candidates = invQ.data?.items ?? [];

  const installMut = useMutation({
    mutationFn: () => {
      const inst = instQ.data;
      if (!inst) throw new Error('Product instance not loaded.');
      const mat = candidates.find((c) => c.id === selItemId);
      if (!mat) throw new Error('Select a compatible available component first.');
      return installComponent(inst.id, {
        material_item_id: mat.id,
        bom_item_id: selBomItemId || undefined,
        position_label: posLabel.trim() || 'Installed Position',
        quantity: '1',
        idempotency_key: makeIdempotencyKey('asg'),
        expected_item_version: mat.version,
        expected_instance_version: inst.version,
      });
    },
    onSuccess: async () => {
      setMsg('Component installed atomically and recorded in stock ledger + genealogy.');
      setErr(null);
      setSelItemId('');
      setPosLabel('');
      await invalidate();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Installation failed.'),
  });

  const removeMut = useMutation({
    mutationFn: ({ asgId, reason, idempotencyKey }: { asgId: string; reason: string; idempotencyKey: string }) => {
      const inst = instQ.data;
      const asg = inst?.assignments.find((a) => a.id === asgId);
      if (!inst || !asg) throw new Error('Assignment not loaded.');
      return removeComponent(inst.id, asgId, {
        reason,
        idempotency_key: idempotencyKey,
        expected_assignment_version: asg.version,
        expected_instance_version: inst.version,
      });
    },
    onSuccess: async () => {
      setReasonModal(null);
      setMsg('Component removed to Quarantine with pending return inspection.');
      setErr(null);
      await invalidate();
    },
    onError: (e) => {
      const message = e instanceof Error ? e.message : 'Removal failed.';
      setReasonModal((cur) => (cur ? { ...cur, error: message } : null));
      setErr(message);
    },
  });

  const replaceMut = useMutation({
    mutationFn: ({ asgId, reason, idempotencyKey }: { asgId: string; reason: string; idempotencyKey: string }) => {
      const inst = instQ.data;
      const asg = inst?.assignments.find((a) => a.id === asgId);
      if (!inst || !asg) throw new Error('Assignment not loaded.');
      const mat = candidates.find((c) => c.id === selItemId);
      if (!mat) throw new Error('Select the replacement component from the Install dropdown first.');
      return replaceComponent(inst.id, asgId, {
        new_material_item_id: mat.id,
        new_quantity: '1',
        reason,
        expected_assignment_version: asg.version,
        expected_new_item_version: mat.version,
        expected_instance_version: inst.version,
        idempotency_key: idempotencyKey,
      });
    },
    onSuccess: async () => {
      setReasonModal(null);
      setMsg('Component replaced. Old part quarantined; re-inspection required before dispatch.');
      setErr(null);
      setSelItemId('');
      await invalidate();
    },
    onError: (e) => {
      const message = e instanceof Error ? e.message : 'Replacement failed.';
      setReasonModal((cur) => (cur ? { ...cur, error: message } : null));
      setErr(message);
    },
  });

  const inspectMut = useMutation({
    mutationFn: (decision: 'PASS' | 'FAIL') =>
      inspectProductInstance(instanceId, {
        inspection_type: 'FINAL_INSPECTION',
        decision,
        remarks: `Recorded from Assembly Workspace (${decision}).`,
      }),
    onSuccess: async () => {
      setMsg('Final product inspection recorded (append-only).');
      setErr(null);
      await invalidate();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Inspection failed.'),
  });

  const dispatchMut = useMutation({
    mutationFn: () => markReadyForDispatch(instanceId),
    onSuccess: async () => {
      setMsg('Product instance approved and marked READY_FOR_DISPATCH.');
      setErr(null);
      await invalidate();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Cannot mark ready for dispatch.'),
  });

  if (instQ.isLoading) return <p className="text-xs text-ink-muted">Loading assembly workspace…</p>;
  if (instQ.isError || !instQ.data) {
    return <p className="text-xs text-red-700">Failed to load product instance.</p>;
  }

  const inst = instQ.data;
  const viz = vizQ.data;
  const activeParts = inst.assignments.filter((a) => a.status === 'INSTALLED');
  const removedParts = inst.assignments.filter((a) => a.status !== 'INSTALLED');

  const maxSchX = Math.max(850, ...(viz?.schematic_parts ?? []).map((p) => p.x_mm + p.width_mm + 120));
  const maxSchY = Math.max(420, ...(viz?.schematic_parts ?? []).map((p) => p.y_mm + p.height_mm + 120));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="font-mono text-xl font-bold text-navy">{inst.serial_number}</h1>
          <p className="text-xs text-ink-muted">
            {hasPermission('cutting.read') && hasPermission('inventory.read') && hasPermission('assemblies.read') && (
              <Link className="mr-3 text-sm font-semibold text-accent hover:underline" to={'/manufacturing/history-flow?search=' + encodeURIComponent(inst.serial_number)}>Production history →</Link>
            )}
            {inst.product_code} — {inst.product_name}
            {inst.bom_code ? ` · BOM ${inst.bom_code} (${inst.bom_revision_label})` : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <StatusBadge tone={statusTone(inst.quality_disposition)}>QC: {inst.quality_disposition}</StatusBadge>
          <StatusBadge tone={statusTone(inst.status)}>{inst.status}</StatusBadge>
          {canInspect && (
            <>
              <button
                type="button"
                disabled={inspectMut.isPending}
                onClick={() => inspectMut.mutate('PASS')}
                className="inline-flex items-center gap-1 rounded border border-emerald-600 bg-emerald-50 px-2.5 py-1 font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-50"
              >
                <ShieldCheck className="h-3.5 w-3.5" /> Pass Inspection
              </button>
              <button
                type="button"
                disabled={inspectMut.isPending}
                onClick={() => inspectMut.mutate('FAIL')}
                className="inline-flex items-center gap-1 rounded border border-red-400 bg-red-50 px-2.5 py-1 font-semibold text-red-900 hover:bg-red-100 disabled:opacity-50"
              >
                Fail Inspection
              </button>
            </>
          )}
          {canApprove && inst.status !== 'READY_FOR_DISPATCH' && (
            <button
              type="button"
              disabled={Boolean(inst.dispatch_blocked) || dispatchMut.isPending}
              title={
                inst.dispatch_blocked
                  ? 'Blocked: complete required BOM items, pass final inspection, and clear holds/NCRs first.'
                  : 'Approve product for dispatch'
              }
              onClick={() => dispatchMut.mutate()}
              className="inline-flex items-center gap-1 rounded bg-navy px-2.5 py-1 font-semibold text-white hover:bg-navy-hover disabled:cursor-not-allowed disabled:opacity-45"
            >
              <CheckCircle2 className="h-3.5 w-3.5" /> Ready for Dispatch
            </button>
          )}
          {hasPermission('traceability.read') && (
            <Link
              to={`/traceability?rootType=PRODUCT_INSTANCE&rootId=${encodeURIComponent(inst.id)}`}
              className="rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel"
            >
              Full Genealogy
            </Link>
          )}
        </div>
      </div>

      {msg && <div className="rounded border border-emerald-300 bg-emerald-50 p-2 text-xs text-emerald-900">{msg}</div>}
      {err && <div className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900" role="alert">{err}</div>}
      {(inst.dispatch_hold_flagged || (inst.held_component_count ?? 0) > 0) && (
        <div
          className="rounded border border-red-400 bg-red-50 p-3 text-xs text-red-950"
          role="alert"
        >
          <div className="font-bold uppercase tracking-wide">
            {inst.dispatch_hold_flagged
              ? 'Dispatch Hold Warning — Previously Ready Product Affected'
              : 'Component / Source Batch Quality Hold Active'}
          </div>
          <p className="mt-1 text-[11px]">
            {inst.dispatch_hold_flagged
              ? 'This unit was marked READY_FOR_DISPATCH earlier, but an installed component or its source batch is now held/blocked. Historical timestamps are preserved; hold shipment pending QA review.'
              : 'READY_FOR_DISPATCH is blocked until all installed components and their source batches return to PASSED status.'}
          </p>
          {(inst.held_component_warnings ?? []).length > 0 && (
            <ul className="mt-1.5 list-disc pl-5 text-[11px] font-mono">
              {(inst.held_component_warnings ?? []).map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Cost summary & blockers */}
      <div className="grid gap-3 md:grid-cols-4 text-xs">
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[11px] text-ink-muted">Installed / Required BOM</div>
          <div className="mt-1 font-mono text-lg font-bold text-navy">
            {inst.active_component_count} / {inst.required_bom_line_count}
          </div>
          {inst.missing_required_lines.length > 0 && (
            <div className="mt-1 text-[10px] text-amber-800">
              Missing: {inst.missing_required_lines.join(', ')}
            </div>
          )}
        </div>
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[11px] text-ink-muted">Blocking Open NCRs</div>
          <div className={`mt-1 font-mono text-lg font-bold ${inst.blocking_ncr_count > 0 ? 'text-red-700' : 'text-emerald-700'}`}>
            {inst.blocking_ncr_count}
          </div>
        </div>
        {canFin && inst.cost_summary && (
          <div className="rounded border border-steel-line bg-white p-3 md:col-span-2">
            <div className="text-[11px] text-ink-muted">Material-Only Cost ({inst.cost_summary.cost_status})</div>
            <div className="mt-1 font-mono text-lg font-bold text-navy">
              {inst.cost_summary.known_material_cost_inr !== null
                ? formatINR(inst.cost_summary.known_material_cost_inr)
                : 'Unavailable (unknown input cost)'}
            </div>
            <div className="mt-0.5 text-[10px] text-ink-muted">
              Known: {inst.cost_summary.components_with_known_cost} · Unknown: {inst.cost_summary.components_with_unknown_cost}. Excludes labour & overhead.
            </div>
          </div>
        )}
      </div>

      {/* 3-Mode Assembly Visualization */}
      <section
        className={
          fullscreen
            ? 'fixed inset-0 z-50 flex flex-col gap-3 bg-white p-4'
            : 'space-y-2 rounded border border-steel-line bg-white p-3'
        }
      >
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-1">
            {(['schematic', '3d', 'tree', 'graph'] as VizMode[]).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setVizMode(m)}
                className={`rounded px-2.5 py-1 font-semibold capitalize ${
                  vizMode === m ? 'bg-navy text-white' : 'border border-steel-strong hover:bg-steel'
                }`}
              >
                {m === 'schematic'
                  ? '2D Schematic'
                  : m === '3d'
                    ? '3D Extruded View'
                    : m === 'tree'
                      ? 'BOM Tree'
                      : 'Relationship Graph'}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-1 hover:bg-steel"
          >
            {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            {fullscreen ? 'Exit' : 'Fullscreen'}
          </button>
        </div>

        {viz && (
          <p className="rounded bg-amber-50 px-2 py-1 text-[10px] text-amber-900 border border-amber-200">
            {viz.disclaimer}
          </p>
        )}

        {vizQ.isError && (
          <div role="alert" className="rounded border border-red-300 bg-red-50 p-2 text-xs text-red-900">
            Unable to load assembly visualization.
          </div>
        )}
        {vizMode === '3d' && viz && (
          <Assembly3DViewer
            title={inst.serial_number}
            isSchematic
            parts={
              viz.schematic_parts.length > 0
                ? viz.schematic_parts.map((p) => ({
                    id: p.key,
                    label: p.label,
                    shape_type: p.shape_type,
                    length_mm: p.width_mm,
                    width_mm: p.height_mm,
                    diameter_mm: p.diameter_mm,
                    inner_diameter_mm: p.inner_diameter_mm,
                    thickness_mm: 8,
                    installed: p.status === 'INSTALLED',
                    position_x: p.x_mm,
                    position_y: -p.y_mm,
                    rotation_deg: p.rotation_deg ?? 0,
                    is_schematic: true,
                    href: p.material_item_id ? `/materials/${encodeURIComponent(p.material_item_id)}` : undefined,
                  }))
                : activeParts.map((a, idx) => ({
                    id: a.id,
                    label: `${a.position_label} (${a.material_code})`,
                    shape_type: a.position_label.toLowerCase().includes('ring') ? 'RING' : 'RECTANGLE',
                    length_mm: 240,
                    width_mm: 160,
                    diameter_mm: 220,
                    inner_diameter_mm: 110,
                    thickness_mm: 10,
                    installed: a.status === 'INSTALLED',
                    position_x: (idx - (activeParts.length - 1) / 2) * 280,
                    position_y: 0,
                    position_z: idx * 24,
                    is_schematic: true,
                    href: `/materials/${encodeURIComponent(a.material_item_id)}`,
                  }))
            }
          />
        )}

        {vizMode === 'schematic' && viz && (
          <div className="overflow-auto rounded border border-steel-line bg-[#f8fafc] p-2">
            <svg viewBox={`0 0 ${maxSchX} ${maxSchY}`} className="w-full min-h-[280px] max-h-[460px]">
              <defs>
                <pattern id="asmGrid" width="80" height="80" patternUnits="userSpaceOnUse">
                  <path d="M 80 0 L 0 0 0 80" fill="none" stroke="#e2e8f0" strokeWidth="1.5" />
                </pattern>
              </defs>
              <rect x={0} y={0} width={maxSchX} height={maxSchY} fill="url(#asmGrid)" />
              {viz.schematic_parts.map((p) => (
                <g key={p.key}>
                  {renderSchematicShape(p)}
                  <text
                    x={p.x_mm + 12}
                    y={p.y_mm + 24}
                    fontSize={16}
                    fontWeight="bold"
                    fill="#0f172a"
                  >
                    {p.label}
                  </text>
                  {p.grade_name && (
                    <text x={p.x_mm + 12} y={p.y_mm + 44} fontSize={13} fill="#334155">
                      {p.grade_name} · {p.status}
                    </text>
                  )}
                </g>
              ))}
            </svg>
          </div>
        )}

        {vizMode === 'tree' && viz && (
          <ul className="divide-y divide-steel-line rounded border border-steel-line text-xs">
            {viz.bom_tree.map((row) => (
              <li key={row.bom_item_id} className="flex flex-wrap items-center justify-between gap-2 p-2.5">
                <div>
                  <span className="font-mono text-ink-muted mr-2">#{row.line_number}</span>
                  <span className="font-semibold text-navy">{row.component_name}</span>
                  <span className="ml-2 text-ink-muted">
                    ({row.required_qty} {row.unit} · {row.grade_name ?? 'Any'})
                  </span>
                </div>
                <div className="flex items-center gap-2 font-mono text-[11px]">
                  <StatusBadge tone={row.installed_count > 0 ? 'ok' : 'warn'}>
                    {row.installed_count > 0 ? row.installed_codes.filter(Boolean).join(', ') : 'MISSING'}
                  </StatusBadge>
                  {row.removed_count > 0 && (
                    <span className="text-amber-800">({row.removed_count} removed)</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {vizMode === 'graph' && viz && (
          <div className="grid gap-2 md:grid-cols-2 text-xs">
            {viz.graph_edges.length === 0 ? (
              <p className="text-ink-muted p-4">No component relationships recorded yet.</p>
            ) : (
              viz.graph_edges.map((e) => {
                const src = viz.graph_nodes.find((n) => n.id === e.source);
                return (
                  <div key={e.id} className="flex items-center justify-between rounded border border-steel-line bg-steel/20 p-2">
                    <span className="font-mono font-bold text-navy">{src?.label ?? e.source}</span>
                    <span className="text-[11px] text-ink-muted">→ {e.label} →</span>
                    <span className="font-mono font-semibold">{viz.serial_number}</span>
                  </div>
                );
              })
            )}
          </div>
        )}
      </section>

      {/* Install Component Panel */}
      {(canExecute || canReplace) && (
        <section className="grid gap-2 rounded border border-steel-line bg-white p-3 text-xs md:grid-cols-5">
          <div className="flex flex-wrap items-center gap-3 md:col-span-5">
            <input className="flex-1 rounded border border-steel-strong px-2 py-2" aria-label="Find assembly stock" placeholder="Search available parts by material, batch or heat"
              value={stockSearch} onChange={e => { setStockSearch(e.target.value); setStockPage(1); setSelItemId(''); }} />
            <button disabled={stockPage <= 1} className="disabled:opacity-40" onClick={() => { setStockPage(stockPage - 1); setSelItemId(''); }}>Previous</button>
            <span>{invQ.isError ? 'Cannot load stock' : invQ.data ? 'Page ' + stockPage + ' · ' + invQ.data.total + ' matches' : 'Loading…'}</span>
            <button disabled={!invQ.data || stockPage * invQ.data.page_size >= invQ.data.total} className="disabled:opacity-40" onClick={() => { setStockPage(stockPage + 1); setSelItemId(''); }}>Next</button>
          </div>
          <label className="md:col-span-2">
            <span className="font-semibold text-navy">Available PASSED Component</span>
            <select
              value={selItemId}
              onChange={(e) => setSelItemId(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            >
              <option value="">Select component to install / replace…</option>
              {candidates.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code} — {c.grade_name} ({c.shape_type})
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="font-semibold text-navy">BOM Line (optional)</span>
            <select
              value={selBomItemId}
              onChange={(e) => setSelBomItemId(e.target.value)}
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            >
              <option value="">—</option>
              {(viz?.bom_tree ?? []).map((b) => (
                <option key={b.bom_item_id} value={b.bom_item_id}>
                  #{b.line_number} {b.component_name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span className="font-semibold text-navy">Position Label</span>
            <input
              value={posLabel}
              onChange={(e) => setPosLabel(e.target.value)}
              placeholder="e.g. Base Plate Left"
              className="mt-1 w-full rounded border border-steel-strong px-2 py-1.5"
            />
          </label>
          <div className="flex items-end">
            <button
              type="button"
              disabled={!selItemId || !canExecute || installMut.isPending}
              onClick={() => installMut.mutate()}
              className="w-full rounded bg-accent px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
            >
              Install Component
            </button>
          </div>
        </section>
      )}

      {/* Installed & Historical Components */}
      <section className="rounded border border-steel-line bg-white p-3 text-xs">
        <h2 className="mb-2 font-bold text-navy">Currently Installed Components ({activeParts.length})</h2>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-steel-line text-left text-[11px]">
            <thead className="bg-steel/40 text-ink-muted">
              <tr>
                <th className="px-2 py-1.5">Component</th>
                <th className="px-2 py-1.5">Grade / Heat</th>
                <th className="px-2 py-1.5">Position</th>
                <th className="px-2 py-1.5">Qty</th>
                {canFin && <th className="px-2 py-1.5">Cost Snapshot</th>}
                <th className="px-2 py-1.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-steel-line">
              {activeParts.length === 0 ? (
                <tr><td colSpan={canFin ? 6 : 5} className="px-2 py-4 text-center text-ink-muted">No components installed yet.</td></tr>
              ) : (
                activeParts.map((a) => (
                  <tr key={a.id}>
                    <td className="px-2 py-1.5 font-mono font-semibold text-navy">
                      <Link to={`/inventory/items/${a.material_item_id}`} className="text-accent hover:underline">
                        {a.material_code}
                      </Link>
                    </td>
                    <td className="px-2 py-1.5">{a.grade_name} · {a.heat_number}</td>
                    <td className="px-2 py-1.5">{a.position_label}</td>
                    <td className="px-2 py-1.5 font-mono">{a.quantity} {a.unit}</td>
                    {canFin && (
                      <td className="px-2 py-1.5 font-mono">
                        {a.total_cost_snapshot !== null ? formatINR(a.total_cost_snapshot) : 'Unknown'}
                      </td>
                    )}
                    <td className="px-2 py-1.5">
                      {canReplace && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={replaceMut.isPending || removeMut.isPending}
                            onClick={() => {
                              if (!selItemId) {
                                setErr('Select the replacement component from the Install dropdown first.');
                                return;
                              }
                              setErr(null);
                              setReasonModal({
                                mode: 'replace',
                                asgId: a.id,
                                materialCode: a.material_code ?? 'component',
                                idempotencyKey: makeIdempotencyKey('rep'),
                                error: null,
                              });
                            }}
                            className="inline-flex items-center gap-0.5 text-amber-800 hover:underline disabled:opacity-40"
                          >
                            <RefreshCw className="h-3 w-3" /> Replace
                          </button>
                          <button
                            type="button"
                            disabled={replaceMut.isPending || removeMut.isPending}
                            onClick={() => {
                              setErr(null);
                              setReasonModal({
                                mode: 'remove',
                                asgId: a.id,
                                materialCode: a.material_code ?? 'component',
                                idempotencyKey: makeIdempotencyKey('rm'),
                                error: null,
                              });
                            }}
                            className="inline-flex items-center gap-0.5 text-red-700 hover:underline disabled:opacity-40"
                          >
                            <Trash2 className="h-3 w-3" /> Remove
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {removedParts.length > 0 && (
        <section className="rounded border border-steel-line bg-white p-3 text-xs">
          <h2 className="mb-2 font-bold text-ink-muted">Historical Removed Components ({removedParts.length})</h2>
          <ul className="space-y-1 text-[11px]">
            {removedParts.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-steel/20 px-2 py-1.5">
                <span className="font-mono font-semibold">{a.material_code} ({a.position_label})</span>
                <span className="text-ink-muted">{a.removal_reason ?? a.status}</span>
                <StatusBadge tone="warn">{a.status}</StatusBadge>
              </li>
            ))}
          </ul>
        </section>
      )}

      {reasonModal && (
        <ReasonPromptModal
          title={
            reasonModal.mode === 'replace'
              ? `Replace ${reasonModal.materialCode}`
              : `Remove ${reasonModal.materialCode} to Quarantine`
          }
          description={
            reasonModal.mode === 'replace'
              ? 'The old component will be quarantined pending return inspection, and the selected replacement will be installed atomically.'
              : 'The removed component will move to Quarantine with a pending return inspection record.'
          }
          confirmLabel={reasonModal.mode === 'replace' ? 'Confirm Replacement' : 'Remove Component'}
          confirmVariant={reasonModal.mode === 'remove' ? 'danger' : 'primary'}
          minLength={3}
          submitting={removeMut.isPending || replaceMut.isPending}
          error={reasonModal.error}
          onClose={() => setReasonModal(null)}
          onConfirm={(reason) => {
            if (reasonModal.mode === 'remove') {
              removeMut.mutate({
                asgId: reasonModal.asgId,
                reason,
                idempotencyKey: reasonModal.idempotencyKey,
              });
            } else {
              replaceMut.mutate({
                asgId: reasonModal.asgId,
                reason,
                idempotencyKey: reasonModal.idempotencyKey,
              });
            }
          }}
        />
      )}
    </div>
  );
}
