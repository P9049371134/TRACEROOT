"""Authoritative Shapely-based 2D cutting geometry validation & remnant derivation.

Pure deterministic computational geometry (zero AI/ML):
- Parametric shapes: RECTANGLE, SQUARE, CIRCLE, RING (with hole), TRIANGLE
- Supports recutting validated polygonal remnant geometry (GeoJSON Polygon)
- Adaptive curve tessellation bounded by documented sagitta tolerance (default 0.002 mm)
- Separates exact analytical component area from polygonal partition area so zero
  discrepancy is ever concealed or misclassified as scrap/process loss
- Enforces sheet containment with edge_margin_mm
- Enforces pairwise separation >= part_spacing_mm + kerf_width_mm (no overlaps)
- Explicitly documents the pre-CAM kerf allowance model (NOMINAL_OUTWARD_HALF_KERF)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box, mapping, shape
from shapely.ops import unary_union

DEFAULT_MAX_SAGITTA_MM = 0.002
MIN_CIRCLE_SEGMENTS = 128
MAX_CIRCLE_SEGMENTS = 1024
CIRCLE_SEGMENTS = 256  # legacy reference constant; adaptive function is authoritative

TWO_DP = Decimal("0.01")
FOUR_DP = Decimal("0.0001")
PARTITION_TOLERANCE_MM2 = Decimal("1.0")
APPROX_WARNING_THRESHOLD_MM2 = Decimal("10.0")

KERF_MODEL_NAME = "NOMINAL_OUTWARD_HALF_KERF"
KERF_MODEL_NOTE = (
    "Nominal finished component boundary is preserved. Toolpath centreline is assumed "
    "offset outward by kerf_width/2 (and inward by kerf_width/2 on ring inner holes). "
    "Swept kerf area is modeled as (part.buffer(kerf/2) - part) intersected with sheet. "
    "This is a pre-CAM geometric allowance model, not a verified CNC toolpath "
    "(lead-ins, pierces, micro-joints, and rapid moves are not modeled)."
)


class GeometryValidationError(ValueError):
    """Raised on invalid shape parameters, invalid geometry, or failed placement."""


@dataclass(frozen=True)
class RemnantRegion:
    polygon: Polygon
    geometry_json: dict[str, Any]
    area_mm2: Decimal
    bbox_width_mm: Decimal
    bbox_height_mm: Decimal
    is_usable_remnant: bool


@dataclass(frozen=True)
class LayoutValidationResult:
    valid: bool
    errors: list[str]
    warnings: list[str]
    input_area_mm2: Decimal
    component_area_mm2: Decimal
    analytical_component_area_mm2: Decimal
    polygonal_component_area_mm2: Decimal
    approximation_delta_mm2: Decimal
    kerf_loss_area_mm2: Decimal
    reusable_remnant_area_mm2: Decimal
    scrap_area_mm2: Decimal
    discrepancy_area_mm2: Decimal
    utilization_pct: Decimal
    recoverable_pct: Decimal
    curve_tolerance_mm: Decimal
    kerf_model: str
    kerf_model_note: str
    remnant_regions: list[RemnantRegion]
    placed_summary: list[dict[str, Any]]


def _d(val: float, places: Decimal = FOUR_DP) -> Decimal:
    return Decimal(str(round(val, 6))).quantize(places, rounding=ROUND_HALF_UP)


def circle_segments_for_radius(
    radius_mm: float, max_sagitta_mm: float = DEFAULT_MAX_SAGITTA_MM
) -> int:
    """Return a multiple-of-4 segment count bounding chord sagitta <= max_sagitta_mm."""
    if radius_mm <= 0:
        return MIN_CIRCLE_SEGMENTS
    tol = max(1e-5, float(max_sagitta_mm))
    ratio = min(1.0, tol / float(radius_mm))
    if ratio >= 1.0:
        return MIN_CIRCLE_SEGMENTS
    half_angle = math.acos(max(-1.0, 1.0 - ratio))
    needed = math.ceil(math.pi / half_angle) if half_angle > 0 else MAX_CIRCLE_SEGMENTS
    # Round up to multiple of 4 so cardinal extremes (0°, 90°, 180°, 270°) are exact.
    rounded = ((needed + 3) // 4) * 4
    return max(MIN_CIRCLE_SEGMENTS, min(MAX_CIRCLE_SEGMENTS, rounded))


def _circle_ring(
    cx: float, cy: float, radius: float, segments: int, *, reverse: bool = False
) -> list[tuple[float, float]]:
    sign = -1.0 if reverse else 1.0
    return [
        (
            cx + radius * math.cos(sign * 2.0 * math.pi * i / segments),
            cy + radius * math.sin(sign * 2.0 * math.pi * i / segments),
        )
        for i in range(segments)
    ]


def build_sheet_polygon(
    *,
    shape_type: str,
    length_mm: float | None = None,
    width_mm: float | None = None,
    diameter_mm: float | None = None,
    geometry_json: dict[str, Any] | None = None,
    max_sagitta_mm: float = DEFAULT_MAX_SAGITTA_MM,
) -> Polygon | MultiPolygon:
    """Build the authoritative 2D polygon/multipolygon for an input sheet or validated remnant."""
    if geometry_json:
        geom = shape(geometry_json)
        if not isinstance(geom, (Polygon, MultiPolygon)) or not geom.is_valid or geom.area <= 0:
            raise GeometryValidationError(
                "Stored remnant geometry is invalid or not a polygon/multipolygon."
            )
        minx, miny, _, _ = geom.bounds
        return affinity.translate(geom, xoff=-minx, yoff=-miny)

    st = shape_type.upper()
    if st == "REUSABLE_REMNANT":
        raise GeometryValidationError(
            "Irregular reusable remnant is missing verified polygon geometry (geometry_json); "
            "a rectangular bounding box cannot be substituted."
        )

    if st in {"RECTANGULAR_SHEET", "RECTANGLE", "PLATE", "SQUARE"}:
        if length_mm is None or width_mm is None or length_mm <= 0 or width_mm <= 0:
            raise GeometryValidationError("Input sheet requires positive length_mm and width_mm.")
        return box(0.0, 0.0, float(length_mm), float(width_mm))

    if st in {"CIRCULAR_SHEET", "CIRCLE"}:
        if diameter_mm is None or diameter_mm <= 0:
            raise GeometryValidationError("Circular input sheet requires positive diameter_mm.")
        r = float(diameter_mm) / 2.0
        segs = circle_segments_for_radius(r, max_sagitta_mm)
        return Polygon(_circle_ring(r, r, r, segs))

    raise GeometryValidationError(
        f"Input shape '{shape_type}' does not have verifiable 2D flat-sheet geometry for planning."
    )


def build_part_polygon(
    *,
    shape_type: str,
    x_mm: float,
    y_mm: float,
    rotation_deg: float = 0.0,
    length_mm: float | None = None,
    width_mm: float | None = None,
    diameter_mm: float | None = None,
    inner_diameter_mm: float | None = None,
    base_mm: float | None = None,
    height_mm: float | None = None,
    max_sagitta_mm: float = DEFAULT_MAX_SAGITTA_MM,
) -> tuple[Polygon, Decimal]:
    """Build a placed part polygon (adaptive curve tol) and return (polygon, analytical area)."""
    st = shape_type.upper()
    if st == "RECTANGLE":
        if length_mm is None or width_mm is None or length_mm <= 0 or width_mm <= 0:
            raise GeometryValidationError("Rectangle requires positive length_mm and width_mm.")
        raw = box(0.0, 0.0, float(length_mm), float(width_mm))
        exact_area = Decimal(str(length_mm)) * Decimal(str(width_mm))
    elif st == "SQUARE":
        side = length_mm if length_mm is not None else width_mm
        if side is None or side <= 0:
            raise GeometryValidationError("Square requires positive side length (length_mm).")
        raw = box(0.0, 0.0, float(side), float(side))
        exact_area = Decimal(str(side)) * Decimal(str(side))
    elif st == "CIRCLE":
        if diameter_mm is None or diameter_mm <= 0:
            raise GeometryValidationError("Circle requires positive diameter_mm.")
        r = float(diameter_mm) / 2.0
        segs = circle_segments_for_radius(r, max_sagitta_mm)
        raw = Polygon(_circle_ring(r, r, r, segs))
        exact_area = Decimal(str(math.pi)) * Decimal(str(diameter_mm)) ** 2 / Decimal("4")
    elif st == "RING":
        if (
            diameter_mm is None
            or inner_diameter_mm is None
            or diameter_mm <= 0
            or inner_diameter_mm <= 0
            or inner_diameter_mm >= diameter_mm
        ):
            raise GeometryValidationError(
                "Ring requires positive diameter_mm > inner_diameter_mm > 0."
            )
        ro = float(diameter_mm) / 2.0
        ri = float(inner_diameter_mm) / 2.0
        segs_o = circle_segments_for_radius(ro, max_sagitta_mm)
        segs_i = circle_segments_for_radius(ri, max_sagitta_mm)
        outer = _circle_ring(ro, ro, ro, segs_o)
        inner = _circle_ring(ro, ro, ri, segs_i, reverse=True)
        raw = Polygon(outer, [inner])
        exact_area = (
            Decimal(str(math.pi))
            * (Decimal(str(diameter_mm)) ** 2 - Decimal(str(inner_diameter_mm)) ** 2)
            / Decimal("4")
        )
    elif st == "TRIANGLE":
        if base_mm is None or height_mm is None or base_mm <= 0 or height_mm <= 0:
            raise GeometryValidationError("Triangle requires positive base_mm and height_mm.")
        raw = Polygon([(0.0, 0.0), (float(base_mm), 0.0), (0.0, float(height_mm))])
        exact_area = Decimal(str(base_mm)) * Decimal(str(height_mm)) / Decimal("2")
    else:
        raise GeometryValidationError(f"Unsupported parametric part shape '{shape_type}'.")

    if not raw.is_valid:
        raise GeometryValidationError(f"Invalid geometry constructed for shape '{shape_type}'.")

    if rotation_deg:
        cx, cy = raw.centroid.x, raw.centroid.y
        raw = affinity.rotate(raw, rotation_deg, origin=(cx, cy))
        minx, miny, _, _ = raw.bounds
        raw = affinity.translate(raw, xoff=-minx, yoff=-miny)

    placed = affinity.translate(raw, xoff=float(x_mm), yoff=float(y_mm))
    return placed, exact_area.quantize(FOUR_DP, rounding=ROUND_HALF_UP)


def _extract_polygons(geom: Any) -> list[Polygon]:
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    if hasattr(geom, "geoms"):
        out: list[Polygon] = []
        for g in geom.geoms:
            out.extend(_extract_polygons(g))
        return out
    return []


def validate_cutting_layout(
    *,
    sheet_polygon: Polygon | MultiPolygon,
    placements: list[dict[str, Any]],
    edge_margin_mm: float = 0.0,
    part_spacing_mm: float = 0.0,
    kerf_width_mm: float = 0.0,
    min_remnant_area_mm2: float = 40000.0,
    min_remnant_dim_mm: float = 100.0,
    max_sagitta_mm: float = DEFAULT_MAX_SAGITTA_MM,
) -> LayoutValidationResult:
    """Validate manual placements against sheet bounds, margins, spacing, kerf & area balance.

    Area accounting uses two explicit, non-hidden quantities:
    - ``analytical_component_area_mm2``: exact formula sum (for nominal part specs).
    - ``polygonal_component_area_mm2``: exact area of the Shapely polygon partition used to
      compute ``kerf_loss_area_mm2``, ``reusable_remnant_area_mm2``, and ``scrap_area_mm2``.
    ``discrepancy_area_mm2`` measures true partition error:
      input_area - (polygonal_component + kerf_loss + usable_remnant + scrap).
    ``approximation_delta_mm2`` explicitly reports (analytical - polygonal).
    """
    errors: list[str] = []
    warnings: list[str] = []

    if edge_margin_mm < 0 or part_spacing_mm < 0 or kerf_width_mm < 0:
        raise GeometryValidationError("Margin, spacing, and kerf must be non-negative.")

    safe_zone = (
        sheet_polygon.buffer(-edge_margin_mm, join_style="mitre")
        if edge_margin_mm > 0
        else sheet_polygon
    )
    if safe_zone.is_empty:
        errors.append("Edge margin exceeds the physical sheet dimensions.")

    placed_polys: list[Polygon] = []
    placed_summary: list[dict[str, Any]] = []
    analytical_comp_sum = Decimal("0")
    raw_union_parts: list[Polygon] = []

    for idx, p in enumerate(placements, start=1):
        label = str(p.get("name") or f"Part #{idx}")
        try:
            poly, exact_area = build_part_polygon(
                shape_type=str(p["shape_type"]),
                x_mm=float(p.get("x_mm", 0.0)),
                y_mm=float(p.get("y_mm", 0.0)),
                rotation_deg=float(p.get("rotation_deg", 0.0)),
                length_mm=float(p["length_mm"]) if p.get("length_mm") is not None else None,
                width_mm=float(p["width_mm"]) if p.get("width_mm") is not None else None,
                diameter_mm=float(p["diameter_mm"]) if p.get("diameter_mm") is not None else None,
                inner_diameter_mm=(
                    float(p["inner_diameter_mm"])
                    if p.get("inner_diameter_mm") is not None
                    else None
                ),
                base_mm=float(p["base_mm"]) if p.get("base_mm") is not None else None,
                height_mm=float(p["height_mm"]) if p.get("height_mm") is not None else None,
                max_sagitta_mm=max_sagitta_mm,
            )
        except GeometryValidationError as exc:
            errors.append(f"{label}: {exc}")
            continue

        if not safe_zone.is_empty and not safe_zone.buffer(1e-3).covers(poly):
            if not sheet_polygon.buffer(1e-3).covers(poly):
                errors.append(f"{label} extends outside the input sheet boundary.")
            else:
                errors.append(
                    f"{label} violates the configured edge margin ({edge_margin_mm:g} mm)."
                )

        poly_area_d = _d(poly.area)
        placed_polys.append(poly)
        raw_union_parts.append(poly)
        analytical_comp_sum += exact_area
        placed_summary.append(
            {
                "index": idx,
                "name": label,
                "shape_type": str(p["shape_type"]).upper(),
                "area_mm2": str(exact_area),
                "analytical_area_mm2": str(exact_area),
                "polygonal_area_mm2": str(poly_area_d),
                "x_mm": float(p.get("x_mm", 0.0)),
                "y_mm": float(p.get("y_mm", 0.0)),
                "rotation_deg": float(p.get("rotation_deg", 0.0)),
                "geometry_json": mapping(poly),
            }
        )

    min_gap = float(part_spacing_mm) + float(kerf_width_mm)
    for i in range(len(placed_polys)):
        for j in range(i + 1, len(placed_polys)):
            pi, pj = placed_polys[i], placed_polys[j]
            li = placed_summary[i]["name"]
            lj = placed_summary[j]["name"]
            if pi.intersects(pj) and pi.intersection(pj).area > 1e-2:
                errors.append(f"Overlap detected between {li} and {lj}.")
            elif min_gap > 0:
                dist = pi.distance(pj)
                if dist + 1e-3 < min_gap:
                    errors.append(
                        f"Insufficient spacing between {li} and {lj}: "
                        f"{dist:.2f} mm < required {min_gap:.2f} mm "
                        f"(spacing {part_spacing_mm:g} + kerf {kerf_width_mm:g})."
                    )

    input_area = _d(sheet_polygon.area)
    if analytical_comp_sum > input_area + Decimal("1.0"):
        errors.append(
            f"Total component area ({analytical_comp_sum} mm²) exceeds input sheet area "
            f"({input_area} mm²)."
        )

    # Consistent polygonal partition of sheet_polygon (never double-counts holes!)
    half_kerf = float(kerf_width_mm) / 2.0
    if raw_union_parts:
        parts_union = unary_union(raw_union_parts)
        parts_in_sheet = parts_union.intersection(sheet_polygon)
        poly_comp_area_f = parts_in_sheet.area
        buffered_union = (
            unary_union([p.buffer(half_kerf, quad_segs=32) for p in raw_union_parts]).intersection(
                sheet_polygon
            )
            if half_kerf > 0
            else parts_in_sheet
        )
        kerf_area_f = max(0.0, buffered_union.area - poly_comp_area_f)
        remaining_geom = sheet_polygon.difference(buffered_union)
    else:
        poly_comp_area_f = 0.0
        kerf_area_f = 0.0
        remaining_geom = sheet_polygon

    poly_comp_area = _d(poly_comp_area_f)
    kerf_loss_area = _d(kerf_area_f)
    remnant_regions: list[RemnantRegion] = []
    usable_sum = Decimal("0")
    scrap_sum = Decimal("0")

    for poly in _extract_polygons(remaining_geom):
        if poly.area <= 1.0:
            continue
        minx, miny, maxx, maxy = poly.bounds
        bw = maxx - minx
        bh = maxy - miny
        area_d = _d(poly.area)
        is_usable = poly.area >= min_remnant_area_mm2 and min(bw, bh) >= min_remnant_dim_mm
        if is_usable:
            usable_sum += area_d
        else:
            scrap_sum += area_d
        remnant_regions.append(
            RemnantRegion(
                polygon=poly,
                geometry_json=mapping(poly),
                area_mm2=area_d,
                bbox_width_mm=_d(bw, TWO_DP),
                bbox_height_mm=_d(bh, TWO_DP),
                is_usable_remnant=is_usable,
            )
        )

    # Exact geometric partition check (only fails if real geometry is un-accounted for!)
    discrepancy = (
        input_area - (poly_comp_area + kerf_loss_area + usable_sum + scrap_sum)
    ).quantize(FOUR_DP, rounding=ROUND_HALF_UP)
    approx_delta = (analytical_comp_sum - poly_comp_area).quantize(FOUR_DP, rounding=ROUND_HALF_UP)

    if abs(discrepancy) > PARTITION_TOLERANCE_MM2:
        msg = (
            f"Area reconciliation discrepancy ({discrepancy} mm²) exceeds tolerance "
            f"(±{PARTITION_TOLERANCE_MM2} mm²). Completion is blocked until geometry is corrected."
        )
        # Only raise hard error when placements aren't already failing overlap/bounds
        # (overlaps cause poly_comp_area < sum of parts; always explicitly warn/error).
        errors.append(msg)

    has_placement_error = any(
        k in e.lower() for e in errors for k in ("outside", "overlap", "hole", "cutout", "margin")
    )
    if not has_placement_error:
        if abs(approx_delta) > APPROX_WARNING_THRESHOLD_MM2:
            warnings.append(
                f"Curve discretization delta between exact analytical component area "
                f"({analytical_comp_sum.quantize(FOUR_DP)} mm²) and polygonal partition area "
                f"({poly_comp_area} mm²) is {approx_delta} mm² "
                f"(adaptive sagitta tolerance: {max_sagitta_mm:g} mm)."
            )
        elif approx_delta != Decimal("0.0000"):
            warnings.append(
                f"Minor curve approximation delta: {approx_delta} mm² "
                f"(adaptive sagitta tolerance: {max_sagitta_mm:g} mm; "
                "partition reconciled cleanly)."
            )

    util_basis = poly_comp_area if has_placement_error else analytical_comp_sum
    util_pct = (
        (util_basis / input_area * Decimal("100")).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        if input_area > 0
        else Decimal("0.00")
    )
    recov_pct = (
        ((util_basis + usable_sum) / input_area * Decimal("100")).quantize(
            TWO_DP, rounding=ROUND_HALF_UP
        )
        if input_area > 0
        else Decimal("0.00")
    )

    return LayoutValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        input_area_mm2=input_area,
        component_area_mm2=analytical_comp_sum.quantize(FOUR_DP, rounding=ROUND_HALF_UP),
        analytical_component_area_mm2=analytical_comp_sum.quantize(FOUR_DP, rounding=ROUND_HALF_UP),
        polygonal_component_area_mm2=poly_comp_area,
        approximation_delta_mm2=approx_delta,
        kerf_loss_area_mm2=kerf_loss_area,
        reusable_remnant_area_mm2=usable_sum,
        scrap_area_mm2=scrap_sum,
        discrepancy_area_mm2=discrepancy,
        utilization_pct=util_pct,
        recoverable_pct=recov_pct,
        curve_tolerance_mm=_d(max_sagitta_mm, FOUR_DP),
        kerf_model=KERF_MODEL_NAME,
        kerf_model_note=KERF_MODEL_NOTE,
        remnant_regions=remnant_regions,
        placed_summary=placed_summary,
    )


def arrange_parts(
    sheet: Any, parts: list[dict[str, Any]], margin: float, spacing: float, kerf: float
) -> list[dict[str, Any]]:
    """Bounded single-sheet search. Preserve order, rotation and all part metadata."""
    from shapely.prepared import prep

    if not 1 <= len(parts) <= 30:
        raise GeometryValidationError("Auto-arrange supports 1 to 30 parts.")
    inset = margin + kerf / 2
    safe = sheet.buffer(-inset, join_style="mitre") if inset else sheet
    if safe.is_empty:
        raise GeometryValidationError("No usable stock remains inside the margin.")
    zone = prep(safe)
    left, bottom, right, top = safe.bounds
    gap = spacing + kerf
    keys = (
        "shape_type",
        "rotation_deg",
        "length_mm",
        "width_mm",
        "base_mm",
        "height_mm",
        "diameter_mm",
        "inner_diameter_mm",
    )
    shapes = [
        build_part_polygon(x_mm=0, y_mm=0, **{k: p[k] for k in keys if k in p})[0] for p in parts
    ]
    result = [p.copy() for p in parts]
    occupied: list[Polygon] = []
    edges = [ring.bounds for poly in _extract_polygons(safe) for ring in poly.interiors][:20]
    budget = 16000
    for i in sorted(range(len(parts)), key=lambda i: -shapes[i].area):
        shape = shapes[i]
        x0, y0, x1, y1 = shape.bounds
        xmax, ymax = right - x1, top - y1
        xs = {left - x0, xmax, (left - x0 + xmax) / 2}
        ys = {bottom - y0, ymax, (bottom - y0 + ymax) / 2}
        for _, _, x, y in edges:
            xs.add(x - x0)
            ys.add(y - y0)
        for previous in occupied:
            a, b, c, d = previous.bounds
            xs.update((a - x0, c + gap - x0, a - gap - x1))
            ys.update((b - y0, d + gap - y0, b - gap - y1))
        # Try edge anchors first (capped per part), then fall back to 17x17 grid.
        edge_candidates = [
            (x, y)
            for y in sorted(ys)
            for x in sorted(xs)
            if 0 <= x <= xmax and 0 <= y <= ymax
        ][:1500]
        grid_xs = sorted({left - x0 + (xmax - left + x0) * k / 16 for k in range(17)})
        grid_ys = sorted({bottom - y0 + (ymax - bottom + y0) * k / 16 for k in range(17)})
        grid_candidates = [
            (x, y)
            for y in grid_ys
            for x in grid_xs
            if 0 <= x <= xmax and 0 <= y <= ymax
        ]
        for x, y in (*edge_candidates, *grid_candidates):
            budget -= 1
            if budget < 0:
                raise GeometryValidationError(
                    "Search limit reached. Try fewer parts or move them manually."
                )
            candidate = affinity.translate(shape, xoff=x, yoff=y)
            if not zone.covers(candidate):
                continue
            if any(
                candidate.distance(other) < gap - 1e-7
                or (candidate.intersects(other) and candidate.intersection(other).area > 1e-7)
                for other in occupied
            ):
                continue
            occupied.append(candidate)
            result[i].update(x_mm=x, y_mm=y)
            break
        else:
            raise GeometryValidationError(
                f"No position found for {parts[i]['name']}. Try a different rotation or stock."
            )
    return result
