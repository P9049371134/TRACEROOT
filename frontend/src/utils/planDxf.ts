import type { LayoutValidationDTO } from '../types/cutting';
import { extractGeoJsonPolygons } from './cuttingGeometry';

function fmtCoord(v: number): string {
  const clean = Math.abs(v) < 1e-6 ? 0 : v;
  return clean.toFixed(4);
}

/**
 * Exports validated part contours as AutoCAD R12 (AC1009) 2D closed POLYLINEs in millimetres.
 * - Includes formal TABLES / LAYER definitions for strict CAD readers.
 * - Supports Polygon and MultiPolygon geometries including internal holes.
 * - Flips Y axis (maxY - y) to match standard CAD Y-up orientation.
 * - Formats coordinates as fixed decimals (no scientific notation).
 * - Engineering review outlines only (no kerf compensation, lead-ins, or CNC toolpaths).
 */
export function planDxf(layout: LayoutValidationDTO): string {
  if (!layout.valid || !layout.placed_summary.length) {
    throw new Error('Validate a layout first.');
  }

  // Compute global maxY so Y-up flip preserves relative positions of all parts and holes.
  let maxY = -Infinity;
  const extracted = layout.placed_summary.map(({ geometry_json }, i) => {
    const bounds = extractGeoJsonPolygons(geometry_json);
    if (!bounds || !bounds.polygons.length) {
      throw new Error(`Invalid geometry on part ${i + 1}.`);
    }
    if (bounds.maxY > maxY) maxY = bounds.maxY;
    return bounds.polygons;
  });
  if (!Number.isFinite(maxY)) {
    throw new Error('Invalid contour coordinates.');
  }

  const layers = new Set<string>();
  const entities: string[] = [];

  extracted.forEach((polys, partIdx) => {
    polys.forEach((rings, polyIdx) => {
      rings.forEach((ring, ringIdx) => {
        const suffix = polys.length > 1 ? `_${polyIdx + 1}` : '';
        const layer = `PART_${partIdx + 1}${suffix}_${ringIdx ? 'INNER' : 'OUTER'}`;
        const first = ring[0];
        const last = ring.at(-1);
        if (
          !first ||
          !last ||
          ring.length < 4 ||
          first.length < 2 ||
          last.length < 2 ||
          Math.hypot(Number(first[0]) - Number(last[0]), Number(first[1]) - Number(last[1])) > 1e-3
        ) {
          throw new Error('Incomplete contour.');
        }
        layers.add(layer);
        entities.push('0', 'POLYLINE', '8', layer, '66', '1', '10', '0', '20', '0', '30', '0', '70', '1');
        for (const pt of ring.slice(0, -1)) {
          const x = Number(pt[0]);
          const y = Number(pt[1]);
          if (!Number.isFinite(x) || !Number.isFinite(y)) {
            throw new Error('Invalid coordinates.');
          }
          entities.push('0', 'VERTEX', '8', layer, '10', fmtCoord(x), '20', fmtCoord(maxY - y), '30', '0.0000');
        }
        entities.push('0', 'SEQEND', '8', layer);
      });
    });
  });

  const layerTable: string[] = [
    '0', 'SECTION',
    '2', 'TABLES',
    '0', 'TABLE',
    '2', 'LAYER',
    '70', String(layers.size + 1),
    '0', 'LAYER', '2', '0', '70', '0', '62', '7', '6', 'CONTINUOUS',
  ];
  for (const name of layers) {
    layerTable.push('0', 'LAYER', '2', name, '70', '0', '62', name.endsWith('_INNER') ? '1' : '3', '6', 'CONTINUOUS');
  }
  layerTable.push('0', 'ENDTAB', '0', 'ENDSEC');

  return [
    '999', 'TRACEROOT - polygon preview in mm (CAD Y-up) - engineering review only',
    '0', 'SECTION',
    '2', 'HEADER',
    '9', '$ACADVER', '1', 'AC1009',
    '0', 'ENDSEC',
    ...layerTable,
    '0', 'SECTION',
    '2', 'ENTITIES',
    ...entities,
    '0', 'ENDSEC',
    '0', 'EOF',
    '',
  ].join('\r\n');
}
