"""Idempotent Phase 1E.4A sample cutting scenarios extension for TR-001.

Preserves all existing presentation hero records untouched:
MAT-000001, MAT-000035, MAT-000073, MAT-000109, MAT-000121,
MAT-000138, MAT-000162, MAT-000164.

Creates dedicated new sample sheets via real receipt & QC services, then executes:
- Scenario 1: Circular cutting (SS 304 sheet -> 3 circular discs + reusable remnant + scrap)
- Scenario 2: Mixed component manufacturing (rect + square + circle + washer)
- Scenario 3: Multi-generation remnant reuse (sheet -> op1 -> remnant -> op2 -> gen2 bracket)
- Scenario 4: Quality hold introduced after planning blocks the cut
- Scenario 5: Output QR & Data Matrix ECC200 identifiers linked to finished components & remnants
"""

from __future__ import annotations

import argparse
import secrets
import sys
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.models.master_data import MaterialGrade, StorageLocation
from app.models.material import MaterialItem
from app.models.organization import Organization, OrganizationMembership, Role, RoleAssignment, User
from app.models.party import Supplier
from app.models.traceability import AuditLog, QRIdentifier
from app.schemas.cutting import (
    CompleteCuttingRequest,
    CreateCuttingOperationRequest,
    PlannedPartInput,
)
from app.schemas.inventory_ops import RecordInspectionRequest
from app.schemas.master_data import GoodsReceiptRequest
from app.services.cutting_service import (
    approve_cutting_operation,
    complete_cutting_operation,
    create_cutting_operation,
)
from app.services.goods_receipt_service import execute_goods_receipt
from app.services.inventory_tx_service import record_inspection
from app.services.sequence_service import allocate_code

EXT_SEED_KEY = "sample-1e4a-cutting-v1"


def _receive_dedicated_sheet(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor: User,
    sup: Supplier,
    grade: MaterialGrade,
    loc: StorageLocation,
    key: str,
    desc: str,
    length_mm: str = "2500",
    width_mm: str = "1250",
    thickness_mm: str = "3",
    price_per_kg: str = "220",
) -> tuple[uuid.UUID, uuid.UUID, str]:
    today = factory_today("Asia/Kolkata")
    rec = execute_goods_receipt(
        db,
        org_id=org_id,
        actor_user_id=actor.id,
        can_read_financial=True,
        request_id=f"smp1e4-{key}",
        payload=GoodsReceiptRequest(
            idempotency_key=f"{EXT_SEED_KEY}-grn-{key}",
            supplier_id=sup.id,
            purchase_order_ref=f"PO-CUT-{key.upper()}",
            received_date=today,
            heat_number=f"HT-CUT-{key.upper()}",
            remarks="[SAMPLE] Dedicated Phase 1E.4A cutting demonstration sheet.",
            material_grade_id=grade.id,
            description=desc,
            material_category="SHEET",
            shape_type="RECTANGULAR_SHEET",
            tracking_mode="SERIALIZED",
            quantity=Decimal("1"),
            unit="pcs",
            length_mm=Decimal(length_mm),
            width_mm=Decimal(width_mm),
            thickness_mm=Decimal(thickness_mm),
            pricing_mode="PER_KG",
            unit_price=Decimal(price_per_kg),
            currency="INR",
            warehouse_id=loc.warehouse_id,
            storage_location_id=loc.id,
        ),
    )
    bid = uuid.UUID(str(rec.batch_id))
    iid = uuid.UUID(str(rec.material_ids[0]))
    it = db.get(MaterialItem, iid)
    if it:
        it.is_demo = True
    record_inspection(
        db,
        org_id=org_id,
        actor_user_id=actor.id,
        actor_name=actor.full_name,
        batch_id=bid,
        payload=RecordInspectionRequest(
            inspection_type="VISUAL",
            decision="PASS",
            inspection_date=today,
            remarks="[SAMPLE] Batch clearance for cutting scenario.",
        ),
        request_id=f"smp1e4-bi-{key}",
    )
    record_inspection(
        db,
        org_id=org_id,
        actor_user_id=actor.id,
        actor_name=actor.full_name,
        material_item_id=iid,
        payload=RecordInspectionRequest(
            inspection_type="DIMENSIONAL",
            decision="PASS",
            inspection_date=today,
            remarks="[SAMPLE] Sheet cleared for cutting scenario.",
        ),
        request_id=f"smp1e4-ii-{key}",
    )
    db.commit()
    code = db.scalar(select(MaterialItem.code).where(MaterialItem.id == iid)) or ""
    return bid, iid, code


