import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  Download,
  FolderOpen,
  Play,
  Plus,
  Scissors,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { fetchEligibleMaterials } from '../api/cutting';
import {
  createCuttingOpsFromNesting,
  exportNestingDxf,
  fetchComponentDesigns,
  fetchDrawingDetail,
  fetchDrawings,
  fetchNestingJobDetail,
  fetchNestingJobs,
  recommendRemnants,
  runNestingJob,
  type NestingCandidateDTO,
  type NestingRunResponseDTO,
  type RemnantRecommendationDTO,
} from '../api/engineering';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatINR, formatNumber } from '../utils/format';

interface StockItemRow {
  id: string;
  material_item_id?: string;
  label: string;
  shape_type: string;
  length_mm?: number;
  width_mm?: number;
  diameter_mm?: number;
  geometry_json?: Record<string, unknown> | null;
}

interface PartInputRow {
  id: string;
  label: string;
  shape_type: 'RECTANGLE' | 'CIRCLE' | 'RING' | 'TRIANGLE' | 'HEXAGON' | 'DXF';
  length_mm: number;
  width_mm: number;
  diameter_mm: number;
  inner_diameter_mm: number;
  base_mm: number;
  height_mm: number;
  quantity: number;
  geometry_json?: Record<string, unknown> | null;
  drawing_revision_id?: string | null;
}

function polyToPath(coords: number[][], h: number): string {
  return (
    coords
      .map((p, i) => `${i === 0 ? 'M' : 'L'}${(p[0] ?? 0).toFixed(2)},${(h - (p[1] ?? 0)).toFixed(2)}`)
      .join(' ') + ' Z'
  );
}

function SheetPreviewSvg({ cand, sheetIdx }: { cand: NestingCandidateDTO; sheetIdx: number }) {
  const sheet = cand.sheets[sheetIdx];
  if (!sheet) return null;
  const stockCoords = (sheet.stock_geojson.coordinates as number[][][])[0] ?? [];
  const xs = stockCoords.map((p) => p[0] ?? 0);
  const ys = stockCoords.map((p) => p[1] ?? 0);
  const maxX = Math.max(...xs, 100);
  const maxY = Math.max(...ys, 100);
  const placements = cand.placements.filter((p) => p.sheet_index === sheetIdx);
  const pad = Math.max(maxX, maxY) * 0.04;

  return (
    <svg
      viewBox={`${-pad} ${-pad} ${maxX + pad * 2} ${maxY + pad * 2}`}
      className="block max-h-[380px] w-full rounded border border-steel-line bg-[#f8fafc]"
    >
      <path
        d={polyToPath(stockCoords, maxY)}
        fill="#fef3c7"
        stroke="#475569"
        strokeWidth={Math.max(maxX, maxY) * 0.004}
      />
      {(sheet.stock_geojson.coordinates as number[][][]).slice(1).map((hole, i) => (
        <path
          key={`sh-${i}`}
          d={polyToPath(hole, maxY)}
          fill="#f8fafc"
          stroke="#94a3b8"
          strokeWidth={Math.max(maxX, maxY) * 0.003}
          strokeDasharray="6 4"
        />
      ))}
      {placements.map((pl, idx) => {
        const rings = pl.polygon_geojson.coordinates as number[][][];
        const outer = rings[0] ?? [];
        return (
          <g key={`${pl.label}-${idx}`}>
            <path
              d={polyToPath(outer, maxY)}
              fill="#10b981"
              fillOpacity={0.72}
              stroke="#065f46"
              strokeWidth={Math.max(maxX, maxY) * 0.003}
            />
            {rings.slice(1).map((h, hi) => (
              <path
                key={`ph-${hi}`}
                d={polyToPath(h, maxY)}
                fill="#fef3c7"
                stroke="#065f46"
                strokeWidth={Math.max(maxX, maxY) * 0.002}
              />
            ))}
          </g>
        );
      })}
    </svg>
  );
}

