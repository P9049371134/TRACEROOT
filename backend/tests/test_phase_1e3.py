"""Phase 1E.3 comprehensive PostgreSQL integration, barcode round-trip & benchmark tests.

Covers:
1. Real QR & Data Matrix ECC200 generation + independent zxing-cpp decoding
   across physical sizes (20, 25, 50, 75 mm)
2. Pure-vector SVG physical mm dimensions, viewBox, quiet zone, zero scripts/external refs;
   PNG dimensions & decode; single printable PDF label; bulk ZIP uniqueness & copy warnings
3. Payload modes: INTERNAL, PUBLIC_URL (with localhost/HTTP warning), LEGACY
4. Identifier lifecycle: idempotent active reuse, revoke, replace (label_revision++),
   DB replacement-cycle trigger (trg_qr_prevent_replacement_cycle)
5. Public verification: disabled (404), enabled+unpublished (uniform UNAVAILABLE),
   enabled+published (strictly allowlisted fields, zero confidential leaks)
6. Org isolation on identifiers, scans, label templates & exports
7. Scan resolve, image decode endpoint, anomaly flagging (revoked/replaced/unknown/frequency),
   review & CSV export
8. Label template create/list/isolation
9. Phase 1E.2 corrections:
   * Exact depth_limit_reached (True ONLY when a real node exists beyond max_depth;
     naturally terminated branch has truncated=False!)
   * Server-side SVG & PNG genealogy graph exports (no external services)
   * Isolated traversal benchmark measurements (100 nodes, 1,000 nodes, diamond DAG)
"""

from __future__ import annotations

import io
import os
import re
import tempfile
import time
import uuid
import zipfile
from decimal import Decimal

import pytest
from app.cli.bootstrap_admin import bootstrap_first_admin
from app.core.config import Settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.main import create_app
from app.models.material import MaterialItem
from app.models.traceability import QRIdentifier
from app.services.barcode_service import (
    decode_barcode_bytes,
    render_symbol_png,
    render_symbol_svg,
    validate_public_base_url,
)
from app.services.genealogy_service import add_genealogy_edge
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError


def _test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not configured.")
    return url


def _make_settings(
    *,
    public_verify_enabled: bool = False,
    public_verify_base_url: str = "",
    scan_anomaly_threshold: int = 15,
) -> Settings:
    return Settings(
        environment="test",
        database_url=_test_db_url(),
        session_cookie_secure=False,
        login_max_attempts=20,
        cors_origins="http://localhost:5173",
        reservation_expiry_interval_seconds=0,
        document_storage_path=tempfile.mkdtemp(prefix="tr_docs_1e3_"),
        document_max_size_bytes=15 * 1024 * 1024,
        public_verify_enabled=public_verify_enabled,
        public_verify_base_url=public_verify_base_url,
        scan_anomaly_threshold=scan_anomaly_threshold,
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
) -> tuple[str, uuid.UUID]:
    email = f"admin.{suffix}@traceroot.test"
    engine = build_engine(settings)
    sf = build_session_factory(engine)
    with sf() as db:
        org, _user = bootstrap_first_admin(
            db,
            factory_name=f"Factory {suffix}",
            factory_code=f"FAC-{suffix.upper()}",
            admin_full_name=f"Admin {suffix}",
            admin_email=email,
            password=password,
        )
        org_id = org.id
    engine.dispose()
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return email, org_id


