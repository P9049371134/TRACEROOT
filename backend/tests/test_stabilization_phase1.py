"""Stabilization regression tests for Phase 1 integrity, Phase 3 seeder, and concurrency."""

from __future__ import annotations

import os
import tempfile
import threading
import uuid
from datetime import date
from decimal import Decimal

import pytest
from app.cli.seed_connected_scenario import seed_connected_scenario
from app.models.inventory_ops import QuarantineLot
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialItem
from app.models.organization import Organization, OrganizationMembership, Role, RoleAssignment, User
from app.models.party import Supplier
from app.models.product import ProductAssignment, ProductInstance
from app.schemas.assembly import (
    BomItemInput,
    CreateAssemblyWorkOrderRequest,
    CreateBomRevisionRequest,
    CreateProductRequest,
    InstallComponentRequest,
    RemoveComponentRequest,
)
from app.schemas.inventory_ops import (
    IssueMaterialRequest,
    RecordInspectionRequest,
    ReleaseReservationRequest,
    ReserveMaterialRequest,
    ReturnMaterialRequest,
    ReverseTransactionRequest,
    ScrapMaterialRequest,
    TransferLocationRequest,
)
from app.schemas.master_data import GoodsReceiptRequest
from app.services.analytics_service import build_dashboard_analytics
from app.services.assembly_service import (
    approve_assembly_work_order,
    approve_bom_revision,
    create_assembly_work_order,
    create_bom_revision,
    create_product,
    install_component,
    remove_component,
)
from app.services.auth_service import AuthError
from app.services.dimensional_service import evaluate_measurements
from app.services.goods_receipt_service import execute_goods_receipt
from app.services.inventory_tx_service import (
    issue_material,
    record_inspection,
    release_reservation,
    reserve_material,
    return_material,
    reverse_transaction,
    scrap_material,
    transfer_location,
)
from app.services.reconciliation_service import run_reconciliation
from app.services.sequence_service import allocate_code
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker


def _test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    return url


def _make_org(db):
    tag = uuid.uuid4().hex[:8].upper()
    org = Organization(
        code=f"ST-{tag}",
        name=f"Stabilization Test {tag}",
        timezone="Asia/Kolkata",
        currency="INR",
    )
    user = User(
        email=f"admin-{tag.lower()}@example.invalid",
        full_name=f"Admin {tag}",
        password_hash="not-used-in-service-tests",
        is_active=True,
    )
    db.add_all([org, user])
    db.flush()

    mem = OrganizationMembership(org_id=org.id, user_id=user.id, is_active=True)
    db.add(mem)
    db.flush()
    role = db.scalar(select(Role).where(Role.code == "FACTORY_ADMIN"))
    if role is not None:
        db.add(RoleAssignment(org_id=org.id, membership_id=mem.id, role_id=role.id))

    sup = Supplier(
        org_id=org.id,
        code=allocate_code(db, org_id=org.id, entity_key="supplier"),
        company_name=f"Supplier {tag}",
    )
    grade = MaterialGrade(
        org_id=org.id,
        code=allocate_code(db, org_id=org.id, entity_key="grade"),
        material_family="STAINLESS_STEEL",
        grade_name="SS 304",
        density_kg_m3=Decimal("7930"),
    )
    wh = Warehouse(
        org_id=org.id,
        code=allocate_code(db, org_id=org.id, entity_key="warehouse"),
        name="Main Store",
    )
    db.add_all([sup, grade, wh])
    db.flush()
    raw_loc = StorageLocation(
        org_id=org.id,
        warehouse_id=wh.id,
        code=allocate_code(db, org_id=org.id, entity_key="location"),
        name="Raw Rack",
        location_type="RACK",
    )
    bin_loc = StorageLocation(
        org_id=org.id,
        warehouse_id=wh.id,
        code=allocate_code(db, org_id=org.id, entity_key="location"),
        name="Alt Bin",
        location_type="BIN",
    )
    qrn_loc = StorageLocation(
        org_id=org.id,
        warehouse_id=wh.id,
        code=allocate_code(db, org_id=org.id, entity_key="location"),
        name="Quarantine Cage",
        location_type="QUARANTINE",
    )
    db.add_all([raw_loc, bin_loc, qrn_loc])
    db.commit()
    return org, user, sup, grade, wh, raw_loc, bin_loc, qrn_loc


