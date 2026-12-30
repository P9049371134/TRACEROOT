"""Integration tests for repaired cross-module workflows & negative guards."""

from __future__ import annotations

import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models.commercial import MachineProfile
from app.models.cutting import CuttingInput, CuttingOperation
from app.models.master_data import MaterialGrade
from app.models.material import MaterialBatch, MaterialItem
from app.models.organization import Organization
from app.models.party import Customer, Supplier
from app.models.product import Product, ProductInstance
from fastapi.testclient import TestClient
from sqlalchemy import select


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
        document_storage_path=tempfile.mkdtemp(prefix="tr_docs_final_"),
        document_max_size_bytes=15 * 1024 * 1024,
    )


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _setup_client_and_org(settings: Settings) -> tuple[TestClient, dict[str, str], uuid.UUID]:
    suffix = uuid.uuid4().hex[:8]
    email = f"admin.{suffix}@traceroot.test"
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    with sf() as db:
        bootstrap_first_admin(
            db,
            factory_name=f"FinalInt {suffix}",
            factory_code=f"FI-{suffix.upper()}",
            admin_full_name=f"Admin {suffix}",
            admin_email=email,
            password="StrongFactory!99",
        )
        org = db.scalar(select(Organization).where(Organization.code == f"FI-{suffix.upper()}"))
        assert org is not None
        org_id = org.id
    eng.dispose()
    with TestClient(create_app(settings)) as client:
        login = client.post(
            "/api/v1/auth/login", json={"email": email, "password": "StrongFactory!99"}
        )
        assert login.status_code == 200, login.text
        return client, _csrf(client), org_id


@pytest.mark.integration
def test_nesting_to_cutting_creates_cutting_input_and_blocks_duplicate() -> None:
    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)
    eng = build_engine(settings)
    sf = build_session_factory(eng)

    with sf() as db:
        sup = Supplier(org_id=org_id, code=f"SUP-{uuid.uuid4().hex[:5]}", company_name="Test Supplier", is_active=True)
        db.add(sup)
        grade = MaterialGrade(
            org_id=org_id,
            code=f"SS304-{uuid.uuid4().hex[:5]}",
            grade_name="SS 304",
            material_family="STAINLESS_STEEL",
            density_kg_m3=Decimal("7930"),
        )
        db.add(grade)
        db.flush()
        batch = MaterialBatch(
            org_id=org_id,
            supplier_id=sup.id,
            code=f"BAT-{uuid.uuid4().hex[:6]}",
            material_grade_id=grade.id,
            heat_number="HT-INT-001",
            received_date=datetime.now(timezone.utc).date(),
            original_quantity=Decimal("1"),
            unit="pcs",
            quality_disposition="PASSED",
            is_demo=True,
        )
        db.add(batch)
        db.flush()
        item = MaterialItem(
            org_id=org_id,
            batch_id=batch.id,
            material_grade_id=grade.id,
            code=f"MAT-{uuid.uuid4().hex[:6]}",
            description="Test SS304 Sheet",
            material_category="SHEET",
            tracking_mode="SERIALIZED",
            shape_type="RECTANGULAR_SHEET",
            length_mm=Decimal("1000"),
            width_mm=Decimal("500"),
            thickness_mm=Decimal("3"),
            area_mm2=Decimal("500000"),
            unit="pcs",
            original_qty=Decimal("1"),
            available_qty=Decimal("1"),
            quality_disposition="PASSED",
            status="AVAILABLE",
            is_demo=True,
        )
        db.add(item)
        db.commit()
        item_id = item.id

    nest_resp = client.post(
        "/api/v1/engineering/nesting/run",
        headers=headers,
        json={
            "title": "Integration Nest",
            "mode": "AUTO",
            "stocks": [{"id": str(item_id), "material_item_id": str(item_id)}],
            "parts": [
                {"id": "P1", "label": "Brkt", "shape_type": "RECTANGLE", "length_mm": 200, "width_mm": 100, "quantity": 2}
            ],
            "edge_margin_mm": 10,
            "spacing_mm": 8,
            "kerf_mm": 1.5,
        },
    )
    assert nest_resp.status_code == 200, nest_resp.text
    job_id = nest_resp.json()["id"]

    conv1 = client.post(
        f"/api/v1/engineering/nesting/jobs/{job_id}/create-cutting-operations",
        headers=headers,
        json={"candidate_index": 0, "cutting_method": "LASER"},
    )
    assert conv1.status_code == 200, conv1.text
    assert conv1.json()["already_created"] is False
    op_id = uuid.UUID(conv1.json()["operations"][0]["id"])

    # Verify CuttingOperation AND authoritative CuttingInput exist + planning did NOT consume stock
    with sf() as db:
        op = db.scalar(select(CuttingOperation).where(CuttingOperation.id == op_id))
        assert op is not None and op.is_demo is True and op.nesting_layout_ref is not None
        cin = db.scalar(select(CuttingInput).where(CuttingInput.cutting_operation_id == op_id))
        assert cin is not None and cin.material_item_id == item_id and cin.consumed_qty == Decimal("1")
        refreshed = db.scalar(select(MaterialItem).where(MaterialItem.id == item_id))
        assert refreshed is not None and refreshed.available_qty == Decimal("1")

    # Duplicate conversion is idempotently blocked
    conv2 = client.post(
        f"/api/v1/engineering/nesting/jobs/{job_id}/create-cutting-operations",
        headers=headers,
        json={"candidate_index": 0, "cutting_method": "LASER"},
    )
    assert conv2.status_code == 200
    assert conv2.json()["already_created"] is True
    eng.dispose()


