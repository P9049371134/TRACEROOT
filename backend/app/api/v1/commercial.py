"""REST API routes for Phase 5 Commercial: Machine Rates, Material Rates, Costing & Quotations."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.db.base import utc_now
from app.models.commercial import MachineProfile, MaterialRate, Quotation, QuotationLine
from app.models.engineering import NestingJob
from app.models.master_data import MaterialGrade
from app.models.material import MaterialItem
from app.models.party import Customer
from app.services.auth_service import AuthError
from app.services.costing_service import calculate_manufacturing_cost, render_quotation_pdf
from app.services.sequence_service import allocate_codes

router = APIRouter(prefix="/commercial", tags=["commercial"])

ZERO = Decimal("0")
TWO_DP = Decimal("0.01")


def _machine_dto(m: MachineProfile) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "code": m.code,
        "name": m.name,
        "machine_type": m.machine_type,
        "bed_length_mm": str(m.bed_length_mm) if m.bed_length_mm is not None else None,
        "bed_width_mm": str(m.bed_width_mm) if m.bed_width_mm is not None else None,
        "supported_materials": m.supported_materials_json,
        "min_thickness_mm": str(m.min_thickness_mm) if m.min_thickness_mm is not None else None,
        "max_thickness_mm": str(m.max_thickness_mm) if m.max_thickness_mm is not None else None,
        "hourly_operating_cost_inr": str(m.hourly_operating_cost_inr),
        "setup_cost_inr": str(m.setup_cost_inr),
        "piercing_time_sec": str(m.piercing_time_sec),
        "piercing_cost_inr": str(m.piercing_cost_inr),
        "electricity_cost_per_hr_inr": str(m.electricity_cost_per_hr_inr),
        "labour_cost_per_hr_inr": str(m.labour_cost_per_hr_inr),
        "consumables_cost_per_hr_inr": str(m.consumables_cost_per_hr_inr),
        "maintenance_cost_per_hr_inr": str(m.maintenance_cost_per_hr_inr),
        "includes_in_hourly": m.includes_in_hourly_json,
        "capacity_hours_per_day": str(m.capacity_hours_per_day),
        "status": m.status,
        "notes": m.notes,
        "is_active": m.is_active,
        "is_demo": m.is_demo,
    }


@router.get("/machines")
def list_machines(
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(MachineProfile)
            .where(MachineProfile.org_id == ctx.organization.id)
            .order_by(MachineProfile.code.asc())
        ).all()
    )
    return [_machine_dto(m) for m in rows]


class MachineCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    machine_type: str = "LASER"
    bed_length_mm: Decimal | None = None
    bed_width_mm: Decimal | None = None
    hourly_operating_cost_inr: Decimal = Decimal("0")
    setup_cost_inr: Decimal = Decimal("0")
    piercing_time_sec: Decimal = Decimal("0")
    piercing_cost_inr: Decimal = Decimal("0")
    electricity_cost_per_hr_inr: Decimal = Decimal("0")
    labour_cost_per_hr_inr: Decimal = Decimal("0")
    consumables_cost_per_hr_inr: Decimal = Decimal("0")
    maintenance_cost_per_hr_inr: Decimal = Decimal("0")
    includes_in_hourly: dict[str, bool] = Field(default_factory=dict)
    capacity_hours_per_day: Decimal = Decimal("8.00")
    status: str = "AVAILABLE"
    notes: str | None = None


@router.post("/machines")
def create_machine(
    payload: MachineCreateRequest,
    ctx: AuthContext = Depends(require_permission("settings.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    code = allocate_codes(db, org_id=ctx.organization.id, entity_key="machine_profile")[0]
    m = MachineProfile(
        org_id=ctx.organization.id,
        code=code,
        name=payload.name.strip(),
        machine_type=payload.machine_type.upper(),
        bed_length_mm=payload.bed_length_mm,
        bed_width_mm=payload.bed_width_mm,
        hourly_operating_cost_inr=payload.hourly_operating_cost_inr,
        setup_cost_inr=payload.setup_cost_inr,
        piercing_time_sec=payload.piercing_time_sec,
        piercing_cost_inr=payload.piercing_cost_inr,
        electricity_cost_per_hr_inr=payload.electricity_cost_per_hr_inr,
        labour_cost_per_hr_inr=payload.labour_cost_per_hr_inr,
        consumables_cost_per_hr_inr=payload.consumables_cost_per_hr_inr,
        maintenance_cost_per_hr_inr=payload.maintenance_cost_per_hr_inr,
        includes_in_hourly_json=payload.includes_in_hourly,
        capacity_hours_per_day=payload.capacity_hours_per_day,
        status=payload.status.upper(),
        notes=payload.notes,
    )
    db.add(m)
    db.commit()
    return _machine_dto(m)


@router.get("/material-rates")
def list_material_rates(
    ctx: AuthContext = Depends(require_permission("financial.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(MaterialRate)
            .where(MaterialRate.org_id == ctx.organization.id, MaterialRate.is_active.is_(True))
            .order_by(desc(MaterialRate.effective_from))
        ).all()
    )
    return [
        {
            "id": str(r.id),
            "code": r.code,
            "material_grade_id": str(r.material_grade_id),
            "thickness_mm": str(r.thickness_mm) if r.thickness_mm is not None else None,
            "pricing_basis": r.pricing_basis,
            "rate_inr": str(r.rate_inr),
            "scrap_recovery_rate_per_kg_inr": str(r.scrap_recovery_rate_per_kg_inr),
            "effective_from": r.effective_from.isoformat(),
            "notes": r.notes,
            "is_demo": r.is_demo,
        }
        for r in rows
    ]


class MaterialRateCreateRequest(BaseModel):
    material_grade_id: uuid.UUID
    thickness_mm: Decimal | None = None
    pricing_basis: Literal["PER_KG", "PER_SHEET", "PER_COMPONENT", "PER_METER"] = "PER_KG"
    rate_inr: Decimal = Field(..., ge=0)
    scrap_recovery_rate_per_kg_inr: Decimal = Field(default=Decimal("0"), ge=0)
    effective_from: date | None = None
    notes: str | None = None


@router.post("/material-rates")
def create_material_rate(
    payload: MaterialRateCreateRequest,
    ctx: AuthContext = Depends(require_permission("settings.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    code = allocate_codes(db, org_id=ctx.organization.id, entity_key="material_rate")[0]
    mr = MaterialRate(
        org_id=ctx.organization.id,
        code=code,
        material_grade_id=payload.material_grade_id,
        thickness_mm=payload.thickness_mm,
        pricing_basis=payload.pricing_basis,
        rate_inr=payload.rate_inr,
        scrap_recovery_rate_per_kg_inr=payload.scrap_recovery_rate_per_kg_inr,
        effective_from=payload.effective_from or utc_now().date(),
        notes=payload.notes,
    )
    db.add(mr)
    db.commit()
    return {"id": str(mr.id), "code": mr.code, "rate_inr": str(mr.rate_inr)}


class EstimateCostRequest(BaseModel):
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    supply_mode: Literal["FACTORY_INVENTORY", "REMNANT", "CUSTOMER_SUPPLIED"] = "FACTORY_INVENTORY"
    material_cost_per_unit_inr: Decimal = Decimal("0")
    scrap_weight_kg_per_unit: Decimal = Decimal("0")
    scrap_recovery_rate_per_kg_inr: Decimal = Decimal("0")
    cutting_perimeter_mm: Decimal = Decimal("0")
    cutting_speed_mm_per_min: Decimal = Decimal("0")
    pierce_count: int = 0
    piercing_time_sec: Decimal = Decimal("0")
    piercing_cost_inr: Decimal = Decimal("0")
    setup_time_minutes: Decimal = Decimal("0")
    setup_cost_inr: Decimal = Decimal("0")
    hourly_operating_cost_inr: Decimal = Decimal("0")
    electricity_cost_per_hr_inr: Decimal = Decimal("0")
    labour_cost_per_hr_inr: Decimal = Decimal("0")
    consumables_cost_per_hr_inr: Decimal = Decimal("0")
    maintenance_cost_per_hr_inr: Decimal = Decimal("0")
    includes_in_hourly: dict[str, bool] = Field(default_factory=dict)
    secondary_ops_inr: Decimal = Decimal("0")
    inspection_inr: Decimal = Decimal("0")
    packaging_inr: Decimal = Decimal("0")
    transport_inr: Decimal = Decimal("0")
    overhead_pct: Decimal = Decimal("0")
    pricing_mode: Literal["MARGIN", "MARKUP", "MANUAL"] = "MARGIN"
    target_pct: Decimal = Decimal("20")
    manual_unit_price_inr: Decimal | None = None


@router.post("/estimate-cost")
def estimate_cost_endpoint(
    payload: EstimateCostRequest,
    ctx: AuthContext = Depends(require_permission("financial.read")),  # noqa: B008
) -> dict[str, Any]:
    try:
        return calculate_manufacturing_cost(**payload.model_dump())
    except ValueError as exc:
        raise AuthError(422, "COSTING_ERROR", str(exc)) from exc


class EstimateFromNestingRequest(BaseModel):
    nesting_job_id: uuid.UUID
    candidate_index: int = Field(default=0, ge=0)
    machine_profile_id: uuid.UUID | None = None
    cutting_speed_mm_per_min: Decimal = Field(default=Decimal("1800"), gt=0)
    scrap_recovery_rate_per_kg_inr: Decimal = Field(default=Decimal("0"), ge=0)
    overhead_pct: Decimal = Field(default=Decimal("8"), ge=0)
    pricing_mode: Literal["MARGIN", "MARKUP"] = "MARGIN"
    target_pct: Decimal = Field(default=Decimal("20"), ge=0)


@router.post("/estimate-from-nesting")
def estimate_from_nesting_endpoint(
    payload: EstimateFromNestingRequest,
    ctx: AuthContext = Depends(require_permission("financial.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Authoritative heterogeneous costing directly from a saved NestingJob.

    Allocates actual DB MaterialItem costs strictly proportional to component area,
    computes exact per-component cutting perimeter and pierce count (outer + holes),
    and never substitutes an average perimeter across distinct parts.
    """
    assert ctx.organization is not None
    org_id = ctx.organization.id

    job = db.scalar(
        select(NestingJob).where(NestingJob.org_id == org_id, NestingJob.id == payload.nesting_job_id)
    )
    if job is None:
        raise AuthError(404, "NESTING_JOB_NOT_FOUND", "Nesting job not found.")

    candidates = job.candidates_json or []
    if payload.candidate_index >= len(candidates):
        raise AuthError(422, "INVALID_CANDIDATE", f"Candidate index {payload.candidate_index} not found.")
    cand = candidates[payload.candidate_index]
    placements = cand.get("placements") or []
    sheets = cand.get("sheets") or []
    if not placements:
        raise AuthError(422, "NO_PLACEMENTS", "Selected nesting candidate contains no placed parts.")

    # Load machine profile if specified
    machine: MachineProfile | None = None
    if payload.machine_profile_id is not None:
        machine = db.scalar(
            select(MachineProfile).where(
                MachineProfile.org_id == org_id, MachineProfile.id == payload.machine_profile_id
            )
        )
        if machine is None:
            raise AuthError(404, "MACHINE_NOT_FOUND", "Selected machine profile not found.")

    hourly = machine.hourly_operating_cost_inr if machine else Decimal("1400")
    setup_total = machine.setup_cost_inr if machine else Decimal("250")
    pierce_sec = machine.piercing_time_sec if machine else Decimal("2")
    pierce_cost_each = machine.piercing_cost_inr if machine else Decimal("3")
    elec_hr = machine.electricity_cost_per_hr_inr if machine else Decimal("0")
    labour_hr = machine.labour_cost_per_hr_inr if machine else Decimal("0")
    cons_hr = machine.consumables_cost_per_hr_inr if machine else Decimal("0")
    maint_hr = machine.maintenance_cost_per_hr_inr if machine else Decimal("0")
    inc_hourly = (
        dict(machine.includes_in_hourly_json or {})
        if machine
        else {"electricity": True, "labour": True, "consumables": True, "maintenance": True}
    )

    # Load real DB MaterialItem costs & density/thickness for every used sheet
    sheet_cost_map: dict[int, Decimal | None] = {}
    sheet_scrap_kg_map: dict[int, Decimal] = {}
    material_item_ids: list[str] = []
    has_unknown_cost = False
    for sh in sheets:
        s_idx = int(sh.get("sheet_index", 0))
        stock_id_raw = sh.get("stock_id")
        cost_val: Decimal | None = None
        scrap_kg = ZERO
        try:
            item_uuid = uuid.UUID(str(stock_id_raw))
            item = db.scalar(
                select(MaterialItem).where(MaterialItem.org_id == org_id, MaterialItem.id == item_uuid)
            )
            if item is not None:
                material_item_ids.append(str(item.id))
                cost_val = item.total_cost
                rem_area_mm2 = Decimal(str(sh.get("remaining_area_mm2", 0)))
                if item.thickness_mm and item.material_grade_id and rem_area_mm2 > ZERO:
                    density = db.scalar(
                        select(MaterialGrade.density_kg_m3).where(
                            MaterialGrade.org_id == org_id, MaterialGrade.id == item.material_grade_id
                        )
                    )
                    if density and density > ZERO:
                        # Volume m³ = area_mm2 * thickness_mm * 1e-9
                        scrap_kg = (rem_area_mm2 * item.thickness_mm * Decimal("1e-9") * density).quantize(
                            Decimal("0.0001"), rounding=ROUND_HALF_UP
                        )
        except (ValueError, TypeError):
            pass
        if cost_val is None:
            has_unknown_cost = True
        sheet_cost_map[s_idx] = cost_val
        sheet_scrap_kg_map[s_idx] = scrap_kg

    # Total parts area per sheet for exact proportional material allocation
    sheet_parts_area: dict[int, Decimal] = {}
    for p in placements:
        s_idx = int(p.get("sheet_index", 0))
        sheet_parts_area[s_idx] = sheet_parts_area.get(s_idx, ZERO) + Decimal(str(p.get("area_mm2", 0)))

    # Group placements by (part_id, label) preserving EXACT per-instance perimeter & hole count
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for p in placements:
        pid = str(p.get("part_id") or p.get("label") or "PART")
        lbl = str(p.get("label") or pid)
        key = (pid, lbl)
        s_idx = int(p.get("sheet_index", 0))
        area = Decimal(str(p.get("area_mm2", 0)))
        perim = Decimal(str(p.get("perimeter_mm", 0)))
        geom = p.get("polygon_geojson") or {}
        coords = geom.get("coordinates") if isinstance(geom, dict) else None
        holes = max(0, len(coords) - 1) if isinstance(coords, list) and len(coords) > 0 else 0
        pierces = 1 + holes
        sh_cost = sheet_cost_map.get(s_idx) or ZERO
        sh_total_area = sheet_parts_area.get(s_idx) or ZERO
        alloc_mat_cost = (sh_cost * area / sh_total_area) if sh_total_area > ZERO else ZERO
        alloc_scrap_kg = (
            (sheet_scrap_kg_map.get(s_idx, ZERO) * area / sh_total_area) if sh_total_area > ZERO else ZERO
        )
        g = groups.setdefault(
            key,
            {
                "part_id": pid,
                "label": lbl,
                "quantity": 0,
                "area_sum": ZERO,
                "perimeter_sum": ZERO,
                "holes_sum": 0,
                "pierces_sum": 0,
                "mat_cost_sum": ZERO,
                "scrap_kg_sum": ZERO,
            },
        )
        g["quantity"] += 1
        g["area_sum"] += area
        g["perimeter_sum"] += perim
        g["holes_sum"] += holes
        g["pierces_sum"] += pierces
        g["mat_cost_sum"] += alloc_mat_cost
        g["scrap_kg_sum"] += alloc_scrap_kg

    # Allocate setup cost proportionally across component groups by quantity
    total_qty = Decimal(str(len(placements)))
    components: list[dict[str, Any]] = []
    tot_mat = ZERO
    tot_scrap = ZERO
    tot_setup = ZERO
    tot_mach = ZERO
    tot_elec = ZERO
    tot_lab = ZERO
    tot_cons = ZERO
    tot_maint = ZERO
    tot_pierce = ZERO
    tot_ovh = ZERO
    tot_internal = ZERO
    tot_price = ZERO
    tot_profit = ZERO
    tot_run_min = ZERO

    for g in groups.values():
        qty = Decimal(str(g["quantity"]))
        avg_perim = (g["perimeter_sum"] / qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        avg_area = (g["area_sum"] / qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        avg_pierces = int((Decimal(str(g["pierces_sum"])) / qty).to_integral_value(rounding=ROUND_HALF_UP))
        avg_mat_cost = (g["mat_cost_sum"] / qty).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        avg_scrap_kg = (g["scrap_kg_sum"] / qty).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        grp_setup = (setup_total * qty / total_qty).quantize(TWO_DP, rounding=ROUND_HALF_UP)

        est = calculate_manufacturing_cost(
            quantity=qty,
            supply_mode="FACTORY_INVENTORY",
            material_cost_per_unit_inr=avg_mat_cost,
            scrap_weight_kg_per_unit=avg_scrap_kg,
            scrap_recovery_rate_per_kg_inr=payload.scrap_recovery_rate_per_kg_inr,
            cutting_perimeter_mm=avg_perim,
            cutting_speed_mm_per_min=payload.cutting_speed_mm_per_min,
            pierce_count=avg_pierces,
            piercing_time_sec=pierce_sec,
            piercing_cost_inr=pierce_cost_each,
            setup_cost_inr=grp_setup,
            hourly_operating_cost_inr=hourly,
            electricity_cost_per_hr_inr=elec_hr,
            labour_cost_per_hr_inr=labour_hr,
            consumables_cost_per_hr_inr=cons_hr,
            maintenance_cost_per_hr_inr=maint_hr,
            includes_in_hourly=inc_hourly,
            overhead_pct=payload.overhead_pct,
            pricing_mode=payload.pricing_mode,
            target_pct=payload.target_pct,
        )
        tot_mat += Decimal(est["material_cost_inr"])
        tot_scrap += Decimal(est["scrap_recovery_credit_inr"])
        tot_setup += Decimal(est["setup_cost_inr"])
        tot_mach += Decimal(est["machine_operating_cost_inr"])
        tot_elec += Decimal(est["electricity_cost_inr"])
        tot_lab += Decimal(est["labour_cost_inr"])
        tot_cons += Decimal(est["consumables_cost_inr"])
        tot_maint += Decimal(est["maintenance_cost_inr"])
        tot_pierce += Decimal(est["piercing_cost_inr"])
        tot_ovh += Decimal(est["overhead_inr"])
        tot_internal += Decimal(est["total_internal_cost_inr"])
        tot_price += Decimal(est["line_total_inr"])
        tot_profit += Decimal(est["profit_inr"])
        tot_run_min += Decimal(est["total_run_minutes"])

        components.append(
            {
                "part_id": g["part_id"],
                "label": g["label"],
                "quantity": g["quantity"],
                "unit_area_mm2": str(avg_area),
                "unit_perimeter_mm": str(avg_perim),
                "holes_total": g["holes_sum"],
                "pierces_per_unit": avg_pierces,
                "estimate": est,
            }
        )

    actual_margin = (
        ((tot_profit / tot_price) * Decimal("100")).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        if tot_price > ZERO
        else None
    )
    actual_markup = (
        ((tot_profit / tot_internal) * Decimal("100")).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        if tot_internal > ZERO
        else None
    )
    return {
        "source": {
            "nesting_job_id": str(job.id),
            "nesting_job_code": job.code,
            "candidate_index": payload.candidate_index,
            "strategy": cand.get("strategy"),
            "is_demo": job.is_demo,
            "machine_profile_id": str(machine.id) if machine else None,
            "machine_name": machine.name if machine else None,
            "material_item_ids": material_item_ids,
            "has_unknown_material_cost": has_unknown_cost,
        },
        "sheet_summary": {
            "sheets_used": len(sheets),
            "utilization_pct": str(cand.get("utilization_pct", "0")),
            "total_stock_area_mm2": str(cand.get("total_stock_area_mm2", "0")),
            "total_parts_area_mm2": str(cand.get("total_parts_area_mm2", "0")),
            "total_remaining_area_mm2": str(cand.get("total_remaining_area_mm2", "0")),
        },
        "components": components,
        "totals": {
            "quantity": str(total_qty),
            "total_run_minutes": str(tot_run_min.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "material_cost_inr": str(tot_mat.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "scrap_recovery_credit_inr": str(tot_scrap.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "setup_cost_inr": str(tot_setup.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "machine_operating_cost_inr": str(tot_mach.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "electricity_cost_inr": str(tot_elec.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "labour_cost_inr": str(tot_lab.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "consumables_cost_inr": str(tot_cons.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "maintenance_cost_inr": str(tot_maint.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "piercing_cost_inr": str(tot_pierce.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "overhead_inr": str(tot_ovh.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "total_internal_cost_inr": str(tot_internal.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "total_price_inr": str(tot_price.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "profit_inr": str(tot_profit.quantize(TWO_DP, rounding=ROUND_HALF_UP)),
            "actual_margin_pct": str(actual_margin) if actual_margin is not None else None,
            "actual_markup_pct": str(actual_markup) if actual_markup is not None else None,
        },
    }


def _quote_dto(q: Quotation, can_fin: bool, customer_name: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(q.id),
        "code": q.code,
        "revision_number": q.revision_number,
        "customer_id": str(q.customer_id),
        "customer_name": customer_name,
        "status": q.status,
        "validity_days": q.validity_days,
        "valid_until": q.valid_until.isoformat() if q.valid_until else None,
        "delivery_estimate": q.delivery_estimate,
        "payment_terms": q.payment_terms,
        "discount_type": q.discount_type,
        "discount_value": str(q.discount_value),
        "tax_name": q.tax_name,
        "tax_rate_pct": str(q.tax_rate_pct),
        "hsn_sac_code": q.hsn_sac_code,
        "subtotal_inr": str(q.subtotal_inr),
        "discount_amount_inr": str(q.discount_amount_inr),
        "taxable_amount_inr": str(q.taxable_amount_inr),
        "tax_amount_inr": str(q.tax_amount_inr),
        "grand_total_inr": str(q.grand_total_inr),
        "notes": q.notes,
        "conditions": q.conditions,
        "is_demo": q.is_demo,
        "created_at": q.created_at.isoformat(),
    }
    if can_fin:
        out["internal_total_cost_inr"] = str(q.internal_total_cost_inr)
        out["internal_profit_inr"] = str(q.internal_profit_inr)
        out["internal_margin_pct"] = (
            str(q.internal_margin_pct) if q.internal_margin_pct is not None else None
        )
    return out


@router.get("/quotations")
def list_quotations(
    status: str = Query(default=""),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("customers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(Quotation).where(Quotation.org_id == org_id)
    if status:
        q = q.where(Quotation.status == status)
    if sample_filter == "sample":
        q = q.where(Quotation.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(Quotation.is_demo.is_(False))
    rows = list(db.scalars(q.order_by(desc(Quotation.created_at)).limit(100)).all())
    cust_ids = [r.customer_id for r in rows]
    custs: dict[uuid.UUID, str] = {}
    if cust_ids:
        for cid, cname in db.execute(
            select(Customer.id, Customer.company_name).where(
                Customer.org_id == org_id, Customer.id.in_(cust_ids)
            )
        ).all():
            custs[cid] = cname
    can_fin = "financial.read" in ctx.permissions
    return [_quote_dto(r, can_fin, custs.get(r.customer_id)) for r in rows]


class QuotationLineInput(BaseModel):
    description: str = Field(..., min_length=1, max_length=300)
    quantity: Decimal = Field(..., gt=0)
    unit: str = "pcs"
    supply_mode: Literal["FACTORY_INVENTORY", "REMNANT", "CUSTOMER_SUPPLIED"] = "FACTORY_INVENTORY"
    machine_profile_id: uuid.UUID | None = None
    cost_breakdown_json: dict[str, Any] = Field(default_factory=dict)
    unit_internal_cost_inr: Decimal = Decimal("0")
    pricing_mode: Literal["MARGIN", "MARKUP", "MANUAL"] = "MANUAL"
    target_pct: Decimal = Decimal("20")
    unit_price_inr: Decimal = Field(..., ge=0)
    hsn_sac_code: str | None = None
    adjustment_reason: str | None = None


class CreateQuotationRequest(BaseModel):
    customer_id: uuid.UUID
    validity_days: int = Field(default=30, ge=1, le=365)
    delivery_estimate: str | None = None
    payment_terms: str | None = None
    discount_type: Literal["NONE", "PERCENT", "FIXED"] = "NONE"
    discount_value: Decimal = Decimal("0")
    tax_name: str | None = "GST"
    tax_rate_pct: Decimal = Decimal("0")
    hsn_sac_code: str | None = None
    notes: str | None = None
    conditions: str | None = None
    is_demo: bool = False
    lines: list[QuotationLineInput] = Field(..., min_length=1)


@router.post("/quotations")
def create_quotation(
    payload: CreateQuotationRequest,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    cust = db.scalar(
        select(Customer).where(Customer.org_id == org_id, Customer.id == payload.customer_id)
    )
    if cust is None:
        raise AuthError(404, "CUSTOMER_NOT_FOUND", "Selected customer not found.")

    code = allocate_codes(db, org_id=org_id, entity_key="quotation")[0]
    subtotal = ZERO
    internal_total = ZERO
    quote_lines: list[QuotationLine] = []
    for idx, ln in enumerate(payload.lines, start=1):
        lt = (ln.unit_price_inr * ln.quantity).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        ic = (ln.unit_internal_cost_inr * ln.quantity).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        subtotal += lt
        internal_total += ic
        quote_lines.append(
            QuotationLine(
                org_id=org_id,
                line_number=idx,
                description=ln.description.strip(),
                quantity=ln.quantity,
                unit=ln.unit,
                supply_mode=ln.supply_mode,
                machine_profile_id=ln.machine_profile_id,
                cost_breakdown_json=ln.cost_breakdown_json,
                unit_internal_cost_inr=ln.unit_internal_cost_inr,
                pricing_mode=ln.pricing_mode,
                target_pct=ln.target_pct,
                unit_price_inr=ln.unit_price_inr,
                line_total_inr=lt,
                hsn_sac_code=ln.hsn_sac_code,
                adjustment_reason=ln.adjustment_reason,
                is_demo=payload.is_demo,
            )
        )

    if payload.discount_type == "PERCENT":
        disc_amt = (subtotal * payload.discount_value / Decimal("100")).quantize(
            TWO_DP, rounding=ROUND_HALF_UP
        )
    elif payload.discount_type == "FIXED":
        disc_amt = min(subtotal, payload.discount_value).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    else:
        disc_amt = ZERO
    taxable = max(ZERO, subtotal - disc_amt)
    tax_amt = (taxable * payload.tax_rate_pct / Decimal("100")).quantize(
        TWO_DP, rounding=ROUND_HALF_UP
    )
    grand = (taxable + tax_amt).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    profit = (taxable - internal_total).quantize(TWO_DP, rounding=ROUND_HALF_UP)
    margin = (
        ((profit / taxable) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if taxable > ZERO
        else None
    )

    q = Quotation(
        org_id=org_id,
        code=code,
        revision_number=1,
        customer_id=cust.id,
        status="DRAFT",
        validity_days=payload.validity_days,
        valid_until=utc_now().date() + timedelta(days=payload.validity_days),
        delivery_estimate=payload.delivery_estimate,
        payment_terms=payload.payment_terms,
        discount_type=payload.discount_type,
        discount_value=payload.discount_value,
        tax_name=payload.tax_name,
        tax_rate_pct=payload.tax_rate_pct,
        hsn_sac_code=payload.hsn_sac_code,
        subtotal_inr=subtotal,
        discount_amount_inr=disc_amt,
        taxable_amount_inr=taxable,
        tax_amount_inr=tax_amt,
        grand_total_inr=grand,
        internal_total_cost_inr=internal_total,
        internal_profit_inr=profit,
        internal_margin_pct=margin,
        notes=payload.notes,
        is_demo=payload.is_demo,
        conditions=payload.conditions,
        created_by_user_id=ctx.user.id,
    )
    db.add(q)
    db.flush()
    for ql in quote_lines:
        ql.quotation_id = q.id
        db.add(ql)
    db.commit()
    return _quote_dto(q, "financial.read" in ctx.permissions, cust.company_name)


@router.get("/quotations/{quotation_id}/pdf")
def export_quotation_pdf(
    quotation_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("customers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    org = ctx.organization
    q = db.scalar(
        select(Quotation).where(Quotation.org_id == org.id, Quotation.id == quotation_id)
    )
    if q is None:
        raise AuthError(404, "QUOTATION_NOT_FOUND", "Quotation not found.")
    cust = db.scalar(select(Customer).where(Customer.org_id == org.id, Customer.id == q.customer_id))
    lines = list(
        db.scalars(
            select(QuotationLine)
            .where(QuotationLine.org_id == org.id, QuotationLine.quotation_id == q.id)
            .order_by(QuotationLine.line_number.asc())
        ).all()
    )
    pdf = render_quotation_pdf(
        factory_name=org.name,
        factory_address=org.address,
        factory_gstin=org.gstin,
        customer_name=cust.company_name if cust else "Customer",
        customer_address=cust.address if cust else None,
        customer_gstin=cust.gstin if cust else None,
        quote_code=q.code,
        revision_number=q.revision_number,
        valid_until=q.valid_until.isoformat() if q.valid_until else None,
        delivery_estimate=q.delivery_estimate,
        payment_terms=q.payment_terms,
        tax_name=q.tax_name,
        tax_rate_pct=str(q.tax_rate_pct),
        subtotal_inr=str(q.subtotal_inr),
        discount_amount_inr=str(q.discount_amount_inr),
        taxable_amount_inr=str(q.taxable_amount_inr),
        tax_amount_inr=str(q.tax_amount_inr),
        grand_total_inr=str(q.grand_total_inr),
        lines=[
            {
                "line_number": ln.line_number,
                "description": ln.description,
                "hsn_sac_code": ln.hsn_sac_code,
                "quantity": str(ln.quantity),
                "unit": ln.unit,
                "unit_price_inr": str(ln.unit_price_inr),
                "line_total_inr": str(ln.line_total_inr),
            }
            for ln in lines
        ],
        notes=q.notes,
        conditions=q.conditions,
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{q.code}_Rev{q.revision_number}.pdf"'},
    )


QUOTATION_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"PENDING_APPROVAL", "REJECTED", "EXPIRED"},
    "PENDING_APPROVAL": {"APPROVED", "REJECTED", "DRAFT"},
    "APPROVED": {"SENT", "REJECTED", "EXPIRED"},
    "SENT": {"ACCEPTED", "REJECTED", "EXPIRED"},
    "ACCEPTED": {"CONVERTED", "EXPIRED"},
    "REJECTED": set(),
    "EXPIRED": set(),
    "CONVERTED": set(),
}


class QuotationTransitionRequest(BaseModel):
    target_status: Literal[
        "DRAFT", "PENDING_APPROVAL", "APPROVED", "SENT", "ACCEPTED", "REJECTED", "EXPIRED"
    ]


@router.post("/quotations/{quotation_id}/transition")
def transition_quotation(
    quotation_id: uuid.UUID,
    payload: QuotationTransitionRequest,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Enforce strict commercial quotation state lifecycle transitions."""
    assert ctx.organization is not None
    q = db.scalar(
        select(Quotation)
        .where(Quotation.org_id == ctx.organization.id, Quotation.id == quotation_id)
        .with_for_update()
    )
    if q is None:
        raise AuthError(404, "QUOTATION_NOT_FOUND", "Quotation not found.")
    nxt = payload.target_status
    if nxt not in QUOTATION_TRANSITIONS.get(q.status, set()):
        raise AuthError(
            422,
            "INVALID_QUOTATION_TRANSITION",
            f"Cannot transition quotation from {q.status} to {nxt}.",
        )
    if nxt == "APPROVED":
        q.approved_by_user_id = ctx.user.id
        q.approved_at = utc_now()
    q.status = nxt
    q.version += 1
    db.commit()
    return _quote_dto(q, "financial.read" in ctx.permissions)


@router.post("/quotations/{quotation_id}/revise")
def revise_quotation(
    quotation_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("customers.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create a new DRAFT revision of a quotation preserving complete revision history."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    src = db.scalar(
        select(Quotation)
        .where(Quotation.org_id == org_id, Quotation.id == quotation_id)
        .with_for_update()
    )
    if src is None:
        raise AuthError(404, "QUOTATION_NOT_FOUND", "Quotation not found.")
    revs = list(
        db.scalars(
            select(Quotation.revision_number).where(
                Quotation.org_id == org_id, Quotation.code == src.code
            )
        ).all()
    )
    next_rev = max(revs, default=1) + 1
    new_q = Quotation(
        org_id=org_id,
        code=src.code,
        revision_number=next_rev,
        parent_quotation_id=src.id,
        customer_id=src.customer_id,
        enquiry_id=src.enquiry_id,
        status="DRAFT",
        validity_days=src.validity_days,
        valid_until=utc_now().date() + timedelta(days=src.validity_days),
        delivery_estimate=src.delivery_estimate,
        payment_terms=src.payment_terms,
        discount_type=src.discount_type,
        discount_value=src.discount_value,
        tax_name=src.tax_name,
        tax_rate_pct=src.tax_rate_pct,
        hsn_sac_code=src.hsn_sac_code,
        subtotal_inr=src.subtotal_inr,
        discount_amount_inr=src.discount_amount_inr,
        taxable_amount_inr=src.taxable_amount_inr,
        tax_amount_inr=src.tax_amount_inr,
        grand_total_inr=src.grand_total_inr,
        internal_total_cost_inr=src.internal_total_cost_inr,
        internal_profit_inr=src.internal_profit_inr,
        internal_margin_pct=src.internal_margin_pct,
        notes=src.notes,
        conditions=src.conditions,
        is_demo=src.is_demo,
        created_by_user_id=ctx.user.id,
    )
    db.add(new_q)
    db.flush()
    src_lines = list(
        db.scalars(
            select(QuotationLine).where(
                QuotationLine.org_id == org_id, QuotationLine.quotation_id == src.id
            )
        ).all()
    )
    for ln in src_lines:
        db.add(
            QuotationLine(
                org_id=org_id,
                quotation_id=new_q.id,
                line_number=ln.line_number,
                description=ln.description,
                component_design_id=ln.component_design_id,
                drawing_revision_id=ln.drawing_revision_id,
                material_grade_id=ln.material_grade_id,
                thickness_mm=ln.thickness_mm,
                quantity=ln.quantity,
                unit=ln.unit,
                supply_mode=ln.supply_mode,
                machine_profile_id=ln.machine_profile_id,
                cost_breakdown_json=ln.cost_breakdown_json,
                unit_internal_cost_inr=ln.unit_internal_cost_inr,
                pricing_mode=ln.pricing_mode,
                target_pct=ln.target_pct,
                unit_price_inr=ln.unit_price_inr,
                line_total_inr=ln.line_total_inr,
                hsn_sac_code=ln.hsn_sac_code,
                adjustment_reason=ln.adjustment_reason,
                is_demo=ln.is_demo,
            )
        )
    db.commit()
    return _quote_dto(new_q, "financial.read" in ctx.permissions)
