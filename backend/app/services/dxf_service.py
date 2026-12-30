"""Safe, accurate DXF parsing, validation, normalization, repair & export service.

Uses ezdxf (pure Python) + Shapely 2.x. Never silently discards unsupported geometry
and never infers material thickness without explicit metadata.
"""

from __future__ import annotations

import hashlib
import io
import math
import re
import uuid
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.lldxf.const import DXFError
from shapely.geometry import LineString, MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union

MAX_ENTITIES = 25_000
MAX_INSERT_DEPTH = 4
DEFAULT_STITCH_TOL_MM = 0.05
DEFAULT_CURVE_SEG_MM = 0.5  # chord sagitta approximation tolerance

INSUNITS_MAP: dict[int, tuple[str, float]] = {
    0: ("unitless", 1.0),
    1: ("in", 25.4),
    2: ("ft", 304.8),
    4: ("mm", 1.0),
    5: ("cm", 10.0),
    6: ("m", 1000.0),
}

UNIT_OVERRIDE_SCALE: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "in": 25.4,
    "ft": 304.8,
}

SUPPORTED_TYPES = frozenset(
    {"LINE", "ARC", "CIRCLE", "ELLIPSE", "LWPOLYLINE", "POLYLINE", "SPLINE", "INSERT"}
)


def sanitize_dxf_filename(filename: str) -> str:
    base = Path(filename or "drawing.dxf").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._") or "drawing.dxf"
    if not cleaned.lower().endswith(".dxf"):
        cleaned = f"{cleaned}.dxf"
    return cleaned[:200]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class DxfParseResult:
    dxf_version: str
    declared_units: str
    effective_units: str
    unit_scale_to_mm: float
    conversion_tolerance_mm: float
    layers: list[dict[str, Any]]
    entities_summary: dict[str, int]
    unsupported_entities: list[dict[str, Any]]
    geometry_geojson: dict[str, Any]
    validation_issues: list[dict[str, Any]]
    is_valid_for_cutting: bool
    bbox: dict[str, float] | None
    net_area_mm2: float
    hole_area_mm2: float
    cutting_perimeter_mm: float
    contour_count: int
    pierce_count: int
    raw_segments: list[list[tuple[float, float]]] = field(default_factory=list)


def _pts_close(a: tuple[float, float], b: tuple[float, float], tol: float) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= tol


def _dedupe_consecutive(
    pts: list[tuple[float, float]], tol: float = 1e-6
) -> list[tuple[float, float]]:
    if not pts:
        return []
    out = [pts[0]]
    for p in pts[1:]:
        if not _pts_close(out[-1], p, tol):
            out.append(p)
    return out


def _arc_points(
    cx: float,
    cy: float,
    r: float,
    start_deg: float,
    end_deg: float,
    sagitta_tol: float,
) -> list[tuple[float, float]]:
    if r <= 0:
        return []
    sweep = end_deg - start_deg
    while sweep <= 0:
        sweep += 360.0
    sweep_rad = math.radians(sweep)
    cos_arg = max(-1.0, min(1.0, 1.0 - sagitta_tol / max(r, sagitta_tol + 1e-6)))
    step_rad = max(0.02, 2.0 * math.acos(cos_arg))
    n = max(8, min(360, int(math.ceil(sweep_rad / step_rad))))
    start_rad = math.radians(start_deg)
    return [
        (
            cx + r * math.cos(start_rad + sweep_rad * i / n),
            cy + r * math.sin(start_rad + sweep_rad * i / n),
        )
        for i in range(n + 1)
    ]


