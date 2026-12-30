import { Download, Maximize2, Minimize2, Move, Printer, Ruler, ZoomIn, ZoomOut } from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { extractGeoJsonPolygons, geoJsonToPath, type GeoJsonShape } from '../utils/cuttingGeometry';
import { formatDateTimeIST } from '../utils/format';

export interface GeometryOverlay {
  id: string;
  label: string;
  geometry: GeoJsonShape;
  fill: string;
  stroke: string;
  fillOpacity?: number;
  strokeOpacity?: number;
  strokeWidthMm?: number;
  strokeDasharray?: string;
  highlighted?: boolean;
  onClick?: () => void;
}

export interface EngineeringGeometryViewerProps {
  title?: string;
  subtitle?: string;
  geometryJson?: GeoJsonShape | null;
  overlays?: GeometryOverlay[];
  shapeType?: string;
  lengthMm?: string | number | null;
  widthMm?: string | number | null;
  thicknessMm?: string | number | null;
  diameterMm?: string | number | null;
  innerDiameterMm?: string | number | null;
  baseMm?: string | number | null;
  heightMm?: string | number | null;
  areaMm2?: string | null;
  weightKg?: string | null;
  gradeName?: string | null;
  compact?: boolean;
  heightClass?: string;
  emptyNote?: string;
}

function pos(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : null;
}

function buildGridStep(maxSpan: number): number {
  const raw = maxSpan / 8;
  const pow = Math.pow(10, Math.floor(Math.log10(Math.max(1, raw))));
  const frac = raw / pow;
  if (frac <= 1.5) return pow;
  if (frac <= 3.5) return 2 * pow;
  if (frac <= 7.5) return 5 * pow;
  return 10 * pow;
}

