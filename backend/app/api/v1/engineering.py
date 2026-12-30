"""REST API routes for Engineering Drawings, immutable DXF revisions & Component Library."""

from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from shapely.geometry import shape
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.core.config import get_settings
from app.db.base import utc_now
from app.core.audit import record_audit_event
from app.models.cutting import CuttingInput, CuttingOperation
from app.models.engineering import ComponentDesign, DrawingRevision, EngineeringDrawing, NestingJob
from app.models.master_data import MaterialGrade
from app.models.material import MaterialBatch, MaterialItem
from app.models.party import Customer
from app.services.auth_service import AuthError
from app.services.cutting_service import _check_input_eligibility
from app.services.inventory_tx_service import get_effective_quality
from app.services.dxf_service import (
    DEFAULT_STITCH_TOL_MM,
    estimate_weight_kg,
    export_layout_to_dxf_bytes,
    parse_dxf_bytes,
    sanitize_dxf_filename,
    sha256_bytes,
    store_drawing_file,
)
from app.services.nesting_service import build_stock_polygon, run_true_shape_nesting
from app.services.sequence_service import allocate_codes

router = APIRouter(prefix="/engineering", tags=["engineering"])


def _rev_dto(rev: DrawingRevision) -> dict[str, Any]:
    return {
        "id": str(rev.id),
        "drawing_id": str(rev.drawing_id),
        "revision_number": rev.revision_number,
        "revision_label": rev.revision_label,
        "original_filename": rev.original_filename,
        "file_size_bytes": rev.file_size_bytes,
        "sha256_checksum": rev.sha256_checksum,
        "dxf_version": rev.dxf_version,
        "declared_units": rev.declared_units,
        "effective_units": rev.effective_units,
        "unit_scale_to_mm": str(rev.unit_scale_to_mm),
        "conversion_tolerance_mm": str(rev.conversion_tolerance_mm),
        "layers": rev.layers_json,
        "active_layers": rev.active_layers_json,
        "entities_summary": rev.entities_summary_json,
        "unsupported_entities": rev.unsupported_entities_json,
        "geometry_json": rev.geometry_json,
        "validation_report": rev.validation_report_json,
        "bbox": rev.bbox_json,
        "net_area_mm2": str(rev.net_area_mm2) if rev.net_area_mm2 is not None else None,
        "hole_area_mm2": str(rev.hole_area_mm2) if rev.hole_area_mm2 is not None else None,
        "cutting_perimeter_mm": (
            str(rev.cutting_perimeter_mm) if rev.cutting_perimeter_mm is not None else None
        ),
        "contour_count": rev.contour_count,
        "pierce_count": rev.pierce_count,
        "is_valid_for_cutting": rev.is_valid_for_cutting,
        "approval_status": rev.approval_status,
        "repaired_from_revision_id": (
            str(rev.repaired_from_revision_id) if rev.repaired_from_revision_id else None
        ),
        "notes": rev.notes,
        "is_demo": rev.is_demo,
        "approved_at": rev.approved_at.isoformat() if rev.approved_at else None,
        "created_at": rev.created_at.isoformat(),
    }


def _drawing_dto(
    dwg: EngineeringDrawing,
    current_rev: DrawingRevision | None = None,
    rev_count: int = 0,
    customer_name: str | None = None,
) -> dict[str, Any]:
    return {
        "id": str(dwg.id),
        "code": dwg.code,
        "drawing_number": dwg.drawing_number,
        "title": dwg.title,
        "description": dwg.description,
        "part_number": dwg.part_number,
        "customer_id": str(dwg.customer_id) if dwg.customer_id else None,
        "customer_name": customer_name,
        "current_revision_id": str(dwg.current_revision_id) if dwg.current_revision_id else None,
        "revision_count": rev_count,
        "status": dwg.status,
        "is_demo": dwg.is_demo,
        "created_at": dwg.created_at.isoformat(),
        "updated_at": dwg.updated_at.isoformat(),
        "current_revision": _rev_dto(current_rev) if current_rev is not None else None,
    }


def _comp_dto(
    c: ComponentDesign,
    grade_name: str | None = None,
    density_kg_m3: Decimal | None = None,
    drawing_number: str | None = None,
    customer_name: str | None = None,
) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "code": c.code,
        "name": c.name,
        "revision_label": c.revision_label,
        "drawing_id": str(c.drawing_id) if c.drawing_id else None,
        "drawing_number": drawing_number,
        "drawing_revision_id": str(c.drawing_revision_id) if c.drawing_revision_id else None,
        "shape_type": c.shape_type,
        "dimensions": c.dimensions_json,
        "geometry_json": c.geometry_json,
        "material_grade_id": str(c.material_grade_id) if c.material_grade_id else None,
        "material_grade_name": grade_name,
        "density_kg_m3": str(density_kg_m3) if density_kg_m3 is not None else None,
        "thickness_mm": str(c.thickness_mm) if c.thickness_mm is not None else None,
        "net_area_mm2": str(c.net_area_mm2) if c.net_area_mm2 is not None else None,
        "hole_area_mm2": str(c.hole_area_mm2) if c.hole_area_mm2 is not None else None,
        "cutting_perimeter_mm": (
            str(c.cutting_perimeter_mm) if c.cutting_perimeter_mm is not None else None
        ),
        "estimated_weight_kg": (
            str(c.estimated_weight_kg) if c.estimated_weight_kg is not None else None
        ),
        "tolerance_mm": str(c.tolerance_mm) if c.tolerance_mm is not None else None,
        "customer_id": str(c.customer_id) if c.customer_id else None,
        "customer_name": customer_name,
        "status": c.status,
        "notes": c.notes,
        "is_demo": c.is_demo,
        "created_at": c.created_at.isoformat(),
    }


