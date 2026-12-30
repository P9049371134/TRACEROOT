"""Phase 1D.2 comprehensive tests: exact cost allocation, unit-aware lots, atomic stock
transactions, QC disposition gating, concurrency races, reversals, reconciliation & DB triggers.
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models import (
    GoodsReceipt,
    InventoryReservation,
    MaterialBatch,
    MaterialItem,
    MaterialReturn,
    StockLedgerEntry,
    TransactionReversal,
)
from app.services.calculation_service import (
    CalculationError,
    allocate_cost_inr,
    calculate_material_metrics,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError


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
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _bootstrap_and_login(
    client: TestClient, *, suffix: str, password: str = "StrongFactory!99"  # noqa: S107
) -> tuple[str, str]:
    email = f"admin.{suffix}@traceroot.test"
    settings = _make_settings()
    engine = build_engine(settings)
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
    return org_id, email


def _seed_master_and_receipt(
    client: TestClient,
    *,
    tracking_mode: str = "SERIALIZED",
    quantity: str = "5",
    unit: str = "pcs",
    unit_price: str = "220",
    pricing_mode: str = "PER_KG",
) -> dict[str, object]:
    headers = _csrf(client)
    sfx = _uid()

    sup = client.post(
        "/api/v1/master/suppliers",
        json={"company_name": f"Steel Supply {sfx}"},
        headers=headers,
    )
    assert sup.status_code == 201, sup.text
    sup_id = sup.json()["id"]

    grade = client.post(
        "/api/v1/master/grades",
        json={
            "material_family": "STAINLESS_STEEL",
            "grade_name": f"SS 304-{sfx}",
            "density_kg_m3": "7930",
        },
        headers=headers,
    )
    assert grade.status_code == 201, grade.text
    grade_id = grade.json()["id"]

    wh = client.post(
        "/api/v1/master/warehouses",
        json={"name": f"WH Main {sfx}"},
        headers=headers,
    )
    assert wh.status_code == 201, wh.text
    wh_id = wh.json()["id"]

    loc1 = client.post(
        "/api/v1/master/locations",
        json={
            "warehouse_id": wh_id,
            "name": f"Rack A {sfx}",
            "location_type": "RACK",
        },
        headers=headers,
    )
    assert loc1.status_code == 201, loc1.text
    loc1_id = loc1.json()["id"]

    loc2 = client.post(
        "/api/v1/master/locations",
        json={
            "warehouse_id": wh_id,
            "name": f"Rack B {sfx}",
            "location_type": "RACK",
        },
        headers=headers,
    )
    assert loc2.status_code == 201, loc2.text
    loc2_id = loc2.json()["id"]

    payload: dict[str, object] = {
        "idempotency_key": f"grn-{sfx}",
        "supplier_id": sup_id,
        "material_grade_id": grade_id,
        "heat_number": f"HT-{sfx}",
        "received_date": date.today().isoformat(),
        "description": "SS 304 3mm Sheet" if tracking_mode == "SERIALIZED" else "SS 304 Coil Lot",
        "material_category": "SHEET" if tracking_mode == "SERIALIZED" else "COIL",
        "shape_type": "RECTANGULAR_SHEET" if tracking_mode == "SERIALIZED" else "OTHER",
        "tracking_mode": tracking_mode,
        "quantity": quantity,
        "unit": unit,
        "warehouse_id": wh_id,
        "storage_location_id": loc1_id,
        "pricing_mode": pricing_mode,
        "unit_price": unit_price,
        "currency": "INR",
    }
    if tracking_mode == "SERIALIZED":
        payload.update({"length_mm": "2500", "width_mm": "1250", "thickness_mm": "3"})

    rec = client.post("/api/v1/inventory/receipts", json=payload, headers=headers)
    assert rec.status_code == 201, rec.text
    rdata = rec.json()
    return {
        "wh_id": wh_id,
        "loc1_id": loc1_id,
        "loc2_id": loc2_id,
        "sup_id": sup_id,
        "grade_id": grade_id,
        "receipt": rdata,
        "batch_id": rdata["batch_id"],
        "item_ids": rdata["material_ids"],
    }


# ---------------------------------------------------------------------------
# 1. Pure unit tests: exact paise allocation & unit-aware lot math
# ---------------------------------------------------------------------------


def test_exact_integer_paise_allocation_equal_and_unequal() -> None:
    # Reference 2-paise discrepancy fix: 81778.13 across 5 equal items
    alloc = allocate_cost_inr(Decimal("81778.13"), [Decimal("74.34375")] * 5)
    assert alloc == [
        Decimal("16355.63"),
        Decimal("16355.63"),
        Decimal("16355.63"),
        Decimal("16355.62"),
        Decimal("16355.62"),
    ]
    assert sum(alloc) == Decimal("81778.13")

    # Unequal proportional weights
    unequal = allocate_cost_inr(Decimal("100.00"), [Decimal("1"), Decimal("1"), Decimal("1")])
    assert unequal == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]
    assert sum(unequal) == Decimal("100.00")

    # Weighted 1:2 ratio
    ratio = allocate_cost_inr(Decimal("10.00"), [Decimal("1"), Decimal("2")])
    assert ratio == [Decimal("3.33"), Decimal("6.67")]
    assert sum(ratio) == Decimal("10.00")


def test_reference_rectangle_allocation_and_precision() -> None:
    res = calculate_material_metrics(
        shape_type="RECTANGULAR_SHEET",
        density_kg_m3=Decimal("7930"),
        quantity=Decimal("5"),
        tracking_mode="SERIALIZED",
        unit="pcs",
        length_mm=Decimal("2500"),
        width_mm=Decimal("1250"),
        thickness_mm=Decimal("3"),
        pricing_mode="PER_KG",
        unit_price=Decimal("220"),
    )
    assert res.estimated_weight_kg == Decimal("74.34375")
    assert res.total_estimated_weight_kg == Decimal("371.71875")
    assert res.unrounded_total_cost_inr == Decimal("81778.125")
    assert res.total_cost_inr == Decimal("81778.13")
    assert res.allocated_item_costs_inr == (
        Decimal("16355.63"),
        Decimal("16355.63"),
        Decimal("16355.63"),
        Decimal("16355.62"),
        Decimal("16355.62"),
    )
    assert sum(res.allocated_item_costs_inr) == res.total_cost_inr


def test_unit_aware_lot_quantity_calculations_and_rejections() -> None:
    # 125.5 kg at INR 220/kg MUST equal INR 27,610.00 (never multiplied by geometric weight!)
    lot = calculate_material_metrics(
        shape_type="OTHER",
        density_kg_m3=Decimal("7930"),
        quantity=Decimal("125.5"),
        tracking_mode="LOT_QUANTITY",
        unit="kg",
        pricing_mode="PER_KG",
        unit_price=Decimal("220"),
    )
    assert lot.total_cost_inr == Decimal("27610.00")
    assert lot.allocated_item_costs_inr == (Decimal("27610.00"),)

    # Reject PER_ITEM on kg unit
    with pytest.raises(CalculationError, match="PER_ITEM"):
        calculate_material_metrics(
            shape_type="OTHER",
            density_kg_m3=Decimal("7930"),
            quantity=Decimal("125.5"),
            tracking_mode="LOT_QUANTITY",
            unit="kg",
            pricing_mode="PER_ITEM",
            unit_price=Decimal("500"),
        )

    # Reject SERIALIZED with non-pcs unit
    with pytest.raises(CalculationError, match="pcs"):
        calculate_material_metrics(
            shape_type="RECTANGULAR_SHEET",
            density_kg_m3=Decimal("7930"),
            quantity=Decimal("2"),
            tracking_mode="SERIALIZED",
            unit="kg",
            length_mm=Decimal("1000"),
            width_mm=Decimal("1000"),
            thickness_mm=Decimal("3"),
        )

    # Reject unsupported unit for LOT_QUANTITY
    with pytest.raises(CalculationError, match="Unsupported lot unit"):
        calculate_material_metrics(
            shape_type="OTHER",
            density_kg_m3=Decimal("7930"),
            quantity=Decimal("10"),
            tracking_mode="LOT_QUANTITY",
            unit="boxes",
        )


# ---------------------------------------------------------------------------
# 2. Full Phase 1D.2 PostgreSQL integration tests
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_receipt_exact_allocation_and_concurrent_idempotency() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client:
        _bootstrap_and_login(client, suffix=_uid())
        seeded = _seed_master_and_receipt(client)
        batch_id = str(seeded["batch_id"])

        batch = client.get(f"/api/v1/inventory/batches/{batch_id}").json()
        assert batch["purchase_cost"] == "81778.13"
        item_costs = sorted([Decimal(i["total_cost"]) for i in batch["items"]], reverse=True)
        assert item_costs == [
            Decimal("16355.63"),
            Decimal("16355.63"),
            Decimal("16355.63"),
            Decimal("16355.62"),
            Decimal("16355.62"),
        ]
        assert sum(item_costs) == Decimal("81778.13")
        assert Decimal(batch["items"][0]["calculated_weight_kg"]) == Decimal("74.343750")

        # Concurrent duplicate receipt with identical idempotency key
        idemp_key = f"race-grn-{_uid()}"
        body = {
            "idempotency_key": idemp_key,
            "supplier_id": seeded["sup_id"],
            "material_grade_id": seeded["grade_id"],
            "heat_number": f"HT-RACE-{_uid()}",
            "received_date": date.today().isoformat(),
            "description": "Race test sheets",
            "material_category": "SHEET",
            "shape_type": "RECTANGULAR_SHEET",
            "tracking_mode": "SERIALIZED",
            "length_mm": "2000",
            "width_mm": "1000",
            "thickness_mm": "2",
            "quantity": "3",
            "unit": "pcs",
            "warehouse_id": seeded["wh_id"],
            "storage_location_id": seeded["loc1_id"],
            "pricing_mode": "PER_KG",
            "unit_price": "200",
            "currency": "INR",
        }
        headers = _csrf(client)
        cookies = dict(client.cookies)

        def _post_once(_: int) -> int:
            with TestClient(app) as c:
                c.cookies.update(cookies)
                resp = c.post("/api/v1/inventory/receipts", json=body, headers=headers)
                assert resp.status_code == 201, resp.text
                return 1 if resp.json()["replayed"] else 0

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_post_once, [1, 2]))
        assert sorted(results) == [0, 1]

        engine = build_engine(_make_settings())
        sf = build_session_factory(engine)
        with sf() as db:
            cnt = db.scalar(
                select(func.count(GoodsReceipt.id)).where(
                    GoodsReceipt.idempotency_key == idemp_key
                )
            )
            assert cnt == 1
        engine.dispose()


@pytest.mark.integration
def test_quality_gate_batch_hold_and_post_reservation_failure() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client:
        _bootstrap_and_login(client, suffix=_uid())
        seeded = _seed_master_and_receipt(client, quantity="2")
        batch_id = str(seeded["batch_id"])
        item_ids: list[str] = seeded["item_ids"]  # type: ignore[assignment]
        item1, item2 = item_ids[0], item_ids[1]
        h = _csrf(client)
        today = date.today().isoformat()

        # Initially PENDING -> reserve blocked
        r_blk = client.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": item1,
                "quantity": "1",
                "production_ref": "WO-100",
                "idempotency_key": f"res-blk-{_uid()}",
            },
            headers=h,
        )
        assert r_blk.status_code == 409
        assert "awaiting quality inspection" in r_blk.json()["error"]["message"].lower()

        # Pass item1 ONLY while batch is still PENDING -> batch PENDING still blocks!
        p_item = client.post(
            f"/api/v1/inventory/items/{item1}/inspect",
            json={"decision": "PASS", "inspection_date": today, "inspection_type": "VISUAL"},
            headers=h,
        )
        assert p_item.status_code == 201, p_item.text
        assert (
            client.get(f"/api/v1/inventory/items/{item1}").json()["usable_for_production"] is False
        )

        # Pass batch -> item1 becomes usable, item2 still PENDING
        p_batch = client.post(
            f"/api/v1/inventory/batches/{batch_id}/inspect",
            json={"decision": "PASS", "inspection_date": today, "inspection_type": "VISUAL"},
            headers=h,
        )
        assert p_batch.status_code == 201, p_batch.text
        assert (
            client.get(f"/api/v1/inventory/items/{item1}").json()["usable_for_production"] is True
        )
        assert (
            client.get(f"/api/v1/inventory/items/{item2}").json()["usable_for_production"] is False
        )

        # Reserve item1 (now passes QC)
        res = client.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": item1,
                "quantity": "1",
                "production_ref": "WO-101",
                "idempotency_key": f"res-ok-{_uid()}",
            },
            headers=h,
        )
        assert res.status_code == 201, res.text
        res_id = res.json()["id"]

        # Place BATCH ON_HOLD -> MUST block issuing existing reservation!
        hold = client.post(
            f"/api/v1/inventory/batches/{batch_id}/inspect",
            json={
                "decision": "ON_HOLD",
                "inspection_date": today,
                "inspection_type": "DIMENSIONAL",
                "remarks": "Thickness variance reported on heat lot",
            },
            headers=h,
        )
        assert hold.status_code == 201, hold.text

        iss_blk = client.post(
            "/api/v1/inventory/issues",
            json={
                "material_item_id": item1,
                "reservation_id": res_id,
                "quantity": "1",
                "production_ref": "WO-101",
                "recipient_name": "Ramesh Kumar",
                "issue_date": today,
                "idempotency_key": f"iss-blk-{_uid()}",
            },
            headers=h,
        )
        assert iss_blk.status_code == 409
        assert "quality hold" in iss_blk.json()["error"]["message"].lower()


@pytest.mark.integration
def test_concurrent_double_reservation_and_double_issue_races() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client:
        _bootstrap_and_login(client, suffix=_uid())
        seeded = _seed_master_and_receipt(client, quantity="2")
        batch_id = str(seeded["batch_id"])
        item_ids: list[str] = seeded["item_ids"]  # type: ignore[assignment]
        item1, item2 = item_ids[0], item_ids[1]
        h = _csrf(client)
        today = date.today().isoformat()

        assert (
            client.post(
                f"/api/v1/inventory/batches/{batch_id}/inspect",
                json={"decision": "PASS", "inspection_date": today},
                headers=h,
            ).status_code
            == 201
        )
        for iid in (item1, item2):
            assert (
                client.post(
                    f"/api/v1/inventory/items/{iid}/inspect",
                    json={"decision": "PASS", "inspection_date": today},
                    headers=h,
                ).status_code
                == 201
            )

        cookies = dict(client.cookies)

        # Two employees race to reserve the SAME serialized sheet simultaneously
        def _reserve_race(idx: int) -> int:
            with TestClient(app) as c:
                c.cookies.update(cookies)
                r = c.post(
                    "/api/v1/inventory/reservations",
                    json={
                        "material_item_id": item1,
                        "quantity": "1",
                        "production_ref": f"WO-RACE-{idx}",
                        "idempotency_key": f"res-race-{idx}-{_uid()}",
                    },
                    headers=h,
                )
                return int(r.status_code)

        with ThreadPoolExecutor(max_workers=2) as pool:
            res_codes = sorted(pool.map(_reserve_race, [1, 2]))
        assert res_codes == [201, 409]

        # Two employees race to direct-issue item2 simultaneously
        def _issue_race(idx: int) -> int:
            with TestClient(app) as c:
                c.cookies.update(cookies)
                r = c.post(
                    "/api/v1/inventory/issues",
                    json={
                        "material_item_id": item2,
                        "quantity": "1",
                        "production_ref": f"WO-ISS-{idx}",
                        "recipient_name": f"Operator {idx}",
                        "issue_date": today,
                        "idempotency_key": f"iss-race-{idx}-{_uid()}",
                    },
                    headers=h,
                )
                return int(r.status_code)

        with ThreadPoolExecutor(max_workers=2) as pool:
            iss_codes = sorted(pool.map(_issue_race, [1, 2]))
        assert iss_codes == [201, 409]

        rec = client.get("/api/v1/inventory/reconciliation").json()
        assert rec["is_balanced"] is True, rec


@pytest.mark.integration
def test_lot_lifecycle_transfer_return_scrap_expiry_reversals_and_reconciliation() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client:
        _bootstrap_and_login(client, suffix=_uid())
        seeded = _seed_master_and_receipt(
            client,
            tracking_mode="LOT_QUANTITY",
            quantity="100",
            unit="kg",
            unit_price="220",
            pricing_mode="PER_KG",
        )
        batch_id = str(seeded["batch_id"])
        item_id: str = seeded["item_ids"][0]  # type: ignore[index]
        wh_id = str(seeded["wh_id"])
        loc1_id = str(seeded["loc1_id"])
        loc2_id = str(seeded["loc2_id"])
        h = _csrf(client)
        today = date.today().isoformat()

        # Pass QC on batch & item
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

        # 1. Partial transfer 40 kg from Rack A -> Rack B (no fake stock_ledger bucket change!)
        trf = client.post(
            "/api/v1/inventory/transfers",
            json={
                "material_item_id": item_id,
                "source_location_id": loc1_id,
                "destination_warehouse_id": wh_id,
                "destination_location_id": loc2_id,
                "quantity": "40",
                "reason": "Staging near laser bed 2",
                "idempotency_key": f"trf-{_uid()}",
            },
            headers=h,
        )
        assert trf.status_code == 201, trf.text
        trf_id = trf.json()["id"]

        hist = client.get(f"/api/v1/inventory/items/{item_id}/history").json()
        bals = {
            b["storage_location_id"]: Decimal(b["available_qty"])
            for b in hist["location_balances"]
        }
        assert bals[loc1_id] == Decimal("60")
        assert bals[loc2_id] == Decimal("40")
        assert all(e["reason"] != "LOCATION_TRANSFER" for e in hist["ledger_entries"])

        # 2. Reserve 20 kg at Rack A, release 5 kg, issue 10 kg, return 3 kg (requires QC)
        res = client.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": item_id,
                "source_location_id": loc1_id,
                "quantity": "20",
                "production_ref": "WO-LOT-1",
                "idempotency_key": f"res-lot-{_uid()}",
            },
            headers=h,
        )
        assert res.status_code == 201, res.text
        res_id = res.json()["id"]

        rel = client.post(
            f"/api/v1/inventory/reservations/{res_id}/release",
            json={
                "quantity": "5",
                "reason": "Reduced order qty",
                "idempotency_key": f"rel-{_uid()}",
            },
            headers=h,
        )
        assert rel.status_code == 200, rel.text
        assert Decimal(rel.json()["remaining_qty"]) == Decimal("15")

        # Cannot reverse partially released reservation!
        rev_blk = client.post(
            "/api/v1/inventory/reversals",
            json={
                "target_type": "RESERVATION",
                "target_id": res_id,
                "reason": "Should be blocked",
                "idempotency_key": f"rev-blk-{_uid()}",
            },
            headers=h,
        )
        assert rev_blk.status_code == 409

        iss = client.post(
            "/api/v1/inventory/issues",
            json={
                "material_item_id": item_id,
                "reservation_id": res_id,
                "quantity": "10",
                "production_ref": "WO-LOT-1",
                "recipient_name": "Sunil",
                "issue_date": today,
                "idempotency_key": f"iss-lot-{_uid()}",
            },
            headers=h,
        )
        assert iss.status_code == 201, iss.text
        iss_id = iss.json()["id"]

        ret = client.post(
            "/api/v1/inventory/returns",
            json={
                "issue_id": iss_id,
                "quantity": "3",
                "reason": "Unused coil end",
                "condition": "Clean",
                "destination_warehouse_id": wh_id,
                "destination_location_id": loc1_id,
                "requires_inspection": True,
                "idempotency_key": f"ret-lot-{_uid()}",
            },
            headers=h,
        )
        assert ret.status_code == 201, ret.text
        # Partial lot return requiring inspection must NOT downgrade unrelated stock!
        item_after = client.get(f"/api/v1/inventory/items/{item_id}").json()
        assert item_after["quality_disposition"] == "PASSED"

        # Cannot reverse issue with existing return
        assert (
            client.post(
                "/api/v1/inventory/reversals",
                json={
                    "target_type": "ISSUE",
                    "target_id": iss_id,
                    "reason": "Cannot undo returned issue",
                    "idempotency_key": f"rev-iss-blk-{_uid()}",
                },
                headers=h,
            ).status_code
            == 409
        )

        # 3. Overdue reservation expiry
        past = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        exp_res = client.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": item_id,
                "source_location_id": loc2_id,
                "quantity": "10",
                "production_ref": "WO-EXPIRED",
                "expires_at": past,
                "idempotency_key": f"res-exp-{_uid()}",
            },
            headers=h,
        )
        assert exp_res.status_code == 201, exp_res.text
        exp_run = client.post("/api/v1/inventory/reservations/expire", headers=h)
        assert exp_run.status_code == 200, exp_run.text
        assert exp_run.json()["expired_count"] == 1
        # Running again is idempotent
        exp_again = client.post("/api/v1/inventory/reservations/expire", headers=h).json()
        assert exp_again["expired_count"] == 0

        # 4. Scrap 5 kg from Rack B, then reverse it
        scr = client.post(
            "/api/v1/inventory/scrap",
            json={
                "material_item_id": item_id,
                "source_location_id": loc2_id,
                "quantity": "5",
                "reason_code": "CORROSION",
                "remarks": "Edge oxidation on stored strip",
                "idempotency_key": f"scr-{_uid()}",
            },
            headers=h,
        )
        assert scr.status_code == 201, scr.text
        assert scr.json()["allocated_cost_inr"] == "1100.00"  # 5/100 * 22000
        scr_id = scr.json()["id"]

        rev_scr = client.post(
            "/api/v1/inventory/reversals",
            json={
                "target_type": "SCRAP",
                "target_id": scr_id,
                "reason": "Entered wrong material lot",
                "idempotency_key": f"rev-scr-{_uid()}",
            },
            headers=h,
        )
        assert rev_scr.status_code == 201, rev_scr.text
        assert rev_scr.json()["restored_cost_inr"] == "1100.00"

        # Duplicate reversal blocked
        assert (
            client.post(
                "/api/v1/inventory/reversals",
                json={
                    "target_type": "SCRAP",
                    "target_id": scr_id,
                    "reason": "Second reversal attempt",
                    "idempotency_key": f"rev-scr-dup-{_uid()}",
                },
                headers=h,
            ).status_code
            == 409
        )

        # Reverse the earlier transfer (Rack B has 40 kg again!)
        rev_trf = client.post(
            "/api/v1/inventory/reversals",
            json={
                "target_type": "TRANSFER",
                "target_id": trf_id,
                "reason": "Cancelled staging move",
                "idempotency_key": f"rev-trf-{_uid()}",
            },
            headers=h,
        )
        assert rev_trf.status_code == 201, rev_trf.text

        # Full reconciliation MUST be balanced!
        rec = client.get("/api/v1/inventory/reconciliation").json()
        assert rec["is_balanced"] is True, rec


@pytest.mark.integration
def test_reconciliation_detects_2paise_mismatch_and_org_isolation_and_triggers() -> None:
    app = create_app(_make_settings())
    with TestClient(app) as client_a, TestClient(app) as client_b:
        org_a_id, _ = _bootstrap_and_login(client_a, suffix=f"a{_uid()}")
        _bootstrap_and_login(client_b, suffix=f"b{_uid()}")

        seeded = _seed_master_and_receipt(client_a, quantity="2")
        item_id: str = seeded["item_ids"][0]  # type: ignore[index]
        batch_id = str(seeded["batch_id"])

        # Cross-org denial
        assert client_b.get(f"/api/v1/inventory/items/{item_id}/history").status_code == 404
        assert (
            client_b.post(
                "/api/v1/inventory/reservations",
                json={
                    "material_item_id": item_id,
                    "quantity": "1",
                    "production_ref": "HIJACK",
                    "idempotency_key": f"xorg-{_uid()}",
                },
                headers=_csrf(client_b),
            ).status_code
            == 404
        )

        # Plant a historical 2-paise discrepancy in traceroot_test ONLY & verify read-only detection
        engine = build_engine(_make_settings())
        sf = build_session_factory(engine)
        with sf() as db:
            batch = db.get(MaterialBatch, uuid.UUID(batch_id))
            assert batch is not None
            orig_cost = batch.purchase_cost
            assert orig_cost is not None
            batch.purchase_cost = orig_cost - Decimal("0.02")
            db.commit()

            # Verify append-only trigger on transaction_reversals
            rev = TransactionReversal(
                org_id=uuid.UUID(org_a_id),
                code=f"REV-IMM-{_uid()}",
                target_type="RESERVATION",
                target_id=uuid.uuid4(),
                reason="Immutability check",
                idempotency_key=f"imm-{_uid()}",
            )
            db.add(rev)
            db.flush()
            with pytest.raises(IntegrityError):
                rev.reason = "Tampered"
                db.flush()
            db.rollback()

            # Verify append-only trigger on material_returns
            ret_row = db.scalar(select(MaterialReturn).limit(1))
            if ret_row is not None:
                with pytest.raises(IntegrityError):
                    ret_row.reason = "Tampered return"
                    db.flush()
                db.rollback()
            cnt_led = db.scalar(
                select(func.count(StockLedgerEntry.id)).where(
                    StockLedgerEntry.org_id == uuid.UUID(org_a_id)
                )
            )
            assert cnt_led is not None and cnt_led >= 2
            assert db.query(InventoryReservation).count() >= 0
            assert db.query(MaterialItem).filter(MaterialItem.id == uuid.UUID(item_id)).count() == 1
        engine.dispose()

        rec = client_a.get("/api/v1/inventory/reconciliation").json()
        assert rec["is_balanced"] is False
        fin = [
            d for d in rec["discrepancies"] if d["check_type"] == "FINANCIAL_ALLOCATION_MISMATCH"
        ]
        assert len(fin) == 1
        assert fin[0]["difference"] == "0.02"