export function NestingStudioPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [searchParams] = useSearchParams();

  const [invSearch, setInvSearch] = useState('');
  const [stocks, setStocks] = useState<StockItemRow[]>([]);
  const [parts, setParts] = useState<PartInputRow[]>([]);
  const [margin, setMargin] = useState(10);
  const [spacing, setSpacing] = useState(8);
  const [kerf, setKerf] = useState(1.5);
  const [allowHole, setAllowHole] = useState(true);

  const [recs, setRecs] = useState<RemnantRecommendationDTO[]>([]);
  const [recNotice, setRecNotice] = useState<string | null>(null);
  const [result, setResult] = useState<NestingRunResponseDTO | null>(null);
  const [selectedCandIdx, setSelectedCandIdx] = useState(0);
  const [selectedSheetIdx, setSelectedSheetIdx] = useState(0);
  const [createdOps, setCreatedOps] = useState<Array<{ id: string; code: string; status: string }>>([]);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const invQ = useQuery({
    queryKey: ['nesting-eligible-inv', orgId, invSearch],
    queryFn: () => fetchEligibleMaterials({ search: invSearch, eligibleOnly: true, page: 1, pageSize: 15 }),
  });
  const dwgQ = useQuery({
    queryKey: ['nesting-drawings', orgId],
    queryFn: () => fetchDrawings({ pageSize: 50 }),
    enabled: hasPermission('drawings.read'),
  });
  const compQ = useQuery({
    queryKey: ['nesting-components', orgId],
    queryFn: () => fetchComponentDesigns({ pageSize: 50 }),
    enabled: hasPermission('drawings.read'),
  });
  const jobsQ = useQuery({
    queryKey: ['nesting-jobs', orgId],
    queryFn: fetchNestingJobs,
  });

  // Hydrate DXF drawing or component design from URL query params (Send to Nesting)
  useEffect(() => {
    const drawingId = searchParams.get('drawingId');
    const componentId = searchParams.get('componentId');
    if (drawingId) {
      void fetchDrawingDetail(drawingId).then((dwg) => {
        const revId = searchParams.get('revisionId') ?? dwg.current_revision_id;
        const rev = (dwg.revisions ?? []).find((r) => r.id === revId) ?? dwg.current_revision;
        if (!rev || !rev.geometry_json) return;
        setParts((prev) =>
          prev.some((p) => p.drawing_revision_id === rev.id)
            ? prev
            : [
                ...prev,
                {
                  id: rev.id,
                  label: dwg.drawing_number,
                  shape_type: 'DXF',
                  length_mm: rev.bbox?.width_mm ?? 100,
                  width_mm: rev.bbox?.height_mm ?? 100,
                  diameter_mm: 0,
                  inner_diameter_mm: 0,
                  base_mm: 0,
                  height_mm: 0,
                  quantity: 1,
                  geometry_json: rev.geometry_json as unknown as Record<string, unknown>,
                  drawing_revision_id: rev.id,
                },
              ],
        );
        setMsg(`Loaded DXF drawing ${dwg.drawing_number} (${rev.revision_label}) into Nesting Studio.`);
      });
    } else if (componentId && compQ.data?.items) {
      const c = compQ.data.items.find((x) => x.id === componentId);
      if (c && c.geometry_json) {
        setParts((prev) =>
          prev.some((p) => p.id === c.id)
            ? prev
            : [
                ...prev,
                {
                  id: c.id,
                  label: c.code,
                  shape_type: 'DXF',
                  length_mm: Number(c.dimensions?.width_mm ?? 100),
                  width_mm: Number(c.dimensions?.height_mm ?? 100),
                  diameter_mm: 0,
                  inner_diameter_mm: 0,
                  base_mm: 0,
                  height_mm: 0,
                  quantity: 1,
                  geometry_json: c.geometry_json,
                  drawing_revision_id: c.drawing_revision_id,
                },
              ],
        );
        setMsg(`Loaded component ${c.code} (${c.name}) into Nesting Studio.`);
      }
    }
  }, [searchParams, compQ.data]);

  const recMut = useMutation({
    mutationFn: () =>
      recommendRemnants({
        parts,
        edge_margin_mm: margin,
        spacing_mm: spacing,
        kerf_mm: kerf,
      }),
    onSuccess: (res) => {
      setRecs(res.recommendations);
      setRecNotice(res.cost_policy_notice);
      setErr(null);
    },
    onError: (e: Error) => setErr(e.message),
  });

  const runMut = useMutation({
    mutationFn: () =>
      runNestingJob({
        title: `Auto Nest ${new Date().toLocaleDateString('en-IN')}`,
        mode: 'AUTO',
        stocks,
        parts,
        edge_margin_mm: margin,
        spacing_mm: spacing,
        kerf_mm: kerf,
        allow_part_in_hole: allowHole,
      }),
    onSuccess: (res) => {
      setResult(res);
      setSelectedCandIdx(0);
      setSelectedSheetIdx(0);
      setCreatedOps([]);
      setErr(null);
      setMsg(`Saved nesting plan ${res.code}.`);
      void qc.invalidateQueries({ queryKey: ['nesting-jobs'] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const reopenMut = useMutation({
    mutationFn: (jobId: string) => fetchNestingJobDetail(jobId),
    onSuccess: (job) => {
      setResult(job);
      setSelectedCandIdx(0);
      setSelectedSheetIdx(0);
      setCreatedOps([]);
      setMsg(`Reopened saved nesting plan ${job.code}.`);
    },
    onError: (e: Error) => setErr(e.message),
  });

  const createCutMut = useMutation({
    mutationFn: () => createCuttingOpsFromNesting(result?.id ?? '', selectedCandIdx, 'LASER'),
    onSuccess: (res) => {
      setCreatedOps(res.operations);
      setMsg(
        res.already_created
          ? 'Linked cutting operation(s) were already created for this nesting plan.'
          : `Created ${res.operations.length} linked draft cutting operation(s).`,
      );
      void qc.invalidateQueries({ queryKey: ['nesting-jobs'] });
    },
    onError: (e: Error) => setErr(e.message),
  });

  const activeCand = result?.candidates[selectedCandIdx] ?? null;

  const handleExportDxf = async () => {
    if (!activeCand) return;
    const stock = stocks[selectedSheetIdx] ?? stocks[0];
    if (!stock) return;
    const placements = activeCand.placements.filter((p) => p.sheet_index === selectedSheetIdx);
    const blob = await exportNestingDxf({
      stock: stock as unknown as Record<string, unknown>,
      placements,
      title: activeCand.label,
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `nesting_sheet_${selectedSheetIdx + 1}.dxf`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Automatic True-Shape Nesting</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Select real inventory sheets or remnants, import DXF drawings or components, get remnant recommendations, and create linked cutting operations.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={recMut.isPending || parts.length === 0}
            onClick={() => recMut.mutate()}
            className="inline-flex items-center gap-1.5 rounded border border-amber-500 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" /> {recMut.isPending ? 'Checking Remnants…' : 'Recommend Remnants'}
          </button>
          <button
            type="button"
            disabled={runMut.isPending || stocks.length === 0 || parts.length === 0}
            onClick={() => runMut.mutate()}
            className="inline-flex items-center gap-1.5 rounded bg-[#10b981] px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-600 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> {runMut.isPending ? 'Optimizing…' : 'Run & Save Nesting'}
          </button>
        </div>
      </div>

      {err && <div role="alert" className="rounded border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-900">{err}</div>}
      {msg && <div className="rounded border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{msg}</div>}

      {/* Remnant Recommendation Results */}
      {recs.length > 0 && (
        <section className="rounded-md border border-amber-300 bg-amber-50/70 p-3 text-xs">
          <div className="mb-2 font-semibold text-amber-950">Recommended Compatible Remnants (Geometric Fit Verified)</div>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            {recs.map((r) => (
              <div key={r.material_item_id} className="rounded border border-amber-200 bg-white p-2.5">
                <div className="flex items-center justify-between">
                  <span className="font-mono font-bold text-navy">{r.code}</span>
                  <StatusBadge tone={r.full_fit ? 'ok' : 'warn'}>{r.full_fit ? 'FULL FIT' : 'PARTIAL'}</StatusBadge>
                </div>
                <div className="mt-1 text-[11px] text-ink-muted">{r.grade_name} · {r.thickness_mm ?? '—'} mm · {r.age_days}d old</div>
                <div className="mt-1 font-mono text-[11px] font-semibold text-[#065f46]">
                  {r.utilization_pct}% util · {r.placed_count} placed
                  {r.proportional_allocated_cost_inr ? ` · ${formatINR(r.proportional_allocated_cost_inr)}` : ''}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    if (!stocks.some((s) => s.material_item_id === r.material_item_id)) {
                      setStocks((prev) => [
                        ...prev,
                        { id: r.material_item_id, material_item_id: r.material_item_id, label: r.code, shape_type: 'REUSABLE_REMNANT' },
                      ]);
                    }
                    setMsg(`Added remnant ${r.code} to nesting stock.`);
                  }}
                  className="mt-2 w-full rounded bg-navy px-2 py-1 text-[11px] font-semibold text-white hover:bg-navy-hover"
                >
                  Use This Remnant
                </button>
              </div>
            ))}
          </div>
          {recNotice && <p className="mt-1.5 text-[10px] text-amber-900">{recNotice}</p>}
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left: Real Inventory Stock + DXF/Component Parts */}
        <section className="space-y-3 rounded-md border border-steel-line bg-white p-3.5 text-xs dark:border-slate-700 dark:bg-slate-900 lg:col-span-4">
          <div>
            <h2 className="font-semibold text-navy dark:text-white">1. Eligible Inventory Sheets &amp; Remnants</h2>
            <input
              placeholder="Search material ID, grade, remnant…"
              value={invSearch}
              onChange={(e) => setInvSearch(e.target.value)}
              className="mt-1.5 w-full rounded border border-steel-strong px-2 py-1"
            />
            <div className="mt-1.5 max-h-36 overflow-y-auto divide-y divide-steel-bg rounded border border-steel-line">
              {(invQ.data?.items ?? []).map((item) => (
                <div key={item.id} className="flex items-center justify-between gap-2 px-2 py-1.5">
                  <div className="min-w-0">
                    <div className="font-mono font-semibold text-navy">{item.code}</div>
                    <div className="truncate text-[10px] text-ink-muted">
                      {item.grade_name} · {item.shape_type} · {item.thickness_mm ?? '—'} mm
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      if (!stocks.some((s) => s.material_item_id === item.id)) {
                        setStocks((prev) => [
                          ...prev,
                          {
                            id: item.id,
                            material_item_id: item.id,
                            label: item.code,
                            shape_type: item.shape_type,
                            length_mm: item.length_mm ? Number(item.length_mm) : undefined,
                            width_mm: item.width_mm ? Number(item.width_mm) : undefined,
                            diameter_mm: item.diameter_mm ? Number(item.diameter_mm) : undefined,
                            geometry_json: item.geometry_json as Record<string, unknown> | null,
                          },
                        ]);
                      }
                    }}
                    className="shrink-0 rounded border border-steel-strong px-1.5 py-0.5 text-[10px] font-semibold text-navy hover:bg-steel-bg"
                  >
                    + Add
                  </button>
                </div>
              ))}
            </div>
            {stocks.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {stocks.map((s, idx) => (
                  <span key={`${s.id}-${idx}`} className="inline-flex items-center gap-1 rounded bg-emerald-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-900">
                    {s.label}
                    <button type="button" onClick={() => setStocks((prev) => prev.filter((_, j) => j !== idx))}>×</button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-3 gap-2 border-t border-steel-bg pt-2.5">
            <label className="block"><span className="font-semibold">Margin</span><input type="number" min={0} value={margin} onChange={(e) => setMargin(Number(e.target.value))} className="mt-0.5 w-full rounded border px-1.5 py-1" /></label>
            <label className="block"><span className="font-semibold">Spacing</span><input type="number" min={0} value={spacing} onChange={(e) => setSpacing(Number(e.target.value))} className="mt-0.5 w-full rounded border px-1.5 py-1" /></label>
            <label className="block"><span className="font-semibold">Kerf</span><input type="number" step="0.1" min={0} value={kerf} onChange={(e) => setKerf(Number(e.target.value))} className="mt-0.5 w-full rounded border px-1.5 py-1" /></label>
            <label className="col-span-3 flex items-center gap-1.5 font-medium">
              <input type="checkbox" checked={allowHole} onChange={(e) => setAllowHole(e.target.checked)} /> Allow part-in-hole nesting
            </label>
          </div>

          <div className="space-y-2 border-t border-steel-bg pt-2.5">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-navy dark:text-white">2. Parts (DXF / Shape)</h2>
              <button
                type="button"
                onClick={() =>
                  setParts((prev) => [
                    ...prev,
                    { id: `P${prev.length + 1}`, label: `Part ${prev.length + 1}`, shape_type: 'RECTANGLE', length_mm: 200, width_mm: 120, diameter_mm: 120, inner_diameter_mm: 60, base_mm: 120, height_mm: 100, quantity: 1 },
                  ])
                }
                className="inline-flex items-center gap-1 rounded border border-steel-strong px-2 py-0.5 text-[10px] font-semibold text-navy hover:bg-steel-bg"
              >
                <Plus className="h-3 w-3" /> Add Shape
              </button>
            </div>
            {(dwgQ.data?.items ?? []).length > 0 && (
              <select
                value=""
                onChange={(e) => {
                  const id = e.target.value;
                  if (!id) return;
                  void fetchDrawingDetail(id).then((dwg) => {
                    const rev = dwg.current_revision;
                    if (!rev || !rev.geometry_json) return;
                    setParts((prev) => [
                      ...prev,
                      { id: rev.id, label: dwg.drawing_number, shape_type: 'DXF', length_mm: rev.bbox?.width_mm ?? 100, width_mm: rev.bbox?.height_mm ?? 100, diameter_mm: 0, inner_diameter_mm: 0, base_mm: 0, height_mm: 0, quantity: 1, geometry_json: rev.geometry_json as unknown as Record<string, unknown>, drawing_revision_id: rev.id },
                    ]);
                  });
                }}
                className="w-full rounded border border-steel-strong bg-white px-2 py-1 text-[11px]"
              >
                <option value="">+ Add from DXF Drawing Library…</option>
                {(dwgQ.data?.items ?? []).filter((d) => d.current_revision?.is_valid_for_cutting).map((d) => (
                  <option key={d.id} value={d.id}>{d.drawing_number} — {d.title}</option>
                ))}
              </select>
            )}
            <div className="space-y-1.5">
              {parts.map((p, i) => (
                <div key={i} className="flex items-center gap-1.5 rounded border border-steel-line p-1.5">
                  <input value={p.label} onChange={(e) => setParts((prev) => prev.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} className="w-24 rounded border px-1 py-0.5 font-semibold" />
                  <span className="rounded bg-steel px-1 py-0.5 text-[10px] font-mono">{p.shape_type}</span>
                  <input type="number" min={1} max={50} value={p.quantity} onChange={(e) => setParts((prev) => prev.map((x, j) => (j === i ? { ...x, quantity: Number(e.target.value) } : x)))} className="w-12 rounded border px-1 py-0.5" title="Qty" />
                  <button type="button" onClick={() => setParts((prev) => prev.filter((_, j) => j !== i))} className="ml-auto text-status-err">
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
              {parts.length === 0 && (
                <div className="py-2 text-center text-[11px] text-ink-muted">Add a DXF drawing, component, or manual shape.</div>
              )}
            </div>
          </div>

          {/* Saved Nesting Plans */}
          {(jobsQ.data?.items ?? []).length > 0 && (
            <div className="space-y-1 border-t border-steel-bg pt-2.5">
              <div className="flex items-center gap-1 font-semibold text-navy dark:text-white"><FolderOpen className="h-3.5 w-3.5" /> Saved Nesting Plans</div>
              <div className="max-h-36 space-y-1 overflow-y-auto">
                {(jobsQ.data?.items ?? []).map((j) => (
                  <button
                    key={j.id}
                    type="button"
                    onClick={() => reopenMut.mutate(j.id)}
                    className="flex w-full items-center justify-between rounded border border-steel-line px-2 py-1 text-left text-[11px] hover:bg-steel-bg"
                  >
                    <span className="font-mono font-semibold text-navy">{j.code}</span>
                    <span className="text-ink-muted">{j.best_utilization_pct ?? '0'}% · {j.sheets_used} sht</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>

        {/* Right: Results, Strategy Comparison & Create Cutting Operations */}
        <section className="space-y-3 rounded-md border border-steel-line bg-white p-4 text-xs dark:border-slate-700 dark:bg-slate-900 lg:col-span-8">
          {!result || !activeCand ? (
            <div className="py-24 text-center text-sm text-ink-muted">
              Select at least one eligible inventory sheet or remnant and add parts, then click <strong>Run &amp; Save Nesting</strong> (or reopen a saved plan on the left).
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-mono font-bold text-navy dark:text-white">{result.code}</span>{' '}
                  <StatusBadge tone={result.status === 'COMPLETED' ? 'ok' : 'warn'}>{result.status}</StatusBadge>
                  <span className="ml-2 text-ink-muted">{result.execution_ms} ms</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button type="button" onClick={() => void handleExportDxf()} className="inline-flex items-center gap-1 rounded border border-steel-strong px-2.5 py-1 font-semibold text-navy hover:bg-steel-bg">
                    <Download className="h-3.5 w-3.5" /> Export DXF
                  </button>
                  <Link
                    to={`/commercial/costing?nestingJobId=${encodeURIComponent(result.id)}&candidateIndex=${selectedCandIdx}`}
                    className="inline-flex items-center gap-1 rounded border border-[#10b981] bg-emerald-50 px-2.5 py-1 font-semibold text-emerald-900 hover:bg-emerald-100"
                  >
                    Calculate Cost
                  </Link>
                  {hasPermission('cutting.create') && (
                    <button
                      type="button"
                      disabled={createCutMut.isPending}
                      onClick={() => createCutMut.mutate()}
                      className="inline-flex items-center gap-1 rounded bg-navy px-3 py-1 font-semibold text-white hover:bg-navy-hover disabled:opacity-50"
                    >
                      <Scissors className="h-3.5 w-3.5" /> Create Cutting Operation(s)
                    </button>
                  )}
                </div>
              </div>

              {createdOps.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 rounded border border-emerald-300 bg-emerald-50 p-2.5 text-xs text-emerald-950">
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-[#10b981]" />
                  <span>Linked cutting operation(s):</span>
                  {createdOps.map((op) => (
                    <Link key={op.id} to={`/manufacturing/cutting/${op.id}`} className="rounded bg-white px-2 py-0.5 font-mono font-semibold text-accent underline">
                      {op.code} ({op.status})
                    </Link>
                  ))}
                </div>
              )}

              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {result.candidates.map((c, idx) => (
                  <button
                    key={c.strategy}
                    type="button"
                    onClick={() => {
                      setSelectedCandIdx(idx);
                      setSelectedSheetIdx(0);
                    }}
                    className={`rounded border p-2 text-left transition-colors ${
                      idx === selectedCandIdx ? 'border-[#10b981] bg-emerald-50' : 'border-steel-line hover:bg-steel-bg'
                    }`}
                  >
                    <div className="truncate font-semibold text-navy">{c.strategy.replace('_', ' ')}</div>
                    <div className="mt-0.5 font-mono text-sm font-bold text-[#065f46]">{c.utilization_pct}% util</div>
                    <div className="text-[11px] text-ink-muted">{c.placed_count} placed · {c.sheets_used} sheet(s)</div>
                  </button>
                ))}
              </div>

              {activeCand.sheets.length > 1 && (
                <div className="flex flex-wrap gap-1.5">
                  {activeCand.sheets.map((s, si) => (
                    <button key={si} type="button" onClick={() => setSelectedSheetIdx(si)} className={`rounded px-2.5 py-1 font-semibold ${si === selectedSheetIdx ? 'bg-navy text-white' : 'bg-steel-bg text-ink-muted'}`}>
                      {s.stock_label} ({s.utilization_pct}%)
                    </button>
                  ))}
                </div>
              )}

              <SheetPreviewSvg cand={activeCand} sheetIdx={selectedSheetIdx} />

              <div className="grid grid-cols-3 gap-2 font-mono text-xs">
                <div className="rounded bg-steel-bg p-2"><div className="font-sans text-[10px] uppercase text-ink-muted">Parts Area</div><div className="font-semibold text-navy">{formatNumber(activeCand.total_parts_area_mm2)} mm²</div></div>
                <div className="rounded bg-steel-bg p-2"><div className="font-sans text-[10px] uppercase text-ink-muted">Remaining Area</div><div className="font-semibold text-navy">{formatNumber(activeCand.total_remaining_area_mm2)} mm²</div></div>
                <div className="rounded bg-steel-bg p-2"><div className="font-sans text-[10px] uppercase text-ink-muted">Unplaced</div><div className="font-semibold text-navy">{activeCand.unplaced_count}</div></div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

export default NestingStudioPage;
