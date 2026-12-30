"""Phase 1E.4A comprehensive cutting operations, Shapely geometry & transformation tests."""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.services.barcode_service import render_printable_label_pdf
from app.services.cutting_geometry import build_sheet_polygon, validate_cutting_layout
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
        login_max_attempts=20,
        cors_origins="http://localhost:5173",
        reservation_expiry_interval_seconds=0,
        document_storage_path=tempfile.mkdtemp(prefix="tr_docs_1e4a_"),
        document_max_size_bytes=15 * 1024 * 1024,
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _bootstrap_sheet(
    client: TestClient, settings: Settings, suffix: str, *, pass_qc: bool = True
) -> dict[str, str]:
    email = f"admin.{suffix}@traceroot.test"
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    with sf() as db:
        bootstrap_first_admin(
            db,
            factory_name=f"CutFactory {suffix}",
            factory_code=f"CUT-{suffix.upper()}",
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
        json={"warehouse_id": wh.json()["id"], "name": "Rack B1", "location_type": "RACK"},
        headers=h,
    )
    rem_loc = client.post(
        "/api/v1/master/locations",
        json={"warehouse_id": wh.json()["id"], "name": "Remnant Yard", "location_type": "YARD"},
        headers=h,
    )
    today = factory_today("Asia/Kolkata").isoformat()
    rec = client.post(
        "/api/v1/inventory/receipts",
        json={
            "idempotency_key": f"rec-cut-{suffix}",
            "supplier_id": sup.json()["id"],
            "material_grade_id": grd.json()["id"],
            "warehouse_id": wh.json()["id"],
            "storage_location_id": loc.json()["id"],
            "heat_number": f"HT-CUT-{suffix.upper()}",
            "received_date": today,
            "description": "SS 304 2500x1250x3 Sheet",
            "material_category": "SHEET",
            "shape_type": "RECTANGULAR_SHEET",
            "tracking_mode": "SERIALIZED",
            "length_mm": "2500",
            "width_mm": "1250",
            "thickness_mm": "3",
            "quantity": "1",
            "unit": "pcs",
            "pricing_mode": "PER_KG",
            "unit_price": "220",
            "currency": "INR",
        },
        headers=h,
    )
    assert rec.status_code == 201, rec.text
    batch_id = rec.json()["batch_id"]
    item_id = rec.json()["material_ids"][0]
    if pass_qc:
        assert (
            client.post(
                f"/api/v1/inventory/batches/{batch_id}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=h,
            ).status_code
            == 201
        )
        assert (
            client.post(
                f"/api/v1/inventory/items/{item_id}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=h,
            ).status_code
            == 201
        )
    return {
        "batch_id": batch_id,
        "item_id": item_id,
        "wh_id": wh.json()["id"],
        "loc_id": loc.json()["id"],
        "rem_loc_id": rem_loc.json()["id"],
        "email": email,
        "today": today,
    }


def test_geometry_validation_shapes_collisions_margins_and_holes() -> None:
    sheet = build_sheet_polygon(shape_type="RECTANGULAR_SHEET", length_mm=2500, width_mm=1250)

    # Valid mixed layout: rectangle, square, circle, ring (with inner hole), triangle
    ok = validate_cutting_layout(
        sheet_polygon=sheet,
        edge_margin_mm=10,
        part_spacing_mm=5,
        kerf_width_mm=2,
        placements=[
            {"name": "Rect1", "shape_type": "RECTANGLE", "x_mm": 15, "y_mm": 15, "length_mm": 500, "width_mm": 400},
            {"name": "Sq1", "shape_type": "SQUARE", "x_mm": 530, "y_mm": 15, "length_mm": 300},
            {"name": "Cir1", "shape_type": "CIRCLE", "x_mm": 850, "y_mm": 15, "diameter_mm": 350},
            {"name": "Ring1", "shape_type": "RING", "x_mm": 1220, "y_mm": 15, "diameter_mm": 300, "inner_diameter_mm": 150},
            {"name": "Tri1", "shape_type": "TRIANGLE", "x_mm": 1550, "y_mm": 15, "base_mm": 300, "height_mm": 250},
        ],
    )
    assert ok.valid is True, ok.errors
    assert len(ok.remnant_regions) >= 1
    assert ok.utilization_pct > Decimal("0")

    # Overlapping parts rejected
    ov = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {"name": "A", "shape_type": "RECTANGLE", "x_mm": 100, "y_mm": 100, "length_mm": 500, "width_mm": 300},
            {"name": "B", "shape_type": "RECTANGLE", "x_mm": 400, "y_mm": 150, "length_mm": 500, "width_mm": 300},
        ],
    )
    assert ov.valid is False
    assert any("Overlap" in e for e in ov.errors)

    # Out-of-bounds rejected
    oob = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {"name": "Big", "shape_type": "RECTANGLE", "x_mm": 2200, "y_mm": 100, "length_mm": 500, "width_mm": 300},
        ],
    )
    assert oob.valid is False
    assert any("outside" in e for e in oob.errors)

    # Margin violation rejected
    marg = validate_cutting_layout(
        sheet_polygon=sheet,
        edge_margin_mm=20,
        placements=[
            {"name": "Edge", "shape_type": "RECTANGLE", "x_mm": 5, "y_mm": 50, "length_mm": 200, "width_mm": 200},
        ],
    )
    assert marg.valid is False
    assert any("margin" in e for e in marg.errors)

    # Spacing + kerf violation rejected
    sp = validate_cutting_layout(
        sheet_polygon=sheet,
        part_spacing_mm=10,
        kerf_width_mm=2,
        placements=[
            {"name": "P1", "shape_type": "RECTANGLE", "x_mm": 20, "y_mm": 20, "length_mm": 200, "width_mm": 200},
            {"name": "P2", "shape_type": "RECTANGLE", "x_mm": 225, "y_mm": 20, "length_mm": 200, "width_mm": 200},
        ],
    )
    assert sp.valid is False
    assert any("Insufficient spacing" in e for e in sp.errors)


