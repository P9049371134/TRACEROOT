"""Intelligent remnant recommendation engine & dashboard metrics.

Evaluates actual geometric fit (preserving previous cutouts/holes) using the
true-shape nesting engine and always reports fair proportional cost comparisons
(never claiming full new-sheet purchase value as savings when only a fraction is used).
"""

from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base import utc_now
from app.models.cutting import CuttingInput, CuttingOperation
from app.models.master_data import MaterialGrade, StorageLocation
from app.models.material import MaterialBatch, MaterialItem
from app.services.inventory_tx_service import get_effective_quality
from app.services.nesting_service import run_true_shape_nesting

ZERO = Decimal("0")
TWO_DP = Decimal("0.01")


def _build_stock_spec(item: MaterialItem) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "label": item.code,
        "shape_type": item.shape_type,
        "length_mm": float(item.length_mm) if item.length_mm is not None else None,
        "width_mm": float(item.width_mm) if item.width_mm is not None else None,
        "diameter_mm": float(item.diameter_mm) if item.diameter_mm is not None else None,
        "inner_diameter_mm": (
            float(item.inner_diameter_mm) if item.inner_diameter_mm is not None else None
        ),
        "base_mm": float(item.base_mm) if item.base_mm is not None else None,
        "height_mm": float(item.height_mm) if item.height_mm is not None else None,
        "geometry_json": item.geometry_json,
    }


