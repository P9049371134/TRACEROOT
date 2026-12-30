"""API endpoints for Phase 1D.2 inventory transactions, QC, ledger, history & reconciliation."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.core.tz import date_bounds_to_utc
from app.models.inventory_ops import (
    InventoryReservation,
    LocationTransfer,
    MaterialIssue,
    MaterialReturn,
    QuarantineLot,
    QuarantineResolution,
    ScrapRecord,
    TransactionReversal,
)
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.organization import User
from app.models.quality import Inspection
from app.schemas.inventory_ops import (
    ExpireReservationsResponse,
    InspectionDTO,
    IssueMaterialRequest,
    LocationTransferDTO,
    MaterialHistoryDTO,
    MaterialIssueDTO,
    MaterialReturnDTO,
    QuarantineLotDTO,
    ReconciliationReportDTO,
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
    StockLedgerEntryDTO,
    TransactionReversalDTO,
    TransferLocationRequest,
)
from app.schemas.master_data import PageResponse
from app.services.auth_service import AuthError
from app.services.inventory_tx_service import (
    _issue_dto,
    _reservation_dto,
    _return_dto,
    _reversal_dto,
    _scrap_dto,
    _transfer_dto,
    expire_overdue_reservations,
    get_effective_quality,
    issue_material,
    location_balance_dtos,
    quarantine_lot_dto,
    record_inspection,
    release_reservation,
    reserve_material,
    resolve_quarantine_lot,
    return_material,
    reverse_transaction,
    scrap_from_rejected,
    scrap_material,
    transfer_location,
)
from app.services.reconciliation_service import run_reconciliation

router = APIRouter(prefix="/inventory", tags=["inventory-transactions"])

_RESULT_TO_DISP_FALLBACK = {
    "PASS": "PASSED",
    "CONDITIONAL": "CONDITIONAL",
    "FAIL": "FAILED",
    "PENDING": "PENDING",
}


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _constraint_name(exc: IntegrityError) -> str | None:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    if name:
        return str(name)
    # Fallback for drivers/indexes where diag.constraint_name may be empty
    msg = str(orig or exc)
    for known in (
        "uq_inv_reservations_org_idemp",
        "uq_mat_issues_org_idemp",
        "uq_mat_returns_org_idemp",
        "uq_loc_transfers_org_idemp",
        "uq_scrap_records_org_idemp",
        "uq_tx_reversals_org_idemp",
        "uq_tx_reversals_target_once",
        "uq_qrn_res_org_idemp",
        "uq_stock_ledger_org_idempotency",
    ):
        if known in msg:
            return known
    return None


def _item_demo_filter(sample_filter: str):
    if sample_filter == "sample":
        return MaterialItem.is_demo.is_(True)
    if sample_filter == "operational":
        return MaterialItem.is_demo.is_(False)
    return None


def _ledger_dto(
    entry: StockLedgerEntry,
    material_code: str,
    batch_code: str,
    actor_name: str | None,
) -> StockLedgerEntryDTO:
    return StockLedgerEntryDTO(
        id=entry.id,
        tx_group_id=entry.tx_group_id,
        material_item_id=entry.material_item_id,
        material_code=material_code,
        batch_code=batch_code,
        source_bucket=entry.source_bucket,
        destination_bucket=entry.destination_bucket,
        quantity=str(entry.quantity),
        unit=entry.unit,
        reason=entry.reason,
        operation_type=entry.operation_type,
        operation_id=entry.operation_id,
        notes=entry.notes,
        actor_user_id=entry.actor_user_id,
        actor_name=actor_name,
        reversal_of_id=entry.reversal_of_id,
        created_at=entry.created_at.isoformat(),
    )


def _inspection_dto(ins: Inspection) -> InspectionDTO:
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
        resulting_disposition=_RESULT_TO_DISP_FALLBACK.get(ins.result, ins.result),
        measurements=ins.measurements,
        remarks=ins.remarks,
        supersedes_inspection_id=ins.supersedes_inspection_id,
        recorded_at=ins.recorded_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------


@router.get("/reservations", response_model=PageResponse[ReservationDTO])
def list_reservations(
    search: str = Query(default=""),
    status: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[ReservationDTO]:
    assert ctx.organization is not None
    q = (
        select(InventoryReservation)
        .join(MaterialItem, MaterialItem.id == InventoryReservation.material_item_id)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .where(InventoryReservation.org_id == ctx.organization.id)
    )
    demo_clause = _item_demo_filter(sample_filter)
    if demo_clause is not None:
        q = q.where(demo_clause)
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                InventoryReservation.code.ilike(pat),
                InventoryReservation.production_ref.ilike(pat),
                MaterialItem.code.ilike(pat),
                MaterialBatch.code.ilike(pat),
            )
        )
    if status.strip():
        q = q.where(InventoryReservation.status == status.strip().upper())
    if material_item_id is not None:
        q = q.where(InventoryReservation.material_item_id == material_item_id)

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(InventoryReservation.reserved_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_reservation_dto(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/reservations", response_model=ReservationDTO, status_code=201)
def create_reservation(
    payload: ReserveMaterialRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.reserve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ReservationDTO:
    assert ctx.organization is not None
    try:
        return reserve_material(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_inv_reservations_org_idemp":
            existing = db.scalar(
                select(InventoryReservation.id).where(
                    InventoryReservation.org_id == ctx.organization.id,
                    InventoryReservation.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return reserve_material(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    request_id=_req_id(request),
                )
        raise


@router.post("/reservations/{reservation_id}/release", response_model=ReservationDTO)
def release_reservation_endpoint(
    reservation_id: uuid.UUID,
    payload: ReleaseReservationRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.release")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ReservationDTO:
    assert ctx.organization is not None
    try:
        return release_reservation(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            reservation_id=reservation_id,
            payload=payload,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_stock_ledger_org_idempotency":
            prior = db.scalar(
                select(StockLedgerEntry.id).where(
                    StockLedgerEntry.org_id == ctx.organization.id,
                    StockLedgerEntry.idempotency_key == f"rel:{payload.idempotency_key}",
                )
            )
            if prior is not None:
                return release_reservation(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    reservation_id=reservation_id,
                    payload=payload,
                    request_id=_req_id(request),
                )
        raise


@router.post("/reservations/expire", response_model=ExpireReservationsResponse)
def expire_reservations_endpoint(
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.release")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ExpireReservationsResponse:
    assert ctx.organization is not None
    return expire_overdue_reservations(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        request_id=_req_id(request),
    )


# ---------------------------------------------------------------------------
# Issues & Returns
# ---------------------------------------------------------------------------


@router.get("/issues", response_model=PageResponse[MaterialIssueDTO])
def list_issues(
    search: str = Query(default=""),
    status: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[MaterialIssueDTO]:
    assert ctx.organization is not None
    q = (
        select(MaterialIssue)
        .join(MaterialItem, MaterialItem.id == MaterialIssue.material_item_id)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .where(MaterialIssue.org_id == ctx.organization.id)
    )
    demo_clause = _item_demo_filter(sample_filter)
    if demo_clause is not None:
        q = q.where(demo_clause)
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                MaterialIssue.code.ilike(pat),
                MaterialIssue.production_ref.ilike(pat),
                MaterialIssue.recipient_name.ilike(pat),
                MaterialItem.code.ilike(pat),
                MaterialBatch.code.ilike(pat),
            )
        )
    if status.strip():
        q = q.where(MaterialIssue.status == status.strip().upper())
    if material_item_id is not None:
        q = q.where(MaterialIssue.material_item_id == material_item_id)

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(MaterialIssue.issued_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_issue_dto(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/issues", response_model=MaterialIssueDTO, status_code=201)
def create_issue(
    payload: IssueMaterialRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.issue")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialIssueDTO:
    assert ctx.organization is not None
    try:
        return issue_material(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_mat_issues_org_idemp":
            existing = db.scalar(
                select(MaterialIssue.id).where(
                    MaterialIssue.org_id == ctx.organization.id,
                    MaterialIssue.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return issue_material(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    request_id=_req_id(request),
                )
        raise


@router.post("/returns", response_model=MaterialReturnDTO, status_code=201)
def create_return(
    payload: ReturnMaterialRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.return")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialReturnDTO:
    assert ctx.organization is not None
    try:
        return return_material(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_mat_returns_org_idemp":
            existing = db.scalar(
                select(MaterialReturn.id).where(
                    MaterialReturn.org_id == ctx.organization.id,
                    MaterialReturn.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return return_material(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    request_id=_req_id(request),
                )
        raise


# ---------------------------------------------------------------------------
# Transfers
# ---------------------------------------------------------------------------


@router.get("/transfers", response_model=PageResponse[LocationTransferDTO])
def list_transfers(
    search: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[LocationTransferDTO]:
    assert ctx.organization is not None
    q = (
        select(LocationTransfer)
        .join(MaterialItem, MaterialItem.id == LocationTransfer.material_item_id)
        .where(LocationTransfer.org_id == ctx.organization.id)
    )
    demo_clause = _item_demo_filter(sample_filter)
    if demo_clause is not None:
        q = q.where(demo_clause)
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                LocationTransfer.code.ilike(pat),
                MaterialItem.code.ilike(pat),
                LocationTransfer.reason.ilike(pat),
            )
        )
    if material_item_id is not None:
        q = q.where(LocationTransfer.material_item_id == material_item_id)

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(LocationTransfer.transferred_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_transfer_dto(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/transfers", response_model=LocationTransferDTO, status_code=201)
def create_transfer(
    payload: TransferLocationRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.transfer")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LocationTransferDTO:
    assert ctx.organization is not None
    try:
        return transfer_location(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_loc_transfers_org_idemp":
            existing = db.scalar(
                select(LocationTransfer.id).where(
                    LocationTransfer.org_id == ctx.organization.id,
                    LocationTransfer.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return transfer_location(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    request_id=_req_id(request),
                )
        raise


# ---------------------------------------------------------------------------
# Manual Scrap
# ---------------------------------------------------------------------------


@router.get("/scrap", response_model=PageResponse[ScrapRecordDTO])
def list_scrap_records(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[ScrapRecordDTO]:
    assert ctx.organization is not None
    can_read_financial = "financial.read" in ctx.permissions
    q = (
        select(ScrapRecord)
        .join(MaterialItem, MaterialItem.id == ScrapRecord.material_item_id)
        .where(ScrapRecord.org_id == ctx.organization.id)
    )
    demo_clause = _item_demo_filter(sample_filter)
    if demo_clause is not None:
        q = q.where(demo_clause)
    if material_item_id is not None:
        q = q.where(ScrapRecord.material_item_id == material_item_id)

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(ScrapRecord.scrapped_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_scrap_dto(db, r, can_read_financial=can_read_financial) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/scrap", response_model=ScrapRecordDTO, status_code=201)
def create_scrap(
    payload: ScrapMaterialRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.scrap")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScrapRecordDTO:
    assert ctx.organization is not None
    can_read_financial = "financial.read" in ctx.permissions
    try:
        return scrap_material(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            can_read_financial=can_read_financial,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_scrap_records_org_idemp":
            existing = db.scalar(
                select(ScrapRecord.id).where(
                    ScrapRecord.org_id == ctx.organization.id,
                    ScrapRecord.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return scrap_material(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    can_read_financial=can_read_financial,
                    request_id=_req_id(request),
                )
        raise


@router.post("/scrap-rejected", response_model=ScrapRecordDTO, status_code=201)
def create_scrap_from_rejected(
    payload: ScrapFromRejectedRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.scrap")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScrapRecordDTO:
    assert ctx.organization is not None
    can_read_financial = "financial.read" in ctx.permissions
    try:
        return scrap_from_rejected(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            can_read_financial=can_read_financial,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_scrap_records_org_idemp":
            existing = db.scalar(
                select(ScrapRecord.id).where(
                    ScrapRecord.org_id == ctx.organization.id,
                    ScrapRecord.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is not None:
                return scrap_from_rejected(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    can_read_financial=can_read_financial,
                    request_id=_req_id(request),
                )
        raise


# ---------------------------------------------------------------------------
# Controlled Reversals
# ---------------------------------------------------------------------------


@router.get("/reversals", response_model=PageResponse[TransactionReversalDTO])
def list_reversals(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[TransactionReversalDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    can_read_financial = "financial.read" in ctx.permissions
    q = select(TransactionReversal).where(TransactionReversal.org_id == org_id)
    if sample_filter in {"sample", "operational"}:
        want_demo = sample_filter == "sample"
        item_flag = MaterialItem.is_demo.is_(want_demo)
        res_sub = (
            select(InventoryReservation.id)
            .join(MaterialItem, MaterialItem.id == InventoryReservation.material_item_id)
            .where(InventoryReservation.org_id == org_id, item_flag)
        )
        iss_sub = (
            select(MaterialIssue.id)
            .join(MaterialItem, MaterialItem.id == MaterialIssue.material_item_id)
            .where(MaterialIssue.org_id == org_id, item_flag)
        )
        trf_sub = (
            select(LocationTransfer.id)
            .join(MaterialItem, MaterialItem.id == LocationTransfer.material_item_id)
            .where(LocationTransfer.org_id == org_id, item_flag)
        )
        scr_sub = (
            select(ScrapRecord.id)
            .join(MaterialItem, MaterialItem.id == ScrapRecord.material_item_id)
            .where(ScrapRecord.org_id == org_id, item_flag)
        )
        q = q.where(
            or_(
                (TransactionReversal.target_type == "RESERVATION")
                & TransactionReversal.target_id.in_(res_sub),
                (TransactionReversal.target_type == "ISSUE")
                & TransactionReversal.target_id.in_(iss_sub),
                (TransactionReversal.target_type == "TRANSFER")
                & TransactionReversal.target_id.in_(trf_sub),
                (TransactionReversal.target_type == "SCRAP")
                & TransactionReversal.target_id.in_(scr_sub),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(TransactionReversal.reversed_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_reversal_dto(db, r, can_read_financial=can_read_financial) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/reversals", response_model=TransactionReversalDTO, status_code=201)
def create_reversal(
    payload: ReverseTransactionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("inventory.reverse")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TransactionReversalDTO:
    assert ctx.organization is not None
    can_read_financial = "financial.read" in ctx.permissions
    try:
        return reverse_transaction(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            payload=payload,
            can_read_financial=can_read_financial,
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        cname = _constraint_name(exc)
        if cname == "uq_tx_reversals_org_idemp":
            by_idemp = db.scalar(
                select(TransactionReversal.id).where(
                    TransactionReversal.org_id == ctx.organization.id,
                    TransactionReversal.idempotency_key == payload.idempotency_key,
                )
            )
            if by_idemp is not None:
                return reverse_transaction(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    payload=payload,
                    can_read_financial=can_read_financial,
                    request_id=_req_id(request),
                )
        if cname == "uq_tx_reversals_target_once":
            raise AuthError(
                409,
                "ALREADY_REVERSED",
                "This transaction has already been reversed.",
            ) from exc
        raise


# ---------------------------------------------------------------------------
# Minimal Quality Inspections (Item & Batch)
# ---------------------------------------------------------------------------


def _require_decision_permission(ctx: AuthContext, decision: str) -> None:
    if decision == "PASS" and "quality.approve" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.approve is required to pass stock.")
    if decision in {"FAIL", "REJECT", "ON_HOLD"} and "quality.reject" not in ctx.permissions:
        raise AuthError(
            403,
            "FORBIDDEN",
            "Permission quality.reject is required to fail, hold, or reject stock.",
        )


@router.post("/items/{item_id}/inspect", response_model=InspectionDTO, status_code=201)
def inspect_material_item(
    item_id: uuid.UUID,
    payload: RecordInspectionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.inspect")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> InspectionDTO:
    assert ctx.organization is not None
    _require_decision_permission(ctx, payload.decision)
    return record_inspection(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name,
        payload=payload,
        material_item_id=item_id,
        request_id=_req_id(request),
    )


@router.post("/batches/{batch_id}/inspect", response_model=InspectionDTO, status_code=201)
def inspect_material_batch(
    batch_id: uuid.UUID,
    payload: RecordInspectionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.inspect")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> InspectionDTO:
    assert ctx.organization is not None
    _require_decision_permission(ctx, payload.decision)
    return record_inspection(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name,
        payload=payload,
        batch_id=batch_id,
        request_id=_req_id(request),
    )


# ---------------------------------------------------------------------------
# Stock Ledger, Item History & Read-only Reconciliation
# ---------------------------------------------------------------------------


@router.get("/ledger", response_model=PageResponse[StockLedgerEntryDTO])
def list_stock_ledger(
    search: str = Query(default=""),
    reason: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    batch_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    actor_user_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    date_from: date | None = Query(default=None),  # noqa: B008
    date_to: date | None = Query(default=None),  # noqa: B008
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("inventory.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[StockLedgerEntryDTO]:
    assert ctx.organization is not None
    q = (
        select(StockLedgerEntry, MaterialItem.code, MaterialBatch.code, User.full_name)
        .join(MaterialItem, MaterialItem.id == StockLedgerEntry.material_item_id)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .outerjoin(User, User.id == StockLedgerEntry.actor_user_id)
        .where(StockLedgerEntry.org_id == ctx.organization.id)
    )
    demo_clause = _item_demo_filter(sample_filter)
    if demo_clause is not None:
        q = q.where(demo_clause)
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                MaterialItem.code.ilike(pat),
                MaterialBatch.code.ilike(pat),
                StockLedgerEntry.notes.ilike(pat),
            )
        )
    if reason.strip():
        q = q.where(StockLedgerEntry.reason == reason.strip().upper())
    if material_item_id is not None:
        q = q.where(StockLedgerEntry.material_item_id == material_item_id)
    if batch_id is not None:
        q = q.where(MaterialItem.batch_id == batch_id)
    if actor_user_id is not None:
        q = q.where(StockLedgerEntry.actor_user_id == actor_user_id)
    if date_from is not None and date_to is not None:
        start_utc, end_utc = date_bounds_to_utc(date_from, date_to, ctx.organization.timezone)
        q = q.where(
            StockLedgerEntry.created_at >= start_utc,
            StockLedgerEntry.created_at < end_utc,
        )
    elif date_from is not None:
        start_utc, _ = date_bounds_to_utc(date_from, date_from, ctx.organization.timezone)
        q = q.where(StockLedgerEntry.created_at >= start_utc)
    elif date_to is not None:
        _, end_utc = date_bounds_to_utc(date_to, date_to, ctx.organization.timezone)
        q = q.where(StockLedgerEntry.created_at < end_utc)

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.execute(
        q.order_by(desc(StockLedgerEntry.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return PageResponse(
        items=[_ledger_dto(e, mc, bc, an) for e, mc, bc, an in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/items/{item_id}/history", response_model=MaterialHistoryDTO)
def get_material_history(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("inventory.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> MaterialHistoryDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    can_read_financial = "financial.read" in ctx.permissions

    row = db.execute(
        select(MaterialItem, MaterialBatch)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == item_id)
    ).first()
    if row is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    item, batch = row

    eff_disp, block_reason = get_effective_quality(item, batch)

    res_rows = list(
        db.scalars(
            select(InventoryReservation)
            .where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.material_item_id == item.id,
            )
            .order_by(desc(InventoryReservation.reserved_at))
        ).all()
    )
    iss_rows = list(
        db.scalars(
            select(MaterialIssue)
            .where(MaterialIssue.org_id == org_id, MaterialIssue.material_item_id == item.id)
            .order_by(desc(MaterialIssue.issued_at))
        ).all()
    )
    ret_rows = list(
        db.scalars(
            select(MaterialReturn)
            .where(MaterialReturn.org_id == org_id, MaterialReturn.material_item_id == item.id)
            .order_by(desc(MaterialReturn.returned_at))
        ).all()
    )
    trf_rows = list(
        db.scalars(
            select(LocationTransfer)
            .where(
                LocationTransfer.org_id == org_id,
                LocationTransfer.material_item_id == item.id,
            )
            .order_by(desc(LocationTransfer.transferred_at))
        ).all()
    )
    scr_rows = list(
        db.scalars(
            select(ScrapRecord)
            .where(ScrapRecord.org_id == org_id, ScrapRecord.material_item_id == item.id)
            .order_by(desc(ScrapRecord.scrapped_at))
        ).all()
    )
    target_ids = (
        [r.id for r in res_rows]
        + [i.id for i in iss_rows]
        + [t.id for t in trf_rows]
        + [s.id for s in scr_rows]
    )
    rev_rows = (
        list(
            db.scalars(
                select(TransactionReversal)
                .where(
                    TransactionReversal.org_id == org_id,
                    TransactionReversal.target_id.in_(target_ids),
                )
                .order_by(desc(TransactionReversal.reversed_at))
            ).all()
        )
        if target_ids
        else []
    )
    ins_rows = list(
        db.scalars(
            select(Inspection)
            .where(
                Inspection.org_id == org_id,
                or_(
                    Inspection.material_item_id == item.id,
                    Inspection.batch_id == batch.id,
                ),
            )
            .order_by(desc(Inspection.recorded_at))
        ).all()
    )
    led_rows = db.execute(
        select(StockLedgerEntry, User.full_name)
        .outerjoin(User, User.id == StockLedgerEntry.actor_user_id)
        .where(
            StockLedgerEntry.org_id == org_id,
            StockLedgerEntry.material_item_id == item.id,
        )
        .order_by(desc(StockLedgerEntry.created_at))
    ).all()

    return MaterialHistoryDTO(
        material_item_id=item.id,
        material_code=item.code,
        effective_quality_disposition=eff_disp,
        quality_block_reason=block_reason,
        batch_quality_disposition=batch.quality_disposition,
        item_quality_disposition=item.quality_disposition,
        location_balances=location_balance_dtos(db, org_id, item.id),
        reservations=[_reservation_dto(db, r) for r in res_rows],
        issues=[_issue_dto(db, i) for i in iss_rows],
        returns=[_return_dto(db, rt) for rt in ret_rows],
        transfers=[_transfer_dto(db, t) for t in trf_rows],
        scrap_records=[_scrap_dto(db, s, can_read_financial=can_read_financial) for s in scr_rows],
        reversals=[_reversal_dto(db, rv, can_read_financial=can_read_financial) for rv in rev_rows],
        inspections=[_inspection_dto(ins) for ins in ins_rows],
        ledger_entries=[_ledger_dto(e, item.code, batch.code, an) for e, an in led_rows],
    )


@router.get("/reconciliation", response_model=ReconciliationReportDTO)
def get_reconciliation_report(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("inventory.reconcile")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ReconciliationReportDTO:
    assert ctx.organization is not None
    return run_reconciliation(
        db,
        org_id=ctx.organization.id,
        can_read_financial=("financial.read" in ctx.permissions),
        sample_filter=sample_filter,
    )


# ---------------------------------------------------------------------------
# Quarantine Lots & Inspections List
# ---------------------------------------------------------------------------


@router.get("/quarantine", response_model=PageResponse[QuarantineLotDTO])
def list_quarantine_lots(
    status: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[QuarantineLotDTO]:
    assert ctx.organization is not None
    can_read_financial = "financial.read" in ctx.permissions
    q = (
        select(QuarantineLot)
        .join(MaterialItem, MaterialItem.id == QuarantineLot.material_item_id)
        .where(QuarantineLot.org_id == ctx.organization.id)
    )
    demo_clause = _item_demo_filter(sample_filter)
    if demo_clause is not None:
        q = q.where(demo_clause)
    if status.strip():
        q = q.where(QuarantineLot.status == status.strip().upper())
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(QuarantineLot.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[quarantine_lot_dto(db, ql, can_read_financial=can_read_financial) for ql in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/quarantine/{quarantine_lot_id}/resolve", response_model=QuarantineLotDTO)
def resolve_quarantine_endpoint(
    quarantine_lot_id: uuid.UUID,
    payload: ResolveQuarantineRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.inspect")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QuarantineLotDTO:
    assert ctx.organization is not None
    if payload.decision == "APPROVE" and "quality.approve" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.approve is required.")
    if payload.decision == "REJECT" and "quality.reject" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.reject is required.")
    try:
        return resolve_quarantine_lot(
            db,
            org_id=ctx.organization.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name,
            quarantine_lot_id=quarantine_lot_id,
            payload=payload,
            can_read_financial=("financial.read" in ctx.permissions),
            request_id=_req_id(request),
        )
    except IntegrityError as exc:
        db.rollback()
        if _constraint_name(exc) == "uq_qrn_res_org_idemp":
            prior = db.scalar(
                select(QuarantineResolution.id).where(
                    QuarantineResolution.org_id == ctx.organization.id,
                    QuarantineResolution.idempotency_key == payload.idempotency_key,
                )
            )
            if prior is not None:
                return resolve_quarantine_lot(
                    db,
                    org_id=ctx.organization.id,
                    actor_user_id=ctx.user.id,
                    actor_name=ctx.user.full_name,
                    quarantine_lot_id=quarantine_lot_id,
                    payload=payload,
                    can_read_financial=("financial.read" in ctx.permissions),
                    request_id=_req_id(request),
                )
        raise


@router.get("/inspections", response_model=PageResponse[InspectionDTO])
def list_inspections(
    result: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[InspectionDTO]:
    assert ctx.organization is not None
    q = select(Inspection).where(Inspection.org_id == ctx.organization.id)
    if sample_filter in {"sample", "operational"}:
        want_demo = sample_filter == "sample"
        item_ids = select(MaterialItem.id).where(
            MaterialItem.org_id == ctx.organization.id, MaterialItem.is_demo.is_(want_demo)
        )
        batch_ids = select(MaterialBatch.id).where(
            MaterialBatch.org_id == ctx.organization.id, MaterialBatch.is_demo.is_(want_demo)
        )
        q = q.where(
            or_(
                Inspection.material_item_id.in_(item_ids),
                (Inspection.material_item_id.is_(None) & Inspection.batch_id.in_(batch_ids)),
            )
        )
    if result.strip():
        q = q.where(Inspection.result == result.strip().upper())
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(Inspection.recorded_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_inspection_dto(ins) for ins in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