def _bulge_arc_points(
    p0: tuple[float, float],
    p1: tuple[float, float],
    bulge: float,
    sagitta_tol: float,
) -> list[tuple[float, float]]:
    if abs(bulge) < 1e-9 or _pts_close(p0, p1, 1e-9):
        return [p0, p1]
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    chord = math.hypot(dx, dy)
    theta = 4.0 * math.atan(bulge)
    sin_half = math.sin(abs(theta) / 2.0)
    if sin_half < 1e-9:
        return [p0, p1]
    radius = chord / (2.0 * sin_half)
    # Distance from midpoint to center
    d = radius * math.cos(abs(theta) / 2.0)
    mx, my = (p0[0] + p1[0]) / 2.0, (p0[1] + p1[1]) / 2.0
    # Left normal of p0->p1
    nx, ny = -dy / chord, dx / chord
    sign = 1.0 if bulge > 0 else -1.0
    # For |theta| > pi, center flips side
    if abs(theta) > math.pi:
        sign = -sign
    cx, cy = mx + sign * nx * d, my + sign * ny * d
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    cos_arg = max(-1.0, min(1.0, 1.0 - sagitta_tol / max(radius, sagitta_tol + 1e-6)))
    step_rad = max(0.03, 2.0 * math.acos(cos_arg))
    n = max(4, min(128, int(math.ceil(abs(theta) / step_rad))))
    return [
        (cx + radius * math.cos(a0 + theta * i / n), cy + radius * math.sin(a0 + theta * i / n))
        for i in range(n + 1)
    ]


def _iter_expanded_entities(
    entities: Any,
    depth: int,
    counter: list[int],
    unsupported: list[dict[str, Any]],
) -> list[Any]:
    out: list[Any] = []
    for ent in entities:
        counter[0] += 1
        if counter[0] > MAX_ENTITIES:
            raise ValueError(f"DXF exceeds maximum allowed entity count ({MAX_ENTITIES}).")
        etype = ent.dxftype()
        if etype == "INSERT":
            if depth >= MAX_INSERT_DEPTH:
                unsupported.append(
                    {
                        "entity_type": "INSERT",
                        "layer": getattr(ent.dxf, "layer", "0"),
                        "reason": f"Block nesting exceeded max depth ({MAX_INSERT_DEPTH}).",
                    }
                )
                continue
            try:
                virt = list(ent.virtual_entities())
                out.extend(_iter_expanded_entities(virt, depth + 1, counter, unsupported))
            except Exception as exc:
                unsupported.append(
                    {
                        "entity_type": "INSERT",
                        "layer": getattr(ent.dxf, "layer", "0"),
                        "reason": f"Failed to expand block reference: {exc}",
                    }
                )
        elif etype in SUPPORTED_TYPES:
            out.append(ent)
        else:
            unsupported.append(
                {
                    "entity_type": etype,
                    "layer": getattr(ent.dxf, "layer", "0"),
                    "reason": f"Entity type '{etype}' is not supported for cut contour extraction.",
                }
            )
    return out


def _stitch_open_chains(
    chains: list[list[tuple[float, float]]],
    tol: float,
) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]]]:
    """Stitch open polyline chains whose endpoints meet within tol (mm)."""
    closed: list[list[tuple[float, float]]] = []
    remaining: list[list[tuple[float, float]]] = []

    for c in chains:
        pts = _dedupe_consecutive(c)
        if len(pts) < 2:
            continue
        if len(pts) >= 3 and _pts_close(pts[0], pts[-1], tol):
            pts[-1] = pts[0]
            closed.append(pts)
        else:
            remaining.append(pts)

    changed = True
    while changed and remaining:
        changed = False
        cur = remaining.pop(0)
        if len(cur) >= 3 and _pts_close(cur[0], cur[-1], tol):
            cur[-1] = cur[0]
            closed.append(cur)
            changed = True
            continue
        merged = False
        for idx, cand in enumerate(remaining):
            if _pts_close(cur[-1], cand[0], tol):
                cur = cur + cand[1:]
                remaining.pop(idx)
                merged = True
            elif _pts_close(cur[-1], cand[-1], tol):
                cur = cur + list(reversed(cand))[1:]
                remaining.pop(idx)
                merged = True
            elif _pts_close(cur[0], cand[-1], tol):
                cur = cand + cur[1:]
                remaining.pop(idx)
                merged = True
            elif _pts_close(cur[0], cand[0], tol):
                cur = list(reversed(cand)) + cur[1:]
                remaining.pop(idx)
                merged = True
            if merged:
                if len(cur) >= 3 and _pts_close(cur[0], cur[-1], tol):
                    cur[-1] = cur[0]
                    closed.append(cur)
                else:
                    remaining.insert(0, cur)
                changed = True
                break
        if not merged:
            remaining.append(cur)
            # Avoid infinite loop when no pair connects
            if not changed:
                break

    return closed, remaining


