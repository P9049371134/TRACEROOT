"""REST API routes for Phases 6 & 8: Enquiries, Sales/Production Orders, Job Cards, Dispatch & Feedback."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.core.audit import record_audit_event
from app.db.base import utc_now
from app.models.commercial import MachineProfile, Quotation, QuotationLine
from app.models.cutting import CuttingOperation, CuttingOutput
from app.models.engineering import DrawingRevision
from app.models.material import MaterialItem
from app.models.party import Customer
from app.models.product import AssemblyWorkOrder, BomRevision, Product, ProductAssignment, ProductInstance
from app.models.production import (
    CustomerEnquiry,
    DispatchFulfillment,
    DispatchRecord,
    FactoryFeedback,
    JobCard,
    ProductionOrder,
    SalesOrder,
)
from app.services.assembly_service import _instance_dto
from app.services.auth_service import AuthError
from app.services.challan_pdf import render_delivery_challan_pdf
from app.services.sequence_service import allocate_codes

router = APIRouter(prefix="/ops", tags=["orders-and-production"])

# Strict server-side Job Card state transitions
JOB_TRANSITIONS: dict[str, set[str]] = {
    "ASSIGNED": {"MATERIAL_VERIFIED", "READY", "STARTED"},
    "MATERIAL_VERIFIED": {"READY", "STARTED"},
    "READY": {"STARTED"},
    "STARTED": {"PAUSED", "COMPLETED"},
    "PAUSED": {"STARTED", "COMPLETED"},
    "COMPLETED": {"QC_PENDING", "ACCEPTED", "REWORK"},
    "QC_PENDING": {"ACCEPTED", "REWORK"},
    "REWORK": {"STARTED", "COMPLETED"},
    "ACCEPTED": {"CLOSED"},
    "CLOSED": set(),
}


@router.get("/enquiries")
def list_enquiries(
    ctx: AuthContext = Depends(require_permission("customers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(CustomerEnquiry)
            .where(CustomerEnquiry.org_id == ctx.organization.id)
            .order_by(desc(CustomerEnquiry.created_at))
            .limit(100)
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "customer_id": str(r.customer_id),
            "title": r.title,
            "material_spec": r.material_spec,
            "required_quantity": str(r.required_quantity) if r.required_quantity is not None else None,
            "required_delivery_date": (
                r.required_delivery_date.isoformat() if r.required_delivery_date else None
            ),
            "status": r.status,
            "is_demo": r.is_demo,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


class CreateEnquiryRequest(BaseModel):
    customer_id: uuid.UUID
    title: str = Field(..., min_length=1, max_length=200)
    requirements: str | None = None
    material_spec: str | None = None
    required_quantity: Decimal | None = None
    required_delivery_date: date | None = None


@router.post("/enquiries")
def create_enquiry(
    payload: CreateEnquiryRequest,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    code = allocate_codes(db, org_id=ctx.organization.id, entity_key="enquiry")[0]
    enq = CustomerEnquiry(
        org_id=ctx.organization.id,
        code=code,
        customer_id=payload.customer_id,
        title=payload.title.strip(),
        requirements=payload.requirements,
        material_spec=payload.material_spec,
        required_quantity=payload.required_quantity,
        required_delivery_date=payload.required_delivery_date,
        status="NEW",
        created_by_user_id=ctx.user.id,
    )
    db.add(enq)
    db.commit()
    return {"id": str(enq.id), "code": enq.code, "status": enq.status}


def _line_fulfilled_counts(
    db: Session, *, org_id: uuid.UUID, sales_order_id: uuid.UUID
) -> dict[int, int]:
    """Compute fulfilled count per SO line using structured DispatchFulfillment + legacy :L{idx} fallback."""
    fulfill_rows = list(
        db.execute(
            select(
                DispatchFulfillment.dispatch_record_id,
                DispatchFulfillment.sales_order_line_index,
            ).where(
                DispatchFulfillment.org_id == org_id,
                DispatchFulfillment.sales_order_id == sales_order_id,
            )
        ).all()
    )
    counts: dict[int, int] = {}
    structured_dispatch_ids: set[uuid.UUID] = set()
    for did, lidx in fulfill_rows:
        structured_dispatch_ids.add(did)
        counts[int(lidx)] = counts.get(int(lidx), 0) + 1

    # Include legacy pre-0015 dispatches that have no DispatchFulfillment rows yet
    legacy_rows = list(
        db.scalars(
            select(DispatchRecord).where(
                DispatchRecord.org_id == org_id,
                DispatchRecord.sales_order_id == sales_order_id,
                DispatchRecord.status != "CANCELLED",
            )
        ).all()
    )
    for d in legacy_rows:
        if d.id in structured_dispatch_ids:
            continue
        ref = d.delivery_challan_ref or ""
        if ":L" in ref:
            tail = ref.rsplit(":L", 1)[-1]
            if tail.isdigit():
                lidx = int(tail)
                counts[lidx] = counts.get(lidx, 0) + len(d.product_instance_ids_json or [])
    return counts


@router.get("/sales-orders")
def list_sales_orders(
    ctx: AuthContext = Depends(require_permission("customers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    rows = list(
        db.scalars(
            select(SalesOrder)
            .where(SalesOrder.org_id == org_id)
            .order_by(desc(SalesOrder.created_at))
            .limit(100)
        ).all()
    )
    cust_ids = [r.customer_id for r in rows]
    custs: dict[uuid.UUID, tuple[str, str | None]] = {}
    if cust_ids:
        for cid, cname, cgstin in db.execute(
            select(Customer.id, Customer.company_name, Customer.gstin).where(
                Customer.org_id == org_id, Customer.id.in_(cust_ids)
            )
        ).all():
            custs[cid] = (cname, cgstin)
    out: list[dict[str, Any]] = []
    for r in rows:
        lcounts = _line_fulfilled_counts(db, org_id=org_id, sales_order_id=r.id)
        enriched_lines: list[dict[str, Any]] = []
        tot_rem = Decimal("0")
        for idx, ln in enumerate(r.lines_json or []):
            qty = Decimal(str(ln.get("quantity", 0)))
            ful = Decimal(str(lcounts.get(idx, 0)))
            rem = max(Decimal("0"), qty - ful)
            tot_rem += rem
            enriched_lines.append(
                {
                    "line_index": idx,
                    "description": str(ln.get("description") or f"Line {idx + 1}"),
                    "quantity": str(qty),
                    "unit": str(ln.get("unit") or "pcs"),
                    "fulfilled_qty": str(ful),
                    "remaining_qty": str(rem),
                    "product_id": ln.get("product_id"),
                    "product_code": ln.get("product_code"),
                    "drawing_revision_id": ln.get("drawing_revision_id"),
                }
            )
        cname, cgstin = custs.get(r.customer_id, ("", None))
        out.append(
            {
                "id": str(r.id),
                "code": r.code,
                "customer_id": str(r.customer_id),
                "customer_name": cname or None,
                "customer_gstin": cgstin,
                "customer_po_ref": r.customer_po_ref,
                "priority": r.priority,
                "status": r.status,
                "delivery_date": r.delivery_date.isoformat() if r.delivery_date else None,
                "total_amount_inr": str(r.total_amount_inr),
                "progress_pct": str(r.progress_pct),
                "lines": enriched_lines,
                "total_remaining_qty": str(tot_rem),
                "is_demo": r.is_demo,
                "created_at": r.created_at.isoformat(),
            }
        )
    return out


class ConvertQuoteRequest(BaseModel):
    customer_po_ref: str | None = None
    priority: Literal["LOW", "NORMAL", "HIGH", "URGENT"] = "NORMAL"
    delivery_date: date | None = None


@router.post("/sales-orders/from-quotation/{quotation_id}")
def convert_quotation_to_so(
    quotation_id: uuid.UUID,
    payload: ConvertQuoteRequest,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = db.scalar(
        select(Quotation)
        .where(Quotation.org_id == org_id, Quotation.id == quotation_id)
        .with_for_update()
    )
    if q is None:
        raise AuthError(404, "QUOTATION_NOT_FOUND", "Quotation not found.")
    if q.status == "CONVERTED":
        raise AuthError(409, "ALREADY_CONVERTED", "This quotation has already been converted.")
    if q.status != "ACCEPTED":
        raise AuthError(
            422,
            "QUOTATION_NOT_ACCEPTED",
            f"Only ACCEPTED quotations can be converted to sales orders (current status: {q.status}).",
        )
    if q.valid_until is not None and q.valid_until < utc_now().date():
        raise AuthError(
            422,
            "QUOTATION_EXPIRED",
            f"Quotation {q.code} expired on {q.valid_until.isoformat()} and cannot be converted.",
        )
    lines = list(
        db.scalars(
            select(QuotationLine).where(
                QuotationLine.org_id == org_id, QuotationLine.quotation_id == q.id
            )
        ).all()
    )
    code = allocate_codes(db, org_id=org_id, entity_key="sales_order")[0]
    so = SalesOrder(
        org_id=org_id,
        code=code,
        customer_id=q.customer_id,
        quotation_id=q.id,
        customer_po_ref=payload.customer_po_ref,
        priority=payload.priority,
        status="CONFIRMED",
        delivery_date=payload.delivery_date,
        payment_terms=q.payment_terms,
        total_amount_inr=q.grand_total_inr,
        lines_json=[
            {
                "description": ln.description,
                "quantity": str(ln.quantity),
                "unit": ln.unit,
                "unit_price_inr": str(ln.unit_price_inr),
            }
            for ln in lines
        ],
        is_demo=q.is_demo,
        created_by_user_id=ctx.user.id,
    )
    q.status = "CONVERTED"
    db.add(so)
    db.commit()
    return {"id": str(so.id), "code": so.code, "status": so.status}


@router.get("/production-orders")
def list_production_orders(
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(ProductionOrder)
            .where(ProductionOrder.org_id == ctx.organization.id)
            .order_by(desc(ProductionOrder.created_at))
            .limit(100)
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "sales_order_id": str(r.sales_order_id) if r.sales_order_id else None,
            "title": r.title,
            "priority": r.priority,
            "status": r.status,
            "estimated_minutes": r.estimated_minutes,
            "due_date": r.due_date.isoformat() if r.due_date else None,
            "is_demo": r.is_demo,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/job-cards")
def list_job_cards(
    status: str = Query(default=""),
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    q = select(JobCard).where(JobCard.org_id == ctx.organization.id)
    if status:
        q = q.where(JobCard.status == status)
    rows = list(db.scalars(q.order_by(desc(JobCard.created_at)).limit(150)).all())
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "operation_name": r.operation_name,
            "machine_profile_id": str(r.machine_profile_id) if r.machine_profile_id else None,
            "required_qty": str(r.required_qty),
            "completed_qty": str(r.completed_qty),
            "estimated_minutes": r.estimated_minutes,
            "actual_minutes": r.actual_minutes,
            "scheduled_start": r.scheduled_start.isoformat() if r.scheduled_start else None,
            "scheduled_end": r.scheduled_end.isoformat() if r.scheduled_end else None,
            "status": r.status,
            "priority": r.priority,
            "instructions": r.instructions,
            "issue_report": r.issue_report,
            "is_demo": r.is_demo,
        }
        for r in rows
    ]


class JobTransitionRequest(BaseModel):
    target_status: str
    issue_report: str | None = None
    completed_qty: Decimal | None = None


@router.post("/job-cards/{job_card_id}/transition")
def transition_job_card(
    job_card_id: uuid.UUID,
    payload: JobTransitionRequest,
    ctx: AuthContext = Depends(require_permission("cutting.execute")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Validate and apply shop-floor job card state transition (never controls physical machines)."""
    assert ctx.organization is not None
    jc = db.scalar(
        select(JobCard).where(JobCard.org_id == ctx.organization.id, JobCard.id == job_card_id)
    )
    if jc is None:
        raise AuthError(404, "JOB_CARD_NOT_FOUND", "Job card not found.")
    nxt = payload.target_status.upper()
    if nxt not in JOB_TRANSITIONS.get(jc.status, set()):
        raise AuthError(
            422,
            "INVALID_TRANSITION",
            f"Cannot move job card from {jc.status} to {nxt}.",
        )
    now = utc_now()
    if nxt == "STARTED" and jc.started_at is None:
        jc.started_at = now
    if nxt == "COMPLETED":
        jc.completed_at = now
        if payload.completed_qty is not None:
            jc.completed_qty = payload.completed_qty
        if jc.started_at:
            jc.actual_minutes = max(1, int((now - jc.started_at).total_seconds() // 60))
    if payload.issue_report is not None:
        jc.issue_report = payload.issue_report
    jc.status = nxt
    jc.version += 1
    db.commit()
    return {"id": str(jc.id), "code": jc.code, "status": jc.status, "actual_minutes": jc.actual_minutes}


class CreateDispatchRequest(BaseModel):
    sales_order_id: uuid.UUID
    sales_order_line_index: int = Field(..., ge=0)
    product_instance_ids: list[uuid.UUID] = Field(default_factory=list)
    vehicle_number: str | None = None
    transporter_name: str | None = None
    delivery_challan_ref: str | None = None


@router.get("/dispatches/eligible-products")
def list_eligible_dispatch_products(
    sales_order_id: uuid.UUID = Query(...),
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    """Return READY_FOR_DISPATCH finished products eligible for the given Sales Order."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    so = db.scalar(
        select(SalesOrder).where(SalesOrder.org_id == org_id, SalesOrder.id == sales_order_id)
    )
    if so is None:
        raise AuthError(404, "SALES_ORDER_NOT_FOUND", "Sales order not found.")
    can_fin = "financial.read" in ctx.permissions
    pis = list(
        db.scalars(
            select(ProductInstance)
            .where(
                ProductInstance.org_id == org_id,
                ProductInstance.is_demo.is_(so.is_demo),
                ProductInstance.status == "READY_FOR_DISPATCH",
                ProductInstance.quality_disposition == "PASSED",
            )
            .order_by(ProductInstance.serial_number.asc())
            .limit(200)
        ).all()
    )
    out: list[dict[str, Any]] = []
    for pi in pis:
        prod = db.scalar(select(Product).where(Product.org_id == org_id, Product.id == pi.product_id))
        if prod is None:
            continue
        if pi.assembly_work_order_id is not None:
            wo = db.scalar(
                select(AssemblyWorkOrder).where(
                    AssemblyWorkOrder.org_id == org_id,
                    AssemblyWorkOrder.id == pi.assembly_work_order_id,
                )
            )
            if wo is not None:
                if wo.customer_id is not None and wo.customer_id != so.customer_id:
                    continue
                if wo.production_ref and wo.production_ref.strip() and wo.production_ref.strip() != so.code:
                    continue
        else:
            if prod.customer_id is not None and prod.customer_id != so.customer_id:
                continue
        if prod.work_order_ref and prod.work_order_ref.strip() and prod.work_order_ref.strip() != so.code:
            continue
        dto = _instance_dto(db, pi, can_read_financial=can_fin)
        if dto.missing_required_lines or dto.blocking_ncr_count > 0 or dto.held_component_count > 0:
            continue
        out.append(
            {
                "id": str(pi.id),
                "serial_number": pi.serial_number,
                "product_id": str(prod.id),
                "product_code": prod.code,
                "product_name": prod.name,
                "bom_revision_label": dto.bom_revision_label,
                "quality_disposition": pi.quality_disposition,
                "status": pi.status,
            }
        )
    return out


@router.post("/dispatches")
def create_dispatch(
    payload: CreateDispatchRequest,
    ctx: AuthContext = Depends(require_permission("assemblies.approve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create a dispatch record enforcing strict SO line matching, structured DispatchFulfillment & QC gates."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    so = db.scalar(
        select(SalesOrder)
        .where(SalesOrder.org_id == org_id, SalesOrder.id == payload.sales_order_id)
        .with_for_update()
    )
    if so is None:
        raise AuthError(404, "SALES_ORDER_NOT_FOUND", "Sales order not found.")
    if so.status in {"CANCELLED", "ON_HOLD"}:
        raise AuthError(
            409,
            "SALES_ORDER_BLOCKED",
            f"Cannot dispatch against a {so.status} sales order.",
        )
    so_lines = so.lines_json or []
    if payload.sales_order_line_index >= len(so_lines):
        raise AuthError(
            422,
            "INVALID_LINE_INDEX",
            f"Sales order line index {payload.sales_order_line_index} does not exist on {so.code}.",
        )
    target_line = so_lines[payload.sales_order_line_index]
    if not payload.product_instance_ids:
        raise AuthError(422, "PRODUCTS_REQUIRED", "Select at least one finished product to dispatch.")

    seen_ids: set[uuid.UUID] = set()
    instances: list[tuple[ProductInstance, Product, str | None]] = []
    can_fin = "financial.read" in ctx.permissions
    line_expected_pid = target_line.get("product_id")
    line_expected_pcode = str(target_line.get("product_code") or "").strip() or None
    line_expected_drawing_rev = str(target_line.get("drawing_revision_id") or "").strip() or None
    line_expected_bom_rev = str(target_line.get("bom_revision_label") or "").strip() or None

    for pid in payload.product_instance_ids:
        if pid in seen_ids:
            raise AuthError(422, "DUPLICATE_PRODUCT", f"Duplicate product instance {pid} in dispatch list.")
        seen_ids.add(pid)
        pi = db.scalar(
            select(ProductInstance)
            .where(ProductInstance.org_id == org_id, ProductInstance.id == pid)
            .with_for_update()
        )
        if pi is None:
            raise AuthError(404, "PRODUCT_INSTANCE_NOT_FOUND", f"Product instance {pid} not found.")
        if pi.is_demo != so.is_demo:
            raise AuthError(
                409,
                "MIXED_DEMO_OPERATIONAL",
                f"Cannot dispatch {'sample' if pi.is_demo else 'operational'} product "
                f"{pi.serial_number} against {'sample' if so.is_demo else 'operational'} order {so.code}.",
            )
        prod_obj = db.scalar(
            select(Product).where(Product.org_id == org_id, Product.id == pi.product_id)
        )
        if prod_obj is None:
            raise AuthError(404, "PRODUCT_NOT_FOUND", f"Product definition missing for {pi.serial_number}.")

        # Verify EXACT customer & sales order fulfillment relationship (prevents cross-order dispatch for same customer!)
        bom_rev_label: str | None = None
        if pi.assembly_work_order_id is not None:
            wo_row = db.execute(
                select(
                    AssemblyWorkOrder.customer_id,
                    AssemblyWorkOrder.production_ref,
                    AssemblyWorkOrder.bom_revision_id,
                ).where(
                    AssemblyWorkOrder.org_id == org_id,
                    AssemblyWorkOrder.id == pi.assembly_work_order_id,
                )
            ).first()
            if wo_row is not None:
                wo_cust, wo_ref, wo_bom_rev_id = wo_row
                if wo_cust is not None and wo_cust != so.customer_id:
                    raise AuthError(
                        409,
                        "CUSTOMER_ORDER_MISMATCH",
                        f"Product {pi.serial_number} belongs to a different customer than sales order {so.code}.",
                    )
                if wo_ref and wo_ref.strip() and wo_ref.strip() != so.code:
                    raise AuthError(
                        409,
                        "ORDER_REFERENCE_MISMATCH",
                        f"Product {pi.serial_number} is assigned to order '{wo_ref}', not '{so.code}'.",
                    )
                bom_rev_label = db.scalar(
                    select(BomRevision.revision_label).where(BomRevision.id == wo_bom_rev_id)
                )
            if prod_obj.work_order_ref and prod_obj.work_order_ref.strip() != so.code:
                raise AuthError(
                    409,
                    "ORDER_REFERENCE_MISMATCH",
                    f"Product {pi.serial_number} references order '{prod_obj.work_order_ref}', not '{so.code}'.",
                )
        else:
            if prod_obj.customer_id is not None and prod_obj.customer_id != so.customer_id:
                raise AuthError(
                    409,
                    "CUSTOMER_ORDER_MISMATCH",
                    f"Product {pi.serial_number} belongs to a different customer than sales order {so.code}.",
                )
            if prod_obj.work_order_ref and prod_obj.work_order_ref.strip() != so.code:
                raise AuthError(
                    409,
                    "ORDER_REFERENCE_MISMATCH",
                    f"Product {pi.serial_number} references order '{prod_obj.work_order_ref}', not '{so.code}'.",
                )

        # Enforce product specification / code matching when SO line declares them
        if line_expected_pid and str(prod_obj.id) != str(line_expected_pid):
            raise AuthError(
                409,
                "LINE_PRODUCT_MISMATCH",
                f"Product {prod_obj.code} ({pi.serial_number}) does not match SO line {payload.sales_order_line_index + 1} product specification.",
            )
        if line_expected_pcode and prod_obj.code != line_expected_pcode:
            raise AuthError(
                409,
                "LINE_PRODUCT_MISMATCH",
                f"Product code {prod_obj.code} does not match SO line {payload.sales_order_line_index + 1} expected code {line_expected_pcode}.",
            )

        # Enforce BOM revision STRICTLY separately from drawing revision (never skip if missing!)
        if line_expected_bom_rev:
            if not bom_rev_label:
                raise AuthError(
                    409,
                    "LINE_BOM_REVISION_MISSING",
                    f"SO line {payload.sales_order_line_index + 1} requires BOM revision '{line_expected_bom_rev}', "
                    f"but {pi.serial_number} has no recorded BOM revision.",
                )
            if bom_rev_label.strip() != line_expected_bom_rev:
                raise AuthError(
                    409,
                    "LINE_BOM_REVISION_MISMATCH",
                    f"Product {pi.serial_number} BOM revision '{bom_rev_label}' does not match "
                    f"required '{line_expected_bom_rev}'.",
                )

        # Enforce authoritative DRAWING revision strictly from manufacturing/cutting/job-card evidence!
        drawing_evidence: set[str] = set()
        if line_expected_drawing_rev:
            # 1) Manufactured component -> CuttingOutput -> CuttingOperation.drawing_revision_ref
            installed_item_ids = list(
                db.scalars(
                    select(ProductAssignment.material_item_id).where(
                        ProductAssignment.org_id == org_id,
                        ProductAssignment.product_instance_id == pi.id,
                        ProductAssignment.status == "INSTALLED",
                    )
                ).all()
            )
            if installed_item_ids:
                cut_refs = list(
                    db.scalars(
                        select(CuttingOperation.drawing_revision_ref)
                        .join(
                            CuttingOutput,
                            CuttingOutput.cutting_operation_id == CuttingOperation.id,
                        )
                        .where(
                            CuttingOutput.org_id == org_id,
                            CuttingOutput.material_item_id.in_(installed_item_ids),
                            CuttingOperation.drawing_revision_ref.is_not(None),
                        )
                    ).all()
                )
                for cr in cut_refs:
                    if cr and cr.strip():
                        drawing_evidence.add(cr.strip())
            # 2) Linked JobCard drawing_revision_id for this sales order
            jc_rev_ids = list(
                db.scalars(
                    select(JobCard.drawing_revision_id).where(
                        JobCard.org_id == org_id,
                        JobCard.sales_order_id == so.id,
                        JobCard.drawing_revision_id.is_not(None),
                    )
                ).all()
            )
            for jrid in jc_rev_ids:
                if jrid is not None:
                    drawing_evidence.add(str(jrid))
            # Resolve DrawingRevision label if expected is a UUID (or vice versa)
            expected_rev_tokens = {line_expected_drawing_rev}
            try:
                expected_uuid = uuid.UUID(line_expected_drawing_rev)
                rev_obj = db.scalar(
                    select(DrawingRevision).where(
                        DrawingRevision.org_id == org_id,
                        DrawingRevision.id == expected_uuid,
                    )
                )
                if rev_obj is None:
                    raise AuthError(
                        409,
                        "LINE_DRAWING_REVISION_MISMATCH",
                        f"Required drawing revision '{line_expected_drawing_rev}' does not exist in this organization.",
                    )
            except ValueError:
                pass
            if not drawing_evidence:
                raise AuthError(
                    409,
                    "LINE_DRAWING_REVISION_MISSING",
                    f"SO line {payload.sales_order_line_index + 1} requires drawing revision "
                    f"'{line_expected_drawing_rev}', but {pi.serial_number} has no authoritative cutting/job-card drawing revision evidence.",
                )
            if not (drawing_evidence & expected_rev_tokens):
                raise AuthError(
                    409,
                    "LINE_DRAWING_REVISION_MISMATCH",
                    f"Product {pi.serial_number} drawing revision evidence {sorted(drawing_evidence)} "
                    f"does not match required '{line_expected_drawing_rev}'.",
                )

        # Preserve BOM revision and Drawing revision separately on DispatchFulfillment
        parts_rev: list[str] = []
        if bom_rev_label:
            parts_rev.append(f"BOM:{bom_rev_label}")
        if line_expected_drawing_rev and (drawing_evidence & {line_expected_drawing_rev}):
            parts_rev.append(f"DWG:{line_expected_drawing_rev}")
        elif drawing_evidence:
            parts_rev.append(f"DWG:{sorted(drawing_evidence)[0]}")
        combined_rev_ref = "|".join(parts_rev) if parts_rev else None

        if pi.status == "DISPATCHED":
            raise AuthError(
                409,
                "ALREADY_DISPATCHED",
                f"Product {pi.serial_number} has already been dispatched.",
            )
        if pi.status != "READY_FOR_DISPATCH":
            raise AuthError(
                409,
                "NOT_READY_FOR_DISPATCH",
                f"Product {pi.serial_number} must be READY_FOR_DISPATCH (current: {pi.status}).",
            )
        # Reuse authoritative assembly dispatch eligibility checks (QC, BOM, blocking NCRs, component/batch holds!)
        dto = _instance_dto(db, pi, can_read_financial=can_fin)
        if pi.quality_disposition != "PASSED":
            raise AuthError(
                409,
                "DISPATCH_BLOCKED_QUALITY",
                f"Product {pi.serial_number} failed final QC gate (quality: {pi.quality_disposition}).",
            )
        if dto.missing_required_lines:
            raise AuthError(
                409,
                "MISSING_BOM_COMPONENTS",
                f"Product {pi.serial_number} is missing required BOM components: {', '.join(dto.missing_required_lines)}.",
            )
        if dto.blocking_ncr_count > 0:
            raise AuthError(
                409,
                "BLOCKING_NCR_OPEN",
                f"Product {pi.serial_number} has {dto.blocking_ncr_count} open blocking NCR(s).",
            )
        if dto.held_component_count > 0:
            raise AuthError(
                409,
                "INSTALLED_COMPONENT_ON_HOLD",
                f"Product {pi.serial_number} has held/blocked component(s) or source batch(es): {'; '.join(dto.held_component_warnings)}.",
            )
        instances.append((pi, prod_obj, combined_rev_ref or dto.bom_revision_label))

    # Enforce remaining ordered quantity & STRICT per-line fulfillment tracking
    ordered_qty = sum((Decimal(str(ln.get("quantity", 0))) for ln in so_lines), Decimal("0"))
    prev_dispatches = list(
        db.scalars(
            select(DispatchRecord).where(
                DispatchRecord.org_id == org_id,
                DispatchRecord.sales_order_id == so.id,
                DispatchRecord.status != "CANCELLED",
            )
        ).all()
    )
    already_dispatched_count = sum(len(d.product_instance_ids_json or []) for d in prev_dispatches)
    new_total_dispatched = already_dispatched_count + len(instances)
    if ordered_qty > 0 and Decimal(new_total_dispatched) > ordered_qty:
        raise AuthError(
            409,
            "EXCEEDS_ORDERED_QTY",
            f"Dispatching {len(instances)} unit(s) would exceed ordered quantity "
            f"({new_total_dispatched} > {ordered_qty}) for {so.code}.",
        )

    line_counts = _line_fulfilled_counts(db, org_id=org_id, sales_order_id=so.id)
    line_qty = Decimal(str(target_line.get("quantity", 0)))
    line_prev = line_counts.get(payload.sales_order_line_index, 0)
    if line_qty > 0 and Decimal(line_prev + len(instances)) > line_qty:
        raise AuthError(
            409,
            "EXCEEDS_LINE_QTY",
            f"Dispatching {len(instances)} unit(s) exceeds remaining quantity "
            f"({line_prev + len(instances)} > {line_qty}) on line {payload.sales_order_line_index + 1}.",
        )

    code = allocate_codes(db, org_id=org_id, entity_key="dispatch")[0]
    now = utc_now()
    rec = DispatchRecord(
        org_id=org_id,
        code=code,
        sales_order_id=so.id,
        customer_id=so.customer_id,
        product_instance_ids_json=[str(x) for x in payload.product_instance_ids],
        vehicle_number=payload.vehicle_number,
        transporter_name=payload.transporter_name,
        delivery_challan_ref=(payload.delivery_challan_ref or code).strip(),
        dispatch_date=now.date(),
        status="DISPATCHED",
        is_demo=so.is_demo,
        created_by_user_id=ctx.user.id,
    )
    db.add(rec)
    db.flush()

    spec_label = str(target_line.get("description") or f"Line {payload.sales_order_line_index + 1}")[:300]
    for pi, prod_obj, rev_ref in instances:
        pi.status = "DISPATCHED"
        pi.dispatched_at = now
        pi.version += 1
        db.add(
            DispatchFulfillment(
                org_id=org_id,
                dispatch_record_id=rec.id,
                sales_order_id=so.id,
                sales_order_line_index=payload.sales_order_line_index,
                product_instance_id=pi.id,
                product_id=prod_obj.id,
                product_spec_snapshot=f"{prod_obj.code} — {spec_label}"[:300],
                revision_ref=rev_ref,
                quantity=Decimal("1"),
                is_demo=so.is_demo,
                created_at=now,
            )
        )
    if ordered_qty > 0:
        pct = min(Decimal("100.00"), (Decimal(new_total_dispatched) / ordered_qty * Decimal("100")).quantize(Decimal("0.01")))
        so.progress_pct = pct
        so.status = "COMPLETED" if Decimal(new_total_dispatched) >= ordered_qty else "PARTIALLY_DISPATCHED"
    else:
        so.status = "PARTIALLY_DISPATCHED"
    so.version += 1
    db.flush()
    record_audit_event(
        db,
        action="DISPATCH_CREATED",
        entity_type="dispatch_record",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=rec.id,
        after_state={
            "code": rec.code,
            "sales_order": so.code,
            "line_index": payload.sales_order_line_index,
            "serials": [p.serial_number for p, _, _ in instances],
        },
    )
    db.commit()
    return {
        "id": str(rec.id),
        "code": rec.code,
        "status": rec.status,
        "sales_order_line_index": payload.sales_order_line_index,
        "delivery_challan_ref": rec.delivery_challan_ref,
        "dispatched_count": len(instances),
    }


@router.get("/dispatches/{dispatch_id}/challan-pdf")
def download_delivery_challan_pdf(
    dispatch_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    """Download printable A4 Delivery Challan & Packing List PDF."""
    assert ctx.organization is not None
    org = ctx.organization
    rec = db.scalar(
        select(DispatchRecord).where(
            DispatchRecord.org_id == org.id, DispatchRecord.id == dispatch_id
        )
    )
    if rec is None:
        raise AuthError(404, "DISPATCH_NOT_FOUND", "Dispatch record not found.")
    so = db.scalar(select(SalesOrder).where(SalesOrder.org_id == org.id, SalesOrder.id == rec.sales_order_id))
    cust = db.scalar(select(Customer).where(Customer.org_id == org.id, Customer.id == rec.customer_id))
    ful_rows = list(
        db.scalars(
            select(DispatchFulfillment).where(
                DispatchFulfillment.org_id == org.id,
                DispatchFulfillment.dispatch_record_id == rec.id,
            )
        ).all()
    )
    items: list[dict[str, Any]] = []
    if ful_rows:
        for fr in ful_rows:
            pi = db.scalar(select(ProductInstance).where(ProductInstance.id == fr.product_instance_id))
            items.append(
                {
                    "serial_number": pi.serial_number if pi else str(fr.product_instance_id),
                    "spec": fr.product_spec_snapshot,
                    "line_index": fr.sales_order_line_index,
                    "qc": pi.quality_disposition if pi else "PASSED",
                    "quantity": str(fr.quantity),
                }
            )
    else:
        for pid_str in rec.product_instance_ids_json or []:
            try:
                pi = db.scalar(select(ProductInstance).where(ProductInstance.id == uuid.UUID(pid_str)))
            except ValueError:
                pi = None
            items.append(
                {
                    "serial_number": pi.serial_number if pi else pid_str,
                    "spec": "Dispatched unit (legacy record)",
                    "line_index": 0,
                    "qc": pi.quality_disposition if pi else "PASSED",
                    "quantity": "1",
                }
            )
    pdf_bytes = render_delivery_challan_pdf(
        factory_name=org.name,
        factory_address=getattr(org, "address", None),
        factory_gstin=getattr(org, "gstin", None),
        customer_name=cust.company_name if cust else "Customer",
        customer_address=cust.address if cust else None,
        customer_gstin=cust.gstin if cust else None,
        challan_ref=rec.delivery_challan_ref or rec.code,
        dispatch_code=rec.code,
        dispatch_date=rec.dispatch_date.isoformat() if rec.dispatch_date else utc_now().date().isoformat(),
        sales_order_code=so.code if so else "—",
        vehicle_number=rec.vehicle_number,
        transporter_name=rec.transporter_name,
        status=rec.status,
        items=items,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="challan_{rec.code}.pdf"'},
    )


@router.get("/dispatches")
def list_dispatches(
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    rows = list(
        db.scalars(
            select(DispatchRecord)
            .where(DispatchRecord.org_id == org_id)
            .order_by(desc(DispatchRecord.created_at))
            .limit(100)
        ).all()
    )
    so_codes = {
        sid: sc
        for sid, sc in db.execute(
            select(SalesOrder.id, SalesOrder.code).where(SalesOrder.org_id == org_id)
        ).all()
    }
    cust_names = {
        cid: cn
        for cid, cn in db.execute(
            select(Customer.id, Customer.company_name).where(Customer.org_id == org_id)
        ).all()
    }
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "sales_order_id": str(r.sales_order_id),
            "sales_order_code": so_codes.get(r.sales_order_id),
            "customer_id": str(r.customer_id),
            "customer_name": cust_names.get(r.customer_id),
            "product_count": len(r.product_instance_ids_json or []),
            "vehicle_number": r.vehicle_number,
            "transporter_name": r.transporter_name,
            "delivery_challan_ref": r.delivery_challan_ref,
            "dispatch_date": r.dispatch_date.isoformat() if r.dispatch_date else None,
            "status": r.status,
            "proof_of_delivery_notes": r.proof_of_delivery_notes,
            "is_demo": r.is_demo,
        }
        for r in rows
    ]


class ConfirmDeliveryRequest(BaseModel):
    proof_of_delivery_notes: str = Field(default="Delivered and acknowledged", max_length=1000)


@router.post("/dispatches/{dispatch_id}/deliver")
def confirm_delivery(
    dispatch_id: uuid.UUID,
    payload: ConfirmDeliveryRequest,
    ctx: AuthContext = Depends(require_permission("assemblies.approve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    rec = db.scalar(
        select(DispatchRecord)
        .where(DispatchRecord.org_id == ctx.organization.id, DispatchRecord.id == dispatch_id)
        .with_for_update()
    )
    if rec is None:
        raise AuthError(404, "DISPATCH_NOT_FOUND", "Dispatch record not found.")
    if rec.status not in {"DISPATCHED", "IN_TRANSIT"}:
        raise AuthError(422, "INVALID_STATUS", f"Cannot mark {rec.status} dispatch as delivered.")
    rec.status = "DELIVERED"
    rec.proof_of_delivery_notes = payload.proof_of_delivery_notes
    db.commit()
    return {"id": str(rec.id), "code": rec.code, "status": rec.status}


@router.get("/feedback")
def list_feedback(
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(FactoryFeedback)
            .where(FactoryFeedback.org_id == ctx.organization.id)
            .order_by(desc(FactoryFeedback.created_at))
            .limit(100)
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "module_ref": r.module_ref,
            "category": r.category,
            "severity": r.severity,
            "description": r.description,
            "status": r.status,
            "resolution_notes": r.resolution_notes,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


class SubmitFeedbackRequest(BaseModel):
    module_ref: str = Field(..., min_length=1, max_length=120)
    category: str = "USABILITY"
    severity: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"] = "MEDIUM"
    description: str = Field(..., min_length=5, max_length=2000)


@router.post("/feedback")
def submit_feedback(
    payload: SubmitFeedbackRequest,
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    code = allocate_codes(db, org_id=ctx.organization.id, entity_key="feedback")[0]
    fb = FactoryFeedback(
        org_id=ctx.organization.id,
        code=code,
        module_ref=payload.module_ref.strip(),
        category=payload.category.upper(),
        severity=payload.severity,
        description=payload.description.strip(),
        status="OPEN",
        submitted_by_user_id=ctx.user.id,
    )
    db.add(fb)
    db.commit()
    return {"id": str(fb.id), "code": fb.code, "status": fb.status}


@router.get("/job-cards/check-conflict")
def check_schedule_conflict(
    machine_profile_id: uuid.UUID,
    start: datetime,
    end: datetime,
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Prevent double-booking a machine for overlapping scheduled job cards."""
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(JobCard).where(
                JobCard.org_id == ctx.organization.id,
                JobCard.machine_profile_id == machine_profile_id,
                JobCard.status.notin_(["CLOSED", "ACCEPTED"]),
                JobCard.scheduled_start < end,
                JobCard.scheduled_end > start,
            )
        ).all()
    )
    return {
        "has_conflict": bool(rows),
        "conflicting_codes": [r.code for r in rows],
    }


class CreateProductionOrderRequest(BaseModel):
    sales_order_id: uuid.UUID | None = None
    title: str = Field(..., min_length=2, max_length=200)
    priority: Literal["LOW", "NORMAL", "HIGH", "URGENT"] = "NORMAL"
    estimated_minutes: int = Field(default=60, ge=0)
    due_date: date | None = None
    notes: str | None = None


@router.post("/production-orders")
def create_production_order(
    payload: CreateProductionOrderRequest,
    ctx: AuthContext = Depends(require_permission("cutting.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create a production order with live inventory & compatible remnant snapshot."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    po_is_demo = False
    if payload.sales_order_id is not None:
        so = db.scalar(
            select(SalesOrder).where(
                SalesOrder.org_id == org_id, SalesOrder.id == payload.sales_order_id
            )
        )
        if so is None:
            raise AuthError(404, "SALES_ORDER_NOT_FOUND", "Sales order not found.")
        po_is_demo = so.is_demo
    avail_sheets = int(
        len(
            list(
                db.scalars(
                    select(MaterialItem.id).where(
                        MaterialItem.org_id == org_id,
                        MaterialItem.is_archived.is_(False),
                        MaterialItem.available_qty > 0,
                        MaterialItem.shape_type.in_(["RECTANGULAR_SHEET", "CIRCULAR_SHEET", "PLATE"]),
                    )
                ).all()
            )
        )
    )
    avail_remnants = int(
        len(
            list(
                db.scalars(
                    select(MaterialItem.id).where(
                        MaterialItem.org_id == org_id,
                        MaterialItem.is_archived.is_(False),
                        MaterialItem.available_qty > 0,
                        MaterialItem.shape_type == "REUSABLE_REMNANT",
                    )
                ).all()
            )
        )
    )
    code = allocate_codes(db, org_id=org_id, entity_key="production_order")[0]
    po = ProductionOrder(
        org_id=org_id,
        code=code,
        sales_order_id=payload.sales_order_id,
        title=payload.title.strip(),
        priority=payload.priority,
        status="PLANNED",
        material_plan_json={
            "available_raw_sheets": avail_sheets,
            "available_reusable_remnants": avail_remnants,
            "snapshot_at": utc_now().isoformat(),
        },
        estimated_minutes=payload.estimated_minutes,
        due_date=payload.due_date,
        notes=payload.notes,
        is_demo=po_is_demo,
        created_by_user_id=ctx.user.id,
    )
    db.add(po)
    db.commit()
    return {
        "id": str(po.id),
        "code": po.code,
        "status": po.status,
        "material_plan": po.material_plan_json,
    }


class CreateJobCardRequest(BaseModel):
    production_order_id: uuid.UUID | None = None
    sales_order_id: uuid.UUID | None = None
    machine_profile_id: uuid.UUID | None = None
    assigned_operator_id: uuid.UUID | None = None
    operation_name: str = Field(..., min_length=2, max_length=200)
    required_qty: Decimal = Field(default=Decimal("1"), gt=0)
    estimated_minutes: int = Field(default=30, ge=1)
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    priority: Literal["LOW", "NORMAL", "HIGH", "URGENT"] = "NORMAL"
    instructions: str | None = None


@router.post("/job-cards")
def create_job_card(
    payload: CreateJobCardRequest,
    ctx: AuthContext = Depends(require_permission("cutting.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create a scheduled Job Card preventing machine maintenance & double-booking conflicts."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    if payload.machine_profile_id is not None:
        m = db.scalar(
            select(MachineProfile).where(
                MachineProfile.org_id == org_id, MachineProfile.id == payload.machine_profile_id
            )
        )
        if m is None:
            raise AuthError(404, "MACHINE_NOT_FOUND", "Machine not found.")
        if m.status in {"MAINTENANCE", "BREAKDOWN", "OFFLINE"}:
            raise AuthError(
                409,
                "MACHINE_UNAVAILABLE",
                f"Cannot schedule job on {m.name} (status: {m.status}).",
            )
        if payload.scheduled_start and payload.scheduled_end:
            if payload.scheduled_end <= payload.scheduled_start:
                raise AuthError(422, "INVALID_WINDOW", "scheduled_end must be after scheduled_start.")
            conflict = db.scalar(
                select(JobCard.code).where(
                    JobCard.org_id == org_id,
                    JobCard.machine_profile_id == payload.machine_profile_id,
                    JobCard.status.notin_(["CLOSED", "ACCEPTED"]),
                    JobCard.scheduled_start < payload.scheduled_end,
                    JobCard.scheduled_end > payload.scheduled_start,
                )
            )
            if conflict:
                raise AuthError(
                    409,
                    "MACHINE_DOUBLE_BOOKED",
                    f"Machine already scheduled for {conflict} during this time window.",
                )
    if payload.assigned_operator_id and payload.scheduled_start and payload.scheduled_end:
        op_conflict = db.scalar(
            select(JobCard.code).where(
                JobCard.org_id == org_id,
                JobCard.assigned_operator_id == payload.assigned_operator_id,
                JobCard.status.notin_(["CLOSED", "ACCEPTED"]),
                JobCard.scheduled_start < payload.scheduled_end,
                JobCard.scheduled_end > payload.scheduled_start,
            )
        )
        if op_conflict:
            raise AuthError(
                409,
                "OPERATOR_DOUBLE_BOOKED",
                f"Operator already assigned to {op_conflict} during this time window.",
            )

    code = allocate_codes(db, org_id=org_id, entity_key="job_card")[0]
    jc = JobCard(
        org_id=org_id,
        code=code,
        production_order_id=payload.production_order_id,
        sales_order_id=payload.sales_order_id,
        machine_profile_id=payload.machine_profile_id,
        assigned_operator_id=payload.assigned_operator_id,
        operation_name=payload.operation_name.strip(),
        required_qty=payload.required_qty,
        estimated_minutes=payload.estimated_minutes,
        scheduled_start=payload.scheduled_start,
        scheduled_end=payload.scheduled_end,
        status="ASSIGNED",
        priority=payload.priority,
        instructions=payload.instructions,
    )
    db.add(jc)
    db.commit()
    return {"id": str(jc.id), "code": jc.code, "status": jc.status}


class RescheduleJobCardRequest(BaseModel):
    machine_profile_id: uuid.UUID | None = None
    assigned_operator_id: uuid.UUID | None = None
    scheduled_start: datetime
    scheduled_end: datetime
    reason: str = Field(default="Schedule adjustment", max_length=500)


@router.patch("/job-cards/{job_card_id}/schedule")
def reschedule_job_card(
    job_card_id: uuid.UUID,
    payload: RescheduleJobCardRequest,
    ctx: AuthContext = Depends(require_permission("cutting.plan")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Transactionally reschedule a Job Card enforcing machine maintenance & conflict locks."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    if payload.scheduled_end <= payload.scheduled_start:
        raise AuthError(422, "INVALID_WINDOW", "scheduled_end must be after scheduled_start.")
    jc = db.scalar(
        select(JobCard)
        .where(JobCard.org_id == org_id, JobCard.id == job_card_id)
        .with_for_update()
    )
    if jc is None:
        raise AuthError(404, "JOB_CARD_NOT_FOUND", "Job card not found.")
    target_machine = payload.machine_profile_id or jc.machine_profile_id
    if target_machine is not None:
        m = db.scalar(
            select(MachineProfile)
            .where(MachineProfile.org_id == org_id, MachineProfile.id == target_machine)
            .with_for_update()
        )
        if m is None:
            raise AuthError(404, "MACHINE_NOT_FOUND", "Machine not found.")
        if m.status in {"MAINTENANCE", "BREAKDOWN", "OFFLINE"}:
            raise AuthError(
                409,
                "MACHINE_UNAVAILABLE",
                f"Cannot reschedule onto {m.name} (status: {m.status}).",
            )
        conflict = db.scalar(
            select(JobCard.code).where(
                JobCard.org_id == org_id,
                JobCard.id != jc.id,
                JobCard.machine_profile_id == target_machine,
                JobCard.status.notin_(["CLOSED", "ACCEPTED"]),
                JobCard.scheduled_start < payload.scheduled_end,
                JobCard.scheduled_end > payload.scheduled_start,
            )
        )
        if conflict:
            raise AuthError(
                409,
                "MACHINE_DOUBLE_BOOKED",
                f"Machine conflict with {conflict}.",
            )
    target_op = payload.assigned_operator_id or jc.assigned_operator_id
    if target_op is not None:
        op_conflict = db.scalar(
            select(JobCard.code).where(
                JobCard.org_id == org_id,
                JobCard.id != jc.id,
                JobCard.assigned_operator_id == target_op,
                JobCard.status.notin_(["CLOSED", "ACCEPTED"]),
                JobCard.scheduled_start < payload.scheduled_end,
                JobCard.scheduled_end > payload.scheduled_start,
            )
        )
        if op_conflict:
            raise AuthError(
                409,
                "OPERATOR_DOUBLE_BOOKED",
                f"Operator conflict with {op_conflict}.",
            )
    prev = {
        "machine_profile_id": str(jc.machine_profile_id) if jc.machine_profile_id else None,
        "scheduled_start": jc.scheduled_start.isoformat() if jc.scheduled_start else None,
        "scheduled_end": jc.scheduled_end.isoformat() if jc.scheduled_end else None,
    }
    jc.machine_profile_id = target_machine
    jc.assigned_operator_id = target_op
    jc.scheduled_start = payload.scheduled_start
    jc.scheduled_end = payload.scheduled_end
    jc.version += 1
    db.flush()
    record_audit_event(
        db,
        action="JOB_CARD_RESCHEDULED",
        entity_type="job_card",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=jc.id,
        before_state=prev,
        after_state={
            "machine_profile_id": str(target_machine) if target_machine else None,
            "scheduled_start": payload.scheduled_start.isoformat(),
            "scheduled_end": payload.scheduled_end.isoformat(),
            "reason": payload.reason,
        },
    )
    db.commit()
    return {"id": str(jc.id), "code": jc.code, "scheduled_start": jc.scheduled_start.isoformat(), "scheduled_end": jc.scheduled_end.isoformat()}
