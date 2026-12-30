"""API endpoints for Phase 1E.3 QR/Data Matrix, Labels, Engraving, Scanning & Public Verify."""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import AuthContext, get_db, require_permission
from app.core.audit import record_audit_event
from app.core.config import Settings, get_settings
from app.db.base import utc_now
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem
from app.models.organization import Organization, User
from app.models.product import Assembly, Product, ProductInstance
from app.models.quality import Document, DocumentLink
from app.models.traceability import (
    AuditLog,
    IdentifierExportEvent,
    LabelTemplate,
    QRIdentifier,
    QRScanEvent,
)
from app.schemas.identifiers import (
    BulkExportRequest,
    CreateIdentifierRequest,
    IdentifierDTO,
    LabelLayoutModeLiteral,
    LabelPreviewLineDTO,
    LabelPreviewRequest,
    LabelPreviewResponse,
    LabelTemplateCreateRequest,
    LabelTemplateDTO,
    LabelTemplateUpdateRequest,
    PublicVerifyResponse,
    PublishIdentifierRequest,
    ReplaceIdentifierRequest,
    ReviewScanRequest,
    RevokeIdentifierRequest,
    ScanEventDTO,
    ScanResolveRequest,
    ScanResolveResponse,
)
from app.schemas.master_data import PageResponse
from app.services.auth_service import AuthError
from app.services.barcode_service import (
    LayoutMode,
    build_bulk_zip,
    build_symbol_svg_fragment,
    compute_label_layout,
    decode_barcode_bytes,
    render_printable_label_pdf,
    render_symbol_png,
    render_symbol_svg,
    validate_public_base_url,
)
from app.services.export_service import export_csv, format_local_timestamp
from app.services.inventory_tx_service import get_effective_quality
from app.services.sequence_service import allocate_code

router = APIRouter(tags=["identifiers-and-scanning"])

# Lightweight in-process sliding window rate limiter for public verification endpoint
_public_hits: dict[str, deque[float]] = defaultdict(deque)


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _target_id_of(qr: QRIdentifier) -> uuid.UUID:
    for val in (
        qr.material_item_id,
        qr.batch_id,
        qr.product_id,
        qr.product_instance_id,
        qr.assembly_id,
    ):
        if val is not None:
            return val
    return qr.id


def _target_code(db: Session, org_id: uuid.UUID, target_type: str, target_id: uuid.UUID) -> str:
    if target_type == "MATERIAL_ITEM":
        return (
            db.scalar(
                select(MaterialItem.code).where(
                    MaterialItem.org_id == org_id, MaterialItem.id == target_id
                )
            )
            or ""
        )
    if target_type == "MATERIAL_BATCH":
        return (
            db.scalar(
                select(MaterialBatch.code).where(
                    MaterialBatch.org_id == org_id, MaterialBatch.id == target_id
                )
            )
            or ""
        )
    if target_type == "PRODUCT":
        return (
            db.scalar(
                select(Product.code).where(Product.org_id == org_id, Product.id == target_id)
            )
            or ""
        )
    if target_type == "PRODUCT_INSTANCE":
        return (
            db.scalar(
                select(ProductInstance.serial_number).where(
                    ProductInstance.org_id == org_id, ProductInstance.id == target_id
                )
            )
            or ""
        )
    if target_type == "ASSEMBLY":
        return (
            db.scalar(
                select(Assembly.code).where(Assembly.org_id == org_id, Assembly.id == target_id)
            )
            or ""
        )
    return ""


def _validate_target_exists(
    db: Session, org_id: uuid.UUID, target_type: str, target_id: uuid.UUID
) -> str:
    code = _target_code(db, org_id, target_type, target_id)
    if not code:
        raise AuthError(404, "TARGET_NOT_FOUND", f"{target_type} not found in active organization.")
    return code


def _fk_kwargs(target_type: str, target_id: uuid.UUID) -> dict[str, uuid.UUID | None]:
    return {
        "batch_id": target_id if target_type == "MATERIAL_BATCH" else None,
        "material_item_id": target_id if target_type == "MATERIAL_ITEM" else None,
        "product_id": target_id if target_type == "PRODUCT" else None,
        "product_instance_id": target_id if target_type == "PRODUCT_INSTANCE" else None,
        "assembly_id": target_id if target_type == "ASSEMBLY" else None,
    }


def _to_dto(
    db: Session,
    qr: QRIdentifier,
    warnings: list[str] | None = None,
    *,
    include_public_token: bool = False,
) -> IdentifierDTO:
    tid = _target_id_of(qr)
    env_warnings = list(warnings or [])
    if qr.payload_mode == "PUBLIC_URL":
        env_warnings.extend(validate_public_base_url(qr.payload))
    return IdentifierDTO(
        id=qr.id,
        human_code=qr.human_code,
        target_type=qr.target_type,
        target_id=tid,
        target_display_code=_target_code(db, qr.org_id, qr.target_type, tid),
        code_format=qr.code_format,
        payload_mode=qr.payload_mode,
        payload=qr.payload,
        legacy_payload=qr.legacy_payload,
        public_token=qr.public_token if include_public_token else None,
        status=qr.status,
        label_revision=qr.label_revision,
        is_published=qr.is_published,
        published_at=qr.published_at.isoformat() if qr.published_at else None,
        public_display_name=qr.public_display_name,
        public_notes=qr.public_notes,
        replaced_by_id=qr.replaced_by_id,
        revoked_at=qr.revoked_at.isoformat() if qr.revoked_at else None,
        revocation_reason=qr.revocation_reason,
        warnings=env_warnings,
        created_at=qr.created_at.isoformat(),
    )


def _label_meta(db: Session, qr: QRIdentifier, org: Organization) -> dict[str, str | None]:
    tid = _target_id_of(qr)
    meta: dict[str, str | None] = {
        "payload": qr.payload,
        "code": _target_code(db, org.id, qr.target_type, tid),
        "factory_name": org.name,
        "grade": None,
        "batch": None,
        "heat": None,
        "dimensions": None,
    }
    if qr.target_type == "MATERIAL_ITEM":
        row = db.execute(
            select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
            .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
            .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
            .where(MaterialItem.org_id == org.id, MaterialItem.id == tid)
        ).first()
        if row:
            it, b, g_name = row
            meta["grade"] = g_name
            meta["batch"] = f"Batch: {b.code}"
            meta["heat"] = f"Heat: {b.heat_number}"
            if it.length_mm and it.width_mm:
                t = f" x {it.thickness_mm.normalize():f}" if it.thickness_mm else ""
                l_val = it.length_mm.normalize()
                w_val = it.width_mm.normalize()
                meta["dimensions"] = f"{l_val:f}x{w_val:f}{t} mm"
    elif qr.target_type == "MATERIAL_BATCH":
        b_row = db.execute(
            select(MaterialBatch, MaterialGrade.grade_name)
            .join(MaterialGrade, MaterialGrade.id == MaterialBatch.material_grade_id)
            .where(MaterialBatch.org_id == org.id, MaterialBatch.id == tid)
        ).first()
        if b_row:
            b, g_name = b_row
            meta["grade"] = g_name
            meta["batch"] = f"Batch: {b.code}"
            meta["heat"] = f"Heat: {b.heat_number}"
    return meta


def _app_settings(request: Request) -> Settings:
    st = getattr(request.app.state, "settings", None)
    return st if isinstance(st, Settings) else get_settings()


def _build_payload(
    *,
    settings: Settings,
    human_code: str,
    payload_mode: str,
    legacy_payload: str | None,
    target_code: str,
) -> tuple[str, str | None, list[str]]:
    warnings: list[str] = []
    public_token: str | None = secrets.token_urlsafe(18)

    if payload_mode == "LEGACY":
        val = (legacy_payload or f"TRACEROOT://MATERIAL/{target_code}").strip()
        return val, public_token, warnings

    if payload_mode == "PUBLIC_URL":
        base = settings.public_verify_base_url.strip().rstrip("/")
        if not base:
            warnings.append(
                "PUBLIC_VERIFY_BASE_URL is not configured; falling back to compact internal code."
            )
            return human_code, public_token, warnings
        warnings.extend(validate_public_base_url(base))
        return f"{base}/verify/{public_token}", public_token, warnings

    # Default MODE A: compact opaque internal code suitable for QR & Data Matrix
    return human_code, public_token, warnings


