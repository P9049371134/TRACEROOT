"""Prompt 11D Mandatory Functional Tests A–F on isolated test PostgreSQL DB."""

from __future__ import annotations

import math
import os
import tempfile
import uuid
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models.material import MaterialItem
from app.services.cutting_geometry import (
    GeometryValidationError,
    build_part_polygon,
    build_sheet_polygon,
    validate_cutting_layout,
)
from fastapi.testclient import TestClient


def _test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not configured.")
    return url


def _make_settings() -> Settings:
    return Settings(
        environment="test",
        database_url=_test_db_url(),
        session_cookie_secure=False,
        login_max_attempts=30,
        cors_origins="http://localhost:5173",
        reservation_expiry_interval_seconds=0,
        document_storage_path=tempfile.mkdtemp(prefix="tr_docs_11d_"),
        document_max_size_bytes=15 * 1024 * 1024,
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _circle_hole(cx: float, cy: float, r: float, segs: int = 64) -> list[list[float]]:
    return [
        [cx + r * math.cos(-2 * math.pi * i / segs), cy + r * math.sin(-2 * math.pi * i / segs)]
        for i in range(segs + 1)
    ]


def _setup_factory(client: TestClient, settings: Settings, suffix: str) -> dict[str, str]:
    email = f"admin11d.{suffix}@traceroot.test"
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    with sf() as db:
        bootstrap_first_admin(
            db,
            factory_name=f"Factory11D {suffix}",
            factory_code=f"F11D-{suffix.upper()}",
            admin_full_name=f"Admin {suffix}",
            admin_email=email,
            password="StrongFactory!99",  # noqa: S106
        )
    eng.dispose()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongFactory!99"})
    assert r.status_code == 200
    h = _csrf(client)
    sup = client.post("/api/v1/master/suppliers", json={"company_name": f"Sup {suffix}"}, headers=h)
    grd = client.post(
        "/api/v1/master/grades",
        json={
            "material_family": "STAINLESS_STEEL",
            "grade_name": f"SS 304 {suffix}",
            "density_kg_m3": "7930",
        },
        headers=h,
    )
    wh = client.post("/api/v1/master/warehouses", json={"name": f"WH {suffix}"}, headers=h)
    loc = client.post(
        "/api/v1/master/locations",
        json={"warehouse_id": wh.json()["id"], "name": "Rack A1", "location_type": "RACK"},
        headers=h,
    )
    assert sup.status_code == 201 and grd.status_code == 201 and loc.status_code == 201
    return {
        "sup_id": sup.json()["id"],
        "grd_id": grd.json()["id"],
        "wh_id": wh.json()["id"],
        "loc_id": loc.json()["id"],
    }


def _receive_items(
    client: TestClient,
    ctx: dict[str, str],
    *,
    shape_type: str,
    quantity: int,
    length_mm: str | None = None,
    width_mm: str | None = None,
    diameter_mm: str | None = None,
    thickness_mm: str = "3",
    quality: str = "PASSED",
    heat: str = "HT-11D",
) -> list[dict]:
    h = _csrf(client)
    today = factory_today("Asia/Kolkata").isoformat()
    payload: dict = {
        "idempotency_key": f"rcpt-11d-{_uid()}-{_uid()}",
        "supplier_id": ctx["sup_id"],
        "material_grade_id": ctx["grd_id"],
        "warehouse_id": ctx["wh_id"],
        "storage_location_id": ctx["loc_id"],
        "heat_number": heat,
        "received_date": today,
        "description": f"Test 11D {shape_type}",
        "material_category": "SHEET",
        "shape_type": shape_type,
        "tracking_mode": "SERIALIZED",
        "thickness_mm": thickness_mm,
        "quantity": str(quantity),
        "unit": "pcs",
        "pricing_mode": "PER_KG",
        "unit_price": "220",
        "currency": "INR",
    }
    if length_mm is not None:
        payload["length_mm"] = length_mm
    if width_mm is not None:
        payload["width_mm"] = width_mm
    if diameter_mm is not None:
        payload["diameter_mm"] = diameter_mm
    r = client.post("/api/v1/inventory/receipts", json=payload, headers=h)
    assert r.status_code == 201, r.text
    batch_id = r.json()["batch_id"]
    mids: list[str] = r.json()["material_ids"]
    if quality == "PASSED":
        bi = client.post(
            f"/api/v1/inventory/batches/{batch_id}/inspect",
            json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
            headers=h,
        )
        assert bi.status_code == 201, bi.text
        for mid in mids:
            ii = client.post(
                f"/api/v1/inventory/items/{mid}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=h,
            )
            assert ii.status_code == 201, ii.text
    return [{"id": mid, "batch_id": batch_id} for mid in mids]


def test_a_rectangular_sheet_3_circles_2_rects_full_lifecycle() -> None:
    """TEST A: 2500x1250 sheet, 3 circles + 2 rects -> save, reopen, approve, complete."""
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = _setup_factory(client, settings, _uid())
        sheet = _receive_items(
            client,
            ctx,
            shape_type="RECTANGULAR_SHEET",
            quantity=1,
            length_mm="2500",
            width_mm="1250",
        )[0]
        h = _csrf(client)

        placements = [
            {
                "name": "Circle A",
                "shape_type": "CIRCLE",
                "x_mm": 20,
                "y_mm": 20,
                "diameter_mm": 400,
            },
            {
                "name": "Circle B",
                "shape_type": "CIRCLE",
                "x_mm": 450,
                "y_mm": 20,
                "diameter_mm": 400,
            },
            {
                "name": "Circle C",
                "shape_type": "CIRCLE",
                "x_mm": 880,
                "y_mm": 20,
                "diameter_mm": 400,
            },
            {
                "name": "Rect 1",
                "shape_type": "RECTANGLE",
                "x_mm": 20,
                "y_mm": 500,
                "length_mm": 500,
                "width_mm": 300,
            },
            {
                "name": "Rect 2",
                "shape_type": "RECTANGLE",
                "x_mm": 560,
                "y_mm": 500,
                "length_mm": 500,
                "width_mm": 300,
            },
        ]
        cr = client.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Test A Mixed Rect",
                "input_material_item_id": sheet["id"],
                "cutting_method": "LASER",
                "kerf_width_mm": "1.5",
                "edge_margin_mm": "10",
                "part_spacing_mm": "8",
                "placements": placements,
            },
            headers=h,
        )
        assert cr.status_code == 201, cr.text
        op = cr.json()
        assert op["status"] == "PLANNED"
        assert op["planned_preview"] is not None
        assert op["planned_preview"]["valid"] is True
        assert len(op["planned_preview"]["placed_summary"]) == 5

        # Reopen before completion: all 5 shapes must remain visible in planned_preview!
        reopen = client.get(f"/api/v1/cutting/operations/{op['id']}")
        assert reopen.status_code == 200
        assert len(reopen.json()["planned_preview"]["placed_summary"]) == 5

        alternate = client.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Alternative layout",
                "input_material_item_id": sheet["id"],
                "cutting_method": "LASER",
                "placements": placements[:1],
            },
            headers=h,
        )
        assert alternate.status_code == 201, alternate.text
        other = alternate.json()
        existing = client.get("/api/v1/cutting/eligible-materials/" + sheet["id"]).json()
        assert {p["code"] for p in existing["open_plans"]} == {op["code"], other["code"]}
        # Approve & complete
        ap = client.post(f"/api/v1/cutting/operations/{op['id']}/approve", headers=h)
        assert ap.status_code == 200, ap.text
        assert ap.json()["status"] == "APPROVED"
        assert len(ap.json()["planned_preview"]["placed_summary"]) == 5
        conflict = client.post(f"/api/v1/cutting/operations/{other['id']}/approve", headers=h)
        assert conflict.status_code == 409
        assert "STOCK_ALREADY_PLANNED" in conflict.text

        co = client.post(
            f"/api/v1/cutting/operations/{op['id']}/complete",
            json={
                "idempotency_key": f"done-11d-{_uid()}",
                "expected_version": ap.json()["version"],
                "component_warehouse_id": ctx["wh_id"],
                "component_location_id": ctx["loc_id"],
            },
            headers=h,
        )
        assert co.status_code == 200, co.text
        comp_outs = [o for o in co.json()["outputs"] if o["output_class"] == "FINISHED_COMPONENT"]
        assert len(comp_outs) == 5
        trail = client.get("/api/v1/cutting/production-flow", params={"search": op["code"]})
        assert trail.status_code == 200
        records = trail.json()["items"]
        assert {row["source_id"] for row in records} == {sheet["id"]}
        assert {row["item_id"] for row in records if row["kind"] == "FINISHED_COMPONENT"} == {
            o["material_item_id"] for o in comp_outs
        }
        assert not client.get("/api/v1/cutting/production-flow?mode=sample").json()["items"]
        assert client.get("/api/v1/cutting/production-flow?page=0").status_code == 422
        assert client.get("/api/v1/cutting/production-flow?search=%25").json()["items"] == []
        rems = client.get("/api/v1/cutting/remnants").json()
        assert rems
        for rem in rems:
            picker = client.get("/api/v1/cutting/eligible-materials/" + rem["id"]).json()
            detail = client.get("/api/v1/inventory/items/" + rem["id"]).json()
            assert rem["eligible"] == picker["eligible"] == detail["cutting_eligible"]
        assert {o["component_name"] for o in comp_outs} == {
            "Circle A",
            "Circle B",
            "Circle C",
            "Rect 1",
            "Rect 2",
        }


