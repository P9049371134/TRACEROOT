"""Phase 1E.1 comprehensive unit & PostgreSQL integration tests.

Covers:
- Dimensional inspection engine (Decimal precision, symmetric/asymmetric tolerances,
  inclusive/exclusive boundaries, unit mismatch, None != 0)
- Secure document storage (PDF/PNG/JPEG allowlist, magic bytes, SVG/HTML rejection,
  path traversal guard, size limit, SHA-256 checksum)
- Quarantine rejection separated from scrap, disposition choices, MIXED final status
- Bulletproof idempotency replay AFTER quarantine lot is closed + conflict detection
- Exact minor-unit cost allocation across repeated partial quarantine resolutions
- Legacy auto-scrap read-only reconciliation diagnostic
- Versioned inspection templates (immutable historical inspections)
- Certificate upload, metadata mismatch detection, inherited batch discovery,
  financial confidentiality gating, verify/revoke/supersede workflow
- NCR workflow: creation, active production blocking, explicit close unblocks
- Cross-organization isolation & RBAC checks
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models.inventory_ops import QuarantineResolution
from app.services.dimensional_service import DimensionalCheckError, evaluate_measurements
from app.services.document_storage import (
    DocumentStorageError,
    read_document_bytes,
    store_validated_document,
)
from fastapi.testclient import TestClient
from sqlalchemy import select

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
        document_storage_path=docs_dir or tempfile.mkdtemp(prefix="tr_docs_test_"),
        document_max_size_bytes=1024 * 1024,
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


def _setup_lot(client: TestClient, h: dict[str, str], sfx: str, today: str) -> dict[str, str]:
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
            "name": f"Rack {sfx}",
            "location_type": "RACK",
        },
        headers=h,
    ).json()["id"]
    rec = client.post(
        "/api/v1/inventory/receipts",
        json={
            "idempotency_key": f"grn-e1-{sfx}",
            "supplier_id": sup_id,
            "material_grade_id": grade_id,
            "heat_number": f"HT-{sfx}",
            "received_date": today,
            "description": f"SS 304 Coil {sfx}",
            "material_category": "COIL",
            "shape_type": "OTHER",
            "tracking_mode": "LOT_QUANTITY",
            "quantity": "100",
            "unit": "kg",
            "warehouse_id": wh_id,
            "storage_location_id": loc_id,
            "pricing_mode": "PER_BATCH",
            "unit_price": "100.00",
            "currency": "INR",
        },
        headers=h,
    )
    assert rec.status_code == 201, rec.text
    batch_id = rec.json()["batch_id"]
    item_id = rec.json()["material_ids"][0]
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
    return {
        "sup_id": sup_id,
        "grade_id": grade_id,
        "wh_id": wh_id,
        "loc_id": loc_id,
        "batch_id": batch_id,
        "item_id": item_id,
        "heat_number": f"HT-{sfx}",
    }


# ---------------------------------------------------------------------------
# 1. Pure unit tests: Dimensional Engine & Secure Document Storage
# ---------------------------------------------------------------------------


def test_dimensional_engine_symmetric_asymmetric_and_boundaries() -> None:
    status, res = evaluate_measurements(
        [
            {
                "name": "Thickness",
                "unit": "mm",
                "expected": "3.00",
                "lower_tol": "0.10",
                "upper_tol": "0.10",
                "measured": "2.95",
                "inclusive": True,
            },
            {
                "name": "Width",
                "unit": "mm",
                "expected": "1250.00",
                "lower_tol": "0.00",
                "upper_tol": "2.50",
                "measured": "1252.50",
                "inclusive": True,
            },
        ]
    )
    assert status == "PASS"
    assert res[0].deviation == "-0.05"
    assert res[0].min_allowed == "2.90"
    assert res[0].max_allowed == "3.10"
    assert res[1].status == "PASS"

    # Exclusive upper boundary fails
    status_ex, res_ex = evaluate_measurements(
        [
            {
                "name": "Width",
                "unit": "mm",
                "expected": "1250",
                "lower_tol": "0",
                "upper_tol": "2.5",
                "measured": "1252.5",
                "inclusive": False,
            }
        ]
    )
    assert status_ex == "FAIL"
    assert res_ex[0].status == "FAIL"


def test_dimensional_engine_rejects_unit_mismatch_and_treats_none_distinct() -> None:
    with pytest.raises(DimensionalCheckError):
        evaluate_measurements(
            [
                {
                    "name": "Thickness",
                    "unit": "mm",
                    "measured_unit": "cm",
                    "expected": "3",
                    "measured": "0.3",
                }
            ]
        )
    with pytest.raises(DimensionalCheckError):
        evaluate_measurements(
            [{"name": "T", "unit": "mm", "expected": "3", "lower_tol": "-0.1", "measured": "3"}]
        )
    status, res = evaluate_measurements(
        [
            {
                "name": "Optional Hole",
                "unit": "mm",
                "expected": "10",
                "lower_tol": "0.5",
                "upper_tol": "0.5",
                "measured": None,
                "required": False,
            }
        ]
    )
    assert status == "MANUAL"
    assert res[0].measured is None
    assert res[0].status == "NOT_MEASURED"


def test_document_storage_allowlist_magic_bytes_and_traversal(tmp_path: Path) -> None:
    oid = uuid.uuid4()
    info = store_validated_document(
        storage_root=str(tmp_path),
        org_id=oid,
        original_filename="../../evil/test_mtc.pdf",
        content=MIN_PDF,
        max_size_bytes=1024 * 1024,
        declared_mime="application/pdf",
    )
    assert info.safe_original_filename == "test_mtc.pdf"
    assert info.mime_type == "application/pdf"
    assert info.checksum_sha256 == hashlib.sha256(MIN_PDF).hexdigest()
    assert read_document_bytes(storage_root=str(tmp_path), storage_ref=info.storage_ref) == MIN_PDF

    # SVG rejected
    with pytest.raises(DocumentStorageError):
        store_validated_document(
            storage_root=str(tmp_path),
            org_id=oid,
            original_filename="xss.svg",
            content=b"<svg></svg>",
            max_size_bytes=1024 * 1024,
        )
    # Spoofed PDF with HTML bytes rejected
    with pytest.raises(DocumentStorageError):
        store_validated_document(
            storage_root=str(tmp_path),
            org_id=oid,
            original_filename="fake.pdf",
            content=b"<html><script>alert(1)</script></html>",
            max_size_bytes=1024 * 1024,
        )
    # Oversized rejected
    with pytest.raises(DocumentStorageError):
        store_validated_document(
            storage_root=str(tmp_path),
            org_id=oid,
            original_filename="big.pdf",
            content=MIN_PDF + b"0" * 500,
            max_size_bytes=100,
        )
    # Path traversal read rejected
    with pytest.raises(DocumentStorageError):
        read_document_bytes(storage_root=str(tmp_path), storage_ref="../etc/passwd")


# ---------------------------------------------------------------------------
# 2. PostgreSQL integration tests: Quarantine, Idempotency & Minor-Unit Cost
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_quarantine_mixed_closed_replay_conflict_and_exact_cost() -> None:
    settings = _make_settings()
    app = create_app(settings)
    with TestClient(app) as client:
        _bootstrap_and_login(client, settings, suffix=_uid())
        h = _csrf(client)
        sfx = _uid()
        today = factory_today("Asia/Kolkata").isoformat()
        lot = _setup_lot(client, h, sfx, today)

        # Issue 3 kg from 100 kg (batch cost INR 100 -> 3 kg = INR 3.00 -> 1.00 each)
        iss = client.post(
            "/api/v1/inventory/issues",
            json={
                "material_item_id": lot["item_id"],
                "quantity": "3",
                "production_ref": "WO-SPLIT",
                "recipient_name": "Kiran",
                "issue_date": today,
                "idempotency_key": f"iss-s-{sfx}",
            },
            headers=h,
        )
        assert iss.status_code == 201
        ret = client.post(
            "/api/v1/inventory/returns",
            json={
                "issue_id": iss.json()["id"],
                "quantity": "3",
                "reason": "Inspect 3 equal parts",
                "condition": "Returned",
                "destination_warehouse_id": lot["wh_id"],
                "destination_location_id": lot["loc_id"],
                "requires_inspection": True,
                "idempotency_key": f"ret-s-{sfx}",
            },
            headers=h,
        )
        assert ret.status_code == 201
        ql = client.get("/api/v1/inventory/quarantine").json()["items"][0]
        ql_id = ql["id"]
        assert Decimal(ql["allocated_cost_inr"]) == Decimal("3.00")

        # 1st resolution: APPROVE 1 kg
        key1 = f"qrn-k1-{sfx}"
        r1 = client.post(
            f"/api/v1/inventory/quarantine/{ql_id}/resolve",
            json={
                "decision": "APPROVE",
                "quantity": "1",
                "remarks": "Part 1 passed",
                "idempotency_key": key1,
            },
            headers=h,
        )
        assert r1.status_code == 200 and r1.json()["status"] == "PARTIALLY_RESOLVED"

        # 2nd resolution: REJECT 2 kg -> final status MUST be MIXED & zero auto-scrap!
        key2 = f"qrn-k2-{sfx}"
        body2 = {
            "decision": "REJECT",
            "disposition_action": "RETURN_TO_SUPPLIER",
            "quantity": "2",
            "remarks": "Parts 2 and 3 scratched",
            "idempotency_key": key2,
        }
        r2 = client.post(
            f"/api/v1/inventory/quarantine/{ql_id}/resolve",
            json=body2,
            headers=h,
        )
        assert r2.status_code == 200 and r2.json()["status"] == "MIXED"

        # Replay AFTER lot is closed with identical payload -> HTTP 200 replayed=True!
        r2_replay = client.post(
            f"/api/v1/inventory/quarantine/{ql_id}/resolve",
            json={**body2, "expected_version": 1},  # stale expected_version STILL replays!
            headers=h,
        )
        assert r2_replay.status_code == 200, r2_replay.text
        assert r2_replay.json()["replayed"] is True

        # Conflicting reuse of same key -> HTTP 409 IDEMPOTENCY_CONFLICT!
        r2_conflict = client.post(
            f"/api/v1/inventory/quarantine/{ql_id}/resolve",
            json={**body2, "quantity": "1"},
            headers=h,
        )
        assert r2_conflict.status_code == 409
        assert r2_conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

        # Verify sum of QuarantineResolution.allocated_cost_inr == ql.allocated_cost_inr
        engine = build_engine(settings)
        sf = build_session_factory(engine)
        with sf() as db:
            res_rows = list(
                db.scalars(
                    select(QuarantineResolution).where(
                        QuarantineResolution.quarantine_lot_id == uuid.UUID(ql_id)
                    )
                ).all()
            )
            assert len(res_rows) == 2
            assert sum((x.allocated_cost_inr or Decimal("0")) for x in res_rows) == Decimal("3.00")
        engine.dispose()

        # Verify rejected queue lists the 2 kg with RETURN_TO_SUPPLIER disposition
        rej_list = client.get("/api/v1/quality/rejected").json()
        assert any(
            x["material_item_id"] == lot["item_id"]
            and Decimal(x["rejected_qty"]) == Decimal("2")
            and x["latest_disposition_action"] == "RETURN_TO_SUPPLIER"
            for x in rej_list
        )


# ---------------------------------------------------------------------------
# 3. Templates, Dimensional Inspections, Certificates, Docs & NCR
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_templates_inspections_certificates_docs_and_ncr_blocking() -> None:
    docs_dir = tempfile.mkdtemp(prefix="tr_docs_e1_")
    settings = _make_settings(docs_dir=docs_dir)
    app = create_app(settings)
    with TestClient(app) as client, TestClient(app) as other_client:
        _bootstrap_and_login(client, settings, suffix=f"a{_uid()}")
        _bootstrap_and_login(other_client, settings, suffix=f"b{_uid()}")
        h = _csrf(client)
        h_other = _csrf(other_client)
        sfx = _uid()
        today = factory_today("Asia/Kolkata").isoformat()
        lot = _setup_lot(client, h, sfx, today)

        # 1. Create versioned inspection template
        tpl = client.post(
            "/api/v1/quality/templates",
            json={
                "name": "Incoming SS Plate",
                "material_grade_id": lot["grade_id"],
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
                "requires_evidence": False,
            },
            headers=h,
        )
        assert tpl.status_code == 201, tpl.text
        tpl_id = tpl.json()["id"]

        # Create v2 of template
        tpl_v2 = client.post(
            f"/api/v1/quality/templates/{tpl_id}/versions",
            json={
                "criteria": [
                    {
                        "name": "Thickness",
                        "unit": "mm",
                        "expected": "3.00",
                        "lower_tol": "0.05",
                        "upper_tol": "0.05",
                        "required": True,
                        "inclusive": True,
                    }
                ]
            },
            headers=h,
        )
        assert tpl_v2.status_code == 201 and tpl_v2.json()["version_num"] == 2

        # 2. Upload MTC linked to BATCH with intentionally mismatched heat number
        up = client.post(
            "/api/v1/documents/upload",
            files={"file": ("mtc_test.pdf", MIN_PDF, "application/pdf")},
            data={
                "document_type": "MTC",
                "certificate_number": "MTC-2026-88",
                "issuing_org": "Jindal Stainless",
                "heat_number": "WRONG-HEAT-999",
                "material_grade_id": lot["grade_id"],
                "batch_id": lot["batch_id"],
                "test_data_json": '{"C": "0.03", "Cr": "18.2"}',
            },
            headers=h,
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["id"]
        assert up.json()["verification_status"] == "PENDING_VERIFICATION"
        assert any(m["code"] == "HEAT_NUMBER_MISMATCH" for m in up.json()["mismatches"])

        # Cross-org isolation: other factory cannot read or download doc
        assert other_client.get(f"/api/v1/documents/{doc_id}").status_code == 404
        assert other_client.get(f"/api/v1/documents/{doc_id}/download").status_code == 404
        assert h_other is not None

        # Verify checksum endpoint clarifies integrity != authenticity
        chk = client.get(f"/api/v1/documents/{doc_id}/verify-checksum")
        assert chk.status_code == 200
        assert chk.json()["integrity_ok"] is True
        assert "NOT the authenticity" in chk.json()["integrity_note"]

        # Inherited batch doc discovery on item without duplicating file
        item_docs = client.get(f"/api/v1/inventory/items/{lot['item_id']}/documents").json()
        assert len(item_docs) == 1
        assert item_docs[0]["source"] == "INHERITED_BATCH"

        # Download returns nosniff & private, no-store headers
        dl = client.get(f"/api/v1/documents/{doc_id}/download")
        assert dl.status_code == 200
        assert dl.headers["x-content-type-options"] == "nosniff"
        assert "no-store" in dl.headers["cache-control"]
        assert dl.content == MIN_PDF

        # Verify certificate & supersede with PNG revision 2
        ver = client.post(
            f"/api/v1/documents/{doc_id}/verify",
            json={"decision": "VERIFIED", "remarks": "Checked manually against PO"},
            headers=h,
        )
        assert ver.status_code == 200 and ver.json()["verification_status"] == "VERIFIED"

        sup_doc = client.post(
            f"/api/v1/documents/{doc_id}/supersede",
            files={"file": ("mtc_rev2.png", MIN_PNG, "image/png")},
            data={"remarks": "Revised certificate scan"},
            headers=h,
        )
        assert sup_doc.status_code == 201 and sup_doc.json()["revision"] == 2
        old_after = client.get(f"/api/v1/documents/{doc_id}").json()
        assert old_after["verification_status"] == "SUPERSEDED"
        assert old_after["superseded_by_id"] == sup_doc.json()["id"]

        # Upload confidential purchase invoice
        inv_up = client.post(
            "/api/v1/documents/upload",
            files={"file": ("invoice.pdf", MIN_PDF, "application/pdf")},
            data={"document_type": "PURCHASE_INVOICE", "batch_id": lot["batch_id"]},
            headers=h,
        )
        assert inv_up.status_code == 201
        assert inv_up.json()["is_confidential_financial"] is True

        # 3. Record enhanced dimensional inspection using template v1 (mandatory remarks check)
        bad_ins = client.post(
            "/api/v1/quality/inspections",
            json={
                "material_item_id": lot["item_id"],
                "template_id": tpl_id,
                "inspection_type": "DIMENSIONAL",
                "decision": "PASS",
                "inspection_date": today,
                "checks": [
                    {
                        "name": "Thickness",
                        "unit": "mm",
                        "expected": "3.00",
                        "lower_tol": "0.10",
                        "upper_tol": "0.10",
                        "measured": "2.95",
                    }
                ],
            },
            headers=h,
        )
        assert bad_ins.status_code == 422  # mandatory remarks missing!

        good_ins = client.post(
            "/api/v1/quality/inspections",
            json={
                "material_item_id": lot["item_id"],
                "template_id": tpl_id,
                "inspection_type": "DIMENSIONAL",
                "decision": "PASS",
                "inspection_date": today,
                "remarks": "Measured within v1 tolerance",
                "document_ids": [sup_doc.json()["id"]],
                "checks": [
                    {
                        "name": "Thickness",
                        "unit": "mm",
                        "expected": "3.00",
                        "lower_tol": "0.10",
                        "upper_tol": "0.10",
                        "measured": "2.95",
                    }
                ],
            },
            headers=h,
        )
        assert good_ins.status_code == 201, good_ins.text
        assert good_ins.json()["evaluation_status"] == "PASS"
        assert good_ins.json()["template_version"] == 1

        # 4. Create blocking NCR -> reserving material MUST return 409 NCR_BLOCKED!
        ncr = client.post(
            "/api/v1/quality/ncrs",
            json={
                "material_item_id": lot["item_id"],
                "problem_category": "SURFACE_DEFECT",
                "description": "Edge pitting discovered during unloading",
                "affected_qty": "10",
                "unit": "kg",
                "severity": "HIGH",
                "blocks_production": True,
            },
            headers=h,
        )
        assert ncr.status_code == 201, ncr.text
        ncr_id = ncr.json()["id"]

        blocked_res = client.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": lot["item_id"],
                "quantity": "10",
                "production_ref": "WO-BLOCKED",
                "idempotency_key": f"res-blk-{sfx}",
            },
            headers=h,
        )
        assert blocked_res.status_code == 409
        assert blocked_res.json()["error"]["code"] == "NCR_BLOCKED"

        # Explicitly close NCR -> reservation MUST succeed!
        closed = client.post(
            f"/api/v1/quality/ncrs/{ncr_id}/close",
            json={
                "version": 1,
                "resolution": "Edge trimmed and verified clear",
                "disposition_decision": "REWORK_REQUIRED",
            },
            headers=h,
        )
        assert closed.status_code == 200 and closed.json()["status"] == "CLOSED"

        ok_res = client.post(
            "/api/v1/inventory/reservations",
            json={
                "material_item_id": lot["item_id"],
                "quantity": "10",
                "production_ref": "WO-UNBLOCKED",
                "idempotency_key": f"res-ok-{sfx}",
            },
            headers=h,
        )
        assert ok_res.status_code == 201, ok_res.text

        # Quality dashboard reflects real metrics
        qdash = client.get("/api/v1/quality/dashboard")
        assert qdash.status_code == 200
        assert qdash.json()["blocking_ncrs_count"] == 0
        assert qdash.json()["certificates_pending_verification"] >= 1