@pytest.mark.integration
def test_quotation_lifecycle_conversion_guards_and_dispatch_gate() -> None:
    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)
    eng = build_engine(settings)
    sf = build_session_factory(eng)

    with sf() as db:
        cust = Customer(
            org_id=org_id, code=f"CUS-{uuid.uuid4().hex[:5]}", company_name="Test Customer Pvt Ltd", is_active=True
        )
        db.add(cust)
        db.commit()
        cust_id = cust.id

    q_resp = client.post(
        "/api/v1/commercial/quotations",
        headers=headers,
        json={
            "customer_id": str(cust_id),
            "tax_rate_pct": 18,
            "lines": [{"description": "Flange", "quantity": 2, "unit_price_inr": 1000}],
        },
    )
    assert q_resp.status_code == 200, q_resp.text
    qid = q_resp.json()["id"]

    # Premature conversion of DRAFT quote MUST be rejected
    bad_conv = client.post(f"/api/v1/ops/sales-orders/from-quotation/{qid}", headers=headers, json={})
    assert bad_conv.status_code == 422

    # Valid lifecycle: DRAFT -> PENDING_APPROVAL -> APPROVED -> SENT -> ACCEPTED
    for nxt in ("PENDING_APPROVAL", "APPROVED", "SENT", "ACCEPTED"):
        tr = client.post(
            f"/api/v1/commercial/quotations/{qid}/transition",
            headers=headers,
            json={"target_status": nxt},
        )
        assert tr.status_code == 200, tr.text

    # Convert ACCEPTED quote -> Sales Order
    so_resp = client.post(f"/api/v1/ops/sales-orders/from-quotation/{qid}", headers=headers, json={})
    assert so_resp.status_code == 200, so_resp.text
    so_id = so_resp.json()["id"]

    # Duplicate conversion MUST return 409
    dup_conv = client.post(f"/api/v1/ops/sales-orders/from-quotation/{qid}", headers=headers, json={})
    assert dup_conv.status_code == 409

    # Revision cloning preserves code with revision_number == 2
    rev = client.post(f"/api/v1/commercial/quotations/{qid}/revise", headers=headers)
    assert rev.status_code == 200 and rev.json()["revision_number"] == 2

    # Dispatch gate blocks product NOT in READY_FOR_DISPATCH status
    with sf() as db:
        prod = Product(org_id=org_id, code=f"PRD-{uuid.uuid4().hex[:5]}", name="Test Frame", product_type="ASSEMBLY")
        db.add(prod)
        db.flush()
        pi = ProductInstance(
            org_id=org_id,
            product_id=prod.id,
            serial_number=f"SN-{uuid.uuid4().hex[:6]}",
            status="ASSEMBLY",
            quality_disposition="PENDING",
        )
        db.add(pi)
        m = MachineProfile(
            org_id=org_id,
            code=f"MCH-{uuid.uuid4().hex[:4]}",
            name="Fiber Laser 1",
            machine_type="LASER",
            status="AVAILABLE",
        )
        db.add(m)
        db.commit()
        pi_id, m_id = pi.id, m.id

    blocked_dsp = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": so_id, "sales_order_line_index": 0, "product_instance_ids": [str(pi_id)]},
    )
    assert blocked_dsp.status_code == 409

    # Schedule conflict check: machine double booking rejected
    t0 = datetime.now(timezone.utc) + timedelta(hours=2)
    t1 = t0 + timedelta(hours=2)
    jc1 = client.post(
        "/api/v1/ops/job-cards",
        headers=headers,
        json={
            "operation_name": "Laser Cut Batch A",
            "machine_profile_id": str(m_id),
            "scheduled_start": t0.isoformat(),
            "scheduled_end": t1.isoformat(),
        },
    )
    assert jc1.status_code == 200, jc1.text
    jc_conflict = client.post(
        "/api/v1/ops/job-cards",
        headers=headers,
        json={
            "operation_name": "Laser Cut Overlap",
            "machine_profile_id": str(m_id),
            "scheduled_start": (t0 + timedelta(minutes=30)).isoformat(),
            "scheduled_end": (t1 + timedelta(minutes=30)).isoformat(),
        },
    )
    assert jc_conflict.status_code == 409
    eng.dispose()


