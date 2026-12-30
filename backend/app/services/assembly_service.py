"""Authoritative Phase 1E.4B Products, Versioned BOM, Assembly & Component History service.

Core manufacturing invariants enforced server-side inside PostgreSQL transactions:
- Approved BOM revisions are immutable; changes create a new revision.
- Multi-level BOM cycles are blocked in service validation and DB trigger trg_bom_prevent_cycle.
- No automatic grade substitution: only explicit alt_material_grade_ids satisfy compatibility.
- Sample provenance (`is_demo`) cannot be mixed between demo and operational components.
- Serialized component double-installation is blocked by row locks AND partial unique DB index.
- Removed / replaced components move to REMOVED -> QUARANTINED (linked QuarantineLot), NEVER
  silently back to AVAILABLE without inspection.
- Replacing/removing a component on a COMPLETED / READY_FOR_DISPATCH unit reverts it to
  INSPECTION (quality_disposition='PENDING') until re-inspected.
- Unknown component purchase cost (`None`) stays `None` (NEVER coerced to Decimal('0.00')).
- Costing is material-only from installed component snapshots (zero double-counting of parent
  sheets, remnants, or finished products).
"""

from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.tz import factory_today
from app.db.base import utc_now
from app.models.inventory_ops import MaterialLocationBalance, QuarantineLot
from app.models.master_data import MaterialGrade, StorageLocation
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.organization import Organization, User
from app.models.party import Customer
from app.models.product import (
    AssemblyWorkOrder,
    AssignmentHistory,
    BomItem,
    BomRevision,
    Product,
    ProductAssignment,
    ProductInstance,
)
from app.models.quality import DocumentLink, Inspection, NonConformanceReport
from app.schemas.assembly import (
    AssemblySchematicPartDTO,
    AssemblyVisualizationDTO,
    AssemblyWorkOrderDTO,
    AssignmentHistoryDTO,
    BomAvailabilityCandidateDTO,
    BomAvailabilityLineDTO,
    BomAvailabilityResponse,
    BomCompareLineDTO,
    BomCompareResponse,
    BomItemDTO,
    BomItemInput,
    BomRevisionDTO,
    CancelAssemblyWoRequest,
    CreateAssemblyWorkOrderRequest,
    CreateBomRevisionRequest,
    CreateProductRequest,
    InspectProductInstanceRequest,
    InstallComponentRequest,
    ProductAssignmentDTO,
    ProductCostSummaryDTO,
    ProductDTO,
    ProductInstanceDTO,
    RemoveComponentRequest,
    ReplaceComponentRequest,
    UpdateBomRevisionRequest,
    UpdateProductRequest,
)
from app.services.auth_service import AuthError
from app.services.inventory_tx_service import (
    _assert_same_request_hash,
    _tx_hash,
    get_effective_quality,
)
from app.services.sequence_service import allocate_code

ZERO = Decimal("0")
TWO_DP = Decimal("0.01")


def _fmt_dims(item: MaterialItem) -> str | None:
    parts: list[str] = []
    if item.length_mm is not None and item.width_mm is not None:
        parts.append(f"{item.length_mm.normalize():f}×{item.width_mm.normalize():f} mm")
    elif item.diameter_mm is not None:
        if item.inner_diameter_mm is not None:
            parts.append(
                f"Ø{item.diameter_mm.normalize():f}/Ø{item.inner_diameter_mm.normalize():f} mm"
            )
        else:
            parts.append(f"Ø{item.diameter_mm.normalize():f} mm")
    if item.thickness_mm is not None:
        parts.append(f"t={item.thickness_mm.normalize():f} mm")
    return " · ".join(parts) if parts else None


def _user_name(db: Session, uid: uuid.UUID | None) -> str | None:
    if uid is None:
        return None
    return db.scalar(select(User.full_name).where(User.id == uid))


# ---------------------------------------------------------------------------
# 1. Product Master
# ---------------------------------------------------------------------------


def _product_dto(
    db: Session, p: Product, *, can_read_customers: bool = True
) -> ProductDTO:
    cust_name = (
        db.scalar(select(Customer.company_name).where(Customer.id == p.customer_id))
        if (p.customer_id and can_read_customers)
        else None
    )
    approved_bom = db.scalar(
        select(BomRevision)
        .where(
            BomRevision.org_id == p.org_id,
            BomRevision.product_id == p.id,
            BomRevision.status == "APPROVED",
        )
        .order_by(desc(BomRevision.revision_number))
        .limit(1)
    )
    bom_cnt = int(
        db.scalar(
            select(func.count(BomRevision.id)).where(
                BomRevision.org_id == p.org_id, BomRevision.product_id == p.id
            )
        )
        or 0
    )
    inst_cnt = int(
        db.scalar(
            select(func.count(ProductInstance.id)).where(
                ProductInstance.org_id == p.org_id, ProductInstance.product_id == p.id
            )
        )
        or 0
    )
    return ProductDTO(
        id=p.id,
        code=p.code,
        name=p.name,
        description=p.description,
        product_type=p.product_type,
        customer_id=p.customer_id if can_read_customers else None,
        customer_name=cust_name,
        work_order_ref=p.work_order_ref,
        drawing_number=p.drawing_number,
        engineering_revision=p.engineering_revision,
        unit=p.unit,
        expected_weight_kg=(
            str(p.expected_weight_kg.normalize()) if p.expected_weight_kg is not None else None
        ),
        quality_requirements=p.quality_requirements,
        start_date=p.start_date.isoformat() if p.start_date else None,
        status=p.status,
        is_archived=p.is_archived,
        is_demo=p.is_demo,
        approved_bom_code=approved_bom.code if approved_bom else None,
        approved_bom_id=approved_bom.id if approved_bom else None,
        bom_count=bom_cnt,
        instance_count=inst_cnt,
        remarks=p.remarks,
        version=p.version,
        created_at=p.created_at.isoformat(),
        updated_at=p.updated_at.isoformat(),
    )


def create_product(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CreateProductRequest,
    is_demo: bool = False,
    can_read_customers: bool = True,
    request_id: str | None = None,
) -> ProductDTO:
    if payload.customer_id is not None:
        cust = db.scalar(
            select(Customer).where(Customer.org_id == org_id, Customer.id == payload.customer_id)
        )
        if cust is None:
            raise AuthError(404, "CUSTOMER_NOT_FOUND", "Customer not found in active organization.")
    code = allocate_code(db, org_id=org_id, entity_key="product")
    p = Product(
        org_id=org_id,
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        product_type=payload.product_type.strip(),
        customer_id=payload.customer_id,
        work_order_ref=payload.work_order_ref,
        drawing_number=payload.drawing_number,
        engineering_revision=payload.engineering_revision.strip(),
        unit=payload.unit.strip(),
        expected_weight_kg=payload.expected_weight_kg,
        quality_requirements=payload.quality_requirements,
        start_date=payload.start_date,
        status="PLANNED",
        is_demo=is_demo,
        created_by_user_id=actor_user_id,
        remarks=payload.remarks,
    )
    db.add(p)
    db.flush()
    record_audit_event(
        db,
        action="PRODUCT_CREATED",
        entity_type="product",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=p.id,
        request_id=request_id,
        after_state={"code": code, "name": p.name},
    )
    db.commit()
    return _product_dto(db, p, can_read_customers=can_read_customers)


def update_product(
    db: Session,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: UpdateProductRequest,
    can_read_customers: bool = True,
    request_id: str | None = None,
) -> ProductDTO:
    p = db.scalar(
        select(Product)
        .where(Product.org_id == org_id, Product.id == product_id)
        .with_for_update()
    )
    if p is None:
        raise AuthError(404, "PRODUCT_NOT_FOUND", "Product not found.")
    if p.version != payload.expected_version:
        raise AuthError(409, "VERSION_CONFLICT", "Product was modified concurrently.")
    if payload.customer_id is not None:
        cust = db.scalar(
            select(Customer).where(Customer.org_id == org_id, Customer.id == payload.customer_id)
        )
        if cust is None:
            raise AuthError(404, "CUSTOMER_NOT_FOUND", "Customer not found.")
        p.customer_id = payload.customer_id
    for field in (
        "name",
        "product_type",
        "description",
        "work_order_ref",
        "drawing_number",
        "engineering_revision",
        "unit",
        "expected_weight_kg",
        "quality_requirements",
        "remarks",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(p, field, val.strip() if isinstance(val, str) else val)
    p.version += 1
    record_audit_event(
        db,
        action="PRODUCT_UPDATED",
        entity_type="product",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=p.id,
        request_id=request_id,
        after_state={"code": p.code, "engineering_revision": p.engineering_revision},
    )
    db.commit()
    return _product_dto(db, p, can_read_customers=can_read_customers)


def archive_product(
    db: Session,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    can_read_customers: bool = True,
    request_id: str | None = None,
) -> ProductDTO:
    p = db.scalar(
        select(Product)
        .where(Product.org_id == org_id, Product.id == product_id)
        .with_for_update()
    )
    if p is None:
        raise AuthError(404, "PRODUCT_NOT_FOUND", "Product not found.")
    p.is_archived = True
    p.archived_at = utc_now()
    p.version += 1
    record_audit_event(
        db,
        action="PRODUCT_ARCHIVED",
        entity_type="product",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=p.id,
        request_id=request_id,
        after_state={"code": p.code},
    )
    db.commit()
    return _product_dto(db, p, can_read_customers=can_read_customers)


def list_products(
    db: Session,
    *,
    org_id: uuid.UUID,
    q: str = "",
    include_archived: bool = False,
    sample_filter: str = "all",
    can_read_customers: bool = True,
) -> list[ProductDTO]:
    stmt = select(Product).where(Product.org_id == org_id)
    if not include_archived:
        stmt = stmt.where(Product.is_archived.is_(False))
    if sample_filter == "sample":
        stmt = stmt.where(Product.is_demo.is_(True))
    elif sample_filter == "operational":
        stmt = stmt.where(Product.is_demo.is_(False))
    if q.strip():
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Product.code.ilike(pat),
                Product.name.ilike(pat),
                Product.drawing_number.ilike(pat),
                Product.product_type.ilike(pat),
            )
        )
    prods = list(db.scalars(stmt.order_by(desc(Product.created_at)).limit(200)).all())
    return [_product_dto(db, p, can_read_customers=can_read_customers) for p in prods]


def get_product(
    db: Session,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    can_read_customers: bool = True,
) -> ProductDTO:
    p = db.scalar(select(Product).where(Product.org_id == org_id, Product.id == product_id))
    if p is None:
        raise AuthError(404, "PRODUCT_NOT_FOUND", "Product not found.")
    return _product_dto(db, p, can_read_customers=can_read_customers)


# ---------------------------------------------------------------------------
# 2. Versioned Bill of Materials (BOM)
# ---------------------------------------------------------------------------


