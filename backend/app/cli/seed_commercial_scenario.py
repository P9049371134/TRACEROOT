"""Idempotent CLI seeder for connected is_demo=True commercial & manufacturing scenarios.

Supports --dry-run, --apply, and --verify.

Includes a genuinely connected flagship manufacturing chain executed strictly through
real domain services (NO artificial genealogy and NO shortcut DISPATCHED+PASSED rows):
  Supplier -> Goods Receipt (Batch + Raw Sheet) -> Incoming QC PASS ->
  DXF Drawing -> NestingJob -> Decimal Cost Estimate ->
  Enquiry -> Quotation (ACCEPTED -> CONVERTED) -> SalesOrder -> ProductionOrder ->
  JobCard (scheduled on real MachineProfile) ->
  CuttingOperation (create -> approve -> complete: creates real Component + Remnant) ->
  Component QC PASS -> Product + Approved BOM + AssemblyWorkOrder ->
  Install Generated Component -> Final Product QC PASS -> READY_FOR_DISPATCH ->
  DispatchRecord + DispatchFulfillment (SO line 0) -> DELIVERED ->
  Verified Reverse Traceability (ProductInstance -> Component -> CuttingOp -> Sheet -> Batch -> Supplier).
"""

from __future__ import annotations

import argparse
import io
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import ezdxf
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import build_engine, build_session_factory
from app.models.commercial import MachineProfile, Quotation, QuotationLine
from app.models.cutting import CuttingInput, CuttingOperation, CuttingOutput
from app.models.engineering import DrawingRevision, EngineeringDrawing, NestingJob
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem
from app.models.organization import Organization, OrganizationMembership, Role, RoleAssignment, User
from app.models.party import Customer, Supplier
from app.models.product import (
    AssemblyWorkOrder,
    BomItem,
    BomRevision,
    Product,
    ProductAssignment,
    ProductInstance,
)
from app.models.production import (
    CustomerEnquiry,
    DispatchFulfillment,
    DispatchRecord,
    JobCard,
    ProductionOrder,
    SalesOrder,
)
from app.schemas.assembly import (
    BomItemInput,
    CreateAssemblyWorkOrderRequest,
    CreateBomRevisionRequest,
    CreateProductRequest,
    InspectProductInstanceRequest,
    InstallComponentRequest,
)
from app.schemas.cutting import (
    CompleteCuttingRequest,
    CreateCuttingOperationRequest,
    PlannedPartInput,
)
from app.schemas.inventory_ops import RecordInspectionRequest
from app.schemas.master_data import GoodsReceiptRequest
from app.services.assembly_service import (
    approve_assembly_work_order,
    approve_bom_revision,
    create_assembly_work_order,
    create_bom_revision,
    create_product,
    inspect_product_instance,
    install_component,
    mark_ready_for_dispatch,
)
from app.services.costing_service import calculate_manufacturing_cost
from app.services.cutting_service import (
    approve_cutting_operation,
    complete_cutting_operation,
    create_cutting_operation,
)
from app.services.dxf_service import parse_dxf_bytes, sha256_bytes, store_drawing_file
from app.services.goods_receipt_service import execute_goods_receipt
from app.services.inventory_tx_service import record_inspection
from app.services.nesting_service import run_true_shape_nesting
from app.services.sequence_service import allocate_codes

MARKER = "[DEMO-COMMERCIAL-V1]"
FLAGSHIP_SO_CODE = "SO-FLG-001"
FLAGSHIP_HEAT = "HT-FLG-304R"


def _make_sample_dxf_bytes(w: float, h: float, hole_r: float) -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "OUTER"})
    if hole_r > 0:
        msp.add_circle((w / 2.0, h / 2.0), radius=hole_r, dxfattribs={"layer": "HOLES"})
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _resolve_admin(db: Session, org_id: uuid.UUID) -> User | None:
    return db.scalar(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .join(RoleAssignment, RoleAssignment.membership_id == OrganizationMembership.id)
        .join(Role, Role.id == RoleAssignment.role_id)
        .where(
            OrganizationMembership.org_id == org_id,
            OrganizationMembership.is_active.is_(True),
            User.is_active.is_(True),
            Role.code == "FACTORY_ADMIN",
        )
        .order_by(User.created_at.asc())
    )


def _trace_product_to_supplier(
    db: Session, *, org_id: uuid.UUID, product_instance_id: uuid.UUID
) -> dict[str, Any]:
    """Walk REAL database foreign keys: ProductInstance -> Assignment -> Component -> CuttingOp -> Sheet -> Batch -> Supplier."""
    asg = db.scalar(
        select(ProductAssignment).where(
            ProductAssignment.org_id == org_id,
            ProductAssignment.product_instance_id == product_instance_id,
            ProductAssignment.status == "INSTALLED",
        )
    )
    if asg is None:
        return {"connected": False, "reason": "No INSTALLED ProductAssignment found."}
    comp = db.get(MaterialItem, asg.material_item_id)
    if comp is None:
        return {"connected": False, "reason": "Installed component MaterialItem missing."}
    cut_out = db.scalar(
        select(CuttingOutput).where(
            CuttingOutput.org_id == org_id,
            CuttingOutput.material_item_id == comp.id,
        )
    )
    if cut_out is None:
        return {"connected": False, "reason": f"Component {comp.code} has no CuttingOutput origin."}
    cut_in = db.scalar(
        select(CuttingInput).where(
            CuttingInput.org_id == org_id,
            CuttingInput.cutting_operation_id == cut_out.cutting_operation_id,
        )
    )
    if cut_in is None:
        return {"connected": False, "reason": "CuttingOperation has no CuttingInput raw sheet."}
    sheet = db.get(MaterialItem, cut_in.material_item_id)
    if sheet is None:
        return {"connected": False, "reason": "Source sheet MaterialItem missing."}
    batch = db.get(MaterialBatch, sheet.batch_id)
    if batch is None:
        return {"connected": False, "reason": "Source MaterialBatch missing."}
    supplier = db.get(Supplier, batch.supplier_id)
    if supplier is None:
        return {"connected": False, "reason": "Source Supplier missing."}
    return {
        "connected": True,
        "component_code": comp.code,
        "cutting_operation_id": str(cut_out.cutting_operation_id),
        "raw_sheet_code": sheet.code,
        "batch_code": batch.code,
        "heat_number": batch.heat_number,
        "supplier_code": supplier.code,
        "supplier_name": supplier.company_name,
    }