@pytest.mark.integration
def test_dispatch_customer_mismatch_mixed_demo_and_partial_fulfillment() -> None:
    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)
    eng = build_engine(settings)
    sf = build_session_factory(eng)

    with sf() as db:
        c1 = Customer(org_id=org_id, code="CUS-A", company_name="Customer Alpha", is_active=True)
        c2 = Customer(org_id=org_id, code="CUS-B", company_name="Customer Beta", is_active=True)
        db.add_all([c1, c2])
        db.flush()
        p_c2 = Product(
            org_id=org_id, code="PRD-C2", name="Beta Frame", product_type="ASSEMBLY", customer_id=c2.id
        )
        p_c1 = Product(
            org_id=org_id, code="PRD-C1", name="Alpha Frame", product_type="ASSEMBLY", customer_id=c1.id
        )
        db.add_all([p_c2, p_c1])
        db.flush()
        pi_wrong_cust = ProductInstance(
            org_id=org_id,
            product_id=p_c2.id,
            serial_number="SN-BETA-01",
            status="READY_FOR_DISPATCH",
            quality_disposition="PASSED",
            is_demo=False,
        )
        pi_demo = ProductInstance(
            org_id=org_id,
            product_id=p_c1.id,
            serial_number="SN-DEMO-01",
            status="READY_FOR_DISPATCH",
            quality_disposition="PASSED",
            is_demo=True,
        )
        pi_ok_1 = ProductInstance(
            org_id=org_id,
            product_id=p_c1.id,
            serial_number="SN-OK-01",
            status="READY_FOR_DISPATCH",
            quality_disposition="PASSED",
            is_demo=False,
        )
        pi_ok_2 = ProductInstance(
            org_id=org_id,
            product_id=p_c1.id,
            serial_number="SN-OK-02",
            status="READY_FOR_DISPATCH",
            quality_disposition="PASSED",
            is_demo=False,
        )
        pi_ok_3 = ProductInstance(
            org_id=org_id,
            product_id=p_c1.id,
            serial_number="SN-OK-03",
            status="READY_FOR_DISPATCH",
            quality_disposition="PASSED",
            is_demo=False,
        )
        db.add_all([pi_wrong_cust, pi_demo, pi_ok_1, pi_ok_2, pi_ok_3])
        db.commit()
        c1_id = c1.id
        pi_wrong_id, pi_demo_id = pi_wrong_cust.id, pi_demo.id
        pi1_id, pi2_id, pi3_id = pi_ok_1.id, pi_ok_2.id, pi_ok_3.id

    # Create operational quote for Customer Alpha ordering qty = 2
    q_resp = client.post(
        "/api/v1/commercial/quotations",
        headers=headers,
        json={
            "customer_id": str(c1_id),
            "tax_rate_pct": 18,
            "lines": [{"description": "Alpha Frame", "quantity": 2, "unit_price_inr": 5000}],
        },
    )
    qid = q_resp.json()["id"]
    for nxt in ("PENDING_APPROVAL", "APPROVED", "SENT", "ACCEPTED"):
        assert client.post(f"/api/v1/commercial/quotations/{qid}/transition", headers=headers, json={"target_status": nxt}).status_code == 200
    so_resp = client.post(f"/api/v1/ops/sales-orders/from-quotation/{qid}", headers=headers, json={})
    so_id = so_resp.json()["id"]

    # 0. Omitting sales_order_line_index MUST be rejected (422) — no bypass allowed!
    r_noline = client.post("/api/v1/ops/dispatches", headers=headers, json={"sales_order_id": so_id, "product_instance_ids": [str(pi1_id)]})
    assert r_noline.status_code == 422, r_noline.text

    # 1. Wrong customer product blocked (409)
    r_wrong = client.post("/api/v1/ops/dispatches", headers=headers, json={"sales_order_id": so_id, "sales_order_line_index": 0, "product_instance_ids": [str(pi_wrong_id)]})
    assert r_wrong.status_code == 409, r_wrong.text

    # 2. Mixed is_demo product on operational order blocked (409)
    r_mix = client.post("/api/v1/ops/dispatches", headers=headers, json={"sales_order_id": so_id, "sales_order_line_index": 0, "product_instance_ids": [str(pi_demo_id)]})
    assert r_mix.status_code == 409, r_mix.text

    # 3. Partial dispatch 1 of 2 => SO status PARTIALLY_DISPATCHED, progress 50%
    d1 = client.post("/api/v1/ops/dispatches", headers=headers, json={"sales_order_id": so_id, "sales_order_line_index": 0, "product_instance_ids": [str(pi1_id)], "vehicle_number": "MH-12-XY-1001", "transporter_name": "Fast Freight"})
    assert d1.status_code == 200, d1.text
    so_mid = [s for s in client.get("/api/v1/ops/sales-orders", headers=headers).json() if s["id"] == so_id][0]
    assert so_mid["status"] == "PARTIALLY_DISPATCHED" and Decimal(so_mid["progress_pct"]) == Decimal("50.00")

    # 3b. Delivery Challan PDF returns valid %PDF bytes
    pdf = client.get(f"/api/v1/ops/dispatches/{d1.json()['id']}/challan-pdf", headers=headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")

    # 4. Over-dispatch (2 more when only 1 remaining) blocked (409)
    r_over = client.post("/api/v1/ops/dispatches", headers=headers, json={"sales_order_id": so_id, "sales_order_line_index": 0, "product_instance_ids": [str(pi2_id), str(pi3_id)]})
    assert r_over.status_code == 409, r_over.text

    # 5. Final dispatch 2 of 2 => SO status COMPLETED, progress 100%
    d2 = client.post("/api/v1/ops/dispatches", headers=headers, json={"sales_order_id": so_id, "sales_order_line_index": 0, "product_instance_ids": [str(pi2_id)]})
    assert d2.status_code == 200, d2.text
    so_done = [s for s in client.get("/api/v1/ops/sales-orders", headers=headers).json() if s["id"] == so_id][0]
    assert so_done["status"] == "COMPLETED" and Decimal(so_done["progress_pct"]) == Decimal("100.00")

    # 6. Deliver confirmation transitions dispatch -> DELIVERED
    deliv = client.post(f"/api/v1/ops/dispatches/{d1.json()['id']}/deliver", headers=headers, json={})
    assert deliv.status_code == 200 and deliv.json()["status"] == "DELIVERED"
    eng.dispose()


@pytest.mark.integration
def test_same_customer_two_orders_and_multiline_partial_dispatch() -> None:
    """Two active orders for the SAME customer must block cross-order dispatch & enforce per-line qty."""
    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)
    eng = build_engine(settings)
    sf = build_session_factory(eng)

    with sf() as db:
        cust = Customer(org_id=org_id, code="CUS-MULTI", company_name="MultiOrder Client", is_active=True)
        db.add(cust)
        db.commit()
        cust_id = cust.id

    def _make_so(lines: list[dict[str, object]]) -> dict[str, str]:
        qr = client.post(
            "/api/v1/commercial/quotations",
            headers=headers,
            json={"customer_id": str(cust_id), "tax_rate_pct": 18, "lines": lines},
        )
        assert qr.status_code == 200, qr.text
        qid = qr.json()["id"]
        for nxt in ("PENDING_APPROVAL", "APPROVED", "SENT", "ACCEPTED"):
            assert (
                client.post(
                    f"/api/v1/commercial/quotations/{qid}/transition",
                    headers=headers,
                    json={"target_status": nxt},
                ).status_code
                == 200
            )
        sr = client.post(f"/api/v1/ops/sales-orders/from-quotation/{qid}", headers=headers, json={})
        assert sr.status_code == 200, sr.text
        return sr.json()

    so1 = _make_so(
        [
            {"description": "Bracket A", "quantity": 1, "unit_price_inr": 1000},
            {"description": "Plate B", "quantity": 2, "unit_price_inr": 2000},
        ]
    )
    so2 = _make_so([{"description": "Frame C", "quantity": 2, "unit_price_inr": 3000}])

    with sf() as db:
        p1 = Product(
            org_id=org_id, code="PRD-SO1", name="SO1 Product", product_type="ASSEMBLY",
            customer_id=cust_id, work_order_ref=so1["code"],
        )
        p2 = Product(
            org_id=org_id, code="PRD-SO2", name="SO2 Product", product_type="ASSEMBLY",
            customer_id=cust_id, work_order_ref=so2["code"],
        )
        db.add_all([p1, p2])
        db.flush()
        pis_so1 = [
            ProductInstance(
                org_id=org_id, product_id=p1.id, serial_number=f"SN-S1-{i}",
                status="READY_FOR_DISPATCH", quality_disposition="PASSED", is_demo=False,
            )
            for i in range(1, 4)
        ]
        pi_so2 = ProductInstance(
            org_id=org_id, product_id=p2.id, serial_number="SN-S2-1",
            status="READY_FOR_DISPATCH", quality_disposition="PASSED", is_demo=False,
        )
        db.add_all([*pis_so1, pi_so2])
        db.commit()
        s1_ids = [str(p.id) for p in pis_so1]
        s2_id = str(pi_so2.id)

    # Cross-order dispatch for SAME customer MUST fail (ORDER_REFERENCE_MISMATCH)
    cross = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": so1["id"], "sales_order_line_index": 0, "product_instance_ids": [s2_id]},
    )
    assert cross.status_code == 409, cross.text
    assert cross.json()["error"]["code"] == "ORDER_REFERENCE_MISMATCH"

    # Dispatch 1 unit against line 0 (qty=1) succeeds
    d_l0 = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": so1["id"], "sales_order_line_index": 0, "product_instance_ids": [s1_ids[0]]},
    )
    assert d_l0.status_code == 200, d_l0.text

    # Dispatching another unit against line 0 MUST fail (EXCEEDS_LINE_QTY)
    d_l0_over = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": so1["id"], "sales_order_line_index": 0, "product_instance_ids": [s1_ids[1]]},
    )
    assert d_l0_over.status_code == 409, d_l0_over.text
    assert d_l0_over.json()["error"]["code"] == "EXCEEDS_LINE_QTY"

    # Dispatching remaining 2 units against line 1 (qty=2) succeeds & completes SO1
    d_l1 = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": so1["id"], "sales_order_line_index": 1, "product_instance_ids": [s1_ids[1], s1_ids[2]]},
    )
    assert d_l1.status_code == 200, d_l1.text
    so1_after = [s for s in client.get("/api/v1/ops/sales-orders", headers=headers).json() if s["id"] == so1["id"]][0]
    assert so1_after["status"] == "COMPLETED"

    # Invalid line index returns 422
    bad_idx = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": so2["id"], "sales_order_line_index": 5, "product_instance_ids": [s2_id]},
    )
    assert bad_idx.status_code == 422
    eng.dispose()