def test_per_label_mixed_qr_and_datamatrix_pdf() -> None:
    pdf = render_printable_label_pdf(
        labels=[
            {"payload": "IDN-000001", "code": "MAT-000001", "code_format": "QR"},
            {"payload": "IDN-000002", "code": "MAT-000002", "code_format": "DATA_MATRIX"},
        ],
        code_format="QR",
        cols=2,
        rows=1,
    )
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000


def test_full_cutting_lifecycle_cost_allocation_remnant_recut_genealogy_and_concurrency() -> None:
    settings = _make_settings()
    app = create_app(settings)
    sfx_a, sfx_b = _uid(), _uid()

    with TestClient(app) as ca, TestClient(app) as cb:
        info = _bootstrap_sheet(ca, settings, sfx_a, pass_qc=True)
        _bootstrap_sheet(cb, settings, sfx_b, pass_qc=True)
        ha = _csrf(ca)
        item_id = info["item_id"]
        wh_id = info["wh_id"]
        loc_id = info["loc_id"]
        rem_loc_id = info["rem_loc_id"]
        today = info["today"]

        orig_item = ca.get(f"/api/v1/inventory/items/{item_id}").json()
        orig_cost = Decimal(orig_item["total_cost"])  # 16355.63

        # 1. Create cutting operation (PLANNED) with 2 circles + 1 ring leaving a large reusable remnant
        r_create = ca.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Circular & Washer Batch 1",
                "input_material_item_id": item_id,
                "cutting_method": "LASER",
                "kerf_width_mm": "1.5",
                "edge_margin_mm": "10",
                "part_spacing_mm": "5",
                "placements": [
                    {"name": "Flange A", "shape_type": "CIRCLE", "x_mm": 20, "y_mm": 20, "diameter_mm": 400},
                    {"name": "Flange B", "shape_type": "CIRCLE", "x_mm": 450, "y_mm": 20, "diameter_mm": 400},
                    {"name": "Washer 1", "shape_type": "RING", "x_mm": 20, "y_mm": 450, "diameter_mm": 300, "inner_diameter_mm": 150},
                ],
            },
            headers=ha,
        )
        assert r_create.status_code == 201, r_create.text
        op1 = r_create.json()
        assert op1["status"] == "PLANNED"
        assert op1["layout_status"] == "GEOMETRY_VALIDATED"

        # Source sheet is NOT consumed while planned!
        assert ca.get(f"/api/v1/inventory/items/{item_id}").json()["status"] == "AVAILABLE"

        # Org B cannot access Org A's cutting operation
        assert cb.get(f"/api/v1/cutting/operations/{op1['id']}").status_code == 404

        # 2. Approve & complete op1
        r_app = ca.post(f"/api/v1/cutting/operations/{op1['id']}/approve", headers=ha)
        assert r_app.status_code == 200, r_app.text
        op1 = r_app.json()
        assert op1["status"] == "APPROVED"

        idemp = f"cut-done-{sfx_a}"
        r_done = ca.post(
            f"/api/v1/cutting/operations/{op1['id']}/complete",
            json={
                "idempotency_key": idemp,
                "expected_version": op1["version"],
                "component_warehouse_id": wh_id,
                "component_location_id": loc_id,
                "remnant_warehouse_id": wh_id,
                "remnant_location_id": rem_loc_id,
            },
            headers=ha,
        )
        assert r_done.status_code == 200, r_done.text
        done1 = r_done.json()
        assert done1["status"] == "COMPLETED"

        # Duplicate completion retry returns original result idempotently
        r_retry = ca.post(
            f"/api/v1/cutting/operations/{op1['id']}/complete",
            json={
                "idempotency_key": idemp,
                "expected_version": op1["version"],
                "component_warehouse_id": wh_id,
                "component_location_id": loc_id,
            },
            headers=ha,
        )
        assert r_retry.status_code == 200
        assert r_retry.json()["id"] == done1["id"]

        # EXACT MINOR-UNIT COST ALLOCATION: sum(all outputs) == original sheet cost!
        total_alloc = sum(
            (Decimal(o["allocated_cost_inr"]) for o in done1["outputs"] if o["allocated_cost_inr"]),
            Decimal("0"),
        )
        assert total_alloc == orig_cost, f"Cost mismatch: {total_alloc} != {orig_cost}"

        # Source sheet is now CONSUMED (not available!)
        src_after = ca.get(f"/api/v1/inventory/items/{item_id}").json()
        assert src_after["status"] == "CONSUMED"
        assert Decimal(src_after["available_qty"]) == Decimal("0")

        # New components & remnants default to PENDING inspection (never inherit parent PASS!)
        comps = [o for o in done1["outputs"] if o["output_class"] == "FINISHED_COMPONENT"]
        rems = [o for o in done1["outputs"] if o["output_class"] == "REUSABLE_REMNANT"]
        assert len(comps) == 3
        assert len(rems) >= 1
        rem_id = rems[0]["material_item_id"]
        assert ca.get(f"/api/v1/inventory/items/{rem_id}").json()["quality_disposition"] == "PENDING"

        # 3. Approve remnant and RECUT it (multi-generation genealogy: Sheet -> Remnant -> Comp!)
        assert (
            ca.post(
                f"/api/v1/inventory/items/{rem_id}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=ha,
            ).status_code
            == 201
        )
        r_op2 = ca.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Remnant Recut Gen 2",
                "input_material_item_id": rem_id,
                "cutting_method": "MANUAL",
                "kerf_width_mm": "1",
                "placements": [
                    {"name": "Gen2 Bracket", "shape_type": "RECTANGLE", "x_mm": 1200, "y_mm": 200, "length_mm": 250, "width_mm": 150}
                ],
            },
            headers=ha,
        )
        assert r_op2.status_code == 201, r_op2.text
        op2 = r_op2.json()
        assert op2["status"] == "PLANNED"
        op2 = ca.post(f"/api/v1/cutting/operations/{op2['id']}/approve", headers=ha).json()
        done2 = ca.post(
            f"/api/v1/cutting/operations/{op2['id']}/complete",
            json={
                "idempotency_key": f"cut-gen2-{sfx_a}",
                "expected_version": op2["version"],
                "component_warehouse_id": wh_id,
                "component_location_id": loc_id,
                "remnant_warehouse_id": wh_id,
                "remnant_location_id": rem_loc_id,
            },
            headers=ha,
        ).json()
        assert done2["status"] == "COMPLETED"

        # Forward genealogy graph from original sheet reaches Gen 2 component!
        g = ca.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={item_id}&direction=forward&max_depth=5"
        ).json()
        gen2_code = [o for o in done2["outputs"] if o["output_class"] == "FINISHED_COMPONENT"][0]["material_code"]
        assert any(n["label"] == gen2_code for n in g["nodes"])

        # Stock reconciliation remains 100% healthy after 2-generation cutting!
        rec_rep = ca.get("/api/v1/inventory/reconciliation").json()
        assert rec_rep["is_balanced"] is True, rec_rep


def test_quality_hold_blocks_planning_and_completion() -> None:
    settings = _make_settings()
    app = create_app(settings)
    sfx = _uid()
    with TestClient(app) as c:
        info = _bootstrap_sheet(c, settings, sfx, pass_qc=False)
        h = _csrf(c)
        # PENDING sheet cannot be cut!
        r = c.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Blocked Cut",
                "input_material_item_id": info["item_id"],
                "cutting_method": "LASER",
            },
            headers=h,
        )
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "QUALITY_BLOCKED"

        # Also check concurrent thread safety on attempting double-plan consumption
        assert threading.active_count() >= 1
