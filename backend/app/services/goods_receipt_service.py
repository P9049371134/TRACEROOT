"""Atomic, idempotent goods receipt service with Decimal engineering calculations."""

from __future__ import annotations

import hashlib
import json
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.models.enums import CreationSource, MaterialStatus, QualityDisposition, TrackingMode
from app.models.inventory_ops import MaterialLocationBalance
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import (
    GoodsReceipt,
    MaterialBatch,
    MaterialItem,
    StockLedgerEntry,
)
from app.models.party import Supplier
from app.schemas.master_data import GoodsReceiptRequest, GoodsReceiptResponse
from app.services.auth_service import AuthError
from app.services.calculation_service import CalculationError, calculate_material_metrics
from app.services.sequence_service import allocate_code, allocate_codes


def _canonical_request_hash(payload: GoodsReceiptRequest) -> str:
    data = payload.model_dump(mode="json")
    data.pop("idempotency_key", None)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _redact_receipt_response(
    resp: GoodsReceiptResponse, can_read_financial: bool
) -> GoodsReceiptResponse:
    if can_read_financial:
        return resp
    return resp.model_copy(update={"total_cost_inr": None, "currency": None})


def execute_goods_receipt(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: GoodsReceiptRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> GoodsReceiptResponse:
    """Execute one atomic goods receipt inside a single PostgreSQL transaction."""
    req_hash = _canonical_request_hash(payload)

    # Check idempotency key inside transaction (replays identical request, rejects conflicts).
    existing = db.scalar(
        select(GoodsReceipt)
        .where(
            GoodsReceipt.org_id == org_id,
            GoodsReceipt.idempotency_key == payload.idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None:
        if existing.request_hash != req_hash:
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Idempotency key was already used with a different receipt payload.",
            )
        replayed = GoodsReceiptResponse(**existing.response_snapshot, replayed=True)
        return _redact_receipt_response(replayed, can_read_financial)

    # Validate supplier, grade, warehouse, and storage location within caller's org.
    supplier = db.scalar(
        select(Supplier).where(Supplier.org_id == org_id, Supplier.id == payload.supplier_id)
    )
    if supplier is None or not supplier.is_active:
        raise AuthError(400, "INVALID_SUPPLIER", "Selected supplier is missing or inactive.")

    grade = db.scalar(
        select(MaterialGrade).where(
            MaterialGrade.org_id == org_id, MaterialGrade.id == payload.material_grade_id
        )
    )
    if grade is None or not grade.is_active:
        raise AuthError(400, "INVALID_GRADE", "Selected material grade is missing or inactive.")

    warehouse = db.scalar(
        select(Warehouse).where(Warehouse.org_id == org_id, Warehouse.id == payload.warehouse_id)
    )
    if warehouse is None or not warehouse.is_active:
        raise AuthError(400, "INVALID_WAREHOUSE", "Selected warehouse is missing or inactive.")

    location = db.scalar(
        select(StorageLocation).where(
            StorageLocation.org_id == org_id,
            StorageLocation.id == payload.storage_location_id,
            StorageLocation.warehouse_id == warehouse.id,
        )
    )
    if location is None or not location.is_active:
        raise AuthError(
            400,
            "INVALID_LOCATION",
            "Selected storage location is inactive or does not belong to the chosen warehouse.",
        )

    # Validate tracking mode rules
    if payload.tracking_mode == TrackingMode.SERIALIZED.value:
        if payload.quantity != payload.quantity.to_integral_value() or payload.quantity < 1:
            raise AuthError(
                422,
                "INVALID_SERIALIZED_QTY",
                "Serialized receipt quantity must be a positive whole number of items.",
            )
        item_count = int(payload.quantity)
        if item_count > 500:
            raise AuthError(
                422,
                "BULK_LIMIT_EXCEEDED",
                "Maximum 500 serialized items per single goods receipt.",
            )
        effective_unit = "pcs"
    elif payload.tracking_mode == TrackingMode.LOT_QUANTITY.value:
        item_count = 1
        effective_unit = payload.unit.strip() or "kg"
    else:
        raise AuthError(
            422,
            "INVALID_TRACKING_MODE",
            "Tracking mode must be SERIALIZED or LOT_QUANTITY.",
        )

    # Authoritative Decimal engineering & cost calculation
    try:
        calc = calculate_material_metrics(
            shape_type=payload.shape_type,
            density_kg_m3=grade.density_kg_m3,
            quantity=payload.quantity,
            tracking_mode=payload.tracking_mode,
            unit=effective_unit,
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

    # Atomic concurrency-safe ID allocation (inside same DB transaction!)
    receipt_code = allocate_code(db, org_id=org_id, entity_key="goods_receipt")
    batch_code = allocate_code(db, org_id=org_id, entity_key="batch")
    material_codes = allocate_codes(db, org_id=org_id, entity_key="material", count=item_count)

    # New receipts always default to PENDING quality disposition unless cleared later by QC.
    initial_quality = QualityDisposition.PENDING.value

    batch = MaterialBatch(
        org_id=org_id,
        code=batch_code,
        supplier_id=supplier.id,
        material_grade_id=grade.id,
        heat_number=payload.heat_number.strip(),
        supplier_lot_number=payload.supplier_lot_number.strip()
        if payload.supplier_lot_number
        else None,
        purchase_order_ref=payload.purchase_order_ref.strip()
        if payload.purchase_order_ref
        else None,
        invoice_ref=payload.invoice_ref.strip() if payload.invoice_ref else None,
        received_date=payload.received_date,
        received_by_user_id=actor_user_id,
        original_quantity=payload.quantity,
        unit=effective_unit,
        pricing_mode=payload.pricing_mode,
        unit_price=payload.unit_price,
        purchase_cost=calc.total_cost_inr,
        currency=payload.currency.upper(),
        quality_disposition=initial_quality,
        remarks=payload.remarks.strip() if payload.remarks else None,
    )
    db.add(batch)
    db.flush()

    tx_group_id = uuid.uuid4()
    created_items: list[MaterialItem] = []
    for idx, mat_code in enumerate(material_codes):
        per_item_qty = (
            Decimal("1")
            if payload.tracking_mode == TrackingMode.SERIALIZED.value
            else payload.quantity
        )
        per_item_total_cost = (
            calc.allocated_item_costs_inr[idx]
            if idx < len(calc.allocated_item_costs_inr)
            else None
        )
        per_item_unit_cost = (
            per_item_total_cost
            if payload.tracking_mode == TrackingMode.SERIALIZED.value
            else calc.unit_cost_inr
        )
        item = MaterialItem(
            org_id=org_id,
            code=mat_code,
            batch_id=batch.id,
            material_grade_id=grade.id,
            description=payload.description.strip(),
            material_category=payload.material_category,
            shape_type=payload.shape_type,
            tracking_mode=payload.tracking_mode,
            creation_source=CreationSource.GOODS_RECEIPT.value,
            length_mm=payload.length_mm,
            width_mm=payload.width_mm,
            thickness_mm=payload.thickness_mm,
            diameter_mm=payload.diameter_mm,
            inner_diameter_mm=payload.inner_diameter_mm,
            base_mm=payload.base_mm,
            height_mm=payload.height_mm,
            area_mm2=calc.area_mm2,
            area_provenance=calc.area_provenance,
            volume_mm3=calc.volume_mm3,
            calculated_weight_kg=(
                calc.estimated_weight_kg.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                if calc.estimated_weight_kg is not None
                else None
            ),
            measured_weight_kg=payload.measured_weight_kg,
            weight_provenance=calc.weight_provenance,
            density_snapshot_kg_m3=grade.density_kg_m3,
            unit_cost=per_item_unit_cost,
            total_cost=per_item_total_cost,
            warehouse_id=warehouse.id,
            storage_location_id=location.id,
            original_qty=per_item_qty,
            available_qty=per_item_qty,
            unit=effective_unit,
            status=MaterialStatus.AVAILABLE.value,
            quality_disposition=initial_quality,
            remarks=payload.remarks.strip() if payload.remarks else None,
        )
        db.add(item)
        db.flush()
        created_items.append(item)

        # Initial location-level balance (supports partial lot transfers without fake buckets)
        db.add(
            MaterialLocationBalance(
                org_id=org_id,
                material_item_id=item.id,
                warehouse_id=warehouse.id,
                storage_location_id=location.id,
                available_qty=per_item_qty,
                reserved_qty=Decimal("0"),
                unit=effective_unit,
            )
        )

        # Immutable initial double-entry ledger row
        db.add(
            StockLedgerEntry(
                org_id=org_id,
                tx_group_id=tx_group_id,
                material_item_id=item.id,
                source_bucket="EXTERNAL_IN",
                destination_bucket="AVAILABLE",
                quantity=per_item_qty,
                unit=effective_unit,
                reason="RECEIPT",
                operation_type="GOODS_RECEIPT",
                operation_id=batch.id,
                actor_user_id=actor_user_id,
                idempotency_key=f"{payload.idempotency_key}:item:{idx}",
                notes=f"Receipt {receipt_code} (heat {batch.heat_number})",
            )
        )

    response_obj = GoodsReceiptResponse(
        receipt_id=uuid.uuid4(),  # replaced below with real persisted receipt.id
        receipt_code=receipt_code,
        batch_id=batch.id,
        batch_code=batch.code,
        heat_number=batch.heat_number,
        item_count=len(created_items),
        material_ids=[i.id for i in created_items],
        material_codes=[i.code for i in created_items],
        total_estimated_weight_kg=(
            str(calc.total_estimated_weight_kg)
            if calc.total_estimated_weight_kg is not None
            else None
        ),
        total_cost_inr=str(calc.total_cost_inr) if calc.total_cost_inr is not None else None,
        currency=batch.currency,
        quality_disposition=initial_quality,
        replayed=False,
    )

    receipt_id = uuid.uuid4()
    response_obj = response_obj.model_copy(update={"receipt_id": receipt_id})
    receipt = GoodsReceipt(
        id=receipt_id,
        org_id=org_id,
        code=receipt_code,
        batch_id=batch.id,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
        item_count=len(created_items),
        total_estimated_weight_kg=(
            calc.total_estimated_weight_kg.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            if calc.total_estimated_weight_kg is not None
            else None
        ),
        total_cost_inr=calc.total_cost_inr,
        currency=batch.currency,
        certificate_ref=payload.certificate_ref.strip() if payload.certificate_ref else None,
        inspection_required=payload.inspection_required,
        response_snapshot=response_obj.model_dump(mode="json", exclude={"replayed"}),
        received_by_user_id=actor_user_id,
    )
    db.add(receipt)

    record_audit_event(
        db,
        action="GOODS_RECEIVED",
        entity_type="goods_receipt",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=receipt.id,
        request_id=request_id,
        after_state={
            "receipt_code": receipt_code,
            "batch_code": batch_code,
            "heat_number": batch.heat_number,
            "item_count": len(created_items),
            "material_codes": material_codes[:20],
            "quality_disposition": initial_quality,
        },
    )
    db.commit()
    return _redact_receipt_response(response_obj, can_read_financial)