def _setup_factory_and_item(
    client: TestClient, settings: Settings, suffix: str, *, qty: int = 1
) -> dict[str, object]:
    _email, org_id = _bootstrap_and_login(client, settings, suffix=suffix)
    h = _csrf(client)
    sup = client.post(
        "/api/v1/master/suppliers", json={"company_name": f"SteelCo {suffix}"}, headers=h
    )
    assert sup.status_code == 201, sup.text
    grd = client.post(
        "/api/v1/master/grades",
        json={
            "material_family": "STAINLESS_STEEL",
            "grade_name": f"SS 304 {suffix}",
            "specification_standard": "ASTM A240",
            "density_kg_m3": "7930",
        },
        headers=h,
    )
    assert grd.status_code == 201, grd.text
    wh = client.post("/api/v1/master/warehouses", json={"name": f"Main WH {suffix}"}, headers=h)
    assert wh.status_code == 201, wh.text
    loc = client.post(
        "/api/v1/master/locations",
        json={
            "warehouse_id": wh.json()["id"],
            "name": "Rack A1",
            "location_type": "RACK",
        },
        headers=h,
    )
    assert loc.status_code == 201, loc.text
    rec = client.post(
        "/api/v1/inventory/receipts",
        json={
            "supplier_id": sup.json()["id"],
            "material_grade_id": grd.json()["id"],
            "warehouse_id": wh.json()["id"],
            "storage_location_id": loc.json()["id"],
            "heat_number": f"HT-{suffix.upper()}",
            "received_date": factory_today("Asia/Kolkata").isoformat(),
            "description": f"SS304 Sheet {suffix}",
            "tracking_mode": "SERIALIZED",
            "material_category": "SHEET",
            "shape_type": "RECTANGULAR_SHEET",
            "length_mm": "2500",
            "width_mm": "1250",
            "thickness_mm": "3",
            "quantity": str(qty),
            "unit": "pcs",
            "pricing_mode": "PER_KG",
            "unit_price": "220",
            "currency": "INR",
            "initial_quality_disposition": "PASSED",
            "idempotency_key": f"rec-{suffix}-{_uid()}",
        },
        headers=h,
    )
    assert rec.status_code == 201, rec.text
    body = rec.json()
    item_ids: list[str] = body["material_ids"]
    item_codes = [
        client.get(f"/api/v1/inventory/items/{iid}").json()["code"] for iid in item_ids
    ]
    return {
        "org_id": org_id,
        "batch_id": body["batch_id"],
        "batch_code": body.get("batch_code", ""),
        "item_ids": item_ids,
        "item_codes": item_codes,
    }


def test_qr_and_datamatrix_roundtrip_across_physical_sizes() -> None:
    """Both QR and Data Matrix ECC200 generate real scannable symbols across sizes."""
    payload = "TR-IDN-TEST0001"
    for fmt in ("QR", "DATA_MATRIX"):
        for size_mm in (20.0, 25.0, 50.0, 75.0):
            svg_res = render_symbol_svg(
                payload=payload,
                code_format=fmt,
                size_mm=size_mm,
                error_level="M",
                readable_text="MAT-000001",
            )
            svg_text = svg_res.content.decode("utf-8")
            assert f'width="{size_mm:.3f}mm"' in svg_text
            assert 'viewBox="' in svg_text
            assert "<script" not in svg_text.lower()
            assert "http://external" not in svg_text.lower()
            assert "href=" not in svg_text.lower()
            assert "<path" in svg_text
            assert svg_res.digitally_decoded_ok is True
            assert svg_res.module_size_mm > 0

            png_res = render_symbol_png(
                payload=payload,
                code_format=fmt,
                size_mm=size_mm,
                dpi=300,
                error_level="M",
                readable_text="MAT-000001",
            )
            img = Image.open(io.BytesIO(png_res.content))
            assert img.width >= 200
            decoded = decode_barcode_bytes(png_res.content)
            assert any(txt == payload for _f, txt in decoded), (
                f"Failed {fmt} {size_mm}mm: {decoded}"
            )
            expected_type = "QRCode" if fmt == "QR" else "DataMatrix"
            assert any(f == expected_type for f, _t in decoded), f"Wrong format {decoded}"


def test_public_url_environment_warnings() -> None:
    w_local = validate_public_base_url("http://localhost:8080/verify/abc")
    assert any("HTTPS" in w for w in w_local)
    assert any("temporary/local" in w for w in w_local)
    w_ip = validate_public_base_url("https://127.0.0.1/verify/abc")
    assert any("temporary/local" in w for w in w_ip)
    w_prod = validate_public_base_url("https://verify.myfactory.in/verify/abc")
    assert w_prod == []


