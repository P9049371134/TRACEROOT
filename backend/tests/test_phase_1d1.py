"""Tests for Phase 1D.1: engineering calculations, sequences, master data, and goods receipt."""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.cli.reset_password import reset_user_password
from app.core.config import Settings
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models import MaterialBatch, MaterialItem, StockLedgerEntry
from app.services.calculation_service import CalculationError, calculate_material_metrics
from app.services.sequence_service import allocate_code
from fastapi.testclient import TestClient
from sqlalchemy import func, select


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
        login_max_attempts=10,
        cors_origins="http://localhost:5173",
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


# ---- Pure Decimal Engineering Calculation Tests ----


def test_reference_rectangle_calculation() -> None:
    res = calculate_material_metrics(
        shape_type="RECTANGULAR_SHEET",
        density_kg_m3=Decimal("7930"),
        quantity=Decimal("5"),
        length_mm=Decimal("2500"),
        width_mm=Decimal("1250"),
        thickness_mm=Decimal("3"),
        pricing_mode="PER_KG",
        unit_price=Decimal("220"),
    )
    assert res.area_mm2 == Decimal("3125000.0000")
    assert res.volume_mm3 == Decimal("9375000.0000")
    assert res.estimated_weight_kg == Decimal("74.34375")
    assert res.total_estimated_weight_kg == Decimal("371.71875")
    assert res.unrounded_total_cost_inr == Decimal("81778.125")
    assert res.total_cost_inr == Decimal("81778.13")  # ROUND_HALF_UP
    assert res.area_provenance == "CALCULATED_FORMULA"
    assert res.weight_provenance == "ESTIMATED_THEORETICAL"


def test_circular_ring_triangle_and_irregular_calculations() -> None:
    circle = calculate_material_metrics(
        shape_type="CIRCULAR_SHEET",
        density_kg_m3=Decimal("7850"),
        quantity=Decimal("2"),
        diameter_mm=Decimal("1000"),
        thickness_mm=Decimal("10"),
    )
    assert circle.area_mm2 == Decimal("785398.1634")

    ring = calculate_material_metrics(
        shape_type="RING",
        density_kg_m3=Decimal("7850"),
        quantity=Decimal("1"),
        diameter_mm=Decimal("1000"),
        inner_diameter_mm=Decimal("500"),
        thickness_mm=Decimal("10"),
    )
    assert ring.area_mm2 == Decimal("589048.6225")

    with pytest.raises(CalculationError, match="Inner diameter must be smaller"):
        calculate_material_metrics(
            shape_type="RING",
            density_kg_m3=Decimal("7850"),
            quantity=Decimal("1"),
            diameter_mm=Decimal("500"),
            inner_diameter_mm=Decimal("500"),
            thickness_mm=Decimal("10"),
        )

    tri = calculate_material_metrics(
        shape_type="TRIANGULAR_PLATE",
        density_kg_m3=Decimal("2700"),
        quantity=Decimal("1"),
        base_mm=Decimal("1000"),
        height_mm=Decimal("600"),
        thickness_mm=Decimal("5"),
    )
    assert tri.area_mm2 == Decimal("300000.0000")

    # Irregular MUST NOT derive area from bounding box!
    irr = calculate_material_metrics(
        shape_type="IRREGULAR_SHEET",
        density_kg_m3=Decimal("7850"),
        quantity=Decimal("1"),
        length_mm=Decimal("2000"),
        width_mm=Decimal("1000"),
        thickness_mm=Decimal("6"),
    )
    assert irr.area_mm2 is None
    assert irr.area_provenance == "UNKNOWN"
    assert irr.estimated_weight_kg is None


# ---- Live PostgreSQL Integration Tests ----