def _bom_item_dto(db: Session, bi: BomItem) -> BomItemDTO:
    grade_name = (
        db.scalar(select(MaterialGrade.grade_name).where(MaterialGrade.id == bi.material_grade_id))
        if bi.material_grade_id
        else None
    )
    sub_code = None
    sub_name = None
    if bi.sub_product_id:
        sp = db.get(Product, bi.sub_product_id)
        if sp:
            sub_code = sp.code
            sub_name = sp.name
    return BomItemDTO(
        id=bi.id,
        line_number=bi.line_number,
        component_name=bi.component_name,
        component_ref=bi.component_ref,
        required_qty=str(bi.required_qty.normalize()),
        unit=bi.unit,
        material_grade_id=bi.material_grade_id,
        material_grade_name=grade_name,
        sub_product_id=bi.sub_product_id,
        sub_product_code=sub_code,
        sub_product_name=sub_name,
        shape_type=bi.shape_type,
        required_length_mm=(
            str(bi.required_length_mm.normalize()) if bi.required_length_mm is not None else None
        ),
        required_width_mm=(
            str(bi.required_width_mm.normalize()) if bi.required_width_mm is not None else None
        ),
        required_thickness_mm=(
            str(bi.required_thickness_mm.normalize())
            if bi.required_thickness_mm is not None
            else None
        ),
        required_diameter_mm=(
            str(bi.required_diameter_mm.normalize())
            if bi.required_diameter_mm is not None
            else None
        ),
        required_inner_diameter_mm=(
            str(bi.required_inner_diameter_mm.normalize())
            if bi.required_inner_diameter_mm is not None
            else None
        ),
        tolerance_mm=(str(bi.tolerance_mm.normalize()) if bi.tolerance_mm is not None else None),
        drawing_ref=bi.drawing_ref,
        required_quality=bi.required_quality,
        certificate_required=bi.certificate_required,
        installation_position=bi.installation_position,
        is_optional=bi.is_optional,
        alt_material_grade_ids=[str(x) for x in (bi.alt_material_grade_ids or [])],
        schematic_x_mm=(
            str(bi.schematic_x_mm.normalize()) if bi.schematic_x_mm is not None else None
        ),
        schematic_y_mm=(
            str(bi.schematic_y_mm.normalize()) if bi.schematic_y_mm is not None else None
        ),
        schematic_rot_deg=(
            str(bi.schematic_rot_deg.normalize()) if bi.schematic_rot_deg is not None else None
        ),
        notes=bi.notes,
    )


def _bom_dto(db: Session, rev: BomRevision) -> BomRevisionDTO:
    prod = db.get(Product, rev.product_id)
    assert prod is not None
    items = list(
        db.scalars(
            select(BomItem)
            .where(BomItem.org_id == rev.org_id, BomItem.bom_revision_id == rev.id)
            .order_by(BomItem.line_number.asc())
        ).all()
    )
    return BomRevisionDTO(
        id=rev.id,
        code=rev.code,
        product_id=rev.product_id,
        product_code=prod.code,
        product_name=prod.name,
        revision_number=rev.revision_number,
        revision_label=rev.revision_label,
        status=rev.status,
        notes=rev.notes,
        superseded_by_id=rev.superseded_by_id,
        approved_by_name=_user_name(db, rev.approved_by_user_id),
        approved_at=rev.approved_at.isoformat() if rev.approved_at else None,
        is_demo=rev.is_demo,
        version=rev.version,
        items=[_bom_item_dto(db, i) for i in items],
        created_at=rev.created_at.isoformat(),
        updated_at=rev.updated_at.isoformat(),
    )


def _write_bom_items(
    db: Session,
    *,
    org_id: uuid.UUID,
    bom_rev: BomRevision,
    items: list[BomItemInput],
) -> None:
    for idx, inp in enumerate(items, start=1):
        if inp.material_grade_id is not None:
            g = db.scalar(
                select(MaterialGrade.id).where(
                    MaterialGrade.org_id == org_id, MaterialGrade.id == inp.material_grade_id
                )
            )
            if g is None:
                raise AuthError(
                    404, "GRADE_NOT_FOUND", f"BOM line {idx}: material grade not found."
                )
        if inp.sub_product_id is not None:
            sp = db.scalar(
                select(Product.id).where(
                    Product.org_id == org_id, Product.id == inp.sub_product_id
                )
            )
            if sp is None:
                raise AuthError(
                    404, "PRODUCT_NOT_FOUND", f"BOM line {idx}: subassembly product not found."
                )
            if sp == bom_rev.product_id:
                raise AuthError(
                    409, "BOM_CYCLE", "Circular BOM rejected: product cannot reference itself."
                )
        if inp.alt_material_grade_ids:
            valid_alt_cnt = int(
                db.scalar(
                    select(func.count(MaterialGrade.id)).where(
                        MaterialGrade.org_id == org_id,
                        MaterialGrade.id.in_(inp.alt_material_grade_ids),
                    )
                )
                or 0
            )
            if valid_alt_cnt != len(set(inp.alt_material_grade_ids)):
                raise AuthError(
                    422,
                    "INVALID_ALT_GRADE",
                    "One or more alternative material grades do not belong to this organization.",
                )
        row = BomItem(
            org_id=org_id,
            bom_revision_id=bom_rev.id,
            line_number=idx,
            component_name=inp.component_name.strip(),
            component_ref=inp.component_ref,
            required_qty=inp.required_qty,
            unit=inp.unit.strip(),
            material_grade_id=inp.material_grade_id,
            sub_product_id=inp.sub_product_id,
            shape_type=inp.shape_type,
            required_length_mm=inp.required_length_mm,
            required_width_mm=inp.required_width_mm,
            required_thickness_mm=inp.required_thickness_mm,
            required_diameter_mm=inp.required_diameter_mm,
            required_inner_diameter_mm=inp.required_inner_diameter_mm,
            tolerance_mm=inp.tolerance_mm,
            drawing_ref=inp.drawing_ref,
            required_quality=inp.required_quality,
            certificate_required=inp.certificate_required,
            installation_position=inp.installation_position,
            is_optional=inp.is_optional,
            alt_material_grade_ids=[str(x) for x in inp.alt_material_grade_ids]
            if inp.alt_material_grade_ids
            else None,
            schematic_x_mm=inp.schematic_x_mm,
            schematic_y_mm=inp.schematic_y_mm,
            schematic_rot_deg=inp.schematic_rot_deg,
            notes=inp.notes,
        )
        db.add(row)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise AuthError(409, "BOM_CONSTRAINT_ERROR", str(exc.orig)) from exc
        except Exception as exc:
            if "Circular BOM detected" in str(exc):
                db.rollback()
                raise AuthError(
                    409,
                    "BOM_CYCLE",
                    "Circular BOM detected: subassembly chain references parent product.",
                ) from exc
            raise


def create_bom_revision(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CreateBomRevisionRequest,
    request_id: str | None = None,
) -> BomRevisionDTO:
    prod = db.scalar(
        select(Product).where(Product.org_id == org_id, Product.id == payload.product_id)
    )
    if prod is None:
        raise AuthError(404, "PRODUCT_NOT_FOUND", "Product not found.")
    max_rev = int(
        db.scalar(
            select(func.coalesce(func.max(BomRevision.revision_number), 0)).where(
                BomRevision.org_id == org_id, BomRevision.product_id == prod.id
            )
        )
        or 0
    )
    next_rev = max_rev + 1
    code = allocate_code(db, org_id=org_id, entity_key="bom")
    rev = BomRevision(
        org_id=org_id,
        code=code,
        product_id=prod.id,
        revision_number=next_rev,
        revision_label=(payload.revision_label or f"Rev {next_rev}").strip(),
        status="DRAFT",
        notes=payload.notes,
        created_by_user_id=actor_user_id,
        is_demo=prod.is_demo,
    )
    db.add(rev)
    db.flush()
    _write_bom_items(db, org_id=org_id, bom_rev=rev, items=payload.items)
    record_audit_event(
        db,
        action="BOM_REVISION_CREATED",
        entity_type="bom_revision",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=rev.id,
        request_id=request_id,
        after_state={"code": code, "product_code": prod.code, "revision": next_rev},
    )
    db.commit()
    return _bom_dto(db, rev)


def update_bom_revision(
    db: Session,
    *,
    org_id: uuid.UUID,
    bom_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: UpdateBomRevisionRequest,
    request_id: str | None = None,
) -> BomRevisionDTO:
    rev = db.scalar(
        select(BomRevision)
        .where(BomRevision.org_id == org_id, BomRevision.id == bom_id)
        .with_for_update()
    )
    if rev is None:
        raise AuthError(404, "BOM_NOT_FOUND", "BOM revision not found.")
    if rev.status not in {"DRAFT", "IN_REVIEW"}:
        raise AuthError(
            409,
            "BOM_IMMUTABLE",
            f"Cannot edit BOM revision in status {rev.status}. Create a new revision instead.",
        )
    if rev.version != payload.expected_version:
        raise AuthError(409, "VERSION_CONFLICT", "BOM revision was modified concurrently.")
    if payload.revision_label is not None:
        rev.revision_label = payload.revision_label.strip()
    if payload.notes is not None:
        rev.notes = payload.notes
    if payload.items is not None:
        existing_items = list(
            db.scalars(select(BomItem).where(BomItem.bom_revision_id == rev.id)).all()
        )
        for ei in existing_items:
            db.delete(ei)
        db.flush()
        _write_bom_items(db, org_id=org_id, bom_rev=rev, items=payload.items)
    rev.version += 1
    record_audit_event(
        db,
        action="BOM_REVISION_UPDATED",
        entity_type="bom_revision",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=rev.id,
        request_id=request_id,
        after_state={"code": rev.code},
    )
    db.commit()
    return _bom_dto(db, rev)


def approve_bom_revision(
    db: Session,
    *,
    org_id: uuid.UUID,
    bom_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    request_id: str | None = None,
) -> BomRevisionDTO:
    rev = db.scalar(
        select(BomRevision)
        .where(BomRevision.org_id == org_id, BomRevision.id == bom_id)
        .with_for_update()
    )
    if rev is None:
        raise AuthError(404, "BOM_NOT_FOUND", "BOM revision not found.")
    if rev.status not in {"DRAFT", "IN_REVIEW"}:
        raise AuthError(409, "INVALID_STATE", f"Cannot approve BOM in status {rev.status}.")
    item_cnt = int(
        db.scalar(select(func.count(BomItem.id)).where(BomItem.bom_revision_id == rev.id)) or 0
    )
    if item_cnt == 0:
        raise AuthError(422, "EMPTY_BOM", "Add at least one component line before approving BOM.")

    # Supersede previously APPROVED revision for this product
    prevs = list(
        db.scalars(
            select(BomRevision)
            .where(
                BomRevision.org_id == org_id,
                BomRevision.product_id == rev.product_id,
                BomRevision.status == "APPROVED",
                BomRevision.id != rev.id,
            )
            .with_for_update()
        ).all()
    )
    for pr in prevs:
        pr.status = "SUPERSEDED"
        pr.superseded_by_id = rev.id
        pr.version += 1

    rev.status = "APPROVED"
    rev.approved_by_user_id = actor_user_id
    rev.approved_at = utc_now()
    rev.version += 1
    record_audit_event(
        db,
        action="BOM_REVISION_APPROVED",
        entity_type="bom_revision",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=rev.id,
        request_id=request_id,
        after_state={"code": rev.code, "superseded_count": len(prevs)},
    )
    db.commit()
    return _bom_dto(db, rev)


def clone_bom_revision(
    db: Session,
    *,
    org_id: uuid.UUID,
    bom_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    request_id: str | None = None,
) -> BomRevisionDTO:
    src = db.scalar(
        select(BomRevision).where(BomRevision.org_id == org_id, BomRevision.id == bom_id)
    )
    if src is None:
        raise AuthError(404, "BOM_NOT_FOUND", "Source BOM revision not found.")
    src_items = list(
        db.scalars(
            select(BomItem)
            .where(BomItem.org_id == org_id, BomItem.bom_revision_id == src.id)
            .order_by(BomItem.line_number.asc())
        ).all()
    )
    inputs = [
        BomItemInput(
            component_name=i.component_name,
            component_ref=i.component_ref,
            required_qty=i.required_qty,
            unit=i.unit,
            material_grade_id=i.material_grade_id,
            sub_product_id=i.sub_product_id,
            shape_type=i.shape_type,
            required_length_mm=i.required_length_mm,
            required_width_mm=i.required_width_mm,
            required_thickness_mm=i.required_thickness_mm,
            required_diameter_mm=i.required_diameter_mm,
            required_inner_diameter_mm=i.required_inner_diameter_mm,
            tolerance_mm=i.tolerance_mm,
            drawing_ref=i.drawing_ref,
            required_quality=i.required_quality,  # type: ignore[arg-type]
            certificate_required=i.certificate_required,
            installation_position=i.installation_position,
            is_optional=i.is_optional,
            alt_material_grade_ids=[uuid.UUID(x) for x in (i.alt_material_grade_ids or [])],
            schematic_x_mm=i.schematic_x_mm,
            schematic_y_mm=i.schematic_y_mm,
            schematic_rot_deg=i.schematic_rot_deg,
            notes=i.notes,
        )
        for i in src_items
    ]
    return create_bom_revision(
        db,
        org_id=org_id,
        actor_user_id=actor_user_id,
        payload=CreateBomRevisionRequest(
            product_id=src.product_id,
            notes=f"Cloned from {src.code} ({src.revision_label}).",
            items=inputs,
        ),
        request_id=request_id,
    )