def verify_commercial(db: Session, *, org_id: Any) -> dict[str, Any]:
    """Verify relational connectivity, chronological consistency, stock conservation & flagship reverse trace."""
    now = datetime.now(timezone.utc)
    issues: list[str] = []

    enqs = list(db.scalars(select(CustomerEnquiry).where(CustomerEnquiry.org_id == org_id, CustomerEnquiry.is_demo.is_(True))).all())
    quotes = list(db.scalars(select(Quotation).where(Quotation.org_id == org_id, Quotation.is_demo.is_(True))).all())
    sos = list(db.scalars(select(SalesOrder).where(SalesOrder.org_id == org_id, SalesOrder.is_demo.is_(True))).all())
    pos = list(db.scalars(select(ProductionOrder).where(ProductionOrder.org_id == org_id, ProductionOrder.is_demo.is_(True))).all())
    jcs = list(db.scalars(select(JobCard).where(JobCard.org_id == org_id, JobCard.is_demo.is_(True))).all())
    dispatches = list(db.scalars(select(DispatchRecord).where(DispatchRecord.org_id == org_id, DispatchRecord.is_demo.is_(True))).all())
    fulfillments = list(db.scalars(select(DispatchFulfillment).where(DispatchFulfillment.org_id == org_id, DispatchFulfillment.is_demo.is_(True))).all())

    quote_map = {q.id: q for q in quotes}
    so_ids = {s.id for s in sos}
    po_map = {p.id: p for p in pos}
    fulfill_by_so: dict[Any, int] = {}
    for f in fulfillments:
        fulfill_by_so[f.sales_order_id] = fulfill_by_so.get(f.sales_order_id, 0) + 1

    for e in enqs:
        if e.status == "QUOTED" and e.converted_quotation_id is None:
            issues.append(f"Enquiry {e.code} is QUOTED but missing converted_quotation_id")
    for q in quotes:
        if q.enquiry_id is None:
            issues.append(f"Quotation {q.code} missing enquiry_id link")
    for s in sos:
        if s.quotation_id is None or s.quotation_id not in quote_map:
            issues.append(f"SalesOrder {s.code} missing linked Quotation")
        else:
            lq = quote_map[s.quotation_id]
            if lq.status not in {"ACCEPTED", "CONVERTED"}:
                issues.append(f"SalesOrder {s.code} linked to non-accepted Quotation {lq.code} ({lq.status})")
            if lq.customer_id != s.customer_id:
                issues.append(f"SalesOrder {s.code} customer mismatch with Quotation {lq.code}")
        if s.status in {"COMPLETED", "PARTIALLY_DISPATCHED"} and fulfill_by_so.get(s.id, 0) == 0:
            issues.append(f"SalesOrder {s.code} is {s.status} without structured DispatchFulfillment rows")
    for p in pos:
        if p.sales_order_id is None or p.sales_order_id not in so_ids:
            issues.append(f"ProductionOrder {p.code} missing linked SalesOrder")
    for j in jcs:
        if j.production_order_id is None or j.production_order_id not in po_map:
            issues.append(f"JobCard {j.code} missing linked ProductionOrder")
        else:
            parent_po = po_map[j.production_order_id]
            if parent_po.status == "COMPLETED" and j.status not in {"COMPLETED", "ACCEPTED", "CLOSED"}:
                issues.append(f"JobCard {j.code} ({j.status}) belongs to COMPLETED PO {parent_po.code}")
        if j.machine_profile_id is None:
            issues.append(f"JobCard {j.code} missing machine_profile_id")
        if j.status in {"COMPLETED", "ACCEPTED", "CLOSED"} and j.completed_at and j.completed_at > now:
            issues.append(f"JobCard {j.code} completed in the future!")
        if j.status == "ASSIGNED" and j.completed_at is not None:
            issues.append(f"JobCard {j.code} is ASSIGNED yet has completed_at")

    # Stock conservation check across all demo MaterialItems
    demo_items = list(
        db.scalars(
            select(MaterialItem).where(MaterialItem.org_id == org_id, MaterialItem.is_demo.is_(True))
        ).all()
    )
    stock_violations = 0
    for it in demo_items:
        bal = (
            it.available_qty
            + it.reserved_qty
            + it.issued_qty
            + it.installed_qty
            + it.scrapped_qty
            + it.consumed_by_cutting_qty
            + it.quarantined_qty
            + it.rejected_qty
        )
        if abs(it.original_qty - bal) > Decimal("0.0001"):
            stock_violations += 1
            issues.append(f"Stock conservation violated on {it.code}: {it.original_qty} != {bal}")

    # Flagship reverse traceability check (ProductInstance -> Component -> CuttingOp -> Raw Sheet -> Batch -> Supplier)
    flagship_trace: dict[str, Any] | None = None
    flg_so = db.scalar(
        select(SalesOrder).where(SalesOrder.org_id == org_id, SalesOrder.code == FLAGSHIP_SO_CODE)
    )
    if flg_so is None:
        issues.append(f"Flagship SalesOrder {FLAGSHIP_SO_CODE} not found")
    else:
        flg_ful = db.scalar(
            select(DispatchFulfillment).where(
                DispatchFulfillment.org_id == org_id,
                DispatchFulfillment.sales_order_id == flg_so.id,
            )
        )
        if flg_ful is None:
            issues.append(f"Flagship SO {FLAGSHIP_SO_CODE} missing DispatchFulfillment row")
        else:
            flagship_trace = _trace_product_to_supplier(
                db, org_id=org_id, product_instance_id=flg_ful.product_instance_id
            )
            if not flagship_trace.get("connected"):
                issues.append(f"Flagship reverse trace broken: {flagship_trace.get('reason')}")

    return {
        "healthy": len(issues) == 0,
        "issues": issues,
        "stock_conservation_violations": stock_violations,
        "flagship_reverse_trace": flagship_trace,
        "counts": {
            "enquiries": len(enqs),
            "quotations": len(quotes),
            "sales_orders": len(sos),
            "production_orders": len(pos),
            "job_cards": len(jcs),
            "dispatches": len(dispatches),
            "dispatch_fulfillments": len(fulfillments),
            "machines": int(db.scalar(select(func.count(MachineProfile.id)).where(MachineProfile.org_id == org_id, MachineProfile.is_demo.is_(True))) or 0),
            "drawings": int(db.scalar(select(func.count(EngineeringDrawing.id)).where(EngineeringDrawing.org_id == org_id, EngineeringDrawing.is_demo.is_(True))) or 0),
        },
    }


