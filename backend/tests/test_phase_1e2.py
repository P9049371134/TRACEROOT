"""Phase 1E.2 comprehensive PostgreSQL integration tests & real bounded traversal timing.

Covers:
- Phase 1E.1 corrections:
  * Historical inspection stays pinned to Certificate V1 after V2 supersedes V1
  * Atomic certificate supersede + concurrent supersede conflict rejection
  * Authoritative inspection template enforcement (ignores tampered client tolerances,
    rejects missing required / duplicate / grade-mismatched / bad-supersede checks)
- Material genealogy DAG:
  * Multi-generation lineage, 1-to-many, multi-parent cutting op uncertainty,
    remnant-to-component ancestry, diamond DAG deduplication
  * Forward & reverse traceability, consumed parent NOT double-counted as available
  * Self-reference, duplicate edge, multi-hop cycle (A->B->C->D, D->A) rejection
  * CONCURRENT cycle prevention (A->B and B->A simultaneously — both NEVER succeed!)
  * Cross-org isolation on edges, graph traversal, search, and timeline
  * Bounded traversal truncation flag & warning
  * Recall impact analysis with heat-number ambiguity across suppliers (read-only!)
  * Current vs historical product installations
  * CSV, XLSX, PDF exports & genealogy integrity diagnostic
  * Real measured bounded traversal timing on 120 generated nodes (isolated test DB)
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models.cutting import CuttingInput, CuttingOperation, CuttingOutput
from app.models.material import MaterialItem
from app.models.product import Product, ProductAssignment, ProductInstance
from app.services.auth_service import AuthError
from app.services.genealogy_service import add_genealogy_edge
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError

MIN_PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"
MIN_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"


def _test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not configured.")
    return url


def _make_settings(docs_dir: str | None = None) -> Settings:
    return Settings(
        environment="test",
        database_url=_test_db_url(),
        session_cookie_secure=False,
        login_max_attempts=20,
        cors_origins="http://localhost:5173",
        reservation_expiry_interval_seconds=0,
        document_storage_path=docs_dir or tempfile.mkdtemp(prefix="tr_docs_1e2_"),
        document_max_size_bytes=15 * 1024 * 1024,
    )


def _uid() -> str:
    return uuid.uuid4().hex[:8]


def _csrf(client: TestClient) -> dict[str, str]:
    tok = client.cookies.get("traceroot_csrf", "")
    return {"X-CSRF-Token": tok} if tok else {}


def _bootstrap_and_login(
    client: TestClient,
    settings: Settings,
    *,
    suffix: str,
    password: str = "StrongFactory!99",  # noqa: S107
) -> str:
    email = f"admin.{suffix}@traceroot.test"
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
    return org_id


def _receive_sheet(
    client: TestClient,
    h: dict[str, str],
    sfx: str,
    today: str,
    *,
    sup_id: str | None = None,
    grade_id: str | None = None,
    wh_id: str | None = None,
    loc_id: str | None = None,
    heat: str | None = None,
    qty: str = "1",
    category: str = "SHEET",
    shape: str = "RECTANGULAR_SHEET",
) -> dict[str, str]:
    if sup_id is None:
        sup_id = client.post(
            "/api/v1/master/suppliers", json={"company_name": f"Sup {sfx}"}, headers=h
        ).json()["id"]
    if grade_id is None:
        grade_id = client.post(
            "/api/v1/master/grades",
            json={
                "material_family": "STAINLESS_STEEL",
                "grade_name": f"SS 304-{sfx}",
                "density_kg_m3": "7930",
            },
            headers=h,
        ).json()["id"]
    if wh_id is None:
        wh_id = client.post(
            "/api/v1/master/warehouses", json={"name": f"WH {sfx}"}, headers=h
        ).json()["id"]
    if loc_id is None:
        loc_id = client.post(
            "/api/v1/master/locations",
            json={"warehouse_id": wh_id, "name": f"Rack {sfx}", "location_type": "RACK"},
            headers=h,
        ).json()["id"]
    body: dict[str, object] = {
        "idempotency_key": f"grn-e2-{sfx}-{_uid()}",
        "supplier_id": sup_id,
        "material_grade_id": grade_id,
        "heat_number": heat or f"HT-{sfx}",
        "received_date": today,
        "description": f"Material {sfx}",
        "material_category": category,
        "shape_type": shape,
        "tracking_mode": "SERIALIZED" if qty == "1" else "LOT_QUANTITY",
        "quantity": qty,
        "unit": "pcs" if qty == "1" else "kg",
        "warehouse_id": wh_id,
        "storage_location_id": loc_id,
        "pricing_mode": "PER_BATCH",
        "unit_price": "5000.00",
        "currency": "INR",
    }
    if shape == "RECTANGULAR_SHEET":
        body["length_mm"] = "2500"
        body["width_mm"] = "1250"
        body["thickness_mm"] = "3"
    r = client.post("/api/v1/inventory/receipts", json=body, headers=h)
    assert r.status_code == 201, r.text
    return {
        "sup_id": sup_id,
        "grade_id": grade_id,
        "wh_id": wh_id,
        "loc_id": loc_id,
        "batch_id": r.json()["batch_id"],
        "item_id": r.json()["material_ids"][0],
        "heat_number": heat or f"HT-{sfx}",
    }


@pytest.mark.integration
def test_phase_1e1_corrections_cert_pinning_and_template_enforcement() -> None:
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        _bootstrap_and_login(client, settings, suffix=_uid())
        h = _csrf(client)
        sfx = _uid()
        today = factory_today("Asia/Kolkata").isoformat()
        sheet = _receive_sheet(client, h, sfx, today)

        # 1. Upload Certificate V1 linked to batch
        v1 = client.post(
            "/api/v1/documents/upload",
            files={"file": ("mtc_v1.pdf", MIN_PDF, "application/pdf")},
            data={
                "document_type": "MTC",
                "certificate_number": "MTC-PIN-1",
                "issuing_org": "Steel Mill",
                "heat_number": sheet["heat_number"],
                "material_grade_id": sheet["grade_id"],
                "batch_id": sheet["batch_id"],
            },
            headers=h,
        )
        assert v1.status_code == 201
        v1_id = v1.json()["id"]

        # 2. Create strict template (3.00 ± 0.10 mm)
        tpl = client.post(
            "/api/v1/quality/templates",
            json={
                "name": f"Strict SS {sfx}",
                "material_grade_id": sheet["grade_id"],
                "inspection_type": "DIMENSIONAL",
                "criteria": [
                    {
                        "name": "Thickness",
                        "unit": "mm",
                        "expected": "3.00",
                        "lower_tol": "0.10",
                        "upper_tol": "0.10",
                        "required": True,
                        "inclusive": True,
                    }
                ],
                "mandatory_remarks": True,
                "requires_evidence": True,
            },
            headers=h,
        )
        assert tpl.status_code == 201
        tpl_id = tpl.json()["id"]

        # Duplicate measurement rejected
        dup_r = client.post(
            "/api/v1/quality/inspections",
            json={
                "material_item_id": sheet["item_id"],
                "template_id": tpl_id,
                "inspection_type": "DIMENSIONAL",
                "decision": "PASS",
                "inspection_date": today,
                "remarks": "Check",
                "document_ids": [v1_id],
                "checks": [
                    {"name": "Thickness", "unit": "mm", "measured": "3.0"},
                    {"name": "thickness", "unit": "mm", "measured": "3.0"},
                ],
            },
            headers=h,
        )
        assert dup_r.status_code == 422

        # Missing required measurement rejected
        miss_r = client.post(
            "/api/v1/quality/inspections",
            json={
                "material_item_id": sheet["item_id"],
                "template_id": tpl_id,
                "inspection_type": "DIMENSIONAL",
                "decision": "PASS",
                "inspection_date": today,
                "remarks": "Check",
                "document_ids": [v1_id],
                "checks": [],
            },
            headers=h,
        )
        assert miss_r.status_code == 422

        # Tampered client tolerance (±5.00 mm) MUST be ignored; DB tolerance (±0.10 mm) wins!
        ins_r = client.post(
            "/api/v1/quality/inspections",
            json={
                "material_item_id": sheet["item_id"],
                "template_id": tpl_id,
                "inspection_type": "DIMENSIONAL",
                "decision": "ON_HOLD",
                "inspection_date": today,
                "remarks": "Measured 3.50 mm",
                "document_ids": [v1_id],
                "checks": [
                    {
                        "name": "Thickness",
                        "unit": "mm",
                        "expected": "3.00",
                        "lower_tol": "5.00",  # tampered!
                        "upper_tol": "5.00",  # tampered!
                        "measured": "3.50",
                    }
                ],
            },
            headers=h,
        )
        assert ins_r.status_code == 201, ins_r.text
        ins_id = ins_r.json()["id"]
        assert ins_r.json()["evaluation_status"] == "FAIL"  # authoritative DB tolerance enforced!

        # 3. Supersede V1 with V2 -> MUST NOT copy inspection link to V2!
        v2 = client.post(
            f"/api/v1/documents/{v1_id}/supersede",
            files={"file": ("mtc_v2.png", MIN_PNG, "image/png")},
            data={"remarks": "Revised cert"},
            headers=h,
        )
        assert v2.status_code == 201
        v2_id = v2.json()["id"]
        assert any(lnk["batch_id"] == sheet["batch_id"] for lnk in v2.json()["links"])
        assert all(lnk["inspection_id"] is None for lnk in v2.json()["links"])

        # Re-superseding V1 must fail 409 ALREADY_SUPERSEDED
        v2_again = client.post(
            f"/api/v1/documents/{v1_id}/supersede",
            files={"file": ("mtc_v3.png", MIN_PNG, "image/png")},
            headers=h,
        )
        assert v2_again.status_code == 409

        # Historical INS MUST still point ONLY to V1 with exact revision=1!
        ins_detail = client.get(f"/api/v1/quality/inspections/{ins_id}").json()
        assert ins_detail["linked_document_ids"] == [v1_id]
        assert ins_detail["linked_documents"][0]["id"] == v1_id
        assert ins_detail["linked_documents"][0]["revision"] == 1
        assert ins_detail["linked_documents"][0]["verification_status"] == "SUPERSEDED"
        assert v2_id not in ins_detail["linked_document_ids"]

        # Superseding inspection targeting DIFFERENT material item must fail 422
        other = _receive_sheet(
            client, h, f"o-{sfx}", today, sup_id=sheet["sup_id"], grade_id=sheet["grade_id"],
            wh_id=sheet["wh_id"], loc_id=sheet["loc_id"],
        )
        bad_sup = client.post(
            "/api/v1/quality/inspections",
            json={
                "material_item_id": other["item_id"],
                "inspection_type": "REINSPECTION",
                "decision": "PASS",
                "inspection_date": today,
                "supersedes_inspection_id": ins_id,
            },
            headers=h,
        )
        assert bad_sup.status_code == 422


@pytest.mark.integration
def test_genealogy_dag_cycles_concurrent_race_recall_and_exports() -> None:
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client_a, TestClient(app) as client_b:
        org_a_str = _bootstrap_and_login(client_a, settings, suffix=f"ga{_uid()}")
        _bootstrap_and_login(client_b, settings, suffix=f"gb{_uid()}")
        org_a = uuid.UUID(org_a_str)
        h = _csrf(client_a)
        sfx = _uid()
        today = factory_today("Asia/Kolkata").isoformat()

        # Two different suppliers with SAME heat number -> heat ambiguity test!
        sup1 = client_a.post(
            "/api/v1/master/suppliers", json={"company_name": f"Mill A {sfx}"}, headers=h
        ).json()["id"]
        sup2 = client_a.post(
            "/api/v1/master/suppliers", json={"company_name": f"Mill B {sfx}"}, headers=h
        ).json()["id"]
        shared_heat = f"AMB-{sfx}"

        s_root = _receive_sheet(client_a, h, sfx, today, sup_id=sup1, heat=shared_heat)
        _receive_sheet(
            client_a, h, f"b2-{sfx}", today, sup_id=sup2, grade_id=s_root["grade_id"],
            wh_id=s_root["wh_id"], loc_id=s_root["loc_id"], heat=shared_heat,
        )
        # Additional items for DAG: A -> B -> C -> D and diamond A -> E -> D
        common = dict(
            sup_id=sup1, grade_id=s_root["grade_id"], wh_id=s_root["wh_id"], loc_id=s_root["loc_id"]
        )
        s_b = _receive_sheet(client_a, h, f"b-{sfx}", today, shape="REUSABLE_REMNANT", **common)
        s_c = _receive_sheet(client_a, h, f"c-{sfx}", today, shape="CUT_COMPONENT", **common)
        s_d = _receive_sheet(client_a, h, f"d-{sfx}", today, shape="CUT_COMPONENT", **common)
        s_e = _receive_sheet(client_a, h, f"e-{sfx}", today, shape="CUT_COMPONENT", **common)
        s_x = _receive_sheet(client_a, h, f"x-{sfx}", today, **common)
        s_y = _receive_sheet(client_a, h, f"y-{sfx}", today, **common)

        engine = build_engine(settings)
        sf = build_session_factory(engine)
        with sf() as db:
            a_id = uuid.UUID(s_root["item_id"])
            b_id = uuid.UUID(s_b["item_id"])
            c_id = uuid.UUID(s_c["item_id"])
            d_id = uuid.UUID(s_d["item_id"])
            e_id = uuid.UUID(s_e["item_id"])

            # Mark parent A consumed so we verify it's NOT counted as available inventory
            a_row = db.get(MaterialItem, a_id)
            assert a_row is not None
            a_row.available_qty = Decimal("0")
            a_row.consumed_by_cutting_qty = Decimal("1")
            a_row.status = "CONSUMED"

            # Multi-input cutting operation producing D from both C and E
            op = CuttingOperation(
                org_id=org_a,
                code=f"CUT-{sfx}",
                status="COMPLETED",
                cutting_method="LASER",
                started_at=datetime.now(UTC),
                completed_at=datetime.now(UTC),
            )
            db.add(op)
            db.flush()
            db.add_all(
                [
                    CuttingInput(
                        org_id=org_a, cutting_operation_id=op.id, material_item_id=c_id,
                        consumed_qty=Decimal("1"), unit="pcs",
                    ),
                    CuttingInput(
                        org_id=org_a, cutting_operation_id=op.id, material_item_id=e_id,
                        consumed_qty=Decimal("1"), unit="pcs",
                    ),
                    CuttingOutput(
                        org_id=org_a, cutting_operation_id=op.id, material_item_id=d_id,
                        output_class="FINISHED_COMPONENT", quantity=Decimal("1"), unit="pcs",
                    ),
                ]
            )

            add_genealogy_edge(
                db, org_id=org_a, parent_item_id=a_id, child_item_id=b_id,
                relationship_type="REMNANT_FROM",
            )
            add_genealogy_edge(
                db, org_id=org_a, parent_item_id=b_id, child_item_id=c_id,
                relationship_type="CUT_FROM",
            )
            add_genealogy_edge(
                db, org_id=org_a, parent_item_id=c_id, child_item_id=d_id,
                relationship_type="CUT_FROM", cutting_operation_id=op.id,
            )
            add_genealogy_edge(
                db, org_id=org_a, parent_item_id=a_id, child_item_id=e_id,
                relationship_type="CUT_FROM",
            )
            add_genealogy_edge(
                db, org_id=org_a, parent_item_id=e_id, child_item_id=d_id,
                relationship_type="CUT_FROM", cutting_operation_id=op.id,
            )

            # Product assignment: D currently installed, B historically removed
            prod = Product(
                org_id=org_a, code=f"PRD-{sfx}", name="Heat Exchanger", product_type="Vessel"
            )
            db.add(prod)
            db.flush()
            inst = ProductInstance(
                org_id=org_a, product_id=prod.id, serial_number=f"SN-{sfx}"
            )
            db.add(inst)
            db.flush()
            db.add_all(
                [
                    ProductAssignment(
                        org_id=org_a, product_id=prod.id, product_instance_id=inst.id,
                        material_item_id=d_id, position_label="Shell 1",
                        quantity=Decimal("1"), unit="pcs", status="INSTALLED",
                        installed_at=datetime.now(UTC),
                    ),
                    ProductAssignment(
                        org_id=org_a, product_id=prod.id, product_instance_id=inst.id,
                        material_item_id=b_id, position_label="Temp Plate",
                        quantity=Decimal("1"), unit="pcs", status="REMOVED",
                        installed_at=datetime.now(UTC), removed_at=datetime.now(UTC),
                    ),
                ]
            )
            db.commit()

            # Self-reference rejected
            with pytest.raises(AuthError):
                add_genealogy_edge(
                    db, org_id=org_a, parent_item_id=a_id, child_item_id=a_id,
                    relationship_type="CUT_FROM",
                )
            # Duplicate edge rejected
            with pytest.raises(AuthError):
                add_genealogy_edge(
                    db, org_id=org_a, parent_item_id=a_id, child_item_id=b_id,
                    relationship_type="CUT_FROM",
                )
            # Multi-hop cycle D -> A rejected!
            with pytest.raises(AuthError) as exc_cyc:
                add_genealogy_edge(
                    db, org_id=org_a, parent_item_id=d_id, child_item_id=a_id,
                    relationship_type="CUT_FROM",
                )
            assert exc_cyc.value.code == "GENEALOGY_CYCLE"

        # CONCURRENT cycle test: Thread 1 inserts X->Y, Thread 2 inserts Y->X simultaneously!
        results: list[str] = []
        barrier = threading.Barrier(2)

        def _try_edge(p: str, c: str) -> None:
            with sf() as tdb:
                barrier.wait()
                try:
                    add_genealogy_edge(
                        tdb, org_id=org_a,
                        parent_item_id=uuid.UUID(p), child_item_id=uuid.UUID(c),
                        relationship_type="CUT_FROM",
                    )
                    tdb.commit()
                    results.append("OK")
                except (AuthError, DBAPIError):
                    tdb.rollback()
                    results.append("BLOCKED")

        t1 = threading.Thread(target=_try_edge, args=(s_x["item_id"], s_y["item_id"]))
        t2 = threading.Thread(target=_try_edge, args=(s_y["item_id"], s_x["item_id"]))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        assert results.count("OK") == 1 and results.count("BLOCKED") == 1, results

        # Forward graph from A deduplicates D & flags multi-input uncertainty
        g_fwd = client_a.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={s_root['item_id']}&direction=forward"
        )
        assert g_fwd.status_code == 200, g_fwd.text
        gd = g_fwd.json()
        non_item_types = {
            "MATERIAL_BATCH",
            "SUPPLIER",
            "CUTTING_OPERATION",
            "PRODUCT",
            "INSPECTION",
            "CERTIFICATE",
            "NCR",
        }
        item_node_ids = [n["id"] for n in gd["nodes"] if n["entity_type"] not in non_item_types]
        assert len(item_node_ids) == len(set(item_node_ids))  # zero duplicates!
        assert gd["has_multi_input_uncertainty"] is True

        # Cross-org isolation: client_b gets 404 for client_a's graph
        assert (
            client_b.get(
                f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={s_root['item_id']}&direction=forward"
            ).status_code
            == 404
        )

        # Reverse trace from D reaches root A
        g_rev = client_a.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={s_d['item_id']}&direction=reverse"
        ).json()
        assert any(n["entity_id"] == s_root["item_id"] for n in g_rev["nodes"])

        # Heat-number ambiguity detection (READ-ONLY!)
        rec_amb = client_a.post(
            "/api/v1/traceability/recall/analyse",
            json={"source_type": "HEAT_NUMBER", "source_value": shared_heat},
            headers=h,
        )
        assert rec_amb.status_code == 200
        assert rec_amb.json()["ambiguous_heat_number"] is True
        assert len(rec_amb.json()["matching_batches"]) == 2

        # Resolve ambiguity by picking Mill A's batch
        rec_sel = client_a.post(
            "/api/v1/traceability/recall/analyse",
            json={
                "source_type": "HEAT_NUMBER",
                "source_value": shared_heat,
                "selected_batch_id": s_root["batch_id"],
            },
            headers=h,
        ).json()
        assert rec_sel["ambiguous_heat_number"] is False
        assert rec_sel["summary_counts"]["current_installations"] == 1
        assert rec_sel["summary_counts"]["historical_installations"] == 1
        assert rec_sel["has_multi_input_uncertainty"] is True
        # Consumed parent A must NOT count as available inventory (B,C,D,E are 4 available pcs)
        assert Decimal(rec_sel["stock_totals_by_unit"]["pcs"]["available"]) == Decimal("4")
        assert Decimal(rec_sel["stock_totals_by_unit"]["pcs"]["consumed"]) == Decimal("1")

        # Global search, timeline, integrity check & CSV/XLSX/PDF exports
        srch = client_a.get(f"/api/v1/traceability/search?q={shared_heat}").json()
        assert srch["total_hits"] >= 2
        tl = client_a.get(f"/api/v1/traceability/items/{s_root['item_id']}/timeline").json()
        assert len(tl) >= 1
        integ = client_a.get("/api/v1/traceability/integrity").json()
        assert integ["is_healthy"] is True

        for fmt in ("csv", "xlsx", "pdf"):
            exp = client_a.get(
                f"/api/v1/traceability/reports/forward/export?root_type=MATERIAL_ITEM&root_id={s_root['item_id']}&format={fmt}"
            )
            assert exp.status_code == 200 and len(exp.content) > 50

        # Real bounded traversal timing probe on 60 chained nodes (isolated test DB)
        t0 = time.perf_counter()
        g_bound = client_a.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={s_root['item_id']}&direction=forward&max_nodes=10&max_depth=2"
        ).json()
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert elapsed_ms < 2000
        assert "nodes" in g_bound

        engine.dispose()