def compare_bom_revisions(
    db: Session, *, org_id: uuid.UUID, bom_a_id: uuid.UUID, bom_b_id: uuid.UUID
) -> BomCompareResponse:
    rev_a = db.scalar(
        select(BomRevision).where(BomRevision.org_id == org_id, BomRevision.id == bom_a_id)
    )
    rev_b = db.scalar(
        select(BomRevision).where(BomRevision.org_id == org_id, BomRevision.id == bom_b_id)
    )
    if rev_a is None or rev_b is None:
        raise AuthError(404, "BOM_NOT_FOUND", "One or both BOM revisions not found.")
    dto_a = _bom_dto(db, rev_a)
    dto_b = _bom_dto(db, rev_b)
    map_a = {(i.component_ref or i.component_name): i for i in dto_a.items}
    map_b = {(i.component_ref or i.component_name): i for i in dto_b.items}
    keys = sorted(set(map_a) | set(map_b))
    lines: list[BomCompareLineDTO] = []
    for k in keys:
        ia = map_a.get(k)
        ib = map_b.get(k)
        if ia and not ib:
            lines.append(
                BomCompareLineDTO(
                    key=k,
                    change_type="REMOVED",
                    component_name=ia.component_name,
                    rev_a_qty=f"{ia.required_qty} {ia.unit}",
                    rev_a_grade=ia.material_grade_name,
                )
            )
        elif ib and not ia:
            lines.append(
                BomCompareLineDTO(
                    key=k,
                    change_type="ADDED",
                    component_name=ib.component_name,
                    rev_b_qty=f"{ib.required_qty} {ib.unit}",
                    rev_b_grade=ib.material_grade_name,
                )
            )
        else:
            assert ia and ib
            diffs: list[str] = []
            if ia.required_qty != ib.required_qty or ia.unit != ib.unit:
                diffs.append(f"qty: {ia.required_qty} {ia.unit} → {ib.required_qty} {ib.unit}")
            if ia.material_grade_id != ib.material_grade_id:
                diffs.append(f"grade: {ia.material_grade_name} → {ib.material_grade_name}")
            if ia.required_thickness_mm != ib.required_thickness_mm:
                diffs.append(
                    f"thickness: {ia.required_thickness_mm} → {ib.required_thickness_mm} mm"
                )
            if ia.required_quality != ib.required_quality:
                diffs.append(f"quality: {ia.required_quality} → {ib.required_quality}")
            lines.append(
                BomCompareLineDTO(
                    key=k,
                    change_type="MODIFIED" if diffs else "UNCHANGED",
                    component_name=ib.component_name,
                    rev_a_qty=f"{ia.required_qty} {ia.unit}",
                    rev_b_qty=f"{ib.required_qty} {ib.unit}",
                    rev_a_grade=ia.material_grade_name,
                    rev_b_grade=ib.material_grade_name,
                    differences=diffs,
                )
            )
    return BomCompareResponse(bom_a_code=rev_a.code, bom_b_code=rev_b.code, lines=lines)


def list_bom_revisions(
    db: Session,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID | None = None,
    sample_filter: str = "all",
) -> list[BomRevisionDTO]:
    stmt = select(BomRevision).where(BomRevision.org_id == org_id)
    if product_id is not None:
        stmt = stmt.where(BomRevision.product_id == product_id)
    if sample_filter == "sample":
        stmt = stmt.where(BomRevision.is_demo.is_(True))
    elif sample_filter == "operational":
        stmt = stmt.where(BomRevision.is_demo.is_(False))
    revs = list(
        db.scalars(
            stmt.order_by(
                desc(BomRevision.created_at), desc(BomRevision.revision_number)
            ).limit(200)
        ).all()
    )
    return [_bom_dto(db, r) for r in revs]


# ---------------------------------------------------------------------------
# 3. Component Compatibility & Availability Check
# ---------------------------------------------------------------------------


def _item_matches_bom_line(
    db: Session,
    *,
    item: MaterialItem,
    batch: MaterialBatch,
    bom_item: BomItem,
    allow_approved_alternative: bool,
    is_demo_context: bool | None,
) -> tuple[bool, str | None, str]:
    """Return (compatible, match_type, rejection_reason). Never auto-substitutes grades."""
    if is_demo_context is not None and item.is_demo != is_demo_context:
        return False, None, "Cannot mix sample/demo components with operational production records."
    if (
        item.is_archived
        or item.available_qty <= ZERO
        or item.status in {"CONSUMED", "SCRAPPED", "INSTALLED"}
    ):
        return False, None, f"Item is not available (status: {item.status})."
    if item.quarantined_qty > ZERO or item.rejected_qty > ZERO:
        return False, None, "Item has quarantined or rejected balance."
    if item.unit != bom_item.unit:
        return False, None, f"Unit mismatch: item is '{item.unit}', BOM requires '{bom_item.unit}'."

    eff_q, block = get_effective_quality(item, batch)
    if bom_item.required_quality == "PASSED" and eff_q != "PASSED":
        return False, None, block or f"Quality status is {eff_q} (BOM requires PASSED)."
    if bom_item.required_quality == "CONDITIONAL" and eff_q not in {"PASSED", "CONDITIONAL"}:
        return False, None, block or f"Quality status is {eff_q}."

    match_type = "EXACT_GRADE"
    if bom_item.material_grade_id is not None:
        if item.material_grade_id == bom_item.material_grade_id:
            match_type = "EXACT_GRADE"
        elif (
            allow_approved_alternative
            and bom_item.alt_material_grade_ids
            and str(item.material_grade_id) in bom_item.alt_material_grade_ids
        ):
            match_type = "APPROVED_ALTERNATIVE"
        else:
            return False, None, "Material grade does not match BOM specification."

    if bom_item.required_thickness_mm is not None and item.thickness_mm is not None:
        tol = bom_item.tolerance_mm or Decimal("0.5")
        if abs(item.thickness_mm - bom_item.required_thickness_mm) > tol:
            return False, None, (
                f"Thickness {item.thickness_mm} mm outside BOM "
                f"{bom_item.required_thickness_mm} ± {tol} mm."
            )

    if bom_item.certificate_required:
        cert_cnt = int(
            db.scalar(
                select(func.count(DocumentLink.id)).where(
                    DocumentLink.org_id == item.org_id,
                    or_(
                        DocumentLink.material_item_id == item.id,
                        DocumentLink.batch_id == item.batch_id,
                    ),
                )
            )
            or 0
        )
        if cert_cnt == 0:
            return False, None, "BOM requires a linked certificate/document, but none found."

    return True, match_type, ""


def check_bom_availability(
    db: Session,
    *,
    org_id: uuid.UUID,
    bom_id: uuid.UUID,
    target_quantity: int = 1,
    include_alternatives: bool = False,
) -> BomAvailabilityResponse:
    rev = db.scalar(
        select(BomRevision).where(BomRevision.org_id == org_id, BomRevision.id == bom_id)
    )
    if rev is None:
        raise AuthError(404, "BOM_NOT_FOUND", "BOM revision not found.")
    prod = db.get(Product, rev.product_id)
    assert prod is not None
    bom_items = list(
        db.scalars(
            select(BomItem)
            .where(BomItem.org_id == org_id, BomItem.bom_revision_id == rev.id)
            .order_by(BomItem.line_number.asc())
        ).all()
    )

    lines: list[BomAvailabilityLineDTO] = []
    shortage_cnt = 0
    for bi in bom_items:
        total_req = (bi.required_qty * Decimal(target_quantity)).normalize()
        grade_name = (
            db.scalar(
                select(MaterialGrade.grade_name).where(MaterialGrade.id == bi.material_grade_id)
            )
            if bi.material_grade_id
            else None
        )
        sub_code = (
            db.scalar(select(Product.code).where(Product.id == bi.sub_product_id))
            if bi.sub_product_id
            else None
        )
        block_reasons: list[str] = []
        candidates: list[BomAvailabilityCandidateDTO] = []
        avail_total = ZERO

        if bi.sub_product_id is not None:
            # Count completed/ready sub-product instances not installed elsewhere
            sub_inst_cnt = int(
                db.scalar(
                    select(func.count(ProductInstance.id)).where(
                        ProductInstance.org_id == org_id,
                        ProductInstance.product_id == bi.sub_product_id,
                        ProductInstance.is_demo.is_(rev.is_demo),
                        ProductInstance.status.in_(["COMPLETED", "READY_FOR_DISPATCH"]),
                    )
                )
                or 0
            )
            avail_total = Decimal(sub_inst_cnt)
            if avail_total < total_req:
                block_reasons.append(
                    f"Only {sub_inst_cnt} completed instance(s) of {sub_code} available."
                )
        else:
            q_items = (
                select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
                .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
                .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
                .where(
                    MaterialItem.org_id == org_id,
                    MaterialItem.is_archived.is_(False),
                    MaterialItem.available_qty > ZERO,
                    MaterialItem.unit == bi.unit,
                    MaterialItem.is_demo.is_(rev.is_demo),
                )
            )
            if bi.material_grade_id is not None:
                allowed_ids = [bi.material_grade_id]
                if include_alternatives and bi.alt_material_grade_ids:
                    allowed_ids.extend(uuid.UUID(x) for x in bi.alt_material_grade_ids)
                q_items = q_items.where(MaterialItem.material_grade_id.in_(allowed_ids))
            rows = db.execute(q_items.order_by(MaterialItem.code.asc()).limit(100)).all()
            for it, b, gname in rows:
                ok, mtype, _ = _item_matches_bom_line(
                    db,
                    item=it,
                    batch=b,
                    bom_item=bi,
                    allow_approved_alternative=include_alternatives,
                    is_demo_context=rev.is_demo,
                )
                if not ok or mtype is None:
                    continue
                cert_cnt = int(
                    db.scalar(
                        select(func.count(DocumentLink.id)).where(
                            DocumentLink.org_id == org_id,
                            or_(
                                DocumentLink.material_item_id == it.id,
                                DocumentLink.batch_id == it.batch_id,
                            ),
                        )
                    )
                    or 0
                )
                avail_total += it.available_qty
                candidates.append(
                    BomAvailabilityCandidateDTO(
                        material_item_id=it.id,
                        code=it.code,
                        description=it.description,
                        grade_name=gname,
                        match_type=mtype,  # type: ignore[arg-type]
                        shape_type=it.shape_type,
                        dimensions_label=_fmt_dims(it),
                        available_qty=str(it.available_qty.normalize()),
                        unit=it.unit,
                        quality_status=get_effective_quality(it, b)[0],
                        batch_code=b.code,
                        heat_number=b.heat_number,
                        certificate_count=cert_cnt,
                        is_demo=it.is_demo,
                    )
                )

        shortage = max(ZERO, total_req - avail_total)
        satisfied = shortage <= ZERO or bi.is_optional
        if not satisfied:
            shortage_cnt += 1
            if not block_reasons:
                block_reasons.append(
                    f"Shortage of {shortage.normalize()} {bi.unit} compatible stock."
                )

        lines.append(
            BomAvailabilityLineDTO(
                bom_item_id=bi.id,
                line_number=bi.line_number,
                component_name=bi.component_name,
                component_ref=bi.component_ref,
                material_grade_name=grade_name,
                required_qty_per_unit=str(bi.required_qty.normalize()),
                total_required_qty=str(total_req),
                unit=bi.unit,
                available_matching_qty=str(avail_total.normalize()),
                shortage_qty=str(shortage.normalize()),
                is_optional=bi.is_optional,
                is_satisfied=satisfied,
                sub_product_code=sub_code,
                block_reasons=block_reasons,
                matching_candidates=candidates[:15],
            )
        )

    return BomAvailabilityResponse(
        bom_revision_id=rev.id,
        bom_code=rev.code,
        product_code=prod.code,
        target_quantity=target_quantity,
        all_required_available=(shortage_cnt == 0),
        shortage_line_count=shortage_cnt,
        lines=lines,
    )


