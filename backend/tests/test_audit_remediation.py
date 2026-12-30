"""Regression tests for full-platform audit remediation (security, RBAC, integrity, isolation)."""

from __future__ import annotations

import os
import tempfile
import uuid

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.services.cutting_geometry import arrange_parts, build_sheet_polygon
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
        document_storage_path=tempfile.mkdtemp(prefix="tr_docs_audit_"),
        document_max_size_bytes=15 * 1024 * 1024,
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _bootstrap_and_login(
    client: TestClient, settings: Settings, suffix: str
) -> dict[str, str]:
    email = f"audit.{suffix}@traceroot.test"
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    with sf() as db:
        _, admin_user = bootstrap_first_admin(
            db,
            factory_name=f"AuditFactory {suffix}",
            factory_code=f"AF-{suffix.upper()}",
            admin_full_name=f"Admin {suffix}",
            admin_email=email,
            password="StrongFactory!99",  # noqa: S106
        )
        admin_id = str(admin_user.id)
    eng.dispose()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "StrongFactory!99"})
    assert r.status_code == 200
    h = _csrf(client)
    sup = client.post("/api/v1/master/suppliers", json={"company_name": f"Sup {suffix}"}, headers=h)
    grd = client.post(
        "/api/v1/master/grades",
        json={
            "material_family": "MILD_STEEL",
            "grade_name": f"MS {suffix}",
            "density_kg_m3": "7850",
        },
        headers=h,
    )
    wh1 = client.post("/api/v1/master/warehouses", json={"name": f"WH1 {suffix}"}, headers=h)
    wh2 = client.post("/api/v1/master/warehouses", json={"name": f"WH2 {suffix}"}, headers=h)
    loc1 = client.post(
        "/api/v1/master/locations",
        json={"warehouse_id": wh1.json()["id"], "name": "Rack 1", "location_type": "RACK"},
        headers=h,
    )
    loc2 = client.post(
        "/api/v1/master/locations",
        json={"warehouse_id": wh2.json()["id"], "name": "Rack 2", "location_type": "RACK"},
        headers=h,
    )
    assert sup.status_code == 201 and grd.status_code == 201
    assert loc1.status_code == 201 and loc2.status_code == 201
    return {
        "admin_id": admin_id,
        "sup_id": sup.json()["id"],
        "grd_id": grd.json()["id"],
        "wh1_id": wh1.json()["id"],
        "wh2_id": wh2.json()["id"],
        "loc1_id": loc1.json()["id"],
        "loc2_id": loc2.json()["id"],
    }


def test_cors_allows_csrf_header() -> None:
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        r = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "X-CSRF-Token, Content-Type",
            },
        )
        assert r.status_code == 200
        allow_hdrs = r.headers.get("access-control-allow-headers", "").lower()
        assert "x-csrf-token" in allow_hdrs


def test_ncr_blocks_cross_org_responsible_user_and_cross_warehouse_parent() -> None:
    settings = _make_settings()
    app_a = create_app(settings)
    app_b = create_app(settings)
    with TestClient(app_a) as ca, TestClient(app_b) as cb:
        a = _bootstrap_and_login(ca, settings, _uid())
        b = _bootstrap_and_login(cb, settings, _uid())
        h = _csrf(ca)

        # B-C2: NCR referencing Org B user must return 404 (no foreign full_name PII leak)
        r = ca.post(
            "/api/v1/quality/ncrs",
            json={
                "problem_category": "DIMENSIONAL",
                "description": "Cross-org test NCR",
                "severity": "HIGH",
                "responsible_user_id": b["admin_id"],
            },
            headers=h,
        )
        assert r.status_code == 404, r.text
        assert r.json()["error"]["code"] == "USER_NOT_IN_ORG"

        # B-M1: Cross-warehouse parent location update must be rejected (422)
        loc1_get = ca.get(f"/api/v1/master/locations?warehouse_id={a['wh1_id']}")
        loc1_ver = loc1_get.json()["items"][0]["version"]
        ru = ca.patch(
            f"/api/v1/master/locations/{a['loc1_id']}",
            json={"version": loc1_ver, "parent_location_id": a["loc2_id"]},
            headers=h,
        )
        assert ru.status_code == 422, ru.text
        assert ru.json()["error"]["code"] == "CROSS_WAREHOUSE_PARENT"