def build_remnant_dashboard(
    db: Session,
    *,
    org_id: uuid.UUID,
    can_read_financial: bool,
    sample_filter: str = "all",
) -> dict[str, Any]:
    """Compute real PostgreSQL remnant utilization, aging, reuse & proportional value metrics."""
    q = (
        select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .where(
            MaterialItem.org_id == org_id,
            MaterialItem.shape_type == "REUSABLE_REMNANT",
            MaterialItem.is_archived.is_(False),
        )
    )
    if sample_filter == "sample":
        q = q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(MaterialItem.is_demo.is_(False))
    rows = db.execute(q).all()

    now = utc_now()
    available_count = 0
    total_area_mm2 = ZERO
    total_weight_kg = ZERO
    recoverable_val = ZERO
    has_val = False
    scrapped_count = 0
    scrapped_weight_kg = ZERO
    aging = {"0_30d": 0, "31_90d": 0, "91_180d": 0, "over_180d": 0}
    by_grade: dict[str, dict[str, Any]] = {}

    for item, batch, gname in rows:
        if item.scrapped_qty > ZERO and item.available_qty <= ZERO:
            scrapped_count += 1
            w = item.measured_weight_kg or item.calculated_weight_kg
            if w is not None and item.original_qty > ZERO:
                scrapped_weight_kg += w * (item.scrapped_qty / item.original_qty)
            continue
        if item.available_qty <= ZERO:
            continue
        eff_q, _ = get_effective_quality(item, batch)
        if eff_q != "PASSED":
            continue
        available_count += 1
        ratio = item.available_qty / item.original_qty if item.original_qty > ZERO else ZERO
        a = (item.area_mm2 or ZERO) * ratio
        w = (item.measured_weight_kg or item.calculated_weight_kg or ZERO) * ratio
        total_area_mm2 += a
        total_weight_kg += w

        if can_read_financial and item.total_cost is not None:
            recoverable_val += (item.total_cost * ratio).quantize(TWO_DP, rounding=ROUND_HALF_UP)
            has_val = True

        age_days = max(0, (now - item.created_at).days)
        if age_days <= 30:
            aging["0_30d"] += 1
        elif age_days <= 90:
            aging["31_90d"] += 1
        elif age_days <= 180:
            aging["91_180d"] += 1
        else:
            aging["over_180d"] += 1

        gb = by_grade.setdefault(
            gname, {"grade_name": gname, "count": 0, "area_mm2": ZERO, "weight_kg": ZERO}
        )
        gb["count"] += 1
        gb["area_mm2"] += a
        gb["weight_kg"] += w

    # Historical remnant reuse in completed cutting operations
    reuse_q = (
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
        reuse_q = reuse_q.where(CuttingOperation.is_demo.is_(True))
    elif sample_filter == "operational":
        reuse_q = reuse_q.where(CuttingOperation.is_demo.is_(False))
    reused_rows = db.execute(reuse_q).all()
    reused_count = len(reused_rows)
    reused_weight_kg = ZERO
    realized_value = ZERO
    realized_has_val = False
    for ci, rem in reused_rows:
        ratio = ci.consumed_qty / rem.original_qty if rem.original_qty > ZERO else ZERO
        w = rem.measured_weight_kg or rem.calculated_weight_kg
        if w is not None:
            reused_weight_kg += w * ratio
        if can_read_financial and rem.total_cost is not None:
            realized_value += (rem.total_cost * ratio).quantize(TWO_DP, rounding=ROUND_HALF_UP)
            realized_has_val = True

    return {
        "available_count": available_count,
        "total_area_mm2": str(total_area_mm2.quantize(Decimal("0.01"))),
        "total_weight_kg": str(total_weight_kg.quantize(Decimal("0.001"))),
        "estimated_recoverable_value_inr": (
            str(recoverable_val) if (can_read_financial and has_val) else None
        ),
        "reused_cutting_count": reused_count,
        "reused_weight_kg": str(reused_weight_kg.quantize(Decimal("0.001"))),
        "realized_remnant_value_inr": (
            str(realized_value) if (can_read_financial and realized_has_val) else None
        ),
        "scrapped_remnants_count": scrapped_count,
        "scrapped_remnants_weight_kg": str(scrapped_weight_kg.quantize(Decimal("0.001"))),
        "aging_buckets": aging,
        "by_grade": [
            {
                "grade_name": g["grade_name"],
                "count": g["count"],
                "area_mm2": str(Decimal(g["area_mm2"]).quantize(Decimal("0.01"))),
                "weight_kg": str(Decimal(g["weight_kg"]).quantize(Decimal("0.001"))),
            }
            for g in sorted(by_grade.values(), key=lambda x: -x["count"])
        ],
        "cost_policy_notice": (
            "Recoverable and reused values reflect strictly proportional allocated cost "
            "of the remnant area — never full new-sheet purchase price."
        ),
    }


def recommend_remnants(
    db: Session,
    *,
    org_id: uuid.UUID,
    can_read_financial: bool,
    parts: list[dict[str, Any]],
    material_grade_id: uuid.UUID | None = None,
    thickness_mm: Decimal | None = None,
    edge_margin_mm: float = 10.0,
    spacing_mm: float = 8.0,
    kerf_mm: float = 1.5,
    allowed_rotations: list[float] | None = None,
    sample_filter: str = "all",
    max_candidates: int = 12,
) -> dict[str, Any]:
    """Rank eligible reusable remnants using real true-shape geometric fit before new sheets."""
    q = (
        select(MaterialItem, MaterialBatch, MaterialGrade.grade_name, StorageLocation.code)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .outerjoin(StorageLocation, StorageLocation.id == MaterialItem.storage_location_id)
        .where(
            MaterialItem.org_id == org_id,
            MaterialItem.shape_type == "REUSABLE_REMNANT",
            MaterialItem.is_archived.is_(False),
            MaterialItem.available_qty > ZERO,
        )
    )
    if material_grade_id is not None:
        q = q.where(MaterialItem.material_grade_id == material_grade_id)
    if thickness_mm is not None:
        q = q.where(MaterialItem.thickness_mm == thickness_mm)
    if sample_filter == "sample":
        q = q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(MaterialItem.is_demo.is_(False))

    rows = db.execute(q.order_by(MaterialItem.created_at.asc()).limit(max_candidates)).all()
    now = utc_now()
    recommendations: list[dict[str, Any]] = []

    for item, batch, gname, loc_code in rows:
        eff_q, _ = get_effective_quality(item, batch)
        if eff_q != "PASSED":
            continue
        stock_spec = _build_stock_spec(item)
        if not stock_spec.get("geometry_json") and not stock_spec.get("length_mm") and not stock_spec.get("diameter_mm"):
            continue
        try:
            nest = run_true_shape_nesting(
                stocks=[stock_spec],
                parts=parts,
                edge_margin_mm=edge_margin_mm,
                spacing_mm=spacing_mm,
                kerf_mm=kerf_mm,
                allowed_rotations=allowed_rotations,
                time_limit_ms=900,
            )
        except ValueError:
            continue
        best = nest["candidates"][0] if nest["candidates"] else None
        if not best or best["placed_count"] == 0:
            continue

        # Fair proportional allocated cost of the part area actually used on this remnant
        est_part_cost: str | None = None
        if (
            can_read_financial
            and item.total_cost is not None
            and best["total_stock_area_mm2"] > 0
        ):
            frac = Decimal(str(best["total_parts_area_mm2"] / best["total_stock_area_mm2"]))
            est_part_cost = str((item.total_cost * frac).quantize(TWO_DP, rounding=ROUND_HALF_UP))

        recommendations.append(
            {
                "material_item_id": str(item.id),
                "code": item.code,
                "grade_name": gname,
                "thickness_mm": str(item.thickness_mm) if item.thickness_mm is not None else None,
                "storage_location_code": loc_code,
                "age_days": max(0, (now - item.created_at).days),
                "full_fit": best["unplaced_count"] == 0,
                "placed_count": best["placed_count"],
                "unplaced_count": best["unplaced_count"],
                "utilization_pct": best["utilization_pct"],
                "remaining_area_mm2": best["total_remaining_area_mm2"],
                "proportional_allocated_cost_inr": est_part_cost,
                "preview_sheet": best["sheets"][0] if best["sheets"] else None,
                "placements": best["placements"],
            }
        )

    recommendations.sort(
        key=lambda r: (
            0 if r["full_fit"] else 1,
            -r["placed_count"],
            -r["utilization_pct"],
            -r["age_days"],
        )
    )
    return {
        "evaluated_count": len(rows),
        "matching_count": len(recommendations),
        "recommend_new_sheet": not any(r["full_fit"] for r in recommendations),
        "cost_policy_notice": (
            "Estimated costs represent proportional allocated value of the remnant area "
            "used for the requested parts — never full new-sheet purchase price."
        ),
        "recommendations": recommendations,
    }
