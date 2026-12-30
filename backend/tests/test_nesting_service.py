"""Unit tests for true-shape Shapely heuristic nesting engine."""

from __future__ import annotations

import io

import ezdxf
from shapely.geometry import Polygon, shape

from app.services.dxf_service import export_layout_to_dxf_bytes
from app.services.nesting_service import build_stock_polygon, run_true_shape_nesting


def test_mixed_shapes_on_rectangular_sheet() -> None:
    res = run_true_shape_nesting(
        stocks=[{"id": "S1", "label": "Sheet 1", "shape_type": "RECTANGLE", "length_mm": 1000, "width_mm": 500}],
        parts=[
            {"id": "P1", "label": "Plate", "shape_type": "RECTANGLE", "length_mm": 250, "width_mm": 150, "quantity": 2},
            {"id": "P2", "label": "Disc", "shape_type": "CIRCLE", "diameter_mm": 160, "quantity": 2},
            {"id": "P3", "label": "Gusset", "shape_type": "TRIANGLE", "base_mm": 140, "height_mm": 120, "quantity": 2},
        ],
        edge_margin_mm=10,
        spacing_mm=8,
        kerf_mm=1.5,
    )
    assert res["status"] == "COMPLETED"
    best = res["candidates"][0]
    assert best["placed_count"] == 6
    assert best["unplaced_count"] == 0
    assert best["sheets_used"] == 1
    assert best["utilization_pct"] > 0
    assert best["is_heuristic"] is True

    # Verify zero collisions between placed polygons
    polys = [shape(p["polygon_geojson"]) for p in best["placements"]]
    for i in range(len(polys)):
        for j in range(i + 1, len(polys)):
            assert not polys[i].intersects(polys[j]), "Placed parts overlap!"


def test_circular_sheet_strict_containment() -> None:
    stock = {"id": "C1", "label": "Circle Ø600", "shape_type": "CIRCLE", "diameter_mm": 600}
    stock_poly = build_stock_polygon(stock)
    res = run_true_shape_nesting(
        stocks=[stock],
        parts=[
            {"id": "R1", "label": "Box", "shape_type": "RECTANGLE", "length_mm": 140, "width_mm": 120, "quantity": 4}
        ],
        edge_margin_mm=10,
        spacing_mm=8,
    )
    assert res["status"] == "COMPLETED"
    best = res["candidates"][0]
    for p in best["placements"]:
        assert stock_poly.contains(shape(p["polygon_geojson"]))


def test_irregular_remnant_avoids_cutout_hole() -> None:
    outer = [(0, 0), (800, 0), (800, 600), (0, 600), (0, 0)]
    hole = [(200, 150), (500, 150), (500, 450), (200, 450), (200, 150)]
    remnant_poly = Polygon(outer, [hole])
    stock = {"id": "REM-1", "label": "Remnant w/ hole", "geometry_json": remnant_poly.__geo_interface__}

    res = run_true_shape_nesting(
        stocks=[stock],
        parts=[{"id": "A", "label": "Tab", "shape_type": "RECTANGLE", "length_mm": 120, "width_mm": 100, "quantity": 4}],
        edge_margin_mm=10,
        spacing_mm=5,
    )
    assert res["status"] == "COMPLETED"
    best = res["candidates"][0]
    for p in best["placements"]:
        assert remnant_poly.contains(shape(p["polygon_geojson"]))


def test_part_in_part_nesting_inside_ring_hole() -> None:
    res = run_true_shape_nesting(
        stocks=[{"id": "S1", "label": "Sheet", "shape_type": "RECTANGLE", "length_mm": 500, "width_mm": 500}],
        parts=[
            {"id": "BIG", "label": "Flange", "shape_type": "RING", "diameter_mm": 400, "inner_diameter_mm": 220, "quantity": 1},
            {"id": "SML", "label": "Washer", "shape_type": "CIRCLE", "diameter_mm": 100, "quantity": 1},
        ],
        edge_margin_mm=10,
        spacing_mm=5,
        allow_part_in_hole=True,
    )
    assert res["status"] == "COMPLETED"
    best = res["candidates"][0]
    assert best["placed_count"] == 2
    assert best["sheets_used"] == 1


def test_multi_sheet_nesting_and_dxf_export() -> None:
    res = run_true_shape_nesting(
        stocks=[
            {"id": "S1", "label": "Sheet 1", "shape_type": "RECTANGLE", "length_mm": 400, "width_mm": 300},
            {"id": "S2", "label": "Sheet 2", "shape_type": "RECTANGLE", "length_mm": 400, "width_mm": 300},
        ],
        parts=[
            {"id": "P", "label": "Panel", "shape_type": "RECTANGLE", "length_mm": 250, "width_mm": 200, "quantity": 2}
        ],
        edge_margin_mm=10,
        spacing_mm=5,
    )
    assert res["status"] == "COMPLETED"
    best = res["candidates"][0]
    assert best["sheets_used"] == 2

    # Export first sheet to DXF and independently re-import
    s0_placements = [p for p in best["placements"] if p["sheet_index"] == 0]
    raw = export_layout_to_dxf_bytes(
        sheet_polygon=Polygon([(0, 0), (400, 0), (400, 300), (0, 300)]),
        placements=s0_placements,
    )
    doc = ezdxf.read(io.StringIO(raw.decode("utf-8")))
    assert len(list(doc.modelspace())) >= 2
