"""Phase 1E.4B integration & regression tests against isolated traceroot_test DB."""

from __future__ import annotations

import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.models.cutting import CuttingOutput
from app.models.inventory_ops import MaterialLocationBalance
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem
from app.models.organization import Organization, User
from app.models.party import Supplier
from app.models.product import BomItem, BomRevision
from app.models.quality import Inspection, NonConformanceReport
from app.schemas.assembly import (
    BomItemInput,
    CreateAssemblyWorkOrderRequest,
    CreateBomRevisionRequest,
    CreateProductRequest,
    InspectProductInstanceRequest,
    InstallComponentRequest,
    ReplaceComponentRequest,
    UpdateBomRevisionRequest,
)
from app.schemas.cutting import (
    CompleteCuttingRequest,
    CreateCuttingOperationRequest,
    PlannedPartInput,
)
from app.schemas.traceability import RecallImpactRequest
from app.services.assembly_service import (
    approve_assembly_work_order,
    approve_bom_revision,
    check_bom_availability,
    clone_bom_revision,
    compare_bom_revisions,
    create_assembly_work_order,
    create_bom_revision,
    create_product,
    get_assembly_visualization,
    get_product_instance,
    inspect_product_instance,
    install_component,
    list_assignment_history,
    mark_ready_for_dispatch,
    replace_component,
    update_bom_revision,
)
from app.services.auth_service import AuthError
from app.services.cutting_geometry import (
    KERF_MODEL_NAME,
    PARTITION_TOLERANCE_MM2,
    build_sheet_polygon,
    validate_cutting_layout,
)
from app.services.cutting_service import (
    approve_cutting_operation,
    complete_cutting_operation,
    create_cutting_operation,
    diagnose_cutting_operations,
)
from app.services.genealogy_service import analyse_recall_impact
from app.services.sequence_service import allocate_code
from sqlalchemy import create_engine, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker


@pytest.fixture()
def db_session():
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    engine = create_engine(url, pool_pre_ping=True)
    sess_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    sess = sess_factory()
    try:
        yield sess
    finally:
        sess.rollback()
        sess.close()
        engine.dispose()


def _make_factory_fixture(db_session):
    """Create a disposable isolated org, admin user, grades, warehouse, location & supplier."""
    tag = uuid.uuid4().hex[:6].upper()
    org = Organization(
        code=f"T4B-{tag}",
        name=f"Test Factory {tag}",
        currency="INR",
        timezone="Asia/Kolkata",
    )
    user = User(
        full_name="Test Engineer",
        email=f"eng-{tag.lower()}@example.invalid",
        password_hash="not-used-in-service-tests",
        account_status="ACTIVE",
    )
    db_session.add_all([org, user])
    db_session.flush()

    sup = Supplier(
        org_id=org.id,
        code=allocate_code(db_session, org_id=org.id, entity_key="supplier"),
        company_name="Sample Test Supplier",
    )
    grade_ss = MaterialGrade(
        org_id=org.id,
        code=allocate_code(db_session, org_id=org.id, entity_key="grade"),
        material_family="STAINLESS_STEEL",
        grade_name="SS 304",
        density_kg_m3=Decimal("7930"),
    )
    grade_ms = MaterialGrade(
        org_id=org.id,
        code=allocate_code(db_session, org_id=org.id, entity_key="grade"),
        material_family="MILD_STEEL",
        grade_name="Mild Steel IS 2062",
        density_kg_m3=Decimal("7850"),
    )
    wh = Warehouse(
        org_id=org.id,
        code=allocate_code(db_session, org_id=org.id, entity_key="warehouse"),
        name="Main Store",
    )
    db_session.add_all([sup, grade_ss, grade_ms, wh])
    db_session.flush()

    loc = StorageLocation(
        org_id=org.id,
        warehouse_id=wh.id,
        code=allocate_code(db_session, org_id=org.id, entity_key="location"),
        name="Rack A1",
        location_type="RACK",
    )
    q_loc = StorageLocation(
        org_id=org.id,
        warehouse_id=wh.id,
        code=allocate_code(db_session, org_id=org.id, entity_key="location"),
        name="Quarantine Zone",
        location_type="QUARANTINE",
    )
    db_session.add_all([loc, q_loc])
    db_session.flush()
    return org, user, sup, grade_ss, grade_ms, wh, loc, q_loc


