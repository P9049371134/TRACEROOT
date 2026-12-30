import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronRight, Pencil } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  approveCuttingOperation,
  cancelCuttingOperation,
  completeCuttingOperation,
  getCuttingOperation,
} from '../api/cutting';
import { fetchLocations, fetchWarehouses } from '../api/inventory';
import { makeIdempotencyKey } from '../api/inventoryOps';
import {
  EngineeringGeometryViewer,
  type GeometryOverlay,
} from '../components/EngineeringGeometryViewer';
import { ReasonPromptModal } from '../components/ReasonPromptModal';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR } from '../utils/format';

type CutViewMode = 'combined' | 'original' | 'components' | 'remnants' | 'scrap' | 'kerf';

const WORKFLOW_STEPS = [
  'Select Material',
  'Add Components',
  'Arrange Layout',
  'Validate Layout',
  'Save Plan',
  'Approve Plan',
  'Complete Cutting',
  'View Generated Outputs',
] as const;

function pct(part: string | null | undefined, total: string | null | undefined): string {
  const p = Number(part ?? 0);
  const t = Number(total ?? 0);
  if (!Number.isFinite(p) || !Number.isFinite(t) || t <= 0) return '0.00%';
  return `${((p / t) * 100).toFixed(2)}%`;
}

function formatPlacementDims(p: Record<string, unknown>): string {
  const st = String(p.shape_type ?? '').toUpperCase();
  if (st === 'RECTANGLE') return `${p.length_mm ?? '—'} × ${p.width_mm ?? '—'} mm`;
  if (st === 'SQUARE') return `${p.length_mm ?? p.width_mm ?? '—'} mm sq.`;
  if (st === 'CIRCLE') return `Ø${p.diameter_mm ?? '—'} mm`;
  if (st === 'RING') return `OD ${p.diameter_mm ?? '—'} / ID ${p.inner_diameter_mm ?? '—'} mm`;
  if (st === 'TRIANGLE') return `Base ${p.base_mm ?? '—'} × H ${p.height_mm ?? '—'} mm`;
  return '—';
}