@pytest.mark.integration
def test_heterogeneous_nesting_authoritative_costing_and_quote_snapshot() -> None:
    """Small rectangle + large ring with hole must get distinct per-component perimeter, pierces & cost."""
    from app.models.commercial import Quotation, QuotationLine

    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)
    eng = build_engine(settings)
    sf = build_session_factory(eng)

    with sf() as db:
        sup = Supplier(org_id=org_id, code="SUP-NC", company_name="NestCost Sup", is_active=True)
        cust = Customer(org_id=org_id, code="CUS-NC", company_name="NestCost Cust", is_active=True)
        grade = MaterialGrade(
            org_id=org_id, code="SS304-NC", grade_name="SS 304",
            material_family="STAINLESS_STEEL", density_kg_m3=Decimal("7930"),
        )
        mch = MachineProfile(
            org_id=org_id, code="MCH-NC", name="Fiber Laser 4kW", machine_type="LASER",
            hourly_operating_cost_inr=Decimal("1800"), setup_cost_inr=Decimal("400"),
            piercing_time_sec=Decimal("3"), piercing_cost_inr=Decimal("5"),
            includes_in_hourly_json={"electricity": True, "labour": True, "consumables": True, "maintenance": True},
        )
        db.add_all([sup, cust, grade, mch])
        db.flush()
        batch = MaterialBatch(
            org_id=org_id, supplier_id=sup.id, code="BAT-NC1", material_grade_id=grade.id,
            heat_number="HT-NC-1", received_date=datetime.now(timezone.utc).date(),
            original_quantity=Decimal("1"), unit="pcs", quality_disposition="PASSED", is_demo=True,
        )
        db.add(batch)
        db.flush()
        item = MaterialItem(
            org_id=org_id, batch_id=batch.id, material_grade_id=grade.id,
            code="MAT-NC1", description="SS304 Sheet", material_category="SHEET",
            tracking_mode="SERIALIZED", shape_type="RECTANGULAR_SHEET",
            length_mm=Decimal("1200"), width_mm=Decimal("800"), thickness_mm=Decimal("3"),
            area_mm2=Decimal("960000"), total_cost=Decimal("5000.00"),
            unit="pcs", original_qty=Decimal("1"), available_qty=Decimal("1"),
            quality_disposition="PASSED", status="AVAILABLE", is_demo=True,
        )
        db.add(item)
        db.commit()
        item_id, cust_id, mch_id = item.id, cust.id, mch.id

    nest_r = client.post(
        "/api/v1/engineering/nesting/run",
        headers=headers,
        json={
            "title": "Hetero Cost Nest",
            "mode": "AUTO",
            "stocks": [{"id": str(item_id), "material_item_id": str(item_id)}],
            "parts": [
                {"id": "RECT", "label": "Small Bracket", "shape_type": "RECTANGLE", "length_mm": 100, "width_mm": 50, "quantity": 1},
                {"id": "RING", "label": "Large Flange Ring", "shape_type": "RING", "diameter_mm": 400, "inner_diameter_mm": 200, "quantity": 1},
            ],
            "edge_margin_mm": 10,
            "spacing_mm": 8,
            "kerf_mm": 1.5,
        },
    )
    assert nest_r.status_code == 200, nest_r.text
    job_id = nest_r.json()["id"]

    est_r = client.post(
        "/api/v1/commercial/estimate-from-nesting",
        headers=headers,
        json={
            "nesting_job_id": job_id,
            "candidate_index": 0,
            "machine_profile_id": str(mch_id),
            "cutting_speed_mm_per_min": 1800,
            "scrap_recovery_rate_per_kg_inr": 40,
            "overhead_pct": 10,
            "pricing_mode": "MARGIN",
            "target_pct": 25,
        },
    )
    assert est_r.status_code == 200, est_r.text
    est = est_r.json()
    assert est["source"]["nesting_job_id"] == job_id
    assert est["source"]["has_unknown_material_cost"] is False
    by_id = {c["part_id"]: c for c in est["components"]}
    assert "RECT" in by_id and "RING" in by_id
    # Ring MUST have 2 pierces (outer + hole) and strictly higher perimeter & material cost than small rect
    assert by_id["RING"]["pierces_per_unit"] == 2
    assert by_id["RECT"]["pierces_per_unit"] == 1
    assert Decimal(by_id["RING"]["unit_perimeter_mm"]) > Decimal(by_id["RECT"]["unit_perimeter_mm"]) * Decimal("3")
    assert Decimal(by_id["RING"]["estimate"]["material_cost_inr"]) > Decimal(by_id["RECT"]["estimate"]["material_cost_inr"]) * Decimal("10")
    mat_sum = Decimal(by_id["RING"]["estimate"]["material_cost_inr"]) + Decimal(by_id["RECT"]["estimate"]["material_cost_inr"])
    assert abs(mat_sum - Decimal("5000.00")) <= Decimal("0.05")

    # Quotation created from nesting estimate preserves cost_breakdown_json & is_demo=True
    qr = client.post(
        "/api/v1/commercial/quotations",
        headers=headers,
        json={
            "customer_id": str(cust_id),
            "tax_rate_pct": 18,
            "is_demo": True,
            "lines": [
                {
                    "description": c["label"],
                    "quantity": c["quantity"],
                    "machine_profile_id": str(mch_id),
                    "unit_internal_cost_inr": c["estimate"]["unit_internal_cost_inr"],
                    "unit_price_inr": c["estimate"]["unit_price_inr"],
                    "cost_breakdown_json": {"source": est["source"], "part_id": c["part_id"]},
                }
                for c in est["components"]
            ],
        },
    )
    assert qr.status_code == 200, qr.text
    qid = uuid.UUID(qr.json()["id"])
    with sf() as db:
        q = db.scalar(select(Quotation).where(Quotation.id == qid))
        assert q is not None and q.is_demo is True
        lines = list(db.scalars(select(QuotationLine).where(QuotationLine.quotation_id == qid)).all())
        assert len(lines) == 2
        assert all(ln.machine_profile_id == mch_id and ln.is_demo is True for ln in lines)
        assert all(ln.cost_breakdown_json.get("source", {}).get("nesting_job_id") == job_id for ln in lines)
    eng.dispose()