def _make_item(
    db_session,
    *,
    org_id,
    grade_id,
    supplier_id,
    wh_id,
    loc_id,
    total_cost: Decimal | None = Decimal("1000.00"),
    quality: str = "PASSED",
    shape: str = "RECTANGULAR_SHEET",
    length_mm: Decimal = Decimal("500"),
    width_mm: Decimal = Decimal("300"),
    thickness_mm: Decimal = Decimal("3"),
    is_demo: bool = False,
):
    b = MaterialBatch(
        org_id=org_id,
        code=allocate_code(db_session, org_id=org_id, entity_key="batch"),
        supplier_id=supplier_id,
        material_grade_id=grade_id,
        heat_number=f"HT-{uuid.uuid4().hex[:6].upper()}",
        received_date=date(2026, 12, 29),
        original_quantity=Decimal("1"),
        unit="pcs",
        purchase_cost=total_cost,
        quality_disposition=quality,
    )
    db_session.add(b)
    db_session.flush()
    area = length_mm * width_mm
    item = MaterialItem(
        org_id=org_id,
        code=allocate_code(db_session, org_id=org_id, entity_key="material"),
        batch_id=b.id,
        material_grade_id=grade_id,
        description="Test Plate",
        material_category="SHEET",
        shape_type=shape,
        tracking_mode="SERIALIZED",
        creation_source="GOODS_RECEIPT",
        length_mm=length_mm,
        width_mm=width_mm,
        thickness_mm=thickness_mm,
        area_mm2=area,
        area_provenance="CALCULATED_FORMULA",
        volume_mm3=area * thickness_mm,
        calculated_weight_kg=(
            area * thickness_mm * Decimal("7930") / Decimal("1000000000")
        ).quantize(Decimal("0.0001")),
        density_snapshot_kg_m3=Decimal("7930"),
        unit_cost=total_cost,
        total_cost=total_cost,
        warehouse_id=wh_id,
        storage_location_id=loc_id,
        original_qty=Decimal("1"),
        available_qty=Decimal("1"),
        unit="pcs",
        status="AVAILABLE",
        quality_disposition=quality,
        is_demo=is_demo,
    )
    db_session.add(item)
    db_session.flush()
    db_session.add(
        MaterialLocationBalance(
            org_id=org_id,
            material_item_id=item.id,
            warehouse_id=wh_id,
            storage_location_id=loc_id,
            available_qty=Decimal("1"),
            unit="pcs",
        )
    )
    db_session.commit()
    return item, b


def test_cutting_circle_area_discrepancy_eliminated():
    """Reproduces the 2500×1250 + 3×Ø420 circle case and verifies exact partition balance."""
    sheet = build_sheet_polygon(shape_type="RECTANGULAR_SHEET", length_mm=2500, width_mm=1250)
    placements = [
        {"name": "Circle A", "shape_type": "CIRCLE", "x_mm": 20, "y_mm": 20, "diameter_mm": 420},
        {"name": "Circle B", "shape_type": "CIRCLE", "x_mm": 460, "y_mm": 20, "diameter_mm": 420},
        {"name": "Circle C", "shape_type": "CIRCLE", "x_mm": 900, "y_mm": 20, "diameter_mm": 420},
    ]
    res = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=placements,
        edge_margin_mm=10,
        part_spacing_mm=8,
        kerf_width_mm=1.5,
    )
    assert res.valid is True
    assert res.errors == []
    assert abs(res.discrepancy_area_mm2) <= PARTITION_TOLERANCE_MM2
    assert res.discrepancy_area_mm2 == Decimal("0.0000")
    assert abs(res.approximation_delta_mm2) < Decimal("10.0")  # previously 667.3427 mm²!
    assert len(res.warnings) == 1
    assert "approximation delta" in res.warnings[0].lower()
    assert res.kerf_model == KERF_MODEL_NAME

    # Ring with internal hole + rotated rectangle
    mix = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "Flange Ring",
                "shape_type": "RING",
                "x_mm": 40,
                "y_mm": 40,
                "diameter_mm": 300,
                "inner_diameter_mm": 160,
            },
            {
                "name": "Rot Plate",
                "shape_type": "RECTANGLE",
                "x_mm": 420,
                "y_mm": 40,
                "length_mm": 300,
                "width_mm": 120,
                "rotation_deg": 30,
            },
        ],
        edge_margin_mm=10,
        part_spacing_mm=8,
        kerf_width_mm=1.5,
    )
    assert mix.valid is True
    assert mix.discrepancy_area_mm2 == Decimal("0.0000")

    # Narrow gap violating spacing+kerf fails explicitly
    narrow = validate_cutting_layout(
        sheet_polygon=sheet,
        placements=[
            {
                "name": "A",
                "shape_type": "RECTANGLE",
                "x_mm": 20,
                "y_mm": 20,
                "length_mm": 100,
                "width_mm": 100,
            },
            {
                "name": "B",
                "shape_type": "RECTANGLE",
                "x_mm": 125,
                "y_mm": 20,
                "length_mm": 100,
                "width_mm": 100,
            },
        ],
        edge_margin_mm=10,
        part_spacing_mm=8,
        kerf_width_mm=1.5,
    )
    assert narrow.valid is False
    assert any("Insufficient spacing" in e for e in narrow.errors)


