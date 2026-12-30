"""Unit tests for safe DXF parsing, validation, repair, weight estimation & export."""

from __future__ import annotations

import io
import math
from decimal import Decimal

import ezdxf
from shapely.geometry import Polygon

from app.services.dxf_service import (
    estimate_weight_kg,
    export_layout_to_dxf_bytes,
    parse_dxf_bytes,
    sanitize_dxf_filename,
)


def _to_bytes(doc: ezdxf.document.Drawing) -> bytes:
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_rect_with_internal_circle_hole_exact_metrics() -> None:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4  # mm
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (200, 0), (200, 100), (0, 100)], close=True, dxfattribs={"layer": "OUTER"})
    msp.add_circle((100, 50), radius=20, dxfattribs={"layer": "HOLES"})

    res = parse_dxf_bytes(_to_bytes(doc), curve_sagitta_mm=0.1)
    assert res.is_valid_for_cutting is True
    assert res.declared_units == "mm"
    assert res.effective_units == "mm"
    assert res.contour_count == 2
    assert res.pierce_count == 2
    assert math.isclose(res.hole_area_mm2, math.pi * 20**2, rel_tol=0.01)
    assert math.isclose(res.net_area_mm2, 200 * 100 - math.pi * 20**2, rel_tol=0.01)
    assert res.bbox is not None
    assert math.isclose(res.bbox["width_mm"], 200.0, abs_tol=0.01)
    assert math.isclose(res.bbox["height_mm"], 100.0, abs_tol=0.01)


def test_inch_units_converted_to_mm() -> None:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 1  # inches
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (2, 0), (2, 1), (0, 1)], close=True)

    res = parse_dxf_bytes(_to_bytes(doc))
    assert res.is_valid_for_cutting is True
    assert res.declared_units == "in"
    assert res.unit_scale_to_mm == 25.4
    assert res.bbox is not None
    assert math.isclose(res.bbox["width_mm"], 50.8, abs_tol=0.05)
    assert math.isclose(res.bbox["height_mm"], 25.4, abs_tol=0.05)


def test_unsupported_entities_explicitly_reported() -> None:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (50, 0), (50, 50), (0, 50)], close=True)
    msp.add_text("NOTE 1", dxfattribs={"layer": "ANNOT"})

    res = parse_dxf_bytes(_to_bytes(doc))
    assert res.is_valid_for_cutting is True
    assert any(u["entity_type"] == "TEXT" for u in res.unsupported_entities)
    assert any(i["code"] == "UNSUPPORTED_ENTITY" for i in res.validation_issues)


def test_open_contour_error_and_repair() -> None:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    # 0.15 mm gap exceeds default 0.05 mm stitch tolerance
    msp.add_line((0, 0), (100, 0))
    msp.add_line((100, 0), (100, 100))
    msp.add_line((100, 100), (0, 100))
    msp.add_line((0, 100), (0, 0.15))

    bad = parse_dxf_bytes(_to_bytes(doc), stitch_tolerance_mm=0.05, repair_mode=False)
    assert bad.is_valid_for_cutting is False
    assert any(i["code"] == "OPEN_CONTOUR" for i in bad.validation_issues)

    repaired = parse_dxf_bytes(_to_bytes(doc), stitch_tolerance_mm=0.05, repair_mode=True)
    assert repaired.is_valid_for_cutting is True
    assert math.isclose(repaired.net_area_mm2, 10000.0, rel_tol=0.01)


def test_estimate_weight_never_infers_thickness() -> None:
    assert estimate_weight_kg(10000, None, 7850) is None
    assert estimate_weight_kg(10000, 5, None) is None
    wt = estimate_weight_kg(100000, 10, 7850)  # 0.1 m2 * 0.01 m * 7850 = 7.85 kg
    assert wt == Decimal("7.8500")


def test_dxf_layout_export_reimport_valid() -> None:
    sheet = Polygon([(0, 0), (1000, 0), (1000, 500), (0, 500)])
    part = Polygon([(20, 20), (220, 20), (220, 120), (20, 120)])
    raw = export_layout_to_dxf_bytes(
        sheet_polygon=sheet,
        placements=[{"label": "BRKT-1", "polygon_geojson": part.__geo_interface__}],
    )
    doc = ezdxf.read(io.StringIO(raw.decode("utf-8")))
    assert doc.header["$INSUNITS"] == 4
    layers = {layer.dxf.name for layer in doc.layers}
    assert {"SHEET_OUTLINE", "PARTS_OUTER", "PARTS_HOLES", "REMNANT", "LABELS"}.issubset(layers)


def test_sanitize_filename_prevents_traversal() -> None:
    assert sanitize_dxf_filename("../../etc/passwd.dxf") == "passwd.dxf"
    assert sanitize_dxf_filename("my part (1)") == "my_part__1.dxf"