def _save_revision_from_bytes(
    db: Session,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID | None,
    drawing: EngineeringDrawing,
    data: bytes,
    filename: str,
    unit_override: str | None = None,
    active_layers: list[str] | None = None,
    stitch_tolerance_mm: float = DEFAULT_STITCH_TOL_MM,
    repair_mode: bool = False,
    repaired_from_id: uuid.UUID | None = None,
    notes: str | None = None,
    is_demo: bool = False,
) -> DrawingRevision:
    settings = get_settings()
    if len(data) == 0:
        raise AuthError(422, "EMPTY_FILE", "Uploaded DXF file is empty.")
    if len(data) > settings.document_max_size_bytes:
        raise AuthError(
            413,
            "FILE_TOO_LARGE",
            f"DXF exceeds max allowed size ({settings.document_max_size_bytes // (1024 * 1024)} MB).",
        )
    try:
        parsed = parse_dxf_bytes(
            data,
            unit_override=unit_override or None,
            active_layers=active_layers,
            stitch_tolerance_mm=stitch_tolerance_mm,
            repair_mode=repair_mode,
        )
    except ValueError as exc:
        raise AuthError(422, "INVALID_DXF", str(exc)) from exc

    safe_name = sanitize_dxf_filename(filename)
    checksum = sha256_bytes(data)
    storage_key = store_drawing_file(settings.document_storage_path, org_id, data)

    max_rev = int(
        db.scalar(
            select(func.coalesce(func.max(DrawingRevision.revision_number), 0)).where(
                DrawingRevision.org_id == org_id,
                DrawingRevision.drawing_id == drawing.id,
            )
        )
        or 0
    )
    next_num = max_rev + 1
    rev_label = f"Rev {next_num}" if next_num > 1 else "Rev 1"
    rev = DrawingRevision(
        org_id=org_id,
        drawing_id=drawing.id,
        revision_number=next_num,
        revision_label=rev_label,
        original_filename=safe_name,
        storage_key=storage_key,
        file_size_bytes=len(data),
        sha256_checksum=checksum,
        dxf_version=parsed.dxf_version,
        declared_units=parsed.declared_units,
        effective_units=parsed.effective_units,
        unit_scale_to_mm=Decimal(str(parsed.unit_scale_to_mm)),
        conversion_tolerance_mm=Decimal(str(parsed.conversion_tolerance_mm)),
        layers_json=parsed.layers,
        active_layers_json=active_layers,
        entities_summary_json=parsed.entities_summary,
        unsupported_entities_json=parsed.unsupported_entities,
        geometry_json=parsed.geometry_geojson,
        validation_report_json={
            "issues": parsed.validation_issues,
            "is_valid_for_cutting": parsed.is_valid_for_cutting,
            "error_count": sum(1 for i in parsed.validation_issues if i["severity"] == "ERROR"),
            "warning_count": sum(1 for i in parsed.validation_issues if i["severity"] == "WARNING"),
        },
        bbox_json=parsed.bbox,
        net_area_mm2=Decimal(str(parsed.net_area_mm2)),
        hole_area_mm2=Decimal(str(parsed.hole_area_mm2)),
        cutting_perimeter_mm=Decimal(str(parsed.cutting_perimeter_mm)),
        contour_count=parsed.contour_count,
        pierce_count=parsed.pierce_count,
        is_valid_for_cutting=parsed.is_valid_for_cutting,
        approval_status="DRAFT",
        repaired_from_revision_id=repaired_from_id,
        notes=notes,
        is_demo=is_demo,
        uploaded_by_user_id=user_id,
    )
    db.add(rev)
    db.flush()
    drawing.current_revision_id = rev.id
    drawing.version += 1
    db.flush()
    return rev