def test_cutting_unknown_cost_preserved_not_zero(db_session):
    """Unknown input cost (None) must stay None on all cutting outputs & remnants."""
    org, user, sup, grade_ss, _, wh, loc, _ = _make_factory_fixture(db_session)
    sheet_unknown, _ = _make_item(
        db_session,
        org_id=org.id,
        grade_id=grade_ss.id,
        supplier_id=sup.id,
        wh_id=wh.id,
        loc_id=loc.id,
        total_cost=None,
        length_mm=Decimal("1000"),
        width_mm=Decimal("800"),
    )
    op = create_cutting_operation(
        db_session,
        org_id=org.id,
        actor_user_id=user.id,
        payload=CreateCuttingOperationRequest(
            title="Unknown Cost Test Cut",
            input_material_item_id=sheet_unknown.id,
            cutting_method="LASER",
            kerf_width_mm=Decimal("1.5"),
            edge_margin_mm=Decimal("10"),
            part_spacing_mm=Decimal("5"),
            placements=[
                PlannedPartInput(
                    name="Disc A", shape_type="CIRCLE", x_mm=20, y_mm=20, diameter_mm=300
                ),
            ],
        ),
        can_read_financial=True,
        request_id="req-unk-1",
    )
    op = approve_cutting_operation(
        db_session, org_id=org.id, op_id=op.id, actor_user_id=user.id,
        can_read_financial=True, request_id="req-unk-2",
    )
    op = complete_cutting_operation(
        db_session,
        org_id=org.id,
        op_id=op.id,
        actor_user_id=user.id,
        payload=CompleteCuttingRequest(
            idempotency_key=f"cut-unk-{uuid.uuid4().hex}",
            expected_version=op.version,
            component_warehouse_id=wh.id,
            component_location_id=loc.id,
        ),
        can_read_financial=True,
        request_id="req-unk-3",
    )
    outs = list(
        db_session.scalars(
            select(CuttingOutput).where(CuttingOutput.cutting_operation_id == op.id)
        ).all()
    )
    assert len(outs) >= 2
    for o in outs:
        assert o.allocated_cost_inr is None
        if o.material_item_id is not None:
            mi = db_session.get(MaterialItem, o.material_item_id)
            assert mi is not None and mi.total_cost is None

    diag = diagnose_cutting_operations(db_session, org_id=org.id)
    assert diag.total_completed_checked == 1
    assert diag.items[0].unknown_input_cost_coerced_to_zero is False
    assert diag.items[0].diagnostic_status in {"OK", "CURVE_APPROX_NOTICE"}


