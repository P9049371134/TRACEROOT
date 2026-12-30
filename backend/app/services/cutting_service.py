"""Authoritative transactional cutting operation, transformation & cost allocation service.

Safety & accounting invariants:
- Planning (DRAFT/PLANNED/APPROVED) NEVER consumes inventory.
- Completion executes inside one atomic PostgreSQL transaction with row locks (FOR UPDATE).
- Rechecks quality eligibility, reservation ownership, and stock status at execution time.
- Prevents double consumption (serialized sheet -> CONSUMED_BY_CUTTING).
- Allocates input material cost using exact integer paise (largest-remainder method).
- Creates independent serialized MaterialItem rows for components & disconnected remnants.
- New outputs default to quality_disposition='PENDING' (never inherits parent approval).
- Records parent-child MaterialGenealogy edges via advisory-lock DAG-safe helper.
- Preserves sample-data provenance (`is_demo`) across all outputs & remnants.
"""

from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.db.base import utc_now
from app.models.cutting import CuttingInput, CuttingOperation, CuttingOutput
from app.models.inventory_ops import InventoryReservation, MaterialLocationBalance
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.organization import User
from app.schemas.cutting import (
    CancelCuttingRequest,
    CompleteCuttingRequest,
    CreateCuttingOperationRequest,
    CuttingDiagnosticRowDTO,
    CuttingDiagnosticsDTO,
    CuttingOperationDTO,
    CuttingOutputDTO,
    EligibleMaterialDTO,
    EligibleMaterialsPageDTO,
    LayoutValidationDTO,
    OpenCutDTO,
    PlannedPartInput,
    RemnantRegionDTO,
    UpdateCuttingPlanRequest,
    ValidateLayoutRequest,
)
from app.services.auth_service import AuthError
from app.services.cutting_geometry import (
    PARTITION_TOLERANCE_MM2,
    GeometryValidationError,
    LayoutValidationResult,
    arrange_parts,
    build_sheet_polygon,
    validate_cutting_layout,
)
from app.services.genealogy_service import add_genealogy_edge
from app.services.inventory_tx_service import get_effective_quality
from app.services.sequence_service import allocate_code

ZERO = Decimal("0")
FOUR_DP = Decimal("0.0001")
TWO_DP = Decimal("0.01")


