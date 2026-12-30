import type { PlannedPart } from '../types/cutting';

export interface GeoJsonShape {
  type: string;
  coordinates: unknown;
}

export interface ExtractedBounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  polygons: number[][][][];
  holeCount: number;
}

export interface PartPreviewPolygon {
  outer: Array<[number, number]>;
  holes: Array<Array<[number, number]>>;
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  centroidX: number;
  centroidY: number;
}

export function extractGeoJsonPolygons(geom?: GeoJsonShape | null): ExtractedBounds | null {
  if (!geom || !geom.coordinates) return null;
  let polygons: number[][][][] = [];
  if (geom.type === 'Polygon' && Array.isArray(geom.coordinates)) {
    polygons = [geom.coordinates as number[][][]];
  } else if (geom.type === 'MultiPolygon' && Array.isArray(geom.coordinates)) {
    polygons = geom.coordinates as number[][][][];
  } else {
    return null;
  }

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let holeCount = 0;

  for (const poly of polygons) {
    if (!Array.isArray(poly)) continue;
    if (poly.length > 1) holeCount += poly.length - 1;
    for (const ring of poly) {
      if (!Array.isArray(ring)) continue;
      for (const pt of ring) {
        if (!Array.isArray(pt) || pt.length < 2) continue;
        const x = Number(pt[0]);
        const y = Number(pt[1]);
        if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      }
    }
  }

  if (!Number.isFinite(minX) || !Number.isFinite(maxX) || maxX <= minX || maxY <= minY) {
    return null;
  }
  return { minX, minY, maxX, maxY, polygons, holeCount };
}

export function polygonRingsToPath(rings: number[][][]): string {
  return rings
    .map((ring) => {
      if (!Array.isArray(ring) || ring.length === 0) return '';
      return (
        ring
          .map((pt, i) => `${i === 0 ? 'M' : 'L'}${Number(pt[0]).toFixed(2)},${Number(pt[1]).toFixed(2)}`)
          .join(' ') + ' Z'
      );
    })
    .filter(Boolean)
    .join(' ');
}

export function geoJsonToPath(geom: GeoJsonShape): string {
  const ex = extractGeoJsonPolygons(geom);
  if (!ex) return '';
  return ex.polygons.map((poly) => polygonRingsToPath(poly)).join(' ');
}

export function normalizeRotationDeg(deg: number): number {
  if (!Number.isFinite(deg)) return 0;
  const mod = ((deg % 360) + 360) % 360;
  return mod >= 360 ? 0 : mod;
}

function circleRing(
  cx: number,
  cy: number,
  radius: number,
  segments = 128,
  reverse = false,
): Array<[number, number]> {
  const sign = reverse ? -1 : 1;
  const pts: Array<[number, number]> = [];
  for (let i = 0; i < segments; i++) {
    const a = (sign * 2 * Math.PI * i) / segments;
    pts.push([cx + radius * Math.cos(a), cy + radius * Math.sin(a)]);
  }
  const firstPt = pts[0];
  if (firstPt) pts.push([firstPt[0], firstPt[1]]);
  return pts;
}

function polygonCentroid(ring: Array<[number, number]>): [number, number] {
  let twiceArea = 0;
  let cx = 0;
  let cy = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const p0 = ring[i];
    const p1 = ring[i + 1];
    if (!p0 || !p1) continue;
    const [x0, y0] = p0;
    const [x1, y1] = p1;
    const cross = x0 * y1 - x1 * y0;
    twiceArea += cross;
    cx += (x0 + x1) * cross;
    cy += (y0 + y1) * cross;
  }
  if (Math.abs(twiceArea) < 1e-9) {
    let sx = 0;
    let sy = 0;
    const n = Math.max(1, ring.length - 1);
    for (let i = 0; i < ring.length - 1; i++) {
      const p = ring[i];
      if (!p) continue;
      sx += p[0];
      sy += p[1];
    }
    return [sx / n, sy / n];
  }
  return [cx / (3 * twiceArea), cy / (3 * twiceArea)];
}

function rotatePoint(
  px: number,
  py: number,
  cx: number,
  cy: number,
  cos: number,
  sin: number,
): [number, number] {
  const dx = px - cx;
  const dy = py - cy;
  return [cx + dx * cos - dy * sin, cy + dx * sin + dy * cos];
}

/**
 * Mirrors backend `cutting_geometry.py::build_part_polygon()` exactly:
 * - Same canonical unrotated vertex coordinates
 * - Same rotation matrix around centroid (Shapely affinity.rotate convention)
 * - Same bounding-box min-corner normalization to (0, 0) after rotation
 * - Same translation by (x_mm, y_mm)
 */
