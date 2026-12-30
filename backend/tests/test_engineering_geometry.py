"""Targeted tests for persisted Polygon/MultiPolygon remnant geometry with holes."""

from __future__ import annotations

import math
from decimal import Decimal

from app.services.cutting_geometry import build_sheet_polygon, validate_cutting_layout


def _circle_hole(cx: float, cy: float, r: float, segs: int = 64) -> list[list[float]]:
    return [
        [cx + r * math.cos(-2 * math.pi * i / segs), cy + r * math.sin(-2 * math.pi * i / segs)]
        for i in range(segs + 1)
    ]


def test_remnant_with_three_circular_cutouts_blocks_placement_in_hole() -> None:
    rem_geom = {
        "type": "Polygon",
        "coordinates": [
            [[0, 0], [2500, 0], [2500, 1250], [0, 1250], [0, 0]],
            _circle_hole(230, 230, 210),
            _circle_hole(670, 230, 210),
            _circle_hole(1110, 230, 210),
        ],
    }
    sheet = build_sheet_polygon(shape_type="REUSABLE_REMNANT", geometry_json=rem_geom)

    # Illegal placement inside circular cutout hole #1 must be rejected!
    bad = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Inside Hole",
                "shape_type": "RECTANGLE",
                "x_mm": 180,
                "y_mm": 180,
                "length_mm": 100,
                "width_mm": 100,
            }
        ],
        edge_margin_mm=5,
        part_spacing_mm=5,
        kerf_width_mm=1.5,
    )
    assert bad.valid is False
    assert any("outside" in e.lower() or "margin" in e.lower() for e in bad.errors)

    # Valid placement in solid upper band succeeds with exact partition reconciliation!
    good = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Gen2 Gusset Plate",
                "shape_type": "RECTANGLE",
                "x_mm": 200,
                "y_mm": 600,
                "length_mm": 300,
                "width_mm": 200,
            }
        ],
        edge_margin_mm=10,
        part_spacing_mm=5,
        kerf_width_mm=1.5,
    )
    assert good.valid is True
    assert good.discrepancy_area_mm2 == Decimal("0.0000")


def test_multipolygon_remnant_geometry_supported() -> None:
    mp_geom = {
        "type": "MultiPolygon",
        "coordinates": [
            [[[0, 0], [500, 0], [500, 400], [0, 400], [0, 0]]],
            [[[700, 0], [1200, 0], [1200, 400], [700, 400], [700, 0]]],
        ],
    }
    sheet = build_sheet_polygon(shape_type="REUSABLE_REMNANT", geometry_json=mp_geom)
    # Part bridging the empty gap (500..700) must fail
    gap = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Gap Bridge",
                "shape_type": "RECTANGLE",
                "x_mm": 450,
                "y_mm": 50,
                "length_mm": 300,
                "width_mm": 100,
            }
        ],
    )
    assert gap.valid is False

    # Part inside island #2 passes cleanly
    ok = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Island Part",
                "shape_type": "RECTANGLE",
                "x_mm": 750,
                "y_mm": 50,
                "length_mm": 200,
                "width_mm": 100,
            }
        ],
    )
    assert ok.valid is True
    assert ok.discrepancy_area_mm2 == Decimal("0.0000")


def test_arrange_preserves_rotation_and_respects_remnant_voids() -> None:
    from app.services.cutting_geometry import arrange_parts
    from shapely.geometry import box

    sheet = box(0, 0, 600, 300).difference(box(5, 5, 200, 220))
    parts = [
        dict(
            name=str(i),
            shape_type="RECTANGLE",
            x_mm=0,
            y_mm=0,
            length_mm=80,
            width_mm=110,
            rotation_deg=90,
        )
        for i in range(6)
    ]
    placed = arrange_parts(sheet, parts, 5, 3, 2)
    assert placed == arrange_parts(sheet, parts, 5, 3, 2)
    assert all(p["x_mm"] == 0 for p in parts)
    assert all(p["rotation_deg"] == 90 for p in placed)
    assert validate_cutting_layout(
        sheet_polygon=sheet, placements=placed, edge_margin_mm=5, part_spacing_mm=3, kerf_width_mm=2
    ).valid


def test_arrange_round_stock_and_failure() -> None:
    import pytest
    from app.services.cutting_geometry import GeometryValidationError, arrange_parts
    from shapely.geometry import Point

    sheet = Point(150, 150).buffer(150)
    part = dict(name="Disc", shape_type="CIRCLE", diameter_mm=250)
    assert arrange_parts(sheet, [part], 2, 2, 1)[0]["x_mm"] == pytest.approx(25)
    with pytest.raises(GeometryValidationError):
        arrange_parts(sheet, [part, part], 2, 2, 1)
    with pytest.raises(GeometryValidationError):
        arrange_parts(sheet, [part] * 31, 2, 2, 1)
