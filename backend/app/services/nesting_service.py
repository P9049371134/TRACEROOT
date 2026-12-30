"""True-shape heuristic nesting engine using Shapely 2.x.

Supports rectangular, circular, ring, triangular, hexagonal, polygonal, DXF GeoJSON
parts (including interior holes), and irregular remnants with cutouts.
All results are explicitly labeled as heuristic — never claimed mathematically optimal.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any

from shapely.affinity import rotate as shp_rotate
from shapely.affinity import translate as shp_translate
from shapely.geometry import MultiPolygon, Point, Polygon, mapping, shape
from shapely.ops import unary_union
from shapely.prepared import prep


def build_part_polygon(spec: dict[str, Any]) -> Polygon:
    """Build a normalized origin-aligned (minx=0, miny=0) Shapely Polygon for any part shape."""
    geom_raw = spec.get("geometry_json")
    if geom_raw:
        g = shape(geom_raw)
        if g.get("type") if isinstance(g, dict) else False:
            pass
        if isinstance(g, MultiPolygon):
            poly = max(g.geoms, key=lambda p: p.area)
        elif isinstance(g, Polygon):
            poly = g
        else:
            raise ValueError("Unsupported GeoJSON geometry type for nesting part.")
        minx, miny, _, _ = poly.bounds
        return shp_translate(poly, xoff=-minx, yoff=-miny)

    st = str(spec.get("shape_type") or "RECTANGLE").upper()
    if st in {"RECTANGLE", "RECTANGULAR_SHEET", "SQUARE", "PLATE"}:
        w = float(spec.get("length_mm") or spec.get("width_mm") or 0)
        h = float(spec.get("width_mm") or spec.get("height_mm") or w)
        if w <= 0 or h <= 0:
            raise ValueError("Rectangle/square dimensions must be positive.")
        return Polygon([(0, 0), (w, 0), (w, h), (0, h)])

    if st in {"CIRCLE", "CIRCULAR_SHEET"}:
        d = float(spec.get("diameter_mm") or 0)
        if d <= 0:
            raise ValueError("Circle diameter must be positive.")
        r = d / 2.0
        return Point(r, r).buffer(r, quad_segs=32)

    if st == "RING":
        od = float(spec.get("diameter_mm") or 0)
        id_ = float(spec.get("inner_diameter_mm") or 0)
        if od <= 0 or id_ <= 0 or id_ >= od:
            raise ValueError("Ring requires 0 < inner_diameter_mm < diameter_mm.")
        r_out, r_in = od / 2.0, id_ / 2.0
        outer = Point(r_out, r_out).buffer(r_out, quad_segs=32)
        inner = Point(r_out, r_out).buffer(r_in, quad_segs=32)
        return Polygon(outer.exterior.coords, [inner.exterior.coords])

    if st in {"TRIANGLE", "TRIANGULAR_PLATE"}:
        b = float(spec.get("base_mm") or spec.get("length_mm") or 0)
        h = float(spec.get("height_mm") or spec.get("width_mm") or 0)
        if b <= 0 or h <= 0:
            raise ValueError("Triangle base and height must be positive.")
        return Polygon([(0, 0), (b, 0), (0, h)])

    if st == "HEXAGON":
        d = float(spec.get("diameter_mm") or spec.get("length_mm") or 0)
        if d <= 0:
            raise ValueError("Hexagon diameter must be positive.")
        r = d / 2.0
        pts = [
            (r + r * math.cos(math.radians(60 * i)), r + r * math.sin(math.radians(60 * i)))
            for i in range(6)
        ]
        minx = min(p[0] for p in pts)
        miny = min(p[1] for p in pts)
        return Polygon([(x - minx, y - miny) for x, y in pts])

    raise ValueError(f"Unsupported nesting part shape type: {st}")


def build_stock_polygon(spec: dict[str, Any]) -> Polygon:
    """Build a Shapely Polygon for any sheet or irregular remnant (preserving cutouts)."""
    geom_raw = spec.get("geometry_json")
    if geom_raw:
        if isinstance(geom_raw, dict) and geom_raw.get("type") == "FeatureCollection":
            feats = geom_raw.get("features") or []
            polys = [shape(f["geometry"]) for f in feats if f.get("geometry")]
            u = unary_union(polys)
        else:
            u = shape(geom_raw)
        if isinstance(u, MultiPolygon):
            poly = max(u.geoms, key=lambda p: p.area)
        elif isinstance(u, Polygon):
            poly = u
        else:
            raise ValueError("Stock GeoJSON must resolve to a Polygon.")
        if not poly.is_valid:
            fixed = poly.buffer(0)
            if isinstance(fixed, Polygon):
                poly = fixed
            elif isinstance(fixed, MultiPolygon):
                poly = max(fixed.geoms, key=lambda p: p.area)
        return poly

    return build_part_polygon(spec)


@dataclass
class _ExpandedPart:
    part_id: str
    label: str
    poly: Polygon
    area: float
    bbox_w: float
    bbox_h: float
    allowed_rotations: list[float]


def _rotate_normalized(poly: Polygon, angle_deg: float) -> Polygon:
    r = shp_rotate(poly, angle_deg, origin=(0, 0)) if angle_deg != 0 else poly
    minx, miny, _, _ = r.bounds
    return shp_translate(r, xoff=-minx, yoff=-miny)


def _candidate_points(
    usable_poly: Polygon,
    placed_polys: list[Polygon],
    gap: float,
    step: float,
    allow_part_in_hole: bool,
) -> list[tuple[float, float]]:
    """Generate smart bottom-left + polygon-vertex + hole-interior candidate anchor points."""
    minx, miny, maxx, maxy = usable_poly.bounds
    pts: list[tuple[float, float]] = [(minx, miny)]

    # Corner/edge anchor points derived from already-placed polygons
    for p in placed_polys:
        pmx, pmy, pxx, pxy = p.bounds
        pts.extend(
            [
                (pxx + gap, pmy),
                (pmx, pxy + gap),
                (pxx + gap, miny),
                (minx, pxy + gap),
            ]
        )
        # Allow nesting inside large holes of placed parts when enabled
        if allow_part_in_hole and p.interiors:
            for hole in p.interiors:
                hp = Polygon(hole)
                hmx, hmy, _, _ = hp.bounds
                pts.append((hmx + gap, hmy + gap))

    # Coarse grid fallback across usable sheet for irregular shapes & tight packing
    gx = minx
    cols = 0
    while gx <= maxx and cols < 14:
        gy = miny
        rows = 0
        while gy <= maxy and rows < 14:
            pts.append((gx, gy))
            gy += step
            rows += 1
        gx += step
        cols += 1

    # Deduplicate rounded coordinates and order bottom-left (Y primary, X secondary)
    seen: set[tuple[int, int]] = set()
    uniq: list[tuple[float, float]] = []
    for x, y in pts:
        key = (round(x * 10), round(y * 10))
        if key not in seen:
            seen.add(key)
            uniq.append((x, y))
    uniq.sort(key=lambda pt: (round(pt[1], 1), round(pt[0], 1)))
    return uniq


def _run_single_strategy(
    *,
    strategy_name: str,
    strategy_label: str,
    stocks: list[dict[str, Any]],
    parts: list[_ExpandedPart],
    edge_margin_mm: float,
    spacing_mm: float,
    kerf_mm: float,
    allow_part_in_hole: bool,
    deadline: float,
) -> dict[str, Any]:
    gap = max(spacing_mm, kerf_mm)
    # Sort parts according to strategy heuristic
    if strategy_name == "MAX_UTILIZATION":
        ordered = sorted(parts, key=lambda p: p.area, reverse=True)
    elif strategy_name == "MIN_SHEETS":
        ordered = sorted(parts, key=lambda p: max(p.bbox_w, p.bbox_h), reverse=True)
    elif strategy_name == "MAX_REMNANT":
        ordered = sorted(parts, key=lambda p: (p.bbox_h, p.area), reverse=True)
    else:  # FAST
        ordered = list(parts)

    sheet_states: list[dict[str, Any]] = []
    for st in stocks:
        sp = build_stock_polygon(st)
        usable = sp.buffer(-edge_margin_mm) if edge_margin_mm > 0 else sp
        if isinstance(usable, MultiPolygon):
            usable = max(usable.geoms, key=lambda g: g.area)
        if not isinstance(usable, Polygon) or usable.is_empty or usable.area <= 1.0:
            continue
        sheet_states.append(
            {
                "stock": st,
                "stock_poly": sp,
                "usable_poly": usable,
                "prep_usable": prep(usable),
                "placed": [],  # raw Polygon
                "placed_meta": [],
                "buffered": [],  # Polygon buffered by gap/2 for collision check
                "used_area": 0.0,
            }
        )

    unplaced: list[dict[str, Any]] = []
    timed_out = False

    for part in ordered:
        if time.monotonic() > deadline:
            timed_out = True
            unplaced.append({"part_id": part.part_id, "label": part.label, "reason": "Time limit reached"})
            continue

        rot_list = part.allowed_rotations[:1] if strategy_name == "FAST" else part.allowed_rotations
        placed_ok = False

        for s_idx, ss in enumerate(sheet_states):
            usable: Polygon = ss["usable_poly"]
            prep_usable = ss["prep_usable"]
            uminx, uminy, umaxx, umaxy = usable.bounds
            step = max(25.0, min(umaxx - uminx, umaxy - uminy) / 8.0)
            cands = _candidate_points(usable, ss["placed"], gap, step, allow_part_in_hole)

            best_choice: tuple[tuple[float, float], float, Polygon, float, float] | None = None
            max_checks = 40 if strategy_name == "FAST" else 110

            for rot in rot_list:
                rot_poly = _rotate_normalized(part.poly, rot)
                _, _, rw, rh = rot_poly.bounds
                if rw > (umaxx - uminx) + 1e-4 or rh > (umaxy - uminy) + 1e-4:
                    continue
                for cx, cy in cands[:max_checks]:
                    if cx + rw > umaxx + 1e-3 or cy + rh > umaxy + 1e-3:
                        continue
                    shifted = shp_translate(rot_poly, xoff=cx, yoff=cy)
                    # Exact geometric containment inside usable stock (respects holes/cutouts & circular/irregular edges!)
                    if not prep_usable.contains(shifted):
                        continue
                    # Exact clearance collision check against already-placed parts
                    collision = False
                    check_poly = shifted.buffer(gap * 0.499) if gap > 0 else shifted
                    for existing in ss["buffered"]:
                        if check_poly.intersects(existing):
                            collision = True
                            break
                    if collision:
                        continue
                    # Score: lower Y (pack bottom) for MAX_REMNANT/MIN_SHEETS, lower X+Y for others
                    score = (
                        (cy + rh, cx + rw)
                        if strategy_name == "MAX_REMNANT"
                        else (round(cy, 1), round(cx, 1))
                    )
                    if best_choice is None or score < best_choice[0]:
                        best_choice = (score, rot, shifted, cx, cy)
                        if strategy_name == "FAST":
                            break
                if best_choice is not None and strategy_name == "FAST":
                    break

            if best_choice is not None:
                _, rot, shifted, cx, cy = best_choice
                ss["placed"].append(shifted)
                ss["buffered"].append(shifted.buffer(gap * 0.499) if gap > 0 else shifted)
                ss["used_area"] += part.area
                ss["placed_meta"].append(
                    {
                        "sheet_index": s_idx,
                        "stock_id": ss["stock"].get("id"),
                        "stock_label": ss["stock"].get("label") or f"Sheet {s_idx + 1}",
                        "part_id": part.part_id,
                        "label": part.label,
                        "x_mm": round(cx, 3),
                        "y_mm": round(cy, 3),
                        "rotation_deg": rot,
                        "area_mm2": round(part.area, 3),
                        "perimeter_mm": round(float(shifted.length), 3),
                        "polygon_geojson": mapping(shifted),
                    }
                )
                placed_ok = True
                break

        if not placed_ok:
            unplaced.append(
                {
                    "part_id": part.part_id,
                    "label": part.label,
                    "reason": "Did not fit inside available sheets with current margin/spacing/rotation.",
                }
            )

    used_sheets = [ss for ss in sheet_states if ss["placed_meta"]]
    total_stock_area = sum(float(ss["stock_poly"].area) for ss in used_sheets)
    total_used_area = sum(float(ss["used_area"]) for ss in used_sheets)
    util_pct = (total_used_area / total_stock_area * 100.0) if total_stock_area > 0 else 0.0

    # Calculate true remaining sheet geometry per used sheet
    sheets_summary: list[dict[str, Any]] = []
    all_placements: list[dict[str, Any]] = []
    for idx, ss in enumerate(used_sheets):
        sp: Polygon = ss["stock_poly"]
        cut_union = unary_union(ss["placed"]) if ss["placed"] else None
        remnant = sp.difference(cut_union) if cut_union is not None else sp
        rem_area = float(remnant.area) if not remnant.is_empty else 0.0
        sheet_area = float(sp.area)
        sheets_summary.append(
            {
                "sheet_index": idx,
                "stock_id": ss["stock"].get("id"),
                "stock_label": ss["stock"].get("label") or f"Sheet {idx + 1}",
                "sheet_area_mm2": round(sheet_area, 2),
                "parts_area_mm2": round(float(ss["used_area"]), 2),
                "remaining_area_mm2": round(rem_area, 2),
                "utilization_pct": round((float(ss["used_area"]) / sheet_area * 100.0) if sheet_area > 0 else 0.0, 2),
                "part_count": len(ss["placed_meta"]),
                "stock_geojson": mapping(sp),
                "remnant_geojson": mapping(remnant) if not remnant.is_empty else None,
            }
        )
        all_placements.extend(ss["placed_meta"])

    total_cost: float | None = None
    if used_sheets and all(ss["stock"].get("unit_cost") is not None for ss in used_sheets):
        total_cost = round(sum(float(ss["stock"]["unit_cost"]) for ss in used_sheets), 2)

    return {
        "strategy": strategy_name,
        "label": strategy_label,
        "is_heuristic": True,
        "placed_count": len(all_placements),
        "unplaced_count": len(unplaced),
        "unplaced": unplaced,
        "sheets_used": len(used_sheets),
        "utilization_pct": round(util_pct, 2),
        "total_parts_area_mm2": round(total_used_area, 2),
        "total_stock_area_mm2": round(total_stock_area, 2),
        "total_remaining_area_mm2": round(max(0.0, total_stock_area - total_used_area), 2),
        "estimated_stock_cost_inr": total_cost,
        "timed_out": timed_out,
        "sheets": sheets_summary,
        "placements": all_placements,
    }


def run_true_shape_nesting(
    *,
    stocks: list[dict[str, Any]],
    parts: list[dict[str, Any]],
    edge_margin_mm: float = 10.0,
    spacing_mm: float = 8.0,
    kerf_mm: float = 1.5,
    allowed_rotations: list[float] | None = None,
    allow_part_in_hole: bool = False,
    time_limit_ms: int = 4000,
) -> dict[str, Any]:
    """Run multi-strategy heuristic true-shape nesting within a bounded CPU budget."""
    t0 = time.monotonic()
    deadline = t0 + max(0.5, min(15.0, time_limit_ms / 1000.0))
    default_rots = allowed_rotations if allowed_rotations else [0.0, 90.0, 180.0, 270.0]

    expanded: list[_ExpandedPart] = []
    for spec in parts:
        poly = build_part_polygon(spec)
        qty = max(1, int(spec.get("quantity", 1)))
        base_id = str(spec.get("id") or spec.get("label") or "PART")
        base_label = str(spec.get("label") or base_id)
        p_rots = spec.get("allowed_rotations") or default_rots
        _, _, bw, bh = poly.bounds
        for i in range(qty):
            expanded.append(
                _ExpandedPart(
                    part_id=base_id,
                    label=f"{base_label}-{i + 1}" if qty > 1 else base_label,
                    poly=poly,
                    area=float(poly.area),
                    bbox_w=float(bw),
                    bbox_h=float(bh),
                    allowed_rotations=[float(a) for a in p_rots],
                )
            )

    strategies = [
        ("MAX_UTILIZATION", "Max Utilization (Area Desc, Multi-Rotation)"),
        ("MIN_SHEETS", "Min Sheets (Longest Edge First)"),
        ("MAX_REMNANT", "Max Reusable Remnant (Compact Bottom-Left)"),
        ("FAST", "Fast Heuristic (Single Orientation)"),
    ]

    candidates = [
        _run_single_strategy(
            strategy_name=name,
            strategy_label=label,
            stocks=stocks,
            parts=expanded,
            edge_margin_mm=edge_margin_mm,
            spacing_mm=spacing_mm,
            kerf_mm=kerf_mm,
            allow_part_in_hole=allow_part_in_hole,
            deadline=deadline,
        )
        for name, label in strategies
    ]

    # Rank best candidate: most placed parts, fewest sheets, highest utilization
    candidates.sort(
        key=lambda c: (-c["placed_count"], c["sheets_used"], -c["utilization_pct"])
    )
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    best = candidates[0] if candidates else None
    status = "FAILED"
    if best:
        status = "COMPLETED" if best["unplaced_count"] == 0 else ("PARTIAL" if best["placed_count"] > 0 else "FAILED")

    return {
        "status": status,
        "execution_ms": elapsed_ms,
        "heuristic_notice": (
            "Heuristic true-shape nesting using Shapely polygon geometry. "
            "Candidate layouts are compared across strategies and are not claimed to be mathematically optimal."
        ),
        "best_utilization_pct": best["utilization_pct"] if best else 0.0,
        "sheets_used": best["sheets_used"] if best else 0,
        "total_parts_requested": len(expanded),
        "candidates": candidates,
    }