def _build_polygons_with_holes(closed_loops: list[list[tuple[float, float]]]) -> tuple[
    list[Polygon], list[dict[str, Any]]
]:
    """Use even-odd containment hierarchy to classify outer contours vs internal holes."""
    issues: list[dict[str, Any]] = []
    raw_polys: list[Polygon] = []

    for idx, loop in enumerate(closed_loops):
        if len(loop) < 4:
            continue
        poly = Polygon(loop)
        if not poly.is_valid:
            issues.append(
                {
                    "code": "INVALID_POLYGON",
                    "severity": "ERROR",
                    "message": f"Closed contour #{idx + 1} has invalid or self-intersecting geometry.",
                }
            )
            fixed = poly.buffer(0)
            if isinstance(fixed, Polygon) and fixed.is_valid and fixed.area > 1e-4:
                poly = fixed
            elif isinstance(fixed, MultiPolygon):
                for part in fixed.geoms:
                    if part.area > 1e-4:
                        raw_polys.append(part)
                continue
            else:
                continue
        if poly.area <= 1e-4:
            continue
        raw_polys.append(poly)

    # Sort descending by area so parents come before children
    raw_polys.sort(key=lambda p: p.area, reverse=True)
    n = len(raw_polys)
    parents: list[int | None] = [None] * n
    depths: list[int] = [0] * n

    for i in range(n):
        rep = raw_polys[i].representative_point()
        best_parent: int | None = None
        for j in range(i):
            if raw_polys[j].contains(rep):
                best_parent = j
        if best_parent is not None:
            parents[i] = best_parent
            depths[i] = depths[best_parent] + 1

    # Even depth = outer part, odd depth = hole inside its immediate even-depth parent
    outers: dict[int, tuple[Polygon, list[list[tuple[float, float]]]]] = {}
    for i in range(n):
        if depths[i] % 2 == 0:
            outers[i] = (raw_polys[i], [])
        else:
            p = parents[i]
            if p is not None and p in outers:
                outers[p][1].append(list(raw_polys[i].exterior.coords))
            else:
                issues.append(
                    {
                        "code": "INVALID_HOLE",
                        "severity": "WARNING",
                        "message": f"Internal contour #{i + 1} could not be assigned to an outer boundary.",
                    }
                )

    result: list[Polygon] = []
    for outer_poly, holes in outers.values():
        candidate = Polygon(outer_poly.exterior.coords, holes) if holes else outer_poly
        if not candidate.is_valid:
            issues.append(
                {
                    "code": "SELF_INTERSECTION",
                    "severity": "ERROR",
                    "message": "Hole geometry intersects or touches the outer contour illegally.",
                }
            )
            repaired = candidate.buffer(0)
            if isinstance(repaired, Polygon) and repaired.area > 1e-4:
                result.append(repaired)
            elif isinstance(repaired, MultiPolygon):
                result.extend([g for g in repaired.geoms if g.area > 1e-4])
        else:
            result.append(candidate)

    return result, issues


