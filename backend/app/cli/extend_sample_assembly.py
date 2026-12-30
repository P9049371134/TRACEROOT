"""Idempotent CLI to add Phase 1E.4B sample product, BOM, and assembly scenarios to TR-001.

Safety rules:
- Targets ONLY local development org 'TR-001' ('TRACEROOT Industries').
- NEVER touches or consumes protected hero items (MAT-000001, MAT-000035, MAT-000073,
  MAT-000109, MAT-000121, MAT-000138, MAT-000162, MAT-000164, BAT-000017,
  CUT-000001..CUT-000004, IDN-000001..IDN-000014).
- All records marked is_demo=True and tagged with SEED_MARKER='SAMPLE_1E4B_ASM_V1'.
- Uses real cutting, inspection, assembly, replacement & QR services.
"""

from __future__ import annotations

import argparse
import os
import secrets
import uuid
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.cli.populate_sample_factory import _get_target_org_and_admin
from app.core.audit import record_audit_event
from app.core.tz import factory_today
from app.models.inventory_ops import MaterialLocationBalance
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.party import Customer, Supplier
from app.models.product import Product
from app.models.traceability import AuditLog, QRIdentifier
from app.schemas.assembly import (
    BomItemInput,
    CreateAssemblyWorkOrderRequest,
    CreateBomRevisionRequest,
    CreateProductRequest,
    InspectProductInstanceRequest,
    InstallComponentRequest,
    ReplaceComponentRequest,
)
from app.schemas.cutting import (
    CompleteCuttingRequest,
    CreateCuttingOperationRequest,
    PlannedPartInput,
)
from app.schemas.inventory_ops import RecordInspectionRequest
from app.services.assembly_service import (
    approve_assembly_work_order,
    approve_bom_revision,
    create_assembly_work_order,
    create_bom_revision,
    create_product,
    inspect_product_instance,
    install_component,
    mark_ready_for_dispatch,
    replace_component,
)
from app.services.cutting_service import (
    approve_cutting_operation,
    complete_cutting_operation,
    create_cutting_operation,
)
from app.services.inventory_tx_service import record_inspection
from app.services.sequence_service import allocate_code

SEED_MARKER = "SAMPLE_1E4B_ASM_V1"


def _pass_item_qc(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    item_id: uuid.UUID,
    note: str,
    tz_name: str = "Asia/Kolkata",
) -> None:
    record_inspection(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        actor_name="Sample QC Inspector",
        material_item_id=item_id,
        payload=RecordInspectionRequest(
            inspection_type="DIMENSIONAL",
            decision="PASS",
            inspection_date=factory_today(tz_name),
            remarks=f"{SEED_MARKER}: {note}",
        ),
        request_id=f"{SEED_MARKER}:qc:{item_id}",
    )