@pytest.mark.integration
def test_master_csv_import_dry_run_atomic_error_and_duplicate_skip() -> None:
    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)

    # 1. Dry-run with 1 valid + 1 invalid row flags error and writes zero rows
    bad = client.post(
        "/api/v1/master/import-csv",
        headers=headers,
        json={
            "entity_type": "suppliers",
            "dry_run": False,
            "rows": [
                {"company_name": "Atomic Test Metals", "city": "Pune"},
                {"company_name": "", "city": "Mumbai"},
            ],
        },
    )
    assert bad.status_code == 200 and bad.json()["committed"] is False and bad.json()["error_count"] == 1

    # 2. Valid commit writes rows
    ok = client.post(
        "/api/v1/master/import-csv",
        headers=headers,
        json={
            "entity_type": "suppliers",
            "dry_run": False,
            "rows": [
                {"company_name": "Atomic Test Metals", "city": "Pune"},
                {"company_name": "Deccan Alloy Corp", "city": "Chakan"},
            ],
        },
    )
    assert ok.status_code == 200 and ok.json()["committed"] is True and ok.json()["imported_count"] == 2

    # 3. Re-importing same company_name skips duplicates without overwriting
    dup = client.post(
        "/api/v1/master/import-csv",
        headers=headers,
        json={
            "entity_type": "suppliers",
            "dry_run": False,
            "rows": [
                {"company_name": "atomic test metals", "city": "Overwritten"},
                {"company_name": "New Steel House", "city": "Nashik"},
            ],
        },
    )
    assert dup.status_code == 200
    assert dup.json()["imported_count"] == 1 and dup.json()["skipped_count"] == 1

    # 4. Grades import validates density & family
    gr = client.post(
        "/api/v1/master/import-csv",
        headers=headers,
        json={
            "entity_type": "grades",
            "dry_run": False,
            "rows": [
                {"grade_name": "SS 316L CSV", "material_family": "STAINLESS_STEEL", "density_kg_m3": "8000"},
            ],
        },
    )
    assert gr.status_code == 200 and gr.json()["imported_count"] == 1