def parse_dxf_bytes(
    data: bytes,
    *,
    unit_override: str | None = None,
    active_layers: list[str] | None = None,
    stitch_tolerance_mm: float = DEFAULT_STITCH_TOL_MM,
    curve_sagitta_mm: float = DEFAULT_CURVE_SEG_MM,
    repair_mode: bool = False,
) -> DxfParseResult:
    """Parse raw DXF bytes into normalized mm GeoJSON, validation issues, and engineering metrics."""
    try:
        text = data.decode("utf-8", errors="ignore")
        doc = ezdxf.read(io.StringIO(text))
    except (DXFError, Exception) as exc:
        raise ValueError(f"Invalid or unreadable DXF file: {exc}") from exc

    dxf_version = str(doc.dxfversion or "AC1024")
    insunits_raw = int(doc.header.get("$INSUNITS", 0) or 0)
    declared_units, declared_scale = INSUNITS_MAP.get(insunits_raw, ("unitless", 1.0))

    validation_issues: list[dict[str, Any]] = []
    if unit_override and unit_override in UNIT_OVERRIDE_SCALE:
        effective_units = unit_override
        scale = UNIT_OVERRIDE_SCALE[unit_override]
    else:
        effective_units = declared_units if declared_units != "unitless" else "mm"
        scale = declared_scale
        if declared_units == "unitless":
            validation_issues.append(
                {
                    "code": "MISSING_UNITS",
                    "severity": "WARNING",
                    "message": (
                        "DXF header $INSUNITS is unitless (0). Interpreting coordinates as mm. "
                        "Confirm units or re-import with an explicit unit override."
                    ),
                }
            )

    msp = doc.modelspace()
    counter = [0]
    unsupported: list[dict[str, Any]] = []
    expanded = _iter_expanded_entities(msp, 0, counter, unsupported)

    layer_counts: dict[str, int] = {}
    entities_summary: dict[str, int] = {}
    active_set = set(active_layers) if active_layers else None

    closed_loops: list[list[tuple[float, float]]] = []
    open_chains: list[list[tuple[float, float]]] = []
    raw_segments_for_dup: set[tuple[tuple[float, float], tuple[float, float]]] = set()
    dup_count = 0
    zero_len_count = 0

    for ent in expanded:
        etype = ent.dxftype()
        layer = str(getattr(ent.dxf, "layer", "0") or "0")
        layer_counts[layer] = layer_counts.get(layer, 0) + 1
        entities_summary[etype] = entities_summary.get(etype, 0) + 1
        if active_set is not None and layer not in active_set:
            continue

        try:
            if etype == "LINE":
                p0 = (float(ent.dxf.start.x) * scale, float(ent.dxf.start.y) * scale)
                p1 = (float(ent.dxf.end.x) * scale, float(ent.dxf.end.y) * scale)
                if _pts_close(p0, p1, 1e-6):
                    zero_len_count += 1
                    continue
                k0 = (round(p0[0], 3), round(p0[1], 3))
                k1 = (round(p1[0], 3), round(p1[1], 3))
                seg_key = (k0, k1) if k0 <= k1 else (k1, k0)
                if seg_key in raw_segments_for_dup:
                    dup_count += 1
                    if repair_mode:
                        continue
                raw_segments_for_dup.add(seg_key)
                open_chains.append([p0, p1])

            elif etype == "CIRCLE":
                cx = float(ent.dxf.center.x) * scale
                cy = float(ent.dxf.center.y) * scale
                r = float(ent.dxf.radius) * scale
                if r <= 1e-6:
                    zero_len_count += 1
                    continue
                pts = _arc_points(cx, cy, r, 0.0, 360.0, max(0.05, curve_sagitta_mm))
                if len(pts) >= 4:
                    pts[-1] = pts[0]
                    closed_loops.append(pts)

            elif etype == "ARC":
                cx = float(ent.dxf.center.x) * scale
                cy = float(ent.dxf.center.y) * scale
                r = float(ent.dxf.radius) * scale
                sa = float(ent.dxf.start_angle)
                ea = float(ent.dxf.end_angle)
                if r <= 1e-6:
                    zero_len_count += 1
                    continue
                pts = _arc_points(cx, cy, r, sa, ea, max(0.05, curve_sagitta_mm))
                if len(pts) >= 2:
                    open_chains.append(pts)

            elif etype == "ELLIPSE":
                pts = [
                    (float(p.x) * scale, float(p.y) * scale)
                    for p in ent.flattening(max(0.05, curve_sagitta_mm / max(scale, 1e-6)))
                ]
                pts = _dedupe_consecutive(pts)
                if len(pts) >= 3 and _pts_close(pts[0], pts[-1], max(stitch_tolerance_mm, 0.1)):
                    pts[-1] = pts[0]
                    closed_loops.append(pts)
                elif len(pts) >= 2:
                    open_chains.append(pts)

            elif etype == "SPLINE":
                pts = [
                    (float(p.x) * scale, float(p.y) * scale)
                    for p in ent.flattening(max(0.05, curve_sagitta_mm / max(scale, 1e-6)))
                ]
                pts = _dedupe_consecutive(pts)
                if len(pts) >= 3 and (
                    bool(getattr(ent, "closed", False))
                    or _pts_close(pts[0], pts[-1], stitch_tolerance_mm)
                ):
                    pts[-1] = pts[0]
                    closed_loops.append(pts)
                elif len(pts) >= 2:
                    open_chains.append(pts)

            elif etype == "LWPOLYLINE":
                raw = list(ent.get_points("xyb"))
                if not raw:
                    continue
                is_closed = bool(ent.closed)
                pts_acc: list[tuple[float, float]] = []
                n_raw = len(raw)
                seg_limit = n_raw if is_closed else n_raw - 1
                for i in range(seg_limit):
                    x0, y0, bulge = raw[i]
                    x1, y1, _ = raw[(i + 1) % n_raw]
                    p0 = (float(x0) * scale, float(y0) * scale)
                    p1 = (float(x1) * scale, float(y1) * scale)
                    seg_pts = _bulge_arc_points(p0, p1, float(bulge), max(0.05, curve_sagitta_mm))
                    if not pts_acc:
                        pts_acc.extend(seg_pts)
                    else:
                        pts_acc.extend(seg_pts[1:])
                pts_acc = _dedupe_consecutive(pts_acc)
                if len(pts_acc) >= 3 and (is_closed or _pts_close(pts_acc[0], pts_acc[-1], stitch_tolerance_mm)):
                    pts_acc[-1] = pts_acc[0]
                    closed_loops.append(pts_acc)
                elif len(pts_acc) >= 2:
                    open_chains.append(pts_acc)

            elif etype == "POLYLINE":
                verts = [
                    (float(v.dxf.location.x) * scale, float(v.dxf.location.y) * scale)
                    for v in ent.vertices
                ]
                verts = _dedupe_consecutive(verts)
                is_closed = bool(getattr(ent, "is_closed", False))
                if len(verts) >= 3 and (is_closed or _pts_close(verts[0], verts[-1], stitch_tolerance_mm)):
                    verts[-1] = verts[0]
                    closed_loops.append(verts)
                elif len(verts) >= 2:
                    open_chains.append(verts)
        except Exception as exc:
            unsupported.append(
                {
                    "entity_type": etype,
                    "layer": layer,
                    "reason": f"Geometry conversion error: {exc}",
                }
            )

    if zero_len_count > 0:
        validation_issues.append(
            {
                "code": "ZERO_LENGTH_ENTITY",
                "severity": "WARNING",
                "message": f"Detected {zero_len_count} zero-length entity(ies).",
            }
        )
    if dup_count > 0:
        validation_issues.append(
            {
                "code": "DUPLICATE_SEGMENT",
                "severity": "WARNING",
                "message": (
                    f"Detected {dup_count} duplicate line segment(s)."
                    + (" Removed in repaired revision." if repair_mode else "")
                ),
            }
        )
    if unsupported:
        validation_issues.append(
            {
                "code": "UNSUPPORTED_ENTITY",
                "severity": "WARNING",
                "message": f"{len(unsupported)} unsupported entity(ies) reported and excluded from cut contours.",
            }
        )

    eff_tol = max(stitch_tolerance_mm, 0.25 if repair_mode else stitch_tolerance_mm)
    stitched_closed, remaining_open = _stitch_open_chains(open_chains, eff_tol)
    all_closed = closed_loops + stitched_closed

    if remaining_open:
        validation_issues.append(
            {
                "code": "OPEN_CONTOUR",
                "severity": "ERROR",
                "message": f"{len(remaining_open)} open contour(s) remain unclosed beyond {eff_tol:.3f} mm tolerance.",
            }
        )

    polygons, poly_issues = _build_polygons_with_holes(all_closed)
    validation_issues.extend(poly_issues)

    # Normalize coordinates so bounding box min_x/min_y starts at (0, 0) while preserving relative geometry
    net_area = 0.0
    hole_area = 0.0
    cutting_perimeter = 0.0
    contour_count = 0
    pierce_count = 0
    bbox: dict[str, float] | None = None
    geojson: dict[str, Any] = {"type": "FeatureCollection", "features": []}

    if polygons:
        combined = unary_union(polygons)
        minx, miny, maxx, maxy = combined.bounds
        width_mm = maxx - minx
        height_mm = maxy - miny
        bbox = {
            "min_x": round(minx, 4),
            "min_y": round(miny, 4),
            "max_x": round(maxx, 4),
            "max_y": round(maxy, 4),
            "width_mm": round(width_mm, 4),
            "height_mm": round(height_mm, 4),
        }
        if max(width_mm, height_mm) < 0.1 or max(width_mm, height_mm) > 25000.0:
            validation_issues.append(
                {
                    "code": "SUSPICIOUS_SCALE",
                    "severity": "WARNING",
                    "message": (
                        f"Bounding box ({width_mm:.2f} × {height_mm:.2f} mm) looks unusually "
                        "small or large — verify drawing units."
                    ),
                }
            )

        norm_polys = [
            Polygon(
                [(x - minx, y - miny) for x, y in p.exterior.coords],
                [[(x - minx, y - miny) for x, y in r.coords] for r in p.interiors],
            )
            for p in polygons
        ]
        for p in norm_polys:
            net_area += float(p.area)
            cutting_perimeter += float(p.exterior.length)
            contour_count += 1
            pierce_count += 1
            for hole in p.interiors:
                hole_area += float(Polygon(hole).area)
                cutting_perimeter += float(hole.length)
                contour_count += 1
                pierce_count += 1

        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {
                        "kind": "PART_CONTOUR",
                        "hole_count": len(p.interiors),
                        "area_mm2": round(float(p.area), 4),
                    },
                    "geometry": mapping(p),
                }
                for p in norm_polys
            ],
        }
        # Also include normalized open chains for transparent viewer display
        for chain in remaining_open:
            geojson["features"].append(
                {
                    "type": "Feature",
                    "properties": {"kind": "OPEN_CONTOUR"},
                    "geometry": mapping(LineString([(x - minx, y - miny) for x, y in chain])),
                }
            )
    elif remaining_open:
        all_pts = [p for c in remaining_open for p in c]
        minx = min(p[0] for p in all_pts)
        miny = min(p[1] for p in all_pts)
        maxx = max(p[0] for p in all_pts)
        maxy = max(p[1] for p in all_pts)
        bbox = {
            "min_x": round(minx, 4),
            "min_y": round(miny, 4),
            "max_x": round(maxx, 4),
            "max_y": round(maxy, 4),
            "width_mm": round(maxx - minx, 4),
            "height_mm": round(maxy - miny, 4),
        }
        for chain in remaining_open:
            geojson["features"].append(
                {
                    "type": "Feature",
                    "properties": {"kind": "OPEN_CONTOUR"},
                    "geometry": mapping(LineString([(x - minx, y - miny) for x, y in chain])),
                }
            )

    has_error = any(i["severity"] == "ERROR" for i in validation_issues)
    is_valid_for_cutting = bool(polygons) and not has_error

    layers = [
        {
            "name": name,
            "entity_count": cnt,
            "selected": True if active_set is None else (name in active_set),
        }
        for name, cnt in sorted(layer_counts.items())
    ]

    return DxfParseResult(
        dxf_version=dxf_version,
        declared_units=declared_units,
        effective_units=effective_units,
        unit_scale_to_mm=scale,
        conversion_tolerance_mm=eff_tol,
        layers=layers,
        entities_summary=entities_summary,
        unsupported_entities=unsupported,
        geometry_geojson=geojson,
        validation_issues=validation_issues,
        is_valid_for_cutting=is_valid_for_cutting,
        bbox=bbox,
        net_area_mm2=round(net_area, 4),
        hole_area_mm2=round(hole_area, 4),
        cutting_perimeter_mm=round(cutting_perimeter, 4),
        contour_count=contour_count,
        pierce_count=pierce_count,
    )


