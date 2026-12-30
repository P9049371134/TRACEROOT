"""Idempotent connected manufacturing scenario seeder for TRACEROOT 2.0.

Demonstrates the complete, database-linked MSME manufacturing flow using REAL
application services (never fabricating history, bypassing conservation, or
mixing training/sample records with operational records):

  Supplier -> Goods Receipt (Rectangular, Circular & Bulk kg lot) -> Batch ->
  Watermarked Sample Certificate PDF -> Batch & Item QC -> Reservation -> Issue ->
  Partial Return to Quarantine -> Mixed Resolution -> Cutting #1 (Rect Sheet ->
  Components + Irregular Remnant w/ Cutouts) -> Cutting #2 (Multi-gen Remnant
  Recut) -> Cutting #3 (Circular Sheet -> Disc + Ring) -> Component QC ->
  Product -> Approved BOM -> Assembly Work Order -> Install & Replacement ->
  Final Inspection -> READY_FOR_DISPATCH -> QR/Data Matrix IDs -> Reconciliation

Safety invariants:
- Refuses to execute when ENVIRONMENT=production.
- Requires an exact, unambiguous --organization code match.
- Never resets passwords, deletes rows, or mutates operational (non-demo) records.
- Tags all created batches/items/docs/cutting/products/BOMs/WOs/QRs is_demo=True.
- Idempotent via AuditLog(action='CONNECTED_SCENARIO_SEEDED', marker=SEED_MARKER).

Usage:
  python -m app.cli.seed_connected_scenario --organization TR-001 --dry-run
  python -m app.cli.seed_connected_scenario --organization TR-001 --apply
  python -m app.cli.seed_connected_scenario --organization TR-001 --verify
"""

from __future__ import annotations

import argparse
import io
import os
import secrets
import sys
import uuid
from decimal import Decimal
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.models.cutting import CuttingOperation
from app.models.inventory_ops import MaterialReturn, QuarantineLot
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem
from app.models.organization import Organization, OrganizationMembership, Role, RoleAssignment, User
from app.models.party import Customer, Supplier
from app.models.product import Product, ProductInstance
from app.models.quality import Document, DocumentLink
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
from app.schemas.inventory_ops import (
    IssueMaterialRequest,
    RecordInspectionRequest,
    ReserveMaterialRequest,
    ResolveQuarantineRequest,
    ReturnMaterialRequest,
)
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
    replace_component,
)
from app.services.cutting_service import (
    approve_cutting_operation,
    complete_cutting_operation,
    create_cutting_operation,
)
from app.services.document_storage import store_validated_document
from app.services.goods_receipt_service import execute_goods_receipt
from app.services.inventory_tx_service import (
    issue_material,
    record_inspection,
    reserve_material,
    resolve_quarantine_lot,
    return_material,
)
from app.services.reconciliation_service import run_reconciliation
from app.services.sequence_service import allocate_code

SEED_MARKER = "CONNECTED_SCENARIO_V1"
SEED_ACTION = "CONNECTED_SCENARIO_SEEDED"