def test_scrap_from_rejected_reversal_restores_rejected_not_available() -> None:
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        ctx = _bootstrap_and_login(client, settings, _uid())
        h = _csrf(client)
        today = factory_today("Asia/Kolkata").isoformat()
        rec = client.post(
            "/api/v1/inventory/receipts",
            json={
                "idempotency_key": f"rec-scr-{_uid()}",
                "supplier_id": ctx["sup_id"],
                "material_grade_id": ctx["grd_id"],
                "warehouse_id": ctx["wh1_id"],
                "storage_location_id": ctx["loc1_id"],
                "heat_number": f"HT-{_uid()}",
                "received_date": today,
                "description": "Reject-Scrap-Reverse test sheet",
                "material_category": "SHEET",
                "shape_type": "RECTANGULAR_SHEET",
                "tracking_mode": "SERIALIZED",
                "length_mm": "1000",
                "width_mm": "500",
                "thickness_mm": "3",
                "quantity": "1",
                "unit": "pcs",
                "pricing_mode": "PER_ITEM",
                "unit_price": "1000",
                "currency": "INR",
            },
            headers=h,
        )
        assert rec.status_code == 201, rec.text
        mid = rec.json()["material_ids"][0]
        bid = rec.json()["batch_id"]

        # Pass batch & item, then issue -> return w/ inspection -> reject quarantine -> scrap
        # -> reverse (must restore to REJECTED, never AVAILABLE).
        assert (
            client.post(
                f"/api/v1/inventory/batches/{bid}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=h,
            ).status_code
            == 201
        )
        assert (
            client.post(
                f"/api/v1/inventory/items/{mid}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=h,
            ).status_code
            == 201
        )
        it_pass = client.get(f"/api/v1/inventory/items/{mid}").json()
        iss = client.post(
            "/api/v1/inventory/issues",
            json={
                "idempotency_key": f"iss-{_uid()}",
                "material_item_id": mid,
                "quantity": "1",
                "expected_version": it_pass["version"],
                "issue_date": today,
                "recipient_name": "Operator A",
                "production_ref": "WO-REV",
            },
            headers=h,
        )
        assert iss.status_code == 201, iss.text
        ret = client.post(
            "/api/v1/inventory/returns",
            json={
                "idempotency_key": f"ret-{_uid()}",
                "issue_id": iss.json()["id"],
                "quantity": "1",
                "expected_version": iss.json()["version"],
                "destination_warehouse_id": ctx["wh1_id"],
                "destination_location_id": ctx["loc1_id"],
                "reason": "Surface scratch",
                "condition": "SCRATCHED",
                "requires_inspection": True,
            },
            headers=h,
        )
        assert ret.status_code == 201, ret.text
        qlots = client.get("/api/v1/inventory/quarantine").json()["items"]
        qlot = next(q for q in qlots if q["material_item_id"] == mid)
        res_q = client.post(
            f"/api/v1/inventory/quarantine/{qlot['id']}/resolve",
            json={
                "idempotency_key": f"qrej-{_uid()}",
                "expected_version": qlot["version"],
                "decision": "REJECT",
                "disposition_action": "APPROVED_FOR_SCRAP",
                "quantity": "1",
                "remarks": "Confirmed crack",
            },
            headers=h,
        )
        assert res_q.status_code == 200, res_q.text
        item_after_rej = client.get(f"/api/v1/inventory/items/{mid}").json()
        assert float(item_after_rej["rejected_qty"]) == 1.0
        assert float(item_after_rej["available_qty"]) == 0.0

        # Scrap from REJECTED bucket
        scr = client.post(
            "/api/v1/inventory/scrap-rejected",
            json={
                "idempotency_key": f"scr-{_uid()}",
                "material_item_id": mid,
                "quantity": "1",
                "expected_version": item_after_rej["version"],
                "remarks": "Surface cracks confirmed",
            },
            headers=h,
        )
        assert scr.status_code == 201, scr.text
        scr_id = scr.json()["id"]

        # Reverse the scrap -> MUST return to REJECTED, NEVER AVAILABLE!
        rev = client.post(
            "/api/v1/inventory/reversals",
            json={
                "idempotency_key": f"rev-{_uid()}",
                "target_type": "SCRAP",
                "target_id": scr_id,
                "reason": "Entered wrong sheet ID",
            },
            headers=h,
        )
        assert rev.status_code == 201, rev.text
        after = client.get(f"/api/v1/inventory/items/{mid}").json()
        assert float(after["rejected_qty"]) == 1.0
        assert float(after["available_qty"]) == 0.0
        assert float(after["scrapped_qty"]) == 0.0