export function buildPartPreviewPolygon(
  part: Pick<
    PlannedPart,
    | 'shape_type'
    | 'x_mm'
    | 'y_mm'
    | 'rotation_deg'
    | 'length_mm'
    | 'width_mm'
    | 'diameter_mm'
    | 'inner_diameter_mm'
    | 'base_mm'
    | 'height_mm'
  >,
  circleSegments = 128,
): PartPreviewPolygon {
  const st = part.shape_type.toUpperCase();
  let outer: Array<[number, number]>;
  let holes: Array<Array<[number, number]>> = [];
  let cx = 0;
  let cy = 0;

  if (st === 'RECTANGLE') {
    const l = part.length_mm && part.length_mm > 0 ? part.length_mm : 100;
    const w = part.width_mm && part.width_mm > 0 ? part.width_mm : 100;
    outer = [
      [0, 0],
      [l, 0],
      [l, w],
      [0, w],
      [0, 0],
    ];
    cx = l / 2;
    cy = w / 2;
  } else if (st === 'SQUARE') {
    const s =
      part.length_mm && part.length_mm > 0
        ? part.length_mm
        : part.width_mm && part.width_mm > 0
          ? part.width_mm
          : 100;
    outer = [
      [0, 0],
      [s, 0],
      [s, s],
      [0, s],
      [0, 0],
    ];
    cx = s / 2;
    cy = s / 2;
  } else if (st === 'CIRCLE') {
    const r = (part.diameter_mm && part.diameter_mm > 0 ? part.diameter_mm : 100) / 2;
    outer = circleRing(r, r, r, circleSegments);
    cx = r;
    cy = r;
  } else if (st === 'RING') {
    const d = part.diameter_mm && part.diameter_mm > 0 ? part.diameter_mm : 100;
    const id = part.inner_diameter_mm && part.inner_diameter_mm > 0 ? Math.min(part.inner_diameter_mm, d - 1) : d * 0.4;
    const ro = d / 2;
    const ri = id / 2;
    outer = circleRing(ro, ro, ro, circleSegments);
    holes = [circleRing(ro, ro, ri, circleSegments, true)];
    cx = ro;
    cy = ro;
  } else {
    // TRIANGLE — exact match to backend [(0,0), (base,0), (0,height)]
    const b = part.base_mm && part.base_mm > 0 ? part.base_mm : 100;
    const h = part.height_mm && part.height_mm > 0 ? part.height_mm : 100;
    outer = [
      [0, 0],
      [b, 0],
      [0, h],
      [0, 0],
    ];
    [cx, cy] = polygonCentroid(outer);
  }

  const rot = normalizeRotationDeg(part.rotation_deg ?? 0);
  if (rot !== 0) {
    const rad = (rot * Math.PI) / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    outer = outer.map(([px, py]) => rotatePoint(px, py, cx, cy, cos, sin));
    holes = holes.map((ring) => ring.map(([px, py]) => rotatePoint(px, py, cx, cy, cos, sin)));
    let rMinX = Infinity;
    let rMinY = Infinity;
    for (const [px, py] of outer) {
      if (px < rMinX) rMinX = px;
      if (py < rMinY) rMinY = py;
    }
    outer = outer.map(([px, py]) => [px - rMinX, py - rMinY]);
    holes = holes.map((ring) => ring.map(([px, py]) => [px - rMinX, py - rMinY]));
  }

  const ox = Number.isFinite(part.x_mm) ? part.x_mm : 0;
  const oy = Number.isFinite(part.y_mm) ? part.y_mm : 0;
  outer = outer.map(([px, py]) => [px + ox, py + oy]);
  holes = holes.map((ring) => ring.map(([px, py]) => [px + ox, py + oy]));

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [px, py] of outer) {
    if (px < minX) minX = px;
    if (py < minY) minY = py;
    if (px > maxX) maxX = px;
    if (py > maxY) maxY = py;
  }
  const [finalCx, finalCy] = polygonCentroid(outer);
  return { outer, holes, minX, minY, maxX, maxY, centroidX: finalCx, centroidY: finalCy };
}

export function partPreviewToPath(poly: PartPreviewPolygon): string {
  const rings = [poly.outer, ...poly.holes];
  return rings
    .map(
      (ring) =>
        ring.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(2)},${y.toFixed(2)}`).join(' ') +
        ' Z',
    )
    .join(' ');
}

export function buildCircleSvgPath(cx: number, cy: number, r: number): string {
  return `M ${cx},${cy - r} A ${r},${r} 0 1,0 ${cx},${cy + r} A ${r},${r} 0 1,0 ${cx},${cy - r} Z`;
}