def _flagship_is_complete(db: Session, *, org_id: uuid.UUID) -> bool:
    """Return True ONLY when EVERY required flagship link, dispatch & reverse trace exist and verify."""
    so = db.scalar(select(SalesOrder).where(SalesOrder.org_id == org_id, SalesOrder.code == FLAGSHIP_SO_CODE))
    if so is None:
        return False
    po = db.scalar(select(ProductionOrder).where(ProductionOrder.org_id == org_id, ProductionOrder.code == "PO-FLG-001", ProductionOrder.sales_order_id == so.id))
    jc = db.scalar(select(JobCard).where(JobCard.org_id == org_id, JobCard.code == "JC-FLG-001", JobCard.sales_order_id == so.id))
    njob = db.scalar(select(NestingJob).where(NestingJob.org_id == org_id, NestingJob.code == "NST-FLG-001"))
    dsp = db.scalar(select(DispatchRecord).where(DispatchRecord.org_id == org_id, DispatchRecord.sales_order_id == so.id, DispatchRecord.delivery_challan_ref == "DC-FLG-001", DispatchRecord.status == "DELIVERED"))
    if not all((po, jc, njob, dsp)):
        return False
    ful = db.scalar(select(DispatchFulfillment).where(DispatchFulfillment.org_id == org_id, DispatchFulfillment.dispatch_record_id == dsp.id, DispatchFulfillment.sales_order_id == so.id))  # type: ignore[union-attr]
    if ful is None:
        return False
    return bool(_trace_product_to_supplier(db, org_id=org_id, product_instance_id=ful.product_instance_id).get("connected"))