def test_qr_external_url_fails_closed_without_allowed_origins() -> None:
    from app.api.v1.identifiers import _resolve_raw_value

    settings = _make_settings()
    settings.public_verify_base_url = ""
    settings.trusted_legacy_url_origins = ""
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    with sf() as db:
        res = _resolve_raw_value(
            db, uuid.uuid4(), "https://evil.example/verify/some-token", settings
        )
        assert res is None
    eng.dispose()


def test_arrange_parts_handles_multi_hole_remnant_without_budget_exhaustion() -> None:
    import math

    def hole(cx: float, cy: float, r: float) -> list[list[float]]:
        return [
            [cx + r * math.cos(-2 * math.pi * i / 32), cy + r * math.sin(-2 * math.pi * i / 32)]
            for i in range(33)
        ]

    geom = {
        "type": "Polygon",
        "coordinates": [
            [[0, 0], [2500, 0], [2500, 1250], [0, 1250], [0, 0]],
            hole(250, 250, 180),
            hole(700, 250, 180),
            hole(1150, 250, 180),
            hole(1600, 250, 180),
            hole(2050, 250, 180),
        ],
    }
    sheet = build_sheet_polygon(shape_type="REUSABLE_REMNANT", geometry_json=geom)
    parts = [
        {"name": f"P{i}", "shape_type": "RECTANGLE", "length_mm": 250, "width_mm": 180}
        for i in range(6)
    ]
    placed = arrange_parts(sheet, parts, margin=10, spacing=5, kerf=1.5)
    assert len(placed) == 6
    assert all(p["x_mm"] >= 0 and p["y_mm"] >= 0 for p in placed)


def test_bom_rejects_foreign_alt_material_grade_id() -> None:
    settings = _make_settings()
    app_a = create_app(settings)
    app_b = create_app(settings)
    with TestClient(app_a) as ca, TestClient(app_b) as cb:
        a = _bootstrap_and_login(ca, settings, _uid())
        b = _bootstrap_and_login(cb, settings, _uid())
        h = _csrf(ca)
        prod = ca.post(
            "/api/v1/products",
            json={"name": "Alt Grade Test", "product_type": "ASSEMBLY"},
            headers=h,
        )
        assert prod.status_code == 201, prod.text
        bom = ca.post(
            "/api/v1/boms",
            json={
                "product_id": prod.json()["id"],
                "revision_label": "Rev 1",
                "items": [
                    {
                        "component_name": "Plate",
                        "required_qty": "1",
                        "unit": "pcs",
                        "material_grade_id": a["grd_id"],
                        "alt_material_grade_ids": [b["grd_id"]],
                    }
                ],
            },
            headers=h,
        )
        assert bom.status_code == 422, bom.text
        assert bom.json()["error"]["code"] == "INVALID_ALT_GRADE"