def _allocate_paise(total_inr: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Deterministically allocate `total_inr` across `weights` to the exact paisa."""
    if not weights:
        return []
    total_paise = int((total_inr * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    total_w = sum(weights, ZERO)
    if total_w <= ZERO or total_paise == 0:
        return [Decimal("0.00")] * len(weights)

    exact = [Decimal(total_paise) * w / total_w for w in weights]
    floors = [int(e) for e in exact]
    remainder = total_paise - sum(floors)
    order = sorted(range(len(weights)), key=lambda i: (exact[i] - floors[i], -i), reverse=True)
    for i in order[:remainder]:
        floors[i] += 1
    return [(Decimal(p) / Decimal("100")).quantize(TWO_DP) for p in floors]


def _weight_kg_from_area(
    area_mm2: Decimal, thickness_mm: Decimal | None, density_kg_m3: Decimal | None
) -> Decimal | None:
    if thickness_mm is None or density_kg_m3 is None or area_mm2 < ZERO:
        return None
    vol_mm3 = area_mm2 * thickness_mm
    return (vol_mm3 * density_kg_m3 / Decimal("1000000000")).quantize(
        FOUR_DP, rounding=ROUND_HALF_UP
    )


def _check_input_eligibility(
    db: Session,
    *,
    org_id: uuid.UUID,
    item: MaterialItem,
    batch: MaterialBatch,
    reservation_id: uuid.UUID | None,
) -> None:
    if item.tracking_mode != "SERIALIZED":
        raise AuthError(
            422,
            "UNSUPPORTED_INPUT_MODE",
            "Cutting currently supports serialized flat sheets or validated remnants only "
            "(cannot consume an entire quantity-based lot as one sheet).",
        )
    if item.shape_type not in {
        "RECTANGULAR_SHEET",
        "CIRCULAR_SHEET",
        "PLATE",
        "REUSABLE_REMNANT",
    }:
        raise AuthError(
            422,
            "UNSUPPORTED_INPUT_SHAPE",
            f"Material shape '{item.shape_type}' cannot be used in flat-sheet cutting planning.",
        )
    if item.consumed_by_cutting_qty > ZERO or item.status == "CONSUMED":
        raise AuthError(409, "ALREADY_CONSUMED", "This sheet has already been consumed by cutting.")
    if item.scrapped_qty > ZERO or item.status == "SCRAPPED":
        raise AuthError(409, "MATERIAL_SCRAPPED", "Scrapped material cannot be cut.")
    if item.installed_qty > ZERO or item.status == "INSTALLED":
        raise AuthError(409, "MATERIAL_INSTALLED", "Installed material cannot be cut.")
    if item.quarantined_qty > ZERO or item.rejected_qty > ZERO:
        raise AuthError(409, "QUALITY_BLOCKED", "Quarantined or rejected material cannot be cut.")

    eff_q, block_reason = get_effective_quality(item, batch)
    if eff_q != "PASSED":
        raise AuthError(
            409,
            "QUALITY_BLOCKED",
            block_reason or f"Material is not production-ready (quality status: {eff_q}).",
        )

    if item.reserved_qty > ZERO:
        if reservation_id is None:
            raise AuthError(
                409,
                "RESERVED_FOR_OTHER_JOB",
                "This sheet is reserved. Associate its matching reservation to cut it.",
            )
        res = db.scalar(
            select(InventoryReservation)
            .where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == reservation_id,
                InventoryReservation.material_item_id == item.id,
                InventoryReservation.status.in_(["ACTIVE", "PARTIALLY_FULFILLED"]),
            )
            .with_for_update()
        )
        if res is None:
            raise AuthError(
                409,
                "INVALID_RESERVATION",
                "Associated reservation is missing, inactive, or belongs to a different sheet.",
            )
        if res.expires_at is not None and res.expires_at <= utc_now():
            raise AuthError(
                409,
                "RESERVATION_EXPIRED",
                "Associated reservation has expired and cannot be used for cutting.",
            )
    elif item.available_qty < Decimal("1"):
        raise AuthError(
            409,
            "NOT_AVAILABLE",
            f"Material is not available for cutting (status: {item.status}).",
        )
    if reservation_id is not None and item.reserved_qty <= ZERO:
        res_chk = db.scalar(
            select(InventoryReservation.id).where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == reservation_id,
                InventoryReservation.material_item_id == item.id,
            )
        )
        if res_chk is None:
            raise AuthError(
                409,
                "INVALID_RESERVATION",
                "Associated reservation does not belong to this sheet.",
            )


def _sheet_poly_for_item(item: MaterialItem) -> Any:
    try:
        return build_sheet_polygon(
            shape_type=item.shape_type,
            length_mm=float(item.length_mm) if item.length_mm else None,
            width_mm=float(item.width_mm) if item.width_mm else None,
            diameter_mm=float(item.diameter_mm) if item.diameter_mm else None,
            geometry_json=item.geometry_json,
        )
    except GeometryValidationError as exc:
        raise AuthError(422, "INVALID_INPUT_GEOMETRY", str(exc)) from exc


def validate_layout_preview(
    db: Session, *, org_id: uuid.UUID, payload: ValidateLayoutRequest
) -> LayoutValidationDTO:
    item = db.scalar(
        select(MaterialItem).where(
            MaterialItem.org_id == org_id, MaterialItem.id == payload.input_material_item_id
        )
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Input material not found.")
    sheet_poly = _sheet_poly_for_item(item)
    placements = [p.model_dump() for p in payload.placements]
    if payload.auto_arrange:
        try:
            placements = arrange_parts(
                sheet_poly,
                placements,
                payload.edge_margin_mm,
                payload.part_spacing_mm,
                payload.kerf_width_mm,
            )
        except GeometryValidationError as exc:
            raise AuthError(422, "ARRANGEMENT_FAILED", str(exc)) from exc
    res = validate_cutting_layout(
        sheet_polygon=sheet_poly,
        placements=placements,
        edge_margin_mm=payload.edge_margin_mm,
        part_spacing_mm=payload.part_spacing_mm,
        kerf_width_mm=payload.kerf_width_mm,
        min_remnant_area_mm2=payload.min_remnant_area_mm2,
        min_remnant_dim_mm=payload.min_remnant_dim_mm,
    )
    return _validation_to_dto(res)


def _validation_to_dto(res: LayoutValidationResult) -> LayoutValidationDTO:
    return LayoutValidationDTO(
        valid=res.valid,
        errors=res.errors,
        warnings=res.warnings,
        input_area_mm2=str(res.input_area_mm2),
        component_area_mm2=str(res.component_area_mm2),
        analytical_component_area_mm2=str(res.analytical_component_area_mm2),
        polygonal_component_area_mm2=str(res.polygonal_component_area_mm2),
        approximation_delta_mm2=str(res.approximation_delta_mm2),
        kerf_loss_area_mm2=str(res.kerf_loss_area_mm2),
        reusable_remnant_area_mm2=str(res.reusable_remnant_area_mm2),
        scrap_area_mm2=str(res.scrap_area_mm2),
        discrepancy_area_mm2=str(res.discrepancy_area_mm2),
        utilization_pct=str(res.utilization_pct),
        recoverable_pct=str(res.recoverable_pct),
        curve_tolerance_mm=str(res.curve_tolerance_mm),
        kerf_model=res.kerf_model,
        kerf_model_note=res.kerf_model_note,
        remnant_regions=[
            RemnantRegionDTO(
                geometry_json=r.geometry_json,
                area_mm2=str(r.area_mm2),
                bbox_width_mm=str(r.bbox_width_mm),
                bbox_height_mm=str(r.bbox_height_mm),
                is_usable_remnant=r.is_usable_remnant,
            )
            for r in res.remnant_regions
        ],
        placed_summary=res.placed_summary,
    )


def evaluate_cutting_eligibility(
    item: MaterialItem, batch: MaterialBatch
) -> tuple[bool, str | None, str]:
    """Return (eligible, ineligible_reason, effective_quality) without mutating state."""
    eff_q, block_reason = get_effective_quality(item, batch)
    if item.is_archived:
        return False, "Material record is archived.", eff_q
    if item.tracking_mode != "SERIALIZED":
        return (
            False,
            "Only serialized flat sheets or validated remnants support cutting planning.",
            eff_q,
        )
    if item.shape_type not in {
        "RECTANGULAR_SHEET",
        "CIRCULAR_SHEET",
        "PLATE",
        "REUSABLE_REMNANT",
    }:
        return (
            False,
            f"Shape '{item.shape_type}' does not support 2D flat-sheet cutting planning.",
            eff_q,
        )
    if item.consumed_by_cutting_qty > ZERO or item.status == "CONSUMED":
        return False, "Already consumed by a previous cutting operation.", eff_q
    if item.scrapped_qty > ZERO or item.status == "SCRAPPED":
        return False, "Material is scrapped and cannot be cut.", eff_q
    if item.installed_qty > ZERO or item.status == "INSTALLED":
        return False, "Material is already installed in a product assembly.", eff_q
    if item.quarantined_qty > ZERO or item.rejected_qty > ZERO:
        return False, "Material has quarantined or rejected quantity.", eff_q
    if eff_q != "PASSED":
        return (
            False,
            block_reason or f"Quality disposition is {eff_q} (PASSED required for cutting).",
            eff_q,
        )
    if item.reserved_qty > ZERO:
        return (
            False,
            "Material is reserved for another job. Release reservation or attach matching job.",
            eff_q,
        )
    if item.available_qty < Decimal("1") or item.status != "AVAILABLE":
        return False, f"Material is not available for cutting (status: {item.status}).", eff_q
    try:
        build_sheet_polygon(
            shape_type=item.shape_type,
            length_mm=float(item.length_mm) if item.length_mm else None,
            width_mm=float(item.width_mm) if item.width_mm else None,
            diameter_mm=float(item.diameter_mm) if item.diameter_mm else None,
            geometry_json=item.geometry_json,
        )
    except GeometryValidationError as exc:
        return False, str(exc), eff_q
    return True, None, eff_q


def _eligible_material_dto(
    item: MaterialItem,
    batch: MaterialBatch,
    grade_name: str,
    wh_name: str | None,
    loc_code: str | None,
) -> EligibleMaterialDTO:
    eligible, reason, eff_q = evaluate_cutting_eligibility(item, batch)
    eff_w = (
        item.measured_weight_kg
        if item.measured_weight_kg is not None
        else item.calculated_weight_kg
    )
    return EligibleMaterialDTO(
        id=item.id,
        code=item.code,
        description=item.description,
        batch_code=batch.code,
        grade_name=grade_name,
        heat_number=batch.heat_number,
        shape_type=item.shape_type,
        material_category=item.material_category,
        tracking_mode=item.tracking_mode,
        status=item.status,
        quality_disposition=item.quality_disposition,
        effective_quality=eff_q,
        length_mm=str(item.length_mm) if item.length_mm is not None else None,
        width_mm=str(item.width_mm) if item.width_mm is not None else None,
        diameter_mm=str(item.diameter_mm) if item.diameter_mm is not None else None,
        thickness_mm=str(item.thickness_mm) if item.thickness_mm is not None else None,
        area_mm2=str(item.area_mm2) if item.area_mm2 is not None else None,
        weight_kg=str(eff_w) if eff_w is not None else None,
        available_qty=str(item.available_qty),
        reserved_qty=str(item.reserved_qty),
        geometry_json=item.geometry_json,
        is_demo=item.is_demo,
        warehouse_name=wh_name,
        location_code=loc_code,
        eligible=eligible,
        ineligible_reason=reason,
    )


def list_eligible_materials(
    db: Session,
    *,
    org_id: uuid.UUID,
    search: str = "",
    shape_type: str = "",
    eligible_only: bool = True,
    sample_filter: str = "all",
    page: int = 1,
    page_size: int = 25,
) -> EligibleMaterialsPageDTO:
    """Server-side searchable & paginated cutting material picker."""
    page = max(1, page)
    page_size = max(1, min(100, page_size))

    base = (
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
        .where(
            MaterialItem.org_id == org_id,
            MaterialItem.is_archived.is_(False),
        )
    )
    if sample_filter == "sample":
        base = base.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        base = base.where(MaterialItem.is_demo.is_(False))

    st = shape_type.strip().upper()
    if st:
        base = base.where(MaterialItem.shape_type == st)

    if eligible_only:
        base = base.where(
            MaterialItem.tracking_mode == "SERIALIZED",
            MaterialItem.shape_type.in_(
                ["RECTANGULAR_SHEET", "CIRCULAR_SHEET", "PLATE", "REUSABLE_REMNANT"]
            ),
            MaterialItem.consumed_by_cutting_qty == ZERO,
            MaterialItem.scrapped_qty == ZERO,
            MaterialItem.installed_qty == ZERO,
            MaterialItem.quarantined_qty == ZERO,
            MaterialItem.rejected_qty == ZERO,
            MaterialItem.reserved_qty == ZERO,
            MaterialItem.status == "AVAILABLE",
            MaterialItem.available_qty >= Decimal("1"),
            MaterialItem.quality_disposition == "PASSED",
            MaterialBatch.quality_disposition == "PASSED",
            or_(
                MaterialItem.shape_type != "REUSABLE_REMNANT",
                MaterialItem.geometry_json.is_not(None),
            ),
        )

    term = search.strip()
    if term:
        like = f"%{term}%"
        base = base.where(
            or_(
                MaterialItem.code.ilike(like),
                MaterialItem.description.ilike(like),
                MaterialBatch.code.ilike(like),
                MaterialBatch.heat_number.ilike(like),
                MaterialGrade.grade_name.ilike(like),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = db.execute(
        base.order_by(MaterialItem.shape_type.asc(), MaterialItem.code.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [
        _eligible_material_dto(it, b, gname, wh_name, loc_code)
        for it, b, gname, wh_name, loc_code in rows
    ]
    return EligibleMaterialsPageDTO(items=items, total=total, page=page, page_size=page_size)


def get_eligible_material(
    db: Session, *, org_id: uuid.UUID, item_id: uuid.UUID
) -> EligibleMaterialDTO:
    """Resolve a single material directly by ID with full geometry & eligibility status."""
    row = db.execute(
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
        .where(MaterialItem.org_id == org_id, MaterialItem.id == item_id)
    ).first()
    if row is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    it, b, gname, wh_name, loc_code = row
    result = _eligible_material_dto(it, b, gname, wh_name, loc_code)
    plans = db.execute(
        select(CuttingOperation.id, CuttingOperation.code, CuttingOperation.status)
        .join(CuttingInput, CuttingInput.cutting_operation_id == CuttingOperation.id)
        .where(
            CuttingInput.org_id == org_id,
            CuttingOperation.org_id == org_id,
            CuttingInput.material_item_id == item_id,
            CuttingOperation.status.in_(["DRAFT", "PLANNED", "APPROVED", "IN_PROGRESS"]),
        )
        .order_by(CuttingOperation.created_at.desc())
    )
    result.open_plans = [OpenCutDTO(id=r.id, code=r.code, status=r.status) for r in plans]
    return result


def _op_dto(
    db: Session,
    op: CuttingOperation,
    *,
    can_read_financial: bool,
    include_preview: bool = True,
) -> CuttingOperationDTO:
    ci = db.scalar(
        select(CuttingInput).where(
            CuttingInput.org_id == op.org_id, CuttingInput.cutting_operation_id == op.id
        )
    )
    item = db.get(MaterialItem, ci.material_item_id) if ci else None
    batch = db.get(MaterialBatch, item.batch_id) if item else None
    grade = db.get(MaterialGrade, item.material_grade_id) if item else None

    dims_label: str | None = None
    if item:
        if item.length_mm and item.width_mm:
            t = f" × {item.thickness_mm.normalize():f}" if item.thickness_mm else ""
            dims_label = f"{item.length_mm.normalize():f} × {item.width_mm.normalize():f}{t} mm"
        elif item.diameter_mm:
            t = f" × {item.thickness_mm.normalize():f}" if item.thickness_mm else ""
            dims_label = f"Ø{item.diameter_mm.normalize():f}{t} mm"

    out_rows = list(
        db.scalars(
            select(CuttingOutput).where(
                CuttingOutput.org_id == op.org_id, CuttingOutput.cutting_operation_id == op.id
            )
        ).all()
    )
    out_dtos: list[CuttingOutputDTO] = []
    for o in out_rows:
        mcode = (
            db.scalar(select(MaterialItem.code).where(MaterialItem.id == o.material_item_id))
            if o.material_item_id
            else None
        )
        out_dtos.append(
            CuttingOutputDTO(
                id=o.id,
                output_class=o.output_class,
                component_name=o.component_name,
                material_item_id=o.material_item_id,
                material_code=mcode,
                quantity=str(o.quantity.normalize()),
                unit=o.unit,
                output_area_mm2=str(o.output_area_mm2) if o.output_area_mm2 is not None else None,
                output_weight_kg=(
                    str(o.output_weight_kg) if o.output_weight_kg is not None else None
                ),
                allocated_cost_inr=(
                    str(o.allocated_cost_inr)
                    if (can_read_financial and o.allocated_cost_inr is not None)
                    else None
                ),
                recoverable_value_inr=(
                    str(o.recoverable_value_inr)
                    if (can_read_financial and o.recoverable_value_inr is not None)
                    else None
                ),
                scrap_classification=o.scrap_classification,
                disposal_status=o.disposal_status,
                geometry_json=o.geometry_json,
                remarks=o.remarks,
            )
        )

    util_pct: str | None = None
    if op.input_area_mm2 and op.input_area_mm2 > ZERO and op.component_output_area_mm2 is not None:
        util_pct = str(
            (op.component_output_area_mm2 / op.input_area_mm2 * Decimal("100")).quantize(
                TWO_DP, rounding=ROUND_HALF_UP
            )
        )

    def _uname(uid: uuid.UUID | None) -> str | None:
        return db.scalar(select(User.full_name).where(User.id == uid)) if uid else None

    planned_preview: LayoutValidationDTO | None = None
    raw_placements = (op.layout_json or {}).get("placements") or []
    if include_preview and item is not None and raw_placements:
        try:
            sheet_poly = build_sheet_polygon(
                shape_type=item.shape_type,
                length_mm=float(item.length_mm) if item.length_mm else None,
                width_mm=float(item.width_mm) if item.width_mm else None,
                diameter_mm=float(item.diameter_mm) if item.diameter_mm else None,
                geometry_json=item.geometry_json,
            )
            p_res = validate_cutting_layout(
                sheet_polygon=sheet_poly,
                placements=raw_placements,
                edge_margin_mm=float(op.edge_margin_mm),
                part_spacing_mm=float(op.part_spacing_mm),
                kerf_width_mm=float(op.kerf_width_mm or 0),
            )
            planned_preview = _validation_to_dto(p_res)
        except GeometryValidationError as exc:
            planned_preview = LayoutValidationDTO(
                valid=False,
                errors=[str(exc)],
                warnings=[],
                input_area_mm2=str(op.input_area_mm2 or Decimal("0")),
                component_area_mm2="0",
                kerf_loss_area_mm2="0",
                reusable_remnant_area_mm2="0",
                scrap_area_mm2="0",
                discrepancy_area_mm2="0",
                utilization_pct="0.00",
                recoverable_pct="0.00",
                remnant_regions=[],
                placed_summary=[],
            )

    return CuttingOperationDTO(
        id=op.id,
        code=op.code,
        title=op.title,
        status=op.status,
        cutting_method=op.cutting_method,
        layout_status=op.layout_status,
        is_demo=op.is_demo,
        kerf_width_mm=str(op.kerf_width_mm) if op.kerf_width_mm is not None else None,
        edge_margin_mm=str(op.edge_margin_mm),
        part_spacing_mm=str(op.part_spacing_mm),
        min_remnant_area_mm2=(
            str(op.min_remnant_area_mm2) if op.min_remnant_area_mm2 is not None else None
        ),
        min_remnant_dim_mm=(
            str(op.min_remnant_dim_mm) if op.min_remnant_dim_mm is not None else None
        ),
        production_ref=op.production_ref,
        reservation_id=op.reservation_id,
        machine_ref=op.machine_ref,
        drawing_revision_ref=op.drawing_revision_ref,
        input_material_item_id=item.id if item else None,
        input_material_code=item.code if item else None,
        input_batch_code=batch.code if batch else None,
        input_grade_name=grade.grade_name if grade else None,
        input_heat_number=batch.heat_number if batch else None,
        input_dimensions_label=dims_label,
        input_shape_type=item.shape_type if item else None,
        input_length_mm=str(item.length_mm) if (item and item.length_mm is not None) else None,
        input_width_mm=str(item.width_mm) if (item and item.width_mm is not None) else None,
        input_diameter_mm=(
            str(item.diameter_mm) if (item and item.diameter_mm is not None) else None
        ),
        input_thickness_mm=(
            str(item.thickness_mm) if (item and item.thickness_mm is not None) else None
        ),
        input_geometry_json=item.geometry_json if item else None,
        input_area_mm2=str(op.input_area_mm2) if op.input_area_mm2 is not None else None,
        input_weight_kg=str(op.input_weight_kg) if op.input_weight_kg is not None else None,
        component_output_area_mm2=(
            str(op.component_output_area_mm2) if op.component_output_area_mm2 is not None else None
        ),
        component_output_weight_kg=(
            str(op.component_output_weight_kg)
            if op.component_output_weight_kg is not None
            else None
        ),
        remnant_area_mm2=str(op.remnant_area_mm2) if op.remnant_area_mm2 is not None else None,
        remnant_weight_kg=str(op.remnant_weight_kg) if op.remnant_weight_kg is not None else None,
        scrap_area_mm2=str(op.scrap_area_mm2) if op.scrap_area_mm2 is not None else None,
        scrap_weight_kg=str(op.scrap_weight_kg) if op.scrap_weight_kg is not None else None,
        process_loss_area_mm2=(
            str(op.process_loss_area_mm2) if op.process_loss_area_mm2 is not None else None
        ),
        process_loss_weight_kg=(
            str(op.process_loss_weight_kg) if op.process_loss_weight_kg is not None else None
        ),
        discrepancy_area_mm2=(
            str(op.discrepancy_area_mm2) if op.discrepancy_area_mm2 is not None else None
        ),
        discrepancy_weight_kg=(
            str(op.discrepancy_weight_kg) if op.discrepancy_weight_kg is not None else None
        ),
        utilization_pct=util_pct,
        layout_json=op.layout_json,
        planned_outputs_json=op.planned_outputs_json,
        planned_preview=planned_preview,
        outputs=out_dtos,
        operator_name=_uname(op.operator_user_id),
        approved_by_name=_uname(op.approved_by_user_id),
        approved_at=op.approved_at.isoformat() if op.approved_at else None,
        started_at=op.started_at.isoformat() if op.started_at else None,
        completed_at=op.completed_at.isoformat() if op.completed_at else None,
        cancelled_reason=op.cancelled_reason,
        remarks=op.remarks,
        version=op.version,
        created_at=op.created_at.isoformat(),
        updated_at=op.updated_at.isoformat(),
    )


def create_cutting_operation(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CreateCuttingOperationRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> CuttingOperationDTO:
    item = db.scalar(
        select(MaterialItem).where(
            MaterialItem.org_id == org_id, MaterialItem.id == payload.input_material_item_id
        )
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Input material not found.")
    batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == item.batch_id)
        .with_for_update()
    )
    assert batch is not None
    _check_input_eligibility(
        db, org_id=org_id, item=item, batch=batch, reservation_id=payload.reservation_id
    )

    sheet_poly = _sheet_poly_for_item(item)
    placements_raw = [p.model_dump(mode="json") for p in payload.placements]
    layout_status = "MANUAL_PLAN"
    status = "DRAFT"
    val_res: LayoutValidationResult | None = None

    if placements_raw:
        val_res = validate_cutting_layout(
            sheet_polygon=sheet_poly,
            placements=placements_raw,
            edge_margin_mm=float(payload.edge_margin_mm),
            part_spacing_mm=float(payload.part_spacing_mm),
            kerf_width_mm=float(payload.kerf_width_mm),
        )
        layout_status = "GEOMETRY_VALIDATED" if val_res.valid else "MANUAL_PLAN"
        status = "PLANNED" if val_res.valid else "DRAFT"

    code = allocate_code(db, org_id=org_id, entity_key="cutting")
    op = CuttingOperation(
        org_id=org_id,
        code=code,
        title=payload.title.strip(),
        status=status,
        cutting_method=payload.cutting_method,
        kerf_width_mm=payload.kerf_width_mm,
        edge_margin_mm=payload.edge_margin_mm,
        part_spacing_mm=payload.part_spacing_mm,
        min_remnant_area_mm2=payload.min_remnant_area_mm2,
        min_remnant_dim_mm=payload.min_remnant_dim_mm,
        layout_status=layout_status,
        layout_json={"placements": placements_raw},
        planned_outputs_json=placements_raw,
        operator_user_id=actor_user_id,
        reservation_id=payload.reservation_id,
        production_ref=payload.production_ref,
        machine_ref=payload.machine_ref,
        drawing_revision_ref=payload.drawing_revision_ref,
        is_demo=item.is_demo,
        input_area_mm2=val_res.input_area_mm2 if val_res else item.area_mm2,
        input_weight_kg=(
            item.measured_weight_kg
            if item.measured_weight_kg is not None
            else item.calculated_weight_kg
        ),
        component_output_area_mm2=val_res.component_area_mm2 if val_res else None,
        remnant_area_mm2=val_res.reusable_remnant_area_mm2 if val_res else None,
        scrap_area_mm2=val_res.scrap_area_mm2 if val_res else None,
        process_loss_area_mm2=val_res.kerf_loss_area_mm2 if val_res else None,
        discrepancy_area_mm2=val_res.discrepancy_area_mm2 if val_res else None,
        remarks=payload.remarks,
    )
    db.add(op)
    db.flush()
    db.add(
        CuttingInput(
            org_id=org_id,
            cutting_operation_id=op.id,
            material_item_id=item.id,
            consumed_qty=Decimal("1"),
            unit="pcs",
            input_area_mm2=op.input_area_mm2,
            input_weight_kg=op.input_weight_kg,
        )
    )
    record_audit_event(
        db,
        action="CUTTING_OPERATION_CREATED",
        entity_type="cutting_operation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=op.id,
        request_id=request_id,
        after_state={"code": code, "status": status, "input_material": item.code},
    )
    db.commit()
    return _op_dto(db, op, can_read_financial=can_read_financial)


def update_cutting_plan(
    db: Session,
    *,
    org_id: uuid.UUID,
    op_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: UpdateCuttingPlanRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> CuttingOperationDTO:
    op = db.scalar(
        select(CuttingOperation)
        .where(CuttingOperation.org_id == org_id, CuttingOperation.id == op_id)
        .with_for_update()
    )
    if op is None:
        raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")
    if op.status not in {"DRAFT", "PLANNED"}:
        raise AuthError(
            409, "INVALID_STATE", f"Cannot edit layout when operation status is {op.status}."
        )
    if op.version != payload.expected_version:
        raise AuthError(409, "VERSION_CONFLICT", "Cutting operation was modified concurrently.")

    ci = db.scalar(select(CuttingInput).where(CuttingInput.cutting_operation_id == op.id))
    assert ci is not None
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == ci.material_item_id)
        .with_for_update()
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Input material not found.")

    if payload.title is not None:
        op.title = payload.title.strip()
    if payload.cutting_method is not None:
        op.cutting_method = payload.cutting_method
    if payload.kerf_width_mm is not None:
        op.kerf_width_mm = payload.kerf_width_mm
    if payload.edge_margin_mm is not None:
        op.edge_margin_mm = payload.edge_margin_mm
    if payload.part_spacing_mm is not None:
        op.part_spacing_mm = payload.part_spacing_mm
    if payload.min_remnant_area_mm2 is not None:
        op.min_remnant_area_mm2 = payload.min_remnant_area_mm2
    if payload.min_remnant_dim_mm is not None:
        op.min_remnant_dim_mm = payload.min_remnant_dim_mm
    if payload.remarks is not None:
        op.remarks = payload.remarks

    placements_raw = [p.model_dump(mode="json") for p in payload.placements]
    sheet_poly = _sheet_poly_for_item(item)
    val_res = validate_cutting_layout(
        sheet_polygon=sheet_poly,
        placements=placements_raw,
        edge_margin_mm=float(op.edge_margin_mm),
        part_spacing_mm=float(op.part_spacing_mm),
        kerf_width_mm=float(op.kerf_width_mm or 0),
    )
    op.layout_json = {"placements": placements_raw}
    op.planned_outputs_json = placements_raw
    op.layout_status = "GEOMETRY_VALIDATED" if (placements_raw and val_res.valid) else "MANUAL_PLAN"
    op.status = "PLANNED" if (placements_raw and val_res.valid) else "DRAFT"
    op.input_area_mm2 = val_res.input_area_mm2
    op.component_output_area_mm2 = val_res.component_area_mm2
    op.remnant_area_mm2 = val_res.reusable_remnant_area_mm2
    op.scrap_area_mm2 = val_res.scrap_area_mm2
    op.process_loss_area_mm2 = val_res.kerf_loss_area_mm2
    op.discrepancy_area_mm2 = val_res.discrepancy_area_mm2
    op.version += 1

    record_audit_event(
        db,
        action="CUTTING_PLAN_UPDATED",
        entity_type="cutting_operation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=op.id,
        request_id=request_id,
        after_state={"status": op.status, "layout_status": op.layout_status},
    )
    db.commit()
    return _op_dto(db, op, can_read_financial=can_read_financial)


def approve_cutting_operation(
    db: Session,
    *,
    org_id: uuid.UUID,
    op_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    can_read_financial: bool,
    request_id: str | None,
) -> CuttingOperationDTO:
    op = db.scalar(
        select(CuttingOperation)
        .where(CuttingOperation.org_id == org_id, CuttingOperation.id == op_id)
        .with_for_update()
    )
    if op is None:
        raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")
    if op.status != "PLANNED":
        raise AuthError(409, "INVALID_STATE", "Only a validated PLANNED operation can be approved.")
    placements = (op.layout_json or {}).get("placements") or []
    if not placements:
        raise AuthError(422, "EMPTY_LAYOUT", "Add at least one planned part before approving.")

    ci = db.scalar(select(CuttingInput).where(CuttingInput.cutting_operation_id == op.id))
    assert ci is not None
    # Serialize competing approvals against the physical sheet, even across jobs.
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.id == ci.material_item_id, MaterialItem.org_id == org_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Input material not found.")
    conflict = db.scalar(
        select(CuttingOperation.code)
        .join(CuttingInput, CuttingInput.cutting_operation_id == CuttingOperation.id)
        .where(
            CuttingInput.org_id == org_id,
            CuttingOperation.org_id == org_id,
            CuttingInput.material_item_id == item.id,
            CuttingOperation.id != op.id,
            CuttingOperation.status.in_(["APPROVED", "IN_PROGRESS"]),
        )
        .limit(1)
    )
    if conflict:
        raise AuthError(
            409, "STOCK_ALREADY_PLANNED", f"{item.code} already has an approved cut ({conflict})."
        )
    batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == item.batch_id)
        .with_for_update()
    )
    assert batch is not None
    _check_input_eligibility(
        db, org_id=org_id, item=item, batch=batch, reservation_id=op.reservation_id
    )

    val_res = validate_cutting_layout(
        sheet_polygon=_sheet_poly_for_item(item),
        placements=placements,
        edge_margin_mm=float(op.edge_margin_mm),
        part_spacing_mm=float(op.part_spacing_mm),
        kerf_width_mm=float(op.kerf_width_mm or 0),
    )
    if not val_res.valid:
        raise AuthError(422, "INVALID_LAYOUT", "; ".join(val_res.errors))
    if abs(val_res.discrepancy_area_mm2) > PARTITION_TOLERANCE_MM2:
        raise AuthError(
            422,
            "AREA_RECONCILIATION_FAILED",
            f"Area partition discrepancy ({val_res.discrepancy_area_mm2} mm²) exceeds "
            f"±{PARTITION_TOLERANCE_MM2} mm² tolerance.",
        )

    op.status = "APPROVED"
    op.layout_status = "GEOMETRY_VALIDATED"
    op.approved_by_user_id = actor_user_id
    op.approved_at = utc_now()
    op.version += 1
    record_audit_event(
        db,
        action="CUTTING_OPERATION_APPROVED",
        entity_type="cutting_operation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=op.id,
        request_id=request_id,
        after_state={"code": op.code, "status": "APPROVED"},
    )
    db.commit()
    return _op_dto(db, op, can_read_financial=can_read_financial)


def start_cutting_operation(
    db: Session,
    *,
    org_id: uuid.UUID,
    op_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    can_read_financial: bool,
    request_id: str | None,
) -> CuttingOperationDTO:
    op = db.scalar(
        select(CuttingOperation)
        .where(CuttingOperation.org_id == org_id, CuttingOperation.id == op_id)
        .with_for_update()
    )
    if op is None:
        raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")
    if op.status != "APPROVED":
        raise AuthError(409, "INVALID_STATE", "Only an APPROVED operation can be started.")
    ci = db.scalar(select(CuttingInput).where(CuttingInput.cutting_operation_id == op.id))
    assert ci is not None
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == ci.material_item_id)
        .with_for_update()
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Input material not found.")
    batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == item.batch_id)
        .with_for_update()
    )
    assert batch is not None
    _check_input_eligibility(
        db, org_id=org_id, item=item, batch=batch, reservation_id=op.reservation_id
    )
    op.status = "IN_PROGRESS"
    op.started_at = utc_now()
    op.operator_user_id = actor_user_id
    op.version += 1
    record_audit_event(
        db,
        action="CUTTING_OPERATION_STARTED",
        entity_type="cutting_operation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=op.id,
        request_id=request_id,
        after_state={"code": op.code, "status": "IN_PROGRESS"},
    )
    db.commit()
    return _op_dto(db, op, can_read_financial=can_read_financial)


def cancel_cutting_operation(
    db: Session,
    *,
    org_id: uuid.UUID,
    op_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CancelCuttingRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> CuttingOperationDTO:
    op = db.scalar(
        select(CuttingOperation)
        .where(CuttingOperation.org_id == org_id, CuttingOperation.id == op_id)
        .with_for_update()
    )
    if op is None:
        raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")
    if op.status == "COMPLETED":
        raise AuthError(
            409,
            "ALREADY_COMPLETED",
            "Completed cutting operations cannot be cancelled or reversed like normal stock moves.",
        )
    if op.status == "CANCELLED":
        return _op_dto(db, op, can_read_financial=can_read_financial)
    if op.version != payload.expected_version:
        raise AuthError(409, "VERSION_CONFLICT", "Cutting operation was modified concurrently.")
    op.status = "CANCELLED"
    op.cancelled_reason = payload.reason.strip()
    op.version += 1
    record_audit_event(
        db,
        action="CUTTING_OPERATION_CANCELLED",
        entity_type="cutting_operation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=op.id,
        request_id=request_id,
        after_state={"code": op.code, "reason": op.cancelled_reason},
    )
    db.commit()
    return _op_dto(db, op, can_read_financial=can_read_financial)


def complete_cutting_operation(
    db: Session,
    *,
    org_id: uuid.UUID,
    op_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    payload: CompleteCuttingRequest,
    can_read_financial: bool,
    request_id: str | None,
) -> CuttingOperationDTO:
    """Atomically execute cutting: consume source, create components/remnants, allocate cost."""
    # Idempotency replay check BEFORE state/version checks (scoped to exact operation ID!)
    existing_done = db.scalar(
        select(CuttingOperation).where(
            CuttingOperation.org_id == org_id,
            CuttingOperation.idempotency_key == payload.idempotency_key,
        )
    )
    if existing_done is not None:
        if existing_done.id != op_id:
            raise AuthError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Idempotency key was already used for a different cutting operation.",
            )
        return _op_dto(db, existing_done, can_read_financial=can_read_financial)

    op = db.scalar(
        select(CuttingOperation)
        .where(CuttingOperation.org_id == org_id, CuttingOperation.id == op_id)
        .with_for_update()
    )
    if op is None:
        raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")
    if op.status not in {"APPROVED", "IN_PROGRESS"}:
        raise AuthError(
            409,
            "INVALID_STATE",
            f"Operation must be APPROVED or IN_PROGRESS to complete (current: {op.status}).",
        )
    if op.version != payload.expected_version:
        raise AuthError(409, "VERSION_CONFLICT", "Cutting operation was modified concurrently.")

    ci = db.scalar(select(CuttingInput).where(CuttingInput.cutting_operation_id == op.id))
    assert ci is not None

    # Lock source sheet + batch + location balance
    item = db.scalar(
        select(MaterialItem)
        .where(MaterialItem.org_id == org_id, MaterialItem.id == ci.material_item_id)
        .with_for_update()
    )
    assert item is not None
    batch = db.scalar(
        select(MaterialBatch)
        .where(MaterialBatch.org_id == org_id, MaterialBatch.id == item.batch_id)
        .with_for_update()
    )
    assert batch is not None

    # Recheck full eligibility inside locked transaction (prevents stale approval bypass!)
    _check_input_eligibility(
        db, org_id=org_id, item=item, batch=batch, reservation_id=op.reservation_id
    )

    comp_wh = db.get(Warehouse, payload.component_warehouse_id)
    comp_loc = db.get(StorageLocation, payload.component_location_id)
    if comp_wh is None or comp_wh.org_id != org_id or not comp_wh.is_active:
        raise AuthError(400, "INVALID_WAREHOUSE", "Component destination warehouse is invalid.")
    if (
        comp_loc is None
        or comp_loc.org_id != org_id
        or comp_loc.warehouse_id != comp_wh.id
        or not comp_loc.is_active
    ):
        raise AuthError(400, "INVALID_LOCATION", "Component destination location is invalid.")

    rem_wh_id = payload.remnant_warehouse_id or comp_wh.id
    rem_loc_id = payload.remnant_location_id or comp_loc.id
    if rem_wh_id != comp_wh.id or rem_loc_id != comp_loc.id:
        rem_wh = db.get(Warehouse, rem_wh_id)
        rem_loc = db.get(StorageLocation, rem_loc_id)
        if rem_wh is None or rem_wh.org_id != org_id or not rem_wh.is_active:
            raise AuthError(400, "INVALID_WAREHOUSE", "Remnant destination warehouse is invalid.")
        if (
            rem_loc is None
            or rem_loc.org_id != org_id
            or rem_loc.warehouse_id != rem_wh.id
            or not rem_loc.is_active
        ):
            raise AuthError(400, "INVALID_LOCATION", "Remnant destination location is invalid.")
    if payload.scrap_location_id is not None:
        scrap_loc = db.get(StorageLocation, payload.scrap_location_id)
        if scrap_loc is None or scrap_loc.org_id != org_id or not scrap_loc.is_active:
            raise AuthError(400, "INVALID_LOCATION", "Scrap storage location is invalid.")

    # Authoritative Shapely geometry validation
    raw_placements = (op.layout_json or {}).get("placements") or []
    if not raw_placements:
        raise AuthError(422, "EMPTY_LAYOUT", "Cannot complete cutting with zero planned parts.")
    eff_min_area = (
        float(op.min_remnant_area_mm2)
        if op.min_remnant_area_mm2 is not None
        else payload.min_remnant_area_mm2
    )
    eff_min_dim = (
        float(op.min_remnant_dim_mm)
        if op.min_remnant_dim_mm is not None
        else payload.min_remnant_dim_mm
    )
    val_res = validate_cutting_layout(
        sheet_polygon=_sheet_poly_for_item(item),
        placements=raw_placements,
        edge_margin_mm=float(op.edge_margin_mm),
        part_spacing_mm=float(op.part_spacing_mm),
        kerf_width_mm=float(op.kerf_width_mm or 0),
        min_remnant_area_mm2=eff_min_area,
        min_remnant_dim_mm=eff_min_dim,
    )
    if not val_res.valid:
        raise AuthError(422, "INVALID_LAYOUT", "; ".join(val_res.errors))
    if abs(val_res.discrepancy_area_mm2) > PARTITION_TOLERANCE_MM2:
        raise AuthError(
            422,
            "AREA_RECONCILIATION_FAILED",
            f"Area partition discrepancy ({val_res.discrepancy_area_mm2} mm²) exceeds "
            f"±{PARTITION_TOLERANCE_MM2} mm² tolerance.",
        )

    tx_group = uuid.uuid4()
    now = utc_now()

    # 1. Consume source sheet atomically (AVAILABLE or RESERVED -> CONSUMED_BY_CUTTING)
    src_bucket = "AVAILABLE"
    if item.reserved_qty > ZERO and op.reservation_id is not None:
        src_bucket = "RESERVED"
        res_row = db.scalar(
            select(InventoryReservation)
            .where(
                InventoryReservation.org_id == org_id,
                InventoryReservation.id == op.reservation_id,
                InventoryReservation.material_item_id == item.id,
            )
            .with_for_update()
        )
        if (
            res_row is None
            or res_row.status not in {"ACTIVE", "PARTIALLY_FULFILLED"}
            or (res_row.expires_at is not None and res_row.expires_at <= now)
        ):
            raise AuthError(
                409,
                "INVALID_RESERVATION",
                "Associated reservation is missing, expired, or no longer active.",
            )
        res_row.remaining_qty = ZERO
        res_row.status = "FULFILLED"
        res_row.version += 1
        item.reserved_qty = ZERO
    else:
        item.available_qty = ZERO
    item.consumed_by_cutting_qty = Decimal("1")
    item.status = "CONSUMED"
    item.version += 1

    # Zero out source location balance(s) so warehouse tree never double-counts consumed sheet!
    src_bals = list(
        db.scalars(
            select(MaterialLocationBalance)
            .where(
                MaterialLocationBalance.org_id == org_id,
                MaterialLocationBalance.material_item_id == item.id,
            )
            .with_for_update()
        ).all()
    )
    for sb in src_bals:
        sb.available_qty = ZERO
        sb.reserved_qty = ZERO
        sb.version += 1

    db.add(
        StockLedgerEntry(
            org_id=org_id,
            tx_group_id=tx_group,
            material_item_id=item.id,
            source_bucket=src_bucket,
            destination_bucket="CONSUMED_BY_CUTTING",
            quantity=Decimal("1"),
            unit="pcs",
            reason="CUTTING_CONSUMPTION",
            operation_type="cutting_operation",
            operation_id=op.id,
            notes=f"Consumed by cutting operation {op.code}",
            actor_user_id=actor_user_id,
            idempotency_key=f"{payload.idempotency_key}:src",
        )
    )

    # 2. Deterministic exact-paisa cost allocation (components + remnants + scrap + loss)
    # Use polygonal area weights so allocation sums identically across the sheet partition.
    # CRITICAL: Preserve unknown purchase cost (None) — NEVER coerce None to Decimal("0.00")!
    usable_regions = [r for r in val_res.remnant_regions if r.is_usable_remnant]
    scrap_regions = [r for r in val_res.remnant_regions if not r.is_usable_remnant]

    area_weights: list[Decimal] = []
    for ps in val_res.placed_summary:
        area_weights.append(Decimal(str(ps.get("polygonal_area_mm2") or ps["area_mm2"])))
    for ur in usable_regions:
        area_weights.append(ur.area_mm2)
    scrap_area_total = sum((sr.area_mm2 for sr in scrap_regions), ZERO)
    area_weights.append(scrap_area_total)
    area_weights.append(val_res.kerf_loss_area_mm2)

    input_cost: Decimal | None = item.total_cost
    allocated: list[Decimal | None] = (
        [None] * len(area_weights)
        if input_cost is None
        else list(_allocate_paise(input_cost, area_weights))
    )
    ptr = 0

    comp_w_sum: Decimal | None = ZERO
    rem_w_sum: Decimal | None = ZERO
    thickness = item.thickness_mm
    density = item.density_snapshot_kg_m3

    # 3. Create serialized finished components (default PENDING inspection!)
    for idx, ps in enumerate(val_res.placed_summary):
        part_def = PlannedPartInput(**raw_placements[idx])
        part_area = Decimal(str(ps["area_mm2"]))
        part_w = _weight_kg_from_area(part_area, thickness, density)
        if part_w is not None and comp_w_sum is not None:
            comp_w_sum += part_w
        elif part_w is None:
            comp_w_sum = None
        part_cost = allocated[ptr]
        ptr += 1

        c_code = allocate_code(db, org_id=org_id, entity_key="component")
        shape_map = {
            "RECTANGLE": "CUT_COMPONENT",
            "SQUARE": "CUT_COMPONENT",
            "CIRCLE": "CUT_COMPONENT",
            "RING": "RING",
            "TRIANGLE": "TRIANGULAR_PLATE",
        }
        p_wh_id = part_def.destination_warehouse_id or comp_wh.id
        p_loc_id = part_def.destination_location_id or comp_loc.id

        comp_item = MaterialItem(
            org_id=org_id,
            code=c_code,
            batch_id=item.batch_id,
            material_grade_id=item.material_grade_id,
            description=f"{part_def.name} (from {op.code})",
            material_category="COMPONENT",
            shape_type=shape_map.get(part_def.shape_type, "CUT_COMPONENT"),
            tracking_mode="SERIALIZED",
            creation_source="CUTTING_OPERATION",
            length_mm=Decimal(str(part_def.length_mm)) if part_def.length_mm else None,
            width_mm=Decimal(str(part_def.width_mm)) if part_def.width_mm else None,
            thickness_mm=thickness,
            diameter_mm=Decimal(str(part_def.diameter_mm)) if part_def.diameter_mm else None,
            inner_diameter_mm=(
                Decimal(str(part_def.inner_diameter_mm)) if part_def.inner_diameter_mm else None
            ),
            base_mm=Decimal(str(part_def.base_mm)) if part_def.base_mm else None,
            height_mm=Decimal(str(part_def.height_mm)) if part_def.height_mm else None,
            area_mm2=part_area,
            area_provenance="CALCULATED_FORMULA",
            volume_mm3=(part_area * thickness) if thickness else None,
            calculated_weight_kg=part_w,
            weight_provenance="ESTIMATED_THEORETICAL" if part_w is not None else "UNKNOWN",
            density_snapshot_kg_m3=density,
            unit_cost=part_cost,
            total_cost=part_cost,
            geometry_json=ps["geometry_json"],
            geometry_schema_version=1,
            warehouse_id=p_wh_id,
            storage_location_id=p_loc_id,
            original_qty=Decimal("1"),
            available_qty=Decimal("1"),
            unit="pcs",
            status="AVAILABLE",
            quality_disposition="PENDING",  # NEVER silently inherits parent approval!
            is_demo=item.is_demo,
            remarks=f"Cut from {item.code} via {op.code}.",
        )
        db.add(comp_item)
        db.flush()

        db.add(
            MaterialLocationBalance(
                org_id=org_id,
                material_item_id=comp_item.id,
                warehouse_id=p_wh_id,
                storage_location_id=p_loc_id,
                available_qty=Decimal("1"),
                unit="pcs",
            )
        )
        db.add(
            StockLedgerEntry(
                org_id=org_id,
                tx_group_id=tx_group,
                material_item_id=comp_item.id,
                source_bucket="EXTERNAL_IN",
                destination_bucket="AVAILABLE",
                quantity=Decimal("1"),
                unit="pcs",
                reason="CUTTING_COMPONENT_OUTPUT",
                operation_type="cutting_operation",
                operation_id=op.id,
                notes=f"Produced by cutting operation {op.code}",
                actor_user_id=actor_user_id,
                idempotency_key=f"{payload.idempotency_key}:cmp:{idx}",
            )
        )
        db.add(
            CuttingOutput(
                org_id=org_id,
                cutting_operation_id=op.id,
                material_item_id=comp_item.id,
                output_class="FINISHED_COMPONENT",
                component_name=part_def.name,
                quantity=Decimal("1"),
                unit="pcs",
                output_area_mm2=part_area,
                output_weight_kg=part_w,
                allocated_cost_inr=part_cost,
                storage_location_id=p_loc_id,
                geometry_json=ps["geometry_json"],
                remarks=part_def.notes,
            )
        )
        add_genealogy_edge(
            db,
            org_id=org_id,
            parent_item_id=item.id,
            child_item_id=comp_item.id,
            relationship_type="CUT_FROM",
            cutting_operation_id=op.id,
        )

    # 4. Create independent reusable remnant items for each disconnected usable region
    for ridx, ur in enumerate(usable_regions):
        r_w = _weight_kg_from_area(ur.area_mm2, thickness, density)
        if r_w is not None and rem_w_sum is not None:
            rem_w_sum += r_w
        elif r_w is None:
            rem_w_sum = None
        r_cost = allocated[ptr]
        ptr += 1

        r_code = allocate_code(db, org_id=org_id, entity_key="remnant")
        rem_item = MaterialItem(
            org_id=org_id,
            code=r_code,
            batch_id=item.batch_id,
            material_grade_id=item.material_grade_id,
            description=f"Reusable Remnant {ridx + 1} (from {item.code} / {op.code})",
            material_category="REMNANT",
            shape_type="REUSABLE_REMNANT",
            tracking_mode="SERIALIZED",
            creation_source="CUTTING_OPERATION",
            length_mm=ur.bbox_width_mm,
            width_mm=ur.bbox_height_mm,
            thickness_mm=thickness,
            area_mm2=ur.area_mm2,
            area_provenance="CALCULATED_FORMULA",
            volume_mm3=(ur.area_mm2 * thickness) if thickness else None,
            calculated_weight_kg=r_w,
            weight_provenance="ESTIMATED_THEORETICAL" if r_w is not None else "UNKNOWN",
            density_snapshot_kg_m3=density,
            unit_cost=r_cost,
            total_cost=r_cost,
            geometry_json=ur.geometry_json,
            geometry_schema_version=1,
            warehouse_id=rem_wh_id,
            storage_location_id=rem_loc_id,
            original_qty=Decimal("1"),
            available_qty=Decimal("1"),
            unit="pcs",
            status="AVAILABLE",
            quality_disposition="PENDING",
            is_demo=item.is_demo,
            remarks=f"Disconnected verified polygon remnant from {op.code}.",
        )
        db.add(rem_item)
        db.flush()

        db.add(
            MaterialLocationBalance(
                org_id=org_id,
                material_item_id=rem_item.id,
                warehouse_id=rem_wh_id,
                storage_location_id=rem_loc_id,
                available_qty=Decimal("1"),
                unit="pcs",
            )
        )
        db.add(
            StockLedgerEntry(
                org_id=org_id,
                tx_group_id=tx_group,
                material_item_id=rem_item.id,
                source_bucket="EXTERNAL_IN",
                destination_bucket="AVAILABLE",
                quantity=Decimal("1"),
                unit="pcs",
                reason="CUTTING_REMNANT_OUTPUT",
                operation_type="cutting_operation",
                operation_id=op.id,
                notes=f"Remnant recovered from cutting operation {op.code}",
                actor_user_id=actor_user_id,
                idempotency_key=f"{payload.idempotency_key}:rem:{ridx}",
            )
        )
        db.add(
            CuttingOutput(
                org_id=org_id,
                cutting_operation_id=op.id,
                material_item_id=rem_item.id,
                output_class="REUSABLE_REMNANT",
                component_name=f"Remnant #{ridx + 1}",
                quantity=Decimal("1"),
                unit="pcs",
                output_area_mm2=ur.area_mm2,
                output_weight_kg=r_w,
                allocated_cost_inr=r_cost,
                storage_location_id=rem_loc_id,
                geometry_json=ur.geometry_json,
                remarks="Validated polygon remnant (eligible for recut after QC approval).",
            )
        )
        add_genealogy_edge(
            db,
            org_id=org_id,
            parent_item_id=item.id,
            child_item_id=rem_item.id,
            relationship_type="REMNANT_FROM",
            cutting_operation_id=op.id,
        )

    # 5. Record cutting-generated scrap & irrecoverable process loss (separate from manual scrap!)
    scrap_cost = allocated[ptr]
    ptr += 1
    loss_cost = allocated[ptr]
    scrap_w = (
        payload.measured_scrap_weight_kg
        if payload.measured_scrap_weight_kg is not None
        else _weight_kg_from_area(scrap_area_total, thickness, density)
    )
    loss_w = _weight_kg_from_area(val_res.kerf_loss_area_mm2, thickness, density)

    if scrap_area_total > ZERO or (scrap_w is not None and scrap_w > ZERO):
        db.add(
            CuttingOutput(
                org_id=org_id,
                cutting_operation_id=op.id,
                material_item_id=None,
                output_class="SCRAP",
                component_name="Cutting Offcuts & Slivers",
                quantity=Decimal("1"),
                unit="pcs",
                output_area_mm2=scrap_area_total,
                output_weight_kg=scrap_w,
                allocated_cost_inr=scrap_cost,
                recoverable_value_inr=payload.recoverable_scrap_value_inr,
                scrap_classification="SKELETON_OFFCUT",
                disposal_status="RETAINED_FOR_SCRAP",
                storage_location_id=payload.scrap_location_id,
                remarks="Non-reusable regions below minimum remnant threshold.",
            )
        )

    if val_res.kerf_loss_area_mm2 > ZERO:
        db.add(
            CuttingOutput(
                org_id=org_id,
                cutting_operation_id=op.id,
                material_item_id=None,
                output_class="PROCESS_LOSS",
                component_name="Kerf Allowance Loss",
                quantity=Decimal("1"),
                unit="pcs",
                output_area_mm2=val_res.kerf_loss_area_mm2,
                output_weight_kg=loss_w,
                allocated_cost_inr=loss_cost,
                scrap_classification="KERF_LOSS",
                disposal_status="IRRECOVERABLE",
                remarks=f"Theoretical kerf loss ({op.kerf_width_mm} mm).",
            )
        )

    op.status = "COMPLETED"
    op.layout_status = "EXECUTED"
    op.started_at = op.started_at or now
    op.completed_at = now
    op.completed_by_user_id = actor_user_id
    op.idempotency_key = payload.idempotency_key
    op.input_area_mm2 = val_res.input_area_mm2
    op.input_weight_kg = (
        item.measured_weight_kg
        if item.measured_weight_kg is not None
        else item.calculated_weight_kg
    )
    op.component_output_area_mm2 = val_res.component_area_mm2
    op.component_output_weight_kg = comp_w_sum
    op.remnant_area_mm2 = val_res.reusable_remnant_area_mm2
    op.remnant_weight_kg = rem_w_sum
    op.scrap_area_mm2 = scrap_area_total
    op.scrap_weight_kg = scrap_w
    op.process_loss_area_mm2 = val_res.kerf_loss_area_mm2
    op.process_loss_weight_kg = loss_w
    op.discrepancy_area_mm2 = val_res.discrepancy_area_mm2
    if op.input_weight_kg is not None and comp_w_sum is not None and rem_w_sum is not None:
        op.discrepancy_weight_kg = (
            op.input_weight_kg
            - comp_w_sum
            - rem_w_sum
            - (scrap_w if scrap_w is not None else ZERO)
            - (loss_w if loss_w is not None else ZERO)
        ).quantize(FOUR_DP, rounding=ROUND_HALF_UP)
    else:
        op.discrepancy_weight_kg = None
    if payload.remarks:
        op.remarks = payload.remarks
    op.version += 1

    record_audit_event(
        db,
        action="CUTTING_OPERATION_COMPLETED",
        entity_type="cutting_operation",
        org_id=org_id,
        actor_user_id=actor_user_id,
        entity_id=op.id,
        request_id=request_id,
        after_state={
            "code": op.code,
            "consumed_item": item.code,
            "components_created": len(val_res.placed_summary),
            "remnants_created": len(usable_regions),
            "utilization_pct": str(val_res.utilization_pct),
        },
    )
    db.commit()
    return _op_dto(db, op, can_read_financial=can_read_financial)


def list_cutting_operations(
    db: Session,
    *,
    org_id: uuid.UUID,
    status: str = "",
    sample_filter: str = "all",
    can_read_financial: bool = False,
) -> list[CuttingOperationDTO]:
    q = select(CuttingOperation).where(CuttingOperation.org_id == org_id)
    if status.strip():
        q = q.where(CuttingOperation.status == status.strip().upper())
    if sample_filter == "sample":
        q = q.where(CuttingOperation.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(CuttingOperation.is_demo.is_(False))
    ops = list(db.scalars(q.order_by(desc(CuttingOperation.created_at)).limit(200)).all())
    return [
        _op_dto(db, op, can_read_financial=can_read_financial, include_preview=False) for op in ops
    ]


def get_cutting_operation(
    db: Session, *, org_id: uuid.UUID, op_id: uuid.UUID, can_read_financial: bool
) -> CuttingOperationDTO:
    op = db.scalar(
        select(CuttingOperation).where(
            CuttingOperation.org_id == org_id, CuttingOperation.id == op_id
        )
    )
    if op is None:
        raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")
    return _op_dto(db, op, can_read_financial=can_read_financial)


def diagnose_cutting_operations(
    db: Session,
    *,
    org_id: uuid.UUID,
    sample_filter: str = "all",
    can_read_financial: bool = False,
) -> CuttingDiagnosticsDTO:
    """Read-only reconciliation diagnostic for completed historical cutting operations.

    Never modifies stored cutting records, outputs, ledger entries, or material balances.
    """
    q = select(CuttingOperation).where(
        CuttingOperation.org_id == org_id,
        CuttingOperation.status == "COMPLETED",
    )
    if sample_filter == "sample":
        q = q.where(CuttingOperation.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(CuttingOperation.is_demo.is_(False))
    ops = list(db.scalars(q.order_by(CuttingOperation.code.asc())).all())
    rows: list[CuttingDiagnosticRowDTO] = []
    exceed_count = 0
    unknown_cost_count = 0
    for op in ops:
        ci = db.scalar(
            select(CuttingInput).where(
                CuttingInput.org_id == org_id,
                CuttingInput.cutting_operation_id == op.id,
            )
        )
        item = (
            db.scalar(
                select(MaterialItem).where(
                    MaterialItem.org_id == org_id,
                    MaterialItem.id == ci.material_item_id,
                )
            )
            if ci
            else None
        )
        raw_placements = (op.layout_json or {}).get("placements") or []
        outs = list(
            db.scalars(
                select(CuttingOutput).where(
                    CuttingOutput.org_id == org_id,
                    CuttingOutput.cutting_operation_id == op.id,
                )
            ).all()
        )
        coerced_zero = bool(
            can_read_financial
            and item is not None
            and item.total_cost is None
            and any(o.allocated_cost_inr == Decimal("0.00") for o in outs)
        )
        if coerced_zero:
            unknown_cost_count += 1

        notes: list[str] = []
        if coerced_zero:
            notes.append(
                "Input sheet had unknown cost (NULL), but historical outputs store 0.00 INR."
            )

        if item is None or not raw_placements:
            rows.append(
                CuttingDiagnosticRowDTO(
                    operation_id=op.id,
                    code=op.code,
                    status=op.status,
                    input_material_code=item.code if item else None,
                    stored_input_area_mm2=(
                        str(op.input_area_mm2) if op.input_area_mm2 is not None else None
                    ),
                    stored_component_area_mm2=(
                        str(op.component_output_area_mm2)
                        if op.component_output_area_mm2 is not None
                        else None
                    ),
                    stored_remnant_area_mm2=(
                        str(op.remnant_area_mm2) if op.remnant_area_mm2 is not None else None
                    ),
                    stored_scrap_area_mm2=(
                        str(op.scrap_area_mm2) if op.scrap_area_mm2 is not None else None
                    ),
                    stored_kerf_area_mm2=(
                        str(op.process_loss_area_mm2)
                        if op.process_loss_area_mm2 is not None
                        else None
                    ),
                    stored_discrepancy_area_mm2=(
                        str(op.discrepancy_area_mm2)
                        if op.discrepancy_area_mm2 is not None
                        else None
                    ),
                    unknown_input_cost_coerced_to_zero=coerced_zero,
                    diagnostic_status="NO_LAYOUT",
                    notes=notes or ["No saved layout geometry available to replay."],
                )
            )
            continue

        val_res = validate_cutting_layout(
            sheet_polygon=_sheet_poly_for_item(item),
            placements=raw_placements,
            edge_margin_mm=float(op.edge_margin_mm),
            part_spacing_mm=float(op.part_spacing_mm),
            kerf_width_mm=float(op.kerf_width_mm or 0),
        )
        notes.extend(val_res.warnings)
        stored_disc = op.discrepancy_area_mm2
        if abs(val_res.discrepancy_area_mm2) > PARTITION_TOLERANCE_MM2 or (
            stored_disc is not None and abs(stored_disc) > PARTITION_TOLERANCE_MM2
        ):
            diag_status = "DISCREPANCY_EXCEEDS_TOLERANCE"
            exceed_count += 1
            if stored_disc is not None and abs(stored_disc) > PARTITION_TOLERANCE_MM2:
                notes.append(
                    f"Historical stored discrepancy was {stored_disc} mm² "
                    f"(likely pre-Phase-1E.4B 64-gon circular tessellation)."
                )
        elif val_res.approximation_delta_mm2 != Decimal("0.0000"):
            diag_status = "CURVE_APPROX_NOTICE"
        else:
            diag_status = "OK"

        rows.append(
            CuttingDiagnosticRowDTO(
                operation_id=op.id,
                code=op.code,
                status=op.status,
                input_material_code=item.code,
                stored_input_area_mm2=(
                    str(op.input_area_mm2) if op.input_area_mm2 is not None else None
                ),
                stored_component_area_mm2=(
                    str(op.component_output_area_mm2)
                    if op.component_output_area_mm2 is not None
                    else None
                ),
                stored_remnant_area_mm2=(
                    str(op.remnant_area_mm2) if op.remnant_area_mm2 is not None else None
                ),
                stored_scrap_area_mm2=(
                    str(op.scrap_area_mm2) if op.scrap_area_mm2 is not None else None
                ),
                stored_kerf_area_mm2=(
                    str(op.process_loss_area_mm2) if op.process_loss_area_mm2 is not None else None
                ),
                stored_discrepancy_area_mm2=(
                    str(op.discrepancy_area_mm2) if op.discrepancy_area_mm2 is not None else None
                ),
                recomputed_analytical_comp_area_mm2=str(val_res.analytical_component_area_mm2),
                recomputed_polygonal_comp_area_mm2=str(val_res.polygonal_component_area_mm2),
                recomputed_approx_delta_mm2=str(val_res.approximation_delta_mm2),
                recomputed_partition_discrepancy_mm2=str(val_res.discrepancy_area_mm2),
                recomputed_kerf_area_mm2=str(val_res.kerf_loss_area_mm2),
                recomputed_remnant_area_mm2=str(val_res.reusable_remnant_area_mm2),
                recomputed_scrap_area_mm2=str(val_res.scrap_area_mm2),
                unknown_input_cost_coerced_to_zero=coerced_zero,
                diagnostic_status=diag_status,  # type: ignore[arg-type]
                notes=notes,
            )
        )

    return CuttingDiagnosticsDTO(
        total_completed_checked=len(rows),
        exceeding_tolerance_count=exceed_count,
        unknown_cost_coercion_count=unknown_cost_count,
        items=rows,
    )
