import { Maximize2, Ruler, ZoomIn, ZoomOut } from 'lucide-react';
import { useState } from 'react';
import { EngineeringGeometryViewer } from './EngineeringGeometryViewer';
import type { GeoJsonShape } from '../utils/cuttingGeometry';

export interface ShapePreviewProps {
  shapeType: string;
  geometryJson?: GeoJsonShape | null;
  lengthMm?: string | number | null;
  widthMm?: string | number | null;
  thicknessMm?: string | number | null;
  diameterMm?: string | number | null;
  innerDiameterMm?: string | number | null;
  baseMm?: string | number | null;
  heightMm?: string | number | null;
  gradeName?: string | null;
  areaMm2?: string | null;
  weightKg?: string | null;
  compact?: boolean;
}

function pos(v: string | number | null | undefined): number | null {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : null;
}

export function ShapePreview({
  shapeType,
  geometryJson,
  lengthMm,
  widthMm,
  thicknessMm,
  diameterMm,
  innerDiameterMm,
  baseMm,
  heightMm,
  gradeName,
  areaMm2,
  weightKg,
  compact = false,
}: ShapePreviewProps) {
  const [zoom, setZoom] = useState(1);
  const [showDims, setShowDims] = useState(!compact);

  if (geometryJson) {
    return (
      <EngineeringGeometryViewer
        title={shapeType.replace(/_/g, ' ')}
        geometryJson={geometryJson}
        shapeType={shapeType}
        lengthMm={lengthMm}
        widthMm={widthMm}
        thicknessMm={thicknessMm}
        diameterMm={diameterMm}
        innerDiameterMm={innerDiameterMm}
        baseMm={baseMm}
        heightMm={heightMm}
        areaMm2={areaMm2}
        weightKg={weightKg}
        gradeName={gradeName}
        compact={compact}
      />
    );
  }

  const shape = shapeType.toUpperCase();
  const L = pos(lengthMm);
  const W = pos(widthMm);
  const T = pos(thicknessMm);
  const D = pos(diameterMm);
  const ID = pos(innerDiameterMm);
  const B = pos(baseMm);
  const H = pos(heightMm);

  const isRect = shape === 'RECTANGULAR_SHEET' || shape === 'PLATE' || shape === 'SQUARE';
  const isCircle = shape === 'CIRCULAR_SHEET';
  const isRing = shape === 'RING';
  const isTriangle = shape === 'TRIANGULAR_PLATE';

  const hasValidGeom =
    (isRect && L !== null && (W !== null || shape === 'SQUARE')) ||
    (isCircle && D !== null) ||
    (isRing && D !== null && ID !== null && ID < D) ||
    (isTriangle && B !== null && H !== null);

  if (!hasValidGeom) {
    if (compact) {
      return (
        <div
          className="flex h-8 w-10 items-center justify-center rounded border border-steel-line bg-steel-bg text-[9px] font-medium text-ink-muted"
          title="Engineering drawing required or dimensions incomplete"
        >
          CAD
        </div>
      );
    }
    return (
      <div className="flex flex-col items-center justify-center rounded-md border border-dashed border-steel-strong bg-steel-bg px-4 py-8 text-center">
        <span className="text-xs font-semibold text-navy">
          {isRect || isCircle || isRing || isTriangle
            ? 'Enter dimensions to preview shape'
            : 'Engineering drawing required'}
        </span>
        <span className="mt-1 text-[11px] text-ink-muted">
          {isRect || isCircle || isRing || isTriangle
            ? 'Accurate proportional geometry renders automatically from mm inputs.'
            : 'Irregular profiles require a real DXF drawing (scheduled in a future release).'}
        </span>
      </div>
    );
  }

  // Compute exact proportional world dimensions (no stretching!)
  const lVal = L ?? 100;
  const wVal = W ?? lVal;
  const dVal = D ?? 100;
  const idVal = ID ?? 0;
  const bVal = B ?? 100;
  const hVal = H ?? 100;

  let worldW = 100;
  let worldH = 100;
  if (isRect) {
    worldW = lVal;
    worldH = shape === 'SQUARE' ? lVal : wVal;
  } else if (isCircle || isRing) {
    worldW = dVal;
    worldH = dVal;
  } else if (isTriangle) {
    worldW = bVal;
    worldH = hVal;
  }

  const maxSpan = Math.max(worldW, worldH);
  const pad = compact ? maxSpan * 0.14 : maxSpan * 0.24;
  const vbW = (worldW + pad * 2) / zoom;
  const vbH = (worldH + pad * 2) / zoom;
  const cx = worldW / 2;
  const cy = worldH / 2;
  const strokeW = maxSpan / (compact ? 45 : 150);
  const fontSize = maxSpan / 22;

  const shapeLabel =
    shape === 'RECTANGULAR_SHEET'
      ? 'Rectangle'
      : shape === 'CIRCULAR_SHEET'
        ? 'Circle'
        : shape === 'RING'
          ? 'Ring / Washer'
          : shape === 'TRIANGULAR_PLATE'
            ? 'Triangle (schematic)'
            : shape.replace(/_/g, ' ');

  return (
    <div className={compact ? 'inline-block' : 'rounded-md border border-steel-line bg-white'}>
      {!compact && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-steel-line px-3 py-2">
          <div>
            <span className="text-xs font-semibold text-navy">{shapeLabel}</span>
            {T !== null && (
              <span className="ml-2 font-mono text-[11px] text-ink-muted">t = {T} mm</span>
            )}
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              aria-label="Zoom out"
              onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
              className="rounded border border-steel-line p-1 text-ink-muted hover:bg-steel-bg"
            >
              <ZoomOut className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              aria-label="Fit to view"
              onClick={() => setZoom(1)}
              className="rounded border border-steel-line p-1 text-ink-muted hover:bg-steel-bg"
            >
              <Maximize2 className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              aria-label="Zoom in"
              onClick={() => setZoom((z) => Math.min(3, Number((z + 0.25).toFixed(2))))}
              className="rounded border border-steel-line p-1 text-ink-muted hover:bg-steel-bg"
            >
              <ZoomIn className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              aria-label="Toggle dimensions"
              onClick={() => setShowDims((s) => !s)}
              className={`rounded border p-1 ${showDims ? 'border-[#10b981] bg-[#ecfdf5] text-[#065f46]' : 'border-steel-line text-ink-muted'}`}
            >
              <Ruler className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}

      <div className={compact ? 'h-8 w-10 overflow-hidden rounded border border-steel-line bg-[#f8fafc]' : 'relative h-56 w-full bg-[#f8fafc] p-2'}>
        <svg
          role="img"
          aria-label={`Proportional 2D preview of ${shapeLabel}`}
          viewBox={`${cx - vbW / 2} ${cy - vbH / 2} ${vbW} ${vbH}`}
          preserveAspectRatio="xMidYMid meet"
          className="h-full w-full"
        >
          {!compact && (
            <defs>
              <pattern id="eng-grid" width={maxSpan / 8} height={maxSpan / 8} patternUnits="userSpaceOnUse">
                <path
                  d={`M ${maxSpan / 8} 0 L 0 0 0 ${maxSpan / 8}`}
                  fill="none"
                  stroke="#e2e8f0"
                  strokeWidth={strokeW * 0.4}
                />
              </pattern>
            </defs>
          )}
          {!compact && (
            <rect
              x={cx - vbW}
              y={cy - vbH}
              width={vbW * 2}
              height={vbH * 2}
              fill="url(#eng-grid)"
            />
          )}

          {isRect && (
            <rect
              x={0}
              y={0}
              width={worldW}
              height={worldH}
              fill="#d1fae5"
              fillOpacity={0.65}
              stroke="#0f766e"
              strokeWidth={strokeW}
            />
          )}
          {isCircle && (
            <circle
              cx={cx}
              cy={cy}
              r={dVal / 2}
              fill="#d1fae5"
              fillOpacity={0.65}
              stroke="#0f766e"
              strokeWidth={strokeW}
            />
          )}
          {isRing && (
            <path
              d={`M ${cx} ${cy - dVal / 2} A ${dVal / 2} ${dVal / 2} 0 1 0 ${cx} ${cy + dVal / 2} A ${dVal / 2} ${dVal / 2} 0 1 0 ${cx} ${cy - dVal / 2} Z M ${cx} ${cy - idVal / 2} A ${idVal / 2} ${idVal / 2} 0 1 1 ${cx} ${cy + idVal / 2} A ${idVal / 2} ${idVal / 2} 0 1 1 ${cx} ${cy - idVal / 2} Z`}
              fill="#d1fae5"
              fillOpacity={0.65}
              fillRule="evenodd"
              stroke="#0f766e"
              strokeWidth={strokeW}
            />
          )}
          {isTriangle && (
            <polygon
              points={`0,0 ${worldW},0 0,${worldH}`}
              fill="#d1fae5"
              fillOpacity={0.65}
              stroke="#0f766e"
              strokeWidth={strokeW}
            />
          )}

          {!compact && showDims && isRect && (
            <>
              <text x={cx} y={worldH + fontSize * 1.4} textAnchor="middle" fontSize={fontSize} fill="#1b2538" fontFamily="monospace">
                L {worldW} mm
              </text>
              <text
                x={-fontSize * 0.9}
                y={cy}
                textAnchor="middle"
                fontSize={fontSize}
                fill="#1b2538"
                fontFamily="monospace"
                transform={`rotate(-90 ${-fontSize * 0.9} ${cy})`}
              >
                W {worldH} mm
              </text>
            </>
          )}
          {!compact && showDims && isCircle && (
            <text x={cx} y={worldH + fontSize * 1.4} textAnchor="middle" fontSize={fontSize} fill="#1b2538" fontFamily="monospace">
              Ø {D} mm
            </text>
          )}
          {!compact && showDims && isRing && (
            <>
              <text x={cx} y={worldH + fontSize * 1.4} textAnchor="middle" fontSize={fontSize} fill="#1b2538" fontFamily="monospace">
                OD {D} mm · ID {ID} mm
              </text>
            </>
          )}
          {!compact && showDims && isTriangle && (
            <>
              <text x={cx} y={worldH + fontSize * 1.4} textAnchor="middle" fontSize={fontSize} fill="#1b2538" fontFamily="monospace">
                Base {B} mm · H {H} mm
              </text>
            </>
          )}
        </svg>
      </div>

      {!compact && (
        <div className="flex flex-wrap justify-between gap-2 border-t border-steel-line px-3 py-2 text-[11px] text-ink-muted">
          <span>{gradeName || 'No grade selected'}</span>
          <span className="font-mono">
            {areaMm2 ? `${Number(areaMm2).toLocaleString('en-IN')} mm²` : '—'}
            {weightKg ? ` · ${Number(weightKg).toLocaleString('en-IN')} kg` : ''}
          </span>
        </div>
      )}
      {!compact && isTriangle && (
        <div className="border-t border-steel-line bg-[#fffbeb] px-3 py-1.5 text-[10px] text-[#92400e]">
          Schematic triangle preview — base and perpendicular height alone do not specify side angles.
        </div>
      )}
    </div>
  );
}