def test_bom_versioning_immutability_and_cycle_prevention(db_session):
    """Approved BOM is immutable; cloning creates Rev 2; DB trigger blocks multi-level cycles."""
    org, user, _, grade_ss, grade_ms, _, _, _ = _make_factory_fixture(db_session)
    prod_a = create_product(
        db_session,
        org_id=org.id,
        actor_user_id=user.id,
        payload=CreateProductRequest(name="Main Frame", product_type="ASSEMBLY"),
    )
    prod_b = create_product(
        db_session,
        org_id=org.id,
        actor_user_id=user.id,
        payload=CreateProductRequest(name="Sub Bracket", product_type="SUBASSEMBLY"),
    )
    rev1 = create_bom_revision(
        db_session,
        org_id=org.id,
        actor_user_id=user.id,
        payload=CreateBomRevisionRequest(
            product_id=prod_a.id,
            items=[
                BomItemInput(
                    component_name="Base Plate",
                    component_ref="BP-01",
                    required_qty=Decimal("1"),
                    unit="pcs",
                    material_grade_id=grade_ss.id,
                ),
                BomItemInput(
                    component_name="Sub Bracket Unit",
                    component_ref="SB-01",
                    required_qty=Decimal("1"),
                    unit="pcs",
                    sub_product_id=prod_b.id,
                ),
            ],
        ),
    )
    rev1 = approve_bom_revision(
        db_session, org_id=org.id, bom_id=rev1.id, actor_user_id=user.id
    )
    assert rev1.status == "APPROVED"

    # Editing approved BOM is blocked
    with pytest.raises(AuthError) as exc:
        update_bom_revision(
            db_session,
            org_id=org.id,
            bom_id=rev1.id,
            actor_user_id=user.id,
            payload=UpdateBomRevisionRequest(expected_version=rev1.version, notes="mutate"),
        )
    assert exc.value.code == "BOM_IMMUTABLE"

    # Transitive cycle B -> A rejected by DB trigger trg_bom_prevent_cycle
    rev_b = create_bom_revision(
        db_session,
        org_id=org.id,
        actor_user_id=user.id,
        payload=CreateBomRevisionRequest(product_id=prod_b.id, items=[]),
    )
    with pytest.raises((AuthError, DBAPIError)):
        db_session.add(
            BomItem(
                org_id=org.id,
                bom_revision_id=rev_b.id,
                line_number=1,
                component_name="Illegal Loop",
                required_qty=Decimal("1"),
                unit="pcs",
                sub_product_id=prod_a.id,
            )
        )
        db_session.flush()
    db_session.rollback()

    # Clone & approve Rev 2 supersedes Rev 1; compare reports diff
    rev2 = clone_bom_revision(db_session, org_id=org.id, bom_id=rev1.id, actor_user_id=user.id)
    rev2 = update_bom_revision(
        db_session,
        org_id=org.id,
        bom_id=rev2.id,
        actor_user_id=user.id,
        payload=UpdateBomRevisionRequest(
            expected_version=rev2.version,
            items=[
                BomItemInput(
                    component_name="Base Plate",
                    component_ref="BP-01",
                    required_qty=Decimal("2"),
                    unit="pcs",
                    material_grade_id=grade_ms.id,
                ),
            ],
        ),
    )
    rev2 = approve_bom_revision(db_session, org_id=org.id, bom_id=rev2.id, actor_user_id=user.id)
    refreshed_1 = db_session.get(BomRevision, rev1.id)
    assert refreshed_1 is not None and refreshed_1.status == "SUPERSEDED"
    cmp = compare_bom_revisions(db_session, org_id=org.id, bom_a_id=rev1.id, bom_b_id=rev2.id)
    changes = {line.key: line.change_type for line in cmp.lines}
    assert changes["BP-01"] == "MODIFIED"
    assert changes["SB-01"] == "REMOVED"


