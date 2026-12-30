import { useRef, useState } from 'react';
import type { LayoutValidationDTO, PlannedPart } from '../types/cutting';
import {
  buildPartPreviewPolygon,
  extractGeoJsonPolygons,
  geoJsonToPath,
  partPreviewToPath,
  polygonRingsToPath,
  type GeoJsonShape,
} from '../utils/cuttingGeometry';

interface Props {
  sheetWidthMm: number;
  sheetHeightMm: number;
  edgeMarginMm: number;
  inputShapeType?: string | null;
  inputDiameterMm?: number | null;
  inputGeometryJson?: GeoJsonShape | null;
  parts: PlannedPart[];
  selectedPartId: string | null;
  validation: LayoutValidationDTO | null;
  readOnly?: boolean;
  onSelectPart: (id: string | null) => void;
  onDragStart?: () => void;
  onMovePart: (id: string, xMm: number, yMm: number) => void;
}

export function ManualCuttingCanvas({
  sheetWidthMm,
  sheetHeightMm,
  edgeMarginMm,
  inputShapeType,
  inputDiameterMm,
  inputGeometryJson,
  parts,
  selectedPartId,
  validation,
  readOnly = false,
  onSelectPart,
  onDragStart,
  onMovePart,
}: Props) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [zoom, setZoom] = useState(1);
  const [dragState, setDragState] = useState<{
    id: string;
    startClientX: number;
    startClientY: number;
    origX: number;
    origY: number;
  } | null>(null);

  const realGeom = extractGeoJsonPolygons(inputGeometryJson);
  const shapeUpper = (inputShapeType ?? '').toUpperCase();
  const isCircularSheet =
    !realGeom &&
    (shapeUpper === 'CIRCULAR_SHEET' || shapeUpper === 'CIRCLE') &&
    Boolean(inputDiameterMm && inputDiameterMm > 0);
  const circleRadius = isCircularSheet ? Number(inputDiameterMm) / 2 : 0;

  const effW = realGeom
    ? realGeom.maxX - realGeom.minX
    : isCircularSheet
      ? Number(inputDiameterMm)
      : sheetWidthMm;
  const effH = realGeom
    ? realGeom.maxY - realGeom.minY
    : isCircularSheet
      ? Number(inputDiameterMm)
      : sheetHeightMm;
  const safeSpan = Math.max(100, effW, effH);
  const pad = Math.max(40, safeSpan * 0.06);
  const vbW = effW + pad * 2;
  const vbH = effH + pad * 2;
  const strokeUnit = Math.max(1.5, safeSpan / 320);

  const clientToMm = (dxPx: number, dyPx: number): [number, number] => {
    const svg = svgRef.current;
    if (!svg) return [0, 0];
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return [0, 0];
    const scale = Math.min(rect.width / vbW, rect.height / vbH);
    if (!scale) return [0, 0];
    return [dxPx / scale, dyPx / scale];
  };

  const hasInvalid = Boolean(validation && !validation.valid);
  const errorText = (validation?.errors ?? []).join(' ').toLowerCase();

  const isPartFlagged = (name: string) =>
    hasInvalid && Boolean(name.trim()) && errorText.includes(name.trim().toLowerCase());

  const gridStep = safeSpan > 1500 ? 100 : safeSpan > 600 ? 50 : 25;
  const gridPatternId = `planner-grid-${gridStep}`;
  const remnantPathD = realGeom
    ? realGeom.polygons.map((poly) => polygonRingsToPath(poly)).join(' ')
    : '';
  const remnantClipId = 'planner-remnant-clip';

  return (
    <div className="space-y-2 rounded border border-steel-line bg-[#f8fafc] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#1b2538] bg-[#e2e8f0]" /> Raw Sheet
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#059669] bg-[#a7f3d0]" /> Component
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#ea580c] bg-[#fed7aa]" /> Remnant
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#64748b] bg-[#cbd5e1]" /> Scrap
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#dc2626] bg-[#fecaca]" /> Invalid
          </span>
          {realGeom && edgeMarginMm > 0 && (
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-sm border border-[#0f766e] bg-[#0f766e]/25" /> Edge Margin ({edgeMarginMm} mm)
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.2).toFixed(1))))}
            className="rounded border border-steel-strong bg-white px-2 py-0.5 hover:bg-steel"
          >
            −
          </button>
          <span className="min-w-[44px] text-center font-mono">{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(3, Number((z + 0.2).toFixed(1))))}
            className="rounded border border-steel-strong bg-white px-2 py-0.5 hover:bg-steel"
          >
            +
          </button>
          <button
            type="button"
            onClick={() => setZoom(1)}
            className="rounded border border-steel-strong bg-white px-2 py-0.5 hover:bg-steel"
          >
            Fit
          </button>
        </div>
      </div>

      <div className="overflow-auto rounded border border-steel-line bg-white p-2">
        <svg
          ref={svgRef}
          viewBox={`${-pad} ${-pad} ${vbW} ${vbH}`}
          preserveAspectRatio="xMidYMid meet"
          style={{ width: `${zoom * 100}%`, minHeight: 300, maxHeight: 480, display: 'block' }}
          onPointerMove={(e) => {
            if (!dragState) return;
            const [dmx, dmy] = clientToMm(
              e.clientX - dragState.startClientX,
              e.clientY - dragState.startClientY,
            );
            const nx = Math.max(0, Math.round(dragState.origX + dmx));
            const ny = Math.max(0, Math.round(dragState.origY + dmy));
            onMovePart(dragState.id, nx, ny);
          }}
          onPointerUp={(e) => {
            if (dragState) {
              try {
                e.currentTarget.releasePointerCapture(e.pointerId);
              } catch {
                /* ignore */
              }
            }
            setDragState(null);
          }}
          onPointerCancel={() => setDragState(null)}
          onPointerLeave={() => {
            if (!dragState) return;
          }}
          role="img"
          aria-label="Interactive manual cutting planner canvas"
        >
          <defs>
            <pattern id={gridPatternId} width={gridStep} height={gridStep} patternUnits="userSpaceOnUse">
              <path
                d={`M ${gridStep} 0 L 0 0 0 ${gridStep}`}
                fill="none"
                stroke="#e2e8f0"
                strokeWidth={Math.max(1, strokeUnit * 0.4)}
              />
            </pattern>
            {realGeom && edgeMarginMm > 0 && (
              <clipPath id={remnantClipId}>
                <path d={remnantPathD} clipRule="evenodd" />
              </clipPath>
            )}
          </defs>

          {/* Raw sheet: Polygon/MultiPolygon remnant, circular sheet, or rectangular sheet */}
          {realGeom ? (
            <g transform={`translate(${-realGeom.minX}, ${-realGeom.minY})`}>
              <path
                d={remnantPathD}
                fill="#fef3c7"
                fillRule="evenodd"
                stroke="none"
                pointerEvents="none"
              />
              <path
                d={remnantPathD}
                fill={`url(#${gridPatternId})`}
                fillRule="evenodd"
                stroke="#1b2538"
                strokeWidth={strokeUnit * 1.4}
                onClick={() => onSelectPart(null)}
              />
              {edgeMarginMm > 0 && (
                <path
                  d={remnantPathD}
                  fill="none"
                  stroke="rgba(15, 118, 110, 0.30)"
                  strokeWidth={edgeMarginMm * 2}
                  strokeLinejoin="round"
                  clipPath={`url(#${remnantClipId})`}
                  data-testid="irregular-margin-boundary"
                  pointerEvents="none"
                />
              )}
            </g>
          ) : isCircularSheet ? (
            <circle
              cx={circleRadius}
              cy={circleRadius}
              r={circleRadius}
              fill={`url(#${gridPatternId})`}
              stroke="#1b2538"
              strokeWidth={strokeUnit * 1.4}
              data-testid="circular-sheet-boundary"
              onClick={() => onSelectPart(null)}
            />
          ) : (
            <rect
              x={0}
              y={0}
              width={effW}
              height={effH}
              fill={`url(#${gridPatternId})`}
              stroke="#1b2538"
              strokeWidth={strokeUnit * 1.4}
              data-testid="rectangular-sheet-boundary"
              onClick={() => onSelectPart(null)}
            />
          )}

          {/* Safe edge margin boundary */}
          {isCircularSheet && edgeMarginMm > 0 && circleRadius - edgeMarginMm > 0 && (
            <circle
              cx={circleRadius}
              cy={circleRadius}
              r={circleRadius - edgeMarginMm}
              fill="none"
              stroke="#0f766e"
              strokeWidth={strokeUnit * 0.85}
              strokeDasharray={`${strokeUnit * 4},${strokeUnit * 2.5}`}
              data-testid="circular-margin-boundary"
              pointerEvents="none"
            />
          )}
          {!realGeom && !isCircularSheet && edgeMarginMm > 0 && (
            <rect
              x={edgeMarginMm}
              y={edgeMarginMm}
              width={Math.max(0, effW - edgeMarginMm * 2)}
              height={Math.max(0, effH - edgeMarginMm * 2)}
              fill="none"
              stroke="#0f766e"
              strokeWidth={strokeUnit * 0.85}
              strokeDasharray={`${strokeUnit * 4},${strokeUnit * 2.5}`}
              data-testid="rectangular-margin-boundary"
              pointerEvents="none"
            />
          )}

          {/* Disconnected remaining regions from backend Shapely */}
          {(validation?.remnant_regions ?? []).map((r, idx) => (
            <path
              key={idx}
              d={geoJsonToPath(r.geometry_json)}
              fill={r.is_usable_remnant ? 'rgba(254, 215, 170, 0.35)' : 'rgba(203, 213, 225, 0.45)'}
              stroke={r.is_usable_remnant ? '#ea580c' : '#64748b'}
              strokeWidth={strokeUnit * 0.7}
              fillRule="evenodd"
              pointerEvents="none"
            />
          ))}

          {/* Placed parametric components using exact backend-matching vertex geometry */}
          {parts.map((part) => {
            const isSel = part.id === selectedPartId;
            const flagged = isPartFlagged(part.name);
            const invalidTone = flagged || (hasInvalid && !isSel && validation?.errors.some((e) => e.toLowerCase().includes('overlap')));
            const fill = isSel
              ? flagged
                ? 'rgba(239, 68, 68, 0.45)'
                : 'rgba(37, 99, 235, 0.45)'
              : invalidTone
                ? 'rgba(254, 202, 202, 0.65)'
                : 'rgba(167, 243, 208, 0.78)';
            const stroke = isSel
              ? flagged
                ? '#b91c1c'
                : '#1d4ed8'
              : invalidTone
                ? '#dc2626'
                : '#059669';
            const poly = buildPartPreviewPolygon(part);
            const pathD = partPreviewToPath(poly);
            const partFont = Math.max(14, Math.min(44, safeSpan * 0.024));
            return (
              <g
                key={part.id}
                style={{ cursor: readOnly ? 'pointer' : 'grab' }}
                data-part-id={part.id}
                data-part-name={part.name}
                onPointerDown={(e) => {
                  e.stopPropagation();
                  onSelectPart(part.id);
                  if (readOnly) return;
                  onDragStart?.();
                  try {
                    svgRef.current?.setPointerCapture(e.pointerId);
                  } catch {
                    /* jsdom / unsupported */
                  }
                  setDragState({
                    id: part.id,
                    startClientX: e.clientX,
                    startClientY: e.clientY,
                    origX: part.x_mm,
                    origY: part.y_mm,
                  });
                }}
              >
                <path
                  d={pathD}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSel ? strokeUnit * 1.4 : strokeUnit * 1.1}
                  fillRule="evenodd"
                />
                <text
                  x={poly.centroidX}
                  y={poly.centroidY}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fontSize={partFont}
                  fontWeight="bold"
                  fill="#0f172a"
                  pointerEvents="none"
                >
                  {part.name}
                </text>
              </g>
            );
          })}

          {/* Sheet dimension labels */}
          <text
            x={effW / 2}
            y={-pad * 0.32}
            textAnchor="middle"
            fontSize={Math.max(18, safeSpan * 0.02)}
            fontWeight="bold"
            fill="#1b2538"
            fontFamily="monospace"
          >
            {isCircularSheet ? `Ø${Number(inputDiameterMm)} mm` : `${Math.round(effW)} mm`}
          </text>
          {!isCircularSheet && (
            <text
              x={-pad * 0.35}
              y={effH / 2}
              textAnchor="middle"
              fontSize={Math.max(18, safeSpan * 0.02)}
              fontWeight="bold"
              fill="#1b2538"
              fontFamily="monospace"
              transform={`rotate(-90 ${-pad * 0.35} ${effH / 2})`}
            >
              {Math.round(effH)} mm
            </text>
          )}
        </svg>
      </div>
    </div>
  );
}