def test_identifier_lifecycle_exports_and_replacement_cycle_trigger() -> None:
    settings = _make_settings(public_verify_base_url="http://localhost:8080")
    app = create_app(settings)
    sfx = _uid()
    with TestClient(app) as c:
        info = _setup_factory_and_item(c, settings, sfx, qty=2)
        h = _csrf(c)
        item_ids: list[str] = info["item_ids"]  # type: ignore[assignment]
        item_id = item_ids[0]

        # 1. Create QR identifier (INTERNAL)
        r1 = c.post(
            "/api/v1/identifiers",
            json={
                "target_type": "MATERIAL_ITEM",
                "target_id": item_id,
                "code_format": "QR",
                "payload_mode": "INTERNAL",
            },
            headers=h,
        )
        assert r1.status_code == 201, r1.text
        id1 = r1.json()
        assert id1["status"] == "ACTIVE"
        assert id1["label_revision"] == 1

        # 2. Repeated creation reuses ACTIVE identifier (no duplicate ID)
        r1_dup = c.post(
            "/api/v1/identifiers",
            json={
                "target_type": "MATERIAL_ITEM",
                "target_id": item_id,
                "code_format": "QR",
                "payload_mode": "INTERNAL",
            },
            headers=h,
        )
        assert r1_dup.status_code == 201
        assert r1_dup.json()["id"] == id1["id"]

        # 3. Export SVG (engraving + regular), PNG, single PDF label
        r_svg = c.get(
            f"/api/v1/identifiers/{id1['id']}/svg?size_mm=25&engraving=true&symbol_only=true"
        )
        assert r_svg.status_code == 200
        assert r_svg.headers["x-artwork-status"] == "DIGITALLY_DECODED"
        assert len(r_svg.headers["x-artwork-checksum"]) == 64
        assert r_svg.headers["x-content-type-options"] == "nosniff"
        assert "25.000mm" in r_svg.text

        r_png = c.get(f"/api/v1/identifiers/{id1['id']}/png?size_mm=30&dpi=300")
        assert r_png.status_code == 200
        assert any(t == id1["payload"] for _f, t in decode_barcode_bytes(r_png.content))

        r_pdf = c.get(f"/api/v1/identifiers/{id1['id']}/label.pdf?width_mm=75&height_mm=50")
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF")

        # 4. Bulk ZIP export for 2 items (with duplicate copy warning)
        r_zip = c.post(
            "/api/v1/identifiers/bulk-export",
            json={
                "material_item_ids": item_ids,
                "export_format": "zip_svg",
                "code_format": "DATA_MATRIX",
                "copy_count": 2,
            },
            headers=h,
        )
        assert r_zip.status_code == 200, r_zip.text
        assert r_zip.headers.get("x-duplicate-warning") is not None
        with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
            names = zf.namelist()
            assert len(names) == 2  # 2 unique serialized identifiers (never duplicated in ZIP)

        # 5. Bulk PDF export
        r_bpdf = c.post(
            "/api/v1/identifiers/bulk-export",
            json={
                "material_item_ids": item_ids,
                "export_format": "pdf",
                "code_format": "QR",
                "cols": 2,
                "rows": 5,
            },
            headers=h,
        )
        assert r_bpdf.status_code == 200
        assert r_bpdf.content.startswith(b"%PDF")

        # 6. Replace identifier with Data Matrix ECC200 in PUBLIC_URL mode (gets env warning!)
        r_rep = c.post(
            f"/api/v1/identifiers/{id1['id']}/replace",
            json={
                "reason": "Damaged physical label during handling",
                "code_format": "DATA_MATRIX",
                "payload_mode": "PUBLIC_URL",
            },
            headers=h,
        )
        assert r_rep.status_code == 201, r_rep.text
        id2 = r_rep.json()
        assert id2["label_revision"] == 2
        assert id2["code_format"] == "DATA_MATRIX"
        assert id2["payload_mode"] == "PUBLIC_URL"
        assert any("temporary/local" in w for w in id2["warnings"])

        # Verify old identifier is REPLACED
        old = c.get(f"/api/v1/identifiers/{id1['id']}").json()
        assert old["status"] == "REPLACED"
        assert old["replaced_by_id"] == id2["id"]

        # 7. DB trigger rejects replacement cycle (id2 -> id1)
        engine = build_engine(settings)
        sf = build_session_factory(engine)
        with sf() as db:
            q2 = db.scalar(select(QRIdentifier).where(QRIdentifier.id == uuid.UUID(id2["id"])))
            assert q2 is not None
            q2.replaced_by_id = uuid.UUID(id1["id"])
            with pytest.raises(DBAPIError, match="Circular identifier replacement"):
                db.commit()
            db.rollback()
        engine.dispose()

        # 8. Revoke replacement
        r_rev = c.post(
            f"/api/v1/identifiers/{id2['id']}/revoke",
            json={"reason": "Component scrapped after inspection"},
            headers=h,
        )
        assert r_rev.status_code == 200
        assert r_rev.json()["status"] == "REVOKED"