def _receive_and_pass(db, org, user, sup, grade, wh, loc, qty=Decimal("100"), unit="kg"):
    rcpt = execute_goods_receipt(
        db,
        org_id=org.id,
        actor_user_id=user.id,
        payload=GoodsReceiptRequest(
            idempotency_key=f"rcpt-{uuid.uuid4().hex}",
            supplier_id=sup.id,
            received_date=date(2026, 12, 29),
            heat_number=f"HT-{uuid.uuid4().hex[:6].upper()}",
            material_grade_id=grade.id,
            description="Test SS304 Lot",
            shape_type="OTHER" if unit == "kg" else "RECTANGULAR_SHEET",
            tracking_mode="LOT_QUANTITY" if unit == "kg" else "SERIALIZED",
            quantity=qty,
            unit=unit,
            length_mm=Decimal("1000") if unit == "pcs" else None,
            width_mm=Decimal("500") if unit == "pcs" else None,
            thickness_mm=Decimal("3") if unit == "pcs" else None,
            warehouse_id=wh.id,
            storage_location_id=loc.id,
            pricing_mode="PER_KG",
            unit_price=Decimal("220"),
            inspection_required=True,
        ),
        can_read_financial=True,
        request_id="test",
    )
    record_inspection(
        db,
        org_id=org.id,
        actor_user_id=user.id,
        actor_name=user.full_name,
        batch_id=rcpt.batch_id,
        payload=RecordInspectionRequest(
            inspection_type="DIMENSIONAL",
            decision="PASS",
            inspection_date=date(2026, 12, 29),
        ),
        request_id="test",
    )
    for iid in rcpt.material_ids:
        record_inspection(
            db,
            org_id=org.id,
            actor_user_id=user.id,
            actor_name=user.full_name,
            material_item_id=iid,
            payload=RecordInspectionRequest(
                inspection_type="DIMENSIONAL",
                decision="PASS",
                inspection_date=date(2026, 12, 29),
            ),
            request_id=f"test-{iid}",
        )
    return rcpt


def test_required_unmeasured_criterion_fails():
    overall_status, results = evaluate_measurements(
        [
            {
                "name": "Thickness",
                "unit": "mm",
                "expected": "3.0",
                "lower_tol": "0.1",
                "upper_tol": "0.1",
                "measured": None,
                "required": True,
                "inclusive": True,
            }
        ]
    )
    assert overall_status == "FAIL"
    assert results[0].status == "FAIL"


def test_connected_sample_scenario_idempotency_and_sample_isolation():
    engine = create_engine(_test_db_url(), pool_pre_ping=True)
    sf = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with sf() as db, tempfile.TemporaryDirectory() as tmpdir:
            org, user, *_ = _make_org(db)
            first = seed_connected_scenario(db, org=org, admin=user, storage_root=tmpdir)
            assert first["status"] == "seeded"
            assert first["sample_reconciliation_balanced"] is True
            assert first["discrepancy_count"] == 0

            second = seed_connected_scenario(db, org=org, admin=user, storage_root=tmpdir)
            assert second["status"] == "skipped"

            # Verify sample_filter separation on analytics dashboard
            op_dash = build_dashboard_analytics(
                db, org=org, can_read_financial=True, sample_filter="operational"
            )
            smp_dash = build_dashboard_analytics(
                db, org=org, can_read_financial=True, sample_filter="sample"
            )
            assert op_dash["balances_by_unit"] == []
            assert len(smp_dash["balances_by_unit"]) >= 1
    finally:
        engine.dispose()


