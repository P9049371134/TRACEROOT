"""Read-only inventory & financial reconciliation service.

Compares original receipts, immutable stock_ledger entries, current item stock
buckets, active reservations, open issues, location balances, and exact batch
vs. item INR cost allocations. NEVER silently rewrites historical records.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import utc_now
from app.models.inventory_ops import (
    InventoryReservation,
    MaterialIssue,
    MaterialLocationBalance,
    MaterialReturn,
    QuarantineLot,
    ScrapRecord,
)
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.product import ProductAssignment
from app.models.quality import Inspection
from app.schemas.inventory_ops import (
    ReconciliationDiscrepancyDTO,
    ReconciliationReportDTO,
)

ZERO = Decimal("0")

_BUCKET_ATTR = {
    "AVAILABLE": "available_qty",
    "RESERVED": "reserved_qty",
    "ISSUED": "issued_qty",
    "INSTALLED": "installed_qty",
    "REMOVED": "removed_qty",
    "SCRAPPED": "scrapped_qty",
    "CONSUMED_BY_CUTTING": "consumed_by_cutting_qty",
    "QUARANTINED": "quarantined_qty",
    "REJECTED": "rejected_qty",
}


def run_reconciliation(
    db: Session,
    *,
    org_id: uuid.UUID,
    can_read_financial: bool,
    sample_filter: str = "all",
) -> ReconciliationReportDTO:
    """Execute read-only stock, location, reservation, issue & financial reconciliation."""
    discrepancies: list[ReconciliationDiscrepancyDTO] = []

    item_q = select(MaterialItem).where(
        MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False)
    )
    batch_q = select(MaterialBatch).where(
        MaterialBatch.org_id == org_id, MaterialBatch.is_archived.is_(False)
    )
    if sample_filter == "sample":
        item_q = item_q.where(MaterialItem.is_demo.is_(True))
        batch_q = batch_q.where(MaterialBatch.is_demo.is_(True))
    elif sample_filter == "operational":
        item_q = item_q.where(MaterialItem.is_demo.is_(False))
        batch_q = batch_q.where(MaterialBatch.is_demo.is_(False))

    items = list(db.scalars(item_q.order_by(MaterialItem.code.asc())).all())
    batches = list(db.scalars(batch_q.order_by(MaterialBatch.code.asc())).all())
    item_ids = {i.id for i in items}

    # Pre-aggregate per-item related data
    ledger_by_item: dict[uuid.UUID, dict[str, Decimal]] = {}
    for entry in db.scalars(
        select(StockLedgerEntry).where(StockLedgerEntry.org_id == org_id)
    ).all():
        buckets = ledger_by_item.setdefault(entry.material_item_id, {})
        if entry.source_bucket != "EXTERNAL_IN":
            buckets[entry.source_bucket] = buckets.get(entry.source_bucket, ZERO) - entry.quantity
        if entry.destination_bucket != "EXTERNAL_IN":
            buckets[entry.destination_bucket] = (
                buckets.get(entry.destination_bucket, ZERO) + entry.quantity
            )

    res_by_item: dict[uuid.UUID, Decimal] = {}
    for res in db.scalars(
        select(InventoryReservation).where(
            InventoryReservation.org_id == org_id,
            InventoryReservation.status.in_(["ACTIVE", "PARTIALLY_FULFILLED"]),
        )
    ).all():
        res_by_item[res.material_item_id] = (
            res_by_item.get(res.material_item_id, ZERO) + res.remaining_qty
        )

    issue_by_item: dict[uuid.UUID, Decimal] = {}
    for iss in db.scalars(
        select(MaterialIssue).where(
            MaterialIssue.org_id == org_id,
            MaterialIssue.status.in_(["OPEN", "PARTIALLY_RETURNED"]),
        )
    ).all():
        issue_by_item[iss.material_item_id] = issue_by_item.get(iss.material_item_id, ZERO) + (
            iss.quantity - iss.returned_qty
        )

    loc_avail_by_item: dict[uuid.UUID, Decimal] = {}
    loc_res_by_item: dict[uuid.UUID, Decimal] = {}
    loc_qrn_by_item: dict[uuid.UUID, Decimal] = {}
    loc_rej_by_item: dict[uuid.UUID, Decimal] = {}
    has_loc_rows: set[uuid.UUID] = set()
    for bal in db.scalars(
        select(MaterialLocationBalance).where(MaterialLocationBalance.org_id == org_id)
    ).all():
        has_loc_rows.add(bal.material_item_id)
        loc_avail_by_item[bal.material_item_id] = (
            loc_avail_by_item.get(bal.material_item_id, ZERO) + bal.available_qty
        )
        loc_res_by_item[bal.material_item_id] = (
            loc_res_by_item.get(bal.material_item_id, ZERO) + bal.reserved_qty
        )
        loc_qrn_by_item[bal.material_item_id] = (
            loc_qrn_by_item.get(bal.material_item_id, ZERO) + bal.quarantined_qty
        )
        loc_rej_by_item[bal.material_item_id] = (
            loc_rej_by_item.get(bal.material_item_id, ZERO) + bal.rejected_qty
        )

    qrn_by_item: dict[uuid.UUID, Decimal] = {}
    qrn_return_ids: set[uuid.UUID] = set()
    for ql in db.scalars(select(QuarantineLot).where(QuarantineLot.org_id == org_id)).all():
        if ql.source_return_id is not None:
            qrn_return_ids.add(ql.source_return_id)
        if ql.status in {"OPEN", "PARTIALLY_RESOLVED"}:
            qrn_by_item[ql.material_item_id] = (
                qrn_by_item.get(ql.material_item_id, ZERO) + ql.remaining_qty
            )

    items_by_batch: dict[uuid.UUID, list[MaterialItem]] = {}
    for item in items:
        items_by_batch.setdefault(item.batch_id, []).append(item)

        # 1. Stock bucket conservation
        bucket_sum = (
            item.available_qty
            + item.reserved_qty
            + item.issued_qty
            + item.installed_qty
            + item.removed_qty
            + item.scrapped_qty
            + item.consumed_by_cutting_qty
            + item.quarantined_qty
            + item.rejected_qty
        )
        if bucket_sum != item.original_qty:
            discrepancies.append(
                ReconciliationDiscrepancyDTO(
                    check_type="BUCKET_CONSERVATION",
                    severity="CRITICAL",
                    entity_type="material_item",
                    entity_id=item.id,
                    entity_code=item.code,
                    expected_value=str(item.original_qty),
                    actual_value=str(bucket_sum),
                    difference=str(bucket_sum - item.original_qty),
                    message="Sum of stock buckets does not equal original quantity.",
                )
            )

        # 2. Ledger-derived balances vs stored bucket balances
        led_buckets = ledger_by_item.get(item.id, {})
        for bucket_name, attr_name in _BUCKET_ATTR.items():
            stored_val: Decimal = getattr(item, attr_name)
            ledger_val = led_buckets.get(bucket_name, ZERO)
            if stored_val != ledger_val:
                discrepancies.append(
                    ReconciliationDiscrepancyDTO(
                        check_type="LEDGER_MISMATCH",
                        severity="CRITICAL",
                        entity_type="material_item",
                        entity_id=item.id,
                        entity_code=item.code,
                        expected_value=str(ledger_val),
                        actual_value=str(stored_val),
                        difference=str(stored_val - ledger_val),
                        message=f"Bucket {bucket_name} differs from immutable stock ledger sum.",
                    )
                )

        # 3. Active reservations vs reserved_qty
        res_sum = res_by_item.get(item.id, ZERO)
        if res_sum != item.reserved_qty:
            discrepancies.append(
                ReconciliationDiscrepancyDTO(
                    check_type="RESERVATION_MISMATCH",
                    severity="CRITICAL",
                    entity_type="material_item",
                    entity_id=item.id,
                    entity_code=item.code,
                    expected_value=str(res_sum),
                    actual_value=str(item.reserved_qty),
                    difference=str(item.reserved_qty - res_sum),
                    message="Active reservation remaining sum differs from item reserved_qty.",
                )
            )

        # 4. Open issues vs issued_qty
        iss_sum = issue_by_item.get(item.id, ZERO)
        if iss_sum != item.issued_qty:
            discrepancies.append(
                ReconciliationDiscrepancyDTO(
                    check_type="ISSUE_MISMATCH",
                    severity="CRITICAL",
                    entity_type="material_item",
                    entity_id=item.id,
                    entity_code=item.code,
                    expected_value=str(iss_sum),
                    actual_value=str(item.issued_qty),
                    difference=str(item.issued_qty - iss_sum),
                    message="Outstanding issued quantity differs from item issued_qty.",
                )
            )

        # 5. Location balances vs item available_qty / reserved_qty
        if item.id in has_loc_rows:
            loc_avail = loc_avail_by_item.get(item.id, ZERO)
            if loc_avail != item.available_qty:
                discrepancies.append(
                    ReconciliationDiscrepancyDTO(
                        check_type="LOCATION_AVAILABLE_MISMATCH",
                        severity="CRITICAL",
                        entity_type="material_item",
                        entity_id=item.id,
                        entity_code=item.code,
                        expected_value=str(item.available_qty),
                        actual_value=str(loc_avail),
                        difference=str(loc_avail - item.available_qty),
                        message=(
                            "Sum of location available balances differs from item available_qty."
                        ),
                    )
                )
            loc_res = loc_res_by_item.get(item.id, ZERO)
            if loc_res != item.reserved_qty:
                discrepancies.append(
                    ReconciliationDiscrepancyDTO(
                        check_type="LOCATION_RESERVED_MISMATCH",
                        severity="CRITICAL",
                        entity_type="material_item",
                        entity_id=item.id,
                        entity_code=item.code,
                        expected_value=str(item.reserved_qty),
                        actual_value=str(loc_res),
                        difference=str(loc_res - item.reserved_qty),
                        message="Sum of location reserved balances differs from item reserved_qty.",
                    )
                )
            loc_qrn = loc_qrn_by_item.get(item.id, ZERO)
            if loc_qrn != item.quarantined_qty:
                discrepancies.append(
                    ReconciliationDiscrepancyDTO(
                        check_type="LOCATION_QUARANTINE_MISMATCH",
                        severity="CRITICAL",
                        entity_type="material_item",
                        entity_id=item.id,
                        entity_code=item.code,
                        expected_value=str(item.quarantined_qty),
                        actual_value=str(loc_qrn),
                        difference=str(loc_qrn - item.quarantined_qty),
                        message=(
                            "Sum of location quarantined balances differs from "
                            "item quarantined_qty."
                        ),
                    )
                )
            loc_rej = loc_rej_by_item.get(item.id, ZERO)
            if loc_rej != item.rejected_qty:
                discrepancies.append(
                    ReconciliationDiscrepancyDTO(
                        check_type="LOCATION_REJECTED_MISMATCH",
                        severity="CRITICAL",
                        entity_type="material_item",
                        entity_id=item.id,
                        entity_code=item.code,
                        expected_value=str(item.rejected_qty),
                        actual_value=str(loc_rej),
                        difference=str(loc_rej - item.rejected_qty),
                        message=(
                            "Sum of location rejected balances differs from "
                            "item rejected_qty."
                        ),
                    )
                )

    # 5b. Quarantine lot sum (+ pending assembly-removal quarantine) vs item quarantined_qty
    removed_asg_by_item: dict[uuid.UUID, Decimal] = {}
    pending_reins_ids = set(
        db.scalars(
            select(Inspection.material_item_id).where(
                Inspection.org_id == org_id,
                Inspection.material_item_id.is_not(None),
                Inspection.inspection_type == "RETURN_INSPECTION",
                Inspection.result == "PENDING",
            )
        ).all()
    )
    if pending_reins_ids:
        for asg_row in db.scalars(
            select(ProductAssignment).where(
                ProductAssignment.org_id == org_id,
                ProductAssignment.status == "REMOVED",
                ProductAssignment.quarantine_lot_id.is_(None),
                ProductAssignment.material_item_id.in_(pending_reins_ids),
            )
        ).all():
            removed_asg_by_item[asg_row.material_item_id] = (
                removed_asg_by_item.get(asg_row.material_item_id, ZERO) + asg_row.quantity
            )

    for item in items:
        if item.quarantined_qty == ZERO and item.id not in qrn_by_item:
            continue
        qrn_sum = qrn_by_item.get(item.id, ZERO) + removed_asg_by_item.get(item.id, ZERO)
        if qrn_sum != item.quarantined_qty:
            discrepancies.append(
                ReconciliationDiscrepancyDTO(
                    check_type="QUARANTINE_LOT_MISMATCH",
                    severity="CRITICAL",
                    entity_type="material_item",
                    entity_id=item.id,
                    entity_code=item.code,
                    expected_value=str(qrn_sum),
                    actual_value=str(item.quarantined_qty),
                    difference=str(item.quarantined_qty - qrn_sum),
                    message="Open quarantine lot remaining sum differs from item quarantined_qty.",
                )
            )

    # 5c. Read-only diagnostic: flag any legacy inspection-required return lacking a quarantine lot
    for ret in db.scalars(
        select(MaterialReturn).where(
            MaterialReturn.org_id == org_id,
            MaterialReturn.requires_inspection.is_(True),
        )
    ).all():
        if sample_filter != "all" and ret.material_item_id not in item_ids:
            continue
        if ret.id not in qrn_return_ids:
            discrepancies.append(
                ReconciliationDiscrepancyDTO(
                    check_type="LEGACY_RETURN_UNQUARANTINED",
                    severity="WARNING",
                    entity_type="material_item",
                    entity_id=ret.material_item_id,
                    entity_code=ret.code,
                    expected_value="QUARANTINED",
                    actual_value="AVAILABLE",
                    difference=str(ret.quantity),
                    message=(
                        "Historical inspection-required return has no linked quarantine lot "
                        "(read-only finding; review manually before production use)."
                    ),
                )
            )

    # 5d. Read-only diagnostic: flag legacy auto-scrap records created by pre-1E.1 quarantine reject
    for scr in db.scalars(
        select(ScrapRecord).where(
            ScrapRecord.org_id == org_id,
            ScrapRecord.idempotency_key.like("qrn-scr:%"),
        )
    ).all():
        if sample_filter != "all" and scr.material_item_id not in item_ids:
            continue
        discrepancies.append(
            ReconciliationDiscrepancyDTO(
                check_type="LEGACY_AUTO_SCRAP_FROM_QUARANTINE",
                severity="WARNING",
                entity_type="scrap_record",
                entity_id=scr.id,
                entity_code=scr.code,
                expected_value="REJECTED",
                actual_value="SCRAPPED",
                difference=str(scr.quantity),
                message=(
                    "Historical scrap record was auto-generated during pre-1E.1 quarantine "
                    "rejection (read-only finding; review manually without rewriting history)."
                ),
            )
        )

    # 6. Financial allocation check (batch purchase_cost == sum of GOODS_RECEIPT item total_cost)
    # Exclude CUTTING_OPERATION children so consumed parents & outputs are never double-counted.
    for batch in batches:
        b_items = [
            i for i in items_by_batch.get(batch.id, []) if i.creation_source == "GOODS_RECEIPT"
        ]
        if (
            batch.purchase_cost is not None
            and b_items
            and all(i.total_cost is not None for i in b_items)
        ):
            item_cost_sum = sum((i.total_cost for i in b_items if i.total_cost is not None), ZERO)
            if item_cost_sum != batch.purchase_cost:
                if can_read_financial:
                    expected_v = str(batch.purchase_cost)
                    actual_v = str(item_cost_sum)
                    diff_v = str(item_cost_sum - batch.purchase_cost)
                else:
                    expected_v = "[RESTRICTED]"
                    actual_v = "[RESTRICTED]"
                    diff_v = "[RESTRICTED]"
                discrepancies.append(
                    ReconciliationDiscrepancyDTO(
                        check_type="FINANCIAL_ALLOCATION_MISMATCH",
                        severity="WARNING",
                        entity_type="material_batch",
                        entity_id=batch.id,
                        entity_code=batch.code,
                        expected_value=expected_v,
                        actual_value=actual_v,
                        difference=diff_v,
                        message=(
                            "Sum of allocated item costs does not equal batch purchase cost "
                            "(read-only finding; historical records are never silently rewritten)."
                        ),
                    )
                )

    return ReconciliationReportDTO(
        generated_at=utc_now().isoformat(),
        items_checked=len(items),
        batches_checked=len(batches),
        is_balanced=len(discrepancies) == 0,
        discrepancy_count=len(discrepancies),
        discrepancies=discrepancies,
    )