export function CuttingDetailPage() {
  const { opId = '' } = useParams();
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const [viewMode, setViewMode] = useState<CutViewMode>('combined');
  const [selectedOutId, setSelectedOutId] = useState<string | null>(null);
  const [compWhId, setCompWhId] = useState('');
  const [compLocId, setCompLocId] = useState('');
  const [remWhId, setRemWhId] = useState('');
  const [remLocId, setRemLocId] = useState('');
  const [scrapLocId, setScrapLocId] = useState('');
  const [showCancelModal, setShowCancelModal] = useState(false);
  const [cancelErr, setCancelErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['cutting-op', orgId, opId],
    queryFn: () => getCuttingOperation(opId),
    enabled: Boolean(opId),
  });
  const whQ = useQuery({
    queryKey: ['warehouses', orgId, 'active'],
    queryFn: () => fetchWarehouses(true),
  });
  const locQ = useQuery({
    queryKey: ['locations', orgId, compWhId],
    queryFn: () => fetchLocations({ warehouseId: compWhId || undefined, activeOnly: true }),
    enabled: Boolean(compWhId),
  });
  const remLocQ = useQuery({
    queryKey: ['locations', orgId, 'rem', remWhId],
    queryFn: () => fetchLocations({ warehouseId: remWhId || undefined, activeOnly: true }),
    enabled: Boolean(remWhId),
  });

  const invalidate = () => Promise.all([
    'cutting-op', 'cutting-op-edit', 'cutting-ops', 'remnants', 'cutting-scrap',
    'eligible-cut-items', 'eligible-cut-item-direct', 'production-flow',
    'inventory', 'inv-for-assembly', 'dashboard', 'reconciliation', 'tx-ledger',
  ].map(key => qc.invalidateQueries({ queryKey: [key, orgId] })));

  const approveMut = useMutation({
    mutationFn: () => approveCuttingOperation(opId),
    onSuccess: async () => {
      setErr(null);
      setMsg('Cutting plan approved.');
      await invalidate();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Approval failed.'),
  });

  const completeMut = useMutation({
    mutationFn: () =>
      completeCuttingOperation(opId, {
        idempotency_key: makeIdempotencyKey('cut'),
        expected_version: q.data?.version ?? 1,
        component_warehouse_id: compWhId,
        component_location_id: compLocId,
        remnant_warehouse_id: remWhId || compWhId,
        remnant_location_id: remLocId || compLocId,
        scrap_location_id: scrapLocId || undefined,
      }),
    onSuccess: async () => {
      setErr(null);
      setMsg('Cutting completed atomically. Components, remnants & genealogy created.');
      await invalidate();
    },
    onError: (e) => setErr(e instanceof Error ? e.message : 'Completion failed.'),
  });

  const cancelMut = useMutation({
    mutationFn: (reason: string) => cancelCuttingOperation(opId, q.data?.version ?? 1, reason),
    onSuccess: async () => {
      setShowCancelModal(false);
      setCancelErr(null);
      setErr(null);
      setMsg('Cutting operation cancelled.');
      await invalidate();
    },
    onError: (e) => {
      const m = e instanceof Error ? e.message : 'Cancel failed.';
      setCancelErr(m);
      setErr(m);
    },
  });

  const op = q.data;
  const isCompleted = op?.status === 'COMPLETED';
  const showPlannedGeometry = Boolean(op && !isCompleted && op.planned_preview);
  const rawPlacements = (op?.layout_json?.placements ?? []) as Array<Record<string, unknown>>;

  const overlays = useMemo<GeometryOverlay[]>(() => {
    if (!op) return [];
    const list: GeometryOverlay[] = [];
    if (viewMode === 'original') return list;

    if (viewMode === 'kerf') {
      const kw = Math.max(0, Number(op.kerf_width_mm ?? 0));
      const strokeW = Math.max(kw, 3);
      if (op.status === 'COMPLETED' && op.outputs.length > 0) {
        for (const o of op.outputs) {
          if (!o.geometry_json || o.output_class !== 'FINISHED_COMPONENT') continue;
          list.push({
            id: `kerf-${o.id}`,
            label: `${o.component_name ?? o.material_code ?? 'Part'} kerf band (${kw} mm)`,
            geometry: o.geometry_json,
            fill: '#6ee7b7',
            fillOpacity: 0.28,
            stroke: '#9333ea',
            strokeOpacity: 0.72,
            strokeWidthMm: strokeW,
          });
        }
      } else if (op.planned_preview) {
        op.planned_preview.placed_summary.forEach((ps, idx) => {
          list.push({
            id: `kerf-planned-${idx}`,
            label: `${ps.name} kerf band (${kw} mm)`,
            geometry: ps.geometry_json,
            fill: '#6ee7b7',
            fillOpacity: 0.28,
            stroke: '#9333ea',
            strokeOpacity: 0.72,
            strokeWidthMm: strokeW,
          });
        });
      }
      return list;
    }

    if (op.status === 'COMPLETED' && op.outputs.length > 0) {
      for (const o of op.outputs) {
        if (!o.geometry_json) continue;
        if (viewMode === 'components' && o.output_class !== 'FINISHED_COMPONENT') continue;
        if (viewMode === 'remnants' && o.output_class !== 'REUSABLE_REMNANT') continue;
        if (viewMode === 'scrap' && o.output_class !== 'SCRAP') continue;

        const isComp = o.output_class === 'FINISHED_COMPONENT';
        const isRem = o.output_class === 'REUSABLE_REMNANT';
        list.push({
          id: o.id,
          label: `${o.component_name ?? o.output_class}${o.material_code ? ` (${o.material_code})` : ''}`,
          geometry: o.geometry_json,
          fill: isComp ? '#6ee7b7' : isRem ? '#fdba74' : '#cbd5e1',
          stroke: isComp ? '#047857' : isRem ? '#c2410c' : '#475569',
          fillOpacity: isRem ? 0.55 : 0.78,
          highlighted: selectedOutId === o.id,
          onClick: () => setSelectedOutId((cur) => (cur === o.id ? null : o.id)),
        });
      }
      return list;
    }

    // Non-completed states (DRAFT, PLANNED, APPROVED, IN_PROGRESS, CANCELLED):
    // Render authoritative backend Shapely planned_preview polygons!
    const preview = op.planned_preview;
    if (!preview) return list;
    const isInvalid = !preview.valid;

    if (viewMode === 'combined' || viewMode === 'remnants' || viewMode === 'scrap') {
      preview.remnant_regions.forEach((r, idx) => {
        if (viewMode === 'remnants' && !r.is_usable_remnant) return;
        if (viewMode === 'scrap' && r.is_usable_remnant) return;
        list.push({
          id: `planned-rem-${idx}`,
          label: r.is_usable_remnant
            ? `Planned Remnant (${r.area_mm2} mm²)`
            : `Planned Scrap (${r.area_mm2} mm²)`,
          geometry: r.geometry_json,
          fill: r.is_usable_remnant ? '#fed7aa' : '#cbd5e1',
          stroke: r.is_usable_remnant ? '#c2410c' : '#475569',
          fillOpacity: r.is_usable_remnant ? 0.42 : 0.55,
          strokeDasharray: '12,6',
        });
      });
    }

    if (viewMode === 'combined' || viewMode === 'components') {
      preview.placed_summary.forEach((ps, idx) => {
        const pid = `planned-${idx}`;
        const errHit =
          isInvalid &&
          preview.errors.some((e) => e.toLowerCase().includes(ps.name.trim().toLowerCase()));
        list.push({
          id: pid,
          label: `${ps.name} (${ps.shape_type}, ${ps.area_mm2} mm²)`,
          geometry: ps.geometry_json,
          fill: errHit ? '#fecaca' : '#6ee7b7',
          stroke: errHit ? '#dc2626' : '#047857',
          fillOpacity: 0.78,
          highlighted: selectedOutId === pid,
          onClick: () => setSelectedOutId((cur) => (cur === pid ? null : pid)),
        });
      });
    }
    return list;
  }, [op, viewMode, selectedOutId]);

  if (q.isLoading) return <p className="text-sm text-ink-muted">Loading cutting operation…</p>;
  if (q.isError || !op) {
    return (
      <div className="rounded border border-red-300 bg-red-50 p-4 text-sm text-red-900">
        Cutting operation not found.
      </div>
    );
  }

  const wfStep =
    op.status === 'CANCELLED'
      ? -1
      : op.status === 'COMPLETED'
        ? 7
        : op.status === 'IN_PROGRESS' || op.status === 'APPROVED'
          ? 6
          : op.status === 'PLANNED'
            ? 5
            : 4;

  const canEdit =
    hasPermission('cutting.plan') && (op.status === 'DRAFT' || op.status === 'PLANNED');
  const approveDisabled = Boolean(op.planned_preview && !op.planned_preview.valid);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="font-mono text-xl font-bold text-navy">{op.code}</h1>
            <StatusBadge
              tone={op.status === 'COMPLETED' ? 'ok' : op.status === 'CANCELLED' ? 'err' : 'warn'}
            >
              {op.status}
            </StatusBadge>
            {op.is_demo && <StatusBadge tone="warn">Sample</StatusBadge>}
          </div>
          <p className="mt-0.5 text-xs text-ink-muted">
            {hasPermission('cutting.read') && hasPermission('inventory.read') && hasPermission('assemblies.read') && (
              <Link className="mr-3 text-sm font-semibold text-accent hover:underline" to={'/manufacturing/history-flow?search=' + encodeURIComponent(op.code)}>Production history →</Link>
            )}
            {op.title} · {op.cutting_method.replace(/_/g, ' ')} · Layout:{' '}
            {op.layout_status.replace(/_/g, ' ')}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {canEdit && (
            <Link
              to={`/manufacturing/cutting/new?opId=${encodeURIComponent(op.id)}`}
              className="inline-flex items-center gap-1 rounded border border-navy bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
            >
              <Pencil className="h-3.5 w-3.5" /> Edit Cutting Plan
            </Link>
          )}
          {op.input_material_item_id && (
            <Link
              to={`/traceability?rootType=MATERIAL_ITEM&rootId=${op.input_material_item_id}&direction=forward`}
              className="rounded border border-steel-strong bg-white px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
            >
              View Genealogy
            </Link>
          )}
          {hasPermission('cutting.approve') && op.status === 'PLANNED' && (
            <button
              type="button"
              disabled={approveDisabled || approveMut.isPending}
              title={
                approveDisabled
                  ? 'Fix geometry validation errors before approving'
                  : 'Approve cutting plan for execution'
              }
              onClick={() => approveMut.mutate()}
              className="rounded bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Approve Plan
            </button>
          )}
          {hasPermission('cutting.cancel') &&
            op.status !== 'COMPLETED' &&
            op.status !== 'CANCELLED' && (
              <button
                type="button"
                disabled={cancelMut.isPending}
                onClick={() => {
                  setCancelErr(null);
                  setShowCancelModal(true);
                }}
                className="rounded border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold text-red-800 hover:bg-red-50 disabled:opacity-50"
              >
                Cancel
              </button>
            )}
        </div>
      </div>

      {/* Workflow Progress Bar */}
      <nav aria-label="Cutting operation progress" className="overflow-x-auto rounded border border-steel-line bg-white p-2">
        <ol className="flex min-w-max items-center gap-1.5 text-[11px]">
          {WORKFLOW_STEPS.map((label, idx) => {
            const done = wfStep >= 0 && (idx < wfStep || op.status === 'COMPLETED');
            const active = wfStep >= 0 && idx === wfStep && op.status !== 'COMPLETED';
            return (
              <li key={label} className="flex items-center gap-1.5">
                <span
                  className={`inline-flex items-center gap-1 rounded px-2 py-1 font-semibold ${
                    done
                      ? 'bg-emerald-50 text-emerald-900'
                      : active
                        ? 'bg-navy text-white'
                        : 'bg-steel/40 text-ink-muted'
                  }`}
                >
                  <span className="font-mono text-[10px]">{idx + 1}.</span>
                  {label}
                </span>
                {idx < WORKFLOW_STEPS.length - 1 && (
                  <ChevronRight className="h-3 w-3 text-ink-muted" />
                )}
              </li>
            );
          })}
        </ol>
      </nav>

      {msg && (
        <div className="rounded border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-900">
          {msg}
        </div>
      )}
      {err && (
        <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900">
          {err}
        </div>
      )}

      {/* Lifecycle preview notice */}
      {!isCompleted && (
        <div
          className={`rounded border p-2.5 text-xs ${
            op.status === 'CANCELLED'
              ? 'border-red-200 bg-red-50 text-red-900'
              : op.planned_preview && !op.planned_preview.valid
                ? 'border-amber-300 bg-amber-50 text-amber-950'
                : 'border-blue-200 bg-blue-50 text-blue-950'
          }`}
        >
          {op.status === 'DRAFT' && (
            <>
              <strong>DRAFT — Planned Preview:</strong> Showing saved component placements
              {op.planned_preview && !op.planned_preview.valid
                ? ' (contains geometry validation issues — click Edit Cutting Plan to resolve).'
                : '.'}
            </>
          )}
          {op.status === 'PLANNED' && (
            <>
              <strong>PLANNED — Validated Layout Preview:</strong> Geometry validated by backend
              Shapely. Ready for approval; inventory has not been consumed yet.
            </>
          )}
          {op.status === 'APPROVED' && (
            <>
              <strong>APPROVED — Ready for Cutting:</strong> Showing approved cutting layout. Complete
              cutting below to atomically create outputs, remnants, and genealogy.
            </>
          )}
          {op.status === 'IN_PROGRESS' && (
            <>
              <strong>IN PROGRESS:</strong> Showing approved cutting layout while execution is
              underway.
            </>
          )}
          {op.status === 'CANCELLED' && (
            <>
              <strong>CANCELLED — Historical Planned Geometry:</strong>{' '}
              {op.cancelled_reason ?? 'Operation cancelled.'} Original planned layout is preserved
              read-only below.
            </>
          )}
          {showPlannedGeometry && op.planned_preview && op.planned_preview.errors.length > 0 && (
            <ul className="mt-1 list-inside list-disc text-[11px]">
              {op.planned_preview.errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {isCompleted && Math.abs(Number(op.discrepancy_area_mm2)) > 1 && (
        <div role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
          Area review required. The stored cutting balance differs by {Math.abs(Number(op.discrepancy_area_mm2))} mm².
          Check the original drawing before relying on the recorded yield.
        </div>
      )}
      {/* Separate percentages: Utilization, Reusable Remnant, Scrap, Process Loss */}
      <div className="grid gap-3 text-xs md:grid-cols-5">
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[10px] font-semibold uppercase text-ink-muted">Source Sheet</div>
          <div className="mt-1 font-mono font-bold text-navy">
            {op.input_material_item_id ? (
              <Link
                to={`/inventory/items/${op.input_material_item_id}`}
                className="text-accent hover:underline"
              >
                {op.input_material_code ?? '—'}
              </Link>
            ) : (
              (op.input_material_code ?? '—')
            )}
          </div>
          <div className="text-[10px] text-ink-muted">
            {op.input_grade_name} · {op.input_batch_code}
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[10px] font-semibold uppercase text-emerald-800">
            Material Utilization
          </div>
          <div className="mt-1 font-mono text-lg font-bold text-emerald-800">
            {op.utilization_pct
              ? `${op.utilization_pct}%`
              : pct(op.component_output_area_mm2, op.input_area_mm2)}
          </div>
          <div className="font-mono text-[10px] text-ink-muted">
            {op.component_output_area_mm2 ?? op.planned_preview?.component_area_mm2 ?? '0'} mm²
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[10px] font-semibold uppercase text-orange-800">
            Reusable Remnant
          </div>
          <div className="mt-1 font-mono text-lg font-bold text-orange-800">
            {pct(
              op.remnant_area_mm2 ?? op.planned_preview?.reusable_remnant_area_mm2,
              op.input_area_mm2 ?? op.planned_preview?.input_area_mm2,
            )}
          </div>
          <div className="font-mono text-[10px] text-ink-muted">
            {op.remnant_area_mm2 ?? op.planned_preview?.reusable_remnant_area_mm2 ?? '0'} mm²
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[10px] font-semibold uppercase text-slate-600">Scrap</div>
          <div className="mt-1 font-mono text-lg font-bold text-slate-700">
            {pct(
              op.scrap_area_mm2 ?? op.planned_preview?.scrap_area_mm2,
              op.input_area_mm2 ?? op.planned_preview?.input_area_mm2,
            )}
          </div>
          <div className="font-mono text-[10px] text-ink-muted">
            {op.scrap_area_mm2 ?? op.planned_preview?.scrap_area_mm2 ?? '0'} mm²
          </div>
        </div>
        <div className="rounded border border-steel-line bg-white p-3">
          <div className="text-[10px] font-semibold uppercase text-purple-800">
            Process Loss (Kerf)
          </div>
          <div className="mt-1 font-mono text-lg font-bold text-purple-800">
            {pct(
              op.process_loss_area_mm2 ?? op.planned_preview?.kerf_loss_area_mm2,
              op.input_area_mm2 ?? op.planned_preview?.input_area_mm2,
            )}
          </div>
          <div className="font-mono text-[10px] text-ink-muted">
            {op.process_loss_area_mm2 ?? op.planned_preview?.kerf_loss_area_mm2 ?? '0'} mm² (kerf{' '}
            {op.kerf_width_mm ?? '0'} mm)
          </div>
        </div>
      </div>

      {/* Completed / Planned Interactive Cutting Visualization */}
      <section className="space-y-2 rounded border border-steel-line bg-white p-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-1">
            {(
              [
                ['combined', 'Combined Layout'],
                ['original', 'Original Sheet'],
                ['components', 'Components'],
                ['remnants', 'Remaining Material'],
                ['scrap', 'Scrap'],
                ['kerf', 'Kerf Loss'],
              ] as Array<[CutViewMode, string]>
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setViewMode(key)}
                className={`rounded px-2.5 py-1 font-semibold ${
                  viewMode === key
                    ? 'bg-navy text-white'
                    : 'border border-steel-strong hover:bg-steel'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[10px]">
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#0f766e] bg-[#a7f3d0]" />{' '}
              Input / Sheet
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#047857] bg-[#6ee7b7]" />{' '}
              Component
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#c2410c] bg-[#fdba74]" />{' '}
              Remnant
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#475569] bg-[#cbd5e1]" />{' '}
              Scrap
            </span>
          </div>
        </div>

        {viewMode === 'kerf' && (
          <div className="rounded border border-purple-200 bg-purple-50 p-2.5 text-xs text-purple-950">
            <strong>Theoretical Kerf Allowance Loss:</strong>{' '}
            {op.process_loss_area_mm2 ?? op.planned_preview?.kerf_loss_area_mm2 ?? '0'} mm² (
            {pct(
              op.process_loss_area_mm2 ?? op.planned_preview?.kerf_loss_area_mm2,
              op.input_area_mm2 ?? op.planned_preview?.input_area_mm2,
            )}{' '}
            of input sheet area · kerf width {op.kerf_width_mm ?? '0'} mm). Modeled via{' '}
            <code>NOMINAL_OUTWARD_HALF_KERF</code> pre-CAM boundary buffering (not a CNC toolpath).
          </div>
        )}

        <EngineeringGeometryViewer
          title={`${op.code} — ${viewMode.toUpperCase()}${isCompleted ? '' : ' (PLANNED)'}`}
          subtitle={op.input_dimensions_label ?? undefined}
          geometryJson={
            viewMode === 'original' || viewMode === 'combined' || viewMode === 'kerf'
              ? op.input_geometry_json
              : null
          }
          overlays={overlays}
          shapeType={op.input_shape_type ?? ''}
          lengthMm={op.input_length_mm}
          widthMm={op.input_width_mm}
          diameterMm={op.input_diameter_mm}
          thicknessMm={op.input_thickness_mm}
          gradeName={op.input_grade_name}
          areaMm2={op.input_area_mm2}
          weightKg={op.input_weight_kg}
          heightClass="h-80"
          emptyNote={
            viewMode === 'scrap'
              ? 'No discrete scrap polygons recorded for this operation.'
              : 'No persisted geometry available for this layer.'
          }
        />
      </section>

      {/* Execute / Complete panel */}
      {hasPermission('cutting.execute') &&
        (op.status === 'APPROVED' || op.status === 'IN_PROGRESS') && (
          <section className="space-y-3 rounded border border-emerald-300 bg-emerald-50/40 p-4 text-xs">
            <h2 className="font-bold text-navy">
              Complete Cutting Execution (Atomic Inventory Transformation)
            </h2>
            <div className="grid gap-3 md:grid-cols-3">
              <select
                aria-label="Output Warehouse"
                value={compWhId}
                onChange={(e) => {
                  setCompWhId(e.target.value);
                  setCompLocId('');
                  if (!remWhId) setRemLocId('');
                  setScrapLocId('');
                }}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
              >
                <option value="">Select Component Warehouse…</option>
                {(whQ.data?.items ?? []).map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.code} — {w.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Component Destination Location"
                value={compLocId}
                onChange={(e) => setCompLocId(e.target.value)}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
              >
                <option value="">Component Destination Location…</option>
                {(locQ.data?.items ?? []).map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Scrap Location"
                value={scrapLocId}
                onChange={(e) => setScrapLocId(e.target.value)}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
              >
                <option value="">Scrap Location (optional)…</option>
                {(locQ.data?.items ?? []).map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Remnant Warehouse"
                value={remWhId}
                onChange={(e) => {
                  setRemWhId(e.target.value);
                  setRemLocId('');
                }}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5"
              >
                <option value="">Remnant Warehouse (default same)…</option>
                {(whQ.data?.items ?? []).map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.code} — {w.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Remnant Destination Location"
                value={remLocId}
                onChange={(e) => setRemLocId(e.target.value)}
                className="rounded border border-steel-strong bg-white px-2.5 py-1.5 md:col-span-2"
              >
                <option value="">Remnant Location (default same as component)…</option>
                {((remWhId ? remLocQ.data?.items : locQ.data?.items) ?? []).map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.code} — {l.name}
                  </option>
                ))}
              </select>
            </div>
            {(whQ.isError || locQ.isError || remLocQ.isError) && (
              <p role="alert" className="text-[11px] text-red-700">
                Unable to load warehouses or storage locations.
              </p>
            )}
            <button
              type="button"
              disabled={!compWhId || !compLocId || completeMut.isPending}
              onClick={() => completeMut.mutate()}
              className="rounded bg-navy px-4 py-2 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
            >
              {completeMut.isPending ? 'Executing…' : 'Complete Cutting & Generate Outputs'}
            </button>
          </section>
        )}

      {/* Planned components table (for DRAFT / PLANNED / APPROVED / IN_PROGRESS / CANCELLED) */}
      {!isCompleted && rawPlacements.length > 0 && (
        <section className="overflow-x-auto rounded border border-steel-line bg-white">
          <div className="border-b border-steel-line px-3 py-2 text-[11px] font-semibold text-navy">
            Saved Planned Components ({rawPlacements.length}) — click any row to highlight it on the
            drawing above.
          </div>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
              <tr>
                <th className="px-3 py-2">#</th>
                <th className="px-3 py-2">Component Name</th>
                <th className="px-3 py-2">Shape</th>
                <th className="px-3 py-2">Dimensions</th>
                <th className="px-3 py-2">X / Y (mm)</th>
                <th className="px-3 py-2">Rotation (°)</th>
                <th className="px-3 py-2">Analytical Area (mm²)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-steel-line">
              {rawPlacements.map((p, idx) => {
                const pid = `planned-${idx}`;
                const ps = op.planned_preview?.placed_summary[idx];
                const isSel = selectedOutId === pid;
                return (
                  <tr
                    key={pid}
                    onClick={() => setSelectedOutId((cur) => (cur === pid ? null : pid))}
                    className={`cursor-pointer ${isSel ? 'bg-blue-50 ring-1 ring-inset ring-blue-500' : 'hover:bg-steel/20'}`}
                  >
                    <td className="px-3 py-2 font-mono">{idx + 1}</td>
                    <td className="px-3 py-2 font-semibold text-navy">
                      {String(p.name ?? `Part #${idx + 1}`)}
                    </td>
                    <td className="px-3 py-2">{String(p.shape_type ?? '—')}</td>
                    <td className="px-3 py-2 font-mono">{formatPlacementDims(p)}</td>
                    <td className="px-3 py-2 font-mono">
                      ({String(p.x_mm ?? 0)}, {String(p.y_mm ?? 0)})
                    </td>
                    <td className="px-3 py-2 font-mono">{String(p.rotation_deg ?? 0)}°</td>
                    <td className="px-3 py-2 font-mono">{ps?.area_mm2 ?? '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}

      {/* Completed outputs table (click row to highlight on drawing!) */}
      {op.outputs.length > 0 && (
        <section className="overflow-x-auto rounded border border-steel-line bg-white">
          <div className="border-b border-steel-line px-3 py-2 text-[11px] text-ink-muted">
            Click any component or remnant row to highlight it on the drawing above.
          </div>
          <table className="w-full text-left text-xs">
            <thead className="border-b border-steel-line bg-steel/60 text-[11px] uppercase text-ink-muted">
              <tr>
                <th className="px-3 py-2">Class</th>
                <th className="px-3 py-2">Material ID</th>
                <th className="px-3 py-2">Component / Label</th>
                <th className="px-3 py-2">Area (mm²)</th>
                <th className="px-3 py-2">Est. Weight (kg)</th>
                {hasPermission('financial.read') && <th className="px-3 py-2">Allocated Cost</th>}
                <th className="px-3 py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-steel-line">
              {op.outputs.map((o) => {
                const isSel = selectedOutId === o.id;
                return (
                  <tr
                    key={o.id}
                    onClick={() =>
                      o.geometry_json && setSelectedOutId((cur) => (cur === o.id ? null : o.id))
                    }
                    className={`${o.geometry_json ? 'cursor-pointer' : ''} ${isSel ? 'bg-blue-50 ring-1 ring-inset ring-blue-500' : 'hover:bg-steel/20'}`}
                  >
                    <td className="px-3 py-2 font-semibold">{o.output_class.replace(/_/g, ' ')}</td>
                    <td className="px-3 py-2 font-mono font-bold text-navy">
                      {o.material_code ?? '—'}
                    </td>
                    <td className="px-3 py-2">{o.component_name ?? '—'}</td>
                    <td className="px-3 py-2 font-mono">{o.output_area_mm2 ?? '—'}</td>
                    <td className="px-3 py-2 font-mono">{o.output_weight_kg ?? '—'}</td>
                    {hasPermission('financial.read') && (
                      <td className="px-3 py-2 font-mono">
                        {o.allocated_cost_inr !== null ? formatINR(o.allocated_cost_inr) : 'Unknown'}
                      </td>
                    )}
                    <td className="px-3 py-2 text-right" onClick={(e) => e.stopPropagation()}>
                      {o.material_item_id && (
                        <div className="flex justify-end gap-1.5">
                          <Link
                            to={`/inventory/items/${o.material_item_id}`}
                            className="rounded border border-steel-strong px-2 py-0.5 text-[10px] hover:bg-steel"
                          >
                            Open
                          </Link>
                          <Link
                            to={`/identify/codes?targetType=MATERIAL_ITEM&targetId=${o.material_item_id}`}
                            className="rounded border border-navy px-2 py-0.5 text-[10px] text-navy hover:bg-steel"
                          >
                            QR Code
                          </Link>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}

      {showCancelModal && (
        <ReasonPromptModal
          title={`Cancel ${op.code}`}
          description="Cancelled cutting plans remain preserved read-only for audit and historical reference."
          confirmLabel="Cancel Operation"
          confirmVariant="danger"
          minLength={3}
          submitting={cancelMut.isPending}
          error={cancelErr}
          onClose={() => {
            setShowCancelModal(false);
            setCancelErr(null);
          }}
          onConfirm={(reason) => cancelMut.mutate(reason)}
        />
      )}
    </div>
  );
}