def test_payload_bound_idempotency_conflicts_and_remove_component_quarantine():
    engine = create_engine(_test_db_url(), pool_pre_ping=True)
    sf = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with sf() as db:
            org, user, sup, grade, wh, raw_loc, bin_loc, qrn_loc = _make_org(db)
            lot = _receive_and_pass(db, org, user, sup, grade, wh, raw_loc, Decimal("100"), "kg")
            item_id = lot.material_ids[0]

            # Reserve replay conflict
            rk = f"rk-{uuid.uuid4().hex}"
            r1 = reserve_material(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=ReserveMaterialRequest(
                    material_item_id=item_id,
                    quantity=Decimal("10"),
                    source_location_id=raw_loc.id,
                    production_ref="JOB-1",
                    idempotency_key=rk,
                ),
                request_id="t1",
            )
            r_same = reserve_material(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=ReserveMaterialRequest(
                    material_item_id=item_id,
                    quantity=Decimal("10"),
                    source_location_id=raw_loc.id,
                    production_ref="JOB-1",
                    idempotency_key=rk,
                ),
                request_id="t2",
            )
            assert r_same.replayed is True
            with pytest.raises(AuthError) as exc:
                reserve_material(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    payload=ReserveMaterialRequest(
                        material_item_id=item_id,
                        quantity=Decimal("12"),
                        source_location_id=raw_loc.id,
                        production_ref="JOB-1",
                        idempotency_key=rk,
                    ),
                    request_id="t3",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            # Release conflict
            relk = f"relk-{uuid.uuid4().hex}"
            release_reservation(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                reservation_id=r1.id,
                payload=ReleaseReservationRequest(
                    quantity=Decimal("4"), reason="Reduced qty", idempotency_key=relk
                ),
                request_id="t4",
            )
            with pytest.raises(AuthError) as exc:
                release_reservation(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    reservation_id=r1.id,
                    payload=ReleaseReservationRequest(
                        quantity=Decimal("5"), reason="Reduced qty", idempotency_key=relk
                    ),
                    request_id="t5",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            # Issue conflict
            ik = f"ik-{uuid.uuid4().hex}"
            iss = issue_material(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=IssueMaterialRequest(
                    material_item_id=item_id,
                    source_location_id=raw_loc.id,
                    quantity=Decimal("10"),
                    production_ref="JOB-2",
                    recipient_name="Op A",
                    issue_date=date(2026, 12, 29),
                    idempotency_key=ik,
                ),
                request_id="t6",
            )
            with pytest.raises(AuthError) as exc:
                issue_material(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    payload=IssueMaterialRequest(
                        material_item_id=item_id,
                        source_location_id=raw_loc.id,
                        quantity=Decimal("11"),
                        production_ref="JOB-2",
                        recipient_name="Op A",
                        issue_date=date(2026, 12, 29),
                        idempotency_key=ik,
                    ),
                    request_id="t7",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            # Return conflict
            retk = f"retk-{uuid.uuid4().hex}"
            return_material(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=ReturnMaterialRequest(
                    issue_id=iss.id,
                    quantity=Decimal("3"),
                    reason="Leftover",
                    condition="Good",
                    destination_warehouse_id=wh.id,
                    destination_location_id=raw_loc.id,
                    requires_inspection=False,
                    idempotency_key=retk,
                ),
                request_id="t8",
            )
            with pytest.raises(AuthError) as exc:
                return_material(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    payload=ReturnMaterialRequest(
                        issue_id=iss.id,
                        quantity=Decimal("4"),
                        reason="Leftover",
                        condition="Good",
                        destination_warehouse_id=wh.id,
                        destination_location_id=raw_loc.id,
                        requires_inspection=False,
                        idempotency_key=retk,
                    ),
                    request_id="t9",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            # Transfer & Scrap & Reverse conflicts
            trfk = f"trfk-{uuid.uuid4().hex}"
            trf = transfer_location(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=TransferLocationRequest(
                    material_item_id=item_id,
                    source_location_id=raw_loc.id,
                    destination_warehouse_id=wh.id,
                    destination_location_id=bin_loc.id,
                    quantity=Decimal("5"),
                    reason="Move to bin",
                    idempotency_key=trfk,
                ),
                request_id="t10",
            )
            with pytest.raises(AuthError) as exc:
                transfer_location(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    payload=TransferLocationRequest(
                        material_item_id=item_id,
                        source_location_id=raw_loc.id,
                        destination_warehouse_id=wh.id,
                        destination_location_id=bin_loc.id,
                        quantity=Decimal("6"),
                        reason="Move to bin",
                        idempotency_key=trfk,
                    ),
                    request_id="t11",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            sck = f"sck-{uuid.uuid4().hex}"
            scrap_material(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=ScrapMaterialRequest(
                    material_item_id=item_id,
                    source_location_id=raw_loc.id,
                    quantity=Decimal("2"),
                    reason_code="PHYSICAL_DAMAGE",
                    remarks="Bent corner",
                    idempotency_key=sck,
                ),
                can_read_financial=True,
                request_id="t12",
            )
            with pytest.raises(AuthError) as exc:
                scrap_material(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    payload=ScrapMaterialRequest(
                        material_item_id=item_id,
                        source_location_id=raw_loc.id,
                        quantity=Decimal("3"),
                        reason_code="PHYSICAL_DAMAGE",
                        remarks="Bent corner",
                        idempotency_key=sck,
                    ),
                    can_read_financial=True,
                    request_id="t13",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            rvk = f"rvk-{uuid.uuid4().hex}"
            reverse_transaction(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=ReverseTransactionRequest(
                    target_type="TRANSFER",
                    target_id=trf.id,
                    reason="Entered wrong bin",
                    idempotency_key=rvk,
                ),
                can_read_financial=True,
                request_id="t14",
            )
            with pytest.raises(AuthError) as exc:
                reverse_transaction(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    payload=ReverseTransactionRequest(
                        target_type="TRANSFER",
                        target_id=trf.id,
                        reason="Different reason",
                        idempotency_key=rvk,
                    ),
                    can_read_financial=True,
                    request_id="t15",
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            # Assembly remove_component creates linked QuarantineLot & enforces request_hash
            part_rcpt = _receive_and_pass(
                db, org, user, sup, grade, wh, raw_loc, Decimal("1"), "pcs"
            )
            prod = create_product(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=CreateProductRequest(name="Frame", product_type="ASSEMBLY"),
            )
            bom = create_bom_revision(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=CreateBomRevisionRequest(
                    product_id=prod.id,
                    items=[BomItemInput(component_name="Plate", required_qty=Decimal("1"))],
                ),
            )
            approve_bom_revision(db, org_id=org.id, actor_user_id=user.id, bom_id=bom.id)
            wo = create_assembly_work_order(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                payload=CreateAssemblyWorkOrderRequest(
                    product_id=prod.id, bom_revision_id=bom.id, target_quantity=1
                ),
                can_read_financial=True,
            )
            approve_assembly_work_order(
                db, org_id=org.id, actor_user_id=user.id, wo_id=wo.id, can_read_financial=True
            )
            inst = wo.instances[0]
            part_row = db.get(MaterialItem, part_rcpt.material_ids[0])
            inst_row = db.get(ProductInstance, inst.id)
            assert part_row is not None and inst_row is not None
            installed = install_component(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                instance_id=inst.id,
                payload=InstallComponentRequest(
                    material_item_id=part_rcpt.material_ids[0],
                    bom_item_id=bom.items[0].id,
                    position_label="Center",
                    quantity=Decimal("1"),
                    idempotency_key=f"inst-{uuid.uuid4().hex}",
                    expected_item_version=part_row.version,
                    expected_instance_version=inst_row.version,
                ),
                can_read_financial=True,
            )
            asg_dto = installed.assignments[0]
            asg_id = asg_dto.id
            inst_row = db.get(ProductInstance, inst.id)
            assert inst_row is not None
            rm_key = f"rm-{uuid.uuid4().hex}"
            remove_component(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                instance_id=inst.id,
                assignment_id=asg_id,
                payload=RemoveComponentRequest(
                    reason="Rework check",
                    quarantine_location_id=qrn_loc.id,
                    expected_assignment_version=asg_dto.version,
                    expected_instance_version=inst_row.version,
                    idempotency_key=rm_key,
                ),
                can_read_financial=True,
            )
            asg = db.get(ProductAssignment, asg_id)
            assert asg is not None and asg.quarantine_lot_id is not None
            ql = db.get(QuarantineLot, asg.quarantine_lot_id)
            assert ql is not None and ql.source_assignment_id == asg_id
            assert ql.source_return_id is None

            # Replay with same key & payload succeeds; conflict raises 409
            remove_component(
                db,
                org_id=org.id,
                actor_user_id=user.id,
                instance_id=inst.id,
                assignment_id=asg_id,
                payload=RemoveComponentRequest(
                    reason="Rework check",
                    quarantine_location_id=qrn_loc.id,
                    expected_assignment_version=asg_dto.version,
                    expected_instance_version=inst_row.version,
                    idempotency_key=rm_key,
                ),
                can_read_financial=True,
            )
            with pytest.raises(AuthError) as exc:
                remove_component(
                    db,
                    org_id=org.id,
                    actor_user_id=user.id,
                    instance_id=inst.id,
                    assignment_id=asg_id,
                    payload=RemoveComponentRequest(
                        reason="Other reason",
                        quarantine_location_id=qrn_loc.id,
                        expected_assignment_version=asg_dto.version,
                        expected_instance_version=inst_row.version,
                        idempotency_key=rm_key,
                    ),
                    can_read_financial=True,
                )
            assert exc.value.code == "IDEMPOTENCY_CONFLICT"

            recon = run_reconciliation(db, org_id=org.id, can_read_financial=True)
            assert recon.is_balanced is True, recon.discrepancies
    finally:
        engine.dispose()


def test_concurrent_reservations_prevent_oversell_and_deadlocks():
    engine = create_engine(_test_db_url(), pool_pre_ping=True, pool_size=8)
    sf = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with sf() as db:
            org, user, sup, grade, wh, raw_loc, *_ = _make_org(db)
            lot = _receive_and_pass(db, org, user, sup, grade, wh, raw_loc, Decimal("50"), "kg")
            item_id = lot.material_ids[0]
            org_id, user_id, loc_id = org.id, user.id, raw_loc.id

        successes: list[str] = []
        failures: list[str] = []
        lock = threading.Lock()
        barrier = threading.Barrier(6)

        def worker(idx: int):
            with sf() as sess:
                barrier.wait()
                try:
                    r = reserve_material(
                        sess,
                        org_id=org_id,
                        actor_user_id=user_id,
                        payload=ReserveMaterialRequest(
                            material_item_id=item_id,
                            quantity=Decimal("10"),
                            source_location_id=loc_id,
                            production_ref=f"CONC-{idx}",
                            idempotency_key=f"conc-{uuid.uuid4().hex}",
                        ),
                        request_id=f"c-{idx}",
                    )
                    with lock:
                        successes.append(r.code)
                except AuthError as err:
                    with lock:
                        failures.append(err.code)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Exactly 5 of 6 x 10 kg reservations may succeed on 50 kg stock!
        assert len(successes) == 5, (successes, failures)
        assert len(failures) == 1
        with sf() as db:
            it = db.get(MaterialItem, item_id)
            assert it is not None
            assert it.available_qty == Decimal("0")
            assert it.reserved_qty == Decimal("50")
            recon = run_reconciliation(db, org_id=org_id, can_read_financial=True)
            assert recon.is_balanced is True
    finally:
        engine.dispose()