def _create_dedicated_sheet(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    supplier_id: uuid.UUID,
    grade: MaterialGrade,
    wh_id: uuid.UUID,
    loc_id: uuid.UUID,
    heat_number: str,
    length_mm: Decimal,
    width_mm: Decimal,
    thickness_mm: Decimal,
    total_cost: Decimal | None,
    description: str,
) -> tuple[MaterialBatch, MaterialItem]:
    area = length_mm * width_mm
    vol = area * thickness_mm
    weight = (vol * grade.density_kg_m3 / Decimal("1000000000")).quantize(Decimal("0.0001"))
    b = MaterialBatch(
        org_id=org_id,
        code=allocate_code(db, org_id=org_id, entity_key="batch"),
        supplier_id=supplier_id,
        material_grade_id=grade.id,
        heat_number=heat_number,
        purchase_order_ref=f"PO-{SEED_MARKER}",
        received_date=factory_today("Asia/Kolkata"),
        received_by_user_id=actor_id,
        original_quantity=Decimal("1"),
        unit="pcs",
        pricing_mode="PER_BATCH" if total_cost is not None else None,
        purchase_cost=total_cost,
        quality_disposition="PASSED",
        remarks=f"{SEED_MARKER}: Dedicated raw sheet for assembly demo.",
    )
    db.add(b)
    db.flush()
    item = MaterialItem(
        org_id=org_id,
        code=allocate_code(db, org_id=org_id, entity_key="material"),
        batch_id=b.id,
        material_grade_id=grade.id,
        description=description,
        material_category="SHEET",
        shape_type="RECTANGULAR_SHEET",
        tracking_mode="SERIALIZED",
        creation_source="GOODS_RECEIPT",
        length_mm=length_mm,
        width_mm=width_mm,
        thickness_mm=thickness_mm,
        area_mm2=area,
        area_provenance="CALCULATED_FORMULA",
        volume_mm3=vol,
        calculated_weight_kg=weight,
        weight_provenance="ESTIMATED_THEORETICAL",
        density_snapshot_kg_m3=grade.density_kg_m3,
        unit_cost=total_cost,
        total_cost=total_cost,
        warehouse_id=wh_id,
        storage_location_id=loc_id,
        original_qty=Decimal("1"),
        available_qty=Decimal("1"),
        unit="pcs",
        status="AVAILABLE",
        quality_disposition="PASSED",
        is_demo=True,
        remarks=f"{SEED_MARKER}: {description}",
    )
    db.add(item)
    db.flush()
    db.add(
        MaterialLocationBalance(
            org_id=org_id,
            material_item_id=item.id,
            warehouse_id=wh_id,
            storage_location_id=loc_id,
            available_qty=Decimal("1"),
            unit="pcs",
        )
    )
    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="EXTERNAL_IN",
            destination_bucket="AVAILABLE",
            quantity=Decimal("1"),
            unit="pcs",
            reason="RECEIPT",
            operation_type="sample_seed",
            notes=f"{SEED_MARKER}: Receipt for assembly scenario",
            actor_user_id=actor_id,
            idempotency_key=f"{SEED_MARKER}:rcpt:{item.code}",
        )
    )
    db.commit()
    return b, item