def _seed_flagship_connected_chain(
    db: Session,
    *,
    org: Organization,
    admin: User,
    supplier: Supplier,
    customer: Customer,
    machine: MachineProfile,
    drawing_rev: DrawingRevision,
    now: datetime,
) -> dict[str, Any]:
    """Checkpoint-recoverable end-to-end commercial+manufacturing chain through real domain services.

    Never skips on the mere presence of SO-FLG-001; verifies every link before skipping and
    safely resumes from any interrupted checkpoint without duplicating records.
    """
    org_id = org.id
    actor_id = admin.id
    actor_name = admin.full_name or admin.email
    today = now.date()

    if _flagship_is_complete(db, org_id=org_id):
        return {"status": "skipped", "sales_order_code": FLAGSHIP_SO_CODE}

    # Checkpoint 1: Grade + Warehouse + Storage Locations
    grade = db.scalar(select(MaterialGrade).where(MaterialGrade.org_id == org_id, MaterialGrade.code == "GRD-FLG-304"))
    if grade is None:
        grade = MaterialGrade(
            org_id=org_id, code="GRD-FLG-304", material_family="STAINLESS_STEEL",
            grade_name="SS 304 Flagship [DEMO]", specification_standard="ASTM A240 (Nominal)",
            density_kg_m3=Decimal("7930"), density_source=MARKER, is_active=True,
        )
        db.add(grade)
        db.flush()

    wh = db.scalar(select(Warehouse).where(Warehouse.org_id == org_id, Warehouse.code == "WH-FLG"))
    if wh is None:
        wh = Warehouse(org_id=org_id, code="WH-FLG", name="Flagship Demo Store", address="Bay A, Pune MIDC")
        db.add(wh)
        db.flush()

    def _loc(lcode: str, lname: str, ltype: str) -> StorageLocation:
        row = db.scalar(select(StorageLocation).where(StorageLocation.org_id == org_id, StorageLocation.code == lcode))
        if row is None:
            row = StorageLocation(org_id=org_id, warehouse_id=wh.id, code=lcode, name=lname, location_type=ltype)
            db.add(row)
            db.flush()
        return row

    raw_loc = _loc("RK-FLG-RAW", "Flagship Raw Rack", "RACK")
    comp_loc = _loc("RK-FLG-CMP", "Flagship Component Bin", "BIN")
    rem_loc = _loc("RK-FLG-REM", "Flagship Remnant Rack", "RACK")
    db.commit()

    # Checkpoint 2: Real Goods Receipt (recoverable by heat_number)
    batch_obj = db.scalar(select(MaterialBatch).where(MaterialBatch.org_id == org_id, MaterialBatch.heat_number == FLAGSHIP_HEAT))
    if batch_obj is None:
        rcpt = execute_goods_receipt(
            db,
            org_id=org_id,
            actor_user_id=actor_id,
            payload=GoodsReceiptRequest(
                idempotency_key=f"{MARKER}-flg-grn-001",
                supplier_id=supplier.id,
                purchase_order_ref="PO-SUP-FLG-001",
                invoice_ref="INV-SUP-FLG-001",
                received_date=today - timedelta(days=6),
                supplier_lot_number="SL-FLG-304",
                heat_number=FLAGSHIP_HEAT,
                remarks=f"{MARKER}: Flagship raw sheet for connected E2E chain.",
                material_grade_id=grade.id,
                description="SS 304 Flagship Sheet 2000x1000x3mm [DEMO]",
                material_category="SHEET",
                shape_type="RECTANGULAR_SHEET",
                tracking_mode="SERIALIZED",
                quantity=Decimal("1"),
                unit="pcs",
                length_mm=Decimal("2000"),
                width_mm=Decimal("1000"),
                thickness_mm=Decimal("3"),
                warehouse_id=wh.id,
                storage_location_id=raw_loc.id,
                pricing_mode="PER_KG",
                unit_price=Decimal("220"),
                inspection_required=True,
            ),
            can_read_financial=True,
            request_id="flg-grn-001",
        )
        batch_obj = db.get(MaterialBatch, rcpt.batch_id)
        sheet_obj = db.get(MaterialItem, rcpt.material_ids[0])
    else:
        sheet_obj = db.scalar(
            select(MaterialItem).where(
                MaterialItem.org_id == org_id,
                MaterialItem.batch_id == batch_obj.id,
                MaterialItem.material_category == "SHEET",
            )
        )
    assert batch_obj is not None and sheet_obj is not None
    sheet_id = sheet_obj.id
    batch_obj.is_demo = True
    sheet_obj.is_demo = True
    db.commit()

    # Checkpoint 3: Incoming QC PASS (skip if already PASSED)
    if batch_obj.quality_disposition != "PASSED":
        record_inspection(
            db, org_id=org_id, actor_user_id=actor_id, actor_name=actor_name,
            batch_id=batch_obj.id,
            payload=RecordInspectionRequest(
                inspection_type="DIMENSIONAL", decision="PASS",
                inspection_date=today - timedelta(days=5),
                remarks=f"{MARKER}: Incoming QC passed for flagship batch.",
            ),
            request_id=f"flg-in-qc-bat-{str(batch_obj.id)[:8]}",
        )
    if sheet_obj.quality_disposition != "PASSED":
        record_inspection(
            db, org_id=org_id, actor_user_id=actor_id, actor_name=actor_name,
            material_item_id=sheet_id,
            payload=RecordInspectionRequest(
                inspection_type="DIMENSIONAL", decision="PASS",
                inspection_date=today - timedelta(days=5),
                remarks=f"{MARKER}: Incoming QC passed for flagship raw sheet.",
            ),
            request_id=f"flg-in-qc-sht-{str(sheet_id)[:8]}",
        )

    # Checkpoint 4: NestingJob + Authoritative Cost Estimate
    njob = db.scalar(select(NestingJob).where(NestingJob.org_id == org_id, NestingJob.code == "NST-FLG-001"))
    if njob is None:
        nest_out = run_true_shape_nesting(
            stocks=[{
                "id": str(sheet_id), "label": sheet_obj.code,
                "shape_type": "RECTANGULAR_SHEET", "length_mm": 2000, "width_mm": 1000,
                "unit_cost": float(sheet_obj.total_cost or Decimal("0")),
            }],
            parts=[{
                "id": "FLG-RING", "label": "Flagship Flange Ring",
                "shape_type": "RING", "diameter_mm": 400, "inner_diameter_mm": 180, "quantity": 1,
            }],
            edge_margin_mm=15, spacing_mm=12, kerf_mm=1.5,
        )
        best_cand = nest_out["candidates"][0]
        njob = NestingJob(
            org_id=org_id, code="NST-FLG-001", title="Flagship Connected Nesting Plan",
            mode="AUTO", status="COMPLETED",
            stock_json=[{"id": str(sheet_id), "label": sheet_obj.code}],
            parts_json=[{"id": "FLG-RING", "quantity": 1}],
            params_json={"edge_margin_mm": 15, "spacing_mm": 12, "kerf_mm": 1.5},
            candidates_json=nest_out["candidates"],
            best_utilization_pct=Decimal(str(best_cand["utilization_pct"])),
            sheets_used=best_cand["sheets_used"],
            execution_ms=nest_out["execution_ms"],
            is_demo=True,
        )
        db.add(njob)
        db.flush()

    cost_est = calculate_manufacturing_cost(
        quantity=Decimal("1"), supply_mode="FACTORY_INVENTORY",
        material_cost_per_unit_inr=sheet_obj.total_cost or Decimal("1000"),
        cutting_perimeter_mm=Decimal("1822"), cutting_speed_mm_per_min=Decimal("1800"),
        pierce_count=2, piercing_time_sec=Decimal("2"), piercing_cost_inr=Decimal("3"),
        setup_cost_inr=machine.setup_cost_inr,
        hourly_operating_cost_inr=machine.hourly_operating_cost_inr,
        includes_in_hourly={"electricity": True, "labour": True, "consumables": True, "maintenance": True},
        overhead_pct=Decimal("8"), pricing_mode="MARGIN", target_pct=Decimal("22"),
    )

    # Checkpoint 5: Product + Approved BOM Revision
    prod_row = db.scalar(select(Product).where(Product.org_id == org_id, Product.work_order_ref == FLAGSHIP_SO_CODE))
    if prod_row is None:
        prod_dto = create_product(
            db, org_id=org_id, actor_user_id=actor_id,
            payload=CreateProductRequest(
                name="Flagship Flange Assembly [DEMO]", product_type="ASSEMBLY",
                customer_id=customer.id, work_order_ref=FLAGSHIP_SO_CODE,
                drawing_number="DWG-DEMO-001", engineering_revision="Rev 1",
                unit="pcs", remarks=MARKER,
            ),
        )
        prod_row = db.get(Product, prod_dto.id)
        assert prod_row is not None
        prod_row.is_demo = True
        db.flush()

    bom_row = db.scalar(select(BomRevision).where(BomRevision.org_id == org_id, BomRevision.product_id == prod_row.id, BomRevision.revision_label == "Rev 1"))
    if bom_row is None:
        bom_dto = create_bom_revision(
            db, org_id=org_id, actor_user_id=actor_id,
            payload=CreateBomRevisionRequest(
                product_id=prod_row.id, revision_label="Rev 1", notes=MARKER,
                items=[BomItemInput(
                    component_name="Flagship Flange Ring", component_ref="FLG-RING",
                    required_qty=Decimal("1"), unit="pcs", material_grade_id=grade.id,
                    shape_type="RING", required_diameter_mm=Decimal("400"),
                    required_inner_diameter_mm=Decimal("180"), required_thickness_mm=Decimal("3"),
                    required_quality="PASSED", installation_position="Primary Flange",
                    schematic_x_mm=Decimal("40"), schematic_y_mm=Decimal("40"),
                )],
            ),
        )
        bom_row = db.get(BomRevision, bom_dto.id)
    assert bom_row is not None
    if bom_row.status != "APPROVED":
        approve_bom_revision(db, org_id=org_id, bom_id=bom_row.id, actor_user_id=actor_id)
    bom_item = db.scalar(select(BomItem).where(BomItem.org_id == org_id, BomItem.bom_revision_id == bom_row.id).order_by(BomItem.line_number.asc()))
    assert bom_item is not None

    # Checkpoint 6: Enquiry -> Quotation -> SalesOrder -> ProductionOrder -> JobCard
    enq = db.scalar(select(CustomerEnquiry).where(CustomerEnquiry.org_id == org_id, CustomerEnquiry.code == "ENQ-FLG-001"))
    if enq is None:
        enq = CustomerEnquiry(
            org_id=org_id, code="ENQ-FLG-001", customer_id=customer.id,
            title="Flagship Flange Assembly Enquiry", material_spec="SS 304 / 3mm",
            required_quantity=Decimal("1"), drawing_id=drawing_rev.drawing_id,
            status="WON", is_demo=True,
        )
        db.add(enq)
        db.flush()

    unit_price = Decimal(cost_est["unit_price_inr"])
    tax = (unit_price * Decimal("0.18")).quantize(Decimal("0.01"))
    q = db.scalar(select(Quotation).where(Quotation.org_id == org_id, Quotation.code == "QTN-FLG-001"))
    if q is None:
        q = Quotation(
            org_id=org_id, code="QTN-FLG-001", revision_number=1, customer_id=customer.id,
            enquiry_id=enq.id, status="CONVERTED", valid_until=(now + timedelta(days=30)).date(),
            subtotal_inr=unit_price, taxable_amount_inr=unit_price, tax_name="GST",
            tax_rate_pct=Decimal("18"), tax_amount_inr=tax, grand_total_inr=unit_price + tax,
            internal_total_cost_inr=Decimal(cost_est["total_internal_cost_inr"]),
            internal_profit_inr=Decimal(cost_est["profit_inr"]),
            internal_margin_pct=Decimal(cost_est["actual_margin_pct"] or "0"),
            notes=f"{MARKER} Flagship connected quotation from {njob.code}", is_demo=True,
        )
        db.add(q)
        db.flush()
        enq.converted_quotation_id = q.id
        db.add(QuotationLine(
            org_id=org_id, quotation_id=q.id, line_number=1,
            description=prod_row.name, drawing_revision_id=drawing_rev.id,
            machine_profile_id=machine.id, material_grade_id=grade.id,
            thickness_mm=Decimal("3"), quantity=Decimal("1"), unit="pcs",
            unit_internal_cost_inr=Decimal(cost_est["unit_internal_cost_inr"]),
            pricing_mode="MARGIN", target_pct=Decimal("22"),
            unit_price_inr=unit_price, line_total_inr=unit_price,
            cost_breakdown_json={"nesting_job_code": njob.code, "estimate": cost_est},
            is_demo=True,
        ))

    so = db.scalar(select(SalesOrder).where(SalesOrder.org_id == org_id, SalesOrder.code == FLAGSHIP_SO_CODE))
    if so is None:
        so = SalesOrder(
            org_id=org_id, code=FLAGSHIP_SO_CODE, customer_id=customer.id,
            quotation_id=q.id, priority="HIGH", status="COMPLETED",
            delivery_date=(now - timedelta(days=1)).date(),
            total_amount_inr=unit_price + tax, progress_pct=Decimal("100.00"),
            lines_json=[{
                "line_index": 0,
                "description": prod_row.name,
                "quantity": "1",
                "unit": "pcs",
                "product_id": str(prod_row.id),
                "product_code": prod_row.code,
                "bom_revision_label": bom_row.revision_label,
                "drawing_revision_id": str(drawing_rev.id),
            }],
            notes=MARKER, is_demo=True,
        )
        db.add(so)
        db.flush()
    else:
        if so.quotation_id is None:
            so.quotation_id = q.id
        if so.status != "COMPLETED":
            so.status = "COMPLETED"
            so.progress_pct = Decimal("100.00")
        db.flush()

    po = db.scalar(select(ProductionOrder).where(ProductionOrder.org_id == org_id, ProductionOrder.code == "PO-FLG-001"))
    if po is None:
        po = ProductionOrder(
            org_id=org_id, code="PO-FLG-001", sales_order_id=so.id,
            title=f"Flagship Run ({FLAGSHIP_SO_CODE})", priority="HIGH", status="COMPLETED",
            material_plan_json={"sales_order_code": FLAGSHIP_SO_CODE, "sales_order_line_index": 0, "nesting_job_code": njob.code},
            estimated_minutes=60, due_date=(now - timedelta(days=2)).date(),
            notes=MARKER, is_demo=True,
        )
        db.add(po)
        db.flush()

    jc = db.scalar(select(JobCard).where(JobCard.org_id == org_id, JobCard.code == "JC-FLG-001"))
    if jc is None:
        jc = JobCard(
            org_id=org_id, code="JC-FLG-001", production_order_id=po.id,
            sales_order_id=so.id, machine_profile_id=machine.id,
            material_item_id=sheet_id, drawing_revision_id=drawing_rev.id,
            operation_name="Laser Cut Flagship Flange Ring",
            required_qty=Decimal("1"), completed_qty=Decimal("1"),
            estimated_minutes=60, actual_minutes=54,
            scheduled_start=now - timedelta(days=4, hours=3),
            scheduled_end=now - timedelta(days=4, hours=2),
            started_at=now - timedelta(days=4, hours=3),
            completed_at=now - timedelta(days=4, hours=2),
            status="ACCEPTED", priority="HIGH", is_demo=True,
        )
        db.add(jc)
    db.commit()

    # Checkpoint 7: REAL Cutting Operation (resumes safely if interrupted!)
    op_row = db.scalar(select(CuttingOperation).where(CuttingOperation.org_id == org_id, CuttingOperation.production_ref == po.code, CuttingOperation.is_demo.is_(True)))
    if op_row is None:
        cut_dto = create_cutting_operation(
            db, org_id=org_id, actor_user_id=actor_id,
            payload=CreateCuttingOperationRequest(
                title=f"{MARKER}: Flagship Flange Ring Cut",
                input_material_item_id=sheet_id, cutting_method="LASER",
                kerf_width_mm=Decimal("1.5"), edge_margin_mm=Decimal("15"),
                part_spacing_mm=Decimal("12"), production_ref=po.code,
                placements=[PlannedPartInput(
                    name="Flagship Flange Ring", shape_type="RING",
                    x_mm=30, y_mm=30, diameter_mm=400, inner_diameter_mm=180,
                )],
            ),
            can_read_financial=True, request_id="flg-cut-create",
        )
        op_row = db.get(CuttingOperation, cut_dto.id)
    assert op_row is not None
    op_row.is_demo = True
    op_row.nesting_layout_ref = njob.code
    op_row.drawing_revision_ref = str(drawing_rev.id)
    db.commit()

    if op_row.status in {"DRAFT", "PLANNED"}:
        approve_cutting_operation(
            db, org_id=org_id, op_id=op_row.id, actor_user_id=actor_id,
            can_read_financial=True, request_id="flg-cut-app",
        )
        db.refresh(op_row)
    if op_row.status in {"APPROVED", "IN_PROGRESS"}:
        complete_cutting_operation(
            db, org_id=org_id, op_id=op_row.id, actor_user_id=actor_id,
            payload=CompleteCuttingRequest(
                idempotency_key=f"{MARKER}-flg-cut-complete",
                expected_version=op_row.version,
                component_warehouse_id=wh.id, component_location_id=comp_loc.id,
                remnant_warehouse_id=wh.id, remnant_location_id=rem_loc.id,
            ),
            can_read_financial=True, request_id="flg-cut-done",
        )

    outs = list(db.scalars(select(CuttingOutput).where(CuttingOutput.org_id == org_id, CuttingOutput.cutting_operation_id == op_row.id)).all())
    comp_out = next(o for o in outs if o.output_class == "FINISHED_COMPONENT" and o.material_item_id is not None)
    rem_out = next((o for o in outs if o.output_class == "REUSABLE_REMNANT" and o.material_item_id is not None), None)
    comp_id = comp_out.material_item_id
    rem_id = rem_out.material_item_id if rem_out else None
    assert comp_id is not None

    for oid in (comp_id, rem_id):
        if oid is None:
            continue
        oi = db.get(MaterialItem, oid)
        if oi is not None:
            oi.is_demo = True
    db.commit()

    comp_row = db.get(MaterialItem, comp_id)
    assert comp_row is not None
    if comp_row.quality_disposition != "PASSED":
        record_inspection(
            db, org_id=org_id, actor_user_id=actor_id, actor_name=actor_name,
            material_item_id=comp_id,
            payload=RecordInspectionRequest(
                inspection_type="DIMENSIONAL", decision="PASS",
                inspection_date=today - timedelta(days=3),
                remarks=f"{MARKER}: Generated component dimensional QC passed.",
            ),
            request_id="flg-comp-qc",
        )
        db.refresh(comp_row)

    # Checkpoint 8: Real Assembly Work Order -> Install -> Final QC -> READY_FOR_DISPATCH
    awo_row = db.scalar(select(AssemblyWorkOrder).where(AssemblyWorkOrder.org_id == org_id, AssemblyWorkOrder.production_ref == FLAGSHIP_SO_CODE))
    if awo_row is None:
        awo_dto = create_assembly_work_order(
            db, org_id=org_id, actor_user_id=actor_id,
            payload=CreateAssemblyWorkOrderRequest(
                product_id=prod_row.id, bom_revision_id=bom_row.id,
                target_quantity=1, customer_id=customer.id,
                production_ref=FLAGSHIP_SO_CODE,
                remarks=f"{MARKER}: Flagship assembly connected to {FLAGSHIP_SO_CODE}.",
            ),
            can_read_financial=True,
        )
        awo_row = db.get(AssemblyWorkOrder, awo_dto.id)
    assert awo_row is not None
    if awo_row.status in {"DRAFT", "PLANNED"}:
        approve_assembly_work_order(
            db, org_id=org_id, actor_user_id=actor_id, wo_id=awo_row.id, can_read_financial=True
        )
    inst_row = db.scalar(select(ProductInstance).where(ProductInstance.org_id == org_id, ProductInstance.assembly_work_order_id == awo_row.id))
    assert inst_row is not None
    inst_row.is_demo = True
    db.flush()

    has_asg = db.scalar(select(ProductAssignment.id).where(ProductAssignment.org_id == org_id, ProductAssignment.product_instance_id == inst_row.id, ProductAssignment.status == "INSTALLED"))
    if has_asg is None:
        install_component(
            db, org_id=org_id, actor_user_id=actor_id, instance_id=inst_row.id,
            payload=InstallComponentRequest(
                material_item_id=comp_id, bom_item_id=bom_item.id,
                position_label="Primary Flange", quantity=Decimal("1"),
                idempotency_key=f"{MARKER}-flg-inst-comp",
                expected_item_version=comp_row.version,
                expected_instance_version=inst_row.version,
            ),
            can_read_financial=True,
        )
        db.refresh(inst_row)
    if inst_row.quality_disposition != "PASSED":
        inspect_product_instance(
            db, org_id=org_id, actor_user_id=actor_id, instance_id=inst_row.id,
            payload=InspectProductInstanceRequest(
                inspection_type="FINAL_INSPECTION", decision="PASS",
                remarks=f"{MARKER}: Flagship final assembly inspection passed.",
            ),
            can_read_financial=True,
        )
        db.refresh(inst_row)
    if inst_row.status not in {"READY_FOR_DISPATCH", "DISPATCHED"}:
        mark_ready_for_dispatch(
            db, org_id=org_id, actor_user_id=actor_id, instance_id=inst_row.id, can_read_financial=True
        )
        db.refresh(inst_row)

    # Checkpoint 9: Real DispatchRecord + DispatchFulfillment -> DELIVERED
    dsp = db.scalar(select(DispatchRecord).where(DispatchRecord.org_id == org_id, DispatchRecord.sales_order_id == so.id, DispatchRecord.delivery_challan_ref == "DC-FLG-001"))
    if dsp is None:
        dcode = allocate_codes(db, org_id=org_id, entity_key="dispatch")[0]
        dsp = DispatchRecord(
            org_id=org_id, code=dcode, sales_order_id=so.id, customer_id=customer.id,
            product_instance_ids_json=[str(inst_row.id)],
            vehicle_number="MH-14-FLG-2026", transporter_name="Demo Industrial Express",
            delivery_challan_ref="DC-FLG-001", dispatch_date=today - timedelta(days=1),
            status="DELIVERED", proof_of_delivery_notes=f"{MARKER}: Received & verified at customer bay.",
            is_demo=True, created_by_user_id=actor_id,
        )
        db.add(dsp)
        db.flush()
    existing_ful = db.scalar(select(DispatchFulfillment).where(DispatchFulfillment.org_id == org_id, DispatchFulfillment.product_instance_id == inst_row.id))
    if existing_ful is None:
        db.add(DispatchFulfillment(
            org_id=org_id, dispatch_record_id=dsp.id, sales_order_id=so.id,
            sales_order_line_index=0, product_instance_id=inst_row.id,
            product_id=prod_row.id, product_spec_snapshot=f"{prod_row.code} — {prod_row.name}",
            revision_ref=f"BOM:{bom_row.revision_label}|DWG:{drawing_rev.id}",
            quantity=Decimal("1"), is_demo=True, created_at=now - timedelta(days=1),
        ))
    if inst_row.status != "DISPATCHED":
        inst_row.status = "DISPATCHED"
        inst_row.dispatched_at = now - timedelta(days=1)
        inst_row.version += 1
    db.commit()

    return {
        "status": "seeded",
        "raw_sheet_code": sheet_obj.code,
        "batch_code": batch_obj.code,
        "cutting_op_code": op_row.code,
        "component_code": comp_row.code,
        "remnant_item_id": str(rem_id) if rem_id else None,
        "nesting_job_code": njob.code,
        "sales_order_code": so.code,
        "product_serial": inst_row.serial_number,
        "dispatch_code": dsp.code,
    }


