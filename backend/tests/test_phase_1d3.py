"""Phase 1D.3 comprehensive tests: partial-return quarantine conservation, approval/rejection,
auto reservation expiry, IST timezone boundaries, dashboard analytics, warehouse tree,
low-stock thresholds, CSV/XLSX/PDF exports, and formula-injection sanitization.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import date_bounds_to_utc, factory_today, preset_date_range
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.services.export_service import sanitize_spreadsheet_cell
from app.services.inventory_tx_service import expire_all_orgs_overdue_reservations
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
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _bootstrap_and_login(
    client: TestClient, *, suffix: str, password: str = "StrongFactory!99"  # noqa: S107
) -> str:
    email = f"admin.{suffix}@traceroot.test"
    engine = build_engine(_make_settings())
    sf = build_session_factory(engine)
    with sf() as db:
        org, _ = bootstrap_first_admin(
            db,
            factory_name=f"Factory {suffix}",
            factory_code=f"FAC-{suffix.upper()}",
            admin_full_name=f"Admin {suffix}",
            admin_email=email,
            password=password,
        )
        org_id = str(org.id)
    engine.dispose()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return org_id


# ---------------------------------------------------------------------------
# 1. Pure unit tests: IST timezone midnight boundaries & formula sanitization
# ---------------------------------------------------------------------------


def test_factory_timezone_midnight_month_and_year_boundaries() -> None:
    # 2026-12-28 19:00 UTC == 2026-12-29 00:30 IST (after midnight in India!)
    late_utc = datetime(2026, 12, 28, 19, 0, 0, tzinfo=UTC)
    assert factory_today("Asia/Kolkata", now_utc=late_utc) == date(2026, 12, 29)
    assert factory_today("UTC", now_utc=late_utc) == date(2026, 12, 28)

    # Year boundary: 2026-12-31 18:30 UTC == 2027-01-01 00:00 IST
    nye_utc = datetime(2026, 12, 31, 18, 30, 0, tzinfo=UTC)
    assert factory_today("Asia/Kolkata", now_utc=nye_utc) == date(2027, 1, 1)
    assert preset_date_range("previous_month", "Asia/Kolkata", now_utc=nye_utc) == (
        date(2026, 12, 1),
        date(2026, 12, 31),
    )

    s_utc, e_utc = date_bounds_to_utc(date(2026, 12, 29), date(2026, 12, 29), "Asia/Kolkata")
    assert s_utc == datetime(2026, 12, 28, 18, 30, 0, tzinfo=UTC)
    assert e_utc == datetime(2026, 12, 29, 18, 30, 0, tzinfo=UTC)


def test_spreadsheet_formula_injection_sanitization() -> None:
    assert sanitize_spreadsheet_cell("=CMD|' /C calc'!A0") == "'=CMD|' /C calc'!A0"
    assert sanitize_spreadsheet_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert sanitize_spreadsheet_cell("-10+20") == "'-10+20"
    assert sanitize_spreadsheet_cell("@evil") == "'@evil"
    assert sanitize_spreadsheet_cell("SS 304 Sheet") == "SS 304 Sheet"
    assert sanitize_spreadsheet_cell(None) == ""


# ---------------------------------------------------------------------------
# 2. Full Phase 1D.3 PostgreSQL integration tests
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_partial_return_quarantine_conservation_approval_rejection_and_reconciliation() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client:
        _bootstrap_and_login(client, suffix=_uid())
        h = _csrf(client)
        sfx = _uid()
        today = factory_today("Asia/Kolkata").isoformat()

        # Verify /auth/me exposes factory_today & timezone
        me = client.get("/api/v1/auth/me").json()
        assert me["active_organization"]["timezone"] == "Asia/Kolkata"
        assert me["factory_today"] == today

        sup_id = client.post(
            "/api/v1/master/suppliers", json={"company_name": f"Sup {sfx}"}, headers=h
        ).json()["id"]
        grade_id = client.post(
            "/api/v1/master/grades",
            json={
                "material_family": "STAINLESS_STEEL",
                "grade_name": f"SS 304-{sfx}",
                "density_kg_m3": "7930",
            },
            headers=h,
        ).json()["id"]
        wh_id = client.post(
            "/api/v1/master/warehouses", json={"name": f"WH {sfx}"}, headers=h
        ).json()["id"]
        loc_id = client.post(
            "/api/v1/master/locations",
            json={
                "warehouse_id": wh_id,
                "name": f"Rack A {sfx}",
                "location_type": "RACK",
                "capacity_qty": "200",
                "capacity_unit": "kg",
            },
            headers=h,
        ).json()["id"]

        # Receive 100 kg coil lot at INR 220/kg = INR 22,000.00
        rec = client.post(
            "/api/v1/inventory/receipts",
            json={
                "idempotency_key": f"grn-q-{sfx}",
                "supplier_id": sup_id,
                "material_grade_id": grade_id,
                "heat_number": f"HT-{sfx}",
                "received_date": today,
                "description": "SS 304 Coil 100 kg",
                "material_category": "COIL",
                "shape_type": "OTHER",
                "tracking_mode": "LOT_QUANTITY",
                "quantity": "100",
                "unit": "kg",
                "warehouse_id": wh_id,
                "storage_location_id": loc_id,
                "pricing_mode": "PER_KG",
                "unit_price": "220",
                "currency": "INR",
            },
            headers=h,
        )
        assert rec.status_code == 201, rec.text
        batch_id = rec.json()["batch_id"]
        item_id = rec.json()["material_ids"][0]

        # Approve batch & item
        client.post(
            f"/api/v1/inventory/batches/{batch_id}/inspect",
            json={"decision": "PASS", "inspection_date": today},
            headers=h,
        )
        client.post(
            f"/api/v1/inventory/items/{item_id}/inspect",
            json={"decision": "PASS", "inspection_date": today},
            headers=h,
        )

        # Issue 40 kg -> usable=60, issued=40
        iss = client.post(
            "/api/v1/inventory/issues",
            json={
                "material_item_id": item_id,
                "quantity": "40",
                "production_ref": "WO-Q-1",
                "recipient_name": "Ravi",
                "issue_date": today,
                "idempotency_key": f"iss-q-{sfx}",
            },
            headers=h,
        )
        assert iss.status_code == 201, iss.text
        iss_id = iss.json()["id"]

        # Return 15 kg REQUIRING INSPECTION:
        # Expected: usable=60, issued=25, quarantined=15, total=100!
        ret = client.post(
            "/api/v1/inventory/returns",
            json={
                "issue_id": iss_id,
                "quantity": "15",
                "reason": "Edge burr check required",
                "condition": "Slightly scratched",
                "destination_warehouse_id": wh_id,
                "destination_location_id": loc_id,
                "requires_inspection": True,
                "idempotency_key": f"ret-q-{sfx}",
            },
            headers=h,
        )
        assert ret.status_code == 201, ret.text

        item = client.get(f"/api/v1/inventory/items/{item_id}").json()
        assert Decimal(item["available_qty"]) == Decimal("60")
        assert Decimal(item["issued_qty"]) == Decimal("25")
        assert Decimal(item["quarantined_qty"]) == Decimal("15")
        assert item["usable_for_production"] is True

        # Quarantined 15 kg CANNOT be reserved!
        assert (
            client.post(
                "/api/v1/inventory/reservations",
                json={
                    "material_item_id": item_id,
                    "quantity": "65",
                    "production_ref": "WO-OVER",
                    "idempotency_key": f"res-over-{sfx}",
                },
                headers=h,
            ).status_code
            == 409
        )

        ql = client.get("/api/v1/inventory/quarantine").json()["items"][0]
        assert Decimal(ql["remaining_qty"]) == Decimal("15")
        ql_id = ql["id"]

        # Partially approve 10 kg -> avail=70, quarantined=5
        app_r = client.post(
            f"/api/v1/inventory/quarantine/{ql_id}/resolve",
            json={
                "decision": "APPROVE",
                "quantity": "10",
                "remarks": "Passed dimensional check",
                "idempotency_key": f"qrn-ok-{sfx}",
            },
            headers=h,
        )
        assert app_r.status_code == 200, app_r.text
        assert app_r.json()["status"] == "PARTIALLY_RESOLVED"

        # Reject remaining 5 kg -> MOVED TO REJECTED (NOT auto-scrapped!), status=MIXED!
        rej_r = client.post(
            f"/api/v1/inventory/quarantine/{ql_id}/resolve",
            json={
                "decision": "REJECT",
                "disposition_action": "APPROVED_FOR_SCRAP",
                "quantity": "5",
                "remarks": "Deep surface scratch",
                "idempotency_key": f"qrn-rej-{sfx}",
            },
            headers=h,
        )
        assert rej_r.status_code == 200, rej_r.text
        assert rej_r.json()["status"] == "MIXED"
        item2 = client.get(f"/api/v1/inventory/items/{item_id}").json()
        assert Decimal(item2["available_qty"]) == Decimal("70")
        assert Decimal(item2["quarantined_qty"]) == Decimal("0")
        assert Decimal(item2["rejected_qty"]) == Decimal("5")
        assert Decimal(item2["scrapped_qty"]) == Decimal("0")

        # Full reconciliation MUST be balanced before explicit scrap
        rec_rep = client.get("/api/v1/inventory/reconciliation").json()
        assert rec_rep["is_balanced"] is True, rec_rep

        # Explicit authorized scrap moves 5 kg REJECTED -> SCRAPPED
        scr_r = client.post(
            "/api/v1/inventory/scrap-rejected",
            json={
                "material_item_id": item_id,
                "source_location_id": loc_id,
                "quantity": "5",
                "remarks": "Confirmed disposal of rejected 5 kg",
                "idempotency_key": f"scr-rej-{sfx}",
            },
            headers=h,
        )
        assert scr_r.status_code == 201, scr_r.text
        item3 = client.get(f"/api/v1/inventory/items/{item_id}").json()
        assert Decimal(item3["rejected_qty"]) == Decimal("0")
        assert Decimal(item3["scrapped_qty"]) == Decimal("5")

        # Full reconciliation MUST remain balanced after explicit scrap
        rec_rep2 = client.get("/api/v1/inventory/reconciliation").json()
        assert rec_rep2["is_balanced"] is True, rec_rep2


@pytest.mark.integration
def test_auto_expiry_dashboard_alerts_warehouse_tree_and_exports() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client_a, TestClient(app) as client_b:
        _bootstrap_and_login(client_a, suffix=f"a{_uid()}")
        _bootstrap_and_login(client_b, suffix=f"b{_uid()}")
        h = _csrf(client_a)
        sfx = _uid()
        today = factory_today("Asia/Kolkata").isoformat()

        sup_id = client_a.post(
            "/api/v1/master/suppliers", json={"company_name": f"=HYPERLINK({sfx})"}, headers=h
        ).json()["id"]
        grade_id = client_a.post(
            "/api/v1/master/grades",
            json={
                "material_family": "MILD_STEEL",
                "grade_name": f"MS-{sfx}",
                "density_kg_m3": "7850",
            },
            headers=h,
        ).json()["id"]
        wh_id = client_a.post(
            "/api/v1/master/warehouses", json={"name": f"WH-{sfx}"}, headers=h
        ).json()["id"]
        loc_id = client_a.post(
            "/api/v1/master/locations",
            json={
                "warehouse_id": wh_id,
                "name": "Rack 1",
                "location_type": "RACK",
                "capacity_qty": "10",
                "capacity_unit": "pcs",
            },
            headers=h,
        ).json()["id"]

        rec = client_a.post(
            "/api/v1/inventory/receipts",
            json={
                "idempotency_key": f"grn-d-{sfx}",
                "supplier_id": sup_id,
                "material_grade_id": grade_id,
                "heat_number": f"HT-{sfx}",
                "received_date": today,
                "description": "=Formula Test Sheet",
                "material_category": "SHEET",
                "shape_type": "RECTANGULAR_SHEET",
                "tracking_mode": "SERIALIZED",
                "length_mm": "2500",
                "width_mm": "1250",
                "thickness_mm": "3",
                "quantity": "3",
                "unit": "pcs",
                "warehouse_id": wh_id,
                "storage_location_id": loc_id,
                "pricing_mode": "PER_KG",
                "unit_price": "100",
                "currency": "INR",
            },
            headers=h,
        )
        assert rec.status_code == 201, rec.text
        batch_id = rec.json()["batch_id"]
        item1 = rec.json()["material_ids"][0]
        for iid in rec.json()["material_ids"]:
            client_a.post(
                f"/api/v1/inventory/items/{iid}/inspect",
                json={"decision": "PASS", "inspection_date": today},
                headers=h,
            )
        client_a.post(
            f"/api/v1/inventory/batches/{batch_id}/inspect",
            json={"decision": "PASS", "inspection_date": today},
            headers=h,
        )

        # Create low-stock threshold (min 10 pcs, current usable 3 pcs -> shortfall 7)
        th = client_a.post(
            "/api/v1/analytics/thresholds",
            json={
                "material_grade_id": grade_id,
                "warehouse_id": wh_id,
                "unit": "pcs",
                "min_qty": "10",
            },
            headers=h,
        )
        assert th.status_code == 201, th.text
        assert th.json()["alert_status"] == "LOW_STOCK"
        assert Decimal(th.json()["shortfall_qty"]) == Decimal("7")

        # Create overdue reservation & run backend auto-expiry sweep twice (idempotent!)
        past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        client_a.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": item1,
                "quantity": "1",
                "production_ref": "WO-AUTO-EXP",
                "expires_at": past,
                "idempotency_key": f"exp-auto-{sfx}",
            },
            headers=h,
        )
        engine = build_engine(_make_settings())
        sf = build_session_factory(engine)
        assert expire_all_orgs_overdue_reservations(sf) == 1
        assert expire_all_orgs_overdue_reservations(sf) == 0
        engine.dispose()

        # Dashboard metrics for Org A (isolated from Org B!)
        dash_a = client_a.get("/api/v1/analytics/dashboard?preset=today").json()
        assert dash_a["counts"]["total_items"] == 3
        assert dash_a["counts"]["low_stock_alerts"] == 1
        assert dash_a["valuation"]["total_inr"] is not None

        dash_b = client_b.get("/api/v1/analytics/dashboard?preset=today").json()
        assert dash_b["counts"]["total_items"] == 0
        assert dash_b["counts"]["low_stock_alerts"] == 0

        # Warehouse tree capacity utilization (3 / 10 pcs = 30.0%)
        tree = client_a.get("/api/v1/analytics/warehouse-tree").json()
        assert tree[0]["locations"][0]["utilization_pct"] == "30.0"

        # Exports: CSV, XLSX, PDF
        csv_r = client_a.get("/api/v1/reports/stock/export?format=csv")
        assert csv_r.status_code == 200
        assert "Current Stock Report" in csv_r.text

        xlsx_r = client_a.get("/api/v1/reports/valuation/export?format=xlsx")
        assert xlsx_r.status_code == 200
        assert xlsx_r.content[:2] == b"PK"  # ZIP/XLSX magic bytes

        pdf_r = client_a.get("/api/v1/reports/receipts/export?format=pdf")
        assert pdf_r.status_code == 200
        assert pdf_r.content[:4] == b"%PDF"