def _cut_parts(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    sheet: MaterialItem,
    title: str,
    method: str,
    wh_id: uuid.UUID,
    loc_id: uuid.UUID,
    rem_wh_id: uuid.UUID,
    rem_loc_id: uuid.UUID,
    parts: list[PlannedPartInput],
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    op = create_cutting_operation(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateCuttingOperationRequest(
            title=title,
            input_material_item_id=sheet.id,
            cutting_method=method,  # type: ignore[arg-type]
            kerf_width_mm=Decimal("1.5"),
            edge_margin_mm=Decimal("10"),
            part_spacing_mm=Decimal("8"),
            production_ref=SEED_MARKER,
            placements=parts,
        ),
        can_read_financial=True,
        request_id=SEED_MARKER,
    )
    op = approve_cutting_operation(
        db,
        org_id=org_id,
        op_id=op.id,
        actor_user_id=actor_id,
        can_read_financial=True,
        request_id=SEED_MARKER,
    )
    op = complete_cutting_operation(
        db,
        org_id=org_id,
        op_id=op.id,
        actor_user_id=actor_id,
        payload=CompleteCuttingRequest(
            idempotency_key=f"{SEED_MARKER}:cut:{op.code}",
            expected_version=op.version,
            component_warehouse_id=wh_id,
            component_location_id=loc_id,
            remnant_warehouse_id=rem_wh_id,
            remnant_location_id=rem_loc_id,
        ),
        can_read_financial=True,
        request_id=SEED_MARKER,
    )
    comps = [
        o.material_item_id
        for o in op.outputs
        if o.output_class == "FINISHED_COMPONENT" and o.material_item_id
    ]
    rems = [
        o.material_item_id
        for o in op.outputs
        if o.output_class == "REUSABLE_REMNANT" and o.material_item_id
    ]
    for cid in comps:
        _pass_item_qc(
            db, org_id=org_id, actor_id=actor_id, item_id=cid, note=f"Approved output of {op.code}"
        )
    for rid in rems:
        _pass_item_qc(
            db, org_id=org_id, actor_id=actor_id, item_id=rid, note=f"Approved remnant of {op.code}"
        )
    return comps, rems


def run(*, apply: bool, db_url: str, target_org_code: str) -> None:
    engine = create_engine(db_url, pool_pre_ping=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    # Domain services commit independently. An outer transaction keeps the full
    # training scenario atomic if a later inspection or installation fails.
    with (
        engine.begin() as conn,
        session_factory(bind=conn, join_transaction_mode="create_savepoint") as db,
    ):
        org, admin = _get_target_org_and_admin(db, target_org_code)
        already = db.scalar(
            select(Product.id).where(
                Product.org_id == org.id, Product.remarks.ilike(f"%{SEED_MARKER}%")
            )
        )
        if already is not None:
            marker = db.scalar(
                select(AuditLog.id).where(
                    AuditLog.org_id == org.id,
                    AuditLog.action == "SAMPLE_ASSEMBLY_SEEDED",
                    AuditLog.after_state["marker"].astext == SEED_MARKER,
                )
            )
            if marker is None:
                raise ValueError(
                    "Incomplete assembly sample found. Inspect existing records before retrying."
                )
            print(
                f"[SKIP] {SEED_MARKER} already applied to {org.name} ({org.code}). Idempotent exit."
            )
            return

        sup = db.scalar(select(Supplier).where(Supplier.org_id == org.id).limit(1))
        cust = db.scalar(select(Customer).where(Customer.org_id == org.id).limit(1))
        grade_ss = db.scalar(
            select(MaterialGrade)
            .where(MaterialGrade.org_id == org.id, MaterialGrade.grade_name.ilike("%304%"))
            .limit(1)
        )
        grade_ms = db.scalar(
            select(MaterialGrade)
            .where(MaterialGrade.org_id == org.id, MaterialGrade.grade_name.ilike("%E250%"))
            .limit(1)
        ) or db.scalar(
            select(MaterialGrade)
            .where(MaterialGrade.org_id == org.id, MaterialGrade.material_family == "MILD_STEEL")
            .limit(1)
        )
        grade_al7 = db.scalar(
            select(MaterialGrade)
            .where(MaterialGrade.org_id == org.id, MaterialGrade.grade_name.ilike("%7075%"))
            .limit(1)
        )

        def location(code: str) -> StorageLocation:
            found = db.scalar(
                select(StorageLocation)
                .join(Warehouse, Warehouse.id == StorageLocation.warehouse_id)
                .where(
                    Warehouse.org_id == org.id,
                    StorageLocation.org_id == org.id,
                    Warehouse.is_active.is_(True),
                    StorageLocation.is_active.is_(True),
                    StorageLocation.code == code,
                )
            )
            if found is None:
                raise ValueError(f"Missing active sample location {code} for {org.code}")
            return found

        stainless = location("RACK-B1")
        mild = location("RACK-A1")
        finished = location("RACK-FG")
        loc_rem = location("REM-YARD")
        loc_qrn = location("QC-HOLD")
        if not (sup and grade_ss and grade_ms and grade_al7):
            raise ValueError("Populate the sample suppliers and grades before assembly.")

        if not apply:
            print(f"[DRY-RUN] Ready to seed {SEED_MARKER} into {org.name} ({org.code}):")
            print(
                "  - Scenario 1: Multi-material Industrial Mounting Assembly + Finished Product QR"
            )
            print(
                "  - Scenario 2: Component Removal & Replacement History (old part -> Quarantined)"
            )
            print("  - Scenario 3: Incomplete Assembly Work Order showing genuine shortage")
            print(
                "  - Scenario 4: Two products affected by a batch hold"
            )
            print(
                "  - Scenario 5: Remnant cut into a bracket and installed in a product"
            )
            return

        # Dedicated raw sheets (ZERO hero items touched!)
        _, ss_sheet = _create_dedicated_sheet(
            db,
            org_id=org.id,
            actor_id=admin.id,
            supplier_id=sup.id,
            grade=grade_ss,
            wh_id=stainless.warehouse_id,
            loc_id=stainless.id,
            heat_number="HT-ASM-SS-1E4B",
            length_mm=Decimal("2500"),
            width_mm=Decimal("1250"),
            thickness_mm=Decimal("3"),
            total_cost=Decimal("16500.00"),
            description="Sample SS 304 Sheet (Phase 1E.4B Assembly)",
        )
        _, ms_sheet = _create_dedicated_sheet(
            db,
            org_id=org.id,
            actor_id=admin.id,
            supplier_id=sup.id,
            grade=grade_ms,
            wh_id=mild.warehouse_id,
            loc_id=mild.id,
            heat_number="HT-ASM-MS-1E4B",
            length_mm=Decimal("2500"),
            width_mm=Decimal("1250"),
            thickness_mm=Decimal("5"),
            total_cost=Decimal("8200.00"),
            description="Sample MS E250 Sheet (Phase 1E.4B Assembly)",
        )
        rcl_batch, rcl_sheet = _create_dedicated_sheet(
            db,
            org_id=org.id,
            actor_id=admin.id,
            supplier_id=sup.id,
            grade=grade_ss,
            wh_id=stainless.warehouse_id,
            loc_id=stainless.id,
            heat_number="HT-RCL-1E4B",
            length_mm=Decimal("2000"),
            width_mm=Decimal("1000"),
            thickness_mm=Decimal("3"),
            total_cost=Decimal("11400.00"),
            description="Sample SS 304 Recall-Test Sheet (Phase 1E.4B)",
        )

        # Cut SS flanges + remnant (Gen-1) -> recut Gen-2 gusset bracket from remnant!
        ss_comps, ss_rems = _cut_parts(
            db,
            org_id=org.id,
            actor_id=admin.id,
            sheet=ss_sheet,
            title="Assembly SS 304 Flanges + Remnant (Sample)",
            method="LASER",
            wh_id=finished.warehouse_id,
            loc_id=finished.id,
            rem_wh_id=loc_rem.warehouse_id,
            rem_loc_id=loc_rem.id,
            parts=[
                PlannedPartInput(
                    name="Mounting Flange A", shape_type="CIRCLE", x_mm=20, y_mm=20, diameter_mm=380
                ),
                PlannedPartInput(
                    name="Mounting Flange B",
                    shape_type="CIRCLE",
                    x_mm=430,
                    y_mm=20,
                    diameter_mm=380,
                ),
                PlannedPartInput(
                    name="Mounting Flange C",
                    shape_type="CIRCLE",
                    x_mm=840,
                    y_mm=20,
                    diameter_mm=380,
                ),
            ],
        )
        ms_comps, _ = _cut_parts(
            db,
            org_id=org.id,
            actor_id=admin.id,
            sheet=ms_sheet,
            title="Assembly MS Base Plates (Sample)",
            method="PLASMA",
            wh_id=finished.warehouse_id,
            loc_id=finished.id,
            rem_wh_id=loc_rem.warehouse_id,
            rem_loc_id=loc_rem.id,
            parts=[
                PlannedPartInput(
                    name="Base Frame Plate 1",
                    shape_type="RECTANGLE",
                    x_mm=20,
                    y_mm=20,
                    length_mm=600,
                    width_mm=400,
                ),
                PlannedPartInput(
                    name="Base Frame Plate 2",
                    shape_type="RECTANGLE",
                    x_mm=650,
                    y_mm=20,
                    length_mm=600,
                    width_mm=400,
                ),
            ],
        )
        rcl_comps, _ = _cut_parts(
            db,
            org_id=org.id,
            actor_id=admin.id,
            sheet=rcl_sheet,
            title="Recall Batch SS Bearing Rings (Sample)",
            method="WATER_JET",
            wh_id=finished.warehouse_id,
            loc_id=finished.id,
            rem_wh_id=loc_rem.warehouse_id,
            rem_loc_id=loc_rem.id,
            parts=[
                PlannedPartInput(
                    name="Bearing Ring 1",
                    shape_type="RING",
                    x_mm=20,
                    y_mm=20,
                    diameter_mm=320,
                    inner_diameter_mm=150,
                ),
                PlannedPartInput(
                    name="Bearing Ring 2",
                    shape_type="RING",
                    x_mm=380,
                    y_mm=20,
                    diameter_mm=320,
                    inner_diameter_mm=150,
                ),
            ],
        )

        # Scenario 5: Gen-2 recut from ss_rems[0]!
        gen2_comps: list[uuid.UUID] = []
        if ss_rems:
            rem_item = db.get(MaterialItem, ss_rems[0])
            assert rem_item is not None
            gen2_comps, _ = _cut_parts(
                db,
                org_id=org.id,
                actor_id=admin.id,
                sheet=rem_item,
                title="Gen-2 Support Bracket from Remnant (Sample)",
                method="MANUAL",
                wh_id=finished.warehouse_id,
                loc_id=finished.id,
                rem_wh_id=loc_rem.warehouse_id,
                rem_loc_id=loc_rem.id,
                parts=[
                    PlannedPartInput(
                        name="Gen-2 Support Bracket",
                        shape_type="TRIANGLE",
                        x_mm=150,
                        y_mm=520,
                        base_mm=240,
                        height_mm=180,
                    ),
                ],
            )

        # Product 1: Industrial Mounting Assembly (with BOM + 4 serialized instances)
        prod1 = create_product(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            is_demo=True,
            payload=CreateProductRequest(
                name="Industrial Mounting Assembly",
                product_type="ASSEMBLY",
                description="Multi-material flange and frame assembly with traceable components.",
                customer_id=cust.id if cust else None,
                drawing_number="DRG-IMA-2026",
                engineering_revision="A",
                remarks=f"{SEED_MARKER}: Sample product for MSME demonstration.",
            ),
        )
        bom1 = create_bom_revision(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            payload=CreateBomRevisionRequest(
                product_id=prod1.id,
                revision_label="Rev 1",
                notes="Baseline approved assembly BOM (sample).",
                items=[
                    BomItemInput(
                        component_name="Top Flange (SS 304)",
                        component_ref="FLG-304",
                        required_qty=Decimal("1"),
                        unit="pcs",
                        material_grade_id=grade_ss.id,
                        shape_type="CIRCLE",
                        required_diameter_mm=Decimal("380"),
                        required_thickness_mm=Decimal("3"),
                        installation_position="Top Mount",
                        schematic_x_mm=Decimal("60"),
                        schematic_y_mm=Decimal("60"),
                    ),
                    BomItemInput(
                        component_name="Base Frame Plate (MS E250)",
                        component_ref="BFP-250",
                        required_qty=Decimal("1"),
                        unit="pcs",
                        material_grade_id=grade_ms.id,
                        shape_type="RECTANGLE",
                        required_length_mm=Decimal("600"),
                        required_width_mm=Decimal("400"),
                        required_thickness_mm=Decimal("5"),
                        installation_position="Base Deck",
                        schematic_x_mm=Decimal("480"),
                        schematic_y_mm=Decimal("60"),
                    ),
                    BomItemInput(
                        component_name="Remnant Support Gusset",
                        component_ref="GSB-R2",
                        required_qty=Decimal("1"),
                        unit="pcs",
                        material_grade_id=grade_ss.id,
                        shape_type="RECTANGLE",
                        is_optional=True,
                        installation_position="Corner Support",
                        schematic_x_mm=Decimal("180"),
                        schematic_y_mm=Decimal("480"),
                    ),
                ],
            ),
        )
        bom1 = approve_bom_revision(db, org_id=org.id, bom_id=bom1.id, actor_user_id=admin.id)

        wo1 = create_assembly_work_order(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            payload=CreateAssemblyWorkOrderRequest(
                product_id=prod1.id,
                bom_revision_id=bom1.id,
                target_quantity=4,
                production_ref="WO-ASM-2026-01",
                remarks=f"{SEED_MARKER}: Scenarios 1, 2, 4 & 5",
            ),
            can_read_financial=True,
        )
        wo1 = approve_assembly_work_order(
            db, org_id=org.id, wo_id=wo1.id, actor_user_id=admin.id, can_read_financial=True
        )
        i1, i2, i3, i4 = wo1.instances

        # Install the flange, plate and second-generation bracket before final inspection.
        def _inst(inst_dto, item_id, bom_item, pos):
            it = db.get(MaterialItem, item_id)
            assert it is not None
            return install_component(
                db,
                org_id=org.id,
                instance_id=inst_dto.id,
                actor_user_id=admin.id,
                payload=InstallComponentRequest(
                    material_item_id=it.id,
                    bom_item_id=bom_item.id if bom_item else None,
                    position_label=pos,
                    quantity=Decimal("1"),
                    idempotency_key=f"{SEED_MARKER}:asg:{inst_dto.serial_number}:{it.code}",
                    expected_item_version=it.version,
                    expected_instance_version=inst_dto.version,
                ),
                can_read_financial=True,
            )

        i1 = _inst(i1, ss_comps[0], bom1.items[0], "Top Mount")
        i1 = _inst(i1, ms_comps[0], bom1.items[1], "Base Deck")
        if gen2_comps:
            i1 = _inst(i1, gen2_comps[0], bom1.items[2], "Corner Support (Gen-2 Remnant)")
        i1 = inspect_product_instance(
            db,
            org_id=org.id,
            instance_id=i1.id,
            actor_user_id=admin.id,
            payload=InspectProductInstanceRequest(
                decision="PASS", remarks="Final dimensional check passed."
            ),
            can_read_financial=True,
        )
        i1 = mark_ready_for_dispatch(
            db, org_id=org.id, instance_id=i1.id, actor_user_id=admin.id, can_read_financial=True
        )

        # Register internal opaque QR code for finished product i1
        qr_code = allocate_code(db, org_id=org.id, entity_key="identifier")
        db.add(
            QRIdentifier(
                org_id=org.id,
                human_code=qr_code,
                target_type="PRODUCT_INSTANCE",
                product_instance_id=i1.id,
                code_format="QR",
                payload_mode="INTERNAL",
                payload=qr_code,
                legacy_payload=f"TRACEROOT://PRODUCT/{i1.serial_number}",
                public_token=secrets.token_urlsafe(18),
                status="ACTIVE",
                is_demo=True,
                created_by_user_id=admin.id,
            )
        )
        db.commit()

        # Scenario 2: Install Flange B into i2 -> replace with Flange C (Flange B quarantined!)
        i2 = _inst(i2, ss_comps[1], bom1.items[0], "Top Mount")
        i2 = _inst(i2, ms_comps[1], bom1.items[1], "Base Deck")
        asg_b = next(a for a in i2.assignments if a.material_item_id == ss_comps[1])
        flange_c = db.get(MaterialItem, ss_comps[2])
        assert flange_c is not None
        i2 = replace_component(
            db,
            org_id=org.id,
            instance_id=i2.id,
            assignment_id=asg_b.id,
            actor_user_id=admin.id,
            payload=ReplaceComponentRequest(
                new_material_item_id=flange_c.id,
                new_quantity=Decimal("1"),
                reason="Minor surface scratch noticed during assembly inspection (sample).",
                quarantine_location_id=loc_qrn.id,
                expected_assignment_version=asg_b.version,
                expected_new_item_version=flange_c.version,
                expected_instance_version=i2.version,
                idempotency_key=f"{SEED_MARKER}:rep:i2",
            ),
            can_read_financial=True,
        )

        # Place the batch on hold after installing its rings in two products.
        _inst(i3, rcl_comps[0], bom1.items[0], "Bearing Mount")
        _inst(i4, rcl_comps[1], bom1.items[0], "Bearing Mount")
        record_inspection(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            actor_name=admin.full_name,
            batch_id=rcl_batch.id,
            payload=RecordInspectionRequest(
                inspection_type="VISUAL",
                decision="ON_HOLD",
                inspection_date=factory_today(org.timezone),
                remarks=f"{SEED_MARKER}: Post-installation hold for recall demo.",
            ),
            request_id=f"{SEED_MARKER}:hold:{rcl_batch.id}",
        )

        # Scenario 3: Incomplete product with genuine shortage (0 Al 7075 parts available)
        prod2 = create_product(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            is_demo=True,
            payload=CreateProductRequest(
                name="Aerospace Bracket Kit",
                product_type="SUBASSEMBLY",
                description="Checks for a shortage of specialized material.",
                remarks=f"{SEED_MARKER}: Shortage demo product.",
            ),
        )
        bom2 = create_bom_revision(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            payload=CreateBomRevisionRequest(
                product_id=prod2.id,
                revision_label="Rev 1",
                items=[
                    BomItemInput(
                        component_name="Al 7075 Machined Bracket",
                        component_ref="AL7-BRK",
                        required_qty=Decimal("2"),
                        unit="pcs",
                        material_grade_id=grade_al7.id,
                        shape_type="RECTANGLE",
                        required_length_mm=Decimal("220"),
                        required_width_mm=Decimal("120"),
                        required_thickness_mm=Decimal("6"),
                        certificate_required=True,
                    ),
                ],
            ),
        )
        bom2 = approve_bom_revision(db, org_id=org.id, bom_id=bom2.id, actor_user_id=admin.id)
        create_assembly_work_order(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            payload=CreateAssemblyWorkOrderRequest(
                product_id=prod2.id,
                bom_revision_id=bom2.id,
                target_quantity=2,
                production_ref="WO-SHORT-2026-01",
                remarks=f"{SEED_MARKER}: Intentionally incomplete shortage demo.",
            ),
            can_read_financial=True,
        )

        record_audit_event(
            db,
            action="SAMPLE_ASSEMBLY_SEEDED",
            entity_type="organization",
            org_id=org.id,
            actor_user_id=admin.id,
            entity_id=org.id,
            after_state={"marker": SEED_MARKER, "recall_batch": rcl_batch.code, "qr_code": qr_code},
        )
        db.commit()
        print(f"[DONE] Seeded {SEED_MARKER} into {org.name} ({org.code}).")
        print(f"  Product 1: {prod1.code} ({bom1.code}) -> {wo1.code}")
        print(f"  Finished QR unit: {i1.serial_number} -> {qr_code}")
        print(f"  Replaced component unit: {i2.serial_number} (old flange quarantined)")
        print(
            f"  Recall test batch: {rcl_batch.code} (heat HT-RCL-1E4B, ON_HOLD) "
            f"-> {i3.serial_number}, {i4.serial_number}"
        )
        print(f"  Shortage demo: {prod2.code} ({bom2.code})")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--org-code", default="TR-001")
    p.add_argument("--apply", action="store_true")
    args = p.parse_args()
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise SystemExit("DATABASE_URL environment variable required.")
    if os.environ.get("ENVIRONMENT", "development").lower() == "production":
        raise SystemExit("Refusing to seed sample assembly data when ENVIRONMENT=production.")
    run(apply=args.apply, db_url=db_url, target_org_code=args.org_code)


if __name__ == "__main__":
    main()