# ---------------------------------------------------------------------------
# 1. Identifier CRUD, Lifecycle & Publishing
# ---------------------------------------------------------------------------


@router.post("/identifiers", response_model=IdentifierDTO, status_code=201)
def create_identifier(
    payload: CreateIdentifierRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("identifiers.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IdentifierDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    t_code = _validate_target_exists(db, org_id, payload.target_type, payload.target_id)

    # Return existing ACTIVE identifier of same format & mode for stable idempotent reprinting
    fk = _fk_kwargs(payload.target_type, payload.target_id)
    existing = db.scalar(
        select(QRIdentifier).where(
            QRIdentifier.org_id == org_id,
            QRIdentifier.target_type == payload.target_type,
            QRIdentifier.code_format == payload.code_format,
            QRIdentifier.status == "ACTIVE",
            QRIdentifier.material_item_id == fk["material_item_id"],
            QRIdentifier.batch_id == fk["batch_id"],
            QRIdentifier.product_id == fk["product_id"],
            QRIdentifier.product_instance_id == fk["product_instance_id"],
            QRIdentifier.assembly_id == fk["assembly_id"],
        )
    )
    if existing is not None:
        return _to_dto(
            db, existing, include_public_token=("identifiers.publish" in ctx.permissions)
        )

    human_code = allocate_code(db, org_id=org_id, entity_key="identifier")
    encoded_payload, pub_token, warnings = _build_payload(
        settings=_app_settings(request),
        human_code=human_code,
        payload_mode=payload.payload_mode,
        legacy_payload=payload.legacy_payload,
        target_code=t_code,
    )
    qr = QRIdentifier(
        org_id=org_id,
        human_code=human_code,
        code_format=payload.code_format,
        payload_mode=payload.payload_mode,
        payload=encoded_payload,
        legacy_payload=payload.legacy_payload or f"TRACEROOT://MATERIAL/{t_code}",
        public_token=pub_token,
        target_type=payload.target_type,
        status="ACTIVE",
        label_revision=1,
        created_by_user_id=ctx.user.id,
        is_published=False,
        **fk,
    )
    db.add(qr)
    db.flush()
    record_audit_event(
        db,
        action="IDENTIFIER_CREATED",
        entity_type="qr_identifier",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=qr.id,
        request_id=_req_id(request),
        after_state={
            "human_code": human_code,
            "target_type": payload.target_type,
            "target_code": t_code,
            "code_format": payload.code_format,
            "payload_mode": payload.payload_mode,
        },
    )
    db.commit()
    return _to_dto(
        db, qr, warnings, include_public_token=("identifiers.publish" in ctx.permissions)
    )


@router.get("/identifiers", response_model=PageResponse[IdentifierDTO])
def list_identifiers(
    target_type: str = Query(default=""),
    target_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    code_format: str = Query(default=""),
    status: str = Query(default=""),
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("identifiers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[IdentifierDTO]:
    assert ctx.organization is not None
    q = select(QRIdentifier).where(QRIdentifier.org_id == ctx.organization.id)
    if target_type.strip():
        q = q.where(QRIdentifier.target_type == target_type.strip().upper())
    if target_id is not None:
        q = q.where(
            or_(
                QRIdentifier.material_item_id == target_id,
                QRIdentifier.batch_id == target_id,
                QRIdentifier.product_id == target_id,
                QRIdentifier.product_instance_id == target_id,
                QRIdentifier.assembly_id == target_id,
            )
        )
    if code_format.strip():
        q = q.where(QRIdentifier.code_format == code_format.strip().upper())
    if status.strip():
        q = q.where(QRIdentifier.status == status.strip().upper())
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                QRIdentifier.human_code.ilike(pat),
                QRIdentifier.payload.ilike(pat),
                QRIdentifier.legacy_payload.ilike(pat),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(QRIdentifier.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[
            _to_dto(db, r, include_public_token=("identifiers.publish" in ctx.permissions))
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/identifiers/{identifier_id}", response_model=IdentifierDTO)
def get_identifier(
    identifier_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("identifiers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IdentifierDTO:
    assert ctx.organization is not None
    qr = db.scalar(
        select(QRIdentifier).where(
            QRIdentifier.org_id == ctx.organization.id, QRIdentifier.id == identifier_id
        )
    )
    if qr is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")
    return _to_dto(db, qr, include_public_token=("identifiers.publish" in ctx.permissions))


@router.post("/identifiers/{identifier_id}/revoke", response_model=IdentifierDTO)
def revoke_identifier(
    identifier_id: uuid.UUID,
    payload: RevokeIdentifierRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("identifiers.revoke")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IdentifierDTO:
    assert ctx.organization is not None
    qr = db.scalar(
        select(QRIdentifier)
        .where(QRIdentifier.org_id == ctx.organization.id, QRIdentifier.id == identifier_id)
        .with_for_update()
    )
    if qr is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")
    if qr.status == "REVOKED":
        raise AuthError(409, "ALREADY_REVOKED", "Identifier is already revoked.")
    qr.status = "REVOKED"
    qr.is_published = False
    qr.revoked_at = utc_now()
    qr.revocation_reason = payload.reason.strip()
    record_audit_event(
        db,
        action="IDENTIFIER_REVOKED",
        entity_type="qr_identifier",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=qr.id,
        request_id=_req_id(request),
        after_state={"human_code": qr.human_code, "reason": qr.revocation_reason},
    )
    db.commit()
    return _to_dto(db, qr, include_public_token=("identifiers.publish" in ctx.permissions))


@router.post("/identifiers/{identifier_id}/replace", response_model=IdentifierDTO, status_code=201)
def replace_identifier(
    identifier_id: uuid.UUID,
    payload: ReplaceIdentifierRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("identifiers.replace")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IdentifierDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    old = db.scalar(
        select(QRIdentifier)
        .where(QRIdentifier.org_id == org_id, QRIdentifier.id == identifier_id)
        .with_for_update()
    )
    if old is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")
    if old.replaced_by_id is not None:
        raise AuthError(409, "ALREADY_REPLACED", "Identifier has already been replaced.")

    tid = _target_id_of(old)
    t_code = _target_code(db, org_id, old.target_type, tid)
    fmt = payload.code_format or old.code_format
    mode = payload.payload_mode or old.payload_mode
    human_code = allocate_code(db, org_id=org_id, entity_key="identifier")
    encoded_payload, pub_token, warnings = _build_payload(
        settings=_app_settings(request),
        human_code=human_code,
        payload_mode=mode,
        legacy_payload=None,
        target_code=t_code,
    )
    new_qr = QRIdentifier(
        org_id=org_id,
        human_code=human_code,
        code_format=fmt,
        payload_mode=mode,
        payload=encoded_payload,
        legacy_payload=old.legacy_payload,
        public_token=pub_token,
        target_type=old.target_type,
        status="ACTIVE",
        label_revision=old.label_revision + 1,
        created_by_user_id=ctx.user.id,
        is_published=False,
        **_fk_kwargs(old.target_type, tid),
    )
    db.add(new_qr)
    db.flush()
    old.status = "REPLACED"
    old.is_published = False
    old.replaced_by_id = new_qr.id
    old.revocation_reason = payload.reason.strip()
    old.revoked_at = utc_now()
    record_audit_event(
        db,
        action="IDENTIFIER_REPLACED",
        entity_type="qr_identifier",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=old.id,
        request_id=_req_id(request),
        after_state={
            "old_code": old.human_code,
            "new_code": new_qr.human_code,
            "reason": payload.reason.strip(),
        },
    )
    db.commit()
    return _to_dto(
        db, new_qr, warnings, include_public_token=("identifiers.publish" in ctx.permissions)
    )


@router.post("/identifiers/{identifier_id}/publish", response_model=IdentifierDTO)
def publish_identifier(
    identifier_id: uuid.UUID,
    payload: PublishIdentifierRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("identifiers.publish")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> IdentifierDTO:
    assert ctx.organization is not None
    qr = db.scalar(
        select(QRIdentifier)
        .where(QRIdentifier.org_id == ctx.organization.id, QRIdentifier.id == identifier_id)
        .with_for_update()
    )
    if qr is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")
    if payload.is_published and qr.status != "ACTIVE":
        raise AuthError(409, "IDENTIFIER_INACTIVE", "Only ACTIVE identifiers can be published.")
    qr.is_published = payload.is_published
    qr.public_display_name = (
        payload.public_display_name.strip() if payload.public_display_name else None
    )
    qr.public_notes = payload.public_notes.strip() if payload.public_notes else None
    if payload.is_published:
        qr.published_at = utc_now()
        qr.published_by_user_id = ctx.user.id
        if not qr.public_token:
            qr.public_token = secrets.token_urlsafe(18)
    record_audit_event(
        db,
        action="IDENTIFIER_PUBLISHED" if payload.is_published else "IDENTIFIER_UNPUBLISHED",
        entity_type="qr_identifier",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=qr.id,
        request_id=_req_id(request),
        after_state={"human_code": qr.human_code, "is_published": qr.is_published},
    )
    db.commit()
    warnings: list[str] = []
    if payload.is_published and not _app_settings(request).public_verify_enabled:
        warnings.append(
            "Identifier marked published, but server PUBLIC_VERIFY_ENABLED is currently false."
        )
    return _to_dto(
        db, qr, warnings, include_public_token=("identifiers.publish" in ctx.permissions)
    )


# ---------------------------------------------------------------------------
# 2. Vector SVG, PNG, Engraving Artwork & Printable PDF / Bulk ZIP Exports
# ---------------------------------------------------------------------------


@router.get("/identifiers/{identifier_id}/svg")
def get_identifier_svg(
    identifier_id: uuid.UUID,
    size_mm: float = Query(default=25.0, gt=5, le=200),
    error_level: Literal["L", "M", "Q", "H"] = Query(default="M"),
    inverse: bool = Query(default=False),
    symbol_only: bool = Query(default=False),
    engraving: bool = Query(default=False),
    ctx: AuthContext = Depends(require_permission("identifiers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    needed = "engraving.export" if engraving else "labels.export"
    if needed not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", f"Permission {needed} is required.")
    qr = db.scalar(
        select(QRIdentifier).where(
            QRIdentifier.org_id == ctx.organization.id, QRIdentifier.id == identifier_id
        )
    )
    if qr is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")

    t_code = _target_code(db, ctx.organization.id, qr.target_type, _target_id_of(qr))
    rendered = render_symbol_svg(
        payload=qr.payload,
        code_format=qr.code_format,  # type: ignore[arg-type]
        size_mm=size_mm,
        error_level=error_level,
        inverse=inverse,
        readable_text=None if symbol_only else t_code,
    )
    db.add(
        IdentifierExportEvent(
            org_id=ctx.organization.id,
            qr_identifier_id=qr.id,
            export_type="ENGRAVING_ARTWORK" if engraving else "SYMBOL_EXPORT",
            export_format="SVG",
            artwork_status="DIGITALLY_DECODED" if rendered.digitally_decoded_ok else "GENERATED",
            checksum_sha256=rendered.checksum_sha256,
            label_revision=qr.label_revision,
            copy_count=1,
            actor_user_id=ctx.user.id,
            metadata_json={
                "size_mm": rendered.physical_size_mm,
                "module_count": rendered.module_count,
                "module_size_mm": rendered.module_size_mm,
                "inverse": inverse,
                "symbol_only": symbol_only,
            },
        )
    )
    db.commit()
    return Response(
        content=rendered.content,
        media_type=rendered.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{qr.human_code or t_code}.svg"',
            "X-Content-Type-Options": "nosniff",
            "X-Artwork-Checksum": rendered.checksum_sha256,
            "X-Artwork-Status": (
                "DIGITALLY_DECODED" if rendered.digitally_decoded_ok else "GENERATED"
            ),
            "X-Module-Size-MM": str(rendered.module_size_mm),
            "X-Module-Count": str(rendered.module_count),
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/identifiers/{identifier_id}/png")
def get_identifier_png(
    identifier_id: uuid.UUID,
    size_mm: float = Query(default=25.0, gt=5, le=200),
    dpi: int = Query(default=300, ge=150, le=1200),
    error_level: Literal["L", "M", "Q", "H"] = Query(default="M"),
    inverse: bool = Query(default=False),
    symbol_only: bool = Query(default=False),
    ctx: AuthContext = Depends(require_permission("labels.export")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    qr = db.scalar(
        select(QRIdentifier).where(
            QRIdentifier.org_id == ctx.organization.id, QRIdentifier.id == identifier_id
        )
    )
    if qr is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")
    t_code = _target_code(db, ctx.organization.id, qr.target_type, _target_id_of(qr))
    rendered = render_symbol_png(
        payload=qr.payload,
        code_format=qr.code_format,  # type: ignore[arg-type]
        size_mm=size_mm,
        dpi=dpi,
        error_level=error_level,
        inverse=inverse,
        readable_text=None if symbol_only else t_code,
    )
    return Response(
        content=rendered.content,
        media_type="image/png",
        headers={
            "Content-Disposition": f'attachment; filename="{qr.human_code or t_code}.png"',
            "X-Content-Type-Options": "nosniff",
            "X-Artwork-Checksum": rendered.checksum_sha256,
            "X-Artwork-Status": (
                "DIGITALLY_DECODED" if rendered.digitally_decoded_ok else "GENERATED"
            ),
            "Cache-Control": "private, no-store",
        },
    )


def _derive_template_layout_mode(t: LabelTemplate) -> LayoutMode:
    if not (t.fields or []):
        return "CODE_ONLY"
    if (t.alignment or "").upper() == "CENTER" and (t.orientation or "").upper() == "PORTRAIT":
        return "VERTICAL"
    if (t.alignment or "").upper() == "LEFT" and (t.orientation or "").upper() == "LANDSCAPE":
        return "AUTO"
    return "VERTICAL" if (t.orientation or "").upper() == "PORTRAIT" else "HORIZONTAL"


def _template_to_dto(t: LabelTemplate) -> LabelTemplateDTO:
    return LabelTemplateDTO(
        id=t.id,
        code=t.code,
        name=t.name,
        template_category=t.template_category,
        code_format=t.code_format,
        width_mm=float(t.width_mm),
        height_mm=float(t.height_mm),
        symbol_size_mm=float(t.symbol_size_mm),
        margin_mm=float(t.margin_mm),
        font_size_pt=float(t.font_size_pt),
        alignment=t.alignment,
        orientation=t.orientation,
        show_border=t.show_border,
        fields=list(t.fields or []),
        is_active=t.is_active,
        created_at=t.created_at.isoformat(),
    )


def _sample_label_values(
    org: Organization, overrides: dict[str, str] | None = None
) -> dict[str, str | None]:
    vals: dict[str, str | None] = {
        "code": "MAT-000001",
        "factory_name": org.name,
        "grade": "SS 304",
        "batch": "BAT-000001",
        "heat": "HT-001",
        "dimensions": "2500×1250×3 mm",
    }
    if overrides:
        for k, v in overrides.items():
            if v is not None:
                vals[k] = v
    return vals


def _mode_to_orientation_alignment(
    mode: LabelLayoutModeLiteral,
    width_mm: float,
    height_mm: float,
    fallback_orientation: str = "LANDSCAPE",
    fallback_alignment: str = "LEFT",
) -> tuple[str, str]:
    if mode == "CODE_ONLY":
        return ("PORTRAIT" if height_mm > width_mm else "LANDSCAPE", "CENTER")
    if mode == "VERTICAL":
        return ("PORTRAIT", "CENTER")
    if mode == "HORIZONTAL":
        return ("LANDSCAPE", "LEFT")
    return (fallback_orientation, fallback_alignment)


@router.get("/identifiers/{identifier_id}/label.pdf")
def get_single_label_pdf(
    identifier_id: uuid.UUID,
    template_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    width_mm: float | None = Query(default=None, gt=10, le=300),
    height_mm: float | None = Query(default=None, gt=10, le=300),
    symbol_size_mm: float | None = Query(default=None, gt=5, le=200),
    margin_mm: float | None = Query(default=None, ge=0, le=50),
    font_size_pt: float | None = Query(default=None, ge=4, le=36),
    layout_mode: LabelLayoutModeLiteral | None = Query(default=None),  # noqa: B008
    fields: str | None = Query(default=None),
    show_border: bool | None = Query(default=None),
    dpi: Literal[203, 300, 600] = Query(default=300),
    ctx: AuthContext = Depends(require_permission("labels.print")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    qr = db.scalar(
        select(QRIdentifier).where(
            QRIdentifier.org_id == ctx.organization.id, QRIdentifier.id == identifier_id
        )
    )
    if qr is None:
        raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")

    tpl: LabelTemplate | None = None
    if template_id is not None:
        tpl = db.scalar(
            select(LabelTemplate).where(
                LabelTemplate.org_id == ctx.organization.id, LabelTemplate.id == template_id
            )
        )
        if tpl is None:
            raise AuthError(404, "TEMPLATE_NOT_FOUND", "Label template not found.")

    eff_w = width_mm if width_mm is not None else (float(tpl.width_mm) if tpl else 75.0)
    eff_h = height_mm if height_mm is not None else (float(tpl.height_mm) if tpl else 50.0)
    eff_sym = (
        symbol_size_mm
        if symbol_size_mm is not None
        else (float(tpl.symbol_size_mm) if tpl else 26.0)
    )
    eff_margin = margin_mm if margin_mm is not None else (float(tpl.margin_mm) if tpl else 2.5)
    eff_font = (
        font_size_pt if font_size_pt is not None else (float(tpl.font_size_pt) if tpl else 8.0)
    )
    eff_border = show_border if show_border is not None else (tpl.show_border if tpl else True)
    eff_fields = (
        [f.strip() for f in fields.split(",") if f.strip()]
        if fields is not None
        else (
            list(tpl.fields or [])
            if tpl
            else ["code", "factory_name", "grade", "batch", "heat", "dimensions"]
        )
    )
    eff_mode: LayoutMode = (
        layout_mode
        if layout_mode is not None
        else (_derive_template_layout_mode(tpl) if tpl else "AUTO")
    )

    meta = _label_meta(db, qr, ctx.organization)
    pdf = render_printable_label_pdf(
        labels=[meta],
        code_format=qr.code_format,  # type: ignore[arg-type]
        width_mm=eff_w,
        height_mm=eff_h,
        symbol_size_mm=eff_sym,
        margin_mm=eff_margin,
        font_size_pt=eff_font,
        layout_mode=eff_mode,
        fields=eff_fields,
        dpi=dpi,
        cols=1,
        rows=1,
        show_border=eff_border,
    )
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="label-{qr.human_code or qr.id}.pdf"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/identifiers/bulk-export")
def bulk_export_labels(
    payload: BulkExportRequest,
    ctx: AuthContext = Depends(require_permission("labels.export")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    org = ctx.organization
    org_id = org.id
    if len(payload.identifier_ids) > 250 or len(payload.material_item_ids) > 250:
        raise AuthError(
            422,
            "EXPORT_LIMIT_EXCEEDED",
            "Bulk label export supports at most 250 identifiers or items per request.",
        )
    qrs: list[QRIdentifier] = []

    if payload.identifier_ids:
        qrs.extend(
            db.scalars(
                select(QRIdentifier).where(
                    QRIdentifier.org_id == org_id, QRIdentifier.id.in_(payload.identifier_ids)
                )
            ).all()
        )
    target_item_ids = list(payload.material_item_ids)
    if payload.batch_id is not None:
        target_item_ids.extend(
            db.scalars(
                select(MaterialItem.id).where(
                    MaterialItem.org_id == org_id, MaterialItem.batch_id == payload.batch_id
                )
            ).all()
        )
    if target_item_ids:
        # Reuse existing active identifiers — NEVER fabricate duplicate serialized IDs!
        for iid in dict.fromkeys(target_item_ids):
            existing = db.scalar(
                select(QRIdentifier).where(
                    QRIdentifier.org_id == org_id,
                    QRIdentifier.target_type == "MATERIAL_ITEM",
                    QRIdentifier.material_item_id == iid,
                    QRIdentifier.status == "ACTIVE",
                )
            )
            if existing is not None:
                qrs.append(existing)
            elif "identifiers.create" in ctx.permissions:
                t_code = _target_code(db, org_id, "MATERIAL_ITEM", iid)
                if not t_code:
                    continue
                hc = allocate_code(db, org_id=org_id, entity_key="identifier")
                new_qr = QRIdentifier(
                    org_id=org_id,
                    human_code=hc,
                    code_format=payload.code_format,
                    payload_mode="INTERNAL",
                    payload=hc,
                    legacy_payload=f"TRACEROOT://MATERIAL/{t_code}",
                    public_token=secrets.token_urlsafe(18),
                    target_type="MATERIAL_ITEM",
                    material_item_id=iid,
                    status="ACTIVE",
                    label_revision=1,
                    created_by_user_id=ctx.user.id,
                )
                db.add(new_qr)
                db.flush()
                qrs.append(new_qr)

    if not qrs:
        raise AuthError(404, "NO_IDENTIFIERS", "No matching identifiers found to export.")
    if len(qrs) * payload.copy_count > 250:
        raise AuthError(
            422,
            "EXPORT_LIMIT_EXCEEDED",
            f"Bulk label export is capped at 250 rendered labels per request "
            f"(requested {len(qrs) * payload.copy_count}). Narrow the batch or reduce copies.",
        )

    labels_meta: list[dict[str, str | None]] = []
    for qr in qrs:
        m = _label_meta(db, qr, org)
        for _ in range(payload.copy_count):
            labels_meta.append(m)

    dup_warning = (
        "Duplicate copies requested for serialized identities." if payload.copy_count > 1 else ""
    )
    if payload.export_format == "pdf":
        tpl: LabelTemplate | None = None
        if payload.template_id is not None:
            tpl = db.scalar(
                select(LabelTemplate).where(
                    LabelTemplate.org_id == org_id, LabelTemplate.id == payload.template_id
                )
            )
            if tpl is None:
                raise AuthError(404, "TEMPLATE_NOT_FOUND", "Label template not found.")
        eff_fields = (
            payload.fields
            if payload.fields is not None
            else (list(tpl.fields or []) if tpl else None)
        )
        eff_mode: LayoutMode = (
            payload.layout_mode
            if payload.layout_mode != "AUTO" or tpl is None
            else _derive_template_layout_mode(tpl)
        )
        data = render_printable_label_pdf(
            labels=labels_meta,
            code_format=payload.code_format,
            width_mm=float(tpl.width_mm) if tpl else payload.width_mm,
            height_mm=float(tpl.height_mm) if tpl else payload.height_mm,
            symbol_size_mm=float(tpl.symbol_size_mm) if tpl else payload.symbol_size_mm,
            margin_mm=float(tpl.margin_mm) if tpl else payload.margin_mm,
            font_size_pt=float(tpl.font_size_pt) if tpl else payload.font_size_pt,
            layout_mode=eff_mode,
            fields=eff_fields,
            dpi=payload.dpi,
            cols=payload.cols,
            rows=payload.rows,
            start_position=payload.start_position,
            show_border=tpl.show_border if tpl else payload.show_border,
        )
        media = "application/pdf"
        fname = "traceroot-labels.pdf"
    else:
        entries: list[tuple[str, bytes]] = []
        for qr in qrs:
            t_code = _target_code(db, org_id, qr.target_type, _target_id_of(qr))
            if payload.export_format == "zip_svg":
                r = render_symbol_svg(
                    payload=qr.payload,
                    code_format=qr.code_format,  # type: ignore[arg-type]
                    size_mm=payload.symbol_size_mm,
                    readable_text=t_code,
                )
                entries.append((f"{qr.human_code or t_code}.svg", r.content))
            else:
                r = render_symbol_png(
                    payload=qr.payload,
                    code_format=qr.code_format,  # type: ignore[arg-type]
                    size_mm=payload.symbol_size_mm,
                    readable_text=t_code,
                )
                entries.append((f"{qr.human_code or t_code}.png", r.content))
        data = build_bulk_zip(entries)
        media = "application/zip"
        fname = f"traceroot-labels-{payload.export_format}.zip"

    db.add(
        IdentifierExportEvent(
            org_id=org_id,
            qr_identifier_id=qrs[0].id if len(qrs) == 1 else None,
            export_type="BULK_EXPORT",
            export_format=payload.export_format.upper(),
            artwork_status="GENERATED",
            checksum_sha256=hashlib.sha256(data).hexdigest(),
            copy_count=payload.copy_count,
            actor_user_id=ctx.user.id,
            metadata_json={"count": len(qrs), "duplicate_warning": bool(dup_warning)},
        )
    )
    db.commit()
    headers = {
        "Content-Disposition": f'attachment; filename="{fname}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    if dup_warning:
        headers["X-Duplicate-Warning"] = dup_warning
    return Response(content=data, media_type=media, headers=headers)


# ---------------------------------------------------------------------------
# 3. Saved Label Templates
# ---------------------------------------------------------------------------


@router.post("/label-templates/preview", response_model=LabelPreviewResponse)
def preview_label_layout(
    payload: LabelPreviewRequest,
    ctx: AuthContext = Depends(require_permission("identifiers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LabelPreviewResponse:
    assert ctx.organization is not None
    is_sample = True
    code_fmt: Literal["QR", "DATA_MATRIX"] = payload.code_format
    raw_payload = "SAMPLE-MAT-000001"
    values = _sample_label_values(ctx.organization, payload.sample_values)

    if payload.identifier_id is not None:
        qr = db.scalar(
            select(QRIdentifier).where(
                QRIdentifier.org_id == ctx.organization.id,
                QRIdentifier.id == payload.identifier_id,
            )
        )
        if qr is None:
            raise AuthError(404, "IDENTIFIER_NOT_FOUND", "Identifier not found.")
        is_sample = False
        raw_payload = qr.payload
        code_fmt = "DATA_MATRIX" if qr.code_format == "DATA_MATRIX" else "QR"
        values = _label_meta(db, qr, ctx.organization)

    svg, _, mod_w, mod_h, qz = build_symbol_svg_fragment(
        payload=raw_payload,
        code_format=code_fmt,
    )
    layout = compute_label_layout(
        payload=raw_payload,
        code_format=code_fmt,
        width_mm=payload.width_mm,
        height_mm=payload.height_mm,
        symbol_size_mm=payload.symbol_size_mm,
        margin_mm=payload.margin_mm,
        font_size_pt=payload.font_size_pt,
        fields=payload.fields,
        values=values,
        layout_mode=payload.layout_mode,
        dpi=payload.dpi,
        matrix_meta=(mod_w, mod_h, qz),
    )
    return LabelPreviewResponse(
        is_valid=layout.is_valid,
        is_sample=is_sample,
        payload_preview=raw_payload,
        code_format=code_fmt,
        resolved_layout=layout.resolved_layout,
        width_mm=layout.width_mm,
        height_mm=layout.height_mm,
        margin_mm=layout.margin_mm,
        symbol_x_mm=layout.symbol_x_mm,
        symbol_y_mm=layout.symbol_y_mm,
        symbol_size_mm=layout.symbol_size_mm,
        symbol_svg=svg,
        module_count=layout.module_count,
        quiet_zone_modules=layout.quiet_zone_modules,
        total_modules=layout.total_modules,
        module_size_mm=layout.module_size_mm,
        dots_per_module=layout.dots_per_module,
        dpi=layout.dpi,
        effective_font_pt=layout.effective_font_pt,
        lines=[
            LabelPreviewLineDTO(
                field_key=ln.field_key,
                text=ln.text,
                x_mm=ln.x_mm,
                y_top_mm=ln.y_top_mm,
                baseline_mm=ln.baseline_mm,
                font_size_pt=ln.font_size_pt,
                bold=ln.bold,
                align=ln.align,
            )
            for ln in layout.lines
        ],
        errors=layout.errors,
        warnings=layout.warnings,
        recommendations=layout.recommendations,
    )


@router.get("/label-templates", response_model=list[LabelTemplateDTO])
def list_label_templates(
    ctx: AuthContext = Depends(require_permission("identifiers.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[LabelTemplateDTO]:
    assert ctx.organization is not None
    rows = list(
        db.scalars(
            select(LabelTemplate)
            .where(LabelTemplate.org_id == ctx.organization.id)
            .order_by(LabelTemplate.name.asc())
        ).all()
    )
    return [_template_to_dto(t) for t in rows]


@router.post("/label-templates", response_model=LabelTemplateDTO, status_code=201)
def create_label_template(
    payload: LabelTemplateCreateRequest,
    ctx: AuthContext = Depends(require_permission("labels.design")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LabelTemplateDTO:
    assert ctx.organization is not None
    sample_vals = _sample_label_values(ctx.organization)
    check = compute_label_layout(
        payload="SAMPLE-MAT-000001",
        code_format=payload.code_format,
        width_mm=payload.width_mm,
        height_mm=payload.height_mm,
        symbol_size_mm=payload.symbol_size_mm,
        margin_mm=payload.margin_mm,
        font_size_pt=payload.font_size_pt,
        fields=payload.fields,
        values=sample_vals,
        layout_mode=payload.layout_mode,
    )
    if not check.is_valid:
        raise AuthError(422, "INVALID_LABEL_LAYOUT", " ".join(check.errors))

    ori, align = _mode_to_orientation_alignment(
        payload.layout_mode,
        payload.width_mm,
        payload.height_mm,
        fallback_orientation=payload.orientation,
        fallback_alignment=payload.alignment,
    )
    code = allocate_code(db, org_id=ctx.organization.id, entity_key="label_template")
    t = LabelTemplate(
        org_id=ctx.organization.id,
        code=code,
        name=payload.name.strip(),
        template_category=payload.template_category.strip().upper(),
        code_format=payload.code_format,
        width_mm=payload.width_mm,
        height_mm=payload.height_mm,
        symbol_size_mm=payload.symbol_size_mm,
        margin_mm=payload.margin_mm,
        font_size_pt=payload.font_size_pt,
        alignment=align,
        orientation=ori,
        show_border=payload.show_border,
        fields=payload.fields,
        is_active=True,
    )
    db.add(t)
    db.commit()
    return _template_to_dto(t)


@router.put("/label-templates/{template_id}", response_model=LabelTemplateDTO)
def update_label_template(
    template_id: uuid.UUID,
    payload: LabelTemplateUpdateRequest,
    ctx: AuthContext = Depends(require_permission("labels.design")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LabelTemplateDTO:
    assert ctx.organization is not None
    t = db.scalar(
        select(LabelTemplate).where(
            LabelTemplate.org_id == ctx.organization.id, LabelTemplate.id == template_id
        )
    )
    if t is None:
        raise AuthError(404, "TEMPLATE_NOT_FOUND", "Label template not found.")

    eff_w = payload.width_mm if payload.width_mm is not None else float(t.width_mm)
    eff_h = payload.height_mm if payload.height_mm is not None else float(t.height_mm)
    eff_sym = (
        payload.symbol_size_mm if payload.symbol_size_mm is not None else float(t.symbol_size_mm)
    )
    eff_margin = payload.margin_mm if payload.margin_mm is not None else float(t.margin_mm)
    eff_font = payload.font_size_pt if payload.font_size_pt is not None else float(t.font_size_pt)
    eff_fmt: Literal["QR", "DATA_MATRIX"] = (
        payload.code_format if payload.code_format is not None else t.code_format  # type: ignore[assignment]
    )
    eff_fields = payload.fields if payload.fields is not None else list(t.fields or [])
    eff_mode: LayoutMode = (
        payload.layout_mode
        if payload.layout_mode is not None
        else _derive_template_layout_mode(t)
    )

    sample_vals = _sample_label_values(ctx.organization)
    check = compute_label_layout(
        payload="SAMPLE-MAT-000001",
        code_format=eff_fmt,
        width_mm=eff_w,
        height_mm=eff_h,
        symbol_size_mm=eff_sym,
        margin_mm=eff_margin,
        font_size_pt=eff_font,
        fields=eff_fields,
        values=sample_vals,
        layout_mode=eff_mode,
    )
    if not check.is_valid:
        raise AuthError(422, "INVALID_LABEL_LAYOUT", " ".join(check.errors))

    if payload.name is not None:
        t.name = payload.name.strip()
    if payload.template_category is not None:
        t.template_category = payload.template_category.strip().upper()
    t.code_format = eff_fmt
    t.width_mm = eff_w
    t.height_mm = eff_h
    t.symbol_size_mm = eff_sym
    t.margin_mm = eff_margin
    t.font_size_pt = eff_font
    t.fields = eff_fields
    if payload.show_border is not None:
        t.show_border = payload.show_border
    if payload.layout_mode is not None:
        ori, align = _mode_to_orientation_alignment(
            payload.layout_mode, eff_w, eff_h, t.orientation, t.alignment
        )
        t.orientation = ori
        t.alignment = align
    elif payload.orientation is not None:
        t.orientation = payload.orientation
    if payload.alignment is not None and payload.layout_mode is None:
        t.alignment = payload.alignment

    db.commit()
    db.refresh(t)
    return _template_to_dto(t)


@router.post(
    "/label-templates/{template_id}/duplicate",
    response_model=LabelTemplateDTO,
    status_code=201,
)
def duplicate_label_template(
    template_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("labels.design")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> LabelTemplateDTO:
    assert ctx.organization is not None
    orig = db.scalar(
        select(LabelTemplate).where(
            LabelTemplate.org_id == ctx.organization.id, LabelTemplate.id == template_id
        )
    )
    if orig is None:
        raise AuthError(404, "TEMPLATE_NOT_FOUND", "Label template not found.")
    code = allocate_code(db, org_id=ctx.organization.id, entity_key="label_template")
    copy_name = f"{orig.name[:148]} (Copy)"
    dup = LabelTemplate(
        org_id=ctx.organization.id,
        code=code,
        name=copy_name,
        template_category=orig.template_category,
        code_format=orig.code_format,
        width_mm=orig.width_mm,
        height_mm=orig.height_mm,
        symbol_size_mm=orig.symbol_size_mm,
        margin_mm=orig.margin_mm,
        font_size_pt=orig.font_size_pt,
        alignment=orig.alignment,
        orientation=orig.orientation,
        show_border=orig.show_border,
        fields=list(orig.fields or []),
        is_active=True,
    )
    db.add(dup)
    db.commit()
    return _template_to_dto(dup)


# ---------------------------------------------------------------------------
# 4. Authenticated Scanning, Local Image Decoding & Anomaly Monitoring
# ---------------------------------------------------------------------------


def _resolve_raw_value(
    db: Session, org_id: uuid.UUID, raw: str, settings: Settings
) -> QRIdentifier | None:
    s = raw.strip()
    if not s:
        return None
    # Reject arbitrary untrusted external URLs unless they match configured origins
    if s.lower().startswith(("http://", "https://")):
        parsed = urlparse(s)
        allowed_origins = {
            o.strip().rstrip("/").lower()
            for o in (
                [settings.public_verify_base_url] + settings.trusted_legacy_url_origins.split(",")
            )
            if o.strip()
        }
        origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        if not allowed_origins or origin not in allowed_origins:
            return None
        if "/verify/" in parsed.path:
            token = parsed.path.split("/verify/", 1)[1].strip("/")
            return db.scalar(
                select(QRIdentifier).where(
                    QRIdentifier.org_id == org_id, QRIdentifier.public_token == token
                )
            )
    # Exact match against payload, human_code, or legacy_payload
    qr = db.scalar(
        select(QRIdentifier).where(
            QRIdentifier.org_id == org_id,
            or_(
                QRIdentifier.payload == s,
                QRIdentifier.human_code == s,
                QRIdentifier.legacy_payload == s,
                QRIdentifier.public_token == s,
            ),
        )
    )
    if qr is not None:
        return qr
    # Fallback: legacy TRACEROOT://MATERIAL/<CODE> or direct material code inside active org
    if s.upper().startswith("TRACEROOT://MATERIAL/"):
        m_code = s.split("/", 3)[-1].strip()
        it = db.scalar(
            select(MaterialItem.id).where(
                MaterialItem.org_id == org_id,
                or_(MaterialItem.code == m_code, MaterialItem.legacy_code == m_code),
            )
        )
        if it is not None:
            return db.scalar(
                select(QRIdentifier).where(
                    QRIdentifier.org_id == org_id,
                    QRIdentifier.material_item_id == it,
                )
            )
    return None


@router.post("/scans/resolve", response_model=ScanResolveResponse)
def resolve_scan(
    payload: ScanResolveRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("scans.perform")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScanResolveResponse:
    """Resolve an untrusted scanned payload strictly within the active org (no auto-mutation)."""
    assert ctx.organization is not None
    org_id = ctx.organization.id
    settings = _app_settings(request)
    raw = payload.raw_value.strip()
    raw_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    now = utc_now()
    window_start = now - timedelta(minutes=settings.scan_anomaly_window_minutes)

    qr = _resolve_raw_value(db, org_id, raw, settings)
    warnings: list[str] = []
    anomaly = False

    if qr is None:
        recent_unknown = int(
            db.scalar(
                select(func.count(QRScanEvent.id)).where(
                    QRScanEvent.org_id == org_id,
                    QRScanEvent.scan_result == "UNKNOWN",
                    QRScanEvent.scanned_at >= window_start,
                )
            )
            or 0
        )
        if recent_unknown + 1 >= settings.scan_anomaly_threshold:
            anomaly = True
            warnings.append("Repeated unknown identifier scans detected — review required.")
        ev = QRScanEvent(
            org_id=org_id,
            qr_identifier_id=None,
            scanned_by_user_id=ctx.user.id,
            scan_source=payload.scan_source,
            scan_result="UNKNOWN",
            raw_identifier_hash=raw_hash,
            is_anomaly_flagged=anomaly,
            is_public_scan=False,
        )
        db.add(ev)
        db.commit()
        return ScanResolveResponse(
            scan_event_id=ev.id,
            scan_result="UNKNOWN",
            is_anomaly_flagged=anomaly,
            warnings=warnings,
            message="Identifier not recognized within your factory.",
        )

    scan_res: Literal["VALID", "REVOKED", "REPLACED", "UNKNOWN", "UNPUBLISHED"] = "VALID"
    if qr.status == "REVOKED":
        scan_res = "REVOKED"
        anomaly = True
        warnings.append("Attempted scan of a REVOKED identifier — review required.")
    elif qr.status == "REPLACED":
        scan_res = "REPLACED"
        anomaly = True
        warnings.append("This identifier has been REPLACED. Inspect the replacement label.")
    else:
        recent_cnt = int(
            db.scalar(
                select(func.count(QRScanEvent.id)).where(
                    QRScanEvent.org_id == org_id,
                    QRScanEvent.qr_identifier_id == qr.id,
                    QRScanEvent.scanned_at >= window_start,
                )
            )
            or 0
        )
        if recent_cnt + 1 >= settings.scan_anomaly_threshold:
            anomaly = True
            warnings.append(
                f"High scan frequency ({recent_cnt + 1} scans in "
                f"{settings.scan_anomaly_window_minutes} min) — review required."
            )

    ev = QRScanEvent(
        org_id=org_id,
        qr_identifier_id=qr.id,
        scanned_by_user_id=ctx.user.id,
        scan_source=payload.scan_source,
        scan_result=scan_res,
        raw_identifier_hash=raw_hash,
        is_anomaly_flagged=anomaly,
        is_public_scan=False,
    )
    db.add(ev)
    db.commit()

    # Build authorized target summary (never exposes restricted financials without permission)
    tid = _target_id_of(qr)
    resolved_target: dict[str, Any] = {"target_type": qr.target_type, "target_id": str(tid)}
    if qr.target_type == "MATERIAL_ITEM":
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
            .where(MaterialItem.org_id == org_id, MaterialItem.id == tid)
        ).first()
        if row:
            it, b, g_name, wh_name, loc_code = row
            eff_q, block_r = get_effective_quality(it, b)
            resolved_target.update(
                {
                    "code": it.code,
                    "batch_code": b.code,
                    "heat_number": b.heat_number,
                    "grade_name": g_name,
                    "shape_type": it.shape_type,
                    "available_qty": str(it.available_qty),
                    "unit": it.unit,
                    "weight_kg": str(it.measured_weight_kg or it.calculated_weight_kg)
                    if (it.measured_weight_kg or it.calculated_weight_kg)
                    else None,
                    "warehouse_name": wh_name,
                    "storage_location_code": loc_code,
                    "quality_disposition": eff_q,
                    "quality_block_reason": block_r,
                    "status": it.status,
                    "route_href": f"/inventory/items/{it.id}",
                }
            )
    elif qr.target_type == "MATERIAL_BATCH":
        b_row = db.get(MaterialBatch, tid)
        if b_row:
            resolved_target.update(
                {
                    "code": b_row.code,
                    "heat_number": b_row.heat_number,
                    "quality_disposition": b_row.quality_disposition,
                    "route_href": f"/inventory/batches/{b_row.id}",
                }
            )

    return ScanResolveResponse(
        scan_event_id=ev.id,
        scan_result=scan_res,
        is_anomaly_flagged=anomaly,
        warnings=warnings,
        identifier=_to_dto(
            db, qr, include_public_token=("identifiers.publish" in ctx.permissions)
        ),
        resolved_target=resolved_target,
        message=f"Identifier resolved ({scan_res}).",
    )


@router.post("/scans/decode-image")
async def decode_uploaded_barcode_image(
    file: UploadFile = File(...),  # noqa: B008
    ctx: AuthContext = Depends(require_permission("scans.perform")),  # noqa: B008
) -> dict[str, Any]:
    _ = ctx
    max_bytes = 10 * 1024 * 1024
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        size += len(chunk)
        if size > max_bytes:
            raise AuthError(413, "FILE_TOO_LARGE", "Image must be 10 MB or smaller.")
        chunks.append(chunk)
    raw = b"".join(chunks)
    decoded = await run_in_threadpool(decode_barcode_bytes, raw)
    return {
        "count": len(decoded),
        "results": [{"format": fmt, "text": txt} for fmt, txt in decoded],
    }


@router.get("/scans/history", response_model=PageResponse[ScanEventDTO])
def list_scan_history(
    scan_result: str = Query(default=""),
    anomalies_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("scans.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[ScanEventDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    q = select(QRScanEvent).where(QRScanEvent.org_id == org_id)
    if scan_result.strip():
        q = q.where(QRScanEvent.scan_result == scan_result.strip().upper())
    if anomalies_only:
        q = q.where(QRScanEvent.is_anomaly_flagged.is_(True))
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(QRScanEvent.scanned_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    scan_ids = [ev.id for ev in rows]
    review_map: dict[uuid.UUID, str] = {}
    if scan_ids:
        rev_logs = db.scalars(
            select(AuditLog)
            .where(
                AuditLog.org_id == org_id,
                AuditLog.action == "SCAN_ANOMALY_REVIEWED",
                AuditLog.entity_type == "qr_scan_event",
                AuditLog.entity_id.in_(scan_ids),
            )
            .order_by(AuditLog.created_at)
        ).all()
        for rl in rev_logs:
            if rl.entity_id is not None and rl.after_state:
                note = rl.after_state.get("review_notes")
                if isinstance(note, str):
                    review_map[rl.entity_id] = note
    items: list[ScanEventDTO] = []
    for ev in rows:
        qr = db.get(QRIdentifier, ev.qr_identifier_id) if ev.qr_identifier_id else None
        t_code = _target_code(db, org_id, qr.target_type, _target_id_of(qr)) if qr else None
        actor = (
            db.scalar(select(User.full_name).where(User.id == ev.scanned_by_user_id))
            if ev.scanned_by_user_id
            else None
        )
        note = review_map.get(ev.id, ev.review_notes)
        items.append(
            ScanEventDTO(
                id=ev.id,
                qr_identifier_id=ev.qr_identifier_id,
                identifier_code=qr.human_code if qr else None,
                target_display_code=t_code,
                scan_source=ev.scan_source,
                scan_result=ev.scan_result,
                is_public_scan=ev.is_public_scan,
                is_anomaly_flagged=ev.is_anomaly_flagged and ev.id not in review_map,
                review_notes=note,
                actor_name=actor,
                scanned_at=ev.scanned_at.isoformat(),
            )
        )
    return PageResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/scans/history/export")
def export_scan_history_csv(
    ctx: AuthContext = Depends(require_permission("scans.history")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    org = ctx.organization
    rows = list(
        db.scalars(
            select(QRScanEvent)
            .where(QRScanEvent.org_id == org.id)
            .order_by(desc(QRScanEvent.scanned_at))
            .limit(1000)
        ).all()
    )
    scan_ids = [r.id for r in rows]
    review_map: dict[uuid.UUID, str] = {}
    if scan_ids:
        rev_logs = db.scalars(
            select(AuditLog)
            .where(
                AuditLog.org_id == org.id,
                AuditLog.action == "SCAN_ANOMALY_REVIEWED",
                AuditLog.entity_type == "qr_scan_event",
                AuditLog.entity_id.in_(scan_ids),
            )
            .order_by(AuditLog.created_at)
        ).all()
        for rl in rev_logs:
            if rl.entity_id is not None and rl.after_state:
                note = rl.after_state.get("review_notes")
                if isinstance(note, str):
                    review_map[rl.entity_id] = note
    csv_bytes = export_csv(
        title="Scan History",
        factory_name=org.name,
        generated_at_local=format_local_timestamp(utc_now(), org.timezone),
        filters_summary="",
        headers=["Timestamp (UTC)", "Source", "Result", "Public", "Anomaly", "Review Notes"],
        rows=[
            [
                r.scanned_at.isoformat(),
                r.scan_source,
                r.scan_result,
                r.is_public_scan,
                r.is_anomaly_flagged and r.id not in review_map,
                review_map.get(r.id, r.review_notes) or "",
            ]
            for r in rows
        ],
    )
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="traceroot-scan-history.csv"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.patch("/scans/{scan_id}/review", response_model=ScanEventDTO)
def review_scan_event(
    scan_id: uuid.UUID,
    payload: ReviewScanRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("scans.review")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ScanEventDTO:
    """Record an append-only review decision without mutating immutable qr_scan_events."""
    assert ctx.organization is not None
    ev = db.scalar(
        select(QRScanEvent).where(
            QRScanEvent.org_id == ctx.organization.id, QRScanEvent.id == scan_id
        )
    )
    if ev is None:
        raise AuthError(404, "SCAN_NOT_FOUND", "Scan event not found.")
    note = payload.review_notes.strip()
    record_audit_event(
        db,
        action="SCAN_ANOMALY_REVIEWED",
        entity_type="qr_scan_event",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=ev.id,
        request_id=_req_id(request),
        after_state={"review_notes": note, "original_anomaly_flagged": ev.is_anomaly_flagged},
    )
    db.commit()
    qr = db.get(QRIdentifier, ev.qr_identifier_id) if ev.qr_identifier_id else None
    return ScanEventDTO(
        id=ev.id,
        qr_identifier_id=ev.qr_identifier_id,
        identifier_code=qr.human_code if qr else None,
        target_display_code=None,
        scan_source=ev.scan_source,
        scan_result=ev.scan_result,
        is_public_scan=ev.is_public_scan,
        is_anomaly_flagged=False,
        review_notes=note,
        actor_name=ctx.user.full_name,
        scanned_at=ev.scanned_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# 5. Controlled Read-Only Public Verification (DISABLED BY DEFAULT)
# ---------------------------------------------------------------------------


@router.get("/public/verify/{token}", response_model=PublicVerifyResponse)
def public_verify_token(
    token: str,
    request: Request,
    db: Session = Depends(get_db),  # noqa: B008
) -> PublicVerifyResponse:
    """Strictly allowlisted anonymous verification endpoint. Never leaks confidential data."""
    settings = _app_settings(request)
    if not settings.public_verify_enabled:
        raise AuthError(404, "NOT_FOUND", "Public verification is disabled.")

    # Rate limit per client IP
    ip = request.client.host if request.client else "unknown"
    now_ts = time.monotonic()
    # Bound in-memory IP tracking to prevent unbounded RAM growth
    if len(_public_hits) > 4096:
        stale_ips = [k for k, v in _public_hits.items() if not v or now_ts - v[-1] > 60.0]
        for k in stale_ips:
            _public_hits.pop(k, None)
    bucket = _public_hits[ip]
    while bucket and now_ts - bucket[0] > 60.0:
        bucket.popleft()
    if len(bucket) >= settings.public_verify_rate_limit_per_min:
        raise AuthError(429, "RATE_LIMITED", "Too many verification requests. Try again shortly.")
    bucket.append(now_ts)

    qr = db.scalar(select(QRIdentifier).where(QRIdentifier.public_token == token.strip()))
    if qr is None or not qr.is_published:
        # Uniform response — NEVER reveals whether an unpublished identifier exists!
        return PublicVerifyResponse(
            status="UNAVAILABLE",
            verification_notice="Identifier not available for public verification.",
        )

    db.add(
        QRScanEvent(
            org_id=qr.org_id,
            qr_identifier_id=qr.id,
            scanned_by_user_id=None,
            scan_source="PUBLIC_LINK",
            scan_result="VALID" if qr.status == "ACTIVE" else qr.status,
            is_public_scan=True,
            is_anomaly_flagged=(qr.status in {"REVOKED", "REPLACED"}),
        )
    )
    db.commit()

    if qr.status == "REVOKED":
        return PublicVerifyResponse(
            status="REVOKED",
            verification_notice="This registered identifier has been revoked.",
            last_updated=qr.revoked_at.isoformat() if qr.revoked_at else None,
        )
    if qr.status == "REPLACED":
        return PublicVerifyResponse(
            status="REPLACED",
            verification_notice="This registered identifier has been replaced.",
            last_updated=qr.revoked_at.isoformat() if qr.revoked_at else None,
        )

    org = db.get(Organization, qr.org_id)
    tid = _target_id_of(qr)
    grade_name: str | None = None
    mfg_date: str | None = None
    q_status: str | None = None
    cert_sum: str | None = None
    comp_code = _target_code(db, qr.org_id, qr.target_type, tid)

    is_demo_target = bool(qr.is_demo)
    if qr.target_type == "MATERIAL_BATCH":
        mb = db.scalar(
            select(MaterialBatch).where(
                MaterialBatch.org_id == qr.org_id, MaterialBatch.id == tid
            )
        )
        if mb is not None:
            is_demo_target = is_demo_target or bool(mb.is_demo)
    elif qr.target_type == "ASSEMBLY":
        asm = db.scalar(
            select(Assembly).where(Assembly.org_id == qr.org_id, Assembly.id == tid)
        )
        if asm is not None:
            is_demo_target = is_demo_target or bool(asm.is_demo)
    elif qr.target_type == "MATERIAL_ITEM":
        row = db.execute(
            select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
            .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
            .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
            .where(MaterialItem.org_id == qr.org_id, MaterialItem.id == tid)
        ).first()
        if row:
            it, b, g_name = row
            is_demo_target = bool(it.is_demo)
            grade_name = g_name
            mfg_date = b.received_date.isoformat()
            q_status = get_effective_quality(it, b)[0]
            cert_cnt = int(
                db.scalar(
                    select(func.count(DocumentLink.id))
                    .join(Document, Document.id == DocumentLink.document_id)
                    .where(
                        DocumentLink.org_id == qr.org_id,
                        or_(
                            DocumentLink.material_item_id == it.id,
                            DocumentLink.batch_id == b.id,
                        ),
                        Document.is_confidential_financial.is_(False),
                        Document.document_type != "PURCHASE_INVOICE",
                        Document.verification_status == "VERIFIED",
                    )
                )
                or 0
            )
            cert_sum = f"{cert_cnt} verified certificate(s) on file" if cert_cnt else None
    elif qr.target_type == "PRODUCT_INSTANCE":
        from app.models.product import ProductAssignment

        inst = db.scalar(
            select(ProductInstance).where(
                ProductInstance.org_id == qr.org_id, ProductInstance.id == tid
            )
        )
        if inst is not None:
            is_demo_target = bool(inst.is_demo)
            prod = db.get(Product, inst.product_id)
            comp_code = f"{prod.code} / {inst.serial_number}" if prod else inst.serial_number
            mfg_date = inst.assembly_date.isoformat() if inst.assembly_date else None
            q_status = inst.quality_disposition
            active_cnt = int(
                db.scalar(
                    select(func.count(ProductAssignment.id)).where(
                        ProductAssignment.org_id == qr.org_id,
                        ProductAssignment.product_instance_id == inst.id,
                        ProductAssignment.status == "INSTALLED",
                    )
                )
                or 0
            )
            cert_sum = f"{active_cnt} traceable component(s) installed"
    elif qr.target_type == "PRODUCT":
        prod = db.scalar(
            select(Product).where(Product.org_id == qr.org_id, Product.id == tid)
        )
        if prod is not None:
            is_demo_target = bool(prod.is_demo)
            comp_code = prod.code
            q_status = prod.status
            mfg_date = prod.start_date.isoformat() if prod.start_date else None

    if is_demo_target and settings.environment.lower() == "production":
        return PublicVerifyResponse(
            status="UNAVAILABLE",
            verification_notice="Identifier not available for public verification.",
        )

    return PublicVerifyResponse(
        status="VERIFIED",
        verification_notice=(
            "SAMPLE / DEMO DATA — Registered fictional identifier verified."
            if is_demo_target
            else "Registered identifier verified."
        ),
        manufacturer_display_name=qr.public_display_name or (org.name if org else None),
        component_code=comp_code,
        material_grade=grade_name,
        manufacturing_date=mfg_date,
        quality_status=q_status,
        certificate_summary=cert_sum,
        public_notes=qr.public_notes,
        last_updated=qr.updated_at.isoformat(),
    )
