"""Authoritative atomic inventory transaction service for TRACEROOT 2.0.

All stock mutations execute through this service inside a single PostgreSQL
transaction with deterministic row locking, optimistic version verification,
effective quality-disposition gating, immutable stock ledger rows, location
balance tracking, request-level idempotency, and redacted audit events.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import record_audit_event
from app.core.tz import factory_today
from app.db.base import utc_now
from app.models.enums import MaterialStatus, QualityDisposition, TrackingMode
from app.models.inventory_ops import (
    InventoryReservation,
    LocationTransfer,
    MaterialIssue,
    MaterialLocationBalance,
    MaterialReturn,
    QuarantineLot,
    QuarantineResolution,
    ScrapRecord,
    TransactionReversal,
)
from app.models.master_data import StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.organization import Organization, User
from app.models.quality import Inspection, NonConformanceReport
from app.schemas.inventory_ops import (
    ExpireReservationsResponse,
    InspectionDTO,
    IssueMaterialRequest,
    LocationBalanceDTO,
    LocationTransferDTO,
    MaterialIssueDTO,
    MaterialReturnDTO,
    QuarantineLotDTO,
    RecordInspectionRequest,
    ReleaseReservationRequest,
    ReservationDTO,
    ReserveMaterialRequest,
    ResolveQuarantineRequest,
    ReturnMaterialRequest,
    ReverseTransactionRequest,
    ScrapFromRejectedRequest,
    ScrapMaterialRequest,
    ScrapRecordDTO,
    TransactionReversalDTO,
    TransferLocationRequest,
)
from app.services.auth_service import AuthError
from app.services.sequence_service import allocate_code

ZERO = Decimal("0")
ONE = Decimal("1")
TWO_DP = Decimal("0.01")

BLOCKED_DISPOSITIONS = frozenset(
    {
        QualityDisposition.PENDING.value,
        QualityDisposition.FAILED.value,
        QualityDisposition.ON_HOLD.value,
        QualityDisposition.REJECTED.value,
        QualityDisposition.CONDITIONAL.value,
    }
)

_DECISION_TO_RESULT_AND_DISPOSITION: dict[str, tuple[str, str]] = {
    "PASS": ("PASS", QualityDisposition.PASSED.value),
    "CONDITIONAL": ("CONDITIONAL", QualityDisposition.CONDITIONAL.value),
    "FAIL": ("FAIL", QualityDisposition.FAILED.value),
    "ON_HOLD": ("PENDING", QualityDisposition.ON_HOLD.value),
    "REJECT": ("FAIL", QualityDisposition.REJECTED.value),
}


def get_effective_quality(item: MaterialItem, batch: MaterialBatch) -> tuple[str, str | None]:
    """Compute effective quality disposition where batch-level restrictions cannot be bypassed.

    Returns (effective_disposition, block_reason_or_None).
    """
    b_disp = batch.quality_disposition
    i_disp = item.quality_disposition

    if b_disp in BLOCKED_DISPOSITIONS:
        reasons = {
            QualityDisposition.PENDING.value: "Material batch is awaiting quality inspection.",
            QualityDisposition.FAILED.value: "Material batch failed quality inspection.",
            QualityDisposition.ON_HOLD.value: "Material batch is on quality hold.",
            QualityDisposition.REJECTED.value: "Material batch has been rejected by quality.",
            QualityDisposition.CONDITIONAL.value: "Material batch has conditional quality status.",
        }
        return b_disp, reasons[b_disp]

    if i_disp in BLOCKED_DISPOSITIONS:
        reasons = {
            QualityDisposition.PENDING.value: "Material awaiting quality inspection.",
            QualityDisposition.FAILED.value: "Material failed quality inspection.",
            QualityDisposition.ON_HOLD.value: "Material is on quality hold.",
            QualityDisposition.REJECTED.value: "Material has been rejected by quality control.",
            QualityDisposition.CONDITIONAL.value: "Material has conditional quality status.",
        }
        return i_disp, reasons[i_disp]

    return QualityDisposition.PASSED.value, None


def _ensure_production_eligible(
    db: Session, org_id: uuid.UUID, item: MaterialItem, batch: MaterialBatch
) -> None:
    _, reason = get_effective_quality(item, batch)
    if reason is not None:
        raise AuthError(409, "QUALITY_BLOCKED", reason)
    blocking_ncr = db.scalar(
        select(NonConformanceReport.code).where(
            NonConformanceReport.org_id == org_id,
            NonConformanceReport.blocks_production.is_(True),
            NonConformanceReport.status.notin_(["RESOLVED", "CLOSED"]),
            or_(
                NonConformanceReport.material_item_id == item.id,
                NonConformanceReport.batch_id == batch.id,
            ),
        )
    )
    if blocking_ncr is not None:
        raise AuthError(
            409,
            "NCR_BLOCKED",
            f"Material is blocked by active Non-Conformance Report {blocking_ncr}.",
        )


def _check_version(entity_version: int, expected_version: int | None, label: str) -> None:
    if expected_version is not None and entity_version != expected_version:
        raise AuthError(
            409,
            "VERSION_CONFLICT",
            f"{label} was modified by another request (expected v{expected_version}, "
            f"current v{entity_version}). Please refresh and try again.",
        )


def _validate_quantity_for_item(item: MaterialItem, qty: Decimal) -> None:
    if qty <= ZERO:
        raise AuthError(422, "INVALID_QUANTITY", "Quantity must be greater than zero.")
    if item.tracking_mode == TrackingMode.SERIALIZED.value and qty != ONE:
        raise AuthError(
            422,
            "INVALID_SERIALIZED_QTY",
            "Serialized items must be moved as exactly 1 pcs (no fractional movements).",
        )


def _lock_item_and_batch(
    db: Session, org_id: uuid.UUID, item_id: uuid.UUID
) -> tuple[MaterialItem, MaterialBatch]:
    """Deterministic lock order: MaterialBatch first, then MaterialItem (prevents deadlocks)."""
    peek = db.execute(
        select(MaterialItem.batch_id).where(
            MaterialItem.org_id == org_id,
            MaterialItem.id == item_id,
            MaterialItem.is_archived.is_(False),
        )
    ).first()
    if peek is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")

    batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == peek[0])
        .with_for_update()
    )
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == item_id)
        .with_for_update()
    )
    if batch is None or item is None or item.is_archived:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item or batch not found.")
    return item, batch


def _tx_hash(operation: str, payload_fields: dict[str, object]) -> str:
    canonical = json.dumps(
        {"op": operation, **payload_fields},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _dec_key(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.normalize(), "f")


def _assert_same_request_hash(
    stored_hash: str | None, req_hash: str, label: str
) -> None:
    if stored_hash is not None and stored_hash != req_hash:
        raise AuthError(
            409,
            "IDEMPOTENCY_CONFLICT",
            f"This idempotency key was already used for a different {label} request.",
        )


def _recompute_item_status(item: MaterialItem) -> None:
    if item.consumed_by_cutting_qty >= item.original_qty:
        item.status = MaterialStatus.CONSUMED.value
    elif item.scrapped_qty >= item.original_qty:
        item.status = MaterialStatus.SCRAPPED.value
    elif item.available_qty > ZERO:
        item.status = MaterialStatus.AVAILABLE.value
    elif item.reserved_qty > ZERO:
        item.status = MaterialStatus.RESERVED.value
    elif item.issued_qty > ZERO:
        item.status = MaterialStatus.ISSUED.value
    elif item.installed_qty > ZERO:
        item.status = MaterialStatus.INSTALLED.value
    elif item.removed_qty > ZERO:
        item.status = MaterialStatus.REMOVED.value
    elif item.quarantined_qty > ZERO:
        item.status = MaterialStatus.QUARANTINED.value
    elif item.rejected_qty > ZERO:
        item.status = MaterialStatus.QUARANTINED.value
    else:
        item.status = MaterialStatus.AVAILABLE.value


def _resolve_source_location_balance(
    db: Session,
    *,
    org_id: uuid.UUID,
    item: MaterialItem,
    requested_location_id: uuid.UUID | None,
    require_available: Decimal | None = None,
    require_reserved: Decimal | None = None,
) -> MaterialLocationBalance:
    loc_id = requested_location_id or item.storage_location_id
    if loc_id is None:
        raise AuthError(400, "LOCATION_REQUIRED", "Storage location is required for this item.")

    bal = db.scalar(
        select(MaterialLocationBalance)
        .where(
            MaterialLocationBalance.org_id == org_id,
            MaterialLocationBalance.material_item_id == item.id,
            MaterialLocationBalance.storage_location_id == loc_id,
        )
        .with_for_update()
    )
    if bal is None:
        raise AuthError(
            409,
            "LOCATION_BALANCE_MISSING",
            "No stock balance found for this material at the selected location.",
        )
    if require_available is not None and bal.available_qty < require_available:
        raise AuthError(
            409,
            "INSUFFICIENT_LOCATION_STOCK",
            f"Only {bal.available_qty} {item.unit} available at this location.",
        )
    if require_reserved is not None and bal.reserved_qty < require_reserved:
        raise AuthError(
            409,
            "INSUFFICIENT_RESERVED_STOCK",
            f"Only {bal.reserved_qty} {item.unit} reserved at this location.",
        )
    return bal


def _get_or_create_location_balance(
    db: Session,
    *,
    org_id: uuid.UUID,
    item: MaterialItem,
    warehouse_id: uuid.UUID,
    location_id: uuid.UUID,
) -> MaterialLocationBalance:
    bal = db.scalar(
        select(MaterialLocationBalance)
        .where(
            MaterialLocationBalance.org_id == org_id,
            MaterialLocationBalance.material_item_id == item.id,
            MaterialLocationBalance.storage_location_id == location_id,
        )
        .with_for_update()
    )
    if bal is None:
        bal = MaterialLocationBalance(
            org_id=org_id,
            material_item_id=item.id,
            warehouse_id=warehouse_id,
            storage_location_id=location_id,
            available_qty=ZERO,
            reserved_qty=ZERO,
            unit=item.unit,
        )
        db.add(bal)
        db.flush()
    return bal


def _lock_two_location_balances(
    db: Session,
    *,
    org_id: uuid.UUID,
    item: MaterialItem,
    src_wh_id: uuid.UUID,
    src_loc_id: uuid.UUID,
    dst_wh_id: uuid.UUID,
    dst_loc_id: uuid.UUID,
) -> tuple[MaterialLocationBalance, MaterialLocationBalance]:
    """Lock source & destination balances in deterministic UUID order to prevent deadlocks."""
    first_id, second_id = sorted([src_loc_id, dst_loc_id])
    rows = list(
        db.scalars(
            select(MaterialLocationBalance)
            .where(
                MaterialLocationBalance.org_id == org_id,
                MaterialLocationBalance.material_item_id == item.id,
                MaterialLocationBalance.storage_location_id.in_([first_id, second_id]),
            )
            .order_by(MaterialLocationBalance.storage_location_id.asc())
            .with_for_update()
        ).all()
    )
    by_loc = {r.storage_location_id: r for r in rows}
    if src_loc_id not in by_loc:
        raise AuthError(
            409,
            "LOCATION_BALANCE_MISSING",
            "No stock balance found at the selected source location.",
        )
    if dst_loc_id not in by_loc:
        dst_bal = MaterialLocationBalance(
            org_id=org_id,
            material_item_id=item.id,
            warehouse_id=dst_wh_id,
            storage_location_id=dst_loc_id,
            available_qty=ZERO,
            reserved_qty=ZERO,
            unit=item.unit,
        )
        db.add(dst_bal)
        db.flush()
        by_loc[dst_loc_id] = dst_bal
    return by_loc[src_loc_id], by_loc[dst_loc_id]


def _validate_active_wh_loc(
    db: Session, org_id: uuid.UUID, wh_id: uuid.UUID, loc_id: uuid.UUID
) -> tuple[Warehouse, StorageLocation]:
    wh = db.scalar(select(Warehouse).where(Warehouse.org_id == org_id, Warehouse.id == wh_id))
    if wh is None or not wh.is_active:
        raise AuthError(400, "INVALID_WAREHOUSE", "Destination warehouse is missing or inactive.")
    loc = db.scalar(
        select(StorageLocation).where(
            StorageLocation.org_id == org_id,
            StorageLocation.id == loc_id,
            StorageLocation.warehouse_id == wh.id,
        )
    )
    if loc is None or not loc.is_active:
        raise AuthError(
            400,
            "INVALID_LOCATION",
            "Destination storage location is inactive or belongs to a different warehouse.",
        )
    return wh, loc


def _user_name(db: Session, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    return db.scalar(select(User.full_name).where(User.id == user_id))


def _loc_code(db: Session, loc_id: uuid.UUID | None) -> str | None:
    if loc_id is None:
        return None
    return db.scalar(select(StorageLocation.code).where(StorageLocation.id == loc_id))


def _wh_name(db: Session, wh_id: uuid.UUID | None) -> str | None:
    if wh_id is None:
        return None
    return db.scalar(select(Warehouse.name).where(Warehouse.id == wh_id))


def _reservation_dto(
    db: Session, res: InventoryReservation, *, replayed: bool = False
) -> ReservationDTO:
    item = db.get(MaterialItem, res.material_item_id)
    batch = db.get(MaterialBatch, item.batch_id) if item else None
    return ReservationDTO(
        id=res.id,
        code=res.code,
        material_item_id=res.material_item_id,
        material_code=item.code if item else "",
        batch_code=batch.code if batch else "",
        source_location_id=res.source_location_id,
        source_location_code=_loc_code(db, res.source_location_id),
        quantity=str(res.quantity),
        remaining_qty=str(res.remaining_qty),
        unit=res.unit,
        production_ref=res.production_ref,
        reserved_by_user_id=res.reserved_by_user_id,
        reserved_by_name=_user_name(db, res.reserved_by_user_id),
        reserved_at=res.reserved_at.isoformat(),
        expires_at=res.expires_at.isoformat() if res.expires_at else None,
        status=res.status,
        notes=res.notes,
        version=res.version,
        replayed=replayed,
    )


def _issue_dto(db: Session, iss: MaterialIssue, *, replayed: bool = False) -> MaterialIssueDTO:
    item = db.get(MaterialItem, iss.material_item_id)
    batch = db.get(MaterialBatch, item.batch_id) if item else None
    return MaterialIssueDTO(
        id=iss.id,
        code=iss.code,
        material_item_id=iss.material_item_id,
        material_code=item.code if item else "",
        batch_code=batch.code if batch else "",
        reservation_id=iss.reservation_id,
        source_location_id=iss.source_location_id,
        source_location_code=_loc_code(db, iss.source_location_id),
        quantity=str(iss.quantity),
        returned_qty=str(iss.returned_qty),
        outstanding_qty=str(iss.quantity - iss.returned_qty),
        unit=iss.unit,
        production_ref=iss.production_ref,
        department=iss.department,
        recipient_name=iss.recipient_name,
        issue_date=iss.issue_date.isoformat(),
        issued_by_user_id=iss.issued_by_user_id,
        issued_by_name=_user_name(db, iss.issued_by_user_id),
        issued_at=iss.issued_at.isoformat(),
        status=iss.status,
        notes=iss.notes,
        version=iss.version,
        replayed=replayed,
    )


def _return_dto(db: Session, ret: MaterialReturn, *, replayed: bool = False) -> MaterialReturnDTO:
    item = db.get(MaterialItem, ret.material_item_id)
    iss = db.get(MaterialIssue, ret.issue_id)
    return MaterialReturnDTO(
        id=ret.id,
        code=ret.code,
        issue_id=ret.issue_id,
        issue_code=iss.code if iss else "",
        material_item_id=ret.material_item_id,
        material_code=item.code if item else "",
        quantity=str(ret.quantity),
        unit=ret.unit,
        reason=ret.reason,
        condition=ret.condition,
        destination_warehouse_id=ret.destination_warehouse_id,
        destination_warehouse_name=_wh_name(db, ret.destination_warehouse_id) or "",
        destination_location_id=ret.destination_location_id,
        destination_location_code=_loc_code(db, ret.destination_location_id) or "",
        requires_inspection=ret.requires_inspection,
        returned_by_user_id=ret.returned_by_user_id,
        returned_by_name=_user_name(db, ret.returned_by_user_id),
        returned_at=ret.returned_at.isoformat(),
        replayed=replayed,
    )


def _transfer_dto(
    db: Session, trf: LocationTransfer, *, replayed: bool = False
) -> LocationTransferDTO:
    item = db.get(MaterialItem, trf.material_item_id)
    batch = db.get(MaterialBatch, item.batch_id) if item else None
    return LocationTransferDTO(
        id=trf.id,
        code=trf.code,
        material_item_id=trf.material_item_id,
        material_code=item.code if item else "",
        batch_code=batch.code if batch else "",
        source_warehouse_id=trf.source_warehouse_id,
        source_warehouse_name=_wh_name(db, trf.source_warehouse_id) or "",
        source_location_id=trf.source_location_id,
        source_location_code=_loc_code(db, trf.source_location_id) or "",
        destination_warehouse_id=trf.destination_warehouse_id,
        destination_warehouse_name=_wh_name(db, trf.destination_warehouse_id) or "",
        destination_location_id=trf.destination_location_id,
        destination_location_code=_loc_code(db, trf.destination_location_id) or "",
        quantity=str(trf.quantity),
        unit=trf.unit,
        reason=trf.reason,
        status=trf.status,
        transferred_by_user_id=trf.transferred_by_user_id,
        transferred_by_name=_user_name(db, trf.transferred_by_user_id),
        transferred_at=trf.transferred_at.isoformat(),
        replayed=replayed,
    )


def _scrap_dto(
    db: Session, scr: ScrapRecord, *, can_read_financial: bool, replayed: bool = False
) -> ScrapRecordDTO:
    item = db.get(MaterialItem, scr.material_item_id)
    batch = db.get(MaterialBatch, item.batch_id) if item else None
    return ScrapRecordDTO(
        id=scr.id,
        code=scr.code,
        material_item_id=scr.material_item_id,
        material_code=item.code if item else "",
        batch_code=batch.code if batch else "",
        quantity=str(scr.quantity),
        unit=scr.unit,
        weight_kg=str(scr.weight_kg) if scr.weight_kg is not None else None,
        reason_code=scr.reason_code,
        remarks=scr.remarks,
        allocated_cost_inr=(
            str(scr.allocated_cost_inr)
            if (can_read_financial and scr.allocated_cost_inr is not None)
            else None
        ),
        scrapped_by_user_id=scr.scrapped_by_user_id,
        scrapped_by_name=_user_name(db, scr.scrapped_by_user_id),
        scrapped_at=scr.scrapped_at.isoformat(),
        replayed=replayed,
    )


def _reversal_dto(
    db: Session,
    rev: TransactionReversal,
    *,
    can_read_financial: bool,
    replayed: bool = False,
) -> TransactionReversalDTO:
    return TransactionReversalDTO(
        id=rev.id,
        code=rev.code,
        target_type=rev.target_type,
        target_id=rev.target_id,
        reason=rev.reason,
        restored_cost_inr=(
            str(rev.restored_cost_inr)
            if (can_read_financial and rev.restored_cost_inr is not None)
            else None
        ),
        reversed_by_user_id=rev.reversed_by_user_id,
        reversed_by_name=_user_name(db, rev.reversed_by_user_id),
        reversed_at=rev.reversed_at.isoformat(),
        replayed=replayed,
    )


def location_balance_dtos(
    db: Session, org_id: uuid.UUID, item_id: uuid.UUID
) -> list[LocationBalanceDTO]:
    rows = db.execute(
        select(MaterialLocationBalance, Warehouse.name, StorageLocation.code)
        .join(Warehouse, Warehouse.id == MaterialLocationBalance.warehouse_id)
        .join(StorageLocation, StorageLocation.id == MaterialLocationBalance.storage_location_id)
        .where(
            MaterialLocationBalance.org_id == org_id,
            MaterialLocationBalance.material_item_id == item_id,
        )
        .order_by(Warehouse.name.asc(), StorageLocation.code.asc())
    ).all()
    return [
        LocationBalanceDTO(
            id=b.id,
            material_item_id=b.material_item_id,
            warehouse_id=b.warehouse_id,
            warehouse_name=wh_name,
            storage_location_id=b.storage_location_id,
            storage_location_code=loc_code,
            available_qty=str(b.available_qty),
            reserved_qty=str(b.reserved_qty),
            quarantined_qty=str(b.quarantined_qty),
            rejected_qty=str(b.rejected_qty),
            unit=b.unit,
            version=b.version,
        )
        for b, wh_name, loc_code in rows
    ]


# ---------------------------------------------------------------------------
# 1. Reserve Material
# ---------------------------------------------------------------------------


def reserve_material(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: ReserveMaterialRequest,
    request_id: str | None,
) -> ReservationDTO:
    req_hash = _tx_hash(
        "reserve",
        {
            "material_item_id": str(payload.material_item_id),
            "source_location_id": (
                str(payload.source_location_id) if payload.source_location_id else None
            ),
            "quantity": _dec_key(payload.quantity),
            "production_ref": payload.production_ref.strip(),
            "expires_at": payload.expires_at.isoformat() if payload.expires_at else None,
            "notes": payload.notes.strip() if payload.notes else None,
        },
    )
    existing = db.scalar(
        select(InventoryReservation).where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.idempotency_key == payload.idempotency_key,
        )
    )
    if existing is not None:
        _assert_same_request_hash(existing.request_hash, req_hash, "reservation")
        return _reservation_dto(db, existing, replayed=True)

    item, batch = _lock_item_and_batch(db, org_id, payload.material_item_id)
    _check_version(item.version, payload.expected_version, "Material item")
    _validate_quantity_for_item(item, payload.quantity)
    _ensure_production_eligible(db, org_id, item, batch)

    if item.available_qty < payload.quantity:
        if item.reserved_qty > ZERO and item.tracking_mode == TrackingMode.SERIALIZED.value:
            raise AuthError(
                409,
                "ALREADY_RESERVED",
                "This sheet is already reserved for another job.",
            )
        raise AuthError(
            409,
            "INSUFFICIENT_AVAILABLE_STOCK",
            f"Only {item.available_qty} {item.unit} is available.",
        )

    loc_bal = _resolve_source_location_balance(
        db,
        org_id=org_id,
        item=item,
        requested_location_id=payload.source_location_id,
        require_available=payload.quantity,
    )

    code = allocate_code(db, org_id=org_id, entity_key="reservation")
    res = InventoryReservation(
        org_id=org_id,
        code=code,
        material_item_id=item.id,
        source_location_id=loc_bal.storage_location_id,
        quantity=payload.quantity,
        remaining_qty=payload.quantity,
        unit=item.unit,
        production_ref=payload.production_ref.strip(),
        reserved_by_user_id=actor_user_id,
        expires_at=payload.expires_at,
        status="ACTIVE",
        notes=payload.notes.strip() if payload.notes else None,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(res)
    db.flush()

    before_avail = str(item.available_qty)
    before_res = str(item.reserved_qty)

    item.available_qty -= payload.quantity
    item.reserved_qty += payload.quantity
    item.version += 1
    _recompute_item_status(item)

    loc_bal.available_qty -= payload.quantity
    loc_bal.reserved_qty += payload.quantity
    loc_bal.version += 1

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="AVAILABLE",
            destination_bucket="RESERVED",
            quantity=payload.quantity,
            unit=item.unit,
            reason="RESERVATION",
            operation_type="INVENTORY_RESERVATION",
            operation_id=res.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"res:{payload.idempotency_key}",
            notes=f"Reserved {code} for {res.production_ref}",
        )
    )
    record_audit_event(
        db,
        action="MATERIAL_RESERVED",
        entity_type="inventory_reservation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=res.id,
        request_id=request_id,
        before_state={"available_qty": before_avail, "reserved_qty": before_res},
        after_state={
            "reservation_code": code,
            "material_code": item.code,
            "quantity": str(payload.quantity),
            "production_ref": res.production_ref,
            "available_qty": str(item.available_qty),
            "reserved_qty": str(item.reserved_qty),
        },
    )
    db.commit()
    return _reservation_dto(db, res)


# ---------------------------------------------------------------------------
# 2. Release Reservation
# ---------------------------------------------------------------------------


def release_reservation(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    reservation_id: uuid.UUID,
    payload: ReleaseReservationRequest,
    request_id: str | None,
) -> ReservationDTO:
    req_hash = _tx_hash(
        "release_reservation",
        {
            "reservation_id": str(reservation_id),
            "quantity": _dec_key(payload.quantity),
            "reason": payload.reason.strip(),
        },
    )
    # Check idempotency BEFORE version/status checks so retries replay cleanly.
    prior_rel = db.scalar(
        select(StockLedgerEntry).where(
            StockLedgerEntry.org_id == org_id,
            StockLedgerEntry.idempotency_key == f"rel:{payload.idempotency_key}",
        )
    )
    if prior_rel is not None:
        if prior_rel.operation_id != reservation_id:
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "This idempotency key was already used for a different reservation release.",
            )
        _assert_same_request_hash(prior_rel.request_hash, req_hash, "reservation release")
        replayed_res = db.scalar(
            select(InventoryReservation).where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == reservation_id,
            )
        )
        if replayed_res is None:
            raise AuthError(404, "RESERVATION_NOT_FOUND", "Reservation not found.")
        return _reservation_dto(db, replayed_res, replayed=True)

    # Canonical lock order: Batch -> Item -> InventoryReservation -> LocBal
    peek_item_id = db.scalar(
        select(InventoryReservation.material_item_id).where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.id == reservation_id,
        )
    )
    if peek_item_id is None:
        raise AuthError(404, "RESERVATION_NOT_FOUND", "Reservation not found.")
    item, _ = _lock_item_and_batch(db, org_id, peek_item_id)

    res = db.scalar(
        select(InventoryReservation)
        .where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.id == reservation_id,
        )
        .with_for_update()
    )
    if res is None:
        raise AuthError(404, "RESERVATION_NOT_FOUND", "Reservation not found.")

    _check_version(res.version, payload.expected_version, "Reservation")
    if res.status not in {"ACTIVE", "PARTIALLY_FULFILLED"} or res.remaining_qty <= ZERO:
        raise AuthError(
            409,
            "RESERVATION_NOT_RELEASABLE",
            f"Reservation {res.code} is {res.status} and cannot be released.",
        )

    release_qty = payload.quantity if payload.quantity is not None else res.remaining_qty
    if release_qty > res.remaining_qty:
        raise AuthError(
            409,
            "EXCEEDS_REMAINING_RESERVATION",
            f"Only {res.remaining_qty} {res.unit} remains reserved on {res.code}.",
        )

    _validate_quantity_for_item(item, release_qty)
    if item.reserved_qty < release_qty:
        raise AuthError(
            409,
            "INSUFFICIENT_RESERVED_STOCK",
            "Item reserved balance is lower than the requested release quantity.",
        )

    loc_bal = _resolve_source_location_balance(
        db,
        org_id=org_id,
        item=item,
        requested_location_id=res.source_location_id,
        require_reserved=release_qty,
    )

    res.remaining_qty -= release_qty
    if res.remaining_qty == ZERO:
        res.status = "RELEASED" if res.quantity == release_qty else "FULFILLED"
    res.version += 1

    item.reserved_qty -= release_qty
    item.available_qty += release_qty
    item.version += 1
    _recompute_item_status(item)

    loc_bal.reserved_qty -= release_qty
    loc_bal.available_qty += release_qty
    loc_bal.version += 1

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="RESERVED",
            destination_bucket="AVAILABLE",
            quantity=release_qty,
            unit=item.unit,
            reason="RESERVATION_RELEASE",
            operation_type="INVENTORY_RESERVATION",
            operation_id=res.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"rel:{payload.idempotency_key}",
            request_hash=req_hash,
            notes=f"Released {release_qty} {item.unit} from {res.code}: {payload.reason.strip()}",
        )
    )
    record_audit_event(
        db,
        action="RESERVATION_RELEASED",
        entity_type="inventory_reservation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=res.id,
        request_id=request_id,
        after_state={
            "reservation_code": res.code,
            "released_qty": str(release_qty),
            "remaining_qty": str(res.remaining_qty),
            "status": res.status,
            "reason": payload.reason.strip(),
        },
    )
    db.commit()
    return _reservation_dto(db, res)


# ---------------------------------------------------------------------------
# 3. Expire Overdue Reservations (idempotent, auditable)
# ---------------------------------------------------------------------------


def expire_overdue_reservations(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    request_id: str | None,
) -> ExpireReservationsResponse:
    now = utc_now()
    # Canonical lock order: peek overdue IDs sorted by (batch_id, item_id, res_id),
    # then lock each inside a savepoint as Batch -> Item -> Reservation (SKIP LOCKED) -> LocBal.
    candidates = db.execute(
        select(
            InventoryReservation.id,
            InventoryReservation.material_item_id,
            MaterialItem.batch_id,
        )
        .join(MaterialItem, MaterialItem.id == InventoryReservation.material_item_id)
        .where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.status.in_(["ACTIVE", "PARTIALLY_FULFILLED"]),
            InventoryReservation.remaining_qty > ZERO,
            InventoryReservation.expires_at.is_not(None),
            InventoryReservation.expires_at <= now,
        )
        .order_by(
            MaterialItem.batch_id.asc(),
            InventoryReservation.material_item_id.asc(),
            InventoryReservation.id.asc(),
        )
    ).all()

    codes: list[str] = []
    totals: dict[str, Decimal] = {}
    for res_id, item_id, _batch_id in candidates:
        with db.begin_nested():
            try:
                item, _ = _lock_item_and_batch(db, org_id, item_id)
            except AuthError:
                continue
            res = db.scalar(
                select(InventoryReservation)
                .where(
                    InventoryReservation.org_id == org_id,
                    InventoryReservation.id == res_id,
                    InventoryReservation.status.in_(["ACTIVE", "PARTIALLY_FULFILLED"]),
                    InventoryReservation.remaining_qty > ZERO,
                    InventoryReservation.expires_at.is_not(None),
                    InventoryReservation.expires_at <= now,
                )
                .with_for_update(skip_locked=True)
            )
            if res is None:
                continue
            release_qty = res.remaining_qty
            if item.reserved_qty < release_qty:
                continue
            loc_bal = _resolve_source_location_balance(
                db,
                org_id=org_id,
                item=item,
                requested_location_id=res.source_location_id,
                require_reserved=release_qty,
            )
            res.remaining_qty = ZERO
            res.status = "EXPIRED"
            res.version += 1

            item.reserved_qty -= release_qty
            item.available_qty += release_qty
            item.version += 1
            _recompute_item_status(item)

            loc_bal.reserved_qty -= release_qty
            loc_bal.available_qty += release_qty
            loc_bal.version += 1

            db.add(
                StockLedgerEntry(
                    org_id=org_id,
                    tx_group_id=uuid.uuid4(),
                    material_item_id=item.id,
                    source_bucket="RESERVED",
                    destination_bucket="AVAILABLE",
                    quantity=release_qty,
                    unit=item.unit,
                    reason="RESERVATION_RELEASE",
                    operation_type="RESERVATION_EXPIRY",
                    operation_id=res.id,
                    actor_user_id=actor_user_id,
                    idempotency_key=f"exp:{res.id}:{res.version}",
                    notes=f"Expired reservation {res.code} automatically released.",
                )
            )
            record_audit_event(
                db,
                action="RESERVATION_EXPIRED",
                entity_type="inventory_reservation",
                org_id=org_id,
                actor_user_id=actor_user_id,
                entity_id=res.id,
                request_id=request_id,
                after_state={"reservation_code": res.code, "released_qty": str(release_qty)},
            )
            codes.append(res.code)
            totals[item.unit] = totals.get(item.unit, ZERO) + release_qty

    db.commit()
    return ExpireReservationsResponse(
        expired_count=len(codes),
        expired_reservation_codes=codes,
        released_total_by_unit={u: str(v) for u, v in totals.items()},
    )


# ---------------------------------------------------------------------------
# 4. Issue Material (from active reservation OR direct available stock)
# ---------------------------------------------------------------------------


def issue_material(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: IssueMaterialRequest,
    request_id: str | None,
) -> MaterialIssueDTO:
    req_hash = _tx_hash(
        "issue",
        {
            "material_item_id": str(payload.material_item_id),
            "reservation_id": str(payload.reservation_id) if payload.reservation_id else None,
            "source_location_id": (
                str(payload.source_location_id) if payload.source_location_id else None
            ),
            "quantity": _dec_key(payload.quantity),
            "production_ref": payload.production_ref.strip(),
            "department": payload.department.strip() if payload.department else None,
            "recipient_name": payload.recipient_name.strip(),
            "issue_date": payload.issue_date.isoformat(),
            "notes": payload.notes.strip() if payload.notes else None,
        },
    )
    existing = db.scalar(
        select(MaterialIssue).where(
            MaterialIssue.org_id == org_id,
            MaterialIssue.idempotency_key == payload.idempotency_key,
        )
    )
    if existing is not None:
        _assert_same_request_hash(existing.request_hash, req_hash, "issue")
        return _issue_dto(db, existing, replayed=True)

    item, batch = _lock_item_and_batch(db, org_id, payload.material_item_id)
    _check_version(item.version, payload.expected_version, "Material item")
    _validate_quantity_for_item(item, payload.quantity)
    # CRITICAL: always re-verify quality disposition even when issuing against a reservation!
    _ensure_production_eligible(db, org_id, item, batch)

    res: InventoryReservation | None = None
    if payload.reservation_id is not None:
        res = db.scalar(
            select(InventoryReservation)
            .where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == payload.reservation_id,
            )
            .with_for_update()
        )
        if res is None or res.material_item_id != item.id:
            raise AuthError(404, "RESERVATION_NOT_FOUND", "Matching reservation not found.")
        if res.status not in {"ACTIVE", "PARTIALLY_FULFILLED"}:
            raise AuthError(
                409,
                "RESERVATION_INVALID_STATUS",
                f"Reservation {res.code} is {res.status} and cannot be issued against.",
            )
        if res.expires_at is not None and res.expires_at <= utc_now():
            raise AuthError(
                409,
                "RESERVATION_EXPIRED",
                f"Reservation {res.code} has expired and cannot be fulfilled.",
            )
        if payload.quantity > res.remaining_qty:
            raise AuthError(
                409,
                "EXCEEDS_REMAINING_RESERVATION",
                f"Only {res.remaining_qty} {item.unit} remains reserved on {res.code}.",
            )
        if item.reserved_qty < payload.quantity:
            raise AuthError(
                409,
                "INSUFFICIENT_RESERVED_STOCK",
                f"Only {item.reserved_qty} {item.unit} is currently reserved.",
            )
        loc_bal = _resolve_source_location_balance(
            db,
            org_id=org_id,
            item=item,
            requested_location_id=res.source_location_id,
            require_reserved=payload.quantity,
        )
        source_bucket = "RESERVED"
        res.remaining_qty -= payload.quantity
        res.status = "FULFILLED" if res.remaining_qty == ZERO else "PARTIALLY_FULFILLED"
        res.version += 1
        item.reserved_qty -= payload.quantity
        loc_bal.reserved_qty -= payload.quantity
    else:
        if item.available_qty < payload.quantity:
            if item.issued_qty > ZERO and item.tracking_mode == TrackingMode.SERIALIZED.value:
                raise AuthError(409, "ALREADY_ISSUED", "Material has already been issued.")
            raise AuthError(
                409,
                "INSUFFICIENT_AVAILABLE_STOCK",
                f"Only {item.available_qty} {item.unit} is available.",
            )
        loc_bal = _resolve_source_location_balance(
            db,
            org_id=org_id,
            item=item,
            requested_location_id=payload.source_location_id,
            require_available=payload.quantity,
        )
        source_bucket = "AVAILABLE"
        item.available_qty -= payload.quantity
        loc_bal.available_qty -= payload.quantity

    item.issued_qty += payload.quantity
    item.version += 1
    _recompute_item_status(item)
    loc_bal.version += 1

    code = allocate_code(db, org_id=org_id, entity_key="issue")
    iss = MaterialIssue(
        org_id=org_id,
        code=code,
        material_item_id=item.id,
        reservation_id=res.id if res else None,
        source_location_id=loc_bal.storage_location_id,
        quantity=payload.quantity,
        returned_qty=ZERO,
        unit=item.unit,
        production_ref=payload.production_ref.strip(),
        department=payload.department.strip() if payload.department else None,
        recipient_name=payload.recipient_name.strip(),
        issue_date=payload.issue_date,
        issued_by_user_id=actor_user_id,
        status="OPEN",
        notes=payload.notes.strip() if payload.notes else None,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(iss)
    db.flush()

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket=source_bucket,
            destination_bucket="ISSUED",
            quantity=payload.quantity,
            unit=item.unit,
            reason="ISSUE",
            operation_type="MATERIAL_ISSUE",
            operation_id=iss.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"iss:{payload.idempotency_key}",
            notes=f"Issued {code} to {iss.recipient_name} ({iss.production_ref})",
        )
    )
    record_audit_event(
        db,
        action="MATERIAL_ISSUED",
        entity_type="material_issue",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=iss.id,
        request_id=request_id,
        after_state={
            "issue_code": code,
            "material_code": item.code,
            "source_bucket": source_bucket,
            "quantity": str(payload.quantity),
            "recipient_name": iss.recipient_name,
            "production_ref": iss.production_ref,
        },
    )
    db.commit()
    return _issue_dto(db, iss)


# ---------------------------------------------------------------------------
# 5. Return Material
# ---------------------------------------------------------------------------


def return_material(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: ReturnMaterialRequest,
    request_id: str | None,
) -> MaterialReturnDTO:
    req_hash = _tx_hash(
        "return",
        {
            "issue_id": str(payload.issue_id),
            "quantity": _dec_key(payload.quantity),
            "reason": payload.reason.strip(),
            "condition": payload.condition.strip(),
            "destination_warehouse_id": str(payload.destination_warehouse_id),
            "destination_location_id": str(payload.destination_location_id),
            "requires_inspection": payload.requires_inspection,
        },
    )
    existing = db.scalar(
        select(MaterialReturn).where(
            MaterialReturn.org_id == org_id,
            MaterialReturn.idempotency_key == payload.idempotency_key,
        )
    )
    if existing is not None:
        _assert_same_request_hash(existing.request_hash, req_hash, "return")
        return _return_dto(db, existing, replayed=True)

    # Canonical lock order: Batch -> Item -> MaterialIssue -> LocBal
    peek_item_id = db.scalar(
        select(MaterialIssue.material_item_id).where(
            MaterialIssue.org_id == org_id, MaterialIssue.id == payload.issue_id
        )
    )
    if peek_item_id is None:
        raise AuthError(404, "ISSUE_NOT_FOUND", "Material issue not found.")
    item, _ = _lock_item_and_batch(db, org_id, peek_item_id)

    iss = db.scalar(
        select(MaterialIssue)
        .where(MaterialIssue.org_id == org_id, MaterialIssue.id == payload.issue_id)
        .with_for_update()
    )
    if iss is None:
        raise AuthError(404, "ISSUE_NOT_FOUND", "Material issue not found.")

    _check_version(iss.version, payload.expected_version, "Material issue")
    if iss.status not in {"OPEN", "PARTIALLY_RETURNED"}:
        raise AuthError(
            409,
            "ISSUE_NOT_RETURNABLE",
            f"Issue {iss.code} is {iss.status} and cannot accept returns.",
        )

    outstanding = iss.quantity - iss.returned_qty
    if payload.quantity > outstanding:
        raise AuthError(
            409,
            "EXCEEDS_ISSUED_QTY",
            f"Only {outstanding} {iss.unit} remains outstanding on {iss.code}.",
        )

    _validate_quantity_for_item(item, payload.quantity)

    if item.consumed_by_cutting_qty > ZERO and item.tracking_mode == TrackingMode.SERIALIZED.value:
        raise AuthError(
            409,
            "ALREADY_CONSUMED",
            "This serialized sheet has already been consumed and cannot be returned.",
        )
    if item.issued_qty < payload.quantity:
        raise AuthError(
            409,
            "INSUFFICIENT_ISSUED_STOCK",
            f"Only {item.issued_qty} {item.unit} is currently issued.",
        )

    dst_wh, dst_loc = _validate_active_wh_loc(
        db, org_id, payload.destination_warehouse_id, payload.destination_location_id
    )
    dst_bal = _get_or_create_location_balance(
        db, org_id=org_id, item=item, warehouse_id=dst_wh.id, location_id=dst_loc.id
    )

    iss.returned_qty += payload.quantity
    iss.status = "RETURNED" if iss.returned_qty == iss.quantity else "PARTIALLY_RETURNED"
    iss.version += 1

    item.issued_qty -= payload.quantity
    if item.tracking_mode == TrackingMode.SERIALIZED.value:
        item.warehouse_id = dst_wh.id
        item.storage_location_id = dst_loc.id

    dest_bucket = "QUARANTINED" if payload.requires_inspection else "AVAILABLE"
    if payload.requires_inspection:
        # PROPER QUANTITY-LEVEL QUARANTINE:
        # Keep approved stock (available_qty) completely untouched & usable;
        # isolate returned quantity in QUARANTINED bucket + linked QuarantineLot.
        item.quarantined_qty += payload.quantity
        dst_bal.quarantined_qty += payload.quantity
    else:
        item.available_qty += payload.quantity
        dst_bal.available_qty += payload.quantity

    item.version += 1
    _recompute_item_status(item)
    dst_bal.version += 1

    code = allocate_code(db, org_id=org_id, entity_key="return")
    ret = MaterialReturn(
        org_id=org_id,
        code=code,
        issue_id=iss.id,
        material_item_id=item.id,
        quantity=payload.quantity,
        unit=item.unit,
        reason=payload.reason.strip(),
        condition=payload.condition.strip(),
        destination_warehouse_id=dst_wh.id,
        destination_location_id=dst_loc.id,
        requires_inspection=payload.requires_inspection,
        returned_by_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(ret)
    db.flush()

    if payload.requires_inspection:
        alloc_cost: Decimal | None = None
        if item.total_cost is not None:
            if (
                item.tracking_mode == TrackingMode.SERIALIZED.value
                or payload.quantity == item.original_qty
            ):
                alloc_cost = item.total_cost
            else:
                alloc_cost = (
                    item.total_cost * payload.quantity / item.original_qty
                ).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        qrn_code = allocate_code(db, org_id=org_id, entity_key="quarantine")
        db.add(
            QuarantineLot(
                org_id=org_id,
                code=qrn_code,
                material_item_id=item.id,
                source_return_id=ret.id,
                source_issue_id=iss.id,
                warehouse_id=dst_wh.id,
                storage_location_id=dst_loc.id,
                original_qty=payload.quantity,
                remaining_qty=payload.quantity,
                approved_qty=ZERO,
                rejected_qty=ZERO,
                unit=item.unit,
                allocated_cost_inr=alloc_cost,
                reason=ret.reason,
                condition=ret.condition,
                status="OPEN",
            )
        )

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="ISSUED",
            destination_bucket=dest_bucket,
            quantity=payload.quantity,
            unit=item.unit,
            reason="RETURN",
            operation_type="MATERIAL_RETURN",
            operation_id=ret.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"ret:{payload.idempotency_key}",
            notes=(
                f"Returned {code} from {iss.code} to {dst_loc.code} "
                f"(condition: {ret.condition}, qc_req={ret.requires_inspection})"
            ),
        )
    )
    record_audit_event(
        db,
        action="MATERIAL_RETURNED",
        entity_type="material_return",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=ret.id,
        request_id=request_id,
        after_state={
            "return_code": code,
            "issue_code": iss.code,
            "material_code": item.code,
            "quantity": str(payload.quantity),
            "requires_inspection": payload.requires_inspection,
            "destination_location_code": dst_loc.code,
        },
    )
    db.commit()
    return _return_dto(db, ret)


# ---------------------------------------------------------------------------
# 6. Warehouse / Location Transfer (NO fake bucket changes)
# ---------------------------------------------------------------------------


def transfer_location(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: TransferLocationRequest,
    request_id: str | None,
) -> LocationTransferDTO:
    req_hash = _tx_hash(
        "transfer",
        {
            "material_item_id": str(payload.material_item_id),
            "source_location_id": (
                str(payload.source_location_id) if payload.source_location_id else None
            ),
            "destination_warehouse_id": str(payload.destination_warehouse_id),
            "destination_location_id": str(payload.destination_location_id),
            "quantity": _dec_key(payload.quantity),
            "reason": payload.reason.strip(),
        },
    )
    existing = db.scalar(
        select(LocationTransfer).where(
            LocationTransfer.org_id == org_id,
            LocationTransfer.idempotency_key == payload.idempotency_key,
        )
    )
    if existing is not None:
        _assert_same_request_hash(existing.request_hash, req_hash, "transfer")
        return _transfer_dto(db, existing, replayed=True)

    item, _ = _lock_item_and_batch(db, org_id, payload.material_item_id)
    _check_version(item.version, payload.expected_version, "Material item")
    _validate_quantity_for_item(item, payload.quantity)

    src_loc_id = payload.source_location_id or item.storage_location_id
    if src_loc_id is None:
        raise AuthError(400, "LOCATION_REQUIRED", "Source location is required.")
    if src_loc_id == payload.destination_location_id:
        raise AuthError(
            422,
            "SAME_LOCATION",
            "Source and destination locations must be different.",
        )

    src_loc = db.scalar(
        select(StorageLocation).where(
            StorageLocation.org_id == org_id, StorageLocation.id == src_loc_id
        )
    )
    if src_loc is None:
        raise AuthError(404, "LOCATION_NOT_FOUND", "Source storage location not found.")

    dst_wh, dst_loc = _validate_active_wh_loc(
        db, org_id, payload.destination_warehouse_id, payload.destination_location_id
    )

    src_bal, dst_bal = _lock_two_location_balances(
        db,
        org_id=org_id,
        item=item,
        src_wh_id=src_loc.warehouse_id,
        src_loc_id=src_loc.id,
        dst_wh_id=dst_wh.id,
        dst_loc_id=dst_loc.id,
    )
    if src_bal.available_qty < payload.quantity:
        raise AuthError(
            409,
            "INSUFFICIENT_LOCATION_STOCK",
            f"Only {src_bal.available_qty} {item.unit} available at {src_loc.code}.",
        )

    src_bal.available_qty -= payload.quantity
    src_bal.version += 1
    dst_bal.available_qty += payload.quantity
    dst_bal.version += 1

    # Preserve serialized item identity & update pointer; for partial lot transfers
    # only update the item's primary location pointer if the entire item moved.
    if item.tracking_mode == TrackingMode.SERIALIZED.value or (
        src_bal.available_qty == ZERO
        and src_bal.reserved_qty == ZERO
        and item.available_qty == payload.quantity
    ):
        item.warehouse_id = dst_wh.id
        item.storage_location_id = dst_loc.id
    item.version += 1

    code = allocate_code(db, org_id=org_id, entity_key="transfer")
    trf = LocationTransfer(
        org_id=org_id,
        code=code,
        material_item_id=item.id,
        source_warehouse_id=src_loc.warehouse_id,
        source_location_id=src_loc.id,
        destination_warehouse_id=dst_wh.id,
        destination_location_id=dst_loc.id,
        quantity=payload.quantity,
        unit=item.unit,
        reason=payload.reason.strip(),
        status="COMPLETED",
        transferred_by_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(trf)
    db.flush()

    record_audit_event(
        db,
        action="MATERIAL_TRANSFERRED",
        entity_type="location_transfer",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=trf.id,
        request_id=request_id,
        before_state={"source_location_code": src_loc.code},
        after_state={
            "transfer_code": code,
            "material_code": item.code,
            "quantity": str(payload.quantity),
            "destination_location_code": dst_loc.code,
            "reason": trf.reason,
        },
    )
    db.commit()
    return _transfer_dto(db, trf)


# ---------------------------------------------------------------------------
# 7. Manual Scrap (distinct from cutting waste / reusable remnants)
# ---------------------------------------------------------------------------


def scrap_material(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: ScrapMaterialRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> ScrapRecordDTO:
    req_hash = _tx_hash(
        "scrap",
        {
            "material_item_id": str(payload.material_item_id),
            "source_location_id": (
                str(payload.source_location_id) if payload.source_location_id else None
            ),
            "quantity": _dec_key(payload.quantity),
            "weight_kg": _dec_key(payload.weight_kg),
            "reason_code": payload.reason_code,
            "remarks": payload.remarks.strip(),
        },
    )
    existing = db.scalar(
        select(ScrapRecord).where(
            ScrapRecord.org_id == org_id,
            ScrapRecord.idempotency_key == payload.idempotency_key,
        )
    )
    if existing is not None:
        _assert_same_request_hash(existing.request_hash, req_hash, "scrap")
        return _scrap_dto(db, existing, can_read_financial=can_read_financial, replayed=True)

    item, _ = _lock_item_and_batch(db, org_id, payload.material_item_id)
    _check_version(item.version, payload.expected_version, "Material item")
    _validate_quantity_for_item(item, payload.quantity)

    if item.available_qty < payload.quantity:
        raise AuthError(
            409,
            "INSUFFICIENT_AVAILABLE_STOCK",
            f"Only {item.available_qty} {item.unit} is available to scrap.",
        )

    loc_bal = _resolve_source_location_balance(
        db,
        org_id=org_id,
        item=item,
        requested_location_id=payload.source_location_id,
        require_available=payload.quantity,
    )

    allocated_cost: Decimal | None = None
    if item.total_cost is not None:
        if (
            item.tracking_mode == TrackingMode.SERIALIZED.value
            or payload.quantity == item.original_qty
        ):
            allocated_cost = item.total_cost
        else:
            allocated_cost = (
                item.total_cost * payload.quantity / item.original_qty
            ).quantize(TWO_DP, rounding=ROUND_HALF_UP)

    item.available_qty -= payload.quantity
    item.scrapped_qty += payload.quantity
    item.version += 1
    _recompute_item_status(item)

    loc_bal.available_qty -= payload.quantity
    loc_bal.version += 1

    code = allocate_code(db, org_id=org_id, entity_key="scrap")
    scr = ScrapRecord(
        org_id=org_id,
        code=code,
        material_item_id=item.id,
        source_location_id=loc_bal.storage_location_id,
        quantity=payload.quantity,
        unit=item.unit,
        weight_kg=payload.weight_kg,
        reason_code=payload.reason_code,
        remarks=payload.remarks.strip(),
        allocated_cost_inr=allocated_cost,
        scrapped_by_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(scr)
    db.flush()

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="AVAILABLE",
            destination_bucket="SCRAPPED",
            quantity=payload.quantity,
            unit=item.unit,
            reason="SCRAP",
            operation_type="SCRAP_RECORD",
            operation_id=scr.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"scr:{payload.idempotency_key}",
            notes=f"Scrapped {code} ({scr.reason_code}): {scr.remarks}",
        )
    )
    record_audit_event(
        db,
        action="MATERIAL_SCRAPPED",
        entity_type="scrap_record",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=scr.id,
        request_id=request_id,
        after_state={
            "scrap_code": code,
            "material_code": item.code,
            "quantity": str(payload.quantity),
            "reason_code": scr.reason_code,
            "allocated_cost_inr": str(allocated_cost) if allocated_cost is not None else None,
        },
    )
    db.commit()
    return _scrap_dto(db, scr, can_read_financial=can_read_financial)


# ---------------------------------------------------------------------------
# 8. Controlled Transaction Reversals
# ---------------------------------------------------------------------------


def reverse_transaction(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: ReverseTransactionRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> TransactionReversalDTO:
    req_hash = _tx_hash(
        "reverse",
        {
            "target_type": payload.target_type,
            "target_id": str(payload.target_id),
            "reason": payload.reason.strip(),
        },
    )
    by_idemp = db.scalar(
        select(TransactionReversal).where(
            TransactionReversal.org_id == org_id,
            TransactionReversal.idempotency_key == payload.idempotency_key,
        )
    )
    if by_idemp is not None:
        _assert_same_request_hash(by_idemp.request_hash, req_hash, "reversal")
        return _reversal_dto(
            db, by_idemp, can_read_financial=can_read_financial, replayed=True
        )

    already = db.scalar(
        select(TransactionReversal).where(
            TransactionReversal.org_id == org_id,
            TransactionReversal.target_type == payload.target_type,
            TransactionReversal.target_id == payload.target_id,
        )
    )
    if already is not None:
        raise AuthError(
            409,
            "ALREADY_REVERSED",
            f"This {payload.target_type.lower()} was already reversed ({already.code}).",
        )

    restored_cost: Decimal | None = None
    tx_group_id = uuid.uuid4()
    code = allocate_code(db, org_id=org_id, entity_key="reversal")

    if payload.target_type == "RESERVATION":
        peek_item_id = db.scalar(
            select(InventoryReservation.material_item_id).where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == payload.target_id,
            )
        )
        if peek_item_id is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Reservation not found.")
        item, _ = _lock_item_and_batch(db, org_id, peek_item_id)
        res = db.scalar(
            select(InventoryReservation)
            .where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == payload.target_id,
            )
            .with_for_update()
        )
        if res is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Reservation not found.")
        if res.status != "ACTIVE" or res.remaining_qty != res.quantity:
            raise AuthError(
                409,
                "REVERSAL_BLOCKED",
                "Reservation cannot be reversed because part or all of it has already "
                "been issued or released.",
            )
        if item.consumed_by_cutting_qty > ZERO:
            raise AuthError(
                409, "REVERSAL_BLOCKED", "Material has already been consumed by cutting."
            )
        loc_bal = _resolve_source_location_balance(
            db,
            org_id=org_id,
            item=item,
            requested_location_id=res.source_location_id,
            require_reserved=res.quantity,
        )
        orig_ledger = db.scalar(
            select(StockLedgerEntry).where(
                StockLedgerEntry.org_id == org_id,
                StockLedgerEntry.operation_id == res.id,
                StockLedgerEntry.reason == "RESERVATION",
            )
        )
        res.remaining_qty = ZERO
        res.status = "CANCELLED"
        res.version += 1

        item.reserved_qty -= res.quantity
        item.available_qty += res.quantity
        item.version += 1
        _recompute_item_status(item)

        loc_bal.reserved_qty -= res.quantity
        loc_bal.available_qty += res.quantity
        loc_bal.version += 1

        db.add(
            StockLedgerEntry(
                org_id=org_id,
                tx_group_id=tx_group_id,
                material_item_id=item.id,
                source_bucket="RESERVED",
                destination_bucket="AVAILABLE",
                quantity=res.quantity,
                unit=item.unit,
                reason="REVERSAL",
                operation_type="TRANSACTION_REVERSAL",
                operation_id=res.id,
                reversal_of_id=orig_ledger.id if orig_ledger else None,
                actor_user_id=actor_user_id,
                idempotency_key=f"rev:{payload.idempotency_key}",
                notes=f"Reversal {code} of reservation {res.code}: {payload.reason.strip()}",
            )
        )

    elif payload.target_type == "ISSUE":
        peek_item_id = db.scalar(
            select(MaterialIssue.material_item_id).where(
                MaterialIssue.org_id == org_id, MaterialIssue.id == payload.target_id
            )
        )
        if peek_item_id is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Material issue not found.")
        item, _ = _lock_item_and_batch(db, org_id, peek_item_id)
        iss = db.scalar(
            select(MaterialIssue)
            .where(MaterialIssue.org_id == org_id, MaterialIssue.id == payload.target_id)
            .with_for_update()
        )
        if iss is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Material issue not found.")
        if iss.status != "OPEN" or iss.returned_qty > ZERO:
            raise AuthError(
                409,
                "REVERSAL_BLOCKED",
                "Issue cannot be reversed because returns already exist or it is not OPEN.",
            )
        if (
            item.consumed_by_cutting_qty > ZERO
            and item.tracking_mode == TrackingMode.SERIALIZED.value
        ):
            raise AuthError(
                409, "REVERSAL_BLOCKED", "Material has already been consumed by cutting."
            )
        if item.issued_qty < iss.quantity:
            raise AuthError(
                409, "REVERSAL_BLOCKED", "Insufficient issued stock remaining to reverse."
            )
        loc_bal = _resolve_source_location_balance(
            db,
            org_id=org_id,
            item=item,
            requested_location_id=iss.source_location_id,
        )
        orig_ledger = db.scalar(
            select(StockLedgerEntry).where(
                StockLedgerEntry.org_id == org_id,
                StockLedgerEntry.operation_id == iss.id,
                StockLedgerEntry.reason == "ISSUE",
            )
        )
        iss.status = "REVERSED"
        iss.version += 1

        item.issued_qty -= iss.quantity
        item.available_qty += iss.quantity
        item.version += 1
        _recompute_item_status(item)

        loc_bal.available_qty += iss.quantity
        loc_bal.version += 1

        db.add(
            StockLedgerEntry(
                org_id=org_id,
                tx_group_id=tx_group_id,
                material_item_id=item.id,
                source_bucket="ISSUED",
                destination_bucket="AVAILABLE",
                quantity=iss.quantity,
                unit=item.unit,
                reason="REVERSAL",
                operation_type="TRANSACTION_REVERSAL",
                operation_id=iss.id,
                reversal_of_id=orig_ledger.id if orig_ledger else None,
                actor_user_id=actor_user_id,
                idempotency_key=f"rev:{payload.idempotency_key}",
                notes=f"Reversal {code} of issue {iss.code}: {payload.reason.strip()}",
            )
        )

    elif payload.target_type == "TRANSFER":
        peek_item_id = db.scalar(
            select(LocationTransfer.material_item_id).where(
                LocationTransfer.org_id == org_id, LocationTransfer.id == payload.target_id
            )
        )
        if peek_item_id is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Location transfer not found.")
        item, _ = _lock_item_and_batch(db, org_id, peek_item_id)
        trf = db.scalar(
            select(LocationTransfer)
            .where(LocationTransfer.org_id == org_id, LocationTransfer.id == payload.target_id)
            .with_for_update()
        )
        if trf is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Location transfer not found.")
        if trf.status != "COMPLETED":
            raise AuthError(409, "REVERSAL_BLOCKED", "Transfer is not in COMPLETED state.")
        dst_bal, src_bal = _lock_two_location_balances(
            db,
            org_id=org_id,
            item=item,
            src_wh_id=trf.destination_warehouse_id,
            src_loc_id=trf.destination_location_id,
            dst_wh_id=trf.source_warehouse_id,
            dst_loc_id=trf.source_location_id,
        )
        if dst_bal.available_qty < trf.quantity:
            raise AuthError(
                409,
                "REVERSAL_BLOCKED",
                "Destination location no longer holds the transferred available quantity.",
            )
        dst_bal.available_qty -= trf.quantity
        dst_bal.version += 1
        src_bal.available_qty += trf.quantity
        src_bal.version += 1
        if item.tracking_mode == TrackingMode.SERIALIZED.value:
            item.warehouse_id = trf.source_warehouse_id
            item.storage_location_id = trf.source_location_id
        elif (
            item.warehouse_id == trf.destination_warehouse_id
            and item.storage_location_id == trf.destination_location_id
            and dst_bal.available_qty == ZERO
        ):
            item.warehouse_id = trf.source_warehouse_id
            item.storage_location_id = trf.source_location_id
        item.version += 1
        trf.status = "REVERSED"

    elif payload.target_type == "SCRAP":
        peek_item_id = db.scalar(
            select(ScrapRecord.material_item_id).where(
                ScrapRecord.org_id == org_id, ScrapRecord.id == payload.target_id
            )
        )
        if peek_item_id is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Scrap record not found.")
        item, _ = _lock_item_and_batch(db, org_id, peek_item_id)
        scr = db.scalar(
            select(ScrapRecord)
            .where(ScrapRecord.org_id == org_id, ScrapRecord.id == payload.target_id)
            .with_for_update()
        )
        if scr is None:
            raise AuthError(404, "TARGET_NOT_FOUND", "Scrap record not found.")
        if item.scrapped_qty < scr.quantity:
            raise AuthError(409, "REVERSAL_BLOCKED", "Insufficient scrapped quantity to restore.")
        loc_bal = _resolve_source_location_balance(
            db,
            org_id=org_id,
            item=item,
            requested_location_id=scr.source_location_id or item.storage_location_id,
        )
        orig_ledger = db.scalar(
            select(StockLedgerEntry).where(
                StockLedgerEntry.org_id == org_id,
                StockLedgerEntry.operation_id == scr.id,
                StockLedgerEntry.reason == "SCRAP",
            )
        )
        if orig_ledger is None or orig_ledger.source_bucket not in {
            "AVAILABLE",
            "REJECTED",
            "QUARANTINED",
        }:
            raise AuthError(
                409,
                "REVERSAL_BLOCKED",
                "Cannot safely reverse scrap without a verifiable source stock bucket.",
            )
        restore_bucket = orig_ledger.source_bucket
        item.scrapped_qty -= scr.quantity
        if restore_bucket == "AVAILABLE":
            item.available_qty += scr.quantity
            loc_bal.available_qty += scr.quantity
        elif restore_bucket == "REJECTED":
            item.rejected_qty += scr.quantity
            loc_bal.rejected_qty += scr.quantity
        else:
            item.quarantined_qty += scr.quantity
            loc_bal.quarantined_qty += scr.quantity
        item.version += 1
        _recompute_item_status(item)

        loc_bal.version += 1
        restored_cost = scr.allocated_cost_inr

        db.add(
            StockLedgerEntry(
                org_id=org_id,
                tx_group_id=tx_group_id,
                material_item_id=item.id,
                source_bucket="SCRAPPED",
                destination_bucket=restore_bucket,
                quantity=scr.quantity,
                unit=item.unit,
                reason="REVERSAL",
                operation_type="TRANSACTION_REVERSAL",
                operation_id=scr.id,
                reversal_of_id=orig_ledger.id,
                actor_user_id=actor_user_id,
                idempotency_key=f"rev:{payload.idempotency_key}",
                notes=(
                    f"Reversal {code} of scrap {scr.code} back to {restore_bucket}: "
                    f"{payload.reason.strip()}"
                ),
            )
        )

    rev = TransactionReversal(
        org_id=org_id,
        code=code,
        target_type=payload.target_type,
        target_id=payload.target_id,
        reason=payload.reason.strip(),
        restored_cost_inr=restored_cost,
        reversed_by_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(rev)
    db.flush()

    record_audit_event(
        db,
        action="TRANSACTION_REVERSED",
        entity_type="transaction_reversal",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=rev.id,
        request_id=request_id,
        after_state={
            "reversal_code": code,
            "target_type": payload.target_type,
            "target_id": str(payload.target_id),
            "reason": rev.reason,
            "restored_cost_inr": str(restored_cost) if restored_cost is not None else None,
        },
    )
    db.commit()
    return _reversal_dto(db, rev, can_read_financial=can_read_financial)


# ---------------------------------------------------------------------------
# 9. Minimal Quality Disposition / Append-only Inspection
# ---------------------------------------------------------------------------


def record_inspection(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_name: str,
    payload: RecordInspectionRequest,
    material_item_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
    request_id: str | None,
) -> InspectionDTO:
    if (material_item_id is None) == (batch_id is None):
        raise AuthError(422, "INVALID_TARGET", "Provide exactly one item or batch target.")

    result_str, new_disp = _DECISION_TO_RESULT_AND_DISPOSITION[payload.decision]
    if material_item_id is not None:
        item, _ = _lock_item_and_batch(db, org_id, material_item_id)
        old_disp = item.quality_disposition
        item.quality_disposition = new_disp
        item.version += 1
        target_label = f"item:{item.code}"
        entity_id = item.id
    else:
        assert batch_id is not None
        batch = db.scalar(
            select(MaterialBatch)
            .where(MaterialBatch.org_id == org_id, MaterialBatch.id == batch_id)
            .with_for_update()
        )
        if batch is None:
            raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
        if batch.is_archived:
            raise AuthError(
                409, "BATCH_ARCHIVED", "Archived batches cannot receive new inspections."
            )
        old_disp = batch.quality_disposition
        batch.quality_disposition = new_disp
        target_label = f"batch:{batch.code}"
        entity_id = batch.id

    if payload.supersedes_inspection_id is not None:
        sup = db.scalar(
            select(Inspection).where(
                Inspection.org_id == org_id,
                Inspection.id == payload.supersedes_inspection_id,
            )
        )
        if sup is None:
            raise AuthError(
                404, "SUPERSEDED_INSPECTION_NOT_FOUND", "Superseded inspection not found."
            )
        if (
            sup.material_item_id != material_item_id
            or sup.batch_id != batch_id
        ):
            raise AuthError(
                422,
                "SUPERSEDE_TARGET_MISMATCH",
                "Superseding inspection must reference the exact same target.",
            )

    code = allocate_code(db, org_id=org_id, entity_key="inspection")
    ins = Inspection(
        org_id=org_id,
        code=code,
        batch_id=batch_id,
        material_item_id=material_item_id,
        inspector_user_id=actor_user_id,
        inspector_name=actor_name,
        inspection_date=payload.inspection_date,
        inspection_type=payload.inspection_type,
        result=result_str,
        measurements=payload.measurements,
        remarks=payload.remarks.strip() if payload.remarks else None,
        supersedes_inspection_id=payload.supersedes_inspection_id,
    )
    db.add(ins)
    db.flush()

    record_audit_event(
        db,
        action="QUALITY_INSPECTION_RECORDED",
        entity_type="inspection",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=ins.id,
        request_id=request_id,
        before_state={"target": target_label, "quality_disposition": old_disp},
        after_state={
            "inspection_code": code,
            "target": target_label,
            "target_id": str(entity_id),
            "decision": payload.decision,
            "quality_disposition": new_disp,
            "inspection_type": payload.inspection_type,
        },
    )
    db.commit()
    return InspectionDTO(
        id=ins.id,
        code=ins.code,
        batch_id=ins.batch_id,
        material_item_id=ins.material_item_id,
        inspector_user_id=ins.inspector_user_id,
        inspector_name=ins.inspector_name,
        inspection_date=ins.inspection_date.isoformat(),
        inspection_type=ins.inspection_type,
        result=ins.result,
        resulting_disposition=new_disp,
        measurements=ins.measurements,
        remarks=ins.remarks,
        supersedes_inspection_id=ins.supersedes_inspection_id,
        recorded_at=ins.recorded_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# 10. Quarantine Lot Resolution & Multi-Worker Auto Expiry
# ---------------------------------------------------------------------------


def quarantine_lot_dto(
    db: Session,
    ql: QuarantineLot,
    *,
    can_read_financial: bool,
    replayed: bool = False,
) -> QuarantineLotDTO:
    item = db.get(MaterialItem, ql.material_item_id)
    batch = db.get(MaterialBatch, item.batch_id) if item else None
    return QuarantineLotDTO(
        id=ql.id,
        code=ql.code,
        material_item_id=ql.material_item_id,
        material_code=item.code if item else "",
        batch_code=batch.code if batch else "",
        source_return_id=ql.source_return_id,
        source_issue_id=ql.source_issue_id,
        source_assignment_id=ql.source_assignment_id,
        warehouse_id=ql.warehouse_id,
        warehouse_name=_wh_name(db, ql.warehouse_id) or "",
        storage_location_id=ql.storage_location_id,
        storage_location_code=_loc_code(db, ql.storage_location_id) or "",
        original_qty=str(ql.original_qty),
        remaining_qty=str(ql.remaining_qty),
        approved_qty=str(ql.approved_qty),
        rejected_qty=str(ql.rejected_qty),
        unit=ql.unit,
        allocated_cost_inr=(
            str(ql.allocated_cost_inr)
            if (can_read_financial and ql.allocated_cost_inr is not None)
            else None
        ),
        reason=ql.reason,
        condition=ql.condition,
        status=ql.status,
        resolved_by_name=_user_name(db, ql.resolved_by_user_id),
        resolved_at=ql.resolved_at.isoformat() if ql.resolved_at else None,
        created_at=ql.created_at.isoformat(),
        version=ql.version,
        replayed=replayed,
    )


def _quarantine_request_hash(
    quarantine_lot_id: uuid.UUID, payload: ResolveQuarantineRequest
) -> str:
    canonical = json.dumps(
        {
            "quarantine_lot_id": str(quarantine_lot_id),
            "decision": payload.decision,
            "disposition_action": payload.disposition_action,
            "quantity": format(payload.quantity.normalize(), "f"),
            "remarks": payload.remarks.strip(),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_quarantine_lot(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    actor_name: str,
    quarantine_lot_id: uuid.UUID,
    payload: ResolveQuarantineRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> QuarantineLotDTO:
    req_hash = _quarantine_request_hash(quarantine_lot_id, payload)

    # CRITICAL: check append-only quarantine_resolutions BEFORE version or closed-lot checks
    # so retries of an already-completed resolution return the original result cleanly!
    prior_res = db.scalar(
        select(QuarantineResolution).where(
            QuarantineResolution.org_id == org_id,
            QuarantineResolution.idempotency_key == payload.idempotency_key,
        )
    )
    if prior_res is not None:
        if (
            prior_res.quarantine_lot_id != quarantine_lot_id
            or prior_res.request_hash != req_hash
        ):
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "This idempotency key was already used for a different quarantine resolution.",
            )
        replayed_ql = db.scalar(
            select(QuarantineLot).where(
                QuarantineLot.org_id == org_id, QuarantineLot.id == quarantine_lot_id
            )
        )
        if replayed_ql is None:
            raise AuthError(404, "QUARANTINE_NOT_FOUND", "Quarantine lot not found.")
        return quarantine_lot_dto(
            db, replayed_ql, can_read_financial=can_read_financial, replayed=True
        )

    org = db.get(Organization, org_id)
    # Canonical lock order: Batch -> Item -> QuarantineLot -> LocBal
    peek_item_id = db.scalar(
        select(QuarantineLot.material_item_id).where(
            QuarantineLot.org_id == org_id, QuarantineLot.id == quarantine_lot_id
        )
    )
    if peek_item_id is None:
        raise AuthError(404, "QUARANTINE_NOT_FOUND", "Quarantine lot not found.")
    item, _ = _lock_item_and_batch(db, org_id, peek_item_id)

    ql = db.scalar(
        select(QuarantineLot)
        .where(QuarantineLot.org_id == org_id, QuarantineLot.id == quarantine_lot_id)
        .with_for_update()
    )
    if ql is None:
        raise AuthError(404, "QUARANTINE_NOT_FOUND", "Quarantine lot not found.")

    _check_version(ql.version, payload.expected_version, "Quarantine lot")
    if ql.status not in {"OPEN", "PARTIALLY_RESOLVED"} or ql.remaining_qty <= ZERO:
        raise AuthError(
            409, "QUARANTINE_CLOSED", f"Quarantine lot {ql.code} is already {ql.status}."
        )

    _validate_quantity_for_item(item, payload.quantity)
    if payload.quantity > ql.remaining_qty:
        raise AuthError(
            409,
            "EXCEEDS_QUARANTINE_QTY",
            f"Only {ql.remaining_qty} {ql.unit} remains quarantined in {ql.code}.",
        )
    if item.quarantined_qty < payload.quantity:
        raise AuthError(
            409, "INSUFFICIENT_QUARANTINED_STOCK", "Item quarantined balance is too low."
        )

    loc_bal = _get_or_create_location_balance(
        db,
        org_id=org_id,
        item=item,
        warehouse_id=ql.warehouse_id,
        location_id=ql.storage_location_id,
    )
    if loc_bal.quarantined_qty < payload.quantity:
        raise AuthError(
            409, "INSUFFICIENT_LOCATION_QUARANTINE", "Location quarantined balance is too low."
        )

    # Exact minor-unit cost allocation with residual absorption on final resolution
    res_cost: Decimal | None = None
    if ql.allocated_cost_inr is not None:
        prior_cost_sum = Decimal(
            db.scalar(
                select(
                    func.coalesce(func.sum(QuarantineResolution.allocated_cost_inr), ZERO)
                ).where(
                    QuarantineResolution.org_id == org_id,
                    QuarantineResolution.quarantine_lot_id == ql.id,
                )
            )
            or ZERO
        )
        remaining_cost = max(ZERO, ql.allocated_cost_inr - prior_cost_sum)
        if ql.remaining_qty == payload.quantity:
            res_cost = remaining_cost.quantize(TWO_DP, rounding=ROUND_HALF_UP)
        else:
            raw_share = (ql.allocated_cost_inr * payload.quantity / ql.original_qty).quantize(
                TWO_DP, rounding=ROUND_HALF_UP
            )
            res_cost = min(remaining_cost, raw_share)

    now = utc_now()
    ql.remaining_qty -= payload.quantity
    item.quarantined_qty -= payload.quantity
    loc_bal.quarantined_qty -= payload.quantity

    disposition_action: str | None = None
    if payload.decision == "APPROVE":
        ql.approved_qty += payload.quantity
        item.available_qty += payload.quantity
        loc_bal.available_qty += payload.quantity
        dest_bucket = "AVAILABLE"
        ins_result = "PASS"
        audit_action = "QUARANTINE_APPROVED"
    else:
        # SEPARATE QUALITY REJECTION FROM SCRAP:
        # Move QUARANTINED -> REJECTED without automatic ScrapRecord or financial write-off.
        disposition_action = payload.disposition_action or "REMAIN_ON_HOLD"
        ql.rejected_qty += payload.quantity
        item.rejected_qty += payload.quantity
        loc_bal.rejected_qty += payload.quantity
        dest_bucket = "REJECTED"
        ins_result = "FAIL"
        audit_action = "QUARANTINE_REJECTED"

    if ql.remaining_qty == ZERO:
        if ql.approved_qty > ZERO and ql.rejected_qty > ZERO:
            ql.status = "MIXED"
        elif ql.approved_qty == ZERO:
            ql.status = "REJECTED"
        else:
            ql.status = "APPROVED"
    else:
        ql.status = "PARTIALLY_RESOLVED"
    ql.resolved_by_user_id = actor_user_id
    ql.resolved_at = now
    ql.version += 1

    item.version += 1
    _recompute_item_status(item)
    loc_bal.version += 1

    db.add(
        QuarantineResolution(
            org_id=org_id,
            quarantine_lot_id=ql.id,
            decision=payload.decision,
            disposition_action=disposition_action,
            quantity=payload.quantity,
            unit=ql.unit,
            allocated_cost_inr=res_cost,
            remarks=payload.remarks.strip(),
            idempotency_key=payload.idempotency_key,
            request_hash=req_hash,
            resolved_by_user_id=actor_user_id,
            resolved_at=now,
        )
    )

    ins_code = allocate_code(db, org_id=org_id, entity_key="inspection")
    db.add(
        Inspection(
            org_id=org_id,
            code=ins_code,
            material_item_id=item.id,
            quarantine_lot_id=ql.id,
            inspector_user_id=actor_user_id,
            inspector_name=actor_name,
            inspection_date=factory_today(org.timezone if org else "Asia/Kolkata", now_utc=now),
            inspection_type="RETURN_INSPECTION",
            result=ins_result,
            evaluation_status=ins_result,
            remarks=(
                f"Quarantine {ql.code} ({payload.decision}"
                + (f" / {disposition_action}" if disposition_action else "")
                + f", {payload.quantity} {ql.unit}): {payload.remarks.strip()}"
            ),
        )
    )
    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="QUARANTINED",
            destination_bucket=dest_bucket,
            quantity=payload.quantity,
            unit=item.unit,
            reason="QC_DISPOSITION",
            operation_type="QUARANTINE_RESOLUTION",
            operation_id=ql.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"qrn:{payload.idempotency_key}",
            notes=(
                f"{payload.decision} {payload.quantity} {ql.unit} from {ql.code}"
                + (f" ({disposition_action})" if disposition_action else "")
            ),
        )
    )
    record_audit_event(
        db,
        action=audit_action,
        entity_type="quarantine_lot",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=ql.id,
        request_id=request_id,
        after_state={
            "quarantine_code": ql.code,
            "decision": payload.decision,
            "disposition_action": disposition_action,
            "quantity": str(payload.quantity),
            "remaining_qty": str(ql.remaining_qty),
            "allocated_cost_inr": str(res_cost) if res_cost is not None else None,
            "status": ql.status,
        },
    )
    db.commit()
    return quarantine_lot_dto(db, ql, can_read_financial=can_read_financial)


def scrap_from_rejected(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: ScrapFromRejectedRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> ScrapRecordDTO:
    """Explicit authorized disposal of quality-rejected material (REJECTED -> SCRAPPED)."""
    req_hash = _tx_hash(
        "scrap_from_rejected",
        {
            "material_item_id": str(payload.material_item_id),
            "source_location_id": (
                str(payload.source_location_id) if payload.source_location_id else None
            ),
            "quantity": _dec_key(payload.quantity),
            "weight_kg": _dec_key(payload.weight_kg),
            "remarks": payload.remarks.strip(),
        },
    )
    existing = db.scalar(
        select(ScrapRecord).where(
            ScrapRecord.org_id == org_id,
            ScrapRecord.idempotency_key == payload.idempotency_key,
        )
    )
    if existing is not None:
        _assert_same_request_hash(existing.request_hash, req_hash, "scrap-from-rejected")
        return _scrap_dto(db, existing, can_read_financial=can_read_financial, replayed=True)

    item, _ = _lock_item_and_batch(db, org_id, payload.material_item_id)
    _check_version(item.version, payload.expected_version, "Material item")
    _validate_quantity_for_item(item, payload.quantity)

    if item.rejected_qty < payload.quantity:
        raise AuthError(
            409,
            "INSUFFICIENT_REJECTED_STOCK",
            f"Only {item.rejected_qty} {item.unit} is in rejected disposition.",
        )

    loc_id = payload.source_location_id or item.storage_location_id
    if loc_id is None:
        raise AuthError(400, "LOCATION_REQUIRED", "Storage location is required.")
    loc_bal = db.scalar(
        select(MaterialLocationBalance)
        .where(
            MaterialLocationBalance.org_id == org_id,
            MaterialLocationBalance.material_item_id == item.id,
            MaterialLocationBalance.storage_location_id == loc_id,
        )
        .with_for_update()
    )
    if loc_bal is None or loc_bal.rejected_qty < payload.quantity:
        avail_rej = loc_bal.rejected_qty if loc_bal else ZERO
        raise AuthError(
            409,
            "INSUFFICIENT_LOCATION_REJECTED_STOCK",
            f"Only {avail_rej} {item.unit} is rejected at the selected location.",
        )

    allocated_cost: Decimal | None = None
    if item.total_cost is not None:
        if (
            item.tracking_mode == TrackingMode.SERIALIZED.value
            or payload.quantity == item.original_qty
        ):
            allocated_cost = item.total_cost
        else:
            allocated_cost = (
                item.total_cost * payload.quantity / item.original_qty
            ).quantize(TWO_DP, rounding=ROUND_HALF_UP)

    item.rejected_qty -= payload.quantity
    item.scrapped_qty += payload.quantity
    item.version += 1
    _recompute_item_status(item)

    loc_bal.rejected_qty -= payload.quantity
    loc_bal.version += 1

    code = allocate_code(db, org_id=org_id, entity_key="scrap")
    scr = ScrapRecord(
        org_id=org_id,
        code=code,
        material_item_id=item.id,
        source_location_id=loc_bal.storage_location_id,
        quantity=payload.quantity,
        unit=item.unit,
        weight_kg=payload.weight_kg,
        reason_code="QUALITY_REJECTION",
        remarks=payload.remarks.strip(),
        allocated_cost_inr=allocated_cost,
        scrapped_by_user_id=actor_user_id,
        idempotency_key=payload.idempotency_key,
        request_hash=req_hash,
    )
    db.add(scr)
    db.flush()

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=uuid.uuid4(),
            material_item_id=item.id,
            source_bucket="REJECTED",
            destination_bucket="SCRAPPED",
            quantity=payload.quantity,
            unit=item.unit,
            reason="SCRAP",
            operation_type="SCRAP_RECORD",
            operation_id=scr.id,
            actor_user_id=actor_user_id,
            idempotency_key=f"scr-rej:{payload.idempotency_key}",
            notes=f"Authorized scrap {code} from rejected stock: {scr.remarks}",
        )
    )
    record_audit_event(
        db,
        action="REJECTED_MATERIAL_SCRAPPED",
        entity_type="scrap_record",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=scr.id,
        request_id=request_id,
        after_state={
            "scrap_code": code,
            "material_code": item.code,
            "quantity": str(payload.quantity),
            "allocated_cost_inr": str(allocated_cost) if allocated_cost is not None else None,
        },
    )
    db.commit()
    return _scrap_dto(db, scr, can_read_financial=can_read_financial)


def expire_all_orgs_overdue_reservations(session_factory: sessionmaker[Session]) -> int:
    """Multi-worker-safe expiry sweep across all active organizations (system actor=None)."""
    total = 0
    with session_factory() as db:
        org_ids = list(
            db.scalars(select(Organization.id).where(Organization.is_active.is_(True))).all()
        )
    for oid in org_ids:
        with session_factory() as db:
            res = expire_overdue_reservations(
                db, org_id=oid, actor_user_id=None, request_id="scheduler-expiry"
            )
            total += res.expired_count
    return total