def test_assembly_lifecycle_install_replace_quarantine_inspection_and_recall(db_session):
    """End-to-end test: shortage, no auto-sub, install idempotency, partial cost,
    replace→quarantine, re-inspection gate, NCR block, visualization, and recall impact."""
    org, user, sup, grade_ss, grade_ms, wh, loc, q_loc = _make_factory_fixture(db_session)

    part_ss_1, batch_1 = _make_item(
        db_session, org_id=org.id, grade_id=grade_ss.id, supplier_id=sup.id,
        wh_id=wh.id, loc_id=loc.id, total_cost=Decimal("1000.00"),
    )
    part_ss_2, _ = _make_item(
        db_session, org_id=org.id, grade_id=grade_ss.id, supplier_id=sup.id,
        wh_id=wh.id, loc_id=loc.id, total_cost=Decimal("1200.00"),
    )
    part_unknown, _ = _make_item(
        db_session, org_id=org.id, grade_id=grade_ms.id, supplier_id=sup.id,
        wh_id=wh.id, loc_id=loc.id, total_cost=None,
    )
    part_hold, _ = _make_item(
        db_session, org_id=org.id, grade_id=grade_ss.id, supplier_id=sup.id,
        wh_id=wh.id, loc_id=loc.id, quality="ON_HOLD",
    )

    prod = create_product(
        db_session, org_id=org.id, actor_user_id=user.id,
        payload=CreateProductRequest(name="Pump Mount Assembly", product_type="ASSEMBLY"),
    )
    bom = create_bom_revision(
        db_session, org_id=org.id, actor_user_id=user.id,
        payload=CreateBomRevisionRequest(
            product_id=prod.id,
            items=[
                BomItemInput(
                    component_name="SS Flange Plate", component_ref="FP-01",
                    required_qty=Decimal("1"), unit="pcs", material_grade_id=grade_ss.id,
                    shape_type="RECTANGLE", required_length_mm=Decimal("500"),
                    required_width_mm=Decimal("300"),
                ),
                BomItemInput(
                    component_name="MS Base Frame", component_ref="BF-01",
                    required_qty=Decimal("1"), unit="pcs", material_grade_id=grade_ms.id,
                    shape_type="RECTANGLE", required_length_mm=Decimal("500"),
                    required_width_mm=Decimal("300"),
                ),
            ],
        ),
    )
    bom = approve_bom_revision(db_session, org_id=org.id, bom_id=bom.id, actor_user_id=user.id)

    # Shortage check for 3 units shows shortage (only 2 PASSED SS plates available)
    avail = check_bom_availability(db_session, org_id=org.id, bom_id=bom.id, target_quantity=3)
    assert avail.all_required_available is False
    assert avail.shortage_line_count == 2

    wo = create_assembly_work_order(
        db_session, org_id=org.id, actor_user_id=user.id,
        payload=CreateAssemblyWorkOrderRequest(
            product_id=prod.id, bom_revision_id=bom.id, target_quantity=2,
        ),
        can_read_financial=True,
    )
    wo = approve_assembly_work_order(
        db_session, org_id=org.id, wo_id=wo.id, actor_user_id=user.id, can_read_financial=True
    )
    inst1, inst2 = wo.instances[0], wo.instances[1]

    # Planning never consumed inventory
    assert db_session.get(MaterialItem, part_ss_1.id).available_qty == Decimal("1")

    # Reject ON_HOLD part & wrong grade (no auto-substitution)
    with pytest.raises(AuthError) as e_hold:
        install_component(
            db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
            payload=InstallComponentRequest(
                material_item_id=part_hold.id, bom_item_id=bom.items[0].id,
                position_label="Top Flange", idempotency_key=f"ih-{uuid.uuid4().hex}",
                expected_item_version=part_hold.version, expected_instance_version=inst1.version,
            ),
            can_read_financial=True,
        )
    assert e_hold.value.code == "COMPONENT_INCOMPATIBLE"

    # Install part_ss_1 (known 1000.00) with idempotency replay
    ikey = f"inst-{uuid.uuid4().hex}"
    inst1 = install_component(
        db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
        payload=InstallComponentRequest(
            material_item_id=part_ss_1.id, bom_item_id=bom.items[0].id,
            position_label="Top Flange", idempotency_key=ikey,
            expected_item_version=part_ss_1.version, expected_instance_version=inst1.version,
        ),
        can_read_financial=True,
    )
    replay = install_component(
        db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
        payload=InstallComponentRequest(
            material_item_id=part_ss_1.id, bom_item_id=bom.items[0].id,
            position_label="Top Flange", idempotency_key=ikey,
            expected_item_version=1, expected_instance_version=1,
        ),
        can_read_financial=True,
    )
    assert replay.active_component_count == 1

    # Double install serialized component into inst2 fails
    with pytest.raises(AuthError):
        install_component(
            db_session, org_id=org.id, instance_id=inst2.id, actor_user_id=user.id,
            payload=InstallComponentRequest(
                material_item_id=part_ss_1.id, bom_item_id=bom.items[0].id,
                position_label="Top Flange", idempotency_key=f"dbl-{uuid.uuid4().hex}",
                expected_item_version=db_session.get(MaterialItem, part_ss_1.id).version,
                expected_instance_version=inst2.version,
            ),
            can_read_financial=True,
        )

    # Install part_unknown (cost=None) -> cost_status MUST be PARTIAL!
    inst1 = install_component(
        db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
        payload=InstallComponentRequest(
            material_item_id=part_unknown.id, bom_item_id=bom.items[1].id,
            position_label="Base Frame", idempotency_key=f"uk-{uuid.uuid4().hex}",
            expected_item_version=part_unknown.version, expected_instance_version=inst1.version,
        ),
        can_read_financial=True,
    )
    assert inst1.cost_summary is not None
    assert inst1.cost_summary.cost_status == "PARTIAL"
    assert inst1.cost_summary.known_material_cost_inr == "1000.00"
    assert inst1.cost_summary.components_with_unknown_cost == 1

    # Redacted when financial.read is False
    inst_no_fin = get_product_instance(
        db_session, org_id=org.id, instance_id=inst1.id, can_read_financial=False
    )
    assert inst_no_fin.cost_summary is None
    assert all(a.total_cost_snapshot is None for a in inst_no_fin.assignments)

    # Final inspection PASS -> READY_FOR_DISPATCH
    inst1 = inspect_product_instance(
        db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
        payload=InspectProductInstanceRequest(decision="PASS", remarks="OK"),
        can_read_financial=True,
    )
    inst1 = mark_ready_for_dispatch(
        db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
        can_read_financial=True,
    )
    assert inst1.status == "READY_FOR_DISPATCH"

    # Replace part_ss_1 with part_ss_2 -> old goes to QUARANTINE & unit reverts to INSPECTION
    asg_ss1 = next(a for a in inst1.assignments if a.material_item_id == part_ss_1.id)
    inst1 = replace_component(
        db_session, org_id=org.id, instance_id=inst1.id, assignment_id=asg_ss1.id,
        actor_user_id=user.id,
        payload=ReplaceComponentRequest(
            new_material_item_id=part_ss_2.id,
            reason="Edge burrs found during pre-dispatch check",
            quarantine_location_id=q_loc.id,
            expected_assignment_version=asg_ss1.version,
            expected_new_item_version=part_ss_2.version,
            expected_instance_version=inst1.version,
            idempotency_key=f"rep-{uuid.uuid4().hex}",
        ),
        can_read_financial=True,
    )
    assert inst1.status == "INSPECTION"
    assert inst1.quality_disposition == "PENDING"
    old_item = db_session.get(MaterialItem, part_ss_1.id)
    assert old_item is not None and old_item.status == "QUARANTINED"
    assert old_item.quarantined_qty == Decimal("1")
    assert old_item.available_qty == Decimal("0")
    assert (
        db_session.scalar(
            select(Inspection).where(
                Inspection.material_item_id == part_ss_1.id,
                Inspection.inspection_type == "RETURN_INSPECTION",
                Inspection.result == "PENDING",
            )
        )
        is not None
    )

    hist = list_assignment_history(db_session, org_id=org.id, instance_id=inst1.id)
    assert any(
        h.to_status == "REMOVED" and h.replaced_by_material_code == part_ss_2.code for h in hist
    )

    # Open blocking NCR prevents ready-for-dispatch even after re-inspection PASS
    inst1 = inspect_product_instance(
        db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
        payload=InspectProductInstanceRequest(decision="PASS", remarks="Re-inspected OK"),
        can_read_financial=True,
    )
    db_session.add(
        NonConformanceReport(
            org_id=org.id,
            code=allocate_code(db_session, org_id=org.id, entity_key="ncr"),
            product_instance_id=inst1.id,
            problem_category="COSMETIC",
            description="Weld discoloration review pending",
            severity="MEDIUM",
            blocks_production=True,
            status="OPEN",
        )
    )
    db_session.commit()
    with pytest.raises(AuthError) as e_ncr:
        mark_ready_for_dispatch(
            db_session, org_id=org.id, instance_id=inst1.id, actor_user_id=user.id,
            can_read_financial=True,
        )
    assert e_ncr.value.code == "BLOCKING_NCR_OPEN"

    # Visualization returns BOM tree, graph & 2D schematic with explicit non-CAD disclaimer
    viz = get_assembly_visualization(db_session, org_id=org.id, instance_id=inst1.id)
    assert len(viz.bom_tree) == 2
    assert len(viz.schematic_parts) == 2
    assert "NOT a 3D CAD" in viz.disclaimer

    # Recall impact on batch_1 reports historical REMOVED component (is_current=False)
    recall = analyse_recall_impact(
        db_session,
        org_id=org.id,
        payload=RecallImpactRequest(source_type="MATERIAL_BATCH", source_id=batch_1.id),
        can_read_financial=False,
        can_read_docs=False,
    )
    assert len(recall.affected_products) == 1
    assert recall.affected_products[0].assignment_status == "REMOVED"
    assert recall.affected_products[0].is_current is False

    # Cross-org isolation: unknown org gets 404
    other_org = Organization(code=f"OT-{uuid.uuid4().hex[:5]}", name="Other Org", currency="INR")
    db_session.add(other_org)
    db_session.commit()
    with pytest.raises(AuthError) as e_org:
        get_product_instance(
            db_session, org_id=other_org.id, instance_id=inst1.id, can_read_financial=True
        )
    assert e_org.value.status_code == 404