def _make_sample_mtc_pdf(*, heat_number: str, grade_name: str, batch_code: str) -> bytes:
    """Generate a visibly watermarked sample PDF (never a real certificate)."""
    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    c.saveState()
    c.setFont("Helvetica-Bold", 38)
    c.setFillColorRGB(0.85, 0.2, 0.2, alpha=0.18)
    c.translate(105 * mm, 140 * mm)
    c.rotate(35)
    c.drawCentredString(0, 0, "SAMPLE — NOT VALID MTC")
    c.restoreState()

    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * mm, 265 * mm, "TRACEROOT 2.0 — Sample Material Test Certificate")
    c.setFont("Helvetica", 11)
    c.drawString(20 * mm, 250 * mm, f"Marker: {SEED_MARKER}")
    c.drawString(20 * mm, 240 * mm, f"Batch Code: {batch_code}")
    c.drawString(20 * mm, 230 * mm, f"Heat Number: {heat_number}")
    c.drawString(20 * mm, 220 * mm, f"Material Grade: {grade_name}")
    c.drawString(
        20 * mm,
        205 * mm,
        "DISCLOSURE: Fictional training/pilot sample document. Not certified by any steel mill.",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


def _resolve_org_and_admin(db: Session, org_code: str) -> tuple[Organization, User]:
    orgs = db.scalars(
        select(Organization).where(Organization.code == org_code, Organization.is_active.is_(True))
    ).all()
    if len(orgs) != 1:
        raise RuntimeError(
            f"Expected exactly 1 active organization with code '{org_code}', found {len(orgs)}."
        )
    org = orgs[0]
    admin = db.scalar(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .join(RoleAssignment, RoleAssignment.membership_id == OrganizationMembership.id)
        .join(Role, Role.id == RoleAssignment.role_id)
        .where(
            OrganizationMembership.org_id == org.id,
            OrganizationMembership.is_active.is_(True),
            User.is_active.is_(True),
            Role.code == "FACTORY_ADMIN",
        )
        .order_by(User.created_at.asc())
    )
    if admin is None:
        raise RuntimeError(f"No active FACTORY_ADMIN user found in organization '{org_code}'.")
    return org, admin


def _already_seeded(db: Session, org_id: uuid.UUID) -> bool:
    hit = db.scalar(
        select(AuditLog.id).where(
            AuditLog.org_id == org_id,
            AuditLog.action == SEED_ACTION,
            AuditLog.after_state["marker"].astext == SEED_MARKER,
        )
    )
    return hit is not None


def _ensure_supplier(db: Session, org_id: uuid.UUID) -> Supplier:
    existing = db.scalar(
        select(Supplier).where(
            Supplier.org_id == org_id,
            Supplier.company_name == "Sahyadri Sheet & Alloy Works [SAMPLE]",
        )
    )
    if existing:
        return existing
    sup = Supplier(
        org_id=org_id,
        code=allocate_code(db, org_id=org_id, entity_key="supplier"),
        company_name="Sahyadri Sheet & Alloy Works [SAMPLE]",
        contact_person="Sample Coordinator",
        contact_email="dispatch@example.invalid",
        city="Pune",
        state="Maharashtra",
        country="India",
        notes=f"{SEED_MARKER}: Fictional supplier for end-to-end connected demo.",
    )
    db.add(sup)
    db.flush()
    return sup


def _ensure_customer(db: Session, org_id: uuid.UUID) -> Customer:
    existing = db.scalar(
        select(Customer).where(
            Customer.org_id == org_id,
            Customer.company_name == "Deccan Process Systems [SAMPLE]",
        )
    )
    if existing:
        return existing
    cus = Customer(
        org_id=org_id,
        code=allocate_code(db, org_id=org_id, entity_key="customer"),
        company_name="Deccan Process Systems [SAMPLE]",
        contact_person="Sample Buyer",
        contact_email="procurement@example.invalid",
        city="Chakan",
        state="Maharashtra",
        country="India",
        notes=f"{SEED_MARKER}: Fictional customer for end-to-end connected demo.",
    )
    db.add(cus)
    db.flush()
    return cus


def _ensure_grade(db: Session, org_id: uuid.UUID) -> MaterialGrade:
    existing = db.scalar(
        select(MaterialGrade).where(
            MaterialGrade.org_id == org_id,
            MaterialGrade.is_active.is_(True),
            MaterialGrade.grade_name.ilike("%SS 304%"),
        )
    )
    if existing:
        return existing
    g = MaterialGrade(
        org_id=org_id,
        code=allocate_code(db, org_id=org_id, entity_key="grade"),
        material_family="STAINLESS_STEEL",
        grade_name="Stainless Steel 304 [SAMPLE]",
        specification_standard="ASTM A240 (Nominal)",
        density_kg_m3=Decimal("7930"),
        density_source=f"{SEED_MARKER}: Illustrative nominal density (not certified).",
        description="Configurable sample SS 304 grade.",
    )
    db.add(g)
    db.flush()
    return g


def _ensure_warehouses_and_locs(
    db: Session, org_id: uuid.UUID
) -> tuple[Warehouse, StorageLocation, StorageLocation, StorageLocation, StorageLocation]:
    wh = db.scalar(
        select(Warehouse).where(
            Warehouse.org_id == org_id,
            Warehouse.is_active.is_(True),
            Warehouse.name == "Connected Scenario Store [SAMPLE]",
        )
    )
    if wh is None:
        wh = Warehouse(
            org_id=org_id,
            code=allocate_code(db, org_id=org_id, entity_key="warehouse"),
            name="Connected Scenario Store [SAMPLE]",
            address="Bay 1-4, Fictional MIDC Park, Pune",
        )
        db.add(wh)
        db.flush()

    def _loc(name: str, ltype: str, rack: str) -> StorageLocation:
        row = db.scalar(
            select(StorageLocation).where(
                StorageLocation.org_id == org_id,
                StorageLocation.warehouse_id == wh.id,
                StorageLocation.name == name,
            )
        )
        if row:
            return row
        row = StorageLocation(
            org_id=org_id,
            warehouse_id=wh.id,
            code=allocate_code(db, org_id=org_id, entity_key="location"),
            name=name,
            location_type=ltype,
            rack_code=rack,
            description=f"{SEED_MARKER}: Auto-created storage bin.",
        )
        db.add(row)
        db.flush()
        return row

    raw_loc = _loc("Raw Sheet Rack A1", "RACK", "R-A1")
    comp_loc = _loc("Cut Components Bin B1", "BIN", "B-B1")
    rem_loc = _loc("Reusable Remnant Yard C1", "ZONE", "Z-C1")
    qrn_loc = _loc("Quality Quarantine Cage Q1", "QUARANTINE", "Q-01")
    return wh, raw_loc, comp_loc, rem_loc, qrn_loc


def _register_qr(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    target_type: str,
    target_id: uuid.UUID,
    legacy_code: str,
    code_format: str = "QR",
) -> QRIdentifier:
    qr_code = allocate_code(db, org_id=org_id, entity_key="identifier")
    kwargs: dict[str, Any] = {
        "org_id": org_id,
        "human_code": qr_code,
        "target_type": target_type,
        "code_format": code_format,
        "payload_mode": "INTERNAL",
        "payload": qr_code,
        "legacy_payload": f"TRACEROOT://MATERIAL/{legacy_code}",
        "public_token": f"pub_{secrets.token_urlsafe(24)}",
        "status": "ACTIVE",
        "is_demo": True,
        "created_by_user_id": actor_id,
    }
    if target_type == "MATERIAL_BATCH":
        kwargs["batch_id"] = target_id
    elif target_type == "MATERIAL_ITEM":
        kwargs["material_item_id"] = target_id
    elif target_type == "PRODUCT_INSTANCE":
        kwargs["product_instance_id"] = target_id
    else:
        raise ValueError(f"Unsupported QR target_type: {target_type}")
    qr = QRIdentifier(**kwargs)
    db.add(qr)
    db.flush()
    return qr


def _pass_qc(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_name: str,
    today_date: Any,
    note: str,
    batch_id: uuid.UUID | None = None,
    item_id: uuid.UUID | None = None,
) -> None:
    record_inspection(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        actor_name=actor_name,
        batch_id=batch_id,
        material_item_id=item_id,
        payload=RecordInspectionRequest(
            inspection_type="DIMENSIONAL",
            decision="PASS",
            inspection_date=today_date,
            remarks=f"{SEED_MARKER}: {note}",
        ),
        request_id=f"{SEED_MARKER}:qc:{batch_id or item_id}",
    )


def seed_connected_scenario(
    db: Session,
    *,
    org: Organization,
    admin: User,
    storage_root: str | None = None,
    max_doc_bytes: int = 15 * 1024 * 1024,
) -> dict[str, Any]:
    """Execute the full idempotent connected scenario inside the given active org."""
    if _already_seeded(db, org.id):
        return {"status": "skipped", "reason": f"{SEED_MARKER} already seeded for {org.code}"}

    org_id = org.id
    actor_id = admin.id
    actor_name = admin.full_name or admin.email
    tz_name = org.timezone or "Asia/Kolkata"
    today = factory_today(tz_name)
    doc_root = storage_root or get_settings().document_storage_path

    supplier = _ensure_supplier(db, org_id)
    customer = _ensure_customer(db, org_id)
    grade = _ensure_grade(db, org_id)
    wh, raw_loc, comp_loc, rem_loc, qrn_loc = _ensure_warehouses_and_locs(db, org_id)
    db.commit()

    # 1. Goods Receipt #1: Rectangular SS 304 sheet (2500 x 1250 x 3 mm)
    rect_rcpt = execute_goods_receipt(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=GoodsReceiptRequest(
            idempotency_key=f"{SEED_MARKER}-grn-rect-01",
            supplier_id=supplier.id,
            purchase_order_ref=f"PO-{SEED_MARKER}-01",
            invoice_ref=f"INV-{SEED_MARKER}-01",
            received_date=today,
            supplier_lot_number="SL-CONN-01",
            heat_number="HT-CONN-304R",
            remarks=f"{SEED_MARKER}: Rectangular 2500x1250x3 mm SS 304 sheet.",
            material_grade_id=grade.id,
            description="SS 304 Cold Rolled Sheet 2500x1250x3mm [SAMPLE]",
            material_category="SHEET",
            shape_type="RECTANGULAR_SHEET",
            tracking_mode="SERIALIZED",
            quantity=Decimal("1"),
            unit="pcs",
            length_mm=Decimal("2500"),
            width_mm=Decimal("1250"),
            thickness_mm=Decimal("3"),
            warehouse_id=wh.id,
            storage_location_id=raw_loc.id,
            pricing_mode="PER_KG",
            unit_price=Decimal("220"),
            inspection_required=True,
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:grn-rect",
    )

    # 2. Goods Receipt #2: Circular SS 304 plate (Ø1200 x 3 mm)
    circ_rcpt = execute_goods_receipt(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=GoodsReceiptRequest(
            idempotency_key=f"{SEED_MARKER}-grn-circ-01",
            supplier_id=supplier.id,
            purchase_order_ref=f"PO-{SEED_MARKER}-02",
            invoice_ref=f"INV-{SEED_MARKER}-02",
            received_date=today,
            supplier_lot_number="SL-CONN-02",
            heat_number="HT-CONN-304C",
            remarks=f"{SEED_MARKER}: Circular Ø1200x3 mm SS 304 plate.",
            material_grade_id=grade.id,
            description="SS 304 Circular Plate Ø1200x3mm [SAMPLE]",
            material_category="SHEET",
            shape_type="CIRCULAR_SHEET",
            tracking_mode="SERIALIZED",
            quantity=Decimal("1"),
            unit="pcs",
            diameter_mm=Decimal("1200"),
            thickness_mm=Decimal("3"),
            warehouse_id=wh.id,
            storage_location_id=raw_loc.id,
            pricing_mode="PER_KG",
            unit_price=Decimal("235"),
            inspection_required=True,
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:grn-circ",
    )

    # 3. Goods Receipt #3: Bulk kg lot (125.5 kg @ INR 220/kg = INR 27,610.00)
    bulk_rcpt = execute_goods_receipt(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=GoodsReceiptRequest(
            idempotency_key=f"{SEED_MARKER}-grn-bulk-01",
            supplier_id=supplier.id,
            purchase_order_ref=f"PO-{SEED_MARKER}-03",
            invoice_ref=f"INV-{SEED_MARKER}-03",
            received_date=today,
            supplier_lot_number="SL-CONN-03",
            heat_number="HT-CONN-304B",
            remarks=f"{SEED_MARKER}: Bulk kg lot (125.5 kg x INR 220/kg).",
            material_grade_id=grade.id,
            description="SS 304 Flat Strip Bulk Lot [SAMPLE]",
            material_category="SHEET",
            shape_type="OTHER",
            tracking_mode="LOT_QUANTITY",
            quantity=Decimal("125.5"),
            unit="kg",
            warehouse_id=wh.id,
            storage_location_id=raw_loc.id,
            pricing_mode="PER_KG",
            unit_price=Decimal("220"),
            inspection_required=True,
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:grn-bulk",
    )

    # Mark all 3 newly received batches and items as is_demo=True before QC / cutting.
    batch_ids = [rect_rcpt.batch_id, circ_rcpt.batch_id, bulk_rcpt.batch_id]
    item_ids = rect_rcpt.material_ids + circ_rcpt.material_ids + bulk_rcpt.material_ids
    for b in db.scalars(select(MaterialBatch).where(MaterialBatch.id.in_(batch_ids))).all():
        b.is_demo = True
    for it in db.scalars(select(MaterialItem).where(MaterialItem.id.in_(item_ids))).all():
        it.is_demo = True
    db.commit()

    # 4. Watermarked Sample MTC Document linked to rectangular batch
    pdf_bytes = _make_sample_mtc_pdf(
        heat_number="HT-CONN-304R",
        grade_name=grade.grade_name,
        batch_code=rect_rcpt.batch_code,
    )
    stored = store_validated_document(
        storage_root=doc_root,
        org_id=org_id,
        original_filename=f"SAMPLE_MTC_{rect_rcpt.batch_code}.pdf",
        content=pdf_bytes,
        max_size_bytes=max_doc_bytes,
        declared_mime="application/pdf",
    )
    doc = Document(
        org_id=org_id,
        code=allocate_code(db, org_id=org_id, entity_key="certificate"),
        document_type="MTC",
        revision=1,
        original_filename=stored.safe_original_filename,
        storage_ref=stored.storage_ref,
        mime_type=stored.mime_type,
        file_size_bytes=stored.file_size_bytes,
        checksum_sha256=stored.checksum_sha256,
        certificate_number=f"CERT-SAMPLE-{rect_rcpt.batch_code}",
        issuing_org="Fictional Mill (Sample Only)",
        heat_number="HT-CONN-304R",
        batch_number=rect_rcpt.batch_code,
        verification_status="VERIFIED",
        uploaded_by_user_id=actor_id,
        is_demo=True,
        remarks=f"{SEED_MARKER}: Sample MTC watermarked for demonstration.",
    )
    db.add(doc)
    db.flush()
    db.add(
        DocumentLink(
            org_id=org_id,
            document_id=doc.id,
            batch_id=rect_rcpt.batch_id,
        )
    )
    db.commit()

    # 5. Incoming QC PASS for all 3 batches and their received items
    for bid, iid, label in [
        (
            rect_rcpt.batch_id,
            rect_rcpt.material_ids[0],
            "Incoming QC passed for rectangular SS 304 sheet.",
        ),
        (
            circ_rcpt.batch_id,
            circ_rcpt.material_ids[0],
            "Incoming QC passed for circular SS 304 plate.",
        ),
        (bulk_rcpt.batch_id, bulk_rcpt.material_ids[0], "Incoming QC passed for bulk kg lot."),
    ]:
        _pass_qc(
            db,
            org_id=org_id,
            actor_id=actor_id,
            actor_name=actor_name,
            today_date=today,
            note=label,
            batch_id=bid,
        )
        _pass_qc(
            db,
            org_id=org_id,
            actor_id=actor_id,
            actor_name=actor_name,
            today_date=today,
            note=f"{label} (item approval)",
            item_id=iid,
        )

    rect_item_id = rect_rcpt.material_ids[0]
    circ_item_id = circ_rcpt.material_ids[0]
    bulk_item_id = bulk_rcpt.material_ids[0]

    # 6. Reservation -> Issue -> Partial Return to Quarantine -> MIXED Resolution (bulk kg lot)
    res_dto = reserve_material(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=ReserveMaterialRequest(
            material_item_id=bulk_item_id,
            quantity=Decimal("25.0"),
            source_location_id=raw_loc.id,
            production_ref=f"WO-{SEED_MARKER}-STRIP",
            notes=f"{SEED_MARKER}: Reserved 25 kg for strip fabrication.",
            idempotency_key=f"{SEED_MARKER}-res-bulk-01",
        ),
        request_id=f"{SEED_MARKER}:res-bulk",
    )
    iss_dto = issue_material(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=IssueMaterialRequest(
            material_item_id=bulk_item_id,
            reservation_id=res_dto.id,
            source_location_id=raw_loc.id,
            quantity=Decimal("10.0"),
            production_ref=f"WO-{SEED_MARKER}-STRIP",
            department="Laser Bay 1",
            recipient_name="Sample Operator",
            issue_date=today,
            notes=f"{SEED_MARKER}: Issued 10 kg against reservation.",
            idempotency_key=f"{SEED_MARKER}-iss-bulk-01",
        ),
        request_id=f"{SEED_MARKER}:iss-bulk",
    )
    return_material(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=ReturnMaterialRequest(
            issue_id=iss_dto.id,
            quantity=Decimal("4.0"),
            reason=f"{SEED_MARKER}: Unused coil end returned for inspection.",
            condition="Minor edge scratches",
            destination_warehouse_id=wh.id,
            destination_location_id=qrn_loc.id,
            requires_inspection=True,
            idempotency_key=f"{SEED_MARKER}-ret-bulk-01",
        ),
        request_id=f"{SEED_MARKER}:ret-bulk",
    )
    ret_row = db.scalar(
        select(MaterialReturn).where(
            MaterialReturn.org_id == org_id,
            MaterialReturn.idempotency_key == f"{SEED_MARKER}-ret-bulk-01",
        )
    )
    ql_row = (
        db.scalar(
            select(QuarantineLot).where(
                QuarantineLot.org_id == org_id,
                QuarantineLot.source_return_id == ret_row.id,
            )
        )
        if ret_row
        else None
    )
    if ql_row is not None:
        resolve_quarantine_lot(
            db,
            org_id=org_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            quarantine_lot_id=ql_row.id,
            can_read_financial=True,
            payload=ResolveQuarantineRequest(
                decision="APPROVE",
                quantity=Decimal("2.0"),
                remarks=f"{SEED_MARKER}: Clean 2 kg approved back to stock.",
                idempotency_key=f"{SEED_MARKER}-qrn-app-01",
            ),
            request_id=f"{SEED_MARKER}:qrn-app",
        )
        resolve_quarantine_lot(
            db,
            org_id=org_id,
            actor_user_id=actor_id,
            actor_name=actor_name,
            quarantine_lot_id=ql_row.id,
            can_read_financial=True,
            payload=ResolveQuarantineRequest(
                decision="REJECT",
                disposition_action="RETURN_TO_SUPPLIER",
                quantity=Decimal("2.0"),
                remarks=f"{SEED_MARKER}: Scratched 2 kg rejected (not auto-scrapped).",
                idempotency_key=f"{SEED_MARKER}-qrn-rej-01",
            ),
            request_id=f"{SEED_MARKER}:qrn-rej",
        )

    # 7. Cutting Operation #1: Rectangular sheet -> 2 circles + 1 ring + 1 rect + remnant
    cut1 = create_cutting_operation(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateCuttingOperationRequest(
            title=f"{SEED_MARKER}: Rect Sheet Flange & Bracket Nest",
            input_material_item_id=rect_item_id,
            cutting_method="LASER",
            kerf_width_mm=Decimal("1.5"),
            edge_margin_mm=Decimal("15"),
            part_spacing_mm=Decimal("12"),
            production_ref=f"WO-{SEED_MARKER}-CUT1",
            placements=[
                PlannedPartInput(
                    name="Base Flange A", shape_type="CIRCLE", x_mm=25, y_mm=25, diameter_mm=380
                ),
                PlannedPartInput(
                    name="Base Flange B", shape_type="CIRCLE", x_mm=435, y_mm=25, diameter_mm=380
                ),
                PlannedPartInput(
                    name="Cover Ring",
                    shape_type="RING",
                    x_mm=845,
                    y_mm=25,
                    diameter_mm=380,
                    inner_diameter_mm=180,
                ),
                PlannedPartInput(
                    name="Bracket Plate",
                    shape_type="RECTANGLE",
                    x_mm=25,
                    y_mm=450,
                    length_mm=420,
                    width_mm=280,
                ),
            ],
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut1",
    )
    op1 = db.get(CuttingOperation, cut1.id)
    if op1:
        op1.is_demo = True
        db.commit()
    approve_cutting_operation(
        db,
        org_id=org_id,
        op_id=cut1.id,
        actor_user_id=actor_id,
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut1-app",
    )
    cut1_done = complete_cutting_operation(
        db,
        org_id=org_id,
        op_id=cut1.id,
        actor_user_id=actor_id,
        payload=CompleteCuttingRequest(
            idempotency_key=f"{SEED_MARKER}-cut1-done",
            expected_version=2,
            component_warehouse_id=wh.id,
            component_location_id=comp_loc.id,
            remnant_warehouse_id=wh.id,
            remnant_location_id=rem_loc.id,
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut1-done",
    )
    cut1_outputs = cut1_done.outputs
    flange_a_id = next(
        o.material_item_id
        for o in cut1_outputs
        if o.component_name == "Base Flange A" and o.material_item_id
    )
    flange_b_id = next(
        o.material_item_id
        for o in cut1_outputs
        if o.component_name == "Base Flange B" and o.material_item_id
    )
    ring_id = next(
        o.material_item_id
        for o in cut1_outputs
        if o.component_name == "Cover Ring" and o.material_item_id
    )
    bracket_id = next(
        o.material_item_id
        for o in cut1_outputs
        if o.component_name == "Bracket Plate" and o.material_item_id
    )
    remnant1_id = next(
        o.material_item_id
        for o in cut1_outputs
        if o.output_class == "REUSABLE_REMNANT" and o.material_item_id
    )

    # Pass QC on all Cut #1 outputs including the irregular remnant before recutting
    for oid, label in [
        (flange_a_id, "Base Flange A dimensional QC passed."),
        (flange_b_id, "Base Flange B dimensional QC passed."),
        (ring_id, "Cover Ring dimensional QC passed."),
        (bracket_id, "Bracket Plate dimensional QC passed."),
        (remnant1_id, "Reusable irregular remnant approved for recutting."),
    ]:
        _pass_qc(
            db,
            org_id=org_id,
            actor_id=actor_id,
            actor_name=actor_name,
            today_date=today,
            note=label,
            item_id=oid,
        )

    # 8. Cutting Operation #2: Multi-generation recut of the irregular remnant
    cut2 = create_cutting_operation(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateCuttingOperationRequest(
            title=f"{SEED_MARKER}: Remnant Recut Triangular Gussets",
            input_material_item_id=remnant1_id,
            cutting_method="LASER",
            kerf_width_mm=Decimal("1.5"),
            edge_margin_mm=Decimal("15"),
            part_spacing_mm=Decimal("12"),
            production_ref=f"WO-{SEED_MARKER}-CUT2",
            placements=[
                PlannedPartInput(
                    name="Gusset Left",
                    shape_type="TRIANGLE",
                    x_mm=1400,
                    y_mm=60,
                    base_mm=240,
                    height_mm=180,
                ),
                PlannedPartInput(
                    name="Gusset Right",
                    shape_type="TRIANGLE",
                    x_mm=1700,
                    y_mm=60,
                    base_mm=240,
                    height_mm=180,
                ),
            ],
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut2",
    )
    op2 = db.get(CuttingOperation, cut2.id)
    if op2:
        op2.is_demo = True
        db.commit()
    approve_cutting_operation(
        db,
        org_id=org_id,
        op_id=cut2.id,
        actor_user_id=actor_id,
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut2-app",
    )
    cut2_done = complete_cutting_operation(
        db,
        org_id=org_id,
        op_id=cut2.id,
        actor_user_id=actor_id,
        payload=CompleteCuttingRequest(
            idempotency_key=f"{SEED_MARKER}-cut2-done",
            expected_version=2,
            component_warehouse_id=wh.id,
            component_location_id=comp_loc.id,
            remnant_warehouse_id=wh.id,
            remnant_location_id=rem_loc.id,
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut2-done",
    )
    gusset_l_id = next(
        o.material_item_id
        for o in cut2_done.outputs
        if o.component_name == "Gusset Left" and o.material_item_id
    )
    gusset_r_id = next(
        o.material_item_id
        for o in cut2_done.outputs
        if o.component_name == "Gusset Right" and o.material_item_id
    )
    _pass_qc(
        db,
        org_id=org_id,
        actor_id=actor_id,
        actor_name=actor_name,
        today_date=today,
        note="Gusset Left passed QC.",
        item_id=gusset_l_id,
    )
    _pass_qc(
        db,
        org_id=org_id,
        actor_id=actor_id,
        actor_name=actor_name,
        today_date=today,
        note="Gusset Right passed QC.",
        item_id=gusset_r_id,
    )

    # 9. Cutting Operation #3: Circular plate Ø1200 -> 1 disc + 1 ring
    cut3 = create_cutting_operation(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateCuttingOperationRequest(
            title=f"{SEED_MARKER}: Circular Plate Valve Nest",
            input_material_item_id=circ_item_id,
            cutting_method="LASER",
            kerf_width_mm=Decimal("1.5"),
            edge_margin_mm=Decimal("15"),
            part_spacing_mm=Decimal("12"),
            production_ref=f"WO-{SEED_MARKER}-CUT3",
            placements=[
                PlannedPartInput(
                    name="Valve Disc", shape_type="CIRCLE", x_mm=220, y_mm=450, diameter_mm=300
                ),
                PlannedPartInput(
                    name="Valve Ring",
                    shape_type="RING",
                    x_mm=600,
                    y_mm=430,
                    diameter_mm=340,
                    inner_diameter_mm=160,
                ),
            ],
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut3",
    )
    op3 = db.get(CuttingOperation, cut3.id)
    if op3:
        op3.is_demo = True
        db.commit()
    approve_cutting_operation(
        db,
        org_id=org_id,
        op_id=cut3.id,
        actor_user_id=actor_id,
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut3-app",
    )
    cut3_done = complete_cutting_operation(
        db,
        org_id=org_id,
        op_id=cut3.id,
        actor_user_id=actor_id,
        payload=CompleteCuttingRequest(
            idempotency_key=f"{SEED_MARKER}-cut3-done",
            expected_version=2,
            component_warehouse_id=wh.id,
            component_location_id=comp_loc.id,
            remnant_warehouse_id=wh.id,
            remnant_location_id=rem_loc.id,
        ),
        can_read_financial=True,
        request_id=f"{SEED_MARKER}:cut3-done",
    )
    valve_disc_id = next(
        o.material_item_id
        for o in cut3_done.outputs
        if o.component_name == "Valve Disc" and o.material_item_id
    )
    _pass_qc(
        db,
        org_id=org_id,
        actor_id=actor_id,
        actor_name=actor_name,
        today_date=today,
        note="Valve Disc passed QC.",
        item_id=valve_disc_id,
    )

    # 10. Product -> Approved BOM -> Assembly WO (1 unit) -> Install -> Replace -> Dispatch
    prod = create_product(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateProductRequest(
            name="Industrial Valve Mount Assembly [SAMPLE]",
            product_type="ASSEMBLY",
            description=f"{SEED_MARKER}: Full connected raw-to-dispatch traceability demo unit.",
            customer_id=customer.id,
            drawing_number="DRG-CONN-100",
            engineering_revision="A",
        ),
        is_demo=True,
    )
    prod_row = db.get(Product, prod.id)
    if prod_row:
        prod_row.is_demo = True
        db.commit()

    bom = create_bom_revision(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateBomRevisionRequest(
            product_id=prod.id,
            revision_label="Rev 1",
            items=[
                BomItemInput(
                    component_name="Base Flange",
                    required_qty=Decimal("1"),
                    material_grade_id=grade.id,
                    shape_type="CIRCLE",
                    required_diameter_mm=Decimal("380"),
                    installation_position="Main Flange",
                ),
                BomItemInput(
                    component_name="Cover Ring",
                    required_qty=Decimal("1"),
                    material_grade_id=grade.id,
                    shape_type="RING",
                    required_diameter_mm=Decimal("380"),
                    required_inner_diameter_mm=Decimal("180"),
                    installation_position="Top Cover",
                ),
                BomItemInput(
                    component_name="Triangular Gusset",
                    required_qty=Decimal("1"),
                    material_grade_id=grade.id,
                    shape_type="TRIANGLE",
                    installation_position="Rear Gusset",
                ),
            ],
        ),
    )
    approve_bom_revision(db, org_id=org_id, actor_user_id=actor_id, bom_id=bom.id)

    wo = create_assembly_work_order(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        payload=CreateAssemblyWorkOrderRequest(
            product_id=prod.id,
            bom_revision_id=bom.id,
            target_quantity=1,
            production_ref=f"WO-{SEED_MARKER}-ASM1",
            remarks=f"{SEED_MARKER}: Demonstrates full install, replacement, QC & dispatch.",
        ),
        can_read_financial=True,
    )
    approve_assembly_work_order(
        db, org_id=org_id, actor_user_id=actor_id, wo_id=wo.id, can_read_financial=True
    )
    inst = wo.instances[0]
    bom_items = bom.items

    # Install flange A, cover ring, and gusset left (recut from remnant!)
    fa_item = db.get(MaterialItem, flange_a_id)
    inst_row = db.get(ProductInstance, inst.id)
    assert fa_item is not None and inst_row is not None
    install_component(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        instance_id=inst.id,
        payload=InstallComponentRequest(
            material_item_id=flange_a_id,
            bom_item_id=bom_items[0].id,
            position_label="Main Flange",
            quantity=Decimal("1"),
            idempotency_key=f"{SEED_MARKER}-inst-flange-a",
            expected_item_version=fa_item.version,
            expected_instance_version=inst_row.version,
        ),
        can_read_financial=True,
    )
    ring_item = db.get(MaterialItem, ring_id)
    inst_row = db.get(ProductInstance, inst.id)
    assert ring_item is not None and inst_row is not None
    install_component(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        instance_id=inst.id,
        payload=InstallComponentRequest(
            material_item_id=ring_id,
            bom_item_id=bom_items[1].id,
            position_label="Top Cover",
            quantity=Decimal("1"),
            idempotency_key=f"{SEED_MARKER}-inst-ring",
            expected_item_version=ring_item.version,
            expected_instance_version=inst_row.version,
        ),
        can_read_financial=True,
    )
    gl_item = db.get(MaterialItem, gusset_l_id)
    inst_row = db.get(ProductInstance, inst.id)
    assert gl_item is not None and inst_row is not None
    after_all_inst = install_component(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        instance_id=inst.id,
        payload=InstallComponentRequest(
            material_item_id=gusset_l_id,
            bom_item_id=bom_items[2].id,
            position_label="Rear Gusset",
            quantity=Decimal("1"),
            idempotency_key=f"{SEED_MARKER}-inst-gusset-l",
            expected_item_version=gl_item.version,
            expected_instance_version=inst_row.version,
        ),
        can_read_financial=True,
    )

    # Demonstrate real component replacement (flange A -> flange B, moving flange A to quarantine)
    flange_asg = next(
        a for a in after_all_inst.assignments if a.material_item_id == flange_a_id
    )
    fb_item = db.get(MaterialItem, flange_b_id)
    inst_row = db.get(ProductInstance, inst.id)
    assert fb_item is not None and inst_row is not None
    replace_component(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        instance_id=inst.id,
        assignment_id=flange_asg.id,
        payload=ReplaceComponentRequest(
            new_material_item_id=flange_b_id,
            new_quantity=Decimal("1"),
            reason=f"{SEED_MARKER}: Replaced flange A with flange B during fitment check.",
            quarantine_location_id=qrn_loc.id,
            expected_assignment_version=flange_asg.version,
            expected_new_item_version=fb_item.version,
            expected_instance_version=inst_row.version,
            idempotency_key=f"{SEED_MARKER}-rep-flange-ab",
        ),
        can_read_financial=True,
    )

    # Final Inspection PASS -> READY_FOR_DISPATCH
    inspect_product_instance(
        db,
        org_id=org_id,
        actor_user_id=actor_id,
        instance_id=inst.id,
        payload=InspectProductInstanceRequest(
            inspection_type="FINAL_INSPECTION",
            decision="PASS",
            remarks=f"{SEED_MARKER}: Final dimensional & visual verification passed.",
        ),
        can_read_financial=True,
    )
    ready_inst = mark_ready_for_dispatch(
        db, org_id=org_id, actor_user_id=actor_id, instance_id=inst.id, can_read_financial=True
    )

    # 11. Register QR / Data Matrix codes across the full chain
    _register_qr(
        db,
        org_id=org_id,
        actor_id=actor_id,
        target_type="MATERIAL_BATCH",
        target_id=rect_rcpt.batch_id,
        legacy_code=rect_rcpt.batch_code,
        code_format="QR",
    )
    _register_qr(
        db,
        org_id=org_id,
        actor_id=actor_id,
        target_type="MATERIAL_ITEM",
        target_id=remnant1_id,
        legacy_code="REM-CONN-01",
        code_format="DATA_MATRIX",
    )
    _register_qr(
        db,
        org_id=org_id,
        actor_id=actor_id,
        target_type="PRODUCT_INSTANCE",
        target_id=ready_inst.id,
        legacy_code=ready_inst.serial_number,
        code_format="QR",
    )

    # 12. Audit marker for idempotency
    record_audit_event(
        db,
        action=SEED_ACTION,
        entity_type="organization",
        org_id=org_id,
        actor_user_id=actor_id,
        entity_id=org_id,
        after_state={
            "marker": SEED_MARKER,
            "rect_batch_code": rect_rcpt.batch_code,
            "circ_batch_code": circ_rcpt.batch_code,
            "bulk_batch_code": bulk_rcpt.batch_code,
            "cut_ops": [cut1.code, cut2.code, cut3.code],
            "product_code": prod.code,
            "serial_number": ready_inst.serial_number,
            "document_code": doc.code,
        },
    )
    db.commit()

    recon = run_reconciliation(db, org_id=org_id, can_read_financial=True, sample_filter="sample")
    return {
        "status": "seeded",
        "org_code": org.code,
        "marker": SEED_MARKER,
        "rect_batch_code": rect_rcpt.batch_code,
        "circ_batch_code": circ_rcpt.batch_code,
        "bulk_batch_code": bulk_rcpt.batch_code,
        "cut_ops": [cut1.code, cut2.code, cut3.code],
        "remnant_item_id": str(remnant1_id),
        "product_code": prod.code,
        "serial_number": ready_inst.serial_number,
        "instance_id": str(ready_inst.id),
        "sample_reconciliation_balanced": recon.is_balanced,
        "discrepancy_count": recon.discrepancy_count,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed connected MSME manufacturing scenario.")
    parser.add_argument(
        "--organization", required=True, help="Exact organization code (e.g. TR-001)"
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)

    env = os.environ.get("ENVIRONMENT", "development").lower()
    if env == "production":
        print(
            "ABORT: seed_connected_scenario refuses to run in ENVIRONMENT=production.",
            file=sys.stderr,
        )
        return 2

    settings = get_settings()
    engine = build_engine(settings)
    session_factory = build_session_factory(engine)
    with session_factory() as db:
        org, admin = _resolve_org_and_admin(db, args.organization)
        seeded = _already_seeded(db, org.id)
        if args.dry_run:
            print(
                f"DRY-RUN OK: org={org.code} ({org.name}), admin={admin.email}, "
                f"already_seeded={seeded}"
            )
            return 0
        if args.verify:
            recon = run_reconciliation(
                db, org_id=org.id, can_read_financial=True, sample_filter="sample"
            )
            print(
                f"VERIFY: org={org.code}, seeded={seeded}, "
                f"balanced={recon.is_balanced}, discrepancies={recon.discrepancy_count}"
            )
            return 0 if (seeded and recon.is_balanced) else 1
        result = seed_connected_scenario(db, org=org, admin=admin)
        print(f"RESULT: {result}")
        return 0 if result.get("sample_reconciliation_balanced", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
