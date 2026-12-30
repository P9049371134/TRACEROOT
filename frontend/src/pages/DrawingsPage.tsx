import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileCode2,
  Layers,
  Maximize2,
  Minimize2,
  RotateCcw,
  Upload,
  Wrench,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  approveDrawingRevision,
  drawingDownloadUrl,
  fetchDrawingDetail,
  fetchDrawings,
  reprocessRevision,
  uploadDrawingDxf,
  type DrawingRevisionDTO,
} from '../api/engineering';
import { PaginationBar } from '../components/PaginationBar';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import { formatIndianDate } from '../utils/factoryDate';
import { formatNumber } from '../utils/format';

function geojsonToSvgPaths(rev: DrawingRevisionDTO): {
  outers: string[];
  holes: string[];
  opens: string[];
  width: number;
  height: number;
} {
  const features = rev.geometry_json?.features ?? [];
  const w = rev.bbox?.width_mm ?? 100;
  const h = rev.bbox?.height_mm ?? 100;
  const outers: string[] = [];
  const holes: string[] = [];
  const opens: string[] = [];

  const ringToPath = (ring: number[][]) =>
    ring
      .map((p, idx) => `${idx === 0 ? 'M' : 'L'}${(p[0] ?? 0).toFixed(3)},${(h - (p[1] ?? 0)).toFixed(3)}`)
      .join(' ') + ' Z';

  for (const f of features) {
    const geom = f.geometry;
    if (!geom) continue;
    if (geom.type === 'Polygon') {
      const coords = geom.coordinates as number[][][];
      if (coords[0]) outers.push(ringToPath(coords[0]));
      for (const inner of coords.slice(1)) holes.push(ringToPath(inner));
    } else if (geom.type === 'LineString') {
      const coords = geom.coordinates as number[][];
      opens.push(
        coords
          .map((p, idx) => `${idx === 0 ? 'M' : 'L'}${(p[0] ?? 0).toFixed(3)},${(h - (p[1] ?? 0)).toFixed(3)}`)
          .join(' '),
      );
    }
  }
  return { outers, holes, opens, width: Math.max(w, 1), height: Math.max(h, 1) };
}