# ---------------------------------------------------------------------------
# 4. Assembly Work Orders, Product Instances & Material-Only Costing
# ---------------------------------------------------------------------------


def _assignment_dto(
    db: Session, a: ProductAssignment, *, can_read_financial: bool
) -> ProductAssignmentDTO:
    item = db.get(MaterialItem, a.material_item_id)
    assert item is not None
    batch = db.get(MaterialBatch, item.batch_id)
    assert batch is not None
    grade = db.get(MaterialGrade, item.material_grade_id)
    assert grade is not None
    bom_comp = (
        db.scalar(select(BomItem.component_name).where(BomItem.id == a.bom_item_id))
        if a.bom_item_id
        else None
    )
    eff_q, _ = get_effective_quality(item, batch)
    return ProductAssignmentDTO(
        id=a.id,
        product_id=a.product_id,
        product_instance_id=a.product_instance_id,
        bom_item_id=a.bom_item_id,
        bom_component_name=bom_comp,
        material_item_id=item.id,
        material_code=item.code,
        material_description=item.description,
        grade_name=grade.grade_name,
        batch_code=batch.code,
        heat_number=batch.heat_number,
        shape_type=item.shape_type,
        dimensions_label=_fmt_dims(item),
        position_label=a.position_label,
        installation_ref=a.installation_ref,
        quantity=str(a.quantity.normalize()),
        unit=a.unit,
        is_serialized=a.is_serialized,
        status=a.status,
        quality_status=eff_q,
        unit_cost_snapshot=(
            str(a.unit_cost_snapshot)
            if (can_read_financial and a.unit_cost_snapshot is not None)
            else None
        ),
        total_cost_snapshot=(
            str(a.total_cost_snapshot)
            if (can_read_financial and a.total_cost_snapshot is not None)
            else None
        ),
        installed_at=a.installed_at.isoformat() if a.installed_at else None,
        removed_at=a.removed_at.isoformat() if a.removed_at else None,
        removal_reason=a.removal_reason,
        quarantine_lot_id=a.quarantine_lot_id,
        is_demo=a.is_demo,
        version=a.version,
    )


