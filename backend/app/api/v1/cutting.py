"""REST API routes for Phase 1E.4A manual cutting operations, planning, remnants & scrap."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.models.cutting import CuttingInput, CuttingOperation, CuttingOutput
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialGenealogy, MaterialItem
from app.schemas.cutting import (
    CancelCuttingRequest,
    CompleteCuttingRequest,
    CreateCuttingOperationRequest,
    CuttingDiagnosticsDTO,
    CuttingOperationDTO,
    EligibleMaterialDTO,
    EligibleMaterialsPageDTO,
    LayoutValidationDTO,
    UpdateCuttingPlanRequest,
    ValidateLayoutRequest,
)
from app.services.auth_service import AuthError
from app.services.cutting_service import (
    approve_cutting_operation,
    cancel_cutting_operation,
    complete_cutting_operation,
    create_cutting_operation,
    diagnose_cutting_operations,
    evaluate_cutting_eligibility,
    get_cutting_operation,
    get_eligible_material,
    list_cutting_operations,
    list_eligible_materials,
    start_cutting_operation,
    update_cutting_plan,
    validate_layout_preview,
)

router = APIRouter(prefix="/cutting", tags=["cutting"])


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


@router.get("/eligible-materials", response_model=EligibleMaterialsPageDTO)
def list_eligible_materials_endpoint(
    search: str = Query(default=""),
    shape_type: str = Query(default=""),
    eligible_only: bool = Query(default=True),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EligibleMaterialsPageDTO:
    """Server-side searchable and paginated material picker for the cutting planner."""
    assert ctx.organization is not None
    return list_eligible_materials(
        db,
        org_id=ctx.organization.id,
        search=search,
        shape_type=shape_type,
        eligible_only=eligible_only,
        sample_filter=sample_filter,
        page=page,
        page_size=page_size,
    )


@router.get("/eligible-materials/{item_id}", response_model=EligibleMaterialDTO)
def get_eligible_material_endpoint(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> EligibleMaterialDTO:
    """Direct lookup of a material item with geometry and cutting eligibility explanation."""
    assert ctx.organization is not None
    return get_eligible_material(db, org_id=ctx.organization.id, item_id=item_id)


@router.post("/validate-layout", response_model=LayoutValidationDTO)
def validate_cutting_layout_endpoint(
    payload: ValidateLayoutRequest,
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LayoutValidationDTO:
    assert ctx.organization is not None
    return validate_layout_preview(db, org_id=ctx.organization.id, payload=payload)


@router.get("/diagnostics", response_model=CuttingDiagnosticsDTO)
def cutting_diagnostics_endpoint(
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingDiagnosticsDTO:
    """Read-only reconciliation diagnostic for completed historical cutting operations."""
    assert ctx.organization is not None
    return diagnose_cutting_operations(
        db,
        org_id=ctx.organization.id,
        sample_filter=sample_filter,
        can_read_financial=("financial.read" in ctx.permissions),
    )


@router.get("/operations", response_model=list[CuttingOperationDTO])
def list_operations_endpoint(
    status: str = Query(default=""),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[CuttingOperationDTO]:
    assert ctx.organization is not None
    return list_cutting_operations(
        db,
        org_id=ctx.organization.id,
        status=status,
        sample_filter=sample_filter,
        can_read_financial=("financial.read" in ctx.permissions),
    )


@router.post("/operations", response_model=CuttingOperationDTO, status_code=201)
def create_operation_endpoint(
    payload: CreateCuttingOperationRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("cutting.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    return create_cutting_operation(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.get("/operations/{op_id}", response_model=CuttingOperationDTO)
def get_operation_endpoint(
    op_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    return get_cutting_operation(
        db,
        org_id=ctx.organization.id,
        op_id=op_id,
        can_read_financial=("financial.read" in ctx.permissions),
    )


@router.put("/operations/{op_id}/plan", response_model=CuttingOperationDTO)
def update_plan_endpoint(
    op_id: uuid.UUID,
    payload: UpdateCuttingPlanRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("cutting.plan")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    return update_cutting_plan(
        db,
        org_id=ctx.organization.id,
        op_id=op_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/operations/{op_id}/approve", response_model=CuttingOperationDTO)
def approve_operation_endpoint(
    op_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("cutting.approve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    return approve_cutting_operation(
        db,
        org_id=ctx.organization.id,
        op_id=op_id,
        actor_user_id=ctx.user.id,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/operations/{op_id}/start", response_model=CuttingOperationDTO)
def start_operation_endpoint(
    op_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("cutting.execute")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    return start_cutting_operation(
        db,
        org_id=ctx.organization.id,
        op_id=op_id,
        actor_user_id=ctx.user.id,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/operations/{op_id}/complete", response_model=CuttingOperationDTO)
def complete_operation_endpoint(
    op_id: uuid.UUID,
    payload: CompleteCuttingRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("cutting.execute")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    if payload.recoverable_scrap_value_inr is not None and "financial.read" not in ctx.permissions:
        raise AuthError(
            403,
            "FORBIDDEN",
            "Permission financial.read is required to record recoverable scrap value.",
        )
    return complete_cutting_operation(
        db,
        org_id=ctx.organization.id,
        op_id=op_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/operations/{op_id}/cancel", response_model=CuttingOperationDTO)
def cancel_operation_endpoint(
    op_id: uuid.UUID,
    payload: CancelCuttingRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("cutting.cancel")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> CuttingOperationDTO:
    assert ctx.organization is not None
    return cancel_cutting_operation(
        db,
        org_id=ctx.organization.id,
        op_id=op_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.get("/remnants")
def list_reusable_remnants(
    response: Response,
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=200),
    ctx: AuthContext = Depends(require_permission("remnants.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    can_fin = "financial.read" in ctx.permissions
    q = (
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
            MaterialItem.org_id == ctx.organization.id,
            MaterialItem.material_category == "REMNANT",
            MaterialItem.is_archived.is_(False),
        )
    )
    if sample_filter == "sample":
        q = q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(MaterialItem.is_demo.is_(False))
    total_count = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    response.headers["X-Total-Count"] = str(total_count)
    rows = db.execute(
        q.order_by(desc(MaterialItem.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    results: list[dict[str, Any]] = []
    for it, b, gname, wh_name, loc_code in rows:
        eligible, reason, effective = evaluate_cutting_eligibility(it, b)
        # Trace parent, root sheet, generation depth, source op & consuming op safely
        gen_depth = 1
        parent_id: uuid.UUID | None = None
        parent_code: str | None = None
        source_op_id: uuid.UUID | None = None
        source_op_code: str | None = None

        parent_edge = db.scalar(
            select(MaterialGenealogy).where(
                MaterialGenealogy.org_id == ctx.organization.id,
                MaterialGenealogy.child_item_id == it.id,
            ).limit(1)
        )
        if parent_edge is not None:
            gen_depth = parent_edge.generation_depth
            parent_id = parent_edge.parent_item_id
            parent_code = db.scalar(
                select(MaterialItem.code).where(MaterialItem.id == parent_id)
            )
            if parent_edge.cutting_operation_id is not None:
                source_op_id = parent_edge.cutting_operation_id
                source_op_code = db.scalar(
                    select(CuttingOperation.code).where(CuttingOperation.id == source_op_id)
                )

        # Walk up to find original root sheet & previous cutting operations
        root_id: uuid.UUID | None = parent_id
        root_code: str | None = parent_code
        prev_ops: list[dict[str, str]] = []
        if source_op_id and source_op_code:
            prev_ops.append({"id": str(source_op_id), "code": source_op_code})
        cur_id = parent_id
        visited: set[uuid.UUID] = {it.id}
        for _ in range(16):
            if cur_id is None or cur_id in visited:
                break
            visited.add(cur_id)
            up = db.scalar(
                select(MaterialGenealogy).where(
                    MaterialGenealogy.org_id == ctx.organization.id,
                    MaterialGenealogy.child_item_id == cur_id,
                ).limit(1)
            )
            if up is None:
                root_id = cur_id
                root_code = db.scalar(
                    select(MaterialItem.code).where(MaterialItem.id == cur_id)
                )
                break
            if up.cutting_operation_id is not None:
                up_code = db.scalar(
                    select(CuttingOperation.code).where(
                        CuttingOperation.id == up.cutting_operation_id
                    )
                )
                if up_code and all(p["id"] != str(up.cutting_operation_id) for p in prev_ops):
                    prev_ops.append({"id": str(up.cutting_operation_id), "code": up_code})
            cur_id = up.parent_item_id

        consuming_row = db.execute(
            select(CuttingOperation.id, CuttingOperation.code)
            .join(CuttingInput, CuttingInput.cutting_operation_id == CuttingOperation.id)
            .where(
                CuttingInput.org_id == ctx.organization.id,
                CuttingInput.material_item_id == it.id,
                CuttingOperation.status == "COMPLETED",
            )
            .order_by(desc(CuttingOperation.completed_at))
            .limit(1)
        ).first()

        eff_w = (
            it.measured_weight_kg
            if it.measured_weight_kg is not None
            else it.calculated_weight_kg
        )
        results.append(
            {
                "id": str(it.id),
                "code": it.code,
                "description": it.description,
                "batch_code": b.code,
                "heat_number": b.heat_number,
                "grade_name": gname,
                "shape_type": it.shape_type,
                "length_mm": str(it.length_mm) if it.length_mm is not None else None,
                "width_mm": str(it.width_mm) if it.width_mm is not None else None,
                "thickness_mm": str(it.thickness_mm) if it.thickness_mm is not None else None,
                "area_mm2": str(it.area_mm2) if it.area_mm2 is not None else None,
                "weight_kg": str(eff_w) if eff_w is not None else None,
                "allocated_cost_inr": (
                    str(it.total_cost) if (can_fin and it.total_cost is not None) else None
                ),
                "status": it.status,
                "quality_disposition": effective,
                "eligible": eligible,
                "ineligible_reason": reason,
                "consumed_by_cutting_qty": str(it.consumed_by_cutting_qty),
                "available_qty": str(it.available_qty),
                "warehouse_name": wh_name,
                "location_code": loc_code,
                "geometry_verified": it.geometry_json is not None,
                "geometry_json": it.geometry_json,
                "generation_depth": gen_depth,
                "parent_item_id": str(parent_id) if parent_id else None,
                "parent_item_code": parent_code,
                "root_sheet_id": str(root_id) if root_id else None,
                "root_sheet_code": root_code,
                "source_cutting_op_id": str(source_op_id) if source_op_id else None,
                "source_cutting_op_code": source_op_code,
                "previous_cutting_ops": prev_ops,
                "consuming_cutting_op_id": str(consuming_row[0]) if consuming_row else None,
                "consuming_cutting_op_code": consuming_row[1] if consuming_row else None,
                "is_demo": it.is_demo,
                "created_at": it.created_at.isoformat(),
            }
        )
    return results


@router.get("/scrap")
def list_cutting_scrap(
    response: Response,
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    operation_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=200),
    ctx: AuthContext = Depends(require_permission("cutting_scrap.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict[str, Any]]:
    assert ctx.organization is not None
    can_fin = "financial.read" in ctx.permissions
    q = (
        select(
            CuttingOutput,
            CuttingOperation.id,
            CuttingOperation.code,
            CuttingOperation.completed_at,
        )
        .join(CuttingOperation, CuttingOperation.id == CuttingOutput.cutting_operation_id)
        .where(
            CuttingOutput.org_id == ctx.organization.id,
            CuttingOutput.output_class.in_(["SCRAP", "PROCESS_LOSS"]),
        )
    )
    if operation_id is not None:
        q = q.where(CuttingOperation.id == operation_id)
    if sample_filter == "sample":
        q = q.where(CuttingOperation.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(CuttingOperation.is_demo.is_(False))
    total_count = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    response.headers["X-Total-Count"] = str(total_count)
    rows = db.execute(
        q.order_by(desc(CuttingOperation.completed_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return [
        {
            "id": str(out.id),
            "operation_id": str(op_id),
            "operation_code": op_code,
            "output_class": out.output_class,
            "component_name": out.component_name,
            "scrap_classification": out.scrap_classification,
            "disposal_status": out.disposal_status,
            "area_mm2": str(out.output_area_mm2) if out.output_area_mm2 is not None else None,
            "weight_kg": str(out.output_weight_kg) if out.output_weight_kg is not None else None,
            "allocated_cost_inr": (
                str(out.allocated_cost_inr)
                if (can_fin and out.allocated_cost_inr is not None)
                else None
            ),
            "recoverable_value_inr": (
                str(out.recoverable_value_inr)
                if (can_fin and out.recoverable_value_inr is not None)
                else None
            ),
            "completed_at": comp_at.isoformat() if comp_at else None,
            "remarks": out.remarks,
        }
        for out, op_id, op_code, comp_at in rows
    ]


@router.get("/production-flow")
def read_production_flow(
    search: str = Query(default="", max_length=120),
    mode: Literal["sample", "operational", "all"] = Query(default="all"),
    page: int = Query(default=1, ge=1, le=1000000),
    ctx: AuthContext = Depends(require_permission("cutting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
    _inventory: AuthContext = Depends(require_permission("inventory.read")),  # noqa: B008
    _assembly: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
) -> dict[str, Any]:
    from app.services.production_flow import production_flow

    assert ctx.organization is not None
    return production_flow(db, ctx.organization.id, search, mode, page)


@router.get("/remnants/dashboard")
def read_remnant_dashboard(
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("remnants.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Return real remnant inventory, reuse, aging & proportional recoverable value metrics."""
    from app.services.remnant_service import build_remnant_dashboard

    assert ctx.organization is not None
    can_fin = "financial.read" in ctx.permissions
    return build_remnant_dashboard(
        db,
        org_id=ctx.organization.id,
        can_read_financial=can_fin,
        sample_filter=sample_filter,
    )