def test_dispatch_blocked_and_existing_ready_flagged_on_component_or_batch_hold(db_session):
    """Verify:
    1. A unit cannot become READY_FOR_DISPATCH if an installed component is placed ON_HOLD.
    2. A unit cannot become READY_FOR_DISPATCH if an installed component's source batch is ON_HOLD
       or has an open blocking NCR.
    3. An ALREADY READY_FOR_DISPATCH unit is flagged (dispatch_hold_flagged=True) without
       rewriting its historical ready_for_dispatch_at timestamp when its source batch is held.
    """
    org, user, sup, grade_ss, _, wh, loc, _ = _make_factory_fixture(db_session)
    comp_a, batch_a = _make_item(
        db_session, org_id=org.id, grade_id=grade_ss.id, supplier_id=sup.id,
        wh_id=wh.id, loc_id=loc.id, total_cost=Decimal("900.00"),
    )
    comp_b, batch_b = _make_item(
        db_session, org_id=org.id, grade_id=grade_ss.id, supplier_id=sup.id,
        wh_id=wh.id, loc_id=loc.id, total_cost=Decimal("950.00"),
    )
    prod = create_product(
        db_session, org_id=org.id, actor_user_id=user.id,
        payload=CreateProductRequest(name="Hold Gate Valve Mount", product_type="ASSEMBLY"),
    )
    bom = create_bom_revision(
        db_session, org_id=org.id, actor_user_id=user.id,
        payload=CreateBomRevisionRequest(
            product_id=prod.id,
            items=[
                BomItemInput(
                    component_name="Main Flange", component_ref="MF-01",
                    required_qty=Decimal("1"), unit="pcs", material_grade_id=grade_ss.id,
                )
            ],
        ),
    )
    bom = approve_bom_revision(db_session, org_id=org.id, bom_id=bom.id, actor_user_id=user.id)
    wo = create_assembly_work_order(
        db_session, org_id=org.id, actor_user_id=user.id,
        payload=CreateAssemblyWorkOrderRequest(
            product_id=prod.id, bom_revision_id=bom.id, target_quantity=2,
        ),
        can_read_financial=True,
    )
    wo = approve_assembly_work_order(
        db_session, org_id=org.id, wo_id=wo.id, actor_user_id=user.id, can_read_financial=True
    )
    inst_pending, inst_ready = wo.instances[0], wo.instances[1]

    # Install comp_a into inst_pending and pass final inspection
    inst_pending = install_component(
        db_session, org_id=org.id, instance_id=inst_pending.id, actor_user_id=user.id,
        payload=InstallComponentRequest(
            material_item_id=comp_a.id, bom_item_id=bom.items[0].id,
            position_label="Top", idempotency_key=f"h1-{uuid.uuid4().hex}",
            expected_item_version=comp_a.version, expected_instance_version=inst_pending.version,
        ),
        can_read_financial=True,
    )
    inst_pending = inspect_product_instance(
        db_session, org_id=org.id, instance_id=inst_pending.id, actor_user_id=user.id,
        payload=InspectProductInstanceRequest(decision="PASS", remarks="OK"),
        can_read_financial=True,
    )

    # (a) Put installed component ON_HOLD -> blocks READY_FOR_DISPATCH
    ca_row = db_session.get(MaterialItem, comp_a.id)
    assert ca_row is not None
    ca_row.quality_disposition = "ON_HOLD"
    db_session.commit()
    with pytest.raises(AuthError) as e_item_hold:
        mark_ready_for_dispatch(
            db_session, org_id=org.id, instance_id=inst_pending.id, actor_user_id=user.id,
            can_read_financial=True,
        )
    assert e_item_hold.value.code == "INSTALLED_COMPONENT_ON_HOLD"

    # (b) Restore component PASSED, put source batch ON_HOLD -> STILL blocks READY_FOR_DISPATCH
    ca_row.quality_disposition = "PASSED"
    ba_row = db_session.get(MaterialBatch, batch_a.id)
    assert ba_row is not None
    ba_row.quality_disposition = "ON_HOLD"
    db_session.commit()
    with pytest.raises(AuthError) as e_batch_hold:
        mark_ready_for_dispatch(
            db_session, org_id=org.id, instance_id=inst_pending.id, actor_user_id=user.id,
            can_read_financial=True,
        )
    assert e_batch_hold.value.code == "INSTALLED_COMPONENT_ON_HOLD"
    assert batch_a.code in e_batch_hold.value.message

    # (c) Restore batch PASSED, open blocking NCR on source batch -> blocks READY_FOR_DISPATCH
    ba_row.quality_disposition = "PASSED"
    db_session.add(
        NonConformanceReport(
            org_id=org.id,
            code=allocate_code(db_session, org_id=org.id, entity_key="ncr"),
            batch_id=batch_a.id,
            problem_category="CHEMISTRY",
            description="Batch MTC variance under review",
            severity="HIGH",
            blocks_production=True,
            status="OPEN",
        )
    )
    db_session.commit()
    with pytest.raises(AuthError) as e_batch_ncr:
        mark_ready_for_dispatch(
            db_session, org_id=org.id, instance_id=inst_pending.id, actor_user_id=user.id,
            can_read_financial=True,
        )
    assert e_batch_ncr.value.code == "BLOCKING_NCR_OPEN"

    # (d) Already READY_FOR_DISPATCH unit -> subsequently hold source batch -> flagged cleanly
    inst_ready = install_component(
        db_session, org_id=org.id, instance_id=inst_ready.id, actor_user_id=user.id,
        payload=InstallComponentRequest(
            material_item_id=comp_b.id, bom_item_id=bom.items[0].id,
            position_label="Top", idempotency_key=f"h2-{uuid.uuid4().hex}",
            expected_item_version=comp_b.version, expected_instance_version=inst_ready.version,
        ),
        can_read_financial=True,
    )
    inst_ready = inspect_product_instance(
        db_session, org_id=org.id, instance_id=inst_ready.id, actor_user_id=user.id,
        payload=InspectProductInstanceRequest(decision="PASS", remarks="OK"),
        can_read_financial=True,
    )
    inst_ready = mark_ready_for_dispatch(
        db_session, org_id=org.id, instance_id=inst_ready.id, actor_user_id=user.id,
        can_read_financial=True,
    )
    original_ts = inst_ready.ready_for_dispatch_at
    assert inst_ready.status == "READY_FOR_DISPATCH"
    assert inst_ready.dispatch_hold_flagged is False

    bb_row = db_session.get(MaterialBatch, batch_b.id)
    assert bb_row is not None
    bb_row.quality_disposition = "ON_HOLD"
    db_session.commit()

    flagged = get_product_instance(
        db_session, org_id=org.id, instance_id=inst_ready.id, can_read_financial=True
    )
    assert flagged.status == "READY_FOR_DISPATCH"
    assert flagged.ready_for_dispatch_at == original_ts
    assert flagged.dispatch_hold_flagged is True
    assert flagged.dispatch_blocked is True
    assert flagged.held_component_count == 1
    assert any(
        batch_b.code in w and batch_b.heat_number in w for w in flagged.held_component_warnings
    )
