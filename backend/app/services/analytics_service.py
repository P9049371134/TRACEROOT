"""Server-side inventory analytics, warehouse hierarchy, setup checklist & low-stock alerts."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tz import date_bounds_to_utc, factory_today, preset_date_range, resolve_tz
from app.db.base import utc_now
from app.models.cutting import CuttingInput, CuttingOperation
from app.models.inventory_ops import (
    InventoryReservation,
    LowStockThreshold,
    MaterialIssue,
    MaterialLocationBalance,
    QuarantineLot,
    ScrapRecord,
)
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import GoodsReceipt, MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.organization import Organization
from app.models.party import Supplier
from app.models.product import AssemblyWorkOrder, ProductInstance
from app.models.quality import Inspection
from app.schemas.inventory_ops import LowStockThresholdDTO
from app.services.inventory_tx_service import get_effective_quality

ZERO = Decimal("0")
TWO_DP = Decimal("0.01")


def _dec_str(val: Decimal) -> str:
    return format(val.normalize(), "f") if val != ZERO else "0"


def evaluate_thresholds(
    db: Session,
    *,
    org_id: uuid.UUID,
    active_only: bool = True,
    sample_filter: str = "all",
) -> list[LowStockThresholdDTO]:
    """Evaluate configured reorder thresholds strictly against production-usable stock."""
    q = (
        select(LowStockThreshold, MaterialGrade.code, MaterialGrade.grade_name, Warehouse.name)
        .join(MaterialGrade, MaterialGrade.id == LowStockThreshold.material_grade_id)
        .outerjoin(Warehouse, Warehouse.id == LowStockThreshold.warehouse_id)
        .where(LowStockThreshold.org_id == org_id)
    )
    if active_only:
        q = q.where(LowStockThreshold.is_active.is_(True))
    thresholds = db.execute(q.order_by(MaterialGrade.grade_name.asc())).all()
    if not thresholds:
        return []

    # Load usable stock balances per item (only effective PASSED + AVAILABLE > 0)
    iq = (
        select(MaterialItem, MaterialBatch)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .where(
            MaterialItem.org_id == org_id,
            MaterialItem.is_archived.is_(False),
            MaterialItem.available_qty > ZERO,
        )
    )
    if sample_filter == "sample":
        iq = iq.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        iq = iq.where(MaterialItem.is_demo.is_(False))
    item_rows = db.execute(iq).all()
    usable_items: list[MaterialItem] = []
    for item, batch in item_rows:
        eff, _ = get_effective_quality(item, batch)
        if eff == "PASSED":
            usable_items.append(item)

    results: list[LowStockThresholdDTO] = []
    for th, grade_code, grade_name, wh_name in thresholds:
        total = ZERO
        for item in usable_items:
            if item.material_grade_id != th.material_grade_id:
                continue
            if item.unit.lower() != th.unit.lower():
                continue
            if th.shape_type and item.shape_type != th.shape_type:
                continue
            if th.thickness_mm is not None and item.thickness_mm != th.thickness_mm:
                continue
            if th.warehouse_id is not None and item.warehouse_id != th.warehouse_id:
                continue
            total += item.available_qty

        shortfall = max(ZERO, th.min_qty - total)
        if total <= ZERO:
            status_val = "OUT_OF_STOCK"
        elif total < th.min_qty:
            status_val = "LOW_STOCK"
        else:
            status_val = "OK"

        results.append(
            LowStockThresholdDTO(
                id=th.id,
                material_grade_id=th.material_grade_id,
                grade_code=grade_code,
                grade_name=grade_name,
                shape_type=th.shape_type,
                thickness_mm=_dec_str(th.thickness_mm) if th.thickness_mm is not None else None,
                warehouse_id=th.warehouse_id,
                warehouse_name=wh_name,
                unit=th.unit,
                min_qty=_dec_str(th.min_qty),
                notes=th.notes,
                is_active=th.is_active,
                version=th.version,
                current_usable_qty=_dec_str(total),
                shortfall_qty=_dec_str(shortfall),
                alert_status=status_val,
            )
        )
    return results


def build_dashboard_analytics(
    db: Session,
    *,
    org: Organization,
    can_read_financial: bool,
    preset: str = "last_30d",
    date_from: date | None = None,
    date_to: date | None = None,
    material_grade_id: uuid.UUID | None = None,
    warehouse_id: uuid.UUID | None = None,
    unit_filter: str = "",
    sample_filter: str = "all",
) -> dict[str, Any]:
    """Compute real PostgreSQL dashboard metrics & charts strictly scoped to org timezone."""
    org_id = org.id
    tz_name = org.timezone or "Asia/Kolkata"
    tz = resolve_tz(tz_name)
    now_utc = utc_now()
    today_local = factory_today(tz_name, now_utc=now_utc)

    if date_from is not None and date_to is not None:
        d_from, d_to = date_from, date_to
    else:
        d_from, d_to = preset_date_range(preset, tz_name, now_utc=now_utc)
    if d_from > d_to:
        d_from, d_to = d_to, d_from

    start_utc, end_utc = date_bounds_to_utc(d_from, d_to, tz_name)

    # First-time factory setup checklist (real DB counts, zero demo data)
    wh_count = int(
        db.scalar(select(func.count(Warehouse.id)).where(Warehouse.org_id == org_id)) or 0
    )
    loc_count = int(
        db.scalar(select(func.count(StorageLocation.id)).where(StorageLocation.org_id == org_id))
        or 0
    )
    grade_count = int(
        db.scalar(select(func.count(MaterialGrade.id)).where(MaterialGrade.org_id == org_id)) or 0
    )
    sup_count = int(
        db.scalar(select(func.count(Supplier.id)).where(Supplier.org_id == org_id)) or 0
    )
    mat_q = select(func.count(MaterialItem.id)).where(
        MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False)
    )
    if sample_filter == "sample":
        mat_q = mat_q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        mat_q = mat_q.where(MaterialItem.is_demo.is_(False))
    mat_count = int(db.scalar(mat_q) or 0)
    ins_count = int(
        db.scalar(select(func.count(Inspection.id)).where(Inspection.org_id == org_id)) or 0
    )

    # Fetch non-archived items with filters for current-balance metrics
    iq = (
        select(
            MaterialItem,
            MaterialBatch,
            MaterialGrade.code,
            MaterialGrade.grade_name,
            Warehouse.name,
        )
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .outerjoin(Warehouse, Warehouse.id == MaterialItem.warehouse_id)
        .where(MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False))
    )
    if material_grade_id is not None:
        iq = iq.where(MaterialItem.material_grade_id == material_grade_id)
    if warehouse_id is not None:
        iq = iq.where(MaterialItem.warehouse_id == warehouse_id)
    if unit_filter.strip():
        iq = iq.where(MaterialItem.unit == unit_filter.strip())
    if sample_filter == "sample":
        iq = iq.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        iq = iq.where(MaterialItem.is_demo.is_(False))

    item_rows = db.execute(iq).all()
    filtered_item_ids = {i.id for i, _, _, _, _ in item_rows}

    # Valuation (proportional to remaining physical stock on hand; never treats unknown as zero!)
    total_val = ZERO
    items_valued = 0
    items_missing_cost = 0
    quality_counts: dict[str, int] = {}
    by_unit: dict[str, dict[str, Decimal | int]] = {}
    by_grade: dict[tuple[str, str, str], dict[str, Any]] = {}
    by_wh: dict[tuple[str, str], dict[str, Any]] = {}
    pending_inspections = 0

    for item, batch, g_code, g_name, wh_name in item_rows:
        eff_q, _ = get_effective_quality(item, batch)
        quality_counts[eff_q] = quality_counts.get(eff_q, 0) + 1
        if eff_q == "PENDING":
            pending_inspections += 1

        physical_on_hand = (
            item.available_qty
            + item.reserved_qty
            + item.issued_qty
            + item.quarantined_qty
            + item.rejected_qty
        )
        usable = item.available_qty if eff_q == "PASSED" else ZERO

        if can_read_financial and physical_on_hand > ZERO:
            if item.total_cost is not None:
                rem_ratio = physical_on_hand / item.original_qty
                total_val += (item.total_cost * rem_ratio).quantize(TWO_DP, rounding=ROUND_HALF_UP)
                items_valued += 1
            else:
                items_missing_cost += 1

        u = item.unit
        ub = by_unit.setdefault(
            u,
            {
                "physical": ZERO,
                "usable": ZERO,
                "reserved": ZERO,
                "issued": ZERO,
                "quarantined": ZERO,
                "rejected": ZERO,
                "scrapped": ZERO,
                "weight_kg": ZERO,
                "items": 0,
            },
        )
        ub["physical"] = Decimal(ub["physical"]) + physical_on_hand
        ub["usable"] = Decimal(ub["usable"]) + usable
        ub["reserved"] = Decimal(ub["reserved"]) + item.reserved_qty
        ub["issued"] = Decimal(ub["issued"]) + item.issued_qty
        ub["quarantined"] = Decimal(ub["quarantined"]) + item.quarantined_qty
        ub["rejected"] = Decimal(ub["rejected"]) + item.rejected_qty
        ub["scrapped"] = Decimal(ub["scrapped"]) + item.scrapped_qty
        if u.lower() == "kg":
            ub["weight_kg"] = Decimal(ub["weight_kg"]) + physical_on_hand
        else:
            w = item.measured_weight_kg or item.calculated_weight_kg
            if w is not None and item.original_qty > ZERO:
                ub["weight_kg"] = Decimal(ub["weight_kg"]) + (
                    w * (physical_on_hand / item.original_qty)
                )
        ub["items"] = int(ub["items"]) + 1

        gk = (g_code, g_name, u)
        gb = by_grade.setdefault(
            gk,
            {
                "grade_code": g_code,
                "grade_name": g_name,
                "unit": u,
                "usable_qty": ZERO,
                "physical_qty": ZERO,
            },
        )
        gb["usable_qty"] += usable
        gb["physical_qty"] += physical_on_hand

        wn = wh_name or "Unassigned"
        wk = (wn, u)
        wb = by_wh.setdefault(
            wk, {"warehouse_name": wn, "unit": u, "usable_qty": ZERO, "physical_qty": ZERO}
        )
        wb["usable_qty"] += usable
        wb["physical_qty"] += physical_on_hand

    # Counts: reservations & quarantine
    active_res_q = (
        select(func.count(InventoryReservation.id))
        .join(MaterialItem, MaterialItem.id == InventoryReservation.material_item_id)
        .where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.status.in_(["ACTIVE", "PARTIALLY_FULFILLED"]),
        )
    )
    overdue_res_q = (
        select(func.count(InventoryReservation.id))
        .join(MaterialItem, MaterialItem.id == InventoryReservation.material_item_id)
        .where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.status.in_(["ACTIVE", "PARTIALLY_FULFILLED"]),
            InventoryReservation.expires_at.is_not(None),
            InventoryReservation.expires_at <= now_utc,
        )
    )
    open_qrn_q = (
        select(func.count(QuarantineLot.id))
        .join(MaterialItem, MaterialItem.id == QuarantineLot.material_item_id)
        .where(
            QuarantineLot.org_id == org_id,
            QuarantineLot.status.in_(["OPEN", "PARTIALLY_RESOLVED"]),
        )
    )
    if sample_filter == "sample":
        active_res_q = active_res_q.where(MaterialItem.is_demo.is_(True))
        overdue_res_q = overdue_res_q.where(MaterialItem.is_demo.is_(True))
        open_qrn_q = open_qrn_q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        active_res_q = active_res_q.where(MaterialItem.is_demo.is_(False))
        overdue_res_q = overdue_res_q.where(MaterialItem.is_demo.is_(False))
        open_qrn_q = open_qrn_q.where(MaterialItem.is_demo.is_(False))
    active_res = int(db.scalar(active_res_q) or 0)
    overdue_res = int(db.scalar(overdue_res_q) or 0)
    open_qrn = int(db.scalar(open_qrn_q) or 0)

    apply_item_filter = bool(
        material_grade_id or warehouse_id or unit_filter.strip() or sample_filter != "all"
    )
    # Time-series: Receipts vs Issues (by local factory date, NEVER assumes issued == consumed)
    receipt_daily: dict[tuple[str, str], Decimal] = {}
    for entry_ts, qty, unit, item_id in db.execute(
        select(
            StockLedgerEntry.created_at,
            StockLedgerEntry.quantity,
            StockLedgerEntry.unit,
            StockLedgerEntry.material_item_id,
        ).where(
            StockLedgerEntry.org_id == org_id,
            StockLedgerEntry.reason == "RECEIPT",
            StockLedgerEntry.created_at >= start_utc,
            StockLedgerEntry.created_at < end_utc,
        )
    ).all():
        if apply_item_filter and item_id not in filtered_item_ids:
            continue
        ld = entry_ts.astimezone(tz).date().isoformat()
        receipt_daily[(ld, unit)] = receipt_daily.get((ld, unit), ZERO) + qty

    issue_daily: dict[tuple[str, str], Decimal] = {}
    for iss_ts, qty, unit, item_id in db.execute(
        select(
            MaterialIssue.issued_at,
            MaterialIssue.quantity,
            MaterialIssue.unit,
            MaterialIssue.material_item_id,
        ).where(
            MaterialIssue.org_id == org_id,
            MaterialIssue.status != "REVERSED",
            MaterialIssue.issued_at >= start_utc,
            MaterialIssue.issued_at < end_utc,
        )
    ).all():
        if apply_item_filter and item_id not in filtered_item_ids:
            continue
        ld = iss_ts.astimezone(tz).date().isoformat()
        issue_daily[(ld, unit)] = issue_daily.get((ld, unit), ZERO) + qty

    flow_keys = sorted(set(receipt_daily.keys()) | set(issue_daily.keys()))
    receipts_vs_issues = [
        {
            "date": d_str,
            "unit": u,
            "receipt_qty": _dec_str(receipt_daily.get((d_str, u), ZERO)),
            "issue_qty": _dec_str(issue_daily.get((d_str, u), ZERO)),
        }
        for d_str, u in flow_keys
    ]

    # Scrap trend (by local factory date & unit)
    scrap_daily: dict[tuple[str, str], Decimal] = {}
    for scr_ts, qty, unit, item_id in db.execute(
        select(
            ScrapRecord.scrapped_at,
            ScrapRecord.quantity,
            ScrapRecord.unit,
            ScrapRecord.material_item_id,
        ).where(
            ScrapRecord.org_id == org_id,
            ScrapRecord.scrapped_at >= start_utc,
            ScrapRecord.scrapped_at < end_utc,
        )
    ).all():
        if apply_item_filter and item_id not in filtered_item_ids:
            continue
        ld = scr_ts.astimezone(tz).date().isoformat()
        scrap_daily[(ld, unit)] = scrap_daily.get((ld, unit), ZERO) + qty
    scrap_trend = [
        {"date": d_str, "unit": u, "scrap_qty": _dec_str(q)}
        for (d_str, u), q in sorted(scrap_daily.items())
    ]

    # Stock movement activity counts in range
    movement_counts: dict[str, int] = {}
    mv_q = (
        select(StockLedgerEntry.reason, func.count(StockLedgerEntry.id))
        .join(MaterialItem, MaterialItem.id == StockLedgerEntry.material_item_id)
        .where(
            StockLedgerEntry.org_id == org_id,
            StockLedgerEntry.created_at >= start_utc,
            StockLedgerEntry.created_at < end_utc,
        )
    )
    if sample_filter == "sample":
        mv_q = mv_q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        mv_q = mv_q.where(MaterialItem.is_demo.is_(False))
    for reason, cnt in db.execute(mv_q.group_by(StockLedgerEntry.reason)).all():
        movement_counts[str(reason)] = int(cnt)

    # Recent receipts (last 8)
    recent_q = (
        select(
            GoodsReceipt, MaterialBatch.code, MaterialBatch.heat_number, MaterialBatch.received_date
        )
        .join(MaterialBatch, MaterialBatch.id == GoodsReceipt.batch_id)
        .where(GoodsReceipt.org_id == org_id)
    )
    if sample_filter == "sample":
        recent_q = recent_q.where(MaterialBatch.is_demo.is_(True))
    elif sample_filter == "operational":
        recent_q = recent_q.where(MaterialBatch.is_demo.is_(False))
    recent_rows = db.execute(recent_q.order_by(GoodsReceipt.received_at.desc()).limit(8)).all()
    recent_receipts = [
        {
            "receipt_id": str(gr.id),
            "receipt_code": gr.code,
            "batch_id": str(gr.batch_id),
            "batch_code": b_code,
            "heat_number": heat,
            "item_count": gr.item_count,
            "received_date": rec_date.isoformat(),
            "total_weight_kg": _dec_str(gr.total_estimated_weight_kg)
            if gr.total_estimated_weight_kg is not None
            else None,
            "total_cost_inr": str(gr.total_cost_inr)
            if (can_read_financial and gr.total_cost_inr is not None)
            else None,
        }
        for gr, b_code, heat, rec_date in recent_rows
    ]

    # Low-stock thresholds & alerts
    all_thresholds = evaluate_thresholds(
        db, org_id=org_id, active_only=True, sample_filter=sample_filter
    )
    alerts = [t.model_dump() for t in all_thresholds if t.alert_status != "OK"]
    alerts.sort(key=lambda a: (0 if a["alert_status"] == "OUT_OF_STOCK" else 1, a["grade_name"]))

    # Manufacturing & remnant metrics (real DB queries, strict unit/cost honesty)
    cut_q = select(CuttingOperation).where(CuttingOperation.org_id == org_id)
    if sample_filter == "sample":
        cut_q = cut_q.where(CuttingOperation.is_demo.is_(True))
    elif sample_filter == "operational":
        cut_q = cut_q.where(CuttingOperation.is_demo.is_(False))
    cut_ops = list(db.scalars(cut_q).all())
    active_cutting_jobs = sum(
        1 for o in cut_ops if o.status in {"DRAFT", "PLANNED", "APPROVED", "IN_PROGRESS"}
    )
    completed_ops_all = [o for o in cut_ops if o.status == "COMPLETED"]
    completed_ops_in_period = [
        o
        for o in completed_ops_all
        if o.completed_at is not None and start_utc <= o.completed_at < end_utc
    ]
    total_input_area = sum(
        (o.input_area_mm2 for o in completed_ops_all if o.input_area_mm2), ZERO
    )
    total_comp_area = sum(
        (o.component_output_area_mm2 for o in completed_ops_all if o.component_output_area_mm2),
        ZERO,
    )
    avg_utilization_pct: str | None = None
    if total_input_area > ZERO:
        avg_utilization_pct = str(
            ((total_comp_area / total_input_area) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        )

    # Available reusable remnants & estimated recoverable value (proportional allocated cost)
    rem_items = [
        item
        for item, batch, _, _, _ in item_rows
        if item.shape_type == "REUSABLE_REMNANT" and item.available_qty > ZERO
    ]
    rem_area_mm2 = sum(
        (
            (i.area_mm2 or ZERO) * (i.available_qty / i.original_qty)
            for i in rem_items
            if i.original_qty > ZERO
        ),
        ZERO,
    )
    rem_weight_kg = sum(
        (
            (i.measured_weight_kg or i.calculated_weight_kg or ZERO)
            * (i.available_qty / i.original_qty)
            for i in rem_items
            if i.original_qty > ZERO
        ),
        ZERO,
    )
    rem_val_inr = ZERO
    rem_has_cost = False
    for i in rem_items:
        if can_read_financial and i.total_cost is not None and i.original_qty > ZERO:
            rem_val_inr += (i.total_cost * (i.available_qty / i.original_qty)).quantize(
                TWO_DP, rounding=ROUND_HALF_UP
            )
            rem_has_cost = True

    # Realized remnant reuse (proportional value of consumed remnant area — never full new sheet!)
    reused_q = (
        select(CuttingInput, MaterialItem)
        .join(CuttingOperation, CuttingOperation.id == CuttingInput.cutting_operation_id)
        .join(MaterialItem, MaterialItem.id == CuttingInput.material_item_id)
        .where(
            CuttingInput.org_id == org_id,
            CuttingOperation.status == "COMPLETED",
            MaterialItem.shape_type == "REUSABLE_REMNANT",
        )
    )
    if sample_filter == "sample":
        reused_q = reused_q.where(CuttingOperation.is_demo.is_(True))
    elif sample_filter == "operational":
        reused_q = reused_q.where(CuttingOperation.is_demo.is_(False))
    reused_rows = db.execute(reused_q).all()
    realized_reuse_count = len(reused_rows)
    realized_reuse_val = ZERO
    realized_has_cost = False
    for ci, rem_item in reused_rows:
        if (
            can_read_financial
            and rem_item.total_cost is not None
            and rem_item.original_qty > ZERO
        ):
            realized_reuse_val += (
                rem_item.total_cost * (ci.consumed_qty / rem_item.original_qty)
            ).quantize(TWO_DP, rounding=ROUND_HALF_UP)
            realized_has_cost = True

    # Scrap value in date range (strictly proportional to scrapped qty)
    scrap_val_q = (
        select(ScrapRecord, MaterialItem)
        .join(MaterialItem, MaterialItem.id == ScrapRecord.material_item_id)
        .where(
            ScrapRecord.org_id == org_id,
            ScrapRecord.scrapped_at >= start_utc,
            ScrapRecord.scrapped_at < end_utc,
        )
    )
    if sample_filter == "sample":
        scrap_val_q = scrap_val_q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        scrap_val_q = scrap_val_q.where(MaterialItem.is_demo.is_(False))
    scrap_val_inr = ZERO
    scrap_has_cost = False
    for sr, si in db.execute(scrap_val_q).all():
        if can_read_financial and si.total_cost is not None and si.original_qty > ZERO:
            scrap_val_inr += (si.total_cost * (sr.quantity / si.original_qty)).quantize(
                TWO_DP, rounding=ROUND_HALF_UP
            )
            scrap_has_cost = True
    total_scrap_area_mm2 = sum(
        (o.scrap_area_mm2 for o in completed_ops_in_period if o.scrap_area_mm2), ZERO
    )
    total_scrap_weight_kg = sum(
        (o.scrap_weight_kg for o in completed_ops_in_period if o.scrap_weight_kg), ZERO
    )

    # Assembly work orders & finished products
    wo_q = select(func.count(AssemblyWorkOrder.id)).where(
        AssemblyWorkOrder.org_id == org_id,
        AssemblyWorkOrder.status.in_(["DRAFT", "PLANNED", "APPROVED", "IN_PROGRESS", "AWAITING_INSPECTION"]),
    )
    active_assembly_orders = int(db.scalar(wo_q) or 0)

    fp_q = select(func.count(ProductInstance.id)).where(
        ProductInstance.org_id == org_id,
        ProductInstance.status.in_(["COMPLETED", "READY_FOR_DISPATCH", "DISPATCHED"]),
    )
    if sample_filter == "sample":
        fp_q = fp_q.where(ProductInstance.is_demo.is_(True))
    elif sample_filter == "operational":
        fp_q = fp_q.where(ProductInstance.is_demo.is_(False))
    finished_products_count = int(db.scalar(fp_q) or 0)

    # Recent stock transactions (last 8)
    tx_q = (
        select(StockLedgerEntry, MaterialItem.code)
        .join(MaterialItem, MaterialItem.id == StockLedgerEntry.material_item_id)
        .where(StockLedgerEntry.org_id == org_id)
    )
    if sample_filter == "sample":
        tx_q = tx_q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        tx_q = tx_q.where(MaterialItem.is_demo.is_(False))
    tx_rows = db.execute(tx_q.order_by(StockLedgerEntry.created_at.desc()).limit(8)).all()
    recent_transactions = [
        {
            "entry_id": str(entry.id),
            "material_item_id": str(entry.material_item_id),
            "material_code": item_code,
            "reason": str(entry.reason),
            "quantity": _dec_str(entry.quantity),
            "unit": entry.unit,
            "created_at": entry.created_at.astimezone(tz).isoformat(),
            "reference_code": entry.operation_type,
        }
        for entry, item_code in tx_rows
    ]

    return {
        "factory_name": org.name,
        "factory_code": org.code,
        "timezone": tz_name,
        "factory_today": today_local.isoformat(),
        "date_from": d_from.isoformat(),
        "date_to": d_to.isoformat(),
        "setup_checklist": [
            {
                "key": "warehouse",
                "label": "Create warehouse",
                "completed": wh_count > 0,
                "href": "/warehouses",
            },
            {
                "key": "location",
                "label": "Create storage location",
                "completed": loc_count > 0,
                "href": "/warehouses",
            },
            {
                "key": "grade",
                "label": "Add material grade",
                "completed": grade_count > 0,
                "href": "/grades",
            },
            {
                "key": "supplier",
                "label": "Add supplier",
                "completed": sup_count > 0,
                "href": "/suppliers",
            },
            {
                "key": "material",
                "label": "Receive first material",
                "completed": mat_count > 0,
                "href": "/receive",
            },
            {
                "key": "inspection",
                "label": "Complete first inspection",
                "completed": ins_count > 0,
                "href": "/inspections",
            },
        ],
        "valuation": {
            "total_inr": str(total_val.quantize(TWO_DP, rounding=ROUND_HALF_UP))
            if (can_read_financial and items_valued > 0)
            else None,
            "currency": "INR" if can_read_financial else None,
            "items_valued": items_valued if can_read_financial else 0,
            "items_missing_cost": items_missing_cost if can_read_financial else 0,
            "is_partial": can_read_financial and items_missing_cost > 0,
            "restricted": not can_read_financial,
        },
        "balances_by_unit": [
            {
                "unit": u,
                "physical_qty": _dec_str(Decimal(d["physical"])),
                "usable_qty": _dec_str(Decimal(d["usable"])),
                "reserved_qty": _dec_str(Decimal(d["reserved"])),
                "issued_qty": _dec_str(Decimal(d["issued"])),
                "quarantined_qty": _dec_str(Decimal(d["quarantined"])),
                "rejected_qty": _dec_str(Decimal(d["rejected"])),
                "scrapped_qty": _dec_str(Decimal(d["scrapped"])),
                "known_weight_kg": _dec_str(
                    Decimal(d["weight_kg"]).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
                ),
                "item_count": int(d["items"]),
            }
            for u, d in sorted(by_unit.items())
        ],
        "counts": {
            "total_items": len(item_rows),
            "pending_inspections": pending_inspections,
            "quarantined_lots_open": open_qrn,
            "active_reservations": active_res,
            "overdue_reservations": overdue_res,
            "low_stock_alerts": sum(1 for a in alerts if a["alert_status"] == "LOW_STOCK"),
            "out_of_stock_alerts": sum(1 for a in alerts if a["alert_status"] == "OUT_OF_STOCK"),
        },
        "receipts_vs_issues": receipts_vs_issues,
        "by_grade": [
            {
                "grade_code": g["grade_code"],
                "grade_name": g["grade_name"],
                "unit": g["unit"],
                "usable_qty": _dec_str(g["usable_qty"]),
                "physical_qty": _dec_str(g["physical_qty"]),
            }
            for g in by_grade.values()
        ],
        "by_warehouse": [
            {
                "warehouse_name": w["warehouse_name"],
                "unit": w["unit"],
                "usable_qty": _dec_str(w["usable_qty"]),
                "physical_qty": _dec_str(w["physical_qty"]),
            }
            for w in by_wh.values()
        ],
        "quality_distribution": [
            {"status": k, "count": v} for k, v in sorted(quality_counts.items())
        ],
        "scrap_trend": scrap_trend,
        "movement_activity": [
            {"reason": k, "count": v} for k, v in sorted(movement_counts.items())
        ],
        "recent_receipts": recent_receipts,
        "recent_transactions": recent_transactions,
        "low_stock_alerts": alerts,
        "manufacturing": {
            "active_cutting_jobs": active_cutting_jobs,
            "completed_cutting_jobs": len(completed_ops_in_period),
            "total_completed_cutting_jobs": len(completed_ops_all),
            "avg_utilization_pct": avg_utilization_pct,
            "available_remnants_count": len(rem_items),
            "available_remnants_area_mm2": _dec_str(rem_area_mm2.quantize(Decimal("0.01"))),
            "available_remnants_weight_kg": _dec_str(rem_weight_kg.quantize(Decimal("0.001"))),
            "estimated_remnant_value_inr": str(rem_val_inr)
            if (can_read_financial and rem_has_cost)
            else None,
            "realized_remnant_reuse_count": realized_reuse_count,
            "realized_remnant_value_inr": str(realized_reuse_val)
            if (can_read_financial and realized_has_cost)
            else None,
            "scrap_area_mm2": _dec_str(total_scrap_area_mm2.quantize(Decimal("0.01"))),
            "scrap_weight_kg": _dec_str(total_scrap_weight_kg.quantize(Decimal("0.001"))),
            "scrap_value_inr": str(scrap_val_inr)
            if (can_read_financial and scrap_has_cost)
            else None,
            "active_assembly_orders": active_assembly_orders,
            "finished_products_count": finished_products_count,
        },
    }


def build_warehouse_tree(
    db: Session,
    *,
    org_id: uuid.UUID,
    can_read_financial: bool,
    sample_filter: str = "all",
) -> list[dict[str, Any]]:
    """Return real Warehouse → StorageLocation hierarchy with balances & optional capacity util."""
    warehouses = list(
        db.scalars(
            select(Warehouse).where(Warehouse.org_id == org_id).order_by(Warehouse.code.asc())
        ).all()
    )
    locations = list(
        db.scalars(
            select(StorageLocation)
            .where(StorageLocation.org_id == org_id)
            .order_by(StorageLocation.code.asc())
        ).all()
    )
    bal_q = (
        select(MaterialLocationBalance, MaterialItem, MaterialBatch)
        .join(MaterialItem, MaterialItem.id == MaterialLocationBalance.material_item_id)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .where(
            MaterialLocationBalance.org_id == org_id,
            MaterialItem.is_archived.is_(False),
        )
    )
    if sample_filter == "sample":
        bal_q = bal_q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        bal_q = bal_q.where(MaterialItem.is_demo.is_(False))
    bal_rows = db.execute(bal_q).all()

    loc_stats: dict[uuid.UUID, dict[str, Any]] = {}
    for bal, item, batch in bal_rows:
        st = loc_stats.setdefault(
            bal.storage_location_id,
            {
                "qty_by_unit": {},
                "known_weight_kg": ZERO,
                "value_inr": ZERO,
                "items_count": 0,
                "restricted_count": 0,
                "reserved_count": 0,
            },
        )
        loc_total = bal.available_qty + bal.reserved_qty + bal.quarantined_qty + bal.rejected_qty
        if loc_total <= ZERO:
            continue
        qu = st["qty_by_unit"]
        qu[bal.unit] = qu.get(bal.unit, ZERO) + loc_total
        st["items_count"] += 1
        eff, _ = get_effective_quality(item, batch)
        if eff != "PASSED" or bal.quarantined_qty > ZERO or bal.rejected_qty > ZERO:
            st["restricted_count"] += 1
        if bal.reserved_qty > ZERO:
            st["reserved_count"] += 1
        if bal.unit.lower() == "kg":
            st["known_weight_kg"] += loc_total
        else:
            w = item.measured_weight_kg or item.calculated_weight_kg
            if w is not None and item.original_qty > ZERO:
                st["known_weight_kg"] += w * (loc_total / item.original_qty)
        if can_read_financial and item.total_cost is not None and item.original_qty > ZERO:
            st["value_inr"] += (item.total_cost * (loc_total / item.original_qty)).quantize(
                TWO_DP, rounding=ROUND_HALF_UP
            )

    nodes_by_id: dict[uuid.UUID, dict[str, Any]] = {}
    for loc in locations:
        loc_st = loc_stats.get(loc.id)
        loc_qu: dict[str, Decimal] = loc_st["qty_by_unit"] if loc_st else {}
        util_pct: str | None = None
        if loc.capacity_qty is not None and loc.capacity_unit and len(loc_qu) <= 1:
            used = loc_qu.get(loc.capacity_unit, ZERO)
            util_pct = str((used / loc.capacity_qty * Decimal("100")).quantize(Decimal("0.1")))
        nodes_by_id[loc.id] = {
            "id": str(loc.id),
            "code": loc.code,
            "name": loc.name,
            "warehouse_id": str(loc.warehouse_id),
            "parent_location_id": str(loc.parent_location_id) if loc.parent_location_id else None,
            "location_type": loc.location_type,
            "rack_code": loc.rack_code,
            "bin_code": loc.bin_code,
            "is_active": loc.is_active,
            "capacity_qty": _dec_str(loc.capacity_qty) if loc.capacity_qty is not None else None,
            "capacity_unit": loc.capacity_unit,
            "utilization_pct": util_pct,
            "qty_by_unit": {u: _dec_str(v) for u, v in sorted(loc_qu.items())},
            "known_weight_kg": _dec_str(
                loc_st["known_weight_kg"].quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            )
            if loc_st and loc_st["known_weight_kg"] > ZERO
            else "0",
            "value_inr": str(loc_st["value_inr"]) if (can_read_financial and loc_st) else None,
            "items_count": loc_st["items_count"] if loc_st else 0,
            "restricted_count": loc_st["restricted_count"] if loc_st else 0,
            "reserved_count": loc_st["reserved_count"] if loc_st else 0,
            "children": [],
        }

    wh_roots: dict[uuid.UUID, list[dict[str, Any]]] = {w.id: [] for w in warehouses}
    for loc in locations:
        node = nodes_by_id[loc.id]
        if loc.parent_location_id and loc.parent_location_id in nodes_by_id:
            nodes_by_id[loc.parent_location_id]["children"].append(node)
        elif loc.warehouse_id in wh_roots:
            wh_roots[loc.warehouse_id].append(node)

    # Aggregate direct + descendant balances bottom-up (NEVER double-counts nested locations!)
    def _roll_up(node: dict[str, Any]) -> tuple[dict[str, Decimal], int, Decimal, Decimal]:
        qty_map: dict[str, Decimal] = {
            u: Decimal(v) for u, v in node["qty_by_unit"].items()
        }
        cnt = int(node["items_count"])
        wt = Decimal(node["known_weight_kg"])
        val = Decimal(node["value_inr"]) if node["value_inr"] is not None else ZERO
        for ch in node["children"]:
            cq, cc, cw, cv = _roll_up(ch)
            for u, d in cq.items():
                qty_map[u] = qty_map.get(u, ZERO) + d
            cnt += cc
            wt += cw
            val += cv
        node["direct_qty_by_unit"] = dict(node["qty_by_unit"])
        node["aggregated_qty_by_unit"] = {u: _dec_str(v) for u, v in sorted(qty_map.items())}
        node["aggregated_items_count"] = cnt
        node["aggregated_weight_kg"] = _dec_str(
            wt.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        )
        node["aggregated_value_inr"] = (
            str(val.quantize(TWO_DP, rounding=ROUND_HALF_UP)) if can_read_financial else None
        )
        return qty_map, cnt, wt, val

    for roots in wh_roots.values():
        for rnode in roots:
            _roll_up(rnode)

    return [
        {
            "id": str(w.id),
            "code": w.code,
            "name": w.name,
            "address": w.address,
            "is_active": w.is_active,
            "locations": wh_roots.get(w.id, []),
        }
        for w in warehouses
    ]