def test_cutting_rejects_non_financial_scrap_value_and_cross_op_idempotency() -> None:
    settings = _make_settings()
    app_admin = create_app(settings)
    app_op = create_app(settings)
    with TestClient(app_admin) as admin, TestClient(app_op) as op_client:
        suffix = _uid()
        ctx = _bootstrap_and_login(admin, settings, suffix)
        h = _csrf(admin)
        today = factory_today("Asia/Kolkata").isoformat()

        # Invite & accept MACHINE_OPERATOR (has cutting.execute, lacks financial.read)
        op_email = f"operator.{suffix}@traceroot.test"
        inv = admin.post(
            "/api/v1/employees/invitations",
            json={
                "email": op_email,
                "full_name": "Machine Op",
                "role_codes": ["MACHINE_OPERATOR"],
            },
            headers=h,
        )
        assert inv.status_code == 201, inv.text
        acc = op_client.post(
            "/api/v1/auth/accept-invitation",
            json={"token": inv.json()["activation_token"], "password": "OperatorPassword!99"},
        )
        assert acc.status_code == 200, acc.text
        login_op = op_client.post(
            "/api/v1/auth/login",
            json={"email": op_email, "password": "OperatorPassword!99"},
        )
        assert login_op.status_code == 200, login_op.text
        h_op = _csrf(op_client)

        # Receive 2 sheets and approve them
        rec = admin.post(
            "/api/v1/inventory/receipts",
            json={
                "idempotency_key": f"rec-cut-{_uid()}",
                "supplier_id": ctx["sup_id"],
                "material_grade_id": ctx["grd_id"],
                "warehouse_id": ctx["wh1_id"],
                "storage_location_id": ctx["loc1_id"],
                "heat_number": f"HT-{_uid()}",
                "received_date": today,
                "description": "Audit cutting sheets",
                "material_category": "SHEET",
                "shape_type": "RECTANGULAR_SHEET",
                "tracking_mode": "SERIALIZED",
                "length_mm": "1000",
                "width_mm": "500",
                "thickness_mm": "3",
                "quantity": "2",
                "unit": "pcs",
                "pricing_mode": "PER_ITEM",
                "unit_price": "1500",
                "currency": "INR",
            },
            headers=h,
        )
        assert rec.status_code == 201, rec.text
        bid = rec.json()["batch_id"]
        m1, m2 = rec.json()["material_ids"]
        assert (
            admin.post(
                f"/api/v1/inventory/batches/{bid}/inspect",
                json={"inspection_type": "VISUAL", "decision": "PASS", "inspection_date": today},
                headers=h,
            ).status_code
            == 201
        )
        for mid in (m1, m2):
            assert (
                admin.post(
                    f"/api/v1/inventory/items/{mid}/inspect",
                    json={
                        "inspection_type": "VISUAL",
                        "decision": "PASS",
                        "inspection_date": today,
                    },
                    headers=h,
                ).status_code
                == 201
            )

        placement = [
            {
                "name": "Plate",
                "shape_type": "RECTANGLE",
                "x_mm": 20,
                "y_mm": 20,
                "length_mm": 200,
                "width_mm": 150,
            }
        ]
        op1 = admin.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Audit Op 1",
                "input_material_item_id": m1,
                "cutting_method": "LASER",
                "placements": placement,
            },
            headers=h,
        )
        op2 = admin.post(
            "/api/v1/cutting/operations",
            json={
                "title": "Audit Op 2",
                "input_material_item_id": m2,
                "cutting_method": "LASER",
                "placements": placement,
            },
            headers=h,
        )
        assert op1.status_code == 201 and op2.status_code == 201
        ap1 = admin.post(f"/api/v1/cutting/operations/{op1.json()['id']}/approve", headers=h)
        ap2 = admin.post(f"/api/v1/cutting/operations/{op2.json()['id']}/approve", headers=h)
        assert ap1.status_code == 200 and ap2.status_code == 200

        # B-M4: MACHINE_OPERATOR cannot set recoverable_scrap_value_inr without financial.read
        forb = op_client.post(
            f"/api/v1/cutting/operations/{op1.json()['id']}/complete",
            json={
                "idempotency_key": f"forb-{_uid()}",
                "expected_version": ap1.json()["version"],
                "component_warehouse_id": ctx["wh1_id"],
                "component_location_id": ctx["loc1_id"],
                "recoverable_scrap_value_inr": "100.00",
            },
            headers=h_op,
        )
        assert forb.status_code == 403, forb.text
        assert forb.json()["error"]["code"] == "FORBIDDEN"

        # Complete op1 legitimately
        shared_key = f"shared-cut-{_uid()}"
        done1 = admin.post(
            f"/api/v1/cutting/operations/{op1.json()['id']}/complete",
            json={
                "idempotency_key": shared_key,
                "expected_version": ap1.json()["version"],
                "component_warehouse_id": ctx["wh1_id"],
                "component_location_id": ctx["loc1_id"],
            },
            headers=h,
        )
        assert done1.status_code == 200, done1.text

        # B-H9: Reusing op1's idempotency_key on op2 must return 409 IDEMPOTENCY_CONFLICT
        clash = admin.post(
            f"/api/v1/cutting/operations/{op2.json()['id']}/complete",
            json={
                "idempotency_key": shared_key,
                "expected_version": ap2.json()["version"],
                "component_warehouse_id": ctx["wh1_id"],
                "component_location_id": ctx["loc1_id"],
            },
            headers=h,
        )
        assert clash.status_code == 409, clash.text
        assert clash.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