@pytest.mark.integration
def test_concurrent_identifier_allocation_has_zero_duplicates() -> None:
    s = _make_settings()
    engine = build_engine(s)
    sf = build_session_factory(engine)
    tag = _uid()
    with sf() as db:
        org, _ = bootstrap_first_admin(
            db,
            factory_name=f"Seq Org {tag}",
            factory_code=f"SEQ-{tag.upper()}",
            admin_full_name="Seq Admin",
            admin_email=f"seq-{tag}@factory.in",
            password="StrongPassword!1",
        )
        org_id = org.id

    def _alloc(_: int) -> str:
        with sf() as db:
            code = allocate_code(db, org_id=org_id, entity_key="material")
            db.commit()
            return code

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(_alloc, range(12)))
        assert len(codes) == 12
        assert len(set(codes)) == 12
        assert sorted(codes) == [f"MAT-{str(n).zfill(6)}" for n in range(1, 13)]
    finally:
        engine.dispose()


@pytest.mark.integration
def test_full_master_data_goods_receipt_idempotency_and_permissions() -> None:
    s = _make_settings()
    app = create_app(s)
    engine = build_engine(s)
    sf = build_session_factory(engine)
    tag = _uid()
    admin_email = f"md-{tag}@factory.in"
    admin_pw = "AdminPass!2026"

    with sf() as db:
        org_a, _ = bootstrap_first_admin(
            db,
            factory_name=f"Plant A {tag}",
            factory_code=f"PA-{tag.upper()}",
            admin_full_name="Admin A",
            admin_email=admin_email,
            password=admin_pw,
        )
        org_b, _ = bootstrap_first_admin(
            db,
            factory_name=f"Plant B {tag}",
            factory_code=f"PB-{tag.upper()}",
            admin_full_name="Admin B",
            admin_email=f"mdb-{tag}@factory.in",
            password=admin_pw,
        )
        _ = (org_a.id, org_b.id)

    try:
        with TestClient(app) as client:
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"email": admin_email, "password": admin_pw},
                ).status_code
                == 200
            )

            # Create Supplier, Customer, Grade (SS 304 density 7930), Warehouse, Locations
            sup = client.post(
                "/api/v1/master/suppliers",
                json={"company_name": "Bharat Steel", "gstin": "27AABCU9603R1ZM"},
                headers=_csrf(client),
            )
            assert sup.status_code == 201
            sup_id = sup.json()["id"]
            assert sup.json()["code"].startswith("SUP-")

            # Optimistic concurrency edit check
            sup_upd = client.patch(
                f"/api/v1/master/suppliers/{sup_id}",
                json={"version": sup.json()["version"], "city": "Pune"},
                headers=_csrf(client),
            )
            assert sup_upd.status_code == 200
            stale = client.patch(
                f"/api/v1/master/suppliers/{sup_id}",
                json={"version": 1, "city": "Stale"},
                headers=_csrf(client),
            )
            assert stale.status_code == 409

            cust = client.post(
                "/api/v1/master/customers",
                json={"company_name": "Mecha Corp"},
                headers=_csrf(client),
            )
            assert cust.status_code == 201

            grade = client.post(
                "/api/v1/master/grades",
                json={
                    "material_family": "STAINLESS_STEEL",
                    "grade_name": "SS 304",
                    "specification_standard": "ASTM A240",
                    "density_kg_m3": "7930",
                    "density_source": "Factory reference table",
                },
                headers=_csrf(client),
            )
            assert grade.status_code == 201
            grade_id = grade.json()["id"]
            grade_v = grade.json()["version"]

            wh = client.post(
                "/api/v1/master/warehouses",
                json={"name": "Main Sheet Yard"},
                headers=_csrf(client),
            )
            assert wh.status_code == 201
            wh_id = wh.json()["id"]

            loc1 = client.post(
                "/api/v1/master/locations",
                json={"warehouse_id": wh_id, "name": "Zone A", "location_type": "ZONE"},
                headers=_csrf(client),
            )
            assert loc1.status_code == 201
            loc1_id = loc1.json()["id"]

            loc2 = client.post(
                "/api/v1/master/locations",
                json={
                    "warehouse_id": wh_id,
                    "parent_location_id": loc1_id,
                    "name": "Rack A1",
                    "location_type": "RACK",
                },
                headers=_csrf(client),
            )
            assert loc2.status_code == 201
            loc2_id = loc2.json()["id"]

            # Location cycle rejected
            cyc = client.patch(
                f"/api/v1/master/locations/{loc1_id}",
                json={"version": loc1.json()["version"], "parent_location_id": loc2_id},
                headers=_csrf(client),
            )
            assert cyc.status_code == 422

            # Serialized Goods Receipt (2500x1250x3, 7930 kg/m3, qty 5, INR 220/kg)
            rcpt_payload = {
                "idempotency_key": f"rcpt-{tag}-001",
                "supplier_id": sup_id,
                "purchase_order_ref": "PO-2026-001",
                "invoice_ref": "INV-99",
                "received_date": "2026-12-28",
                "heat_number": f"HT-{tag}",
                "material_grade_id": grade_id,
                "description": "SS 304 2B Sheet",
                "material_category": "SHEET",
                "shape_type": "RECTANGULAR_SHEET",
                "tracking_mode": "SERIALIZED",
                "quantity": "5",
                "unit": "pcs",
                "length_mm": "2500",
                "width_mm": "1250",
                "thickness_mm": "3",
                "warehouse_id": wh_id,
                "storage_location_id": loc2_id,
                "pricing_mode": "PER_KG",
                "unit_price": "220",
                "currency": "INR",
                "certificate_ref": "MTC-304-1",
            }
            rcpt = client.post(
                "/api/v1/inventory/receipts", json=rcpt_payload, headers=_csrf(client)
            )
            assert rcpt.status_code == 201
            rdata = rcpt.json()
            assert rdata["item_count"] == 5
            assert len(rdata["material_codes"]) == 5
            assert len(set(rdata["material_codes"])) == 5
            assert rdata["total_estimated_weight_kg"] == "371.71875"
            assert rdata["total_cost_inr"] == "81778.13"
            assert rdata["quality_disposition"] == "PENDING"
            assert rdata["replayed"] is False

            # Idempotent replay returns same batch without creating duplicates
            replay = client.post(
                "/api/v1/inventory/receipts", json=rcpt_payload, headers=_csrf(client)
            )
            assert replay.status_code == 201
            assert replay.json()["replayed"] is True
            assert replay.json()["batch_id"] == rdata["batch_id"]

            # Conflicting payload with same idempotency key rejected (409)
            bad_replay = dict(rcpt_payload)
            bad_replay["quantity"] = "6"
            conf = client.post(
                "/api/v1/inventory/receipts", json=bad_replay, headers=_csrf(client)
            )
            assert conf.status_code == 409

            # Verify 5 stock ledger rows created & items are NOT usable while PENDING
            with sf() as db:
                items = db.scalars(
                    select(MaterialItem).where(
                        MaterialItem.batch_id == uuid.UUID(rdata["batch_id"])
                    )
                ).all()
                assert len(items) == 5
                assert all(i.density_snapshot_kg_m3 == Decimal("7930.000") for i in items)
                led_count = db.scalar(
                    select(func.count(StockLedgerEntry.id)).where(
                        StockLedgerEntry.operation_id == uuid.UUID(rdata["batch_id"])
                    )
                )
                assert led_count == 5

            usable = client.get("/api/v1/inventory/items?usable_only=true").json()["items"]
            assert usable == []

            # Updating grade density later MUST NOT alter historical item density snapshot!
            assert (
                client.patch(
                    f"/api/v1/master/grades/{grade_id}",
                    json={"version": grade_v, "density_kg_m3": "8000"},
                    headers=_csrf(client),
                ).status_code
                == 200
            )
            first_item = client.get(
                f"/api/v1/inventory/items/{rdata['material_ids'][0]}"
            ).json()
            assert Decimal(first_item["density_snapshot_kg_m3"]) == Decimal("7930")

            # LOT_QUANTITY receipt works cleanly
            lot_payload = {
                **rcpt_payload,
                "idempotency_key": f"rcpt-{tag}-lot",
                "tracking_mode": "LOT_QUANTITY",
                "shape_type": "IRREGULAR_SHEET",
                "quantity": "125.5",
                "unit": "kg",
                "pricing_mode": "PER_BATCH",
                "unit_price": "25000",
                "declared_area_mm2": None,
            }
            lot_res = client.post(
                "/api/v1/inventory/receipts", json=lot_payload, headers=_csrf(client)
            )
            assert lot_res.status_code == 201
            assert lot_res.json()["item_count"] == 1
            assert lot_res.json()["total_cost_inr"] == "25000.00"

            # Invite VIEWER -> verify confidential financial fields are redacted!
            v_email = f"v-{tag}@factory.in"
            inv = client.post(
                "/api/v1/employees/invitations",
                json={"email": v_email, "full_name": "Viewer", "role_codes": ["VIEWER"]},
                headers=_csrf(client),
            )
            assert inv.status_code == 201
            # Test invitation listing & revoke on a second dummy invite
            inv2 = client.post(
                "/api/v1/employees/invitations",
                json={
                    "email": f"rev-{tag}@factory.in",
                    "full_name": "Revoked",
                    "role_codes": ["VIEWER"],
                },
                headers=_csrf(client),
            )
            inv_list = client.get("/api/v1/employees/invitations").json()
            assert any(x["id"] == inv2.json()["invitation_id"] for x in inv_list)
            rev = client.post(
                f"/api/v1/employees/invitations/{inv2.json()['invitation_id']}/revoke",
                headers=_csrf(client),
            )
            assert rev.status_code == 200
            assert rev.json()["status"] == "REVOKED"

            assert (
                client.post(
                    "/api/v1/auth/accept-invitation",
                    json={"token": inv.json()["activation_token"], "password": "ViewerPassword!1"},
                ).status_code
                == 200
            )
            with TestClient(app) as vclient:
                assert (
                    vclient.post(
                        "/api/v1/auth/login",
                        json={"email": v_email, "password": "ViewerPassword!1"},
                    ).status_code
                    == 200
                )
                v_batch = vclient.get(f"/api/v1/inventory/batches/{rdata['batch_id']}").json()
                assert v_batch["purchase_cost"] is None
                assert v_batch["unit_price"] is None
                assert v_batch["supplier_name"] is None
                assert v_batch["purchase_order_ref"] is None
                assert v_batch["items"][0]["unit_cost"] is None
                assert v_batch["items"][0]["total_cost"] is None
                # Viewer cannot receive material or manage suppliers
                assert (
                    vclient.post(
                        "/api/v1/inventory/receipts", json=rcpt_payload, headers=_csrf(vclient)
                    ).status_code
                    == 403
                )
                # Viewer can still read operational batch items
                assert len(v_batch["items"]) == 5

            # Rollback verification: invalid location leaves zero new batches
            with sf() as db:
                before_batches = db.scalar(select(func.count(MaterialBatch.id)))
            bad_rcpt = dict(rcpt_payload)
            bad_rcpt["idempotency_key"] = f"rcpt-{tag}-bad"
            bad_rcpt["storage_location_id"] = str(uuid.uuid4())
            assert (
                client.post(
                    "/api/v1/inventory/receipts", json=bad_rcpt, headers=_csrf(client)
                ).status_code
                == 400
            )
            with sf() as db:
                after_batches = db.scalar(select(func.count(MaterialBatch.id)))
            assert before_batches == after_batches

            # Verify CLI password recovery revokes sessions
            with sf() as db:
                _, revoked = reset_user_password(
                    db, email=v_email, new_password="RecoveredPassword!9"
                )
                assert revoked >= 1
    finally:
        engine.dispose()