def test_b_circular_sheet_inside_valid_outside_rejected() -> None:
    """TEST B: Circular sheet Ø800 returns input_diameter_mm & rejects outside-circle part."""
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = _setup_factory(client, settings, _uid())
        disc = _receive_items(
            client, ctx, shape_type="CIRCULAR_SHEET", quantity=1, diameter_mm="800"
        )[0]
        h = _csrf(client)

        # Valid centered circle inside Ø800
        ok = client.post(
            "/api/v1/cutting/validate-layout",
            json={
                "input_material_item_id": disc["id"],
                "edge_margin_mm": 10,
                "part_spacing_mm": 5,
                "kerf_width_mm": 1.5,
                "placements": [
                    {
                        "name": "Inside Disc",
                        "shape_type": "CIRCLE",
                        "x_mm": 200,
                        "y_mm": 200,
                        "diameter_mm": 300,
                    }
                ],
            },
            headers=h,
        )
        assert ok.status_code == 200, ok.text
        assert ok.json()["valid"] is True

        # Corner rectangle inside bbox 800x800 but OUTSIDE the circular boundary!
        bad = client.post(
            "/api/v1/cutting/validate-layout",
            json={
                "input_material_item_id": disc["id"],
                "edge_margin_mm": 10,
                "part_spacing_mm": 5,
                "kerf_width_mm": 1.5,
                "placements": [
                    {
                        "name": "Corner Out",
                        "shape_type": "RECTANGLE",
                        "x_mm": 20,
                        "y_mm": 20,
                        "length_mm": 150,
                        "width_mm": 150,
                    }
                ],
            },
            headers=h,
        )
        assert bad.status_code == 200, bad.text
        assert bad.json()["valid"] is False
        assert any("outside" in e.lower() for e in bad.json()["errors"])

        # Saving draft circular op returns input_diameter_mm + planned_preview
        draft = client.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Circular Blank Test",
                "input_material_item_id": disc["id"],
                "cutting_method": "LASER",
                "kerf_width_mm": "1.5",
                "edge_margin_mm": "10",
                "part_spacing_mm": "5",
                "placements": [
                    {
                        "name": "Corner Out",
                        "shape_type": "RECTANGLE",
                        "x_mm": 20,
                        "y_mm": 20,
                        "length_mm": 150,
                        "width_mm": 150,
                    }
                ],
            },
            headers=h,
        )
        assert draft.status_code == 201
        assert draft.json()["status"] == "DRAFT"
        assert Decimal(draft.json()["input_diameter_mm"]) == Decimal("800")
        assert draft.json()["planned_preview"]["valid"] is False