def estimate_weight_kg(
    area_mm2: float | Decimal | None,
    thickness_mm: float | Decimal | None,
    density_kg_m3: float | Decimal | None,
) -> Decimal | None:
    """Compute part mass strictly when area, thickness AND density are explicitly provided."""
    if area_mm2 is None or thickness_mm is None or density_kg_m3 is None:
        return None
    a = Decimal(str(area_mm2))
    t = Decimal(str(thickness_mm))
    rho = Decimal(str(density_kg_m3))
    if a <= 0 or t <= 0 or rho <= 0:
        return None
    # mm² × mm = mm³ ; 1 m³ = 1e9 mm³
    kg = (a * t * rho) / Decimal("1000000000")
    return kg.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def export_layout_to_dxf_bytes(
    *,
    sheet_polygon: Polygon,
    placements: list[dict[str, Any]],
    remnant_polygons: list[Polygon] | None = None,
    title: str = "TRACEROOT Cutting Layout",
) -> bytes:
    """Export a validated cutting layout as an R2010 DXF in millimetres."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # millimetres
    msp = doc.modelspace()

    for name, color in (
        ("SHEET_OUTLINE", 7),
        ("PARTS_OUTER", 3),
        ("PARTS_HOLES", 1),
        ("REMNANT", 2),
        ("LABELS", 5),
    ):
        if name not in doc.layers:
            doc.layers.add(name, color=color)

    # Sheet outline
    msp.add_lwpolyline(list(sheet_polygon.exterior.coords), close=True, dxfattribs={"layer": "SHEET_OUTLINE"})
    for hole in sheet_polygon.interiors:
        msp.add_lwpolyline(list(hole.coords), close=True, dxfattribs={"layer": "SHEET_OUTLINE"})

    # Placed parts
    for idx, pl in enumerate(placements):
        geom_raw = pl.get("polygon_geojson")
        if geom_raw:
            poly = shape(geom_raw)
            polys = list(poly.geoms) if isinstance(poly, MultiPolygon) else [poly]
            for p in polys:
                if not isinstance(p, Polygon):
                    continue
                msp.add_lwpolyline(list(p.exterior.coords), close=True, dxfattribs={"layer": "PARTS_OUTER"})
                for hole in p.interiors:
                    msp.add_lwpolyline(list(hole.coords), close=True, dxfattribs={"layer": "PARTS_HOLES"})
                c = p.representative_point()
                label = str(pl.get("label") or f"P{idx + 1}")
                msp.add_text(label, dxfattribs={"layer": "LABELS", "height": 12.0}).set_placement((c.x, c.y))

    # Remnants
    for rpoly in remnant_polygons or []:
        if isinstance(rpoly, Polygon) and rpoly.area > 1.0:
            msp.add_lwpolyline(list(rpoly.exterior.coords), close=True, dxfattribs={"layer": "REMNANT"})
            for hole in rpoly.interiors:
                msp.add_lwpolyline(list(hole.coords), close=True, dxfattribs={"layer": "REMNANT"})

    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def store_drawing_file(storage_root: str, org_id: uuid.UUID, data: bytes) -> str:
    """Persist raw uploaded DXF under org-scoped directory with opaque UUID filename."""
    rel = Path("drawings") / str(org_id) / f"{uuid.uuid4().hex}.dxf"
    full = Path(storage_root) / rel
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_bytes(data)
    return str(rel).replace("\\", "/")