@router.get("/drawings")
def list_drawings(
    search: str = Query(default=""),
    status: str = Query(default=""),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("drawings.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(EngineeringDrawing).where(EngineeringDrawing.org_id == org_id)
    if status:
        q = q.where(EngineeringDrawing.status == status)
    if sample_filter == "sample":
        q = q.where(EngineeringDrawing.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(EngineeringDrawing.is_demo.is_(False))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                EngineeringDrawing.code.ilike(pat),
                EngineeringDrawing.drawing_number.ilike(pat),
                EngineeringDrawing.title.ilike(pat),
                EngineeringDrawing.part_number.ilike(pat),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(EngineeringDrawing.updated_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    rev_ids = [d.current_revision_id for d in rows if d.current_revision_id]
    revs: dict[uuid.UUID, DrawingRevision] = {}
    if rev_ids:
        for r in db.scalars(
            select(DrawingRevision).where(
                DrawingRevision.org_id == org_id, DrawingRevision.id.in_(rev_ids)
            )
        ).all():
            revs[r.id] = r
    cust_ids = [d.customer_id for d in rows if d.customer_id]
    custs: dict[uuid.UUID, str] = {}
    if cust_ids:
        for cid, cname in db.execute(
            select(Customer.id, Customer.company_name).where(
                Customer.org_id == org_id, Customer.id.in_(cust_ids)
            )
        ).all():
            custs[cid] = cname
    rev_counts: dict[uuid.UUID, int] = {}
    if rows:
        for did, cnt in db.execute(
            select(DrawingRevision.drawing_id, func.count(DrawingRevision.id))
            .where(
                DrawingRevision.org_id == org_id,
                DrawingRevision.drawing_id.in_([d.id for d in rows]),
            )
            .group_by(DrawingRevision.drawing_id)
        ).all():
            rev_counts[did] = int(cnt)
    return {
        "items": [
            _drawing_dto(
                d,
                revs.get(d.current_revision_id) if d.current_revision_id else None,
                rev_counts.get(d.id, 0),
                custs.get(d.customer_id) if d.customer_id else None,
            )
            for d in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/drawings/upload")
async def upload_drawing_dxf(
    file: UploadFile = File(...),  # noqa: B008
    drawing_number: str = Form(...),
    title: str = Form(...),
    part_number: str = Form(default=""),
    description: str = Form(default=""),
    customer_id: str = Form(default=""),
    unit_override: str = Form(default=""),
    stitch_tolerance_mm: float = Form(default=DEFAULT_STITCH_TOL_MM),
    notes: str = Form(default=""),
    ctx: AuthContext = Depends(require_permission("drawings.upload")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    raw_name = file.filename or "drawing.dxf"
    if not raw_name.lower().endswith(".dxf"):
        raise AuthError(422, "INVALID_FILE_TYPE", "Only .dxf files are supported for CAD import.")
    data = await file.read()
    dwg_num = drawing_number.strip()
    if not dwg_num or not title.strip():
        raise AuthError(422, "REQUIRED_FIELDS", "Drawing number and title are required.")

    existing = db.scalar(
        select(EngineeringDrawing).where(
            EngineeringDrawing.org_id == org_id,
            EngineeringDrawing.drawing_number == dwg_num,
        )
    )
    if existing is None:
        cid = uuid.UUID(customer_id) if customer_id.strip() else None
        if cid is not None:
            cust = db.scalar(select(Customer.id).where(Customer.org_id == org_id, Customer.id == cid))
            if cust is None:
                raise AuthError(404, "CUSTOMER_NOT_FOUND", "Selected customer not found.")
        code = allocate_codes(db, org_id=org_id, entity_key="drawing")[0]
        existing = EngineeringDrawing(
            org_id=org_id,
            code=code,
            drawing_number=dwg_num,
            title=title.strip(),
            description=description.strip() or None,
            part_number=part_number.strip() or None,
            customer_id=cid,
            status="ACTIVE",
            created_by_user_id=ctx.user.id,
        )
        db.add(existing)
        db.flush()

    rev = _save_revision_from_bytes(
        db,
        org_id=org_id,
        user_id=ctx.user.id,
        drawing=existing,
        data=data,
        filename=raw_name,
        unit_override=unit_override.strip() or None,
        stitch_tolerance_mm=max(0.001, min(5.0, float(stitch_tolerance_mm))),
        notes=notes.strip() or None,
    )
    db.commit()
    return _drawing_dto(existing, rev, rev.revision_number)


@router.get("/drawings/{drawing_id}")
def get_drawing_detail(
    drawing_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("drawings.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    dwg = db.scalar(
        select(EngineeringDrawing).where(
            EngineeringDrawing.org_id == org_id, EngineeringDrawing.id == drawing_id
        )
    )
    if dwg is None:
        raise AuthError(404, "DRAWING_NOT_FOUND", "Engineering drawing not found.")
    revs = list(
        db.scalars(
            select(DrawingRevision)
            .where(DrawingRevision.org_id == org_id, DrawingRevision.drawing_id == drawing_id)
            .order_by(desc(DrawingRevision.revision_number))
        ).all()
    )
    cname: str | None = None
    if dwg.customer_id:
        cname = db.scalar(
            select(Customer.company_name).where(
                Customer.org_id == org_id, Customer.id == dwg.customer_id
            )
        )
    current = next((r for r in revs if r.id == dwg.current_revision_id), revs[0] if revs else None)
    out = _drawing_dto(dwg, current, len(revs), cname)
    out["revisions"] = [_rev_dto(r) for r in revs]
    return out


class ReprocessRevisionRequest(BaseModel):
    unit_override: str | None = None
    active_layers: list[str] | None = None
    stitch_tolerance_mm: float = Field(default=DEFAULT_STITCH_TOL_MM, ge=0.001, le=5.0)
    repair_mode: bool = False
    notes: str | None = None


@router.post("/revisions/{revision_id}/reprocess")
def reprocess_or_repair_revision(
    revision_id: uuid.UUID,
    payload: ReprocessRevisionRequest,
    ctx: AuthContext = Depends(require_permission("drawings.upload")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create a NEW immutable revision from the stored original DXF with updated layers/units/repair."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    src = db.scalar(
        select(DrawingRevision).where(
            DrawingRevision.org_id == org_id, DrawingRevision.id == revision_id
        )
    )
    if src is None:
        raise AuthError(404, "REVISION_NOT_FOUND", "Drawing revision not found.")
    dwg = db.scalar(
        select(EngineeringDrawing).where(
            EngineeringDrawing.org_id == org_id, EngineeringDrawing.id == src.drawing_id
        )
    )
    if dwg is None:
        raise AuthError(404, "DRAWING_NOT_FOUND", "Parent drawing not found.")
    settings = get_settings()
    full_path = Path(settings.document_storage_path) / src.storage_key
    if not full_path.exists():
        raise AuthError(404, "FILE_MISSING", "Original stored DXF file could not be located.")
    data = full_path.read_bytes()
    new_rev = _save_revision_from_bytes(
        db,
        org_id=org_id,
        user_id=ctx.user.id,
        drawing=dwg,
        data=data,
        filename=src.original_filename,
        unit_override=payload.unit_override,
        active_layers=payload.active_layers,
        stitch_tolerance_mm=payload.stitch_tolerance_mm,
        repair_mode=payload.repair_mode,
        repaired_from_id=src.id if payload.repair_mode else None,
        notes=payload.notes or ("Repaired from " + src.revision_label if payload.repair_mode else None),
        is_demo=src.is_demo,
    )
    db.commit()
    return _rev_dto(new_rev)


@router.post("/revisions/{revision_id}/approve")
def approve_revision(
    revision_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("drawings.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    rev = db.scalar(
        select(DrawingRevision).where(
            DrawingRevision.org_id == org_id, DrawingRevision.id == revision_id
        )
    )
    if rev is None:
        raise AuthError(404, "REVISION_NOT_FOUND", "Drawing revision not found.")
    if not rev.is_valid_for_cutting:
        raise AuthError(
            422,
            "INVALID_GEOMETRY",
            "Cannot approve a drawing revision with blocking geometry validation errors.",
        )
    # Mark previously approved revisions as SUPERSEDED
    prev_approved = list(
        db.scalars(
            select(DrawingRevision).where(
                DrawingRevision.org_id == org_id,
                DrawingRevision.drawing_id == rev.drawing_id,
                DrawingRevision.approval_status == "APPROVED",
                DrawingRevision.id != rev.id,
            )
        ).all()
    )
    for pr in prev_approved:
        pr.approval_status = "SUPERSEDED"
    rev.approval_status = "APPROVED"
    rev.approved_by_user_id = ctx.user.id
    rev.approved_at = utc_now()
    db.commit()
    return _rev_dto(rev)


@router.get("/revisions/{revision_id}/download")
def download_revision_dxf(
    revision_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("drawings.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    rev = db.scalar(
        select(DrawingRevision).where(
            DrawingRevision.org_id == org_id, DrawingRevision.id == revision_id
        )
    )
    if rev is None:
        raise AuthError(404, "REVISION_NOT_FOUND", "Drawing revision not found.")
    settings = get_settings()
    full_path = Path(settings.document_storage_path) / rev.storage_key
    if not full_path.exists():
        raise AuthError(404, "FILE_MISSING", "Original DXF file is missing on storage.")
    data = full_path.read_bytes()
    return Response(
        content=data,
        media_type="application/dxf",
        headers={"Content-Disposition": f'attachment; filename="{rev.original_filename}"'},
    )


class CreateComponentDesignRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    revision_label: str = Field(default="A", max_length=32)
    drawing_id: uuid.UUID | None = None
    drawing_revision_id: uuid.UUID | None = None
    shape_type: str = Field(default="RECTANGLE")
    dimensions: dict[str, Any] = Field(default_factory=dict)
    geometry_json: dict[str, Any] | None = None
    material_grade_id: uuid.UUID | None = None
    thickness_mm: Decimal | None = Field(default=None, gt=0)
    tolerance_mm: Decimal | None = Field(default=None, ge=0)
    customer_id: uuid.UUID | None = None
    notes: str | None = None


@router.get("/components")
def list_component_designs(
    search: str = Query(default=""),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("drawings.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(ComponentDesign).where(
        ComponentDesign.org_id == org_id, ComponentDesign.status == "ACTIVE"
    )
    if sample_filter == "sample":
        q = q.where(ComponentDesign.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(ComponentDesign.is_demo.is_(False))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(or_(ComponentDesign.code.ilike(pat), ComponentDesign.name.ilike(pat)))
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(ComponentDesign.updated_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    grade_ids = [r.material_grade_id for r in rows if r.material_grade_id]
    grades: dict[uuid.UUID, tuple[str, Decimal]] = {}
    if grade_ids:
        for gid, gname, rho in db.execute(
            select(MaterialGrade.id, MaterialGrade.grade_name, MaterialGrade.density_kg_m3).where(
                MaterialGrade.org_id == org_id, MaterialGrade.id.in_(grade_ids)
            )
        ).all():
            grades[gid] = (gname, rho)
    dwg_ids = [r.drawing_id for r in rows if r.drawing_id]
    dwgs: dict[uuid.UUID, str] = {}
    if dwg_ids:
        for did, dnum in db.execute(
            select(EngineeringDrawing.id, EngineeringDrawing.drawing_number).where(
                EngineeringDrawing.org_id == org_id, EngineeringDrawing.id.in_(dwg_ids)
            )
        ).all():
            dwgs[did] = dnum
    cust_ids = [r.customer_id for r in rows if r.customer_id]
    custs: dict[uuid.UUID, str] = {}
    if cust_ids:
        for cid, cname in db.execute(
            select(Customer.id, Customer.company_name).where(
                Customer.org_id == org_id, Customer.id.in_(cust_ids)
            )
        ).all():
            custs[cid] = cname
    return {
        "items": [
            _comp_dto(
                r,
                grades[r.material_grade_id][0] if r.material_grade_id in grades else None,
                grades[r.material_grade_id][1] if r.material_grade_id in grades else None,
                dwgs.get(r.drawing_id) if r.drawing_id else None,
                custs.get(r.customer_id) if r.customer_id else None,
            )
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/components")
def create_component_design(
    payload: CreateComponentDesignRequest,
    ctx: AuthContext = Depends(require_permission("drawings.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    net_area: Decimal | None = None
    hole_area: Decimal | None = None
    perimeter: Decimal | None = None
    geom = payload.geometry_json
    shape_type = payload.shape_type
    dims = dict(payload.dimensions)

    if payload.drawing_revision_id:
        rev = db.scalar(
            select(DrawingRevision).where(
                DrawingRevision.org_id == org_id,
                DrawingRevision.id == payload.drawing_revision_id,
            )
        )
        if rev is None:
            raise AuthError(404, "REVISION_NOT_FOUND", "Linked drawing revision not found.")
        net_area = rev.net_area_mm2
        hole_area = rev.hole_area_mm2
        perimeter = rev.cutting_perimeter_mm
        geom = rev.geometry_json
        shape_type = "DXF"
        if rev.bbox_json:
            dims.setdefault("width_mm", rev.bbox_json.get("width_mm"))
            dims.setdefault("height_mm", rev.bbox_json.get("height_mm"))
    elif geom:
        try:
            g = shape(geom)
            net_area = Decimal(str(round(float(g.area), 4)))
            perimeter = Decimal(str(round(float(g.length), 4)))
        except Exception:
            pass

    density: Decimal | None = None
    gname: str | None = None
    if payload.material_grade_id:
        gr = db.scalar(
            select(MaterialGrade).where(
                MaterialGrade.org_id == org_id, MaterialGrade.id == payload.material_grade_id
            )
        )
        if gr is None:
            raise AuthError(404, "GRADE_NOT_FOUND", "Selected material grade not found.")
        density = gr.density_kg_m3
        gname = gr.grade_name

    # Never infer thickness — only calculate weight when BOTH thickness and density are explicit
    est_wt = estimate_weight_kg(net_area, payload.thickness_mm, density)
    code = allocate_codes(db, org_id=org_id, entity_key="component_design")[0]
    comp = ComponentDesign(
        org_id=org_id,
        code=code,
        name=payload.name.strip(),
        revision_label=payload.revision_label.strip() or "A",
        drawing_id=payload.drawing_id,
        drawing_revision_id=payload.drawing_revision_id,
        shape_type=shape_type,
        dimensions_json=dims,
        geometry_json=geom,
        material_grade_id=payload.material_grade_id,
        thickness_mm=payload.thickness_mm,
        net_area_mm2=net_area,
        hole_area_mm2=hole_area,
        cutting_perimeter_mm=perimeter,
        estimated_weight_kg=est_wt,
        tolerance_mm=payload.tolerance_mm,
        customer_id=payload.customer_id,
        notes=payload.notes,
        created_by_user_id=ctx.user.id,
    )
    db.add(comp)
    db.commit()
    return _comp_dto(comp, gname, density)


class RunNestingRequest(BaseModel):
    title: str | None = None
    mode: Literal["MANUAL", "ASSISTED", "AUTO"] = "AUTO"
    stocks: list[dict[str, Any]] = Field(..., min_length=1)
    parts: list[dict[str, Any]] = Field(..., min_length=1)
    edge_margin_mm: float = Field(default=10.0, ge=0.0)
    spacing_mm: float = Field(default=8.0, ge=0.0)
    kerf_mm: float = Field(default=1.5, ge=0.0)
    allowed_rotations: list[float] | None = None
    allow_part_in_hole: bool = False
    time_limit_ms: int = Field(default=4000, ge=500, le=15000)


@router.post("/nesting/run")
def run_nesting_endpoint(
    payload: RunNestingRequest,
    ctx: AuthContext = Depends(require_permission("nesting.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Run heuristic true-shape nesting across one or more sheets/remnants and persist job."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    can_fin = "financial.read" in ctx.permissions

    # Authoritatively re-verify any inventory-backed stock item on the backend
    verified_stocks: list[dict[str, Any]] = []
    for raw_st in payload.stocks:
        st = dict(raw_st)
        mid_raw = st.get("material_item_id")
        if mid_raw:
            try:
                mid = uuid.UUID(str(mid_raw))
            except ValueError as exc:
                raise AuthError(422, "INVALID_MATERIAL_ID", f"Invalid material_item_id: {mid_raw}") from exc
            row = db.execute(
                select(MaterialItem, MaterialBatch)
                .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
                .where(MaterialItem.org_id == org_id, MaterialItem.id == mid)
            ).first()
            if row is None:
                raise AuthError(404, "MATERIAL_NOT_FOUND", f"Stock item {mid_raw} not found.")
            item, batch = row
            if item.is_archived or item.available_qty <= 0:
                raise AuthError(
                    422,
                    "MATERIAL_UNAVAILABLE",
                    f"Stock item {item.code} has no available unreserved quantity.",
                )
            eff_q, _ = get_effective_quality(item, batch)
            if eff_q != "PASSED":
                raise AuthError(
                    422,
                    "MATERIAL_NOT_APPROVED",
                    f"Stock item {item.code} cannot be nested (effective QC: {eff_q}).",
                )
            st["id"] = str(item.id)
            st["material_item_id"] = str(item.id)
            st["label"] = item.code
            st["shape_type"] = item.shape_type
            if item.geometry_json:
                st["geometry_json"] = item.geometry_json
            if item.length_mm is not None:
                st["length_mm"] = float(item.length_mm)
            if item.width_mm is not None:
                st["width_mm"] = float(item.width_mm)
            if item.diameter_mm is not None:
                st["diameter_mm"] = float(item.diameter_mm)
            if item.inner_diameter_mm is not None:
                st["inner_diameter_mm"] = float(item.inner_diameter_mm)
            if item.base_mm is not None:
                st["base_mm"] = float(item.base_mm)
            if item.height_mm is not None:
                st["height_mm"] = float(item.height_mm)
            if can_fin and item.total_cost is not None:
                st["unit_cost"] = float(item.total_cost)
        verified_stocks.append(st)

    try:
        result = run_true_shape_nesting(
            stocks=verified_stocks,
            parts=payload.parts,
            edge_margin_mm=payload.edge_margin_mm,
            spacing_mm=payload.spacing_mm,
            kerf_mm=payload.kerf_mm,
            allowed_rotations=payload.allowed_rotations,
            allow_part_in_hole=payload.allow_part_in_hole,
            time_limit_ms=payload.time_limit_ms,
        )
    except ValueError as exc:
        raise AuthError(422, "INVALID_NESTING_INPUT", str(exc)) from exc

    code = allocate_codes(db, org_id=org_id, entity_key="nesting_job")[0]
    job = NestingJob(
        org_id=org_id,
        code=code,
        title=payload.title,
        mode=payload.mode,
        status=result["status"],
        params_json={
            "edge_margin_mm": payload.edge_margin_mm,
            "spacing_mm": payload.spacing_mm,
            "kerf_mm": payload.kerf_mm,
            "allowed_rotations": payload.allowed_rotations,
            "allow_part_in_hole": payload.allow_part_in_hole,
        },
        stock_json=verified_stocks,
        parts_json=payload.parts,
        candidates_json=result["candidates"],
        selected_candidate_index=0,
        best_utilization_pct=Decimal(str(result["best_utilization_pct"])),
        sheets_used=result["sheets_used"],
        execution_ms=result["execution_ms"],
        created_by_user_id=ctx.user.id,
    )
    db.add(job)
    db.commit()
    return {"id": str(job.id), "code": job.code, **result}


@router.get("/nesting/jobs")
def list_nesting_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("nesting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(NestingJob).where(NestingJob.org_id == org_id)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(NestingJob.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [
            {
                "id": str(j.id),
                "code": j.code,
                "title": j.title,
                "mode": j.mode,
                "status": j.status,
                "best_utilization_pct": (
                    str(j.best_utilization_pct) if j.best_utilization_pct is not None else None
                ),
                "sheets_used": j.sheets_used,
                "execution_ms": j.execution_ms,
                "cutting_operation_id": str(j.cutting_operation_id) if j.cutting_operation_id else None,
                "created_at": j.created_at.isoformat(),
            }
            for j in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/nesting/jobs/{job_id}")
def get_nesting_job_detail(
    job_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("nesting.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Reopen a saved nesting job with full candidate layouts, stock & parts."""
    assert ctx.organization is not None
    job = db.scalar(
        select(NestingJob).where(NestingJob.org_id == ctx.organization.id, NestingJob.id == job_id)
    )
    if job is None:
        raise AuthError(404, "NESTING_JOB_NOT_FOUND", "Nesting job not found.")
    return {
        "id": str(job.id),
        "code": job.code,
        "title": job.title,
        "mode": job.mode,
        "status": job.status,
        "params": job.params_json,
        "stocks": job.stock_json,
        "parts": job.parts_json,
        "candidates": job.candidates_json,
        "selected_candidate_index": job.selected_candidate_index,
        "best_utilization_pct": (
            str(job.best_utilization_pct) if job.best_utilization_pct is not None else None
        ),
        "sheets_used": job.sheets_used,
        "execution_ms": job.execution_ms,
        "cutting_operation_id": str(job.cutting_operation_id) if job.cutting_operation_id else None,
        "heuristic_notice": (
            "Heuristic true-shape nesting using Shapely polygon geometry. "
            "Candidate layouts are compared across strategies and are not claimed to be mathematically optimal."
        ),
        "created_at": job.created_at.isoformat(),
    }


class CreateCuttingOpsFromNestingRequest(BaseModel):
    candidate_index: int = Field(default=0, ge=0)
    cutting_method: str = "LASER"


@router.post("/nesting/jobs/{job_id}/create-cutting-operations")
def create_cutting_ops_from_nesting(
    job_id: uuid.UUID,
    payload: CreateCuttingOpsFromNestingRequest,
    ctx: AuthContext = Depends(require_permission("cutting.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> dict[str, Any]:
    """Create linked DRAFT CuttingOperations + authoritative CuttingInput rows from a saved nesting job."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    job = db.scalar(
        select(NestingJob)
        .where(NestingJob.org_id == org_id, NestingJob.id == job_id)
        .with_for_update()
    )
    if job is None:
        raise AuthError(404, "NESTING_JOB_NOT_FOUND", "Nesting job not found.")

    # Prevent duplicate creation / double stock consumption (atomic under row lock)
    existing_ops = list(
        db.scalars(
            select(CuttingOperation).where(
                CuttingOperation.org_id == org_id,
                CuttingOperation.nesting_layout_ref == job.code,
                CuttingOperation.status != "CANCELLED",
            )
        ).all()
    )
    if existing_ops:
        return {
            "already_created": True,
            "operations": [
                {"id": str(o.id), "code": o.code, "status": o.status} for o in existing_ops
            ],
        }

    candidates = job.candidates_json or []
    if payload.candidate_index >= len(candidates):
        raise AuthError(422, "INVALID_CANDIDATE", "Selected candidate layout index is out of range.")
    cand = candidates[payload.candidate_index]
    sheets = cand.get("sheets") or []
    all_placements = cand.get("placements") or []
    params = job.params_json or {}
    stocks_by_id = {str(s.get("id")): s for s in (job.stock_json or [])}

    created: list[CuttingOperation] = []
    for s_info in sheets:
        s_idx = int(s_info.get("sheet_index", 0))
        sheet_placements = [p for p in all_placements if int(p.get("sheet_index", 0)) == s_idx]
        if not sheet_placements:
            continue

        # Validate & lock actual inventory MaterialItem + MaterialBatch (NEVER consume during planning!)
        stock_id_str = s_info.get("stock_id")
        stock_meta = stocks_by_id.get(str(stock_id_str)) or {}
        mat_id_raw = stock_meta.get("material_item_id") or stock_id_str
        inv_item: MaterialItem | None = None
        inv_batch: MaterialBatch | None = None
        if mat_id_raw:
            try:
                mat_uuid = uuid.UUID(str(mat_id_raw))
            except ValueError:
                mat_uuid = None
            if mat_uuid is not None:
                inv_item = db.scalar(
                    select(MaterialItem)
                    .where(MaterialItem.org_id == org_id, MaterialItem.id == mat_uuid)
                    .with_for_update()
                )
                if inv_item is None:
                    raise AuthError(
                        404,
                        "MATERIAL_NOT_FOUND",
                        f"Source inventory item {mat_id_raw} not found in this organization.",
                    )
                inv_batch = db.scalar(
                    select(MaterialBatch)
                    .where(MaterialBatch.org_id == org_id, MaterialBatch.id == inv_item.batch_id)
                    .with_for_update()
                )
                assert inv_batch is not None
                _check_input_eligibility(
                    db,
                    org_id=org_id,
                    item=inv_item,
                    batch=inv_batch,
                    reservation_id=None,
                )

        if inv_item is None:
            raise AuthError(
                422,
                "INVENTORY_ITEM_REQUIRED",
                "Cannot create a linked cutting operation without an eligible inventory material_item_id.",
            )

        op_code = allocate_codes(db, org_id=org_id, entity_key="cutting")[0]
        drawing_refs = sorted(
            {str(p.get("drawing_revision_id")) for p in sheet_placements if p.get("drawing_revision_id")}
        )
        input_area = (
            inv_item.area_mm2
            if inv_item.area_mm2 is not None
            else Decimal(str(s_info.get("sheet_area_mm2") or 1))
        )
        input_weight = (
            inv_item.measured_weight_kg
            if inv_item.measured_weight_kg is not None
            else inv_item.calculated_weight_kg
        )

        op = CuttingOperation(
            org_id=org_id,
            code=op_code,
            title=f"{job.code} — {inv_item.code}",
            status="DRAFT",
            cutting_method=payload.cutting_method.upper(),
            kerf_width_mm=Decimal(str(params.get("kerf_mm", 1.5))),
            edge_margin_mm=Decimal(str(params.get("edge_margin_mm", 10.0))),
            part_spacing_mm=Decimal(str(params.get("spacing_mm", 8.0))),
            layout_status="MANUAL_PLAN",
            nesting_layout_ref=job.code,
            drawing_revision_ref=drawing_refs[0] if drawing_refs else None,
            is_demo=inv_item.is_demo,
            layout_json={
                "source_nesting_job_id": str(job.id),
                "source_nesting_job_code": job.code,
                "selected_candidate_index": payload.candidate_index,
                "sheet_index": s_idx,
                "source_material_item_id": str(inv_item.id),
                "source_batch_id": str(inv_item.batch_id),
                "strategy": cand.get("strategy"),
                "stock_geometry_json": s_info.get("stock_geojson"),
                "placements": sheet_placements,
            },
            planned_outputs_json=[
                {
                    "label": p.get("label"),
                    "part_id": p.get("part_id"),
                    "area_mm2": p.get("area_mm2"),
                    "rotation_deg": p.get("rotation_deg"),
                    "x_mm": p.get("x_mm"),
                    "y_mm": p.get("y_mm"),
                    "polygon_geojson": p.get("polygon_geojson"),
                }
                for p in sheet_placements
            ],
            input_area_mm2=input_area,
            input_weight_kg=input_weight,
            component_output_area_mm2=Decimal(str(s_info.get("parts_area_mm2") or 0)),
            remnant_area_mm2=Decimal(str(s_info.get("remaining_area_mm2") or 0)),
            operator_user_id=ctx.user.id,
        )
        db.add(op)
        db.flush()
        db.add(
            CuttingInput(
                org_id=org_id,
                cutting_operation_id=op.id,
                material_item_id=inv_item.id,
                consumed_qty=Decimal("1"),
                unit="pcs",
                input_area_mm2=op.input_area_mm2,
                input_weight_kg=op.input_weight_kg,
            )
        )
        record_audit_event(
            db,
            action="CUTTING_OPERATION_CREATED_FROM_NESTING",
            entity_type="cutting_operation",
            org_id=org_id,
            actor_user_id=ctx.user.id,
            entity_id=op.id,
            after_state={
                "code": op.code,
                "nesting_job": job.code,
                "input_material": inv_item.code,
                "candidate_index": payload.candidate_index,
                "sheet_index": s_idx,
            },
        )
        created.append(op)

    if created:
        job.cutting_operation_id = created[0].id
        job.selected_candidate_index = payload.candidate_index
    db.commit()
    return {
        "already_created": False,
        "operations": [{"id": str(o.id), "code": o.code, "status": o.status} for o in created],
    }


class ExportNestingDxfRequest(BaseModel):
    stock: dict[str, Any]
    placements: list[dict[str, Any]]
    title: str = "TRACEROOT Cutting Layout"


@router.post("/nesting/export-dxf")
def export_nesting_dxf_endpoint(
    payload: ExportNestingDxfRequest,
    ctx: AuthContext = Depends(require_permission("nesting.read")),  # noqa: B008
) -> Response:
    try:
        sheet_poly = build_stock_polygon(payload.stock)
        raw = export_layout_to_dxf_bytes(
            sheet_polygon=sheet_poly,
            placements=payload.placements,
            title=payload.title,
        )
    except ValueError as exc:
        raise AuthError(422, "EXPORT_FAILED", str(exc)) from exc
    return Response(
        content=raw,
        media_type="application/dxf",
        headers={"Content-Disposition": 'attachment; filename="cutting_layout.dxf"'},
    )