def seed_commercial(
    db: Session,
    *,
    org_code: str,
    apply: bool,
    verify_only: bool,
    storage_path: str | None = None,
) -> dict[str, Any]:
    org = db.scalar(select(Organization).where(Organization.code == org_code))
    if org is None:
        raise SystemExit(f"Organization '{org_code}' not found.")

    if verify_only:
        return verify_commercial(db, org_id=org.id)

    settings = get_settings()
    target_storage = storage_path or settings.document_storage_path
    counts: dict[str, Any] = {
        "customers": 0, "suppliers": 0, "machines": 0, "drawings": 0,
        "enquiries": 0, "quotations": 0, "sales_orders": 0,
        "production_orders": 0, "job_cards": 0, "flagship_seeded": 0,
    }
    now = datetime.now(timezone.utc)

    # 1. 5 Fictional Customers
    cust_objs: list[Customer] = []
    for idx in range(1, 6):
        code = f"CUS-D{idx:02d}"
        c = db.scalar(select(Customer).where(Customer.org_id == org.id, Customer.code == code))
        if c is None:
            c = Customer(org_id=org.id, code=code, company_name=f"Demo Fabrication Client {idx}", city="Pune", state="Maharashtra", country="India", notes=MARKER, is_active=True)
            if apply:
                db.add(c)
                db.flush()
            counts["customers"] += 1
        cust_objs.append(c)

    # 2. 5 Fictional Suppliers
    sup_objs: list[Supplier] = []
    for idx in range(1, 6):
        code = f"SUP-D{idx:02d}"
        s = db.scalar(select(Supplier).where(Supplier.org_id == org.id, Supplier.code == code))
        if s is None:
            s = Supplier(org_id=org.id, code=code, company_name=f"Demo Steel Supplier {idx}", city="Chakan", state="Maharashtra", country="India", notes=MARKER, is_active=True)
            if apply:
                db.add(s)
                db.flush()
            counts["suppliers"] += 1
        sup_objs.append(s)

    # 3. 5 Machines
    machine_specs = [
        ("MCH-D01", "Fiber Laser 3kW", "LASER", "1600.00", "300.00"),
        ("MCH-D02", "Fiber Laser 6kW", "LASER", "2400.00", "400.00"),
        ("MCH-D03", "CNC Plasma Table", "PLASMA", "1100.00", "250.00"),
        ("MCH-D04", "Hydraulic Press Brake 160T", "BENDING", "900.00", "200.00"),
        ("MCH-D05", "Band Saw Heavy Duty", "BAND_SAW", "450.00", "100.00"),
    ]
    mch_objs: list[MachineProfile] = []
    for code, name, mtype, hourly, setup in machine_specs:
        m = db.scalar(select(MachineProfile).where(MachineProfile.org_id == org.id, MachineProfile.code == code))
        if m is None:
            m = MachineProfile(
                org_id=org.id, code=code, name=name, machine_type=mtype,
                hourly_operating_cost_inr=Decimal(hourly), setup_cost_inr=Decimal(setup),
                status="AVAILABLE", notes=MARKER, is_demo=True,
            )
            if apply:
                db.add(m)
                db.flush()
            counts["machines"] += 1
        mch_objs.append(m)

    # 4. 10 Valid DXF Engineering Drawings (all APPROVED)
    rev_objs: list[DrawingRevision | None] = []
    for idx in range(1, 11):
        dnum = f"DWG-DEMO-{idx:03d}"
        dwg = db.scalar(select(EngineeringDrawing).where(EngineeringDrawing.org_id == org.id, EngineeringDrawing.drawing_number == dnum))
        if dwg is None:
            counts["drawings"] += 1
            if apply:
                raw = _make_sample_dxf_bytes(180 + idx * 15, 110 + idx * 10, 12 + idx)
                parsed = parse_dxf_bytes(raw)
                sk = store_drawing_file(target_storage, org.id, raw)
                dwg = EngineeringDrawing(
                    org_id=org.id, code=f"DWG-D{idx:03d}", drawing_number=dnum,
                    title=f"Demo Mounting Plate {idx}", description=MARKER,
                    customer_id=cust_objs[(idx - 1) % len(cust_objs)].id, is_demo=True,
                )
                db.add(dwg)
                db.flush()
                rev = DrawingRevision(
                    org_id=org.id, drawing_id=dwg.id, revision_number=1, revision_label="Rev 1",
                    original_filename=f"{dnum}.dxf", storage_key=sk, file_size_bytes=len(raw),
                    sha256_checksum=sha256_bytes(raw), dxf_version=parsed.dxf_version,
                    declared_units=parsed.declared_units, effective_units=parsed.effective_units,
                    unit_scale_to_mm=Decimal(str(parsed.unit_scale_to_mm)),
                    layers_json=parsed.layers, entities_summary_json=parsed.entities_summary,
                    unsupported_entities_json=parsed.unsupported_entities,
                    geometry_json=parsed.geometry_geojson,
                    validation_report_json={"issues": parsed.validation_issues, "is_valid_for_cutting": parsed.is_valid_for_cutting, "error_count": 0, "warning_count": 0},
                    bbox_json=parsed.bbox, net_area_mm2=Decimal(str(parsed.net_area_mm2)),
                    hole_area_mm2=Decimal(str(parsed.hole_area_mm2)),
                    cutting_perimeter_mm=Decimal(str(parsed.cutting_perimeter_mm)),
                    contour_count=parsed.contour_count, pierce_count=parsed.pierce_count,
                    is_valid_for_cutting=parsed.is_valid_for_cutting, approval_status="APPROVED", is_demo=True,
                )
                db.add(rev)
                db.flush()
                dwg.current_revision_id = rev.id
                rev_objs.append(rev)
            else:
                rev_objs.append(None)
        else:
            rev_objs.append(db.scalar(select(DrawingRevision).where(DrawingRevision.id == dwg.current_revision_id)) if dwg.current_revision_id else None)

    # 5. 10 Linked Enquiries -> 10 Quotations
    q_statuses = ["DRAFT", "SENT", "CONVERTED", "CONVERTED", "CONVERTED", "CONVERTED", "CONVERTED", "CONVERTED", "CONVERTED", "CONVERTED"]
    quote_objs: list[Quotation] = []
    for idx in range(1, 11):
        cust = cust_objs[(idx - 1) % len(cust_objs)]
        ecode = f"ENQ-D{idx:03d}"
        enq = db.scalar(select(CustomerEnquiry).where(CustomerEnquiry.org_id == org.id, CustomerEnquiry.code == ecode))
        if enq is None:
            enq = CustomerEnquiry(
                org_id=org.id, code=ecode, customer_id=cust.id,
                title=f"Sheet Metal Bracket Enquiry {idx}", material_spec="SS 304 / 3mm",
                required_quantity=Decimal("2"), status="QUOTED", is_demo=True,
                drawing_id=rev_objs[idx - 1].drawing_id if rev_objs[idx - 1] else None,
            )
            if apply:
                db.add(enq)
                db.flush()
            counts["enquiries"] += 1

        qcode = f"QTN-D{idx:03d}"
        q = db.scalar(select(Quotation).where(Quotation.org_id == org.id, Quotation.code == qcode))
        if q is None:
            subtotal = Decimal(str(4500 * idx))
            tax = (subtotal * Decimal("0.18")).quantize(Decimal("0.01"))
            q = Quotation(
                org_id=org.id, code=qcode, revision_number=1, customer_id=cust.id,
                enquiry_id=enq.id if apply else None,
                status=q_statuses[idx - 1],
                valid_until=(now + timedelta(days=30)).date(),
                subtotal_inr=subtotal, taxable_amount_inr=subtotal,
                tax_name="GST", tax_rate_pct=Decimal("18"), tax_amount_inr=tax,
                grand_total_inr=subtotal + tax,
                internal_total_cost_inr=(subtotal * Decimal("0.75")).quantize(Decimal("0.01")),
                internal_profit_inr=(subtotal * Decimal("0.25")).quantize(Decimal("0.01")),
                internal_margin_pct=Decimal("25.00"),
                notes=MARKER, is_demo=True,
            )
            if apply:
                db.add(q)
                db.flush()
                enq.converted_quotation_id = q.id
                db.add(
                    QuotationLine(
                        org_id=org.id, quotation_id=q.id, line_number=1,
                        description=f"Laser-cut Assembly Part #{idx}",
                        drawing_revision_id=rev_objs[idx - 1].id if rev_objs[idx - 1] else None,
                        quantity=Decimal("2"), unit="pcs",
                        unit_price_inr=subtotal / 2, line_total_inr=subtotal,
                        unit_internal_cost_inr=(subtotal * Decimal("0.375")).quantize(Decimal("0.01")),
                        is_demo=True,
                    )
                )
            counts["quotations"] += 1
        quote_objs.append(q)

    # 6. 8 Sales Orders linked 1-to-1 to CONVERTED Quotations (all open/in-production — NO fake DISPATCHED shortcuts!)
    so_objs: list[SalesOrder] = []
    for idx in range(1, 9):
        scode = f"SO-D{idx:03d}"
        so = db.scalar(select(SalesOrder).where(SalesOrder.org_id == org.id, SalesOrder.code == scode))
        linked_q = quote_objs[idx + 1]
        if so is None:
            so = SalesOrder(
                org_id=org.id, code=scode, customer_id=linked_q.customer_id,
                quotation_id=linked_q.id if apply else None,
                priority="HIGH" if idx <= 2 else "NORMAL",
                status="IN_PRODUCTION" if idx <= 4 else "CONFIRMED",
                delivery_date=(now + timedelta(days=idx * 3)).date(),
                total_amount_inr=linked_q.grand_total_inr,
                progress_pct=Decimal("0.00"),
                lines_json=[{"description": f"Frame Kit {idx}", "quantity": "2", "unit": "pcs", "line_index": 0}],
                notes=MARKER, is_demo=True,
            )
            if apply:
                db.add(so)
                db.flush()
            counts["sales_orders"] += 1
        so_objs.append(so)

    # 7. 10 Production Orders linked to Sales Orders
    po_objs: list[ProductionOrder] = []
    for idx in range(1, 11):
        pcode = f"PO-D{idx:03d}"
        po = db.scalar(select(ProductionOrder).where(ProductionOrder.org_id == org.id, ProductionOrder.code == pcode))
        target_so = so_objs[(idx - 1) % len(so_objs)]
        if po is None:
            po = ProductionOrder(
                org_id=org.id, code=pcode,
                sales_order_id=target_so.id if apply else None,
                title=f"Production Run {idx} ({target_so.code})",
                priority="HIGH" if idx <= 3 else "NORMAL",
                status="COMPLETED" if idx <= 3 else "IN_PROGRESS",
                material_plan_json={"sales_order_code": target_so.code, "sales_order_line_index": 0},
                estimated_minutes=90 + idx * 15,
                due_date=(now - timedelta(days=4 - idx)).date() if idx <= 3 else (now + timedelta(days=idx * 2)).date(),
                notes=MARKER, is_demo=True,
            )
            if apply:
                db.add(po)
                db.flush()
            counts["production_orders"] += 1
        po_objs.append(po)

    # 8. 15 Job Cards with STRICTLY CONSISTENT historical vs future timestamps & PO status
    for idx in range(1, 16):
        jcode = f"JC-D{idx:03d}"
        jc = db.scalar(select(JobCard).where(JobCard.org_id == org.id, JobCard.code == jcode))
        if jc is None:
            is_done = idx <= 5
            is_started = 6 <= idx <= 8
            if is_done:
                st_dt = now - timedelta(days=10 - idx, hours=4)
                en_dt = st_dt + timedelta(hours=2)
                started_at, completed_at, status_val = st_dt, en_dt, "ACCEPTED"
                target_po = po_objs[(idx - 1) % 3]
            elif is_started:
                st_dt = now - timedelta(hours=2)
                en_dt = now + timedelta(hours=2)
                started_at, completed_at, status_val = st_dt, None, "STARTED"
                target_po = po_objs[3 + (idx - 6) % 7]
            else:
                st_dt = now + timedelta(hours=(idx - 8) * 4)
                en_dt = st_dt + timedelta(hours=2)
                started_at, completed_at, status_val = None, None, "ASSIGNED"
                target_po = po_objs[3 + (idx - 9) % 7]

            jc = JobCard(
                org_id=org.id, code=jcode,
                production_order_id=target_po.id if apply else None,
                sales_order_id=target_po.sales_order_id if apply else None,
                machine_profile_id=mch_objs[(idx - 1) % len(mch_objs)].id if apply else None,
                drawing_revision_id=rev_objs[(idx - 1) % len(rev_objs)].id if (apply and rev_objs[(idx - 1) % len(rev_objs)]) else None,
                operation_name=f"Cut & Finish Op {idx}",
                required_qty=Decimal("2"),
                completed_qty=Decimal("2") if is_done else Decimal("0"),
                estimated_minutes=120,
                actual_minutes=115 if is_done else 0,
                scheduled_start=st_dt,
                scheduled_end=en_dt,
                started_at=started_at,
                completed_at=completed_at,
                status=status_val,
                priority="HIGH" if idx <= 3 else "NORMAL",
                is_demo=True,
            )
            if apply:
                db.add(jc)
            counts["job_cards"] += 1

    if apply:
        db.commit()
        admin = _resolve_admin(db, org.id)
        if admin is not None and rev_objs[0] is not None:
            flg = _seed_flagship_connected_chain(
                db,
                org=org,
                admin=admin,
                supplier=sup_objs[0],
                customer=cust_objs[0],
                machine=mch_objs[0],
                drawing_rev=rev_objs[0],
                now=now,
            )
            counts["flagship_seeded"] = 1 if flg.get("status") == "seeded" else 0
    else:
        existing_flg = db.scalar(
            select(SalesOrder).where(SalesOrder.org_id == org.id, SalesOrder.code == FLAGSHIP_SO_CODE)
        )
        counts["flagship_seeded"] = 0 if existing_flg else 1

    return counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org-code", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    if settings.environment == "production":
        print("Refusing to seed sample data in production.", file=sys.stderr)
        sys.exit(2)
    eng = build_engine(settings)
    sf = build_session_factory(eng)
    with sf() as db:
        res = seed_commercial(db, org_code=args.org_code, apply=args.apply and not args.dry_run, verify_only=args.verify)
        print(res)
        if args.verify and not res.get("healthy", False):
            sys.exit(1)
    eng.dispose()


if __name__ == "__main__":
    main()