def run_extension(db: Session, org_code: str, apply: bool) -> dict[str, Any]:
    org = db.scalar(select(Organization).where(Organization.code == org_code))
    if org is None:
        raise SystemExit(f"Organization '{org_code}' not found.")
    already = db.scalar(
        select(AuditLog.id).where(
            AuditLog.org_id == org.id,
            AuditLog.action == "SAMPLE_CUTTING_EXT_APPLIED",
            AuditLog.request_id == EXT_SEED_KEY,
        )
    )
    if already is not None:
        return {"status": "ALREADY_APPLIED_IDEMPOTENT", "org": org_code}
    if not apply:
        return {"status": "DRY_RUN", "org": org_code, "scenarios": 5}

    admin = db.scalar(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .join(RoleAssignment, RoleAssignment.membership_id == OrganizationMembership.id)
        .join(Role, Role.id == RoleAssignment.role_id)
        .where(
            OrganizationMembership.org_id == org.id,
            Role.code == "FACTORY_ADMIN",
            OrganizationMembership.is_active.is_(True),
            User.is_active.is_(True),
        )
        .limit(1)
    )
    assert admin is not None
    sup = db.scalar(select(Supplier).where(Supplier.org_id == org.id).limit(1))
    ss304 = db.scalar(
        select(MaterialGrade).where(
            MaterialGrade.org_id == org.id, MaterialGrade.grade_name == "Stainless Steel 304"
        )
    )
    al6061 = db.scalar(
        select(MaterialGrade).where(
            MaterialGrade.org_id == org.id, MaterialGrade.grade_name == "Aluminium 6061"
        )
    )
    rack_b1 = db.scalar(
        select(StorageLocation).where(
            StorageLocation.org_id == org.id, StorageLocation.code == "RACK-B1"
        )
    )
    fg_rack = db.scalar(
        select(StorageLocation).where(
            StorageLocation.org_id == org.id, StorageLocation.code == "RACK-FG"
        )
    )
    rem_yard = db.scalar(
        select(StorageLocation).where(
            StorageLocation.org_id == org.id, StorageLocation.code == "REM-YARD"
        )
    )
    assert sup and ss304 and al6061 and rack_b1 and fg_rack and rem_yard

    today = factory_today("Asia/Kolkata")
    results: dict[str, Any] = {}

    # Scenario 1: Circular cutting (3 SS304 discs + remnant)
    _, s1_item, s1_code = _receive_dedicated_sheet(
        db,
        org_id=org.id,
        actor=admin,
        sup=sup,
        grade=ss304,
        loc=rack_b1,
        key="s1",
        desc="[SAMPLE] SS 304 Sheet for Circular Cutting Demo",
    )
    op1 = create_cutting_operation(
        db,
        org_id=org.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op1",
        payload=CreateCuttingOperationRequest(
            title="[SAMPLE] Scenario 1 — Circular Flange Cutting",
            input_material_item_id=s1_item,
            cutting_method="LASER",
            kerf_width_mm=Decimal("1.5"),
            edge_margin_mm=Decimal("10"),
            part_spacing_mm=Decimal("8"),
            production_ref="WO-CUT-DEMO-01",
            placements=[
                PlannedPartInput(
                    name="Disc Flange A", shape_type="CIRCLE", x_mm=20, y_mm=20, diameter_mm=420
                ),
                PlannedPartInput(
                    name="Disc Flange B", shape_type="CIRCLE", x_mm=460, y_mm=20, diameter_mm=420
                ),
                PlannedPartInput(
                    name="Disc Flange C", shape_type="CIRCLE", x_mm=900, y_mm=20, diameter_mm=420
                ),
            ],
        ),
    )
    op1 = approve_cutting_operation(
        db,
        org_id=org.id,
        op_id=op1.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op1a",
    )
    op1 = complete_cutting_operation(
        db,
        org_id=org.id,
        op_id=op1.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op1c",
        payload=CompleteCuttingRequest(
            idempotency_key=f"{EXT_SEED_KEY}-comp-1",
            expected_version=op1.version,
            component_warehouse_id=fg_rack.warehouse_id,
            component_location_id=fg_rack.id,
            remnant_warehouse_id=rem_yard.warehouse_id,
            remnant_location_id=rem_yard.id,
        ),
    )
    results["scenario_1_op"] = op1.code
    results["scenario_1_source"] = s1_code

    # Scenario 2: Mixed component manufacturing (rect + square + circle + ring)
    _, s2_item, s2_code = _receive_dedicated_sheet(
        db,
        org_id=org.id,
        actor=admin,
        sup=sup,
        grade=al6061,
        loc=rack_b1,
        key="s2",
        desc="[SAMPLE] Al 6061 Sheet for Mixed Component Demo",
        price_per_kg="290",
    )
    op2 = create_cutting_operation(
        db,
        org_id=org.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op2",
        payload=CreateCuttingOperationRequest(
            title="[SAMPLE] Scenario 2 — Mixed Profile Cutting",
            input_material_item_id=s2_item,
            cutting_method="WATER_JET",
            kerf_width_mm=Decimal("1.2"),
            edge_margin_mm=Decimal("10"),
            part_spacing_mm=Decimal("6"),
            production_ref="WO-CUT-DEMO-02",
            placements=[
                PlannedPartInput(
                    name="Enclosure Panel",
                    shape_type="RECTANGLE",
                    x_mm=20,
                    y_mm=20,
                    length_mm=600,
                    width_mm=400,
                ),
                PlannedPartInput(
                    name="Mounting Base", shape_type="SQUARE", x_mm=640, y_mm=20, length_mm=320
                ),
                PlannedPartInput(
                    name="Cover Disc", shape_type="CIRCLE", x_mm=980, y_mm=20, diameter_mm=320
                ),
                PlannedPartInput(
                    name="Gasket Ring",
                    shape_type="RING",
                    x_mm=1320,
                    y_mm=20,
                    diameter_mm=280,
                    inner_diameter_mm=140,
                ),
            ],
        ),
    )
    op2 = approve_cutting_operation(
        db,
        org_id=org.id,
        op_id=op2.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op2a",
    )
    op2 = complete_cutting_operation(
        db,
        org_id=org.id,
        op_id=op2.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op2c",
        payload=CompleteCuttingRequest(
            idempotency_key=f"{EXT_SEED_KEY}-comp-2",
            expected_version=op2.version,
            component_warehouse_id=fg_rack.warehouse_id,
            component_location_id=fg_rack.id,
            remnant_warehouse_id=rem_yard.warehouse_id,
            remnant_location_id=rem_yard.id,
        ),
    )
    results["scenario_2_op"] = op2.code
    results["scenario_2_source"] = s2_code

    # Scenario 3: Multi-generation remnant reuse (recut op1's remnant!)
    rem_out = next(
        (o for o in op1.outputs if o.output_class == "REUSABLE_REMNANT" and o.material_item_id),
        None,
    )
    if rem_out and rem_out.material_item_id:
        record_inspection(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            actor_name=admin.full_name,
            material_item_id=rem_out.material_item_id,
            payload=RecordInspectionRequest(
                inspection_type="VISUAL",
                decision="PASS",
                inspection_date=today,
                remarks="[SAMPLE] Remnant cleared for Gen-2 recut.",
            ),
            request_id="smp1e4-rem-qc",
        )
        db.commit()
        op3 = create_cutting_operation(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            can_read_financial=True,
            request_id="smp1e4-op3",
            payload=CreateCuttingOperationRequest(
                title="[SAMPLE] Scenario 3 — Gen-2 Remnant Recut",
                input_material_item_id=rem_out.material_item_id,
                cutting_method="MANUAL",
                kerf_width_mm=Decimal("1.0"),
                production_ref="WO-CUT-DEMO-03",
                placements=[
                    PlannedPartInput(
                        name="Gen2 Gusset Plate",
                        shape_type="RECTANGLE",
                        x_mm=1500,
                        y_mm=200,
                        length_mm=300,
                        width_mm=200,
                    ),
                ],
            ),
        )
        op3 = approve_cutting_operation(
            db,
            org_id=org.id,
            op_id=op3.id,
            actor_user_id=admin.id,
            can_read_financial=True,
            request_id="smp1e4-op3a",
        )
        op3 = complete_cutting_operation(
            db,
            org_id=org.id,
            op_id=op3.id,
            actor_user_id=admin.id,
            can_read_financial=True,
            request_id="smp1e4-op3c",
            payload=CompleteCuttingRequest(
                idempotency_key=f"{EXT_SEED_KEY}-comp-3",
                expected_version=op3.version,
                component_warehouse_id=fg_rack.warehouse_id,
                component_location_id=fg_rack.id,
                remnant_warehouse_id=rem_yard.warehouse_id,
                remnant_location_id=rem_yard.id,
            ),
        )
        results["scenario_3_op"] = op3.code
        results["scenario_3_remnant"] = rem_out.material_code

    # Scenario 4: Planned operation blocked by post-planning quality hold!
    _, s4_item, s4_code = _receive_dedicated_sheet(
        db,
        org_id=org.id,
        actor=admin,
        sup=sup,
        grade=ss304,
        loc=rack_b1,
        key="s4",
        desc="[SAMPLE] SS 304 Sheet — Quality Hold After Planning",
    )
    op4 = create_cutting_operation(
        db,
        org_id=org.id,
        actor_user_id=admin.id,
        can_read_financial=True,
        request_id="smp1e4-op4",
        payload=CreateCuttingOperationRequest(
            title="[SAMPLE] Scenario 4 — Blocked by Quality Hold",
            input_material_item_id=s4_item,
            cutting_method="LASER",
            kerf_width_mm=Decimal("1.5"),
            placements=[
                PlannedPartInput(
                    name="Blocked Part", shape_type="SQUARE", x_mm=30, y_mm=30, length_mm=300
                ),
            ],
        ),
    )
    record_inspection(
        db,
        org_id=org.id,
        actor_user_id=admin.id,
        actor_name=admin.full_name,
        material_item_id=s4_item,
        payload=RecordInspectionRequest(
            inspection_type="VISUAL",
            decision="ON_HOLD",
            inspection_date=today,
            remarks="[SAMPLE] Surface scratch found after planning. Cutting is blocked.",
        ),
        request_id="smp1e4-s4-hold",
    )
    db.commit()
    results["scenario_4_blocked_op"] = op4.code
    results["scenario_4_held_sheet"] = s4_code

    # Scenario 5: QR & Data Matrix ECC200 identifiers for cutting outputs & remnants!
    qr_codes: list[str] = []
    targets = [o for o in op1.outputs if o.material_item_id][:2] + [
        o for o in op2.outputs if o.material_item_id
    ][:2]
    for idx_q, out in enumerate(targets):
        if out.material_item_id is None:
            continue
        hcode = allocate_code(db, org_id=org.id, entity_key="identifier")
        fmt = "QR" if idx_q % 2 == 0 else "DATA_MATRIX"
        db.add(
            QRIdentifier(
                org_id=org.id,
                human_code=hcode,
                code_format=fmt,
                payload_mode="INTERNAL",
                payload=hcode,
                legacy_payload=f"TRACEROOT://MATERIAL/{out.material_code}",
                public_token=secrets.token_urlsafe(18),
                target_type="MATERIAL_ITEM",
                material_item_id=out.material_item_id,
                status="ACTIVE",
                label_revision=1,
                created_by_user_id=admin.id,
                is_published=False,
            )
        )
        qr_codes.append(f"{hcode} ({fmt} -> {out.material_code})")
    results["scenario_5_qr_codes"] = qr_codes

    record_audit_event(
        db,
        action="SAMPLE_CUTTING_EXT_APPLIED",
        entity_type="sample_seed_run",
        org_id=org.id,
        actor_user_id=admin.id,
        request_id=EXT_SEED_KEY,
        after_state=results,
    )
    db.commit()
    return {"status": "APPLIED", "org": org_code, **results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--organization", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    settings = get_settings()
    if settings.environment.lower() == "production":
        print("ABORT: Prohibited in production.", file=sys.stderr)
        return 2
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    try:
        with sf() as db:
            print(run_extension(db, args.organization, bool(args.apply)))
            return 0
    finally:
        eng.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