@router.post("/remnants/recommend")
def recommend_remnants_endpoint(
    payload: dict[str, Any],
    ctx: AuthContext = Depends(require_permission("remnants.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Rank eligible reusable remnants by actual geometric fit before recommending new sheets."""
    from decimal import Decimal

    from app.services.remnant_service import recommend_remnants

    assert ctx.organization is not None
    parts = payload.get("parts") or []
    if not isinstance(parts, list) or not parts:
        raise AuthError(422, "PARTS_REQUIRED", "Provide at least one part to evaluate remnant fit.")
    gid_raw = payload.get("material_grade_id")
    gid = uuid.UUID(gid_raw) if gid_raw else None
    thick_raw = payload.get("thickness_mm")
    thick = Decimal(str(thick_raw)) if thick_raw is not None else None
    return recommend_remnants(
        db,
        org_id=ctx.organization.id,
        can_read_financial="financial.read" in ctx.permissions,
        parts=parts,
        material_grade_id=gid,
        thickness_mm=thick,
        edge_margin_mm=float(payload.get("edge_margin_mm", 10.0)),
        spacing_mm=float(payload.get("spacing_mm", 8.0)),
        kerf_mm=float(payload.get("kerf_mm", 1.5)),
        allowed_rotations=payload.get("allowed_rotations"),
        sample_filter=str(payload.get("sample_filter", "all")),
    )