def test_c_irregular_remnant_missing_geometry_never_bbox_fallback() -> None:
    """TEST C: Remnant with holes blocks hole hit; missing geometry refuses bbox fallback."""
    # Direct refusal when geometry_json is absent
    with pytest.raises(GeometryValidationError, match="bounding box"):
        build_sheet_polygon(
            shape_type="REUSABLE_REMNANT", length_mm=1000, width_mm=600, geometry_json=None
        )

    rem_geom = {
        "type": "Polygon",
        "coordinates": [
            [[0, 0], [2000, 0], [2000, 1000], [0, 1000], [0, 0]],
            _circle_hole(300, 300, 200),
        ],
    }
    sheet = build_sheet_polygon(shape_type="REUSABLE_REMNANT", geometry_json=rem_geom)
    in_hole = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Hole Hit",
                "shape_type": "RECTANGLE",
                "x_mm": 250,
                "y_mm": 250,
                "length_mm": 100,
                "width_mm": 100,
            }
        ],
        edge_margin_mm=5,
        part_spacing_mm=5,
        kerf_width_mm=1.5,
    )
    assert in_hole.valid is False

    valid = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Safe Part",
                "shape_type": "RECTANGLE",
                "x_mm": 800,
                "y_mm": 200,
                "length_mm": 300,
                "width_mm": 200,
            }
        ],
        edge_margin_mm=5,
        part_spacing_mm=5,
        kerf_width_mm=1.5,
    )
    assert valid.valid is True


