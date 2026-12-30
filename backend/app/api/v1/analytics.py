"""Dashboard analytics, low-stock alerts, warehouse hierarchy & report export APIs."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.core.tz import date_bounds_to_utc, resolve_tz
from app.db.base import utc_now
from app.models.inventory_ops import (
    InventoryReservation,
    LowStockThreshold,
    MaterialLocationBalance,
    ScrapRecord,
)
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import GoodsReceipt, MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.quality import Inspection
from app.schemas.inventory_ops import (
    LowStockThresholdCreate,
    LowStockThresholdDTO,
    LowStockThresholdUpdate,
)
from app.services.analytics_service import (
    build_dashboard_analytics,
    build_warehouse_tree,
    evaluate_thresholds,
)
from app.services.auth_service import AuthError
from app.services.export_service import (
    export_csv,
    export_pdf,
    export_xlsx,
    format_local_timestamp,
)
from app.services.inventory_tx_service import get_effective_quality
from app.services.reconciliation_service import run_reconciliation

router = APIRouter(tags=["analytics-reports"])


MAX_REPORT_ROWS = 10_000


def _check_report_limit(rows: list[Any], report_type: str) -> None:
    if len(rows) > MAX_REPORT_ROWS:
        raise AuthError(
            422,
            "EXPORT_LIMIT_EXCEEDED",
            f"Report '{report_type}' exceeds {MAX_REPORT_ROWS} rows. Narrow the date range.",
        )


@router.get("/analytics/dashboard")
def get_dashboard(
    preset: str = Query(default="last_30d"),
    date_from: date | None = Query(default=None),  # noqa: B008
    date_to: date | None = Query(default=None),  # noqa: B008
    material_grade_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    warehouse_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    unit: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    return build_dashboard_analytics(
        db,
        org=ctx.organization,
        can_read_financial=("financial.read" in ctx.permissions),
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        material_grade_id=material_grade_id,
        warehouse_id=warehouse_id,
        unit_filter=unit,
        sample_filter=sample_filter,
    )


@router.get("/analytics/warehouse-tree")
def get_warehouse_tree(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("warehouses.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    return build_warehouse_tree(
        db,
        org_id=ctx.organization.id,
        can_read_financial=("financial.read" in ctx.permissions),
        sample_filter=sample_filter,
    )


# ---- Low-stock Thresholds ----


@router.get("/analytics/thresholds", response_model=list[LowStockThresholdDTO])
def list_thresholds(
    ctx: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[LowStockThresholdDTO]:
    assert ctx.organization is not None
    return evaluate_thresholds(db, org_id=ctx.organization.id, active_only=False)


@router.post("/analytics/thresholds", response_model=LowStockThresholdDTO, status_code=201)
def create_threshold(
    payload: LowStockThresholdCreate,
    ctx: AuthContext = Depends(require_permission("warehouses.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LowStockThresholdDTO:
    assert ctx.organization is not None
    grade = db.scalar(
        select(MaterialGrade).where(
            MaterialGrade.org_id == ctx.organization.id,
            MaterialGrade.id == payload.material_grade_id,
        )
    )
    if grade is None:
        raise AuthError(404, "GRADE_NOT_FOUND", "Material grade not found.")
    if payload.warehouse_id is not None:
        wh = db.scalar(
            select(Warehouse).where(
                Warehouse.org_id == ctx.organization.id, Warehouse.id == payload.warehouse_id
            )
        )
        if wh is None:
            raise AuthError(404, "WAREHOUSE_NOT_FOUND", "Warehouse not found.")

    th = LowStockThreshold(
        org_id=ctx.organization.id,
        material_grade_id=payload.material_grade_id,
        shape_type=payload.shape_type.strip().upper() if payload.shape_type else None,
        thickness_mm=payload.thickness_mm,
        warehouse_id=payload.warehouse_id,
        unit=payload.unit.strip(),
        min_qty=payload.min_qty,
        notes=payload.notes.strip() if payload.notes else None,
        is_active=True,
    )
    db.add(th)
    db.commit()
    all_t = evaluate_thresholds(db, org_id=ctx.organization.id, active_only=False)
    return next(t for t in all_t if t.id == th.id)


@router.patch("/analytics/thresholds/{threshold_id}", response_model=LowStockThresholdDTO)
def update_threshold(
    threshold_id: uuid.UUID,
    payload: LowStockThresholdUpdate,
    ctx: AuthContext = Depends(require_permission("warehouses.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LowStockThresholdDTO:
    assert ctx.organization is not None
    th = db.scalar(
        select(LowStockThreshold).where(
            LowStockThreshold.org_id == ctx.organization.id,
            LowStockThreshold.id == threshold_id,
        )
    )
    if th is None:
        raise AuthError(404, "THRESHOLD_NOT_FOUND", "Threshold not found.")
    if th.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "Threshold was updated concurrently.")
    if payload.min_qty is not None:
        th.min_qty = payload.min_qty
    if payload.notes is not None:
        th.notes = payload.notes.strip() or None
    if payload.is_active is not None:
        th.is_active = payload.is_active
    th.version += 1
    db.commit()
    all_t = evaluate_thresholds(db, org_id=ctx.organization.id, active_only=False)
    return next(t for t in all_t if t.id == th.id)


# ---- Reports & Exports (CSV / XLSX / PDF) ----


def _collect_report_data(
    db: Session,
    *,
    report_type: str,
    ctx: AuthContext,
    date_from: date | None,
    date_to: date | None,
    sample_filter: str = "all",
) -> tuple[str, list[str], list[list[Any]]]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    tz_name = ctx.organization.timezone or "Asia/Kolkata"
    can_fin = "financial.read" in ctx.permissions
    want_demo: bool | None = (
        True if sample_filter == "sample" else (False if sample_filter == "operational" else None)
    )

    if report_type == "stock":
        headers = [
            "Material Code",
            "Batch Code",
            "Heat No",
            "Grade",
            "Shape",
            "Available",
            "Reserved",
            "Issued",
            "Quarantined",
            "Scrapped",
            "Unit",
            "Est Weight (kg)",
            "Warehouse",
            "Location",
            "Effective QC",
            "Status",
        ]
        if can_fin:
            headers.append("Allocated Cost (INR)")
        stk_stmt = (
            select(
                MaterialItem,
                MaterialBatch,
                MaterialGrade.grade_name,
                Warehouse.name,
                StorageLocation.code,
            )
            .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
            .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
            .outerjoin(Warehouse, Warehouse.id == MaterialItem.warehouse_id)
            .outerjoin(StorageLocation, StorageLocation.id == MaterialItem.storage_location_id)
            .where(MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False))
        )
        if want_demo is not None:
            stk_stmt = stk_stmt.where(MaterialItem.is_demo.is_(want_demo))
        rows_q = db.execute(
            stk_stmt.order_by(MaterialItem.code.asc()).limit(MAX_REPORT_ROWS + 1)
        ).all()
        _check_report_limit(rows_q, report_type)
        rows: list[list[Any]] = []
        for i, b, g_name, wh_name, loc_code in rows_q:
            eff, _ = get_effective_quality(i, b)
            r: list[Any] = [
                i.code,
                b.code,
                b.heat_number,
                g_name,
                i.shape_type,
                i.available_qty,
                i.reserved_qty,
                i.issued_qty,
                i.quarantined_qty,
                i.scrapped_qty,
                i.unit,
                i.calculated_weight_kg or "",
                wh_name or "",
                loc_code or "",
                eff,
                i.status,
            ]
            if can_fin:
                r.append(i.total_cost if i.total_cost is not None else "Unavailable")
            rows.append(r)
        return "Current Stock Report", headers, rows

    if report_type == "receipts":
        headers = [
            "Receipt Code",
            "Batch Code",
            "Heat No",
            "Received Date",
            "Items",
            "Est Weight (kg)",
        ]
        if can_fin:
            headers.append("Total Cost (INR)")
        q = (
            select(GoodsReceipt, MaterialBatch)
            .join(MaterialBatch, MaterialBatch.id == GoodsReceipt.batch_id)
            .where(GoodsReceipt.org_id == org_id)
            .order_by(desc(MaterialBatch.received_date))
        )
        if date_from:
            q = q.where(MaterialBatch.received_date >= date_from)
        if date_to:
            q = q.where(MaterialBatch.received_date <= date_to)
        if want_demo is not None:
            q = q.where(MaterialBatch.is_demo.is_(want_demo))
        q_rows = db.execute(q.limit(MAX_REPORT_ROWS + 1)).all()
        _check_report_limit(q_rows, report_type)
        rows = []
        for gr, b in q_rows:
            r = [
                gr.code,
                b.code,
                b.heat_number,
                b.received_date.isoformat(),
                gr.item_count,
                gr.total_estimated_weight_kg or "",
            ]
            if can_fin:
                r.append(gr.total_cost_inr if gr.total_cost_inr is not None else "Unavailable")
            rows.append(r)
        return "Goods Receipt Report", headers, rows

    if report_type == "transactions":
        headers = [
            "Timestamp (UTC)",
            "Material Code",
            "Reason",
            "From Bucket",
            "To Bucket",
            "Quantity",
            "Unit",
            "Notes",
        ]
        tx_q = (
            select(StockLedgerEntry, MaterialItem.code)
            .join(MaterialItem, MaterialItem.id == StockLedgerEntry.material_item_id)
            .where(StockLedgerEntry.org_id == org_id)
            .order_by(desc(StockLedgerEntry.created_at))
        )
        if date_from:
            s_utc, _ = date_bounds_to_utc(date_from, date_from, tz_name)
            tx_q = tx_q.where(StockLedgerEntry.created_at >= s_utc)
        if date_to:
            _, e_utc = date_bounds_to_utc(date_to, date_to, tz_name)
            tx_q = tx_q.where(StockLedgerEntry.created_at < e_utc)
        if want_demo is not None:
            tx_q = tx_q.where(MaterialItem.is_demo.is_(want_demo))
        tx_rows = db.execute(tx_q.limit(MAX_REPORT_ROWS + 1)).all()
        _check_report_limit(tx_rows, report_type)
        rows = [
            [
                e.created_at.isoformat(),
                mc,
                e.reason,
                e.source_bucket,
                e.destination_bucket,
                e.quantity,
                e.unit,
                e.notes or "",
            ]
            for e, mc in tx_rows
        ]
        return "Stock Transaction Report", headers, rows

    if report_type == "reservations":
        headers = [
            "Reservation Code",
            "Material Code",
            "Job Ref",
            "Reserved Qty",
            "Remaining Qty",
            "Unit",
            "Expires At (UTC)",
            "Status",
        ]
        res_stmt = (
            select(InventoryReservation, MaterialItem.code)
            .join(MaterialItem, MaterialItem.id == InventoryReservation.material_item_id)
            .where(InventoryReservation.org_id == org_id)
        )
        if want_demo is not None:
            res_stmt = res_stmt.where(MaterialItem.is_demo.is_(want_demo))
        res_rows = db.execute(
            res_stmt.order_by(desc(InventoryReservation.reserved_at)).limit(MAX_REPORT_ROWS + 1)
        ).all()
        _check_report_limit(res_rows, report_type)
        rows = [
            [
                r.code,
                mc,
                r.production_ref,
                r.quantity,
                r.remaining_qty,
                r.unit,
                r.expires_at.isoformat() if r.expires_at else "",
                r.status,
            ]
            for r, mc in res_rows
        ]
        return "Reservation Report", headers, rows

    if report_type == "warehouse_stock":
        headers = [
            "Warehouse",
            "Location Code",
            "Material Code",
            "Available",
            "Reserved",
            "Quarantined",
            "Unit",
        ]
        ws_stmt = (
            select(
                MaterialLocationBalance, Warehouse.name, StorageLocation.code, MaterialItem.code
            )
            .join(Warehouse, Warehouse.id == MaterialLocationBalance.warehouse_id)
            .join(
                StorageLocation,
                StorageLocation.id == MaterialLocationBalance.storage_location_id,
            )
            .join(MaterialItem, MaterialItem.id == MaterialLocationBalance.material_item_id)
            .where(MaterialLocationBalance.org_id == org_id)
        )
        if want_demo is not None:
            ws_stmt = ws_stmt.where(MaterialItem.is_demo.is_(want_demo))
        ws_rows = db.execute(
            ws_stmt.order_by(Warehouse.name.asc(), StorageLocation.code.asc()).limit(
                MAX_REPORT_ROWS + 1
            )
        ).all()
        _check_report_limit(ws_rows, report_type)
        rows = [
            [wh_n, lc, mc, b.available_qty, b.reserved_qty, b.quarantined_qty, b.unit]
            for b, wh_n, lc, mc in ws_rows
        ]
        return "Warehouse Stock Report", headers, rows

    if report_type == "inspections":
        headers = ["Inspection Code", "Date", "Target", "Type", "Result", "Inspector", "Remarks"]
        ins_stmt = select(Inspection).where(Inspection.org_id == org_id)
        if want_demo is not None:
            d_items = select(MaterialItem.id).where(
                MaterialItem.org_id == org_id, MaterialItem.is_demo.is_(want_demo)
            )
            d_batches = select(MaterialBatch.id).where(
                MaterialBatch.org_id == org_id, MaterialBatch.is_demo.is_(want_demo)
            )
            ins_stmt = ins_stmt.where(
                or_(
                    Inspection.material_item_id.in_(d_items),
                    (Inspection.material_item_id.is_(None) & Inspection.batch_id.in_(d_batches)),
                )
            )
        ins_rows = list(
            db.scalars(
                ins_stmt.order_by(desc(Inspection.recorded_at)).limit(MAX_REPORT_ROWS + 1)
            ).all()
        )
        _check_report_limit(ins_rows, report_type)
        rows = [
            [
                ins.code,
                ins.inspection_date.isoformat(),
                "Batch" if ins.batch_id else "Item",
                ins.inspection_type,
                ins.result,
                ins.inspector_name or "",
                ins.remarks or "",
            ]
            for ins in ins_rows
        ]
        return "Quality Inspection Report", headers, rows

    if report_type == "scrap":
        headers = [
            "Scrap Code",
            "Material Code",
            "Quantity",
            "Unit",
            "Reason",
            "Remarks",
            "Timestamp (UTC)",
        ]
        if can_fin:
            headers.append("Allocated Cost (INR)")
        scr_stmt = (
            select(ScrapRecord, MaterialItem.code)
            .join(MaterialItem, MaterialItem.id == ScrapRecord.material_item_id)
            .where(ScrapRecord.org_id == org_id)
        )
        if want_demo is not None:
            scr_stmt = scr_stmt.where(MaterialItem.is_demo.is_(want_demo))
        scr_rows = db.execute(
            scr_stmt.order_by(desc(ScrapRecord.scrapped_at)).limit(MAX_REPORT_ROWS + 1)
        ).all()
        _check_report_limit(scr_rows, report_type)
        rows = []
        for s, mc in scr_rows:
            r = [
                s.code,
                mc,
                s.quantity,
                s.unit,
                s.reason_code,
                s.remarks,
                s.scrapped_at.isoformat(),
            ]
            if can_fin:
                r.append(
                    s.allocated_cost_inr if s.allocated_cost_inr is not None else "Unavailable"
                )
            rows.append(r)
        return "Scrap Report", headers, rows

    if report_type == "valuation":
        if not can_fin:
            raise AuthError(
                403, "FORBIDDEN", "Permission financial.read is required for valuation reports."
            )
        headers = [
            "Material Code",
            "Batch Code",
            "Grade",
            "On-Hand Qty",
            "Unit",
            "Original Cost (INR)",
            "Estimated On-Hand Value (INR)",
        ]
        val_stmt = (
            select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
            .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
            .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
            .where(MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False))
        )
        if want_demo is not None:
            val_stmt = val_stmt.where(MaterialItem.is_demo.is_(want_demo))
        val_rows = db.execute(
            val_stmt.order_by(MaterialItem.code.asc()).limit(MAX_REPORT_ROWS + 1)
        ).all()
        _check_report_limit(val_rows, report_type)
        rows = []
        for i, b, g_name in val_rows:
            on_hand = (
                i.available_qty
                + i.reserved_qty
                + i.issued_qty
                + i.quarantined_qty
                + i.rejected_qty
            )
            val: Any = (
                (i.total_cost * on_hand / i.original_qty).quantize(Decimal("0.01"))
                if (i.total_cost is not None and i.original_qty > 0)
                else "Unavailable"
            )
            rows.append(
                [
                    i.code,
                    b.code,
                    g_name,
                    on_hand,
                    i.unit,
                    i.total_cost if i.total_cost is not None else "Unavailable",
                    val,
                ]
            )
        return "Inventory Valuation Report", headers, rows

    if report_type == "reconciliation":
        if "inventory.reconcile" not in ctx.permissions:
            raise AuthError(403, "FORBIDDEN", "Permission inventory.reconcile is required.")
        rec = run_reconciliation(
            db, org_id=org_id, can_read_financial=can_fin, sample_filter=sample_filter
        )
        headers = [
            "Check",
            "Severity",
            "Entity Type",
            "Code",
            "Expected",
            "Actual",
            "Difference",
            "Message",
        ]
        rows = [
            [
                d.check_type,
                d.severity,
                d.entity_type,
                d.entity_code,
                d.expected_value,
                d.actual_value,
                d.difference,
                d.message,
            ]
            for d in rec.discrepancies
        ]
        return "Reconciliation Discrepancy Report", headers, rows

    raise AuthError(404, "REPORT_NOT_FOUND", f"Unknown report type: {report_type}")


@router.get("/reports/{report_type}/export")
def export_report(
    report_type: str,
    format: str = Query(default="csv"),
    date_from: date | None = Query(default=None),  # noqa: B008
    date_to: date | None = Query(default=None),  # noqa: B008
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("reports.export")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    fmt = format.strip().lower()
    if fmt not in {"csv", "xlsx", "pdf"}:
        raise AuthError(422, "UNSUPPORTED_FORMAT", "Format must be csv, xlsx, or pdf.")

    title, headers, rows = _collect_report_data(
        db,
        report_type=report_type,
        ctx=ctx,
        date_from=date_from,
        date_to=date_to,
        sample_filter=sample_filter,
    )
    tz_name = ctx.organization.timezone or "Asia/Kolkata"
    gen_local = format_local_timestamp(utc_now().astimezone(resolve_tz(tz_name)), tz_name)
    flt = " ".join(
        p
        for p in [f"from={date_from}" if date_from else "", f"to={date_to}" if date_to else ""]
        if p
    )

    sec_headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    if fmt == "csv":
        data = export_csv(
            title=title,
            factory_name=ctx.organization.name,
            generated_at_local=gen_local,
            filters_summary=flt,
            headers=headers,
            rows=rows,
        )
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="traceroot-{report_type}.csv"',
                **sec_headers,
            },
        )
    if fmt == "xlsx":
        data = export_xlsx(
            title=title,
            factory_name=ctx.organization.name,
            generated_at_local=gen_local,
            filters_summary=flt,
            headers=headers,
            rows=rows,
        )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="traceroot-{report_type}.xlsx"',
                **sec_headers,
            },
        )
    data = export_pdf(
        title=title,
        factory_name=ctx.organization.name,
        generated_at_local=gen_local,
        filters_summary=flt,
        headers=headers,
        rows=rows,
    )
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="traceroot-{report_type}.pdf"',
            **sec_headers,
        },
    )