export function EngineeringGeometryViewer({
  title = 'Engineering Drawing',
  subtitle,
  geometryJson,
  overlays = [],
  shapeType = '',
  lengthMm,
  widthMm,
  thicknessMm,
  diameterMm,
  innerDiameterMm,
  baseMm,
  heightMm,
  areaMm2,
  weightKg,
  gradeName,
  compact = false,
  heightClass = 'h-72',
  emptyNote,
}: EngineeringGeometryViewerProps) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const patternUid = useId().replace(/:/g, '');
  const [zoom, setZoom] = useState(1);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg || compact) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      setZoom((z) => Math.max(0.4, Math.min(8, Number((z * factor).toFixed(2)))));
    };
    svg.addEventListener('wheel', onWheel, { passive: false });
    return () => svg.removeEventListener('wheel', onWheel);
  }, [compact]);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [dragging, setDragging] = useState<{ sx: number; sy: number; ox: number; oy: number } | null>(null);
  const [showDims, setShowDims] = useState(!compact);
  const [measureMode, setMeasureMode] = useState(false);
  const [measurePts, setMeasurePts] = useState<Array<{ x: number; y: number }>>([]);
  const [fullscreen, setFullscreen] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);

  const primaryBounds = useMemo(() => extractGeoJsonPolygons(geometryJson), [geometryJson]);

  const combinedBounds = useMemo(() => {
    let minX = primaryBounds?.minX ?? Infinity;
    let minY = primaryBounds?.minY ?? Infinity;
    let maxX = primaryBounds?.maxX ?? -Infinity;
    let maxY = primaryBounds?.maxY ?? -Infinity;
    let holes = primaryBounds?.holeCount ?? 0;

    for (const ov of overlays) {
      const b = extractGeoJsonPolygons(ov.geometry);
      if (!b) continue;
      if (b.minX < minX) minX = b.minX;
      if (b.minY < minY) minY = b.minY;
      if (b.maxX > maxX) maxX = b.maxX;
      if (b.maxY > maxY) maxY = b.maxY;
      if (!primaryBounds) holes += b.holeCount;
    }

    if (Number.isFinite(minX) && Number.isFinite(maxX) && maxX > minX && maxY > minY) {
      return { minX, minY, maxX, maxY, holeCount: holes, isRealGeoJson: true };
    }

    // Parametric fallback ONLY when real numeric dimensions exist (never fictional defaults!)
    const st = shapeType.toUpperCase();
    const L = pos(lengthMm);
    const W = pos(widthMm);
    const D = pos(diameterMm);
    const ID = pos(innerDiameterMm);
    const B = pos(baseMm);
    const H = pos(heightMm);

    if ((st === 'RECTANGULAR_SHEET' || st === 'PLATE' || st === 'SQUARE') && L !== null && (W !== null || st === 'SQUARE')) {
      return { minX: 0, minY: 0, maxX: L, maxY: st === 'SQUARE' ? L : (W ?? L), holeCount: 0, isRealGeoJson: false };
    }
    if (st === 'CIRCULAR_SHEET' && D !== null) {
      return { minX: 0, minY: 0, maxX: D, maxY: D, holeCount: 0, isRealGeoJson: false };
    }
    if (st === 'RING' && D !== null && ID !== null && ID < D) {
      return { minX: 0, minY: 0, maxX: D, maxY: D, holeCount: 1, isRealGeoJson: false };
    }
    if (st === 'TRIANGULAR_PLATE' && B !== null && H !== null) {
      return { minX: 0, minY: 0, maxX: B, maxY: H, holeCount: 0, isRealGeoJson: false };
    }
    return null;
  }, [primaryBounds, overlays, shapeType, lengthMm, widthMm, diameterMm, innerDiameterMm, baseMm, heightMm]);

  if (!combinedBounds) {
    if (compact) {
      return (
        <div
          className="flex h-10 w-16 items-center justify-center rounded border border-steel-line bg-steel-bg text-[9px] text-ink-muted"
          title="No persisted geometry available"
        >
          No geom
        </div>
      );
    }
    return (
      <div className="flex flex-col items-center justify-center rounded-md border border-dashed border-steel-strong bg-steel-bg px-4 py-8 text-center text-xs">
        <span className="font-semibold text-navy">Engineering drawing unavailable</span>
        <span className="mt-1 text-[11px] text-ink-muted">
          {emptyNote ?? 'No persisted polygon geometry or complete parametric dimensions exist for this item.'}
        </span>
      </div>
    );
  }

  const worldW = combinedBounds.maxX - combinedBounds.minX;
  const worldH = combinedBounds.maxY - combinedBounds.minY;
  const maxSpan = Math.max(worldW, worldH);
  const pad = compact ? maxSpan * 0.1 : maxSpan * 0.18;
  const baseVbW = worldW + pad * 2;
  const baseVbH = worldH + pad * 2;
  const vbW = baseVbW / zoom;
  const vbH = baseVbH / zoom;
  const centerX = combinedBounds.minX + worldW / 2 + pan.x;
  const centerY = combinedBounds.minY + worldH / 2 + pan.y;
  const vbX = centerX - vbW / 2;
  const vbY = centerY - vbH / 2;
  const strokeW = maxSpan / (compact ? 45 : 220);
  const fontSize = maxSpan / 28;
  const gridStep = buildGridStep(maxSpan);
  const gridId = `eng-grid-${patternUid}-${Math.round(gridStep)}`;
  const T = pos(thicknessMm);

  const clientToWorld = (clientX: number, clientY: number): { x: number; y: number } | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    // Preserve xMidYMid meet coordinate mapping
    const scale = Math.min(rect.width / vbW, rect.height / vbH);
    const drawnW = vbW * scale;
    const drawnH = vbH * scale;
    const offsetX = rect.left + (rect.width - drawnW) / 2;
    const offsetY = rect.top + (rect.height - drawnH) / 2;
    return {
      x: vbX + (clientX - offsetX) / scale,
      y: vbY + (clientY - offsetY) / scale,
    };
  };

  const resetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const measured =
    measurePts.length === 2 && measurePts[0] && measurePts[1]
      ? {
          dx: measurePts[1].x - measurePts[0].x,
          dy: measurePts[1].y - measurePts[0].y,
          dist: Math.hypot(measurePts[1].x - measurePts[0].x, measurePts[1].y - measurePts[0].y),
        }
      : null;

  const downloadSvg = () => {
    const svg = svgRef.current;
    if (!svg) return;
    const clone = svg.cloneNode(true) as SVGSVGElement;
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    clone.setAttribute('width', '1200');
    clone.setAttribute('height', '800');
    const serialized = new XMLSerializer().serializeToString(clone);
    const blob = new Blob([serialized], { type: 'image/svg+xml;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${title.replace(/[^a-zA-Z0-9_-]/g, '_')}.svg`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  };

  const printPdf = () => {
    const svg = svgRef.current;
    if (!svg) return;
    const win = window.open('', '_blank', 'width=960,height=720');
    if (!win) {
      setPrintError('Popup blocked — allow popups for this site to print the drawing.');
      return;
    }
    setPrintError(null);
    const safeTitle = title;
    const meta = [
      `Bounds: ${worldW.toFixed(2)} × ${worldH.toFixed(2)} mm`,
      T !== null ? `Thickness: ${T} mm` : '',
      areaMm2 ? `Area: ${Number(areaMm2).toLocaleString('en-IN')} mm²` : '',
      weightKg ? `Weight: ${Number(weightKg).toLocaleString('en-IN')} kg` : '',
      combinedBounds.holeCount > 0 ? `Internal cutouts/holes: ${combinedBounds.holeCount}` : '',
      `Generated: ${formatDateTimeIST(new Date().toISOString())}`,
    ]
      .filter(Boolean)
      .join(' · ');

    const doc = win.document;
    doc.title = title;
    doc.head.innerHTML = '';
    const style = doc.createElement('style');
    style.textContent =
      'body{font-family:system-ui,sans-serif;padding:20px;color:#0f172a}' +
      'h1{font-size:16px;margin:0 0 4px}p{font-size:11px;color:#475569;margin:0 0 12px}' +
      '.frame{border:1px solid #cbd5e1;padding:10px}svg{width:100%;height:auto;max-height:70vh}';
    doc.head.appendChild(style);
    const titleEl = doc.createElement('title');
    titleEl.textContent = title;
    doc.head.appendChild(titleEl);

    doc.body.innerHTML = '';
    const h1 = doc.createElement('h1');
    h1.textContent = title;
    doc.body.appendChild(h1);
    const p = doc.createElement('p');
    p.textContent = meta;
    doc.body.appendChild(p);
    const frame = doc.createElement('div');
    frame.className = 'frame';
    // Safely import SVG DOM node instead of raw HTML string interpolation.
    const svgClone = svg.cloneNode(true) as SVGSVGElement;
    svgClone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    frame.appendChild(doc.importNode(svgClone, true));
    doc.body.appendChild(frame);
    win.focus();
    setTimeout(() => win.print(), 150);
    void safeTitle;
  };

  const st = shapeType.toUpperCase();
  const isRect = st === 'RECTANGULAR_SHEET' || st === 'PLATE' || st === 'SQUARE';
  const isCircle = st === 'CIRCULAR_SHEET';
  const isRing = st === 'RING';
  const isTriangle = st === 'TRIANGULAR_PLATE';

  return (
    <div
      className={
        compact
          ? 'inline-block'
          : fullscreen
            ? 'fixed inset-0 z-50 flex flex-col bg-white p-4'
            : 'rounded-md border border-steel-line bg-white'
      }
    >
      {!compact && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-steel-line px-3 py-2 text-xs">
          <div>
            <span className="font-semibold text-navy">{title}</span>
            {subtitle && <span className="ml-2 text-[11px] text-ink-muted">{subtitle}</span>}
            {T !== null && <span className="ml-2 font-mono text-[11px] text-ink-muted">t={T} mm</span>}
            {combinedBounds.holeCount > 0 && (
              <span className="ml-2 rounded bg-orange-100 px-1.5 py-0.5 text-[10px] font-semibold text-orange-900">
                {combinedBounds.holeCount} hole{combinedBounds.holeCount === 1 ? '' : 's'}/cutout{combinedBounds.holeCount === 1 ? '' : 's'}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <button type="button" title="Zoom out" onClick={() => setZoom((z) => Math.max(0.4, Number((z / 1.25).toFixed(2))))} className="rounded border border-steel-line p-1 hover:bg-steel-bg"><ZoomOut className="h-3.5 w-3.5" /></button>
            <span className="min-w-[40px] text-center font-mono text-[10px]">{Math.round(zoom * 100)}%</span>
            <button type="button" title="Zoom in" onClick={() => setZoom((z) => Math.min(8, Number((z * 1.25).toFixed(2))))} className="rounded border border-steel-line p-1 hover:bg-steel-bg"><ZoomIn className="h-3.5 w-3.5" /></button>
            <button type="button" title="Fit to screen" onClick={resetView} className="rounded border border-steel-line px-1.5 py-1 text-[10px] hover:bg-steel-bg">Fit</button>
            <button
              type="button"
              title="Toggle dimensions"
              onClick={() => setShowDims((s) => !s)}
              className={`rounded border px-1.5 py-1 text-[10px] ${showDims ? 'border-emerald-600 bg-emerald-50 text-emerald-900' : 'border-steel-line text-ink-muted'}`}
            >
              Dims
            </button>
            <button
              type="button"
              title="2-point measurement tool"
              onClick={() => { setMeasureMode((m) => !m); setMeasurePts([]); }}
              className={`inline-flex items-center gap-0.5 rounded border px-1.5 py-1 text-[10px] ${measureMode ? 'border-blue-600 bg-blue-50 text-blue-900' : 'border-steel-line text-ink-muted'}`}
            >
              <Ruler className="h-3 w-3" /> Measure
            </button>
            <button type="button" title="Download SVG" onClick={downloadSvg} className="inline-flex items-center gap-0.5 rounded border border-steel-line px-1.5 py-1 text-[10px] hover:bg-steel-bg">
              <Download className="h-3 w-3" /> SVG
            </button>
            <button type="button" title="Printable PDF" onClick={printPdf} className="inline-flex items-center gap-0.5 rounded border border-steel-line px-1.5 py-1 text-[10px] hover:bg-steel-bg">
              <Printer className="h-3 w-3" /> PDF
            </button>
            <button type="button" title="Toggle fullscreen" onClick={() => setFullscreen((f) => !f)} className="rounded border border-steel-line p-1 hover:bg-steel-bg">
              {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      )}

      <div
        className={
          compact
            ? 'h-12 w-20 overflow-hidden rounded border border-steel-line bg-[#f8fafc]'
            : fullscreen
              ? 'relative flex-1 bg-[#f8fafc] p-2 overflow-hidden'
              : `relative w-full ${heightClass} bg-[#f8fafc] p-2 overflow-hidden`
        }
      >
        <svg
          ref={svgRef}
          role="img"
          aria-label={`Engineering geometry drawing of ${title}`}
          viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`}
          preserveAspectRatio="xMidYMid meet"
          className={`h-full w-full ${measureMode ? 'cursor-crosshair' : 'cursor-grab active:cursor-grabbing'}`}
          onPointerDown={(e) => {
            if (compact) return;
            if (measureMode) {
              const pt = clientToWorld(e.clientX, e.clientY);
              if (!pt) return;
              setMeasurePts((prev) => (prev.length >= 2 ? [pt] : [...prev, pt]));
              return;
            }
            setDragging({ sx: e.clientX, sy: e.clientY, ox: pan.x, oy: pan.y });
          }}
          onPointerMove={(e) => {
            if (!dragging || !svgRef.current) return;
            const rect = svgRef.current.getBoundingClientRect();
            const scale = Math.min(rect.width / vbW, rect.height / vbH);
            if (!scale) return;
            setPan({
              x: dragging.ox - (e.clientX - dragging.sx) / scale,
              y: dragging.oy - (e.clientY - dragging.sy) / scale,
            });
          }}
          onPointerUp={() => setDragging(null)}
          onPointerLeave={() => setDragging(null)}
        >
          {!compact && (
            <defs>
              <pattern id={gridId} width={gridStep} height={gridStep} patternUnits="userSpaceOnUse">
                <path
                  d={`M ${gridStep} 0 L 0 0 0 ${gridStep}`}
                  fill="none"
                  stroke="#e2e8f0"
                  strokeWidth={strokeW * 0.45}
                />
              </pattern>
            </defs>
          )}
          {!compact && <rect x={vbX} y={vbY} width={vbW} height={vbH} fill={`url(#${gridId})`} />}

          {/* Primary persisted GeoJSON Polygon / MultiPolygon with true cutouts via evenodd */}
          {primaryBounds && geometryJson && (
            <path
              d={geoJsonToPath(geometryJson)}
              fill="#a7f3d0"
              fillOpacity={0.72}
              fillRule="evenodd"
              stroke="#0f766e"
              strokeWidth={strokeW * 1.4}
            />
          )}

          {/* Parametric fallback when no GeoJSON exists */}
          {!primaryBounds && !combinedBounds.isRealGeoJson && (
            <>
              {isRect && <rect x={0} y={0} width={worldW} height={worldH} fill="#d1fae5" fillOpacity={0.7} stroke="#0f766e" strokeWidth={strokeW * 1.3} />}
              {isCircle && <circle cx={worldW / 2} cy={worldH / 2} r={worldW / 2} fill="#d1fae5" fillOpacity={0.7} stroke="#0f766e" strokeWidth={strokeW * 1.3} />}
              {isRing && (() => {
                const ro = worldW / 2;
                const ri = (pos(innerDiameterMm) ?? ro) / 2;
                const d = `M ${ro},0 A ${ro},${ro} 0 1,0 ${ro},${worldH} A ${ro},${ro} 0 1,0 ${ro},0 Z M ${ro},${ro - ri} A ${ri},${ri} 0 1,1 ${ro},${ro + ri} A ${ri},${ri} 0 1,1 ${ro},${ro - ri} Z`;
                return <path d={d} fill="#d1fae5" fillOpacity={0.7} fillRule="evenodd" stroke="#0f766e" strokeWidth={strokeW * 1.3} />;
              })()}
              {isTriangle && <polygon points={`0,0 ${worldW},0 0,${worldH}`} fill="#d1fae5" fillOpacity={0.7} stroke="#0f766e" strokeWidth={strokeW * 1.3} />}
            </>
          )}

          {/* Overlay geometry layers (e.g. completed cutting components, remnants, scrap) */}
          {overlays.map((ov) => (
            <path
              key={ov.id}
              d={geoJsonToPath(ov.geometry)}
              fill={ov.fill}
              fillOpacity={ov.highlighted ? 0.92 : (ov.fillOpacity ?? 0.68)}
              fillRule="evenodd"
              stroke={ov.highlighted ? '#1d4ed8' : ov.stroke}
              strokeOpacity={ov.strokeOpacity}
              strokeWidth={ov.highlighted ? strokeW * 2.8 : (ov.strokeWidthMm ?? strokeW * 1.2)}
              strokeDasharray={ov.strokeDasharray}
              style={{ cursor: ov.onClick ? 'pointer' : undefined }}
              onClick={(e) => {
                if (ov.onClick) {
                  e.stopPropagation();
                  ov.onClick();
                }
              }}
            >
              <title>{ov.label}</title>
            </path>
          ))}

          {/* Overall mm dimension annotations */}
          {!compact && showDims && (
            <>
              <text
                x={combinedBounds.minX + worldW / 2}
                y={combinedBounds.maxY + fontSize * 1.35}
                textAnchor="middle"
                fontSize={fontSize}
                fill="#1b2538"
                fontFamily="monospace"
                pointerEvents="none"
              >
                {worldW.toFixed(1)} mm
              </text>
              <text
                x={combinedBounds.minX - fontSize * 0.9}
                y={combinedBounds.minY + worldH / 2}
                textAnchor="middle"
                fontSize={fontSize}
                fill="#1b2538"
                fontFamily="monospace"
                pointerEvents="none"
                transform={`rotate(-90 ${combinedBounds.minX - fontSize * 0.9} ${combinedBounds.minY + worldH / 2})`}
              >
                {worldH.toFixed(1)} mm
              </text>
            </>
          )}

          {/* Interactive 2-point caliper overlay */}
          {measurePts.map((pt, i) => (
            <circle key={i} cx={pt.x} cy={pt.y} r={strokeW * 3.5} fill="#2563eb" stroke="#fff" strokeWidth={strokeW} pointerEvents="none" />
          ))}
          {measured && measurePts[0] && measurePts[1] && (
            <>
              <line
                x1={measurePts[0].x}
                y1={measurePts[0].y}
                x2={measurePts[1].x}
                y2={measurePts[1].y}
                stroke="#2563eb"
                strokeWidth={strokeW * 1.8}
                strokeDasharray={`${strokeW * 4},${strokeW * 3}`}
                pointerEvents="none"
              />
              <text
                x={(measurePts[0].x + measurePts[1].x) / 2}
                y={(measurePts[0].y + measurePts[1].y) / 2 - fontSize * 0.5}
                textAnchor="middle"
                fontSize={fontSize * 0.95}
                fontWeight="bold"
                fill="#1e3a8a"
                fontFamily="monospace"
                pointerEvents="none"
              >
                {measured.dist.toFixed(2)} mm
              </text>
            </>
          )}
        </svg>

        {!compact && measureMode && (
          <div className="pointer-events-none absolute bottom-2 left-2 rounded border border-blue-300 bg-blue-50/95 px-2 py-1 text-[11px] text-blue-950 font-mono">
            {measured
              ? `Distance: ${measured.dist.toFixed(2)} mm (ΔX ${measured.dx.toFixed(1)}, ΔY ${measured.dy.toFixed(1)})`
              : measurePts.length === 1
                ? 'Click second point to measure distance'
                : 'Click first point on drawing to measure'}
          </div>
        )}
        {!compact && !measureMode && (
          <div className="pointer-events-none absolute bottom-2 right-2 inline-flex items-center gap-1 rounded bg-white/85 px-1.5 py-0.5 text-[10px] text-ink-muted">
            <Move className="h-3 w-3" /> Drag to pan · Scroll to zoom
          </div>
        )}
      </div>

      {!compact && printError && (
        <div role="alert" className="border-t border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-900">
          {printError}
        </div>
      )}
      {!compact && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-steel-line px-3 py-2 text-[11px] text-ink-muted">
          <span>
            {gradeName || (primaryBounds ? 'Persisted GeoJSON Geometry' : 'Parametric Preview')}
            {primaryBounds && <span className="ml-2 rounded bg-emerald-100 px-1.5 py-0.5 text-[9px] font-bold text-emerald-900">ACTUAL GEOMETRY</span>}
          </span>
          <span className="font-mono">
            {areaMm2 ? `${Number(areaMm2).toLocaleString('en-IN')} mm²` : '—'}
            {weightKg ? ` · ${Number(weightKg).toLocaleString('en-IN')} kg` : ''}
          </span>
        </div>
      )}
    </div>
  );
}