def _compute_cost_summary(
    active_assignments: list[ProductAssignment], *, can_read_financial: bool
) -> ProductCostSummaryDTO | None:
    if not can_read_financial:
        return None
    known_sum = ZERO
    known_cnt = 0
    unknown_cnt = 0
    for a in active_assignments:
        if a.total_cost_snapshot is not None:
            known_sum += a.total_cost_snapshot
            known_cnt += 1
        else:
            unknown_cnt += 1
    if len(active_assignments) == 0:
        return ProductCostSummaryDTO(
            cost_status="UNKNOWN",
            known_material_cost_inr=None,
            installed_component_count=0,
            components_with_known_cost=0,
            components_with_unknown_cost=0,
        )
    if unknown_cnt == 0:
        return ProductCostSummaryDTO(
            cost_status="KNOWN",
            known_material_cost_inr=str(known_sum.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            installed_component_count=len(active_assignments),
            components_with_known_cost=known_cnt,
            components_with_unknown_cost=0,
        )
    if known_cnt == 0:
        return ProductCostSummaryDTO(
            cost_status="UNKNOWN",
            known_material_cost_inr=None,
            installed_component_count=len(active_assignments),
            components_with_known_cost=0,
            components_with_unknown_cost=unknown_cnt,
        )
    return ProductCostSummaryDTO(
        cost_status="PARTIAL",
        known_material_cost_inr=str(known_sum.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
        installed_component_count=len(active_assignments),
        components_with_known_cost=known_cnt,
        components_with_unknown_cost=unknown_cnt,
    )


def _instance_dto(
    db: Session,
    inst: ProductInstance,
    *,
    can_read_financial: bool,
    include_assignments: bool = True,
) -> ProductInstanceDTO:
    prod = db.get(Product, inst.product_id)
    assert prod is not None
    bom = db.get(BomRevision, inst.bom_revision_id) if inst.bom_revision_id else None
    wo = (
        db.get(AssemblyWorkOrder, inst.assembly_work_order_id)
        if inst.assembly_work_order_id
        else None
    )
    asgs = list(
        db.scalars(
            select(ProductAssignment)
            .where(
                ProductAssignment.org_id == inst.org_id,
                ProductAssignment.product_instance_id == inst.id,
            )
            .order_by(ProductAssignment.assigned_at.asc())
        ).all()
    )
    active = [a for a in asgs if a.status == "INSTALLED"]

    req_lines: list[BomItem] = []
    missing_names: list[str] = []
    if bom is not None:
        req_lines = list(
            db.scalars(
                select(BomItem).where(
                    BomItem.org_id == inst.org_id,
                    BomItem.bom_revision_id == bom.id,
                    BomItem.is_optional.is_(False),
                )
            ).all()
        )
        installed_by_bom: dict[uuid.UUID, Decimal] = {}
        for a in active:
            if a.bom_item_id:
                installed_by_bom[a.bom_item_id] = (
                    installed_by_bom.get(a.bom_item_id, ZERO) + a.quantity
                )
        for rl in req_lines:
            if installed_by_bom.get(rl.id, ZERO) < rl.required_qty:
                missing_names.append(rl.component_name)

    installed_item_ids = [a.material_item_id for a in active]
    installed_batch_ids: list[uuid.UUID] = []
    held_warnings: list[str] = []
    for a in active:
        it = db.get(MaterialItem, a.material_item_id)
        if it is None:
            continue
        b = db.get(MaterialBatch, it.batch_id)
        if b is not None and b.id not in installed_batch_ids:
            installed_batch_ids.append(b.id)
        if b is not None:
            eff_q, block_reason = get_effective_quality(it, b)
            if eff_q != "PASSED":
                detail = block_reason or f"Effective quality is {eff_q}"
                held_warnings.append(
                    f"{it.code} (batch {b.code}, heat {b.heat_number}): {detail}"
                )
        elif it.quality_disposition != "PASSED":
            held_warnings.append(
                f"{it.code}: quality disposition is {it.quality_disposition}"
            )

    ncr_cond = [NonConformanceReport.product_instance_id == inst.id]
    if installed_item_ids:
        ncr_cond.append(NonConformanceReport.material_item_id.in_(installed_item_ids))
    if installed_batch_ids:
        ncr_cond.append(NonConformanceReport.batch_id.in_(installed_batch_ids))
    blocking_ncrs = int(
        db.scalar(
            select(func.count(NonConformanceReport.id)).where(
                NonConformanceReport.org_id == inst.org_id,
                NonConformanceReport.blocks_production.is_(True),
                NonConformanceReport.status.not_in(["RESOLVED", "CLOSED"]),
                or_(*ncr_cond),
            )
        )
        or 0
    )

    held_cnt = len(held_warnings)
    dispatch_blocked = bool(
        missing_names
        or blocking_ncrs > 0
        or held_cnt > 0
        or inst.quality_disposition != "PASSED"
    )
    dispatch_hold_flagged = bool(
        inst.status == "READY_FOR_DISPATCH" and (held_cnt > 0 or blocking_ncrs > 0)
    )

    return ProductInstanceDTO(
        id=inst.id,
        product_id=inst.product_id,
        product_code=prod.code,
        product_name=prod.name,
        bom_revision_id=inst.bom_revision_id,
        bom_code=bom.code if bom else None,
        bom_revision_label=bom.revision_label if bom else None,
        assembly_work_order_id=inst.assembly_work_order_id,
        assembly_work_order_code=wo.code if wo else None,
        serial_number=inst.serial_number,
        status=inst.status,
        quality_disposition=inst.quality_disposition,
        assembly_date=inst.assembly_date.isoformat() if inst.assembly_date else None,
        completed_at=inst.completed_at.isoformat() if inst.completed_at else None,
        ready_for_dispatch_at=(
            inst.ready_for_dispatch_at.isoformat() if inst.ready_for_dispatch_at else None
        ),
        active_component_count=len(active),
        required_bom_line_count=len(req_lines),
        missing_required_lines=missing_names,
        blocking_ncr_count=blocking_ncrs,
        held_component_count=held_cnt,
        held_component_warnings=held_warnings,
        dispatch_blocked=dispatch_blocked,
        dispatch_hold_flagged=dispatch_hold_flagged,
        is_demo=inst.is_demo,
        version=inst.version,
        cost_summary=_compute_cost_summary(active, can_read_financial=can_read_financial),
        assignments=(
            [_assignment_dto(db, a, can_read_financial=can_read_financial) for a in asgs]
            if include_assignments
            else []
        ),
        created_at=inst.created_at.isoformat(),
        updated_at=inst.updated_at.isoformat(),
    )


def _wo_dto(
    db: Session,
    wo: AssemblyWorkOrder,
    *,
    can_read_financial: bool,
    can_read_customers: bool = True,
) -> AssemblyWorkOrderDTO:
    prod = db.get(Product, wo.product_id)
    assert prod is not None
    bom = db.get(BomRevision, wo.bom_revision_id)
    assert bom is not None
    cust_name = (
        db.scalar(select(Customer.company_name).where(Customer.id == wo.customer_id))
        if (wo.customer_id and can_read_customers)
        else None
    )
    insts = list(
        db.scalars(
            select(ProductInstance)
            .where(
                ProductInstance.org_id == wo.org_id,
                ProductInstance.assembly_work_order_id == wo.id,
            )
            .order_by(ProductInstance.serial_number.asc())
        ).all()
    )
    return AssemblyWorkOrderDTO(
        id=wo.id,
        code=wo.code,
        product_id=wo.product_id,
        product_code=prod.code,
        product_name=prod.name,
        bom_revision_id=wo.bom_revision_id,
        bom_code=bom.code,
        bom_revision_label=bom.revision_label,
        customer_id=wo.customer_id if can_read_customers else None,
        customer_name=cust_name,
        production_ref=wo.production_ref,
        target_quantity=wo.target_quantity,
        completed_quantity=wo.completed_quantity,
        status=wo.status,
        planned_start_date=wo.planned_start_date.isoformat() if wo.planned_start_date else None,
        planned_end_date=wo.planned_end_date.isoformat() if wo.planned_end_date else None,
        approved_by_name=_user_name(db, wo.approved_by_user_id),
        approved_at=wo.approved_at.isoformat() if wo.approved_at else None,
        started_at=wo.started_at.isoformat() if wo.started_at else None,
        completed_at=wo.completed_at.isoformat() if wo.completed_at else None,
        cancelled_reason=wo.cancelled_reason,
        is_demo=wo.is_demo,
        remarks=wo.remarks,
        version=wo.version,
        instances=[
            _instance_dto(db, i, can_read_financial=can_read_financial, include_assignments=True)
            for i in insts
        ],
        created_at=wo.created_at.isoformat(),
        updated_at=wo.updated_at.isoformat(),
    )


def create_assembly_work_order(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CreateAssemblyWorkOrderRequest,
    can_read_financial: bool,
    can_read_customers: bool = True,
    request_id: str | None = None,
) -> AssemblyWorkOrderDTO:
    prod = db.scalar(
        select(Product).where(Product.org_id == org_id, Product.id == payload.product_id)
    )
    if prod is None:
        raise AuthError(404, "PRODUCT_NOT_FOUND", "Product not found.")
    bom = db.scalar(
        select(BomRevision).where(
            BomRevision.org_id == org_id,
            BomRevision.id == payload.bom_revision_id,
            BomRevision.product_id == prod.id,
        )
    )
    if bom is None:
        raise AuthError(404, "BOM_NOT_FOUND", "BOM revision not found for selected product.")
    if prod.is_archived:
        raise AuthError(409, "PRODUCT_ARCHIVED", "Archived products cannot start work orders.")
    if bom.is_demo != prod.is_demo:
        raise AuthError(
            409,
            "SAMPLE_MIX_BLOCKED",
            "Cannot combine a sample BOM revision with an operational product (or vice versa).",
        )
    if bom.status != "APPROVED":
        raise AuthError(
            409,
            "BOM_NOT_APPROVED",
            f"Assembly work orders require an APPROVED BOM revision (current: {bom.status}).",
        )
    eff_cust_id = payload.customer_id or prod.customer_id
    if eff_cust_id is not None and not db.scalar(
        select(Customer.id).where(Customer.org_id == org_id, Customer.id == eff_cust_id)
    ):
        raise AuthError(404, "CUSTOMER_NOT_FOUND", "Customer not found in this organization.")
    org = db.get(Organization, org_id)
    today = factory_today(org.timezone if org else None)
    code = allocate_code(db, org_id=org_id, entity_key="assembly_wo")
    wo = AssemblyWorkOrder(
        org_id=org_id,
        code=code,
        product_id=prod.id,
        bom_revision_id=bom.id,
        customer_id=eff_cust_id,
        production_ref=payload.production_ref,
        target_quantity=payload.target_quantity,
        completed_quantity=0,
        status="PLANNED",
        planned_start_date=payload.planned_start_date or today,
        planned_end_date=payload.planned_end_date,
        created_by_user_id=actor_user_id,
        is_demo=prod.is_demo,
        remarks=payload.remarks,
    )
    db.add(wo)
    db.flush()

    # Pre-create serialized ProductInstance placeholders (planning never consumes inventory!)
    for _ in range(payload.target_quantity):
        sn = allocate_code(db, org_id=org_id, entity_key="product_instance")
        db.add(
            ProductInstance(
                org_id=org_id,
                product_id=prod.id,
                bom_revision_id=bom.id,
                assembly_work_order_id=wo.id,
                serial_number=sn,
                status="PLANNED",
                quality_disposition="PENDING",
                assembly_date=wo.planned_start_date,
                is_demo=prod.is_demo,
            )
        )
    record_audit_event(
        db,
        action="ASSEMBLY_WO_CREATED",
        entity_type="assembly_work_order",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=wo.id,
        request_id=request_id,
        after_state={"code": code, "bom": bom.code, "target_quantity": payload.target_quantity},
    )
    db.commit()
    return _wo_dto(
        db,
        wo,
        can_read_financial=can_read_financial,
        can_read_customers=can_read_customers,
    )


def approve_assembly_work_order(
    db: Session,
    *,
    org_id: uuid.UUID,
    wo_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    can_read_financial: bool,
    can_read_customers: bool = True,
    request_id: str | None = None,
) -> AssemblyWorkOrderDTO:
    wo = db.scalar(
        select(AssemblyWorkOrder)
        .where(AssemblyWorkOrder.org_id == org_id, AssemblyWorkOrder.id == wo_id)
        .with_for_update()
    )
    if wo is None:
        raise AuthError(404, "WO_NOT_FOUND", "Assembly work order not found.")
    if wo.status not in {"DRAFT", "PLANNED"}:
        raise AuthError(409, "INVALID_STATE", f"Cannot approve work order in status {wo.status}.")
    wo.status = "APPROVED"
    wo.approved_by_user_id = actor_user_id
    wo.approved_at = utc_now()
    wo.version += 1
    record_audit_event(
        db,
        action="ASSEMBLY_WO_APPROVED",
        entity_type="assembly_work_order",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=wo.id,
        request_id=request_id,
        after_state={"code": wo.code, "status": "APPROVED"},
    )
    db.commit()
    return _wo_dto(
        db,
        wo,
        can_read_financial=can_read_financial,
        can_read_customers=can_read_customers,
    )


def cancel_assembly_work_order(
    db: Session,
    *,
    org_id: uuid.UUID,
    wo_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CancelAssemblyWoRequest,
    can_read_financial: bool,
    can_read_customers: bool = True,
    request_id: str | None = None,
) -> AssemblyWorkOrderDTO:
    wo = db.scalar(
        select(AssemblyWorkOrder)
        .where(AssemblyWorkOrder.org_id == org_id, AssemblyWorkOrder.id == wo_id)
        .with_for_update()
    )
    if wo is None:
        raise AuthError(404, "WO_NOT_FOUND", "Assembly work order not found.")
    if wo.status == "COMPLETED":
        raise AuthError(
            409, "ALREADY_COMPLETED", "Completed assembly work orders cannot be cancelled."
        )
    if wo.version != payload.expected_version:
        raise AuthError(409, "VERSION_CONFLICT", "Work order was modified concurrently.")
    active_installed = int(
        db.scalar(
            select(func.count(ProductAssignment.id)).where(
                ProductAssignment.org_id == org_id,
                ProductAssignment.assembly_work_order_id == wo.id,
                ProductAssignment.status.in_(["ASSIGNED", "ISSUED", "INSTALLED"]),
            )
        )
        or 0
    )
    if active_installed > 0:
        raise AuthError(
            409,
            "HAS_INSTALLED_COMPONENTS",
            "Remove installed components to quarantine before cancelling this work order.",
        )
    wo.status = "CANCELLED"
    wo.cancelled_reason = payload.reason.strip()
    wo.version += 1
    insts = list(
        db.scalars(
            select(ProductInstance).where(
                ProductInstance.org_id == org_id, ProductInstance.assembly_work_order_id == wo.id
            )
        ).all()
    )
    for i in insts:
        i.status = "CANCELLED"
        i.version += 1
    record_audit_event(
        db,
        action="ASSEMBLY_WO_CANCELLED",
        entity_type="assembly_work_order",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=wo.id,
        request_id=request_id,
        after_state={"code": wo.code, "reason": wo.cancelled_reason},
    )
    db.commit()
    return _wo_dto(
        db,
        wo,
        can_read_financial=can_read_financial,
        can_read_customers=can_read_customers,
    )


# ---------------------------------------------------------------------------
# 5. Atomic Component Installation, Removal & Replacement
# ---------------------------------------------------------------------------


def _proportional_cost_for_qty(
    item: MaterialItem, qty: Decimal
) -> tuple[Decimal | None, Decimal | None]:
    """Return (unit_cost_snapshot, total_cost_snapshot) preserving None when cost is unknown."""
    if item.total_cost is None:
        return None, None
    if item.original_qty <= ZERO:
        return None, None
    if qty == item.original_qty:
        unit_c = (item.total_cost / item.original_qty).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        return unit_c, item.total_cost.quantize(TWO_DP, rounding=ROUND_HALF_UP)
    total_c = (item.total_cost * qty / item.original_qty).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    unit_c = (item.total_cost / item.original_qty).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    return unit_c, total_c


def _install_component_in_tx(
    db: Session,
    *,
    org_id: uuid.UUID,
    inst: ProductInstance,
    item: MaterialItem,
    batch: MaterialBatch,
    bom_item: BomItem | None,
    position_label: str,
    installation_ref: str | None,
    qty: Decimal,
    allow_approved_alternative: bool,
    actor_user_id: uuid.UUID,
    idempotency_key: str,
    remarks: str | None,
    tx_group: uuid.UUID,
) -> ProductAssignment:
    if item.is_demo != inst.is_demo:
        raise AuthError(
            409,
            "SAMPLE_MIX_FORBIDDEN",
            "Cannot install a sample/demo component into an operational product (or vice versa).",
        )
    if item.tracking_mode == "SERIALIZED" and qty != Decimal("1"):
        raise AuthError(
            422, "SERIALIZED_QTY", "Serialized component installation quantity must be 1."
        )
    if item.available_qty < qty:
        raise AuthError(
            409,
            "INSUFFICIENT_STOCK",
            f"Available quantity ({item.available_qty.normalize()} {item.unit}) is less than "
            f"requested {qty.normalize()} {item.unit}.",
        )
    if item.is_archived:
        raise AuthError(409, "MATERIAL_ARCHIVED", "Archived material cannot be installed.")
    if bom_item is not None:
        ok, _, reason = _item_matches_bom_line(
            db,
            item=item,
            batch=batch,
            bom_item=bom_item,
            allow_approved_alternative=allow_approved_alternative,
            is_demo_context=inst.is_demo,
        )
        if not ok:
            raise AuthError(409, "COMPONENT_INCOMPATIBLE", reason)
    else:
        eff_q, block = get_effective_quality(item, batch)
        if eff_q != "PASSED":
            raise AuthError(
                409,
                "QUALITY_BLOCKED",
                block or f"Only PASSED material can be installed (current: {eff_q}).",
            )
    open_ncr = db.scalar(
        select(NonConformanceReport.code)
        .where(
            NonConformanceReport.org_id == org_id,
            NonConformanceReport.blocks_production.is_(True),
            NonConformanceReport.status.not_in(["RESOLVED", "CLOSED"]),
            or_(
                NonConformanceReport.material_item_id == item.id,
                NonConformanceReport.batch_id == batch.id,
            ),
        )
        .limit(1)
    )
    if open_ncr is not None:
        raise AuthError(
            409,
            "QUALITY_BLOCKED",
            f"Material or source batch is blocked by open NCR {open_ncr}.",
        )

    # Consume from AVAILABLE -> INSTALLED atomically (exact balance conservation!)
    item.available_qty = item.available_qty - qty
    item.installed_qty = item.installed_qty + qty
    if item.tracking_mode == "SERIALIZED":
        item.status = "INSTALLED"
    elif item.available_qty == ZERO and item.reserved_qty == ZERO and item.issued_qty == ZERO:
        item.status = "INSTALLED"
    item.version += 1

    # Reduce source location balance(s) so warehouse tree never shows installed stock as on-hand
    rem_to_deduct = qty
    loc_bals = list(
        db.scalars(
            select(MaterialLocationBalance)
            .where(
                MaterialLocationBalance.org_id == org_id,
                MaterialLocationBalance.material_item_id == item.id,
                MaterialLocationBalance.available_qty > ZERO,
            )
            .order_by(MaterialLocationBalance.available_qty.desc())
            .with_for_update()
        ).all()
    )
    for lb in loc_bals:
        if rem_to_deduct <= ZERO:
            break
        take = min(lb.available_qty, rem_to_deduct)
        lb.available_qty = lb.available_qty - take
        lb.version += 1
        rem_to_deduct -= take
    if rem_to_deduct > ZERO:
        raise AuthError(
            409,
            "LOCATION_BALANCE_DRIFT",
            "Warehouse location balances do not have sufficient available stock for installation.",
        )

    unit_snap, total_snap = _proportional_cost_for_qty(item, qty)
    now = utc_now()
    asg = ProductAssignment(
        org_id=org_id,
        product_id=inst.product_id,
        product_instance_id=inst.id,
        bom_item_id=bom_item.id if bom_item else None,
        assembly_work_order_id=inst.assembly_work_order_id,
        material_item_id=item.id,
        position_label=position_label.strip(),
        installation_ref=installation_ref,
        quantity=qty,
        unit=item.unit,
        is_serialized=(item.tracking_mode == "SERIALIZED"),
        unit_cost_snapshot=unit_snap,
        total_cost_snapshot=total_snap,
        status="INSTALLED",
        assigned_by_user_id=actor_user_id,
        installed_by_user_id=actor_user_id,
        idempotency_key=idempotency_key,
        is_demo=inst.is_demo,
        assigned_at=now,
        installed_at=now,
        remarks=remarks,
    )
    db.add(asg)
    try:
        db.flush()
    except IntegrityError as exc:
        raise AuthError(
            409,
            "ALREADY_INSTALLED",
            "This serialized component is already actively installed in another product.",
        ) from exc

    db.add(
        AssignmentHistory(
            org_id=org_id,
            assignment_id=asg.id,
            from_status=None,
            to_status="INSTALLED",
            actor_user_id=actor_user_id,
            notes=f"Installed at '{position_label.strip()}' on {inst.serial_number}.",
        )
    )
    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=tx_group,
            material_item_id=item.id,
            source_bucket="AVAILABLE",
            destination_bucket="INSTALLED",
            quantity=qty,
            unit=item.unit,
            reason="INSTALL",
            operation_type="product_instance",
            operation_id=inst.id,
            notes=f"Installed in {inst.serial_number} ({position_label.strip()})",
            actor_user_id=actor_user_id,
            idempotency_key=f"{idempotency_key}:led",
        )
    )
    if inst.status == "PLANNED":
        inst.status = "ASSEMBLY"
    if inst.assembly_work_order_id is not None:
        wo = db.get(AssemblyWorkOrder, inst.assembly_work_order_id)
        if wo and wo.status in {"APPROVED", "PLANNED"}:
            wo.status = "IN_PROGRESS"
            wo.started_at = wo.started_at or now
            wo.version += 1
    inst.version += 1
    return asg