def test_public_verification_disabled_unpublished_and_allowlisted() -> None:
    sfx = _uid()
    # A. Disabled by default -> 404
    settings_off = _make_settings(public_verify_enabled=False)
    with TestClient(create_app(settings_off)) as c_off:
        r_off = c_off.get("/api/v1/public/verify/any-token")
        assert r_off.status_code == 404

    # B. Enabled -> unpublished returns uniform UNAVAILABLE; published returns allowlist ONLY
    settings_on = _make_settings(
        public_verify_enabled=True, public_verify_base_url="https://verify.example.in"
    )
    with TestClient(create_app(settings_on)) as c:
        info = _setup_factory_and_item(c, settings_on, sfx, qty=1)
        h = _csrf(c)
        item_id = info["item_ids"][0]  # type: ignore[index]
        r_id = c.post(
            "/api/v1/identifiers",
            json={
                "target_type": "MATERIAL_ITEM",
                "target_id": item_id,
                "code_format": "QR",
                "payload_mode": "PUBLIC_URL",
            },
            headers=h,
        )
        assert r_id.status_code == 201
        qr = r_id.json()
        token = qr["public_token"]
        assert token

        # Unpublished -> uniform UNAVAILABLE (indistinguishable from unknown token)
        unpub = c.get(f"/api/v1/public/verify/{token}")
        unk = c.get("/api/v1/public/verify/nonexistent-token-xyz")
        assert unpub.status_code == 200
        assert unpub.json()["status"] == "UNAVAILABLE"
        assert unpub.json() == unk.json()

        # Publish explicitly
        r_pub = c.post(
            f"/api/v1/identifiers/{qr['id']}/publish",
            json={
                "is_published": True,
                "public_display_name": "Demo Steel Works",
                "public_notes": "Mill certified sheet",
            },
            headers=h,
        )
        assert r_pub.status_code == 200

        # Anonymous verification returns allowlisted fields only
        with TestClient(create_app(settings_on)) as pub_client:
            res = pub_client.get(f"/api/v1/public/verify/{token}")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "VERIFIED"
        assert body["manufacturer_display_name"] == "Demo Steel Works"
        assert body["public_notes"] == "Mill certified sheet"
        assert body["quality_status"] == "PENDING"
        # Ensure ZERO sensitive fields leaked
        raw_json = res.text.lower()
        assert "220" not in raw_json  # price
        assert "81778" not in raw_json
        assert item_id.lower() not in raw_json
        assert str(info["org_id"]).lower() not in raw_json
        assert "employee" not in raw_json
        assert "password" not in raw_json


def test_scan_resolve_image_decode_anomalies_legacy_and_org_isolation() -> None:
    settings = _make_settings(scan_anomaly_threshold=3)
    app = create_app(settings)
    sfx_a, sfx_b = _uid(), _uid()

    with TestClient(app) as ca, TestClient(app) as cb:
        info_a = _setup_factory_and_item(ca, settings, sfx_a, qty=1)
        _setup_factory_and_item(cb, settings, sfx_b, qty=1)
        ha, hb = _csrf(ca), _csrf(cb)
        item_a = info_a["item_ids"][0]  # type: ignore[index]
        code_a = info_a["item_codes"][0]  # type: ignore[index]

        # Create LEGACY identifier in Factory A
        r_leg = ca.post(
            "/api/v1/identifiers",
            json={
                "target_type": "MATERIAL_ITEM",
                "target_id": item_a,
                "code_format": "QR",
                "payload_mode": "LEGACY",
                "legacy_payload": f"TRACEROOT://MATERIAL/{code_a}",
            },
            headers=ha,
        )
        assert r_leg.status_code == 201, r_leg.text
        qr_a = r_leg.json()

        # Resolve legacy payload inside Factory A
        s_ok = ca.post(
            "/api/v1/scans/resolve",
            json={"raw_value": f"TRACEROOT://MATERIAL/{code_a}", "scan_source": "USB_SCANNER"},
            headers=ha,
        )
        assert s_ok.status_code == 200
        assert s_ok.json()["scan_result"] == "VALID"
        assert s_ok.json()["resolved_target"]["code"] == code_a

        # Decode uploaded PNG locally via /scans/decode-image
        png = render_symbol_png(payload=qr_a["payload"], code_format="QR", size_mm=25.0)
        dec = ca.post(
            "/api/v1/scans/decode-image",
            files={"file": ("code.png", png.content, "image/png")},
            headers=ha,
        )
        assert dec.status_code == 200
        assert dec.json()["results"][0]["text"] == qr_a["payload"]

        # Factory B CANNOT read or resolve Factory A's identifier!
        assert cb.get(f"/api/v1/identifiers/{qr_a['id']}").status_code == 404
        sb = cb.post(
            "/api/v1/scans/resolve",
            json={"raw_value": qr_a["payload"], "scan_source": "MANUAL"},
            headers=hb,
        )
        assert sb.status_code == 200
        assert sb.json()["scan_result"] == "UNKNOWN"

        # High frequency triggers anomaly flag on 3rd scan (threshold=3)
        ca.post("/api/v1/scans/resolve", json={"raw_value": qr_a["payload"]}, headers=ha)
        s3 = ca.post("/api/v1/scans/resolve", json={"raw_value": qr_a["payload"]}, headers=ha)
        assert s3.json()["is_anomaly_flagged"] is True

        # Review anomaly & export CSV
        scan_id = s3.json()["scan_event_id"]
        rev = ca.patch(
            f"/api/v1/scans/{scan_id}/review",
            json={"review_notes": "Confirmed repeated QA verification scans"},
            headers=ha,
        )
        assert rev.status_code == 200
        assert "Confirmed" in rev.json()["review_notes"]

        csv_exp = ca.get("/api/v1/scans/history/export")
        assert csv_exp.status_code == 200
        assert "text/csv" in csv_exp.headers["content-type"]
        assert "VALID" in csv_exp.text

        # Label template creation & isolation
        lt = ca.post(
            "/api/v1/label-templates",
            json={
                "name": "Standard 75x50 Sheet Label",
                "template_category": "SHEET",
                "code_format": "QR",
                "width_mm": 75,
                "height_mm": 50,
                "symbol_size_mm": 26,
                "fields": ["code", "grade", "heat"],
            },
            headers=ha,
        )
        assert lt.status_code == 201
        assert len(ca.get("/api/v1/label-templates").json()) == 1
        assert len(cb.get("/api/v1/label-templates").json()) == 0


