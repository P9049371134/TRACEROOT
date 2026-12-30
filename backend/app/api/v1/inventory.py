"""Goods receipt, engineering calculation preview, and inventory read APIs."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.models.enums import QualityDisposition, TrackingMode
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import GoodsReceipt, MaterialBatch, MaterialItem
from app.models.party import Supplier
from app.schemas.master_data import (
    CalculationPreviewDTO,
    CalculationPreviewRequest,
    GoodsReceiptRequest,
    GoodsReceiptResponse,
    MaterialBatchDetailDTO,
    MaterialItemDTO,
    PageResponse,
)
from app.services.auth_service import AuthError
from app.services.calculation_service import CalculationError, calculate_material_metrics
from app.services.cutting_service import evaluate_cutting_eligibility
from app.services.goods_receipt_service import (
    _canonical_request_hash,
    _redact_receipt_response,
    execute_goods_receipt,
)
from app.services.inventory_tx_service import get_effective_quality

router = APIRouter(prefix="/inventory", tags=["inventory"])


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _is_usable_for_production(item: MaterialItem, batch: MaterialBatch) -> bool:
    eff_disp, _ = get_effective_quality(item, batch)
    return (
        item.status == "AVAILABLE"
        and item.available_qty > 0
        and eff_disp == QualityDisposition.PASSED.value
    )


def _item_dto(
    item: MaterialItem,
    batch: MaterialBatch,
    grade: MaterialGrade,
    warehouse_name: str | None,
    location_code: str | None,
    *,
    can_read_financial: bool,
    source_cutting_op: tuple[str, str] | None = None,
    consuming_cutting_op: tuple[str, str] | None = None,
) -> MaterialItemDTO:
    return MaterialItemDTO(
        id=item.id,
        code=item.code,
        legacy_code=item.legacy_code,
        batch_id=batch.id,
        batch_code=batch.code,
        heat_number=batch.heat_number,
        material_grade_id=grade.id,
        grade_name=grade.grade_name,
        grade_code=grade.code,
        description=item.description,
        material_category=item.material_category,
        shape_type=item.shape_type,
        tracking_mode=item.tracking_mode,
        length_mm=str(item.length_mm) if item.length_mm is not None else None,
        width_mm=str(item.width_mm) if item.width_mm is not None else None,
        thickness_mm=str(item.thickness_mm) if item.thickness_mm is not None else None,
        diameter_mm=str(item.diameter_mm) if item.diameter_mm is not None else None,
        inner_diameter_mm=(
            str(item.inner_diameter_mm) if item.inner_diameter_mm is not None else None
        ),
        base_mm=str(item.base_mm) if item.base_mm is not None else None,
        height_mm=str(item.height_mm) if item.height_mm is not None else None,
        area_mm2=str(item.area_mm2) if item.area_mm2 is not None else None,
        area_provenance=item.area_provenance,
        volume_mm3=str(item.volume_mm3) if item.volume_mm3 is not None else None,
        calculated_weight_kg=(
            str(item.calculated_weight_kg) if item.calculated_weight_kg is not None else None
        ),
        measured_weight_kg=(
            str(item.measured_weight_kg) if item.measured_weight_kg is not None else None
        ),
        weight_provenance=item.weight_provenance,
        density_snapshot_kg_m3=(
            str(item.density_snapshot_kg_m3) if item.density_snapshot_kg_m3 is not None else None
        ),
        warehouse_id=item.warehouse_id,
        warehouse_name=warehouse_name,
        storage_location_id=item.storage_location_id,
        storage_location_code=location_code,
        original_qty=str(item.original_qty),
        available_qty=str(item.available_qty),
        reserved_qty=str(item.reserved_qty),
        issued_qty=str(item.issued_qty),
        installed_qty=str(item.installed_qty),
        removed_qty=str(item.removed_qty),
        scrapped_qty=str(item.scrapped_qty),
        consumed_by_cutting_qty=str(item.consumed_by_cutting_qty),
        quarantined_qty=str(item.quarantined_qty),
        rejected_qty=str(item.rejected_qty),
        geometry_json=item.geometry_json,
        geometry_schema_version=item.geometry_schema_version,
        source_cutting_op_id=source_cutting_op[0] if source_cutting_op else None,
        source_cutting_op_code=source_cutting_op[1] if source_cutting_op else None,
        consuming_cutting_op_id=consuming_cutting_op[0] if consuming_cutting_op else None,
        consuming_cutting_op_code=consuming_cutting_op[1] if consuming_cutting_op else None,
        unit=item.unit,
        status=item.status,
        quality_disposition=get_effective_quality(item, batch)[0],
        usable_for_production=_is_usable_for_production(item, batch),
        received_date=batch.received_date.isoformat(),
        unit_cost=(
            str(item.unit_cost) if (can_read_financial and item.unit_cost is not None) else None
        ),
        total_cost=(
            str(item.total_cost) if (can_read_financial and item.total_cost is not None) else None
        ),
        currency=batch.currency if can_read_financial else None,
        created_at=item.created_at.isoformat(),
        version=item.version,
    )


@router.post("/calculate-preview", response_model=CalculationPreviewDTO)
def calculate_preview(
    payload: CalculationPreviewRequest,
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CalculationPreviewDTO:
    assert ctx.organization is not None
    density = payload.density_kg_m3
    if payload.material_grade_id is not None:
        grade = db.scalar(
            select(MaterialGrade).where(
                MaterialGrade.org_id == ctx.organization.id,
                MaterialGrade.id == payload.material_grade_id,
            )
        )
        if grade is None:
            raise AuthError(404, "GRADE_NOT_FOUND", "Material grade not found.")
        density = grade.density_kg_m3

    if density is None:
        raise AuthError(422, "DENSITY_REQUIRED", "Select a material grade or provide density.")

    try:
        calc = calculate_material_metrics(
            shape_type=payload.shape_type,
            density_kg_m3=density,
            quantity=payload.quantity,
            tracking_mode=payload.tracking_mode,
            unit=payload.unit,
            length_mm=payload.length_mm,
            width_mm=payload.width_mm,
            thickness_mm=payload.thickness_mm,
            diameter_mm=payload.diameter_mm,
            inner_diameter_mm=payload.inner_diameter_mm,
            base_mm=payload.base_mm,
            height_mm=payload.height_mm,
            declared_area_mm2=payload.declared_area_mm2,
            measured_weight_kg=payload.measured_weight_kg,
            pricing_mode=payload.pricing_mode,
            unit_price=payload.unit_price,
        )
    except CalculationError as exc:
        raise AuthError(422, "CALCULATION_ERROR", str(exc)) from exc

    can_read_financial = "financial.read" in ctx.permissions
    ids_count = (
        int(payload.quantity)
        if (
            payload.tracking_mode == TrackingMode.SERIALIZED.value
            and payload.quantity == payload.quantity.to_integral_value()
            and payload.quantity >= 1
        )
        else 1
    )
    return CalculationPreviewDTO(
        area_mm2=str(calc.area_mm2) if calc.area_mm2 is not None else None,
        total_area_mm2=str(calc.total_area_mm2) if calc.total_area_mm2 is not None else None,
        total_area_m2=str(calc.total_area_m2) if calc.total_area_m2 is not None else None,
        area_provenance=calc.area_provenance,
        volume_mm3=str(calc.volume_mm3) if calc.volume_mm3 is not None else None,
        estimated_weight_kg=(
            str(calc.estimated_weight_kg) if calc.estimated_weight_kg is not None else None
        ),
        total_estimated_weight_kg=(
            str(calc.total_estimated_weight_kg)
            if calc.total_estimated_weight_kg is not None
            else None
        ),
        weight_provenance=calc.weight_provenance,
        density_kg_m3=str(density),
        unrounded_unit_cost_inr=(
            str(calc.unrounded_unit_cost_inr)
            if (can_read_financial and calc.unrounded_unit_cost_inr is not None)
            else None
        ),
        unrounded_total_cost_inr=(
            str(calc.unrounded_total_cost_inr)
            if (can_read_financial and calc.unrounded_total_cost_inr is not None)
            else None
        ),
        unit_cost_inr=(
            str(calc.unit_cost_inr)
            if (can_read_financial and calc.unit_cost_inr is not None)
            else None
        ),
        total_cost_inr=(
            str(calc.total_cost_inr)
            if (can_read_financial and calc.total_cost_inr is not None)
            else None
        ),
        material_ids_to_create=ids_count,
    )


@router.post("/receipts", response_model=GoodsReceiptResponse, status_code=201)
def receive_material(
    payload: GoodsReceiptRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.receive")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> GoodsReceiptResponse:
    assert ctx.organization is not None
    can_read_financial = "financial.read" in ctx.permissions
    try:
        return execute_goods_receipt(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            can_read_financial=can_read_financial,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        # Handle race where two identical idempotency keys arrived simultaneously.
        db.rollback()
        existing = db.scalar(
            select(GoodsReceipt).where(
                GoodsReceipt.org_id == ctx.organization.id,
                GoodsReceipt.idempotency_key == payload.idempotency_key,
            )
        )
        if existing is not None:
            if existing.request_hash != _canonical_request_hash(payload):
                raise AuthError(
                    409,
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency key was already used with a different receipt payload.",
                ) from exc
            replayed = GoodsReceiptResponse(**existing.response_snapshot, replayed=True)
            return _redact_receipt_response(replayed, can_read_financial)
        raise


@router.get("/items", response_model=PageResponse[MaterialItemDTO])
def list_inventory_items(
    search: str = Query(default=""),
    quality_disposition: str = Query(default=""),
    status: str = Query(default=""),
    warehouse_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    storage_location_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    material_grade_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    shape_type: str = Query(default=""),
    thickness_min: Decimal | None = Query(default=None),  # noqa: B008
    thickness_max: Decimal | None = Query(default=None),  # noqa: B008
    received_from: date | None = Query(default=None),  # noqa: B008
    received_to: date | None = Query(default=None),  # noqa: B008
    usable_only: bool = Query(default=False),
    sample_filter: str = Query(default="all"),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[MaterialItemDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    can_read_financial = "financial.read" in ctx.permissions
    can_read_suppliers = "suppliers.read" in ctx.permissions

    q = (
        select(
            MaterialItem,
            MaterialBatch,
            MaterialGrade,
            Warehouse.name,
            StorageLocation.code,
        )
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .outerjoin(Supplier, Supplier.id == MaterialBatch.supplier_id)
        .outerjoin(Warehouse, Warehouse.id == MaterialItem.warehouse_id)
        .outerjoin(StorageLocation, StorageLocation.id == MaterialItem.storage_location_id)
        .where(MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False))
    )

    if sample_filter == "sample":
        q = q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(MaterialItem.is_demo.is_(False))
    if search.strip():
        pat = f"%{search.strip()}%"
        conds = [
            MaterialItem.code.ilike(pat),
            MaterialItem.legacy_code.ilike(pat),
            MaterialBatch.code.ilike(pat),
            MaterialBatch.heat_number.ilike(pat),
            MaterialGrade.grade_name.ilike(pat),
            MaterialGrade.code.ilike(pat),
        ]
        if can_read_suppliers:
            conds.append(Supplier.company_name.ilike(pat))
            conds.append(MaterialBatch.supplier_lot_number.ilike(pat))
        q = q.where(or_(*conds))
    if quality_disposition.strip():
        qd = quality_disposition.strip().upper()
        if qd == "PASSED":
            q = q.where(
                MaterialItem.quality_disposition == "PASSED",
                MaterialBatch.quality_disposition == "PASSED",
            )
        else:
            q = q.where(
                or_(
                    MaterialItem.quality_disposition == qd,
                    MaterialBatch.quality_disposition == qd,
                )
            )
    if status.strip():
        q = q.where(MaterialItem.status == status.strip().upper())
    if warehouse_id is not None:
        q = q.where(MaterialItem.warehouse_id == warehouse_id)
    if storage_location_id is not None:
        q = q.where(MaterialItem.storage_location_id == storage_location_id)
    if material_grade_id is not None:
        q = q.where(MaterialItem.material_grade_id == material_grade_id)
    if shape_type.strip():
        q = q.where(MaterialItem.shape_type == shape_type.strip().upper())
    if thickness_min is not None:
        q = q.where(MaterialItem.thickness_mm >= thickness_min)
    if thickness_max is not None:
        q = q.where(MaterialItem.thickness_mm <= thickness_max)
    if received_from is not None:
        q = q.where(MaterialBatch.received_date >= received_from)
    if received_to is not None:
        q = q.where(MaterialBatch.received_date <= received_to)
    if usable_only:
        q = q.where(
            MaterialItem.status == "AVAILABLE",
            MaterialItem.available_qty > 0,
            MaterialItem.quality_disposition == QualityDisposition.PASSED.value,
            MaterialBatch.quality_disposition == QualityDisposition.PASSED.value,
        )

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    sort_col_map = {
        "code": MaterialItem.code,
        "received_date": MaterialBatch.received_date,
        "created_at": MaterialItem.created_at,
        "quality_disposition": MaterialItem.quality_disposition,
        "status": MaterialItem.status,
    }
    sort_col = sort_col_map.get(sort_by, MaterialItem.created_at)
    order_expr = asc(sort_col) if sort_dir.lower() == "asc" else desc(sort_col)

    rows = db.execute(
        q.order_by(order_expr, MaterialItem.id).offset((page - 1) * page_size).limit(page_size)
    ).all()
    items = [
        _item_dto(i, b, g, wh_name, loc_code, can_read_financial=can_read_financial)
        for i, b, g, wh_name, loc_code in rows
    ]
    return PageResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/items/{item_id}", response_model=MaterialItemDTO)
def get_inventory_item(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialItemDTO:
    assert ctx.organization is not None
    row = db.execute(
        select(MaterialItem, MaterialBatch, MaterialGrade, Warehouse.name, StorageLocation.code)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .outerjoin(Warehouse, Warehouse.id == MaterialItem.warehouse_id)
        .outerjoin(StorageLocation, StorageLocation.id == MaterialItem.storage_location_id)
        .where(MaterialItem.org_id == ctx.organization.id, MaterialItem.id == item_id)
    ).first()
    if row is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    i, b, g, wh_name, loc_code = row
    from app.models.cutting import CuttingInput, CuttingOperation, CuttingOutput

    src_row = db.execute(
        select(CuttingOperation.id, CuttingOperation.code)
        .join(CuttingOutput, CuttingOutput.cutting_operation_id == CuttingOperation.id)
        .where(
            CuttingOutput.org_id == ctx.organization.id,
            CuttingOutput.material_item_id == i.id,
        )
        .limit(1)
    ).first()
    cons_row = db.execute(
        select(CuttingOperation.id, CuttingOperation.code)
        .join(CuttingInput, CuttingInput.cutting_operation_id == CuttingOperation.id)
        .where(
            CuttingInput.org_id == ctx.organization.id,
            CuttingInput.material_item_id == i.id,
            CuttingOperation.status == "COMPLETED",
        )
        .limit(1)
    ).first()
    result = _item_dto(
        i,
        b,
        g,
        wh_name,
        loc_code,
        can_read_financial=("financial.read" in ctx.permissions),
        source_cutting_op=(str(src_row[0]), str(src_row[1])) if src_row else None,
        consuming_cutting_op=(str(cons_row[0]), str(cons_row[1])) if cons_row else None,
    )
    result.cutting_eligible = evaluate_cutting_eligibility(i, b)[0]
    return result


@router.get("/batches/{batch_id}", response_model=MaterialBatchDetailDTO)
def get_material_batch(
    batch_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialBatchDetailDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    can_read_financial = "financial.read" in ctx.permissions
    can_read_suppliers = "suppliers.read" in ctx.permissions

    row = db.execute(
        select(MaterialBatch, MaterialGrade, Supplier.company_name)
        .join(MaterialGrade, MaterialGrade.id == MaterialBatch.material_grade_id)
        .outerjoin(Supplier, Supplier.id == MaterialBatch.supplier_id)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == batch_id)
    ).first()
    if row is None:
        raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
    batch, grade, sup_name = row

    item_rows = db.execute(
        select(MaterialItem, Warehouse.name, StorageLocation.code)
        .outerjoin(Warehouse, Warehouse.id == MaterialItem.warehouse_id)
        .outerjoin(StorageLocation, StorageLocation.id == MaterialItem.storage_location_id)
        .where(MaterialItem.org_id == org_id, MaterialItem.batch_id == batch.id)
        .order_by(MaterialItem.code.asc())
    ).all()

    return MaterialBatchDetailDTO(
        id=batch.id,
        code=batch.code,
        supplier_id=batch.supplier_id if can_read_suppliers else None,
        supplier_name=sup_name if can_read_suppliers else None,
        material_grade_id=grade.id,
        grade_code=grade.code,
        grade_name=grade.grade_name,
        heat_number=batch.heat_number,
        supplier_lot_number=batch.supplier_lot_number,
        purchase_order_ref=batch.purchase_order_ref if can_read_financial else None,
        invoice_ref=batch.invoice_ref if can_read_financial else None,
        received_date=batch.received_date.isoformat(),
        original_quantity=str(batch.original_quantity),
        unit=batch.unit,
        quality_disposition=batch.quality_disposition,
        remarks=batch.remarks,
        pricing_mode=batch.pricing_mode if can_read_financial else None,
        unit_price=(
            str(batch.unit_price) if (can_read_financial and batch.unit_price is not None) else None
        ),
        purchase_cost=(
            str(batch.purchase_cost)
            if (can_read_financial and batch.purchase_cost is not None)
            else None
        ),
        currency=batch.currency if can_read_financial else None,
        items=[
            _item_dto(i, batch, grade, wh_name, loc_code, can_read_financial=can_read_financial)
            for i, wh_name, loc_code in item_rows
        ],
    )