def test_d_persistence_and_edit_plan_roundtrip() -> None:
    """TEST D: Mixed-shape layout persists identically on reopen & update."""
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = _setup_factory(client, settings, _uid())
        sheet = _receive_items(
            client,
            ctx,
            shape_type="RECTANGULAR_SHEET",
            quantity=1,
            length_mm="2500",
            width_mm="1250",
        )[0]
        h = _csrf(client)
        placements = [
            {
                "name": "Rect Rot45",
                "shape_type": "RECTANGLE",
                "x_mm": 50,
                "y_mm": 50,
                "rotation_deg": 45,
                "length_mm": 300,
                "width_mm": 150,
            },
            {
                "name": "Ring A",
                "shape_type": "RING",
                "x_mm": 500,
                "y_mm": 50,
                "rotation_deg": 0,
                "diameter_mm": 300,
                "inner_diameter_mm": 120,
            },
            {
                "name": "Tri 30",
                "shape_type": "TRIANGLE",
                "x_mm": 900,
                "y_mm": 50,
                "rotation_deg": 30,
                "base_mm": 250,
                "height_mm": 200,
            },
        ]
        cr = client.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Persist Mixed",
                "input_material_item_id": sheet["id"],
                "cutting_method": "LASER",
                "kerf_width_mm": "1.5",
                "edge_margin_mm": "10",
                "part_spacing_mm": "5",
                "placements": placements,
            },
            headers=h,
        )
        assert cr.status_code == 201, cr.text
        op = cr.json()
        saved = op["layout_json"]["placements"]
        assert len(saved) == 3
        assert saved[0]["rotation_deg"] == 45
        assert saved[1]["inner_diameter_mm"] == 120
        assert saved[2]["rotation_deg"] == 30

        # Update via PUT /plan preserving title/method & moving Tri 30 to 90 deg
        placements[2]["rotation_deg"] = 90
        up = client.put(
            f"/api/v1/cutting/operations/{op['id']}/plan",
            json={
                "expected_version": op["version"],
                "title": "Persist Mixed Edited",
                "kerf_width_mm": "2.0",
                "edge_margin_mm": "10",
                "part_spacing_mm": "5",
                "placements": placements,
            },
            headers=h,
        )
        assert up.status_code == 200, up.text
        assert up.json()["title"] == "Persist Mixed Edited"
        assert up.json()["layout_json"]["placements"][2]["rotation_deg"] == 90
        assert len(up.json()["planned_preview"]["placed_summary"]) == 3