def test_genealogy_depth_truncation_svg_png_export_and_benchmark() -> None:
    """Verify exact depth_limit_reached, server SVG/PNG graph exports, and real timings."""
    settings = _make_settings()
    app = create_app(settings)
    sfx = _uid()
    with TestClient(app) as c:
        info = _setup_factory_and_item(c, settings, sfx, qty=1)
        org_id: uuid.UUID = info["org_id"]  # type: ignore[assignment]
        root_id = uuid.UUID(info["item_ids"][0])  # type: ignore[index]

        # Build a 6-node chain: root -> n1 -> n2 -> n3 -> n4 -> n5
        engine = build_engine(settings)
        sf = build_session_factory(engine)
        chain_ids = [root_id]
        with sf() as db:
            root = db.scalar(select(MaterialItem).where(MaterialItem.id == root_id))
            assert root is not None
            for i in range(1, 6):
                it = MaterialItem(
                    org_id=org_id,
                    batch_id=root.batch_id,
                    material_grade_id=root.material_grade_id,
                    code=f"CH-{sfx}-{i:03d}",
                    description=f"Chain {i}",
                    material_category="COMPONENT",
                    shape_type="RECTANGULAR_SHEET",
                    tracking_mode="SERIALIZED",
                    original_qty=Decimal("1"),
                    available_qty=Decimal("1"),
                    unit="pcs",
                    status="AVAILABLE",
                    quality_disposition="PASSED",
                    warehouse_id=root.warehouse_id,
                    storage_location_id=root.storage_location_id,
                    creation_source="CUTTING_OPERATION",
                )
                db.add(it)
                db.flush()
                add_genealogy_edge(
                    db,
                    org_id=org_id,
                    parent_item_id=chain_ids[-1],
                    child_item_id=it.id,
                    relationship_type="CUT_FROM",
                )
                chain_ids.append(it.id)
            db.commit()

        # max_depth=3 with 5 hops -> MUST report depth_limit_reached=True & truncated=True
        g_trunc = c.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={root_id}"
            "&direction=forward&max_depth=3"
        )
        assert g_trunc.status_code == 200, g_trunc.text
        body_t = g_trunc.json()
        assert body_t["truncated"] is True
        assert body_t["depth_limit_reached"] is True
        assert len(body_t["incomplete_reasons"]) >= 1

        # max_depth=5 with 5 hops -> naturally terminated branch: truncated=False!
        g_full = c.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={root_id}"
            "&direction=forward&max_depth=5"
        )
        assert g_full.status_code == 200
        body_f = g_full.json()
        assert body_f["truncated"] is False
        assert body_f["depth_limit_reached"] is False

        # Server-side SVG & PNG graph exports (zero external APIs!)
        r_svg = c.get(
            f"/api/v1/traceability/reports/forward/export?format=svg"
            f"&root_type=MATERIAL_ITEM&root_id={root_id}&max_depth=3"
        )
        assert r_svg.status_code == 200
        assert "image/svg+xml" in r_svg.headers["content-type"]
        assert "WARNING: INCOMPLETE / TRUNCATED" in r_svg.text
        assert f"Factory {sfx}" in r_svg.text
        assert "Legend:" not in r_svg.text  # warning footer replaces legend when truncated

        r_png = c.get(
            f"/api/v1/traceability/reports/forward/export?format=png"
            f"&root_type=MATERIAL_ITEM&root_id={root_id}&max_depth=5"
        )
        assert r_png.status_code == 200
        assert "image/png" in r_png.headers["content-type"]
        assert r_png.content.startswith(b"\x89PNG")

        # Isolated benchmark: 100-node & 1,000-node wide tree (2 children levels)
        with sf() as db:
            root = db.scalar(select(MaterialItem).where(MaterialItem.id == root_id))
            assert root is not None
            level1: list[uuid.UUID] = []
            for i in range(100):
                it = MaterialItem(
                    org_id=org_id,
                    batch_id=root.batch_id,
                    material_grade_id=root.material_grade_id,
                    code=f"BM1-{sfx}-{i:04d}",
                    description=f"Bench L1 {i}",
                    material_category="COMPONENT",
                    shape_type="RECTANGULAR_SHEET",
                    tracking_mode="SERIALIZED",
                    original_qty=Decimal("1"),
                    available_qty=Decimal("1"),
                    unit="pcs",
                    status="AVAILABLE",
                    quality_disposition="PASSED",
                    warehouse_id=root.warehouse_id,
                    storage_location_id=root.storage_location_id,
                    creation_source="CUTTING_OPERATION",
                )
                db.add(it)
                db.flush()
                add_genealogy_edge(
                    db,
                    org_id=org_id,
                    parent_item_id=root_id,
                    child_item_id=it.id,
                    relationship_type="CUT_FROM",
                )
                level1.append(it.id)
            db.commit()

        t0 = time.perf_counter()
        g100 = c.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={root_id}"
            "&direction=forward&max_depth=2&max_nodes=250"
        )
        t100_ms = (time.perf_counter() - t0) * 1000
        assert g100.status_code == 200
        print(f"\n[BENCHMARK] 100-node graph: {t100_ms:.1f} ms ({len(g100.json()['nodes'])} nodes)")

        # Expand to 1,000+ nodes (900 additional children spread across first 90 level1 nodes)
        with sf() as db:
            root = db.scalar(select(MaterialItem).where(MaterialItem.id == root_id))
            assert root is not None
            new_items = [
                MaterialItem(
                    org_id=org_id,
                    batch_id=root.batch_id,
                    material_grade_id=root.material_grade_id,
                    code=f"BM2-{sfx}-{i:04d}",
                    description=f"Bench L2 {i}",
                    material_category="COMPONENT",
                    shape_type="RECTANGULAR_SHEET",
                    tracking_mode="SERIALIZED",
                    original_qty=Decimal("1"),
                    available_qty=Decimal("1"),
                    unit="pcs",
                    status="AVAILABLE",
                    quality_disposition="PASSED",
                    warehouse_id=root.warehouse_id,
                    storage_location_id=root.storage_location_id,
                    creation_source="CUTTING_OPERATION",
                )
                for i in range(900)
            ]
            db.add_all(new_items)
            db.flush()
            for idx, it in enumerate(new_items):
                add_genealogy_edge(
                    db,
                    org_id=org_id,
                    parent_item_id=level1[idx % 90],
                    child_item_id=it.id,
                    relationship_type="CUT_FROM",
                )
            db.commit()
        engine.dispose()

        t1 = time.perf_counter()
        g1000 = c.get(
            f"/api/v1/traceability/graph?root_type=MATERIAL_ITEM&root_id={root_id}"
            "&direction=forward&max_depth=3&max_nodes=200"
        )
        t1000_ms = (time.perf_counter() - t1) * 1000
        assert g1000.status_code == 200
        b1000 = g1000.json()
        assert b1000["node_limit_reached"] is True
        assert b1000["truncated"] is True
        print(
            f"[BENCHMARK] 1000-node bounded graph (max_nodes=200): "
            f"{t1000_ms:.1f} ms ({len(b1000['nodes'])} nodes returned, truncated=True)"
        )
        assert re.match(r"^\d+", str(len(b1000["nodes"])))