export function DrawingsPage() {
  const { auth, hasPermission } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();

  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
  const [selectedRevId, setSelectedRevId] = useState<string | null>(null);
  const [showUpload, setShowUpload] = useState(false);

  // Upload state
  const [file, setFile] = useState<File | null>(null);
  const [dwgNum, setDwgNum] = useState('');
  const [title, setTitle] = useState('');
  const [partNum, setPartNum] = useState('');
  const [unitOverride, setUnitOverride] = useState('');
  const [stitchTol, setStitchTol] = useState('0.05');
  const [notes, setNotes] = useState('');
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Viewer state
  const [zoom, setZoom] = useState(1);
  const [showGrid, setShowGrid] = useState(true);
  const [highlightHoles, setHighlightHoles] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);
  const [cursorMm, setCursorMm] = useState<{ x: number; y: number } | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const canUpload = hasPermission('drawings.upload');
  const canManage = hasPermission('drawings.manage');

  const listQ = useQuery({
    queryKey: ['eng-drawings', orgId, search, page],
    queryFn: () => fetchDrawings({ search, page }),
  });

  const detailQ = useQuery({
    queryKey: ['eng-drawing-detail', orgId, selectedDrawingId],
    queryFn: () => fetchDrawingDetail(selectedDrawingId ?? ''),
    enabled: Boolean(selectedDrawingId),
  });

  const activeRev: DrawingRevisionDTO | null = useMemo(() => {
    const revs = detailQ.data?.revisions ?? [];
    if (selectedRevId) return revs.find((r) => r.id === selectedRevId) ?? revs[0] ?? null;
    return revs[0] ?? detailQ.data?.current_revision ?? null;
  }, [detailQ.data, selectedRevId]);

  const svgData = useMemo(() => (activeRev ? geojsonToSvgPaths(activeRev) : null), [activeRev]);

  const uploadMut = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error('Select a .dxf file first.');
      const fd = new FormData();
      fd.append('file', file);
      fd.append('drawing_number', dwgNum.trim());
      fd.append('title', title.trim());
      if (partNum.trim()) fd.append('part_number', partNum.trim());
      if (unitOverride) fd.append('unit_override', unitOverride);
      fd.append('stitch_tolerance_mm', stitchTol || '0.05');
      if (notes.trim()) fd.append('notes', notes.trim());
      return uploadDrawingDxf(fd);
    },
    onSuccess: (dwg) => {
      setShowUpload(false);
      setUploadError(null);
      setFile(null);
      setDwgNum('');
      setTitle('');
      setPartNum('');
      setNotes('');
      setSelectedDrawingId(dwg.id);
      setSelectedRevId(dwg.current_revision_id);
      setStatusMsg(`Imported ${dwg.drawing_number} (${dwg.current_revision?.revision_label ?? 'Rev 1'}).`);
      void qc.invalidateQueries({ queryKey: ['eng-drawings'] });
      void qc.invalidateQueries({ queryKey: ['eng-drawing-detail'] });
    },
    onError: (err: Error) => setUploadError(err.message),
  });

  const approveMut = useMutation({
    mutationFn: (revId: string) => approveDrawingRevision(revId),
    onSuccess: (rev) => {
      setStatusMsg(`Approved ${rev.revision_label}.`);
      void qc.invalidateQueries({ queryKey: ['eng-drawings'] });
      void qc.invalidateQueries({ queryKey: ['eng-drawing-detail'] });
    },
    onError: (err: Error) => setStatusMsg(err.message),
  });

  const repairMut = useMutation({
    mutationFn: (rev: DrawingRevisionDTO) =>
      reprocessRevision(rev.id, {
        repair_mode: true,
        stitch_tolerance_mm: 0.25,
        notes: `Repaired contour stitching & duplicates from ${rev.revision_label}`,
      }),
    onSuccess: (rev) => {
      setSelectedRevId(rev.id);
      setStatusMsg(`Created repaired revision ${rev.revision_label} (original preserved immutably).`);
      void qc.invalidateQueries({ queryKey: ['eng-drawings'] });
      void qc.invalidateQueries({ queryKey: ['eng-drawing-detail'] });
    },
    onError: (err: Error) => setStatusMsg(err.message),
  });

  const pad = svgData ? Math.max(svgData.width, svgData.height) * 0.08 : 10;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-navy dark:text-white">Engineering Drawings &amp; DXF</h1>
          <p className="mt-0.5 text-sm text-ink-muted">
            Import CAD drawings, inspect closed contours and internal holes, validate geometry, and manage immutable revisions.
          </p>
        </div>
        {canUpload && (
          <button
            type="button"
            onClick={() => {
              setUploadError(null);
              setShowUpload((v) => !v);
            }}
            className="inline-flex items-center gap-1.5 rounded bg-navy px-4 py-2 text-xs font-semibold text-white hover:bg-navy-hover"
          >
            <Upload className="h-3.5 w-3.5" /> Upload DXF
          </button>
        )}
      </div>

      {statusMsg && (
        <div className="rounded border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          {statusMsg}
        </div>
      )}

      {showUpload && (
        <section className="rounded-md border border-steel-line bg-white p-4 dark:border-slate-700 dark:bg-slate-900">
          <h2 className="text-sm font-semibold text-navy dark:text-white">Import DXF Drawing</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            Supports LINE, ARC, CIRCLE, ELLIPSE, LWPOLYLINE, POLYLINE, SPLINE, and expanded BLOCK/INSERT entities. Unsupported entities are explicitly reported.
          </p>
          {uploadError && (
            <div role="alert" className="mt-2 rounded border border-status-err/40 bg-red-50 px-3 py-2 text-xs text-red-900">
              {uploadError}
            </div>
          )}
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
            <label className="block">
              <span className="font-semibold text-navy dark:text-slate-200">DXF File (.dxf) *</span>
              <input
                type="file"
                accept=".dxf"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="mt-1 block w-full rounded border border-steel-strong px-2 py-1.5"
              />
            </label>
            <label className="block">
              <span className="font-semibold text-navy dark:text-slate-200">Drawing Number *</span>
              <input
                value={dwgNum}
                onChange={(e) => setDwgNum(e.target.value)}
                placeholder="e.g. DWG-FLANGE-120"
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="block">
              <span className="font-semibold text-navy dark:text-slate-200">Title *</span>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. 4-Bolt Mounting Flange"
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="block">
              <span className="font-semibold text-navy dark:text-slate-200">Part Number</span>
              <input
                value={partNum}
                onChange={(e) => setPartNum(e.target.value)}
                placeholder="Optional"
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
            <label className="block">
              <span className="font-semibold text-navy dark:text-slate-200">Unit Override</span>
              <select
                value={unitOverride}
                onChange={(e) => setUnitOverride(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong bg-white px-2.5 py-1.5"
              >
                <option value="">Auto-detect ($INSUNITS)</option>
                <option value="mm">Millimetres (mm)</option>
                <option value="in">Inches (in → mm)</option>
                <option value="cm">Centimetres (cm → mm)</option>
                <option value="m">Metres (m → mm)</option>
              </select>
            </label>
            <label className="block">
              <span className="font-semibold text-navy dark:text-slate-200">Stitch Tolerance (mm)</span>
              <input
                type="number"
                step="0.01"
                min="0.001"
                max="5"
                value={stitchTol}
                onChange={(e) => setStitchTol(e.target.value)}
                className="mt-1 w-full rounded border border-steel-strong px-2.5 py-1.5"
              />
            </label>
          </div>
          <div className="mt-3 flex items-center gap-2">
            <button
              type="button"
              disabled={uploadMut.isPending || !file || !dwgNum.trim() || !title.trim()}
              onClick={() => uploadMut.mutate()}
              className="rounded bg-[#10b981] px-4 py-1.5 text-xs font-semibold text-white hover:bg-emerald-600 disabled:opacity-50"
            >
              {uploadMut.isPending ? 'Parsing DXF…' : 'Import & Validate DXF'}
            </button>
            <button
              type="button"
              onClick={() => setShowUpload(false)}
              className="rounded border border-steel-strong px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel-bg"
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-12">
        {/* Left: Drawing Library */}
        <section className="space-y-3 rounded-md border border-steel-line bg-white p-3 dark:border-slate-700 dark:bg-slate-900 lg:col-span-4">
          <input
            placeholder="Search drawing no, title, part no…"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            className="w-full rounded border border-steel-strong px-2.5 py-1.5 text-xs"
          />
          {listQ.isLoading ? (
            <div className="space-y-2">
              {[1, 2, 3].map((n) => (
                <div key={n} className="h-14 animate-pulse rounded bg-steel-bg" />
              ))}
            </div>
          ) : (listQ.data?.items ?? []).length === 0 ? (
            <div className="py-8 text-center text-xs text-ink-muted">
              No DXF drawings uploaded yet. Click <strong>Upload DXF</strong> to import a part geometry.
            </div>
          ) : (
            <div className="divide-y divide-steel-bg">
              {(listQ.data?.items ?? []).map((dwg) => {
                const selected = dwg.id === selectedDrawingId;
                return (
                  <button
                    key={dwg.id}
                    type="button"
                    onClick={() => {
                      setSelectedDrawingId(dwg.id);
                      setSelectedRevId(dwg.current_revision_id);
                      setZoom(1);
                    }}
                    className={`flex w-full items-start justify-between gap-2 px-2 py-2.5 text-left text-xs transition-colors ${
                      selected ? 'bg-emerald-50 dark:bg-emerald-950/50' : 'hover:bg-steel-bg dark:hover:bg-slate-800'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <FileCode2 className="h-3.5 w-3.5 shrink-0 text-accent" />
                        <span className="truncate font-mono font-semibold text-navy dark:text-white">
                          {dwg.drawing_number}
                        </span>
                      </div>
                      <div className="truncate text-ink-muted">{dwg.title}</div>
                      <div className="mt-0.5 text-[10px] text-ink-muted">
                        {dwg.revision_count} rev(s) · {formatIndianDate(dwg.updated_at.slice(0, 10))}
                      </div>
                    </div>
                    <StatusBadge
                      tone={
                        dwg.current_revision?.approval_status === 'APPROVED'
                          ? 'ok'
                          : dwg.current_revision?.is_valid_for_cutting
                            ? 'neutral'
                            : 'warn'
                      }
                    >
                      {dwg.current_revision?.approval_status ?? 'DRAFT'}
                    </StatusBadge>
                  </button>
                );
              })}
            </div>
          )}
          {listQ.data && listQ.data.total > 0 && (
            <PaginationBar
              page={page}
              pageSize={listQ.data.page_size}
              total={listQ.data.total}
              onPageChange={setPage}
            />
          )}
        </section>

        {/* Right: Interactive Viewer & Inspector */}
        <section
          className={`space-y-3 rounded-md border border-steel-line bg-white p-4 dark:border-slate-700 dark:bg-slate-900 ${
            fullscreen ? 'fixed inset-4 z-40 overflow-auto shadow-2xl' : 'lg:col-span-8'
          }`}
        >
          {!activeRev || !detailQ.data ? (
            <div className="py-20 text-center text-sm text-ink-muted">
              Select a drawing from the library to inspect geometry, validation issues, layers, and revisions.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-steel-bg pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-bold text-navy dark:text-white">
                      {detailQ.data.drawing_number} — {detailQ.data.title}
                    </h2>
                    <StatusBadge tone={activeRev.is_valid_for_cutting ? 'ok' : 'err'}>
                      {activeRev.is_valid_for_cutting ? 'Valid for Cutting' : 'Validation Errors'}
                    </StatusBadge>
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-muted">
                    {activeRev.revision_label} · {activeRev.original_filename} · Units: {activeRev.declared_units} → {activeRev.effective_units} (scale {activeRev.unit_scale_to_mm})
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <select
                    aria-label="Select revision"
                    value={activeRev.id}
                    onChange={(e) => setSelectedRevId(e.target.value)}
                    className="rounded border border-steel-strong bg-white px-2 py-1 text-xs"
                  >
                    {(detailQ.data.revisions ?? []).map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.revision_label} ({r.approval_status})
                      </option>
                    ))}
                  </select>
                  <a
                    href={drawingDownloadUrl(activeRev.id)}
                    className="inline-flex items-center gap-1 rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold text-navy hover:bg-steel-bg"
                  >
                    <Download className="h-3.5 w-3.5" /> DXF
                  </a>
                  {activeRev.is_valid_for_cutting && (
                    <>
                      <Link
                        to={`/engineering/nesting?drawingId=${detailQ.data.id}&revisionId=${activeRev.id}`}
                        className="inline-flex items-center gap-1 rounded border border-[#10b981] bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-900 hover:bg-emerald-100"
                      >
                        Send to Nesting
                      </Link>
                      <Link
                        to={`/commercial/costing?perimeterMm=${encodeURIComponent(activeRev.cutting_perimeter_mm ?? '')}&pierceCount=${activeRev.pierce_count}&qty=1`}
                        className="inline-flex items-center gap-1 rounded border border-steel-strong px-2.5 py-1 text-xs font-semibold text-navy hover:bg-steel-bg"
                      >
                        Calculate Cost
                      </Link>
                    </>
                  )}
                  {canUpload && !activeRev.is_valid_for_cutting && (
                    <button
                      type="button"
                      disabled={repairMut.isPending}
                      onClick={() => repairMut.mutate(activeRev)}
                      className="inline-flex items-center gap-1 rounded border border-amber-400 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                    >
                      <Wrench className="h-3.5 w-3.5" /> Repair as New Rev
                    </button>
                  )}
                  {canManage && activeRev.approval_status === 'DRAFT' && activeRev.is_valid_for_cutting && (
                    <button
                      type="button"
                      disabled={approveMut.isPending}
                      onClick={() => approveMut.mutate(activeRev.id)}
                      className="inline-flex items-center gap-1 rounded bg-[#10b981] px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-600"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                    </button>
                  )}
                </div>
              </div>

              {/* Engineering Canvas Toolbar */}
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <button type="button" onClick={() => setZoom((z) => Math.min(8, z * 1.25))} className="rounded border border-steel-strong p-1 hover:bg-steel-bg" title="Zoom in">
                  <ZoomIn className="h-3.5 w-3.5" />
                </button>
                <button type="button" onClick={() => setZoom((z) => Math.max(0.25, z / 1.25))} className="rounded border border-steel-strong p-1 hover:bg-steel-bg" title="Zoom out">
                  <ZoomOut className="h-3.5 w-3.5" />
                </button>
                <button type="button" onClick={() => setZoom(1)} className="rounded border border-steel-strong p-1 hover:bg-steel-bg" title="Reset view">
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
                <button type="button" onClick={() => setShowGrid((g) => !g)} className={`rounded border px-2 py-1 ${showGrid ? 'border-navy bg-navy text-white' : 'border-steel-strong'}`}>
                  Grid
                </button>
                <button type="button" onClick={() => setHighlightHoles((h) => !h)} className={`rounded border px-2 py-1 ${highlightHoles ? 'border-rose-600 bg-rose-600 text-white' : 'border-steel-strong'}`}>
                  Holes
                </button>
                <button type="button" onClick={() => setFullscreen((f) => !f)} className="ml-auto rounded border border-steel-strong p-1 hover:bg-steel-bg" title="Toggle fullscreen">
                  {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
                </button>
                {cursorMm && (
                  <span className="font-mono text-[11px] text-ink-muted">
                    X: {cursorMm.x.toFixed(1)} mm · Y: {cursorMm.y.toFixed(1)} mm
                  </span>
                )}
              </div>

              {/* 2D SVG Viewer */}
              {svgData && (
                <div className="overflow-auto rounded border border-steel-line bg-[#f8fafc]">
                  <svg
                    viewBox={`${-pad} ${-pad} ${svgData.width + pad * 2} ${svgData.height + pad * 2}`}
                    style={{ width: `${100 * zoom}%`, minHeight: 280, maxHeight: fullscreen ? '60vh' : 380 }}
                    className="block"
                    onMouseMove={(e) => {
                      const rect = e.currentTarget.getBoundingClientRect();
                      const nx = (e.clientX - rect.left) / rect.width;
                      const ny = (e.clientY - rect.top) / rect.height;
                      const x = -pad + nx * (svgData.width + pad * 2);
                      const yTop = -pad + ny * (svgData.height + pad * 2);
                      setCursorMm({ x, y: svgData.height - yTop });
                    }}
                  >
                    {showGrid && (
                      <defs>
                        <pattern id="dxfGrid" width={Math.max(10, Math.round(svgData.width / 10))} height={Math.max(10, Math.round(svgData.height / 10))} patternUnits="userSpaceOnUse">
                          <path d="M 1000 0 L 0 0 0 1000" fill="none" stroke="#e2e8f0" strokeWidth={Math.max(svgData.width, svgData.height) * 0.002} />
                        </pattern>
                      </defs>
                    )}
                    {showGrid && (
                      <rect x={-pad} y={-pad} width={svgData.width + pad * 2} height={svgData.height + pad * 2} fill="url(#dxfGrid)" />
                    )}
                    {svgData.outers.map((d, i) => (
                      <path key={`o-${i}`} d={d} fill="#d1fae5" fillOpacity={0.55} stroke="#065f46" strokeWidth={Math.max(svgData.width, svgData.height) * 0.004} />
                    ))}
                    {svgData.holes.map((d, i) => (
                      <path
                        key={`h-${i}`}
                        d={d}
                        fill="#f8fafc"
                        stroke={highlightHoles ? '#dc2626' : '#065f46'}
                        strokeWidth={Math.max(svgData.width, svgData.height) * 0.004}
                        strokeDasharray={highlightHoles ? `${Math.max(svgData.width, svgData.height) * 0.015}` : undefined}
                      />
                    ))}
                    {svgData.opens.map((d, i) => (
                      <path key={`op-${i}`} d={d} fill="none" stroke="#d97706" strokeWidth={Math.max(svgData.width, svgData.height) * 0.005} />
                    ))}
                  </svg>
                </div>
              )}

              {/* Metrics Strip */}
              <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-5">
                <div className="rounded border border-steel-line bg-steel-bg p-2">
                  <div className="text-[10px] uppercase text-ink-muted">Size (mm)</div>
                  <div className="font-mono font-semibold text-navy">
                    {activeRev.bbox ? `${activeRev.bbox.width_mm.toFixed(1)} × ${activeRev.bbox.height_mm.toFixed(1)}` : '—'}
                  </div>
                </div>
                <div className="rounded border border-steel-line bg-steel-bg p-2">
                  <div className="text-[10px] uppercase text-ink-muted">Net Area</div>
                  <div className="font-mono font-semibold text-navy">
                    {activeRev.net_area_mm2 ? `${formatNumber(activeRev.net_area_mm2)} mm²` : '—'}
                  </div>
                </div>
                <div className="rounded border border-steel-line bg-steel-bg p-2">
                  <div className="text-[10px] uppercase text-ink-muted">Hole Area</div>
                  <div className="font-mono font-semibold text-navy">
                    {activeRev.hole_area_mm2 ? `${formatNumber(activeRev.hole_area_mm2)} mm²` : '0 mm²'}
                  </div>
                </div>
                <div className="rounded border border-steel-line bg-steel-bg p-2">
                  <div className="text-[10px] uppercase text-ink-muted">Cut Perimeter</div>
                  <div className="font-mono font-semibold text-navy">
                    {activeRev.cutting_perimeter_mm ? `${formatNumber(activeRev.cutting_perimeter_mm)} mm` : '—'}
                  </div>
                </div>
                <div className="rounded border border-steel-line bg-steel-bg p-2">
                  <div className="text-[10px] uppercase text-ink-muted">Contours / Pierces</div>
                  <div className="font-mono font-semibold text-navy">
                    {activeRev.contour_count} / {activeRev.pierce_count}
                  </div>
                </div>
              </div>

              {/* Validation Report */}
              {(activeRev.validation_report?.issues ?? []).length > 0 && (
                <div className="space-y-1.5 rounded border border-amber-300 bg-amber-50 p-3 text-xs">
                  <div className="flex items-center gap-1.5 font-semibold text-amber-900">
                    <AlertTriangle className="h-3.5 w-3.5" /> Validation Report
                  </div>
                  {activeRev.validation_report.issues.map((iss, i) => (
                    <div key={i} className={iss.severity === 'ERROR' ? 'text-red-800' : 'text-amber-900'}>
                      <span className="font-mono font-semibold">[{iss.severity} {iss.code}]</span> {iss.message}
                    </div>
                  ))}
                </div>
              )}

              {/* Layers & Unsupported Entities */}
              <div className="grid gap-3 sm:grid-cols-2 text-xs">
                <div className="rounded border border-steel-line p-2.5">
                  <div className="mb-1 flex items-center gap-1 font-semibold text-navy">
                    <Layers className="h-3.5 w-3.5" /> Layers ({activeRev.layers.length})
                  </div>
                  <div className="space-y-1">
                    {activeRev.layers.map((l) => (
                      <div key={l.name} className="flex justify-between font-mono text-[11px]">
                        <span>{l.name}</span>
                        <span className="text-ink-muted">{l.entity_count} entities</span>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="rounded border border-steel-line p-2.5">
                  <div className="mb-1 font-semibold text-navy">
                    Unsupported Entities ({activeRev.unsupported_entities.length})
                  </div>
                  {activeRev.unsupported_entities.length === 0 ? (
                    <div className="text-[11px] text-ink-muted">All entities were parsed cleanly.</div>
                  ) : (
                    <div className="max-h-28 space-y-1 overflow-y-auto text-[11px]">
                      {activeRev.unsupported_entities.map((u, i) => (
                        <div key={i} className="text-amber-800">
                          <span className="font-mono font-semibold">{u.entity_type}</span> ({u.layer}): {u.reason}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}

export default DrawingsPage;