def test_e_rotation_normalization_matches_expected_bounds() -> None:
    """TEST E: Rect & Triangle at 0/30/45/90/180 deg normalize min-corner to (x_mm, y_mm)."""
    for angle in (0, 30, 45, 90, 180):
        rect_poly, _ = build_part_polygon(
            shape_type="RECTANGLE",
            x_mm=100,
            y_mm=120,
            rotation_deg=angle,
            length_mm=300,
            width_mm=150,
        )
        minx, miny, maxx, maxy = rect_poly.bounds
        assert abs(minx - 100.0) < 1e-4
        assert abs(miny - 120.0) < 1e-4
        rad = math.radians(angle)
        exp_w = abs(300 * math.cos(rad)) + abs(150 * math.sin(rad))
        exp_h = abs(300 * math.sin(rad)) + abs(150 * math.cos(rad))
        assert abs((maxx - minx) - exp_w) < 1e-3
        assert abs((maxy - miny) - exp_h) < 1e-3

        tri_poly, _ = build_part_polygon(
            shape_type="TRIANGLE", x_mm=50, y_mm=60, rotation_deg=angle, base_mm=200, height_mm=140
        )
        tminx, tminy, _, _ = tri_poly.bounds
        assert abs(tminx - 50.0) < 1e-4
        assert abs(tminy - 60.0) < 1e-4


def test_f_eligible_materials_pagination_and_direct_lookup() -> None:
    """TEST F: Eligible materials past page 1 resolve directly by ID and explain ineligibility."""
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = _setup_factory(client, settings, _uid())
        # Create 22 sheets + 1 circular + 1 PENDING hold sheet
        _receive_items(
            client,
            ctx,
            shape_type="RECTANGULAR_SHEET",
            quantity=22,
            length_mm="2000",
            width_mm="1000",
        )
        circ = _receive_items(
            client, ctx, shape_type="CIRCULAR_SHEET", quantity=1, diameter_mm="600"
        )[0]
        pending = _receive_items(
            client,
            ctx,
            shape_type="RECTANGULAR_SHEET",
            quantity=1,
            length_mm="1000",
            width_mm="500",
            quality="PENDING",
        )[0]

        p1 = client.get("/api/v1/cutting/eligible-materials?page=1&page_size=20")
        assert p1.status_code == 200
        assert p1.json()["total"] == 23
        assert len(p1.json()["items"]) == 20

        # Shape filter finds the circular sheet immediately
        cf = client.get("/api/v1/cutting/eligible-materials?shape_type=CIRCULAR_SHEET")
        assert cf.status_code == 200
        assert cf.json()["total"] == 1
        assert cf.json()["items"][0]["id"] == circ["id"]

        # Direct lookup resolves eligible circular sheet & ineligible pending sheet with reason
        d_ok = client.get(f"/api/v1/cutting/eligible-materials/{circ['id']}")
        assert d_ok.status_code == 200 and d_ok.json()["eligible"] is True

        d_bad = client.get(f"/api/v1/cutting/eligible-materials/{pending['id']}")
        assert d_bad.status_code == 200
        assert d_bad.json()["eligible"] is False
        assert "quality inspection" in (d_bad.json()["ineligible_reason"] or "").lower()

        # Also test remnant without geometry_json is flagged ineligible directly
        eng = build_engine(settings)
        sf = build_session_factory(eng)
        with sf() as db:
            rem = db.get(MaterialItem, uuid.UUID(circ["id"]))
            assert rem is not None
            rem.shape_type = "REUSABLE_REMNANT"
            rem.geometry_json = None
            db.commit()
        eng.dispose()
        d_rem = client.get(f"/api/v1/cutting/eligible-materials/{circ['id']}")
        assert d_rem.status_code == 200
        assert d_rem.json()["eligible"] is False
        assert "geometry" in (d_rem.json()["ineligible_reason"] or "").lower()