def install_component(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: InstallComponentRequest,
    can_read_financial: bool,
    request_id: str | None = None,
) -> ProductInstanceDTO:
    # Idempotency replay BEFORE locking / version checks
    prev = db.scalar(
        select(ProductAssignment).where(
            ProductAssignment.org_id == org_id,
            ProductAssignment.idempotency_key == payload.idempotency_key,
        )
    )
    if prev is not None:
        if prev.product_instance_id != instance_id:
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Idempotency key was already used for a different product instance.",
            )
        inst_existing = db.get(ProductInstance, prev.product_instance_id)
        if inst_existing is None:
            raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
        return _instance_dto(db, inst_existing, can_read_financial=can_read_financial)

    inst = db.scalar(
        select(ProductInstance)
        .where(ProductInstance.org_id == org_id, ProductInstance.id == instance_id)
        .with_for_update()
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    if inst.status in {"DISPATCHED", "CANCELLED"}:
        raise AuthError(
            409,
            "INVALID_STATE",
            f"Cannot install components into a {inst.status} product instance.",
        )
    if inst.version != payload.expected_instance_version:
        raise AuthError(409, "VERSION_CONFLICT", "Product instance was modified concurrently.")

    # Canonical lock order: Batch -> Item
    peek_batch_id = db.scalar(
        select(MaterialItem.batch_id).where(
            MaterialItem.org_id == org_id, MaterialItem.id == payload.material_item_id
        )
    )
    if peek_batch_id is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == peek_batch_id)
        .with_for_update()
    )
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == payload.material_item_id)
        .with_for_update()
    )
    if batch is None or item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    if item.version != payload.expected_item_version:
        raise AuthError(409, "VERSION_CONFLICT", "Material item was modified concurrently.")

    bom_item = (
        db.scalar(
            select(BomItem).where(
                BomItem.org_id == org_id,
                BomItem.id == payload.bom_item_id,
                BomItem.bom_revision_id == inst.bom_revision_id,
            )
        )
        if payload.bom_item_id
        else None
    )
    if payload.bom_item_id is not None and bom_item is None:
        raise AuthError(
            404, "BOM_ITEM_NOT_FOUND", "BOM item does not belong to this instance's BOM."
        )

    _install_component_in_tx(
        db,
        org_id=org_id,
        inst=inst,
        item=item,
        batch=batch,
        bom_item=bom_item,
        position_label=payload.position_label,
        installation_ref=payload.installation_ref,
        qty=payload.quantity,
        allow_approved_alternative=payload.allow_approved_alternative,
        actor_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        remarks=payload.remarks,
        tx_group=uuid.uuid4(),
    )
    record_audit_event(
        db,
        action="COMPONENT_INSTALLED",
        entity_type="product_instance",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=inst.id,
        request_id=request_id,
        after_state={
            "serial_number": inst.serial_number,
            "material_code": item.code,
            "position": payload.position_label,
            "quantity": str(payload.quantity),
        },
    )
    db.commit()
    return _instance_dto(db, inst, can_read_financial=can_read_financial)


def _find_quarantine_location(
    db: Session, org_id: uuid.UUID, preferred_loc_id: uuid.UUID | None
) -> tuple[uuid.UUID | None, uuid.UUID | None]:
    if preferred_loc_id is not None:
        loc = db.scalar(
            select(StorageLocation).where(
                StorageLocation.org_id == org_id,
                StorageLocation.id == preferred_loc_id,
                StorageLocation.is_active.is_(True),
            )
        )
        if loc is None:
            raise AuthError(400, "INVALID_LOCATION", "Quarantine location not found or inactive.")
        return loc.warehouse_id, loc.id
    q_loc = db.scalar(
        select(StorageLocation)
        .where(
            StorageLocation.org_id == org_id,
            StorageLocation.is_active.is_(True),
            or_(
                StorageLocation.location_type == "QUARANTINE",
                StorageLocation.code.ilike("%QRN%"),
                StorageLocation.name.ilike("%Quarantine%"),
            ),
        )
        .limit(1)
    )
    if q_loc is not None:
        return q_loc.warehouse_id, q_loc.id
    any_loc = db.scalar(
        select(StorageLocation)
        .where(StorageLocation.org_id == org_id, StorageLocation.is_active.is_(True))
        .limit(1)
    )
    return (any_loc.warehouse_id, any_loc.id) if any_loc else (None, None)


def _remove_component_to_quarantine(
    db: Session,
    *,
    org_id: uuid.UUID,
    inst: ProductInstance,
    asg: ProductAssignment,
    reason: str,
    quarantine_location_id: uuid.UUID | None,
    replaced_by_item_id: uuid.UUID | None,
    actor_user_id: uuid.UUID,
    idempotency_key: str,
    tx_group: uuid.UUID,
) -> str:
    item_batch_id = db.scalar(
        select(MaterialItem.batch_id).where(
            MaterialItem.org_id == org_id, MaterialItem.id == asg.material_item_id
        )
    )
    if item_batch_id is not None:
        db.scalar(
            select(MaterialBatch.id)
            .where(MaterialBatch.org_id == org_id, MaterialBatch.id == item_batch_id)
            .with_for_update()
        )
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == asg.material_item_id)
        .with_for_update()
    )
    assert item is not None
    q_wh_id, q_loc_id = _find_quarantine_location(db, org_id, quarantine_location_id)
    if q_wh_id is None or q_loc_id is None:
        raise AuthError(
            409,
            "QUARANTINE_LOCATION_REQUIRED",
            "An active storage location is required to quarantine removed components.",
        )
    now = utc_now()

    # Move INSTALLED -> QUARANTINED (NEVER silently back to AVAILABLE!)
    item.installed_qty = item.installed_qty - asg.quantity
    item.quarantined_qty = item.quarantined_qty + asg.quantity
    if item.tracking_mode == "SERIALIZED":
        item.status = "QUARANTINED"
        item.quality_disposition = "ON_HOLD"
        item.warehouse_id = q_wh_id
        item.storage_location_id = q_loc_id
    lb = db.scalar(
        select(MaterialLocationBalance)
        .where(
            MaterialLocationBalance.org_id == org_id,
            MaterialLocationBalance.material_item_id == item.id,
            MaterialLocationBalance.warehouse_id == q_wh_id,
            MaterialLocationBalance.storage_location_id == q_loc_id,
        )
        .with_for_update()
    )
    if lb is None:
        lb = MaterialLocationBalance(
            org_id=org_id,
            material_item_id=item.id,
            warehouse_id=q_wh_id,
            storage_location_id=q_loc_id,
            available_qty=ZERO,
            quarantined_qty=asg.quantity,
            unit=item.unit,
        )
        db.add(lb)
    else:
        lb.quarantined_qty = lb.quarantined_qty + asg.quantity
        lb.version += 1
    item.version += 1

    alloc_cost: Decimal | None = None
    if item.total_cost is not None:
        if item.tracking_mode == "SERIALIZED" or asg.quantity == item.original_qty:
            alloc_cost = item.total_cost
        elif item.original_qty > ZERO:
            alloc_cost = (item.total_cost * asg.quantity / item.original_qty).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
    qrn_code = allocate_code(db, org_id=org_id, entity_key="quarantine")
    ql = QuarantineLot(
        org_id=org_id,
        code=qrn_code,
        material_item_id=item.id,
        source_assignment_id=asg.id,
        warehouse_id=q_wh_id,
        storage_location_id=q_loc_id,
        original_qty=asg.quantity,
        remaining_qty=asg.quantity,
        approved_qty=ZERO,
        rejected_qty=ZERO,
        unit=item.unit,
        allocated_cost_inr=alloc_cost,
        reason=f"Removed from {inst.serial_number} ({asg.position_label}): {reason}",
        condition="REMOVED_FROM_ASSEMBLY",
        status="OPEN",
    )
    db.add(ql)
    db.flush()

    org = db.get(Organization, org_id)
    ins_date = factory_today(org.timezone if org else None)
    ins_code = allocate_code(db, org_id=org_id, entity_key="inspection")
    ins = Inspection(
        org_id=org_id,
        code=ins_code,
        material_item_id=item.id,
        quarantine_lot_id=ql.id,
        inspector_user_id=actor_user_id,
        inspector_name=_user_name(db, actor_user_id),
        inspection_date=ins_date,
        inspection_type="RETURN_INSPECTION",
        result="PENDING",
        evaluation_status="PENDING",
        remarks=f"Removed from {inst.serial_number} ({asg.position_label}): {reason}",
    )
    db.add(ins)
    db.flush()

    asg.status = "REMOVED"
    asg.removed_at = now
    asg.removed_by_user_id = actor_user_id
    asg.removal_reason = reason
    asg.quarantine_lot_id = ql.id
    asg.version += 1

    db.add(
        AssignmentHistory(
            org_id=org_id,
            assignment_id=asg.id,
            from_status="INSTALLED",
            to_status="REMOVED",
            replaced_by_item_id=replaced_by_item_id,
            actor_user_id=actor_user_id,
            notes=f"{reason} (Quarantined {qrn_code}; reinspection {ins_code} queued)",
        )
    )
    rm_hash = _tx_hash(
        "remove_component",
        {
            "instance_id": str(inst.id),
            "assignment_id": str(asg.id),
            "reason": reason,
            "quarantine_location_id": (
                str(quarantine_location_id) if quarantine_location_id else None
            ),
            "replaced_by_item_id": str(replaced_by_item_id) if replaced_by_item_id else None,
        },
    )
    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=tx_group,
            material_item_id=item.id,
            source_bucket="INSTALLED",
            destination_bucket="QUARANTINED",
            quantity=asg.quantity,
            unit=item.unit,
            reason="REMOVE",
            operation_type="product_instance",
            operation_id=inst.id,
            notes=f"Removed from {inst.serial_number} → quarantined {qrn_code} ({ins_code})",
            actor_user_id=actor_user_id,
            idempotency_key=f"{idempotency_key}:rm",
            request_hash=rm_hash,
        )
    )

    # Re-open inspection if unit had already been completed / approved for dispatch
    if inst.status in {"COMPLETED", "READY_FOR_DISPATCH"}:
        inst.status = "INSPECTION"
        inst.quality_disposition = "PENDING"
        inst.ready_for_dispatch_at = None
    inst.version += 1
    return ins_code


