"""Comprehensive PostgreSQL integration tests for Phase 1B domain models & constraints.

All tests execute inside rolled-back transactions against the isolated disposable
database pointed to by TEST_DATABASE_URL. Development databases are never touched.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from app.core.config import Settings
from app.db.session import build_engine
from app.main import create_app
from app.models import (
    Assembly,
    AuditLog,
    Customer,
    CuttingInput,
    CuttingOperation,
    CuttingOutput,
    Document,
    DocumentLink,
    IdentifierSequence,
    Inspection,
    MaterialBatch,
    MaterialGenealogy,
    MaterialGrade,
    MaterialItem,
    Organization,
    OrganizationMembership,
    Product,
    ProductAssignment,
    ProductInstance,
    QRIdentifier,
    Role,
    RoleAssignment,
    StockLedgerEntry,
    StorageLocation,
    Supplier,
    User,
    Warehouse,
)
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def _get_test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set; PostgreSQL integration tests skipped.")
    return url


@pytest.fixture(scope="module")
def pg_engine() -> Generator[Engine, None, None]:
    url = _get_test_db_url()
    settings = Settings(environment="test", database_url=url)
    engine = build_engine(settings)
    yield engine
    engine.dispose()


@pytest.fixture()
def db(pg_engine: Engine) -> Generator[Session, None, None]:
    """Provide an isolated transactional session rolled back after every test."""
    conn = pg_engine.connect()
    outer_tx = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer_tx.rollback()
        conn.close()


def _seed_org_context(session: Session, suffix: str) -> dict[str, uuid.UUID]:
    org = Organization(code=f"ORG-{suffix}", name=f"Factory {suffix}")
    session.add(org)
    session.flush()

    supplier = Supplier(org_id=org.id, code=f"SUP-{suffix}", company_name=f"Steel Co {suffix}")
    customer = Customer(org_id=org.id, code=f"CUS-{suffix}", company_name=f"Client {suffix}")
    grade = MaterialGrade(
        org_id=org.id,
        code="IS2062-E250",
        material_family="MILD_STEEL",
        grade_name="IS 2062 E250",
        specification_standard="IS 2062:2011",
        density_kg_m3=Decimal("7850.000"),
    )
    wh = Warehouse(org_id=org.id, code="WH-MAIN", name="Main Warehouse")
    session.add_all([supplier, customer, grade, wh])
    session.flush()

    loc = StorageLocation(
        org_id=org.id,
        warehouse_id=wh.id,
        code="RACK-A1",
        name="Rack A1",
        location_type="RACK",
        rack_code="A1",
    )
    batch = MaterialBatch(
        org_id=org.id,
        code="BAT-000001",
        supplier_id=supplier.id,
        material_grade_id=grade.id,
        heat_number=f"HEAT-{suffix}",
        received_date=date(2026, 12, 28),
        original_quantity=Decimal("1000.0000"),
        unit="kg",
        purchase_cost=Decimal("68500.75"),
        currency="INR",
    )
    session.add_all([loc, batch])
    session.flush()

    return {
        "org_id": org.id,
        "supplier_id": supplier.id,
        "customer_id": customer.id,
        "grade_id": grade.id,
        "warehouse_id": wh.id,
        "location_id": loc.id,
        "batch_id": batch.id,
    }


def _make_sheet(
    session: Session,
    ctx: dict[str, uuid.UUID],
    code: str,
    *,
    legacy_code: str | None = None,
    shape_type: str = "RECTANGULAR_SHEET",
    tracking_mode: str = "SERIALIZED",
    original_qty: Decimal = Decimal("1"),
    available_qty: Decimal = Decimal("1"),
    unit: str = "pcs",
    length_mm: Decimal | None = Decimal("2500.0000"),
    width_mm: Decimal | None = Decimal("1250.0000"),
    thickness_mm: Decimal | None = Decimal("10.0000"),
    area_mm2: Decimal | None = Decimal("3125000.0000"),
    density_snapshot: Decimal | None = Decimal("7850.000"),
    weight_kg: Decimal | None = Decimal("245.3125"),
) -> MaterialItem:
    item = MaterialItem(
        org_id=ctx["org_id"],
        code=code,
        legacy_code=legacy_code,
        batch_id=ctx["batch_id"],
        material_grade_id=ctx["grade_id"],
        description=f"Sheet {code}",
        material_category="SHEET",
        shape_type=shape_type,
        tracking_mode=tracking_mode,
        length_mm=length_mm,
        width_mm=width_mm,
        thickness_mm=thickness_mm,
        area_mm2=area_mm2,
        calculated_weight_kg=weight_kg,
        density_snapshot_kg_m3=density_snapshot,
        warehouse_id=ctx["warehouse_id"],
        storage_location_id=ctx["location_id"],
        original_qty=original_qty,
        available_qty=available_qty,
        unit=unit,
    )
    session.add(item)
    session.flush()
    return item


@pytest.mark.integration
def test_01_organization_creation_and_defaults(db: Session) -> None:
    org = Organization(code="PLANT-PUNE", name="Pune Fabrication Works", gstin="27AABCU9603R1ZM")
    db.add(org)
    db.flush()
    assert org.id is not None
    assert org.currency == "INR"
    assert org.timezone == "Asia/Kolkata"
    assert org.length_unit == "mm"
    assert org.weight_unit == "kg"
    assert org.area_unit == "mm2"
    assert org.created_at.tzinfo is not None


@pytest.mark.integration
def test_02_org_scoped_unique_identifiers(db: Session) -> None:
    ctx = _seed_org_context(db, "U1")
    _make_sheet(db, ctx, "MAT-000001")
    with pytest.raises(IntegrityError):
        _make_sheet(db, ctx, "MAT-000001")


@pytest.mark.integration
def test_03_two_orgs_can_reuse_same_display_code(db: Session) -> None:
    ctx_a = _seed_org_context(db, "A")
    ctx_b = _seed_org_context(db, "B")
    sheet_a = _make_sheet(db, ctx_a, "MAT-000001")
    sheet_b = _make_sheet(db, ctx_b, "MAT-000001")
    assert sheet_a.id != sheet_b.id
    assert sheet_a.code == sheet_b.code == "MAT-000001"


@pytest.mark.integration
def test_04_cross_organization_references_rejected(db: Session) -> None:
    ctx_a = _seed_org_context(db, "XA")
    ctx_b = _seed_org_context(db, "XB")

    # Attempt to attach Org A batch to Org B material item.
    bad_item = MaterialItem(
        org_id=ctx_b["org_id"],
        code="MAT-CROSS",
        batch_id=ctx_a["batch_id"],
        material_grade_id=ctx_b["grade_id"],
        description="Illegal cross-org link",
        material_category="SHEET",
        shape_type="RECTANGULAR_SHEET",
        tracking_mode="SERIALIZED",
        original_qty=Decimal("1"),
        available_qty=Decimal("1"),
        unit="pcs",
    )
    db.add(bad_item)
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_04b_cross_org_role_and_genealogy_rejected(db: Session) -> None:
    ctx_a = _seed_org_context(db, "RA")
    ctx_b = _seed_org_context(db, "RB")
    user = User(email="ops@example.com", full_name="Operator One")
    role = db.scalar(select(Role).where(Role.code == "MACHINE_OPERATOR"))
    if role is None:
        role = Role(code="MACHINE_OPERATOR", name="Machine Operator")
        db.add(role)
    db.add(user)
    db.flush()

    mem_a = OrganizationMembership(org_id=ctx_a["org_id"], user_id=user.id)
    db.add(mem_a)
    db.flush()

    bad_ra = RoleAssignment(org_id=ctx_b["org_id"], membership_id=mem_a.id, role_id=role.id)
    db.add(bad_ra)
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_05_valid_unknown_and_invalid_material_dimensions(db: Session) -> None:
    ctx = _seed_org_context(db, "DIM")
    # NULL dimensions permitted when unknown (distinct from zero).
    unknown = _make_sheet(
        db,
        ctx,
        "MAT-UNK",
        shape_type="IRREGULAR_SHEET",
        length_mm=None,
        width_mm=None,
        thickness_mm=Decimal("6.0000"),
        area_mm2=None,
        weight_kg=None,
    )
    assert unknown.length_mm is None
    assert unknown.area_mm2 is None

    # Zero or negative dimension must be rejected.
    with pytest.raises(IntegrityError), db.begin_nested():
        _make_sheet(db, ctx, "MAT-BAD-LEN", length_mm=Decimal("0"))


@pytest.mark.integration
def test_06_negative_quantities_rejected(db: Session) -> None:
    ctx = _seed_org_context(db, "NEG")
    with pytest.raises(IntegrityError):
        _make_sheet(
            db,
            ctx,
            "MAT-NEG",
            tracking_mode="LOT_QUANTITY",
            original_qty=Decimal("10"),
            available_qty=Decimal("-1"),
            unit="kg",
        )


@pytest.mark.integration
def test_07_invalid_density_rejected(db: Session) -> None:
    ctx = _seed_org_context(db, "DEN")
    bad_grade = MaterialGrade(
        org_id=ctx["org_id"],
        code="BAD-DEN",
        material_family="MILD_STEEL",
        grade_name="Invalid Density",
        density_kg_m3=Decimal("0"),
    )
    db.add(bad_grade)
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_08_material_batch_to_multiple_physical_sheets(db: Session) -> None:
    ctx = _seed_org_context(db, "BAT")
    s1 = _make_sheet(db, ctx, "MAT-S1")
    s2 = _make_sheet(db, ctx, "MAT-S2")
    rows = db.scalars(
        select(MaterialItem).where(MaterialItem.batch_id == ctx["batch_id"])
    ).all()
    assert {r.id for r in rows} == {s1.id, s2.id}


@pytest.mark.integration
def test_09_multiple_outputs_from_one_cutting_operation(db: Session) -> None:
    ctx = _seed_org_context(db, "CUT")
    parent = _make_sheet(db, ctx, "MAT-PARENT")
    part_1 = _make_sheet(
        db,
        ctx,
        "MAT-PART-1",
        shape_type="CUT_COMPONENT",
        area_mm2=Decimal("1200000.0000"),
    )
    remnant = _make_sheet(
        db,
        ctx,
        "MAT-REM-1",
        shape_type="REUSABLE_REMNANT",
        area_mm2=Decimal("1500000.0000"),
    )

    op = CuttingOperation(
        org_id=ctx["org_id"],
        code="CUT-000001",
        status="COMPLETED",
        cutting_method="LASER",
        kerf_width_mm=Decimal("0.2000"),
        input_area_mm2=Decimal("3125000.0000"),
        component_output_area_mm2=Decimal("1200000.0000"),
        remnant_area_mm2=Decimal("1500000.0000"),
        scrap_area_mm2=Decimal("400000.0000"),
        process_loss_area_mm2=Decimal("25000.0000"),
        started_at=datetime(2026, 12, 28, 9, 0, tzinfo=UTC),
        completed_at=datetime(2026, 12, 28, 9, 45, tzinfo=UTC),
    )
    db.add(op)
    db.flush()

    db.add(
        CuttingInput(
            org_id=ctx["org_id"],
            cutting_operation_id=op.id,
            material_item_id=parent.id,
            consumed_qty=Decimal("1"),
            unit="pcs",
            input_area_mm2=Decimal("3125000.0000"),
        )
    )
    db.add_all(
        [
            CuttingOutput(
                org_id=ctx["org_id"],
                cutting_operation_id=op.id,
                material_item_id=part_1.id,
                output_class="FINISHED_COMPONENT",
                quantity=Decimal("1"),
                unit="pcs",
                output_area_mm2=Decimal("1200000.0000"),
            ),
            CuttingOutput(
                org_id=ctx["org_id"],
                cutting_operation_id=op.id,
                material_item_id=remnant.id,
                output_class="REUSABLE_REMNANT",
                quantity=Decimal("1"),
                unit="pcs",
                output_area_mm2=Decimal("1500000.0000"),
            ),
            CuttingOutput(
                org_id=ctx["org_id"],
                cutting_operation_id=op.id,
                material_item_id=None,
                output_class="SCRAP",
                quantity=Decimal("31.4000"),
                unit="kg",
                output_area_mm2=Decimal("400000.0000"),
            ),
        ]
    )
    db.flush()

    # Verify tracked outputs cannot omit material_item_id.
    bad_output = CuttingOutput(
        org_id=ctx["org_id"],
        cutting_operation_id=op.id,
        material_item_id=None,
        output_class="FINISHED_COMPONENT",
        quantity=Decimal("1"),
        unit="pcs",
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(bad_output)
        db.flush()


@pytest.mark.integration
def test_10_nested_remnant_genealogy(db: Session) -> None:
    ctx = _seed_org_context(db, "GEN")
    root = _make_sheet(db, ctx, "MAT-G0")
    rem1 = _make_sheet(db, ctx, "MAT-G1", shape_type="REUSABLE_REMNANT")
    child2 = _make_sheet(db, ctx, "MAT-G2", shape_type="CUT_COMPONENT")

    db.add_all(
        [
            MaterialGenealogy(
                org_id=ctx["org_id"],
                parent_item_id=root.id,
                child_item_id=rem1.id,
                relationship_type="REMNANT_FROM",
                generation_depth=1,
            ),
            MaterialGenealogy(
                org_id=ctx["org_id"],
                parent_item_id=rem1.id,
                child_item_id=child2.id,
                relationship_type="CUT_FROM",
                generation_depth=2,
            ),
        ]
    )
    db.flush()
    edges = db.scalars(
        select(MaterialGenealogy).where(MaterialGenealogy.org_id == ctx["org_id"])
    ).all()
    assert len(edges) == 2


@pytest.mark.integration
def test_11_genealogy_self_reference_rejected(db: Session) -> None:
    ctx = _seed_org_context(db, "SELF")
    sheet = _make_sheet(db, ctx, "MAT-SELF")
    db.add(
        MaterialGenealogy(
            org_id=ctx["org_id"],
            parent_item_id=sheet.id,
            child_item_id=sheet.id,
            relationship_type="CUT_FROM",
            generation_depth=1,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_12_duplicate_active_serialized_product_installation_rejected(db: Session) -> None:
    ctx = _seed_org_context(db, "INST")
    part = _make_sheet(db, ctx, "MAT-COMP-1", shape_type="CUT_COMPONENT")
    p1 = Product(
        org_id=ctx["org_id"], code="PRD-001", name="Boiler A", product_type="Boiler"
    )
    p2 = Product(
        org_id=ctx["org_id"], code="PRD-002", name="Boiler B", product_type="Boiler"
    )
    db.add_all([p1, p2])
    db.flush()

    db.add(
        ProductAssignment(
            org_id=ctx["org_id"],
            product_id=p1.id,
            material_item_id=part.id,
            position_label="Shell 1",
            quantity=Decimal("1"),
            unit="pcs",
            is_serialized=True,
            status="INSTALLED",
            installed_at=datetime.now(UTC),
        )
    )
    db.flush()

    db.add(
        ProductAssignment(
            org_id=ctx["org_id"],
            product_id=p2.id,
            material_item_id=part.id,
            position_label="Shell 2",
            quantity=Decimal("1"),
            unit="pcs",
            is_serialized=True,
            status="INSTALLED",
            installed_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_13_certificate_and_document_links_integrity(db: Session) -> None:
    ctx = _seed_org_context(db, "DOC")
    doc = Document(
        org_id=ctx["org_id"],
        certificate_number="MTC-2026-001",
        document_type="MTC",
        original_filename="mtc_heat.pdf",
        storage_ref="orgs/demo/docs/uuid.pdf",
        file_size_bytes=128400,
        mime_type="application/pdf",
        checksum_sha256="a" * 64,
        verification_status="AWAITING_VERIFICATION",
    )
    db.add(doc)
    db.flush()

    link = DocumentLink(
        org_id=ctx["org_id"], document_id=doc.id, batch_id=ctx["batch_id"]
    )
    db.add(link)
    db.flush()

    # Zero targets or multiple targets must fail num_nonnulls() = 1.
    sheet = _make_sheet(db, ctx, "MAT-DOC")
    bad_link = DocumentLink(
        org_id=ctx["org_id"],
        document_id=doc.id,
        batch_id=ctx["batch_id"],
        material_item_id=sheet.id,
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(bad_link)
        db.flush()


@pytest.mark.integration
def test_14_inspection_record_integrity(db: Session) -> None:
    ctx = _seed_org_context(db, "INSP")
    sheet = _make_sheet(db, ctx, "MAT-INSP")
    insp1 = Inspection(
        org_id=ctx["org_id"],
        code="INS-000001",
        material_item_id=sheet.id,
        inspector_name="QA Engineer",
        inspection_date=date(2026, 12, 28),
        inspection_type="VISUAL",
        result="FAIL",
        remarks="Surface lamination defect",
    )
    db.add(insp1)
    db.flush()

    insp2 = Inspection(
        org_id=ctx["org_id"],
        code="INS-000002",
        material_item_id=sheet.id,
        inspector_name="QA Lead",
        inspection_date=date(2026, 12, 28),
        inspection_type="ULTRASONIC",
        result="PASS",
        supersedes_inspection_id=insp1.id,
    )
    db.add(insp2)
    db.flush()

    # Both targets set must fail CHECK num_nonnulls(...) = 1.
    bad = Inspection(
        org_id=ctx["org_id"],
        code="INS-000003",
        batch_id=ctx["batch_id"],
        material_item_id=sheet.id,
        inspection_date=date(2026, 12, 28),
        inspection_type="VISUAL",
        result="PASS",
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(bad)
        db.flush()


@pytest.mark.integration
def test_15_decimal_precision_preserved(db: Session) -> None:
    ctx = _seed_org_context(db, "DEC")
    sheet = _make_sheet(
        db,
        ctx,
        "MAT-DEC",
        length_mm=Decimal("2438.4125"),
        width_mm=Decimal("1219.2050"),
        thickness_mm=Decimal("12.7000"),
        area_mm2=Decimal("2972924.7563"),
        weight_kg=Decimal("296.3263"),
        density_snapshot=Decimal("7850.125"),
    )
    db.expire(sheet)
    reloaded = db.get(MaterialItem, sheet.id)
    assert reloaded is not None
    assert reloaded.length_mm == Decimal("2438.4125")
    assert reloaded.area_mm2 == Decimal("2972924.7563")
    assert reloaded.density_snapshot_kg_m3 == Decimal("7850.125")

    batch = db.get(MaterialBatch, ctx["batch_id"])
    assert batch is not None
    assert batch.purchase_cost == Decimal("68500.75")


@pytest.mark.integration
def test_16_stock_ledger_integrity_and_idempotency(db: Session) -> None:
    ctx = _seed_org_context(db, "LED")
    sheet = _make_sheet(db, ctx, "MAT-LED")
    tx_group = uuid.uuid4()

    entry = StockLedgerEntry(
        org_id=ctx["org_id"],
        tx_group_id=tx_group,
        material_item_id=sheet.id,
        source_bucket="EXTERNAL_IN",
        destination_bucket="AVAILABLE",
        quantity=Decimal("1.0000"),
        unit="pcs",
        reason="RECEIPT",
        idempotency_key="rcpt-001",
    )
    db.add(entry)
    db.flush()

    # Duplicate idempotency key must fail.
    dup = StockLedgerEntry(
        org_id=ctx["org_id"],
        tx_group_id=tx_group,
        material_item_id=sheet.id,
        source_bucket="EXTERNAL_IN",
        destination_bucket="AVAILABLE",
        quantity=Decimal("1.0000"),
        unit="pcs",
        reason="RECEIPT",
        idempotency_key="rcpt-001",
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(dup)
        db.flush()


@pytest.mark.integration
def test_16b_stock_bucket_conservation_check_enforced(db: Session) -> None:
    ctx = _seed_org_context(db, "CON")
    with pytest.raises(IntegrityError):
        _make_sheet(
            db,
            ctx,
            "MAT-UNBAL",
            tracking_mode="LOT_QUANTITY",
            original_qty=Decimal("100"),
            available_qty=Decimal("90"),
            unit="kg",
        )


@pytest.mark.integration
def test_17_foreign_key_deletion_restricted(db: Session) -> None:
    ctx = _seed_org_context(db, "DEL")
    _make_sheet(db, ctx, "MAT-KEEP")
    batch = db.get(MaterialBatch, ctx["batch_id"])
    assert batch is not None
    db.delete(batch)
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_18_legacy_material_code_preserved_and_qr_valid(db: Session) -> None:
    ctx = _seed_org_context(db, "LEG")
    sheet = _make_sheet(db, ctx, "MAT-000001", legacy_code="MAT-0001-A-01")
    qr = QRIdentifier(
        org_id=ctx["org_id"],
        code_format="QR",
        payload="TRACEROOT://MATERIAL/MAT-0001-A-01",
        legacy_payload="TRACEROOT://MATERIAL/MAT-0001-A-01",
        target_type="MATERIAL_ITEM",
        material_item_id=sheet.id,
    )
    db.add(qr)
    db.flush()
    assert sheet.legacy_code == "MAT-0001-A-01"

    # Zero QR targets must fail CHECK num_nonnulls(...) = 1.
    bad_qr = QRIdentifier(
        org_id=ctx["org_id"],
        code_format="DATA_MATRIX",
        payload="DM-ORPHAN",
        target_type="MATERIAL_ITEM",
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(bad_qr)
        db.flush()


@pytest.mark.integration
def test_19_audit_log_and_identifier_sequence(db: Session) -> None:
    ctx = _seed_org_context(db, "SEQ")
    seq = IdentifierSequence(
        org_id=ctx["org_id"], entity_key="material", prefix="MAT", next_value=1, padding=6
    )
    audit = AuditLog(
        org_id=ctx["org_id"],
        action="MATERIAL_REGISTERED",
        entity_type="material_item",
        request_id="req-audit-1",
        after_state={"code": "MAT-000001"},
    )
    db.add_all([seq, audit])
    db.flush()

    bad_seq = IdentifierSequence(
        org_id=ctx["org_id"], entity_key="batch", prefix="BAT", next_value=0, padding=6
    )
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(bad_seq)
        db.flush()


@pytest.mark.integration
def test_20_product_instance_and_assembly_self_parent_rejected(db: Session) -> None:
    ctx = _seed_org_context(db, "ASM")
    prod = Product(
        org_id=ctx["org_id"], code="PRD-A1", name="Vessel", product_type="Pressure Vessel"
    )
    db.add(prod)
    db.flush()
    inst = ProductInstance(
        org_id=ctx["org_id"], product_id=prod.id, serial_number="PV-2026-001"
    )
    asm = Assembly(org_id=ctx["org_id"], product_id=prod.id, code="ASM-01", name="Shell")
    db.add_all([inst, asm])
    db.flush()

    asm.parent_assembly_id = asm.id
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.integration
def test_21_ready_endpoint_200_after_migration_0002() -> None:
    url = _get_test_db_url()
    live_app = create_app(Settings(environment="test", database_url=url))
    with TestClient(live_app) as client:
        resp = client.get("/api/v1/ready")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ready"
    assert data["database"]["current_revision"] == "0015_dispatch_fulfillments"
    assert data["database"]["expected_revision"] == "0015_dispatch_fulfillments"


@pytest.mark.integration
def test_22_cross_org_genealogy_parent_and_child_rejected(db: Session) -> None:
    ctx_a = _seed_org_context(db, "GA")
    ctx_b = _seed_org_context(db, "GB")
    sheet_a = _make_sheet(db, ctx_a, "MAT-GA")
    sheet_b = _make_sheet(db, ctx_b, "MAT-GB")

    # Parent in Org A, edge & child in Org B -> must fail.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            MaterialGenealogy(
                org_id=ctx_b["org_id"],
                parent_item_id=sheet_a.id,
                child_item_id=sheet_b.id,
                relationship_type="CUT_FROM",
                generation_depth=1,
            )
        )
        db.flush()

    # Parent in Org A, child in Org B, edge in Org A -> must fail.
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            MaterialGenealogy(
                org_id=ctx_a["org_id"],
                parent_item_id=sheet_a.id,
                child_item_id=sheet_b.id,
                relationship_type="CUT_FROM",
                generation_depth=1,
            )
        )
        db.flush()


@pytest.mark.integration
def test_23_cross_org_cutting_input_and_output_rejected(db: Session) -> None:
    ctx_a = _seed_org_context(db, "CA")
    ctx_b = _seed_org_context(db, "CB")
    sheet_b = _make_sheet(db, ctx_b, "MAT-CB")
    op_a = CuttingOperation(
        org_id=ctx_a["org_id"],
        code="CUT-CA-1",
        status="PLANNED",
        cutting_method="LASER",
    )
    db.add(op_a)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            CuttingInput(
                org_id=ctx_a["org_id"],
                cutting_operation_id=op_a.id,
                material_item_id=sheet_b.id,
                consumed_qty=Decimal("1"),
                unit="pcs",
            )
        )
        db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            CuttingOutput(
                org_id=ctx_a["org_id"],
                cutting_operation_id=op_a.id,
                material_item_id=sheet_b.id,
                output_class="FINISHED_COMPONENT",
                quantity=Decimal("1"),
                unit="pcs",
            )
        )
        db.flush()


@pytest.mark.integration
def test_24_append_only_triggers_block_update_and_delete(db: Session) -> None:
    ctx = _seed_org_context(db, "IMM")
    audit = AuditLog(
        org_id=ctx["org_id"],
        action="IMMUTABILITY_TEST",
        entity_type="test",
    )
    db.add(audit)
    db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        audit.action = "TAMPERED"
        db.flush()

    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(audit)
        db.flush()

    insp = Inspection(
        org_id=ctx["org_id"],
        code="INS-IMM-1",
        batch_id=ctx["batch_id"],
        inspection_date=date(2026, 12, 28),
        inspection_type="VISUAL",
        result="PASS",
    )
    db.add(insp)
    db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        insp.result = "FAIL"
        db.flush()