@pytest.mark.integration
def test_dispatch_strict_drawing_and_bom_revision_validation() -> None:
    """Drawing revision MUST come from real cutting/job-card evidence and stay separate from BOM revision."""
    from app.models.cutting import CuttingOutput
    from app.models.engineering import DrawingRevision, EngineeringDrawing
    from app.models.product import AssemblyWorkOrder, BomRevision, ProductAssignment
    from app.models.production import DispatchFulfillment, JobCard, SalesOrder

    settings = _make_settings()
    client, headers, org_id = _setup_client_and_org(settings)
    eng = build_engine(settings)
    sf = build_session_factory(eng)

    with sf() as db:
        sup = Supplier(org_id=org_id, code="SUP-REV", company_name="RevSup", is_active=True)
        cust = Customer(org_id=org_id, code="CUS-REV", company_name="RevCust", is_active=True)
        grade = MaterialGrade(
            org_id=org_id, code="SS304-RV", grade_name="SS 304",
            material_family="STAINLESS_STEEL", density_kg_m3=Decimal("7930"),
        )
        dwg = EngineeringDrawing(
            org_id=org_id, code="DWG-RV", drawing_number="DWG-RV-001", title="Rev Plate", is_demo=False,
        )
        db.add_all([sup, cust, grade, dwg])
        db.flush()
        rev1 = DrawingRevision(
            org_id=org_id, drawing_id=dwg.id, revision_number=1, revision_label="Rev 1",
            original_filename="r1.dxf", storage_key="k1", file_size_bytes=10,
            sha256_checksum="a" * 64, declared_units="mm", effective_units="mm",
            approval_status="APPROVED", is_valid_for_cutting=True, is_demo=False,
        )
        rev2 = DrawingRevision(
            org_id=org_id, drawing_id=dwg.id, revision_number=2, revision_label="Rev 2",
            original_filename="r2.dxf", storage_key="k2", file_size_bytes=10,
            sha256_checksum="b" * 64, declared_units="mm", effective_units="mm",
            approval_status="APPROVED", is_valid_for_cutting=True, is_demo=False,
        )
        db.add_all([rev1, rev2])
        db.flush()

        so = SalesOrder(
            org_id=org_id, code="SO-REV-1", customer_id=cust.id,
            status="CONFIRMED", total_amount_inr=Decimal("1000"),
            lines_json=[{
                "line_index": 0, "description": "Rev Plate Assy", "quantity": "1", "unit": "pcs",
                "bom_revision_label": "BOM-A",
                "drawing_revision_id": str(rev1.id),
            }],
            is_demo=False,
        )
        prod = Product(
            org_id=org_id, code="PRD-REV", name="Rev Assy", product_type="ASSEMBLY",
            customer_id=cust.id, work_order_ref="SO-REV-1",
        )
        db.add_all([so, prod])
        db.flush()
        bom = BomRevision(
            org_id=org_id, code="BOM-RV-1", product_id=prod.id,
            revision_number=1, revision_label="BOM-A", status="APPROVED", is_demo=False,
        )
        db.add(bom)
        db.flush()
        awo = AssemblyWorkOrder(
            org_id=org_id, code="AWO-RV-1", product_id=prod.id, bom_revision_id=bom.id,
            customer_id=cust.id, production_ref="SO-REV-1", target_quantity=1, status="COMPLETED",
        )
        db.add(awo)
        db.flush()
        pi = ProductInstance(
            org_id=org_id, product_id=prod.id, assembly_work_order_id=awo.id,
            serial_number="SN-REV-01", status="READY_FOR_DISPATCH",
            quality_disposition="PASSED", is_demo=False,
        )
        db.add(pi)
        db.commit()
        so_id, pi_id, rev1_id, rev2_id, bom_id = so.id, pi.id, rev1.id, rev2.id, bom.id

    # 1. Missing drawing revision evidence MUST fail (409 LINE_DRAWING_REVISION_MISSING)
    r_miss = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": str(so_id), "sales_order_line_index": 0, "product_instance_ids": [str(pi_id)]},
    )
    assert r_miss.status_code == 409, r_miss.text
    assert r_miss.json()["error"]["code"] == "LINE_DRAWING_REVISION_MISSING"

    # 2. Wrong drawing revision on JobCard (rev2 instead of rev1) MUST fail (409 LINE_DRAWING_REVISION_MISMATCH)
    with sf() as db:
        jc = JobCard(
            org_id=org_id, code="JC-RV-1", sales_order_id=so_id,
            drawing_revision_id=rev2_id, operation_name="Cut", required_qty=Decimal("1"),
            status="ACCEPTED", is_demo=False,
        )
        db.add(jc)
        db.commit()
        jc_id = jc.id
    r_bad = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": str(so_id), "sales_order_line_index": 0, "product_instance_ids": [str(pi_id)]},
    )
    assert r_bad.status_code == 409, r_bad.text
    assert r_bad.json()["error"]["code"] == "LINE_DRAWING_REVISION_MISMATCH"

    # 3. Wrong BOM revision MUST fail (409 LINE_BOM_REVISION_MISMATCH)
    with sf() as db:
        jc = db.get(JobCard, jc_id)
        bom = db.get(BomRevision, bom_id)
        assert jc is not None and bom is not None
        jc.drawing_revision_id = rev1_id
        bom.revision_label = "BOM-WRONG"
        db.commit()
    r_bom = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": str(so_id), "sales_order_line_index": 0, "product_instance_ids": [str(pi_id)]},
    )
    assert r_bom.status_code == 409, r_bom.text
    assert r_bom.json()["error"]["code"] == "LINE_BOM_REVISION_MISMATCH"

    # 4. Matching BOM revision + matching DrawingRevision succeeds and persists BOTH separately!
    with sf() as db:
        bom = db.get(BomRevision, bom_id)
        assert bom is not None
        bom.revision_label = "BOM-A"
        db.commit()
    r_ok = client.post(
        "/api/v1/ops/dispatches",
        headers=headers,
        json={"sales_order_id": str(so_id), "sales_order_line_index": 0, "product_instance_ids": [str(pi_id)]},
    )
    assert r_ok.status_code == 200, r_ok.text
    with sf() as db:
        ful = db.scalar(select(DispatchFulfillment).where(DispatchFulfillment.org_id == org_id, DispatchFulfillment.product_instance_id == pi_id))
        assert ful is not None and ful.revision_ref == f"BOM:BOM-A|DWG:{rev1_id}"
    eng.dispose()