def remove_component(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID,
    assignment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: RemoveComponentRequest,
    can_read_financial: bool,
    request_id: str | None = None,
) -> ProductInstanceDTO:
    req_hash = _tx_hash(
        "remove_component",
        {
            "instance_id": str(instance_id),
            "assignment_id": str(assignment_id),
            "reason": payload.reason.strip(),
            "quarantine_location_id": (
                str(payload.quarantine_location_id) if payload.quarantine_location_id else None
            ),
            "replaced_by_item_id": None,
        },
    )
    prior_rm = db.scalar(
        select(StockLedgerEntry).where(
            StockLedgerEntry.org_id == org_id,
            StockLedgerEntry.idempotency_key == f"{payload.idempotency_key}:rm",
        )
    )
    if prior_rm is not None:
        if prior_rm.operation_id != instance_id:
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Idempotency key was already used for a different product instance.",
            )
        _assert_same_request_hash(prior_rm.request_hash, req_hash, "component removal")
        inst_existing = db.get(ProductInstance, instance_id)
        if inst_existing is None:
            raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
        return _instance_dto(db, inst_existing, can_read_financial=can_read_financial)

    inst = db.scalar(
        select(ProductInstance)
        .where(ProductInstance.org_id == org_id, ProductInstance.id == instance_id)
        .with_for_update()
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    if inst.status in {"DISPATCHED", "CANCELLED"}:
        raise AuthError(
            409,
            "INVALID_STATE",
            f"Cannot remove components from a {inst.status} product instance.",
        )
    if inst.version != payload.expected_instance_version:
        raise AuthError(409, "VERSION_CONFLICT", "Product instance was modified concurrently.")
    asg = db.scalar(
        select(ProductAssignment)
        .where(
            ProductAssignment.org_id == org_id,
            ProductAssignment.id == assignment_id,
            ProductAssignment.product_instance_id == inst.id,
        )
        .with_for_update()
    )
    if asg is None:
        raise AuthError(404, "ASSIGNMENT_NOT_FOUND", "Component assignment not found.")
    if asg.status != "INSTALLED":
        raise AuthError(409, "NOT_INSTALLED", f"Component is already in status {asg.status}.")
    if asg.version != payload.expected_assignment_version:
        raise AuthError(409, "VERSION_CONFLICT", "Assignment was modified concurrently.")

    reins_code = _remove_component_to_quarantine(
        db,
        org_id=org_id,
        inst=inst,
        asg=asg,
        reason=payload.reason.strip(),
        quarantine_location_id=payload.quarantine_location_id,
        replaced_by_item_id=None,
        actor_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        tx_group=uuid.uuid4(),
    )
    record_audit_event(
        db,
        action="COMPONENT_REMOVED",
        entity_type="product_instance",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=inst.id,
        request_id=request_id,
        after_state={
            "serial_number": inst.serial_number,
            "reinspection_code": reins_code,
            "reason": payload.reason.strip(),
        },
    )
    db.commit()
    return _instance_dto(db, inst, can_read_financial=can_read_financial)


def replace_component(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID,
    assignment_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: ReplaceComponentRequest,
    can_read_financial: bool,
    request_id: str | None = None,
) -> ProductInstanceDTO:
    prev = db.scalar(
        select(ProductAssignment).where(
            ProductAssignment.org_id == org_id,
            ProductAssignment.idempotency_key == payload.idempotency_key,
        )
    )
    if prev is not None:
        if prev.product_instance_id != instance_id:
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Idempotency key was already used for a different product instance.",
            )
        inst_existing = db.get(ProductInstance, prev.product_instance_id)
        if inst_existing is None:
            raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
        return _instance_dto(db, inst_existing, can_read_financial=can_read_financial)

    inst = db.scalar(
        select(ProductInstance)
        .where(ProductInstance.org_id == org_id, ProductInstance.id == instance_id)
        .with_for_update()
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    if inst.status in {"DISPATCHED", "CANCELLED"}:
        raise AuthError(
            409,
            "INVALID_STATE",
            f"Cannot replace components on a {inst.status} product instance.",
        )
    if inst.version != payload.expected_instance_version:
        raise AuthError(409, "VERSION_CONFLICT", "Product instance was modified concurrently.")
    asg = db.scalar(
        select(ProductAssignment)
        .where(
            ProductAssignment.org_id == org_id,
            ProductAssignment.id == assignment_id,
            ProductAssignment.product_instance_id == inst.id,
        )
        .with_for_update()
    )
    if asg is None:
        raise AuthError(404, "ASSIGNMENT_NOT_FOUND", "Component assignment not found.")
    if asg.status != "INSTALLED":
        raise AuthError(409, "NOT_INSTALLED", "Only INSTALLED components can be replaced.")
    if asg.version != payload.expected_assignment_version:
        raise AuthError(409, "VERSION_CONFLICT", "Assignment was modified concurrently.")
    if payload.new_material_item_id == asg.material_item_id:
        raise AuthError(422, "SAME_COMPONENT", "Replacement component must be a different item.")

    peek_new_batch_id = db.scalar(
        select(MaterialItem.batch_id).where(
            MaterialItem.org_id == org_id, MaterialItem.id == payload.new_material_item_id
        )
    )
    if peek_new_batch_id is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Replacement material item not found.")
    new_batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == peek_new_batch_id)
        .with_for_update()
    )
    new_item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == payload.new_material_item_id)
        .with_for_update()
    )
    if new_batch is None or new_item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Replacement material item not found.")
    if new_item.version != payload.expected_new_item_version:
        raise AuthError(
            409, "VERSION_CONFLICT", "Replacement material was modified concurrently."
        )
    bom_item = db.get(BomItem, asg.bom_item_id) if asg.bom_item_id else None

    tx_group = uuid.uuid4()
    reins_code = _remove_component_to_quarantine(
        db,
        org_id=org_id,
        inst=inst,
        asg=asg,
        reason=payload.reason.strip(),
        quarantine_location_id=payload.quarantine_location_id,
        replaced_by_item_id=new_item.id,
        actor_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        tx_group=tx_group,
    )
    _install_component_in_tx(
        db,
        org_id=org_id,
        inst=inst,
        item=new_item,
        batch=new_batch,
        bom_item=bom_item,
        position_label=asg.position_label,
        installation_ref=asg.installation_ref,
        qty=payload.new_quantity,
        allow_approved_alternative=payload.allow_approved_alternative,
        actor_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        remarks=f"Replaced component at {asg.position_label}: {payload.reason.strip()}",
        tx_group=tx_group,
    )
    record_audit_event(
        db,
        action="COMPONENT_REPLACED",
        entity_type="product_instance",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=inst.id,
        request_id=request_id,
        after_state={
            "serial_number": inst.serial_number,
            "reinspection_code": reins_code,
            "new_material_code": new_item.code,
            "position": asg.position_label,
        },
    )
    db.commit()
    return _instance_dto(db, inst, can_read_financial=can_read_financial)


# ---------------------------------------------------------------------------
# 6. Product Inspection & Ready-for-Dispatch Gate
# ---------------------------------------------------------------------------


def inspect_product_instance(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: InspectProductInstanceRequest,
    can_read_financial: bool,
    request_id: str | None = None,
) -> ProductInstanceDTO:
    inst = db.scalar(
        select(ProductInstance)
        .where(ProductInstance.org_id == org_id, ProductInstance.id == instance_id)
        .with_for_update()
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    if inst.status in {"DISPATCHED", "CANCELLED"}:
        raise AuthError(
            409,
            "INVALID_STATE",
            f"Cannot inspect a {inst.status} product instance.",
        )
    org = db.get(Organization, org_id)
    ins_date = payload.inspection_date or factory_today(org.timezone if org else None)
    ins_code = allocate_code(db, org_id=org_id, entity_key="inspection")
    actor_name = _user_name(db, actor_user_id)
    ins = Inspection(
        org_id=org_id,
        code=ins_code,
        product_instance_id=inst.id,
        inspector_user_id=actor_user_id,
        inspector_name=actor_name,
        inspection_date=ins_date,
        inspection_type=payload.inspection_type,
        result=payload.decision,
        evaluation_status=payload.decision,
        measurements=payload.measurements,
        remarks=payload.remarks,
    )
    db.add(ins)
    if payload.decision == "PASS":
        if inst.bom_revision_id is not None:
            req_lines = list(
                db.scalars(
                    select(BomItem).where(
                        BomItem.org_id == org_id,
                        BomItem.bom_revision_id == inst.bom_revision_id,
                        BomItem.is_optional.is_(False),
                    )
                ).all()
            )
            if req_lines:
                inst_asgs = list(
                    db.scalars(
                        select(ProductAssignment).where(
                            ProductAssignment.org_id == org_id,
                            ProductAssignment.product_instance_id == inst.id,
                            ProductAssignment.status == "INSTALLED",
                        )
                    ).all()
                )
                qty_by_bom: dict[uuid.UUID, Decimal] = {}
                for a in inst_asgs:
                    if a.bom_item_id is not None:
                        qty_by_bom[a.bom_item_id] = (
                            qty_by_bom.get(a.bom_item_id, ZERO) + a.quantity
                        )
                missing = [
                    line.component_name
                    for line in req_lines
                    if qty_by_bom.get(line.id, ZERO) < line.required_qty
                ]
                if missing:
                    raise AuthError(
                        409,
                        "INCOMPLETE_ASSEMBLY",
                        "Cannot pass inspection with missing required BOM components: "
                        + ", ".join(missing),
                    )
        inst.quality_disposition = "PASSED"
        if inst.status in {"ASSEMBLY", "INSPECTION", "PLANNED"}:
            inst.status = "COMPLETED"
            inst.completed_at = utc_now()
            inst.completed_by_user_id = actor_user_id
    elif payload.decision == "CONDITIONAL":
        inst.quality_disposition = "CONDITIONAL"
        inst.status = "INSPECTION"
    else:
        inst.quality_disposition = "FAILED"
        inst.status = "ON_HOLD"
        inst.ready_for_dispatch_at = None
    inst.version += 1

    # Roll up AssemblyWorkOrder completed_quantity if linked
    if inst.assembly_work_order_id is not None:
        wo = db.scalar(
            select(AssemblyWorkOrder)
            .where(
                AssemblyWorkOrder.org_id == org_id,
                AssemblyWorkOrder.id == inst.assembly_work_order_id,
            )
            .with_for_update()
        )
        if wo is not None and wo.status != "CANCELLED":
            done_cnt = int(
                db.scalar(
                    select(func.count(ProductInstance.id)).where(
                        ProductInstance.org_id == org_id,
                        ProductInstance.assembly_work_order_id == wo.id,
                        ProductInstance.status.in_(
                            ["COMPLETED", "READY_FOR_DISPATCH", "DISPATCHED"]
                        ),
                    )
                )
                or 0
            )
            wo.completed_quantity = min(wo.target_quantity, done_cnt)
            if wo.completed_quantity == wo.target_quantity:
                wo.status = "COMPLETED"
                wo.completed_at = utc_now()
            wo.version += 1

    record_audit_event(
        db,
        action="PRODUCT_INSTANCE_INSPECTED",
        entity_type="product_instance",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=inst.id,
        request_id=request_id,
        after_state={
            "serial_number": inst.serial_number,
            "inspection_code": ins_code,
            "decision": payload.decision,
        },
    )
    db.commit()
    return _instance_dto(db, inst, can_read_financial=can_read_financial)


def mark_ready_for_dispatch(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    can_read_financial: bool,
    request_id: str | None = None,
) -> ProductInstanceDTO:
    inst = db.scalar(
        select(ProductInstance)
        .where(ProductInstance.org_id == org_id, ProductInstance.id == instance_id)
        .with_for_update()
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    if inst.status in {"DISPATCHED", "CANCELLED"}:
        raise AuthError(
            409,
            "INVALID_STATE",
            f"Cannot mark a {inst.status} product instance ready for dispatch.",
        )
    dto = _instance_dto(db, inst, can_read_financial=can_read_financial)
    if dto.missing_required_lines:
        raise AuthError(
            409,
            "MISSING_BOM_COMPONENTS",
            f"Cannot mark ready for dispatch; missing required BOM component(s): "
            f"{', '.join(dto.missing_required_lines)}.",
        )
    if dto.blocking_ncr_count > 0:
        raise AuthError(
            409,
            "BLOCKING_NCR_OPEN",
            f"Cannot mark ready for dispatch; {dto.blocking_ncr_count} open blocking NCR(s) exist.",
        )
    if dto.held_component_count > 0:
        raise AuthError(
            409,
            "INSTALLED_COMPONENT_ON_HOLD",
            "Cannot mark ready for dispatch; installed component(s) or source batch(es) "
            f"are held or not passed: {'; '.join(dto.held_component_warnings)}.",
        )
    if inst.quality_disposition != "PASSED":
        raise AuthError(
            409,
            "INSPECTION_REQUIRED",
            f"Final inspection must be PASSED before dispatch readiness "
            f"(current: {inst.quality_disposition}).",
        )
    inst.status = "READY_FOR_DISPATCH"
    inst.ready_for_dispatch_at = utc_now()
    inst.version += 1
    record_audit_event(
        db,
        action="PRODUCT_READY_FOR_DISPATCH",
        entity_type="product_instance",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=inst.id,
        request_id=request_id,
        after_state={"serial_number": inst.serial_number},
    )
    db.commit()
    return _instance_dto(db, inst, can_read_financial=can_read_financial)


# ---------------------------------------------------------------------------
# 7. Assembly Visualization (BOM Tree + Relationship Graph + 2D Schematic)
# ---------------------------------------------------------------------------


def get_assembly_visualization(
    db: Session, *, org_id: uuid.UUID, instance_id: uuid.UUID
) -> AssemblyVisualizationDTO:
    inst = db.scalar(
        select(ProductInstance).where(
            ProductInstance.org_id == org_id, ProductInstance.id == instance_id
        )
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    prod = db.get(Product, inst.product_id)
    assert prod is not None
    bom = db.get(BomRevision, inst.bom_revision_id) if inst.bom_revision_id else None
    bom_items = (
        list(
            db.scalars(
                select(BomItem)
                .where(BomItem.org_id == org_id, BomItem.bom_revision_id == bom.id)
                .order_by(BomItem.line_number.asc())
            ).all()
        )
        if bom
        else []
    )
    asgs = list(
        db.scalars(
            select(ProductAssignment).where(
                ProductAssignment.org_id == org_id,
                ProductAssignment.product_instance_id == inst.id,
            )
        ).all()
    )

    bom_tree: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = [
        {
            "id": f"inst:{inst.id}",
            "type": "PRODUCT_INSTANCE",
            "label": inst.serial_number,
            "subtitle": prod.name,
            "status": inst.status,
        }
    ]
    edges: list[dict[str, Any]] = []
    schematic: list[AssemblySchematicPartDTO] = []

    asg_by_bom: dict[uuid.UUID, list[ProductAssignment]] = {}
    for a in asgs:
        if a.bom_item_id:
            asg_by_bom.setdefault(a.bom_item_id, []).append(a)

    for idx, bi in enumerate(bom_items):
        matched = asg_by_bom.get(bi.id, [])
        active_m = [a for a in matched if a.status == "INSTALLED"]
        gname = (
            db.scalar(
                select(MaterialGrade.grade_name).where(MaterialGrade.id == bi.material_grade_id)
            )
            if bi.material_grade_id
            else None
        )
        bom_tree.append(
            {
                "bom_item_id": str(bi.id),
                "line_number": bi.line_number,
                "component_name": bi.component_name,
                "required_qty": str(bi.required_qty.normalize()),
                "unit": bi.unit,
                "grade_name": gname,
                "position": bi.installation_position,
                "is_optional": bi.is_optional,
                "installed_count": len(active_m),
                "installed_codes": [
                    db.scalar(
                        select(MaterialItem.code).where(MaterialItem.id == a.material_item_id)
                    )
                    for a in active_m
                ],
                "removed_count": sum(1 for a in matched if a.status == "REMOVED"),
            }
        )
        pos_x = float(
            bi.schematic_x_mm if bi.schematic_x_mm is not None else 40 + (idx % 3) * 280
        )
        pos_y = float(
            bi.schematic_y_mm if bi.schematic_y_mm is not None else 40 + (idx // 3) * 200
        )
        if active_m:
            for a in active_m:
                it = db.get(MaterialItem, a.material_item_id)
                if it is None:
                    continue
                b = db.get(MaterialBatch, it.batch_id)
                eff_q = get_effective_quality(it, b)[0] if b else it.quality_disposition
                w = float(it.length_mm or bi.required_length_mm or 220)
                h = float(it.width_mm or bi.required_width_mm or 140)
                dia_val = (
                    it.diameter_mm if it.diameter_mm is not None else bi.required_diameter_mm
                )
                idia_val = (
                    it.inner_diameter_mm
                    if it.inner_diameter_mm is not None
                    else bi.required_inner_diameter_mm
                )
                dia = float(dia_val) if dia_val is not None else None
                idia = float(idia_val) if idia_val is not None else None
                schematic.append(
                    AssemblySchematicPartDTO(
                        key=f"asg:{a.id}",
                        label=f"{bi.component_name} ({it.code})",
                        bom_item_id=bi.id,
                        material_item_id=it.id,
                        material_code=it.code,
                        shape_type=bi.shape_type or it.shape_type,
                        x_mm=pos_x,
                        y_mm=pos_y,
                        rotation_deg=float(bi.schematic_rot_deg or 0),
                        width_mm=w,
                        height_mm=h,
                        diameter_mm=dia,
                        inner_diameter_mm=idia,
                        status="INSTALLED",
                        quality_status=eff_q,
                        grade_name=gname,
                    )
                )
        else:
            w = float(bi.required_length_mm or 200)
            h = float(bi.required_width_mm or 120)
            schematic.append(
                AssemblySchematicPartDTO(
                    key=f"missing:{bi.id}",
                    label=f"{bi.component_name} (MISSING)",
                    bom_item_id=bi.id,
                    shape_type=bi.shape_type or "RECTANGLE",
                    x_mm=pos_x,
                    y_mm=pos_y,
                    rotation_deg=float(bi.schematic_rot_deg or 0),
                    width_mm=w,
                    height_mm=h,
                    diameter_mm=float(bi.required_diameter_mm) if bi.required_diameter_mm else None,
                    inner_diameter_mm=(
                        float(bi.required_inner_diameter_mm)
                        if bi.required_inner_diameter_mm
                        else None
                    ),
                    status="MISSING",
                    grade_name=gname,
                )
            )

    for a in asgs:
        it = db.get(MaterialItem, a.material_item_id)
        if it is None:
            continue
        b = db.get(MaterialBatch, it.batch_id)
        eff_q = get_effective_quality(it, b)[0] if b else it.quality_disposition
        nid = f"item:{it.id}"
        if not any(n["id"] == nid for n in nodes):
            nodes.append(
                {
                    "id": nid,
                    "type": "COMPONENT",
                    "label": it.code,
                    "subtitle": a.position_label,
                    "status": a.status,
                    "quality": eff_q,
                }
            )
        edges.append(
            {
                "id": f"e:{a.id}",
                "source": nid,
                "target": f"inst:{inst.id}",
                "edge_type": "INSTALLED_IN" if a.status == "INSTALLED" else "REMOVED_FROM",
                "label": f"{a.status} · {a.position_label}",
            }
        )

    return AssemblyVisualizationDTO(
        product_instance_id=inst.id,
        serial_number=inst.serial_number,
        product_code=prod.code,
        product_name=prod.name,
        bom_code=bom.code if bom else None,
        bom_tree=bom_tree,
        graph_nodes=nodes,
        graph_edges=edges,
        schematic_parts=schematic,
    )


# ---------------------------------------------------------------------------
# 8. Listings & History
# ---------------------------------------------------------------------------


def list_assembly_work_orders(
    db: Session,
    *,
    org_id: uuid.UUID,
    status: str = "",
    sample_filter: str = "all",
    can_read_financial: bool = False,
    can_read_customers: bool = True,
) -> list[AssemblyWorkOrderDTO]:
    q = select(AssemblyWorkOrder).where(AssemblyWorkOrder.org_id == org_id)
    if status.strip():
        q = q.where(AssemblyWorkOrder.status == status.strip().upper())
    if sample_filter == "sample":
        q = q.where(AssemblyWorkOrder.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(AssemblyWorkOrder.is_demo.is_(False))
    wos = list(db.scalars(q.order_by(desc(AssemblyWorkOrder.created_at)).limit(100)).all())
    return [
        _wo_dto(
            db,
            w,
            can_read_financial=can_read_financial,
            can_read_customers=can_read_customers,
        )
        for w in wos
    ]


def list_product_instances(
    db: Session,
    *,
    org_id: uuid.UUID,
    status: str = "",
    product_id: uuid.UUID | None = None,
    sample_filter: str = "all",
    can_read_financial: bool = False,
) -> list[ProductInstanceDTO]:
    q = select(ProductInstance).where(ProductInstance.org_id == org_id)
    if status.strip():
        q = q.where(ProductInstance.status == status.strip().upper())
    if product_id is not None:
        q = q.where(ProductInstance.product_id == product_id)
    if sample_filter == "sample":
        q = q.where(ProductInstance.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(ProductInstance.is_demo.is_(False))
    insts = list(db.scalars(q.order_by(desc(ProductInstance.created_at)).limit(200)).all())
    return [_instance_dto(db, i, can_read_financial=can_read_financial) for i in insts]


def get_product_instance(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID,
    can_read_financial: bool = False,
) -> ProductInstanceDTO:
    inst = db.scalar(
        select(ProductInstance).where(
            ProductInstance.org_id == org_id, ProductInstance.id == instance_id
        )
    )
    if inst is None:
        raise AuthError(404, "INSTANCE_NOT_FOUND", "Product instance not found.")
    return _instance_dto(db, inst, can_read_financial=can_read_financial)


def list_assignment_history(
    db: Session,
    *,
    org_id: uuid.UUID,
    instance_id: uuid.UUID | None = None,
    material_item_id: uuid.UUID | None = None,
    limit: int = 200,
) -> list[AssignmentHistoryDTO]:
    q = (
        select(AssignmentHistory, ProductAssignment, Product.code, MaterialItem.code)
        .join(ProductAssignment, ProductAssignment.id == AssignmentHistory.assignment_id)
        .join(Product, Product.id == ProductAssignment.product_id)
        .join(MaterialItem, MaterialItem.id == ProductAssignment.material_item_id)
        .where(AssignmentHistory.org_id == org_id)
    )
    if instance_id is not None:
        q = q.where(ProductAssignment.product_instance_id == instance_id)
    if material_item_id is not None:
        q = q.where(ProductAssignment.material_item_id == material_item_id)
    rows = db.execute(q.order_by(desc(AssignmentHistory.recorded_at)).limit(limit)).all()
    out: list[AssignmentHistoryDTO] = []
    for h, a, pcode, mcode in rows:
        sn = (
            db.scalar(
                select(ProductInstance.serial_number).where(
                    ProductInstance.id == a.product_instance_id
                )
            )
            if a.product_instance_id
            else None
        )
        rep_code = (
            db.scalar(select(MaterialItem.code).where(MaterialItem.id == h.replaced_by_item_id))
            if h.replaced_by_item_id
            else None
        )
        out.append(
            AssignmentHistoryDTO(
                id=h.id,
                assignment_id=h.assignment_id,
                product_code=pcode,
                serial_number=sn,
                material_code=mcode,
                position_label=a.position_label,
                from_status=h.from_status,
                to_status=h.to_status,
                replaced_by_material_code=rep_code,
                actor_name=_user_name(db, h.actor_user_id),
                notes=h.notes,
                recorded_at=h.recorded_at.isoformat(),
            )
        )
    return out
