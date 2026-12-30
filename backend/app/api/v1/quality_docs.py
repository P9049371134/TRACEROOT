"""API endpoints for Phase 1E.1: Quality Management, Templates, Certificates, Docs & NCR."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import asdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import AuthContext, get_db, require_permission
from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.tz import factory_today
from app.db.base import utc_now
from app.models.inventory_ops import QuarantineLot, QuarantineResolution
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem
from app.models.organization import User
from app.models.party import Supplier
from app.models.quality import (
    Document,
    DocumentLink,
    Inspection,
    InspectionTemplate,
    NonConformanceReport,
)
from app.schemas.master_data import PageResponse
from app.schemas.quality import (
    ChecksumVerifyDTO,
    CloseNcrRequest,
    CreateInspectionTemplateRequest,
    CreateNcrRequest,
    CreateQualityInspectionRequest,
    DocumentDTO,
    DocumentLinkDTO,
    DocumentLinkInput,
    InspectionEvidenceDocDTO,
    InspectionTemplateDTO,
    MetadataMismatchDTO,
    NcrDTO,
    NewTemplateVersionRequest,
    PendingQualityItemDTO,
    QualityDashboardDTO,
    QualityInspectionDTO,
    RejectedMaterialDTO,
    RevokeDocumentRequest,
    UpdateNcrRequest,
    VerifyDocumentRequest,
)
from app.services.auth_service import AuthError
from app.services.dimensional_service import DimensionalCheckError, evaluate_measurements
from app.services.document_storage import (
    DocumentStorageError,
    delete_document_file,
    read_document_bytes,
    store_validated_document,
)
from app.services.inventory_tx_service import get_effective_quality
from app.services.sequence_service import allocate_code

router = APIRouter(tags=["quality-and-documents"])

ZERO = Decimal("0")

CERT_DOCUMENT_TYPES = frozenset(
    {
        "MTC",
        "SUPPLIER_CERT",
        "MANUFACTURER_CERT",
        "CHEMICAL_REPORT",
        "MECHANICAL_REPORT",
    }
)

_DECISION_MAP: dict[str, tuple[str, str]] = {
    "PASS": ("PASS", "PASSED"),
    "CONDITIONAL": ("CONDITIONAL", "CONDITIONAL"),
    "FAIL": ("FAIL", "FAILED"),
    "ON_HOLD": ("PENDING", "ON_HOLD"),
    "REJECT": ("FAIL", "REJECTED"),
}


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _require_any_permission(ctx: AuthContext, perms: tuple[str, ...]) -> None:
    if not any(p in ctx.permissions for p in perms):
        raise AuthError(
            403,
            "FORBIDDEN",
            f"One of the following permissions is required: {', '.join(perms)}.",
        )


def _user_name(db: Session, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    return db.scalar(select(User.full_name).where(User.id == user_id))


def _grade_name(db: Session, grade_id: uuid.UUID | None) -> str | None:
    if grade_id is None:
        return None
    return db.scalar(select(MaterialGrade.grade_name).where(MaterialGrade.id == grade_id))


def _supplier_name(db: Session, sup_id: uuid.UUID | None) -> str | None:
    if sup_id is None:
        return None
    return db.scalar(select(Supplier.company_name).where(Supplier.id == sup_id))


def _template_dto(db: Session, tpl: InspectionTemplate) -> InspectionTemplateDTO:
    return InspectionTemplateDTO(
        id=tpl.id,
        code=tpl.code,
        name=tpl.name,
        version_num=tpl.version_num,
        material_grade_id=tpl.material_grade_id,
        grade_name=_grade_name(db, tpl.material_grade_id),
        inspection_type=tpl.inspection_type,
        description=tpl.description,
        criteria=list(tpl.criteria or []),
        mandatory_remarks=tpl.mandatory_remarks,
        requires_evidence=tpl.requires_evidence,
        is_active=tpl.is_active,
        created_at=tpl.created_at.isoformat(),
    )


def _inspection_dto(db: Session, ins: Inspection) -> QualityInspectionDTO:
    b_code = (
        db.scalar(select(MaterialBatch.code).where(MaterialBatch.id == ins.batch_id))
        if ins.batch_id
        else None
    )
    m_code = (
        db.scalar(select(MaterialItem.code).where(MaterialItem.id == ins.material_item_id))
        if ins.material_item_id
        else None
    )
    tpl_code = (
        db.scalar(select(InspectionTemplate.code).where(InspectionTemplate.id == ins.template_id))
        if ins.template_id
        else None
    )
    doc_ids = list(
        db.scalars(
            select(DocumentLink.document_id).where(
                DocumentLink.org_id == ins.org_id,
                DocumentLink.inspection_id == ins.id,
            )
        ).all()
    )
    evidence_docs: list[InspectionEvidenceDocDTO] = []
    if doc_ids:
        for d in db.scalars(
            select(Document).where(Document.org_id == ins.org_id, Document.id.in_(doc_ids))
        ).all():
            evidence_docs.append(
                InspectionEvidenceDocDTO(
                    id=d.id,
                    code=d.code,
                    certificate_number=d.certificate_number,
                    document_type=d.document_type,
                    revision=d.revision,
                    checksum_sha256=d.checksum_sha256,
                    verification_status=d.verification_status,
                    original_filename=d.original_filename,
                )
            )
    return QualityInspectionDTO(
        id=ins.id,
        code=ins.code,
        batch_id=ins.batch_id,
        batch_code=b_code,
        material_item_id=ins.material_item_id,
        material_code=m_code,
        quarantine_lot_id=ins.quarantine_lot_id,
        template_id=ins.template_id,
        template_code=tpl_code,
        template_version=ins.template_version,
        inspector_user_id=ins.inspector_user_id,
        inspector_name=ins.inspector_name,
        inspection_date=ins.inspection_date.isoformat(),
        inspection_type=ins.inspection_type,
        result=ins.result,
        evaluation_status=ins.evaluation_status,
        measurements=ins.measurements,
        expected_specs=ins.expected_specs,
        corrective_action_ref=ins.corrective_action_ref,
        remarks=ins.remarks,
        supersedes_inspection_id=ins.supersedes_inspection_id,
        linked_document_ids=doc_ids,
        linked_documents=evidence_docs,
        recorded_at=ins.recorded_at.isoformat(),
    )


def _compute_doc_mismatches(
    db: Session,
    doc: Document,
    links: list[DocumentLink],
    today_local: date,
) -> list[MetadataMismatchDTO]:
    warnings: list[MetadataMismatchDTO] = []
    is_cert = doc.document_type in CERT_DOCUMENT_TYPES
    if is_cert and not (doc.certificate_number and doc.certificate_number.strip()):
        warnings.append(
            MetadataMismatchDTO(
                code="MISSING_CERTIFICATE_NUMBER",
                severity="WARNING",
                field="certificate_number",
                message="Certificate number is missing.",
                certificate_value=None,
                record_value=None,
            )
        )
    if is_cert and not (doc.issuing_org or doc.manufacturer):
        warnings.append(
            MetadataMismatchDTO(
                code="MISSING_ISSUER",
                severity="WARNING",
                field="issuing_org",
                message="Issuing organization or manufacturer metadata is missing.",
                certificate_value=None,
                record_value=None,
            )
        )
    if doc.expiry_date is not None and doc.expiry_date < today_local:
        warnings.append(
            MetadataMismatchDTO(
                code="EXPIRED_DOCUMENT",
                severity="ERROR",
                field="expiry_date",
                message=f"Document expired on {doc.expiry_date.isoformat()}.",
                certificate_value=doc.expiry_date.isoformat(),
                record_value=today_local.isoformat(),
            )
        )

    # Compare linked batch / item heat number and material grade
    checked_batches: set[uuid.UUID] = set()
    for lnk in links:
        batch_id = lnk.batch_id
        if batch_id is None and lnk.material_item_id is not None:
            batch_id = db.scalar(
                select(MaterialItem.batch_id).where(MaterialItem.id == lnk.material_item_id)
            )
        if batch_id is None or batch_id in checked_batches:
            continue
        checked_batches.add(batch_id)
        batch = db.get(MaterialBatch, batch_id)
        if batch is None:
            continue
        if (
            doc.heat_number
            and batch.heat_number
            and doc.heat_number.strip().lower() != batch.heat_number.strip().lower()
        ):
            warnings.append(
                MetadataMismatchDTO(
                    code="HEAT_NUMBER_MISMATCH",
                    severity="ERROR",
                    field="heat_number",
                    message=f"Heat number does not match batch {batch.code}.",
                    certificate_value=doc.heat_number,
                    record_value=batch.heat_number,
                )
            )
        if (
            doc.material_grade_id is not None
            and doc.material_grade_id != batch.material_grade_id
        ):
            warnings.append(
                MetadataMismatchDTO(
                    code="MATERIAL_GRADE_MISMATCH",
                    severity="ERROR",
                    field="material_grade_id",
                    message=f"Material grade does not match batch {batch.code}.",
                    certificate_value=_grade_name(db, doc.material_grade_id),
                    record_value=_grade_name(db, batch.material_grade_id),
                )
            )
    return warnings


def _document_dto(
    db: Session,
    doc: Document,
    *,
    today_local: date,
    source: str | None = None,
    include_details: bool = False,
    can_read_suppliers: bool = True,
) -> DocumentDTO:
    links_orm = list(
        db.scalars(
            select(DocumentLink).where(
                DocumentLink.org_id == doc.org_id,
                DocumentLink.document_id == doc.id,
            )
        ).all()
    )
    link_dtos: list[DocumentLinkDTO] = []
    for lnk in links_orm:
        b_code = (
            db.scalar(select(MaterialBatch.code).where(MaterialBatch.id == lnk.batch_id))
            if lnk.batch_id
            else None
        )
        m_code = (
            db.scalar(select(MaterialItem.code).where(MaterialItem.id == lnk.material_item_id))
            if lnk.material_item_id
            else None
        )
        i_code = (
            db.scalar(select(Inspection.code).where(Inspection.id == lnk.inspection_id))
            if lnk.inspection_id
            else None
        )
        link_dtos.append(
            DocumentLinkDTO(
                id=lnk.id,
                batch_id=lnk.batch_id,
                batch_code=b_code,
                material_item_id=lnk.material_item_id,
                material_code=m_code,
                inspection_id=lnk.inspection_id,
                inspection_code=i_code,
                linked_at=lnk.linked_at.isoformat(),
            )
        )
    mismatches = (
        _compute_doc_mismatches(db, doc, links_orm, today_local) if include_details else []
    )
    return DocumentDTO(
        id=doc.id,
        code=doc.code,
        certificate_number=doc.certificate_number,
        document_type=doc.document_type,
        issuing_org=doc.issuing_org,
        supplier_id=doc.supplier_id if can_read_suppliers else None,
        supplier_name=_supplier_name(db, doc.supplier_id) if can_read_suppliers else None,
        manufacturer=doc.manufacturer,
        heat_number=doc.heat_number,
        batch_number=doc.batch_number,
        material_grade_id=doc.material_grade_id,
        grade_name=_grade_name(db, doc.material_grade_id),
        specification=doc.specification,
        original_filename=doc.original_filename,
        file_size_bytes=doc.file_size_bytes,
        mime_type=doc.mime_type,
        checksum_sha256=doc.checksum_sha256,
        issue_date=doc.issue_date.isoformat() if doc.issue_date else None,
        expiry_date=doc.expiry_date.isoformat() if doc.expiry_date else None,
        verification_status=doc.verification_status,
        verified_by_name=_user_name(db, doc.verified_by_user_id),
        verified_at=doc.verified_at.isoformat() if doc.verified_at else None,
        revocation_reason=doc.revocation_reason,
        superseded_by_id=doc.superseded_by_id,
        revision=doc.revision,
        is_confidential_financial=doc.is_confidential_financial,
        test_data=doc.test_data,
        uploaded_at=doc.uploaded_at.isoformat() if doc.uploaded_at else None,
        uploaded_by_name=_user_name(db, doc.uploaded_by_user_id),
        remarks=doc.remarks,
        source="DIRECT"
        if source == "DIRECT"
        else ("INHERITED_BATCH" if source == "INHERITED_BATCH" else None),
        links=link_dtos,
        mismatches=mismatches,
    )


def _ncr_dto(db: Session, ncr: NonConformanceReport) -> NcrDTO:
    m_code = (
        db.scalar(select(MaterialItem.code).where(MaterialItem.id == ncr.material_item_id))
        if ncr.material_item_id
        else None
    )
    b_code = (
        db.scalar(select(MaterialBatch.code).where(MaterialBatch.id == ncr.batch_id))
        if ncr.batch_id
        else None
    )
    i_code = (
        db.scalar(select(Inspection.code).where(Inspection.id == ncr.inspection_id))
        if ncr.inspection_id
        else None
    )
    return NcrDTO(
        id=ncr.id,
        code=ncr.code,
        material_item_id=ncr.material_item_id,
        material_code=m_code,
        batch_id=ncr.batch_id,
        batch_code=b_code,
        inspection_id=ncr.inspection_id,
        inspection_code=i_code,
        problem_category=ncr.problem_category,
        description=ncr.description,
        affected_qty=str(ncr.affected_qty) if ncr.affected_qty is not None else None,
        unit=ncr.unit,
        severity=ncr.severity,
        responsible_user_id=ncr.responsible_user_id,
        responsible_name=_user_name(db, ncr.responsible_user_id),
        corrective_action=ncr.corrective_action,
        target_date=ncr.target_date.isoformat() if ncr.target_date else None,
        disposition_decision=ncr.disposition_decision,
        resolution=ncr.resolution,
        blocks_production=ncr.blocks_production,
        status=ncr.status,
        closed_by_name=_user_name(db, ncr.closed_by_user_id),
        closed_at=ncr.closed_at.isoformat() if ncr.closed_at else None,
        created_at=ncr.created_at.isoformat(),
        version=ncr.version,
    )


def _is_confidential_doc(doc: Document) -> bool:
    return doc.is_confidential_financial or doc.document_type == "PURCHASE_INVOICE"


# ---------------------------------------------------------------------------
# 1. Quality Dashboard, Pending Queue & Rejected Material
# ---------------------------------------------------------------------------


@router.get("/quality/dashboard", response_model=QualityDashboardDTO)
def quality_dashboard(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QualityDashboardDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    today_local = factory_today(ctx.organization.timezone)
    soon_cutoff = today_local + timedelta(days=30)

    item_q = (
        select(MaterialItem, MaterialBatch)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .where(MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False))
    )
    batch_q = select(func.count(MaterialBatch.id)).where(
        MaterialBatch.org_id == org_id,
        MaterialBatch.is_archived.is_(False),
        MaterialBatch.quality_disposition == "PENDING",
    )
    qrn_q = (
        select(QuarantineLot)
        .join(MaterialItem, MaterialItem.id == QuarantineLot.material_item_id)
        .where(
            QuarantineLot.org_id == org_id,
            QuarantineLot.status.in_(["OPEN", "PARTIALLY_RESOLVED"]),
        )
    )
    ncr_open_q = select(func.count(NonConformanceReport.id)).where(
        NonConformanceReport.org_id == org_id,
        NonConformanceReport.status.notin_(["RESOLVED", "CLOSED"]),
    )
    ncr_blk_q = select(func.count(NonConformanceReport.id)).where(
        NonConformanceReport.org_id == org_id,
        NonConformanceReport.blocks_production.is_(True),
        NonConformanceReport.status.notin_(["RESOLVED", "CLOSED"]),
    )
    cert_q = select(Document).where(
        Document.org_id == org_id,
        Document.document_type.in_(CERT_DOCUMENT_TYPES),
        Document.verification_status.notin_(["SUPERSEDED", "REVOKED"]),
    )
    ins_q = select(Inspection).where(Inspection.org_id == org_id)
    if sample_filter in {"sample", "operational"}:
        want_demo = sample_filter == "sample"
        item_q = item_q.where(MaterialItem.is_demo.is_(want_demo))
        batch_q = batch_q.where(MaterialBatch.is_demo.is_(want_demo))
        qrn_q = qrn_q.where(MaterialItem.is_demo.is_(want_demo))
        ncr_open_q = ncr_open_q.where(NonConformanceReport.is_demo.is_(want_demo))
        ncr_blk_q = ncr_blk_q.where(NonConformanceReport.is_demo.is_(want_demo))
        cert_q = cert_q.where(Document.is_demo.is_(want_demo))
        demo_items = select(MaterialItem.id).where(
            MaterialItem.org_id == org_id, MaterialItem.is_demo.is_(want_demo)
        )
        demo_batches = select(MaterialBatch.id).where(
            MaterialBatch.org_id == org_id, MaterialBatch.is_demo.is_(want_demo)
        )
        ins_q = ins_q.where(
            or_(
                Inspection.material_item_id.in_(demo_items),
                (Inspection.material_item_id.is_(None) & Inspection.batch_id.in_(demo_batches)),
            )
        )

    item_rows = db.execute(item_q).all()
    pending_items = 0
    on_hold_items = 0
    rejected_items = 0
    rejected_by_unit: dict[str, Decimal] = {}
    for item, batch in item_rows:
        eff, _ = get_effective_quality(item, batch)
        if eff == "PENDING":
            pending_items += 1
        elif eff == "ON_HOLD":
            on_hold_items += 1
        if item.rejected_qty > ZERO:
            rejected_items += 1
            rejected_by_unit[item.unit] = (
                rejected_by_unit.get(item.unit, ZERO) + item.rejected_qty
            )

    pending_batches = int(db.scalar(batch_q) or 0)

    open_qrns = list(db.scalars(qrn_q).all())
    qrn_by_unit: dict[str, Decimal] = {}
    for ql in open_qrns:
        qrn_by_unit[ql.unit] = qrn_by_unit.get(ql.unit, ZERO) + ql.remaining_qty

    open_ncrs = int(db.scalar(ncr_open_q) or 0)
    blocking_ncrs = int(db.scalar(ncr_blk_q) or 0)

    certs = list(db.scalars(cert_q).all())
    certs_pending = sum(
        1
        for c in certs
        if c.verification_status
        in {"UPLOADED", "PENDING_VERIFICATION", "AWAITING_VERIFICATION"}
    )
    certs_verified = sum(1 for c in certs if c.verification_status == "VERIFIED")
    certs_expired = sum(
        1
        for c in certs
        if c.verification_status == "EXPIRED"
        or (c.expiry_date is not None and c.expiry_date < today_local)
    )
    certs_soon = sum(
        1
        for c in certs
        if c.expiry_date is not None and today_local <= c.expiry_date <= soon_cutoff
    )

    recent_ins = list(
        db.scalars(ins_q.order_by(desc(Inspection.recorded_at)).limit(10)).all()
    )

    return QualityDashboardDTO(
        pending_items_count=pending_items,
        pending_batches_count=pending_batches,
        on_hold_items_count=on_hold_items,
        quarantined_lots_open=len(open_qrns),
        quarantined_qty_by_unit={u: str(v) for u, v in sorted(qrn_by_unit.items())},
        rejected_items_count=rejected_items,
        rejected_qty_by_unit={u: str(v) for u, v in sorted(rejected_by_unit.items())},
        open_ncrs_count=open_ncrs,
        blocking_ncrs_count=blocking_ncrs,
        certificates_pending_verification=certs_pending,
        certificates_verified=certs_verified,
        certificates_expiring_soon=certs_soon,
        certificates_expired=certs_expired,
        recent_inspections=[_inspection_dto(db, ins) for ins in recent_ins],
    )


@router.get("/quality/pending", response_model=list[PendingQualityItemDTO])
def list_pending_quality(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[PendingQualityItemDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    results: list[PendingQualityItemDTO] = []

    q = (
        select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
        .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .where(MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False))
    )
    if sample_filter == "sample":
        q = q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(MaterialItem.is_demo.is_(False))
    item_rows = db.execute(
        q.order_by(desc(MaterialBatch.received_date), MaterialItem.code.asc())
    ).all()
    for item, batch, g_name in item_rows:
        eff, _ = get_effective_quality(item, batch)
        if eff in {"PENDING", "ON_HOLD"}:
            results.append(
                PendingQualityItemDTO(
                    target_type="ITEM",
                    target_id=item.id,
                    code=item.code,
                    batch_code=batch.code,
                    heat_number=batch.heat_number,
                    grade_name=g_name,
                    shape_type=item.shape_type,
                    received_date=batch.received_date.isoformat(),
                    quality_disposition=eff,
                    quantity=str(item.available_qty + item.quarantined_qty),
                    unit=item.unit,
                )
            )
    return results


@router.get("/quality/rejected", response_model=list[RejectedMaterialDTO])
def list_rejected_material(
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[RejectedMaterialDTO]:
    assert ctx.organization is not None
    org_id = ctx.organization.id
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
            MaterialItem.org_id == org_id,
            MaterialItem.is_archived.is_(False),
            or_(
                MaterialItem.rejected_qty > ZERO,
                MaterialItem.quality_disposition.in_(["REJECTED", "FAILED"]),
            ),
        )
    )
    if sample_filter == "sample":
        q = q.where(MaterialItem.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(MaterialItem.is_demo.is_(False))
    rows = db.execute(q.order_by(desc(MaterialItem.updated_at))).all()

    out: list[RejectedMaterialDTO] = []
    for item, batch, g_name, wh_name, loc_code in rows:
        latest_disp = db.scalar(
            select(QuarantineResolution.disposition_action)
            .join(QuarantineLot, QuarantineLot.id == QuarantineResolution.quarantine_lot_id)
            .where(
                QuarantineResolution.org_id == org_id,
                QuarantineLot.material_item_id == item.id,
                QuarantineResolution.decision == "REJECT",
            )
            .order_by(desc(QuarantineResolution.resolved_at))
            .limit(1)
        )
        out.append(
            RejectedMaterialDTO(
                material_item_id=item.id,
                material_code=item.code,
                batch_code=batch.code,
                grade_name=g_name,
                heat_number=batch.heat_number,
                rejected_qty=str(item.rejected_qty),
                unit=item.unit,
                quality_disposition=get_effective_quality(item, batch)[0],
                latest_disposition_action=latest_disp,
                warehouse_name=wh_name,
                storage_location_id=item.storage_location_id,
                storage_location_code=loc_code,
                allocated_cost_inr=(
                    str(item.total_cost) if (can_fin and item.total_cost is not None) else None
                ),
                version=item.version,
            )
        )
    return out


# ---------------------------------------------------------------------------
# 2. Versioned Inspection Templates
# ---------------------------------------------------------------------------


@router.get("/quality/templates", response_model=list[InspectionTemplateDTO])
def list_templates(
    active_only: bool = Query(default=False),
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[InspectionTemplateDTO]:
    assert ctx.organization is not None
    q = select(InspectionTemplate).where(InspectionTemplate.org_id == ctx.organization.id)
    if active_only:
        q = q.where(InspectionTemplate.is_active.is_(True))
    rows = list(
        db.scalars(
            q.order_by(InspectionTemplate.code.asc(), desc(InspectionTemplate.version_num))
        ).all()
    )
    return [_template_dto(db, t) for t in rows]


@router.post("/quality/templates", response_model=InspectionTemplateDTO, status_code=201)
def create_template(
    payload: CreateInspectionTemplateRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.templates.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> InspectionTemplateDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    if payload.material_grade_id is not None:
        grade = db.scalar(
            select(MaterialGrade).where(
                MaterialGrade.org_id == org_id, MaterialGrade.id == payload.material_grade_id
            )
        )
        if grade is None:
            raise AuthError(404, "GRADE_NOT_FOUND", "Material grade not found.")
        if not grade.is_active:
            raise AuthError(422, "INACTIVE_GRADE", "Material grade is inactive.")

    code = allocate_code(db, org_id=org_id, entity_key="template")
    tpl = InspectionTemplate(
        org_id=org_id,
        code=code,
        name=payload.name.strip(),
        version_num=1,
        material_grade_id=payload.material_grade_id,
        inspection_type=payload.inspection_type,
        description=payload.description.strip() if payload.description else None,
        criteria=[c.model_dump() for c in payload.criteria],
        mandatory_remarks=payload.mandatory_remarks,
        requires_evidence=payload.requires_evidence,
        is_active=True,
    )
    db.add(tpl)
    db.flush()
    record_audit_event(
        db,
        action="INSPECTION_TEMPLATE_CREATED",
        entity_type="inspection_template",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=tpl.id,
        request_id=_req_id(request),
        after_state={"code": code, "name": tpl.name, "version_num": 1},
    )
    db.commit()
    return _template_dto(db, tpl)


@router.post(
    "/quality/templates/{template_id}/versions",
    response_model=InspectionTemplateDTO,
    status_code=201,
)
def create_template_version(
    template_id: uuid.UUID,
    payload: NewTemplateVersionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.templates.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> InspectionTemplateDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    base = db.scalar(
        select(InspectionTemplate)
        .where(
            InspectionTemplate.org_id == org_id, InspectionTemplate.id == template_id
        )
        .with_for_update()
    )
    if base is None:
        raise AuthError(404, "TEMPLATE_NOT_FOUND", "Inspection template not found.")
    if payload.material_grade_id is not None:
        g_row = db.scalar(
            select(MaterialGrade).where(
                MaterialGrade.org_id == org_id, MaterialGrade.id == payload.material_grade_id
            )
        )
        if g_row is None:
            raise AuthError(404, "GRADE_NOT_FOUND", "Material grade not found.")
        if not g_row.is_active:
            raise AuthError(422, "INACTIVE_GRADE", "Material grade is inactive.")

    max_ver = int(
        db.scalar(
            select(func.coalesce(func.max(InspectionTemplate.version_num), 0)).where(
                InspectionTemplate.org_id == org_id, InspectionTemplate.code == base.code
            )
        )
        or 0
    )
    new_tpl = InspectionTemplate(
        org_id=org_id,
        code=base.code,
        name=payload.name.strip() if payload.name else base.name,
        version_num=max_ver + 1,
        material_grade_id=(
            payload.material_grade_id
            if payload.material_grade_id is not None
            else base.material_grade_id
        ),
        inspection_type=payload.inspection_type or base.inspection_type,
        description=(
            payload.description.strip()
            if payload.description is not None
            else base.description
        ),
        criteria=[c.model_dump() for c in payload.criteria],
        mandatory_remarks=(
            payload.mandatory_remarks
            if payload.mandatory_remarks is not None
            else base.mandatory_remarks
        ),
        requires_evidence=(
            payload.requires_evidence
            if payload.requires_evidence is not None
            else base.requires_evidence
        ),
        is_active=True,
    )
    base.is_active = False
    db.add(new_tpl)
    db.flush()
    record_audit_event(
        db,
        action="INSPECTION_TEMPLATE_VERSIONED",
        entity_type="inspection_template",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=new_tpl.id,
        request_id=_req_id(request),
        after_state={"code": new_tpl.code, "version_num": new_tpl.version_num},
    )
    db.commit()
    return _template_dto(db, new_tpl)


# ---------------------------------------------------------------------------
# 3. Enhanced Dimensional Inspections (append-only)
# ---------------------------------------------------------------------------


@router.post("/quality/inspections", response_model=QualityInspectionDTO, status_code=201)
def create_quality_inspection(
    payload: CreateQualityInspectionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.inspect")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QualityInspectionDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id

    if (payload.material_item_id is None) == (payload.batch_id is None):
        raise AuthError(422, "INVALID_TARGET", "Specify exactly one material item or batch.")

    # Decision-specific permission gating
    if payload.decision == "PASS" and "quality.approve" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.approve is required to pass stock.")
    if payload.decision in {"FAIL", "REJECT"} and "quality.reject" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.reject is required.")
    if payload.decision == "ON_HOLD" and not (
        "quality.hold" in ctx.permissions or "quality.reject" in ctx.permissions
    ):
        raise AuthError(403, "FORBIDDEN", "Permission quality.hold is required.")

    tpl: InspectionTemplate | None = None
    if payload.template_id is not None:
        tpl = db.scalar(
            select(InspectionTemplate).where(
                InspectionTemplate.org_id == org_id, InspectionTemplate.id == payload.template_id
            )
        )
        if tpl is None:
            raise AuthError(404, "TEMPLATE_NOT_FOUND", "Inspection template not found.")
        if tpl.mandatory_remarks and not (payload.remarks and payload.remarks.strip()):
            raise AuthError(
                422, "REMARKS_REQUIRED", f"Template {tpl.code} requires inspector remarks."
            )
        if tpl.requires_evidence and not payload.document_ids:
            raise AuthError(
                422,
                "EVIDENCE_REQUIRED",
                f"Template {tpl.code} requires at least one supporting document.",
            )

    if payload.supersedes_inspection_id is not None:
        sup = db.scalar(
            select(Inspection).where(
                Inspection.org_id == org_id, Inspection.id == payload.supersedes_inspection_id
            )
        )
        if sup is None:
            raise AuthError(404, "INSPECTION_NOT_FOUND", "Superseded inspection not found.")
        if (
            sup.material_item_id != payload.material_item_id
            or sup.batch_id != payload.batch_id
        ):
            raise AuthError(
                422,
                "SUPERSEDE_TARGET_MISMATCH",
                "Superseding inspection must reference the same material item or batch.",
            )

    # Lock target early so we can validate template grade applicability against real DB record
    result_str, new_disp = _DECISION_MAP[payload.decision]
    target_grade_id: uuid.UUID | None = None
    if payload.material_item_id is not None:
        item = db.scalar(
            select(MaterialItem)
            .where(MaterialItem.org_id == org_id, MaterialItem.id == payload.material_item_id)
            .with_for_update()
        )
        if item is None:
            raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
        if item.is_archived:
            raise AuthError(
                409, "MATERIAL_ARCHIVED", "Archived material cannot be inspected."
            )
        target_grade_id = item.material_grade_id
        old_disp = item.quality_disposition
        item.quality_disposition = new_disp
        item.version += 1
        target_label = f"item:{item.code}"
    else:
        assert payload.batch_id is not None
        batch = db.scalar(
            select(MaterialBatch)
            .where(MaterialBatch.org_id == org_id, MaterialBatch.id == payload.batch_id)
            .with_for_update()
        )
        if batch is None:
            raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
        if batch.is_archived:
            raise AuthError(409, "BATCH_ARCHIVED", "Archived batch cannot be inspected.")
        target_grade_id = batch.material_grade_id
        old_disp = batch.quality_disposition
        batch.quality_disposition = new_disp
        target_label = f"batch:{batch.code}"

    if payload.quarantine_lot_id is not None:
        ql_row = db.scalar(
            select(QuarantineLot).where(
                QuarantineLot.org_id == org_id,
                QuarantineLot.id == payload.quarantine_lot_id,
            )
        )
        if ql_row is None:
            raise AuthError(404, "QUARANTINE_NOT_FOUND", "Quarantine lot not found.")
        if (
            payload.material_item_id is not None
            and ql_row.material_item_id != payload.material_item_id
        ):
            raise AuthError(
                422,
                "QUARANTINE_TARGET_MISMATCH",
                "Quarantine lot does not belong to the inspected material item.",
            )
        if ql_row.status not in {"OPEN", "PARTIALLY_RESOLVED"}:
            raise AuthError(
                409, "QUARANTINE_CLOSED", f"Quarantine lot {ql_row.code} is {ql_row.status}."
            )

    # Check duplicate client measurement names
    seen_names: set[str] = set()
    client_checks_by_name: dict[str, dict[str, Any]] = {}
    for chk in payload.checks:
        norm = chk.name.strip().lower()
        if norm in seen_names:
            raise AuthError(
                422,
                "DUPLICATE_MEASUREMENT",
                f"Duplicate measurement parameter '{chk.name}'.",
            )
        seen_names.add(norm)
        client_checks_by_name[norm] = chk.model_dump()

    eval_status: str | None = None
    measurements_json: dict[str, Any] | None = None
    expected_specs_json: dict[str, Any] | None = None
    effective_checks: list[dict[str, Any]] = []

    if tpl is not None:
        # Enforce authoritative template applicability & specs from PostgreSQL —
        # NEVER trust client-supplied expected values, tolerances, or required flags!
        if (
            tpl.material_grade_id is not None
            and target_grade_id is not None
            and tpl.material_grade_id != target_grade_id
        ):
            raise AuthError(
                422,
                "TEMPLATE_GRADE_MISMATCH",
                f"Template {tpl.code} does not apply to this material's grade.",
            )
        for crit in tpl.criteria or []:
            c_name = str(crit.get("name", "")).strip()
            c_norm = c_name.lower()
            c_unit = str(crit.get("unit", "")).strip()
            c_required = bool(crit.get("required", True))
            client_c = client_checks_by_name.get(c_norm)
            if client_c is None and c_required:
                raise AuthError(
                    422,
                    "REQUIRED_MEASUREMENT_MISSING",
                    f"Required template measurement '{c_name}' is missing.",
                )
            measured_val = client_c.get("measured") if client_c else None
            measured_unit = client_c.get("measured_unit") if client_c else None
            if c_required and (measured_val is None or str(measured_val).strip() == ""):
                raise AuthError(
                    422,
                    "REQUIRED_MEASUREMENT_MISSING",
                    f"Required template measurement '{c_name}' must have a measured value.",
                )
            effective_checks.append(
                {
                    "name": c_name,
                    "unit": c_unit,
                    "measured_unit": measured_unit,
                    "expected": crit.get("expected"),
                    "lower_tol": crit.get("lower_tol"),
                    "upper_tol": crit.get("upper_tol"),
                    "measured": measured_val,
                    "required": c_required,
                    "inclusive": bool(crit.get("inclusive", True)),
                }
            )
    else:
        effective_checks = [c.model_dump() for c in payload.checks]

    if effective_checks:
        try:
            eval_status, check_results = evaluate_measurements(effective_checks)
        except DimensionalCheckError as exc:
            raise AuthError(422, "DIMENSIONAL_CHECK_ERROR", str(exc)) from exc
        measurements_json = {"checks": [asdict(r) for r in check_results]}
        expected_specs_json = {"criteria": effective_checks}

    # Verify attached documents exist in this organization before creating inspection
    verified_docs: list[uuid.UUID] = []
    for did in payload.document_ids:
        exists = db.scalar(
            select(Document.id).where(Document.org_id == org_id, Document.id == did)
        )
        if exists is None:
            raise AuthError(404, "DOCUMENT_NOT_FOUND", f"Attached document {did} not found.")
        verified_docs.append(did)

    code = allocate_code(db, org_id=org_id, entity_key="inspection")
    ins = Inspection(
        org_id=org_id,
        code=code,
        batch_id=payload.batch_id,
        material_item_id=payload.material_item_id,
        quarantine_lot_id=payload.quarantine_lot_id,
        template_id=tpl.id if tpl else None,
        template_version=tpl.version_num if tpl else None,
        inspector_user_id=ctx.user.id,
        inspector_name=ctx.user.full_name,
        inspection_date=payload.inspection_date,
        inspection_type=payload.inspection_type,
        result=result_str,
        evaluation_status=eval_status,
        measurements=measurements_json,
        expected_specs=expected_specs_json,
        corrective_action_ref=(
            payload.corrective_action_ref.strip() if payload.corrective_action_ref else None
        ),
        remarks=payload.remarks.strip() if payload.remarks else None,
        supersedes_inspection_id=payload.supersedes_inspection_id,
    )
    db.add(ins)
    db.flush()

    for did in verified_docs:
        db.add(DocumentLink(org_id=org_id, document_id=did, inspection_id=ins.id))

    record_audit_event(
        db,
        action="QUALITY_INSPECTION_RECORDED",
        entity_type="inspection",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=ins.id,
        request_id=_req_id(request),
        before_state={"target": target_label, "quality_disposition": old_disp},
        after_state={
            "inspection_code": code,
            "target": target_label,
            "evaluation_status": eval_status,
            "decision": payload.decision,
            "quality_disposition": new_disp,
            "template_version": tpl.version_num if tpl else None,
        },
    )
    db.commit()
    return _inspection_dto(db, ins)


@router.get("/quality/inspections/{inspection_id}", response_model=QualityInspectionDTO)
def get_quality_inspection(
    inspection_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("quality.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> QualityInspectionDTO:
    assert ctx.organization is not None
    ins = db.scalar(
        select(Inspection).where(
            Inspection.org_id == ctx.organization.id, Inspection.id == inspection_id
        )
    )
    if ins is None:
        raise AuthError(404, "INSPECTION_NOT_FOUND", "Inspection record not found.")
    return _inspection_dto(db, ins)


# ---------------------------------------------------------------------------
# 4. Secure Documents & Material Test Certificates
# ---------------------------------------------------------------------------


def _parse_optional_uuid(raw: str | None, field: str) -> uuid.UUID | None:
    if not raw or not raw.strip():
        return None
    try:
        return uuid.UUID(raw.strip())
    except ValueError as exc:
        raise AuthError(422, "INVALID_UUID", f"Invalid UUID for {field}.") from exc


def _parse_optional_date(raw: str | None, field: str) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise AuthError(422, "INVALID_DATE", f"Invalid ISO date for {field}.") from exc


def _store_document_record(
    db: Session,
    *,
    ctx: AuthContext,
    request_id: str | None,
    file: UploadFile,
    content: bytes,
    document_type: str,
    certificate_number: str | None,
    issuing_org: str | None,
    supplier_id: uuid.UUID | None,
    manufacturer: str | None,
    heat_number: str | None,
    batch_number: str | None,
    material_grade_id: uuid.UUID | None,
    specification: str | None,
    issue_date: date | None,
    expiry_date: date | None,
    remarks: str | None,
    test_data: dict[str, Any] | None,
    is_confidential_financial: bool,
    batch_id: uuid.UUID | None,
    material_item_id: uuid.UUID | None,
    inspection_id: uuid.UUID | None,
    revision: int = 1,
    code_override: str | None = None,
    commit: bool = True,
) -> Document:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    settings = get_settings()

    if supplier_id is not None and not db.scalar(
        select(Supplier.id).where(Supplier.org_id == org_id, Supplier.id == supplier_id)
    ):
        raise AuthError(404, "SUPPLIER_NOT_FOUND", "Supplier not found.")
    if material_grade_id is not None and not db.scalar(
        select(MaterialGrade.id).where(
            MaterialGrade.org_id == org_id, MaterialGrade.id == material_grade_id
        )
    ):
        raise AuthError(404, "GRADE_NOT_FOUND", "Material grade not found.")
    if batch_id is not None and not db.scalar(
        select(MaterialBatch.id).where(
            MaterialBatch.org_id == org_id, MaterialBatch.id == batch_id
        )
    ):
        raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
    if material_item_id is not None and not db.scalar(
        select(MaterialItem.id).where(
            MaterialItem.org_id == org_id, MaterialItem.id == material_item_id
        )
    ):
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    if inspection_id is not None and not db.scalar(
        select(Inspection.id).where(Inspection.org_id == org_id, Inspection.id == inspection_id)
    ):
        raise AuthError(404, "INSPECTION_NOT_FOUND", "Inspection not found.")

    try:
        stored = store_validated_document(
            storage_root=settings.document_storage_path,
            org_id=org_id,
            original_filename=file.filename or "document",
            content=content,
            max_size_bytes=settings.document_max_size_bytes,
            declared_mime=file.content_type,
        )
    except DocumentStorageError as exc:
        raise AuthError(422, "INVALID_DOCUMENT", str(exc)) from exc

    conf_flag = bool(is_confidential_financial or document_type == "PURCHASE_INVOICE")
    code = code_override or allocate_code(db, org_id=org_id, entity_key="certificate")
    status = "PENDING_VERIFICATION" if document_type in CERT_DOCUMENT_TYPES else "UPLOADED"

    doc = Document(
        org_id=org_id,
        code=code,
        certificate_number=certificate_number.strip() if certificate_number else None,
        document_type=document_type,
        issuing_org=issuing_org.strip() if issuing_org else None,
        supplier_id=supplier_id,
        manufacturer=manufacturer.strip() if manufacturer else None,
        heat_number=heat_number.strip() if heat_number else None,
        batch_number=batch_number.strip() if batch_number else None,
        material_grade_id=material_grade_id,
        specification=specification.strip() if specification else None,
        original_filename=stored.safe_original_filename,
        storage_ref=stored.storage_ref,
        file_size_bytes=stored.file_size_bytes,
        mime_type=stored.mime_type,
        checksum_sha256=stored.checksum_sha256,
        issue_date=issue_date,
        expiry_date=expiry_date,
        verification_status=status,
        revision=revision,
        is_confidential_financial=conf_flag,
        test_data=test_data,
        uploaded_at=utc_now(),
        uploaded_by_user_id=ctx.user.id,
        remarks=remarks.strip() if remarks else None,
    )
    try:
        db.add(doc)
        db.flush()
        if batch_id is not None:
            db.add(DocumentLink(org_id=org_id, document_id=doc.id, batch_id=batch_id))
        if material_item_id is not None:
            db.add(
                DocumentLink(org_id=org_id, document_id=doc.id, material_item_id=material_item_id)
            )
        if inspection_id is not None:
            db.add(DocumentLink(org_id=org_id, document_id=doc.id, inspection_id=inspection_id))
        record_audit_event(
            db,
            action="DOCUMENT_UPLOADED",
            entity_type="document",
            org_id=org_id,
            actor_user_id=ctx.user.id,
            entity_id=doc.id,
            request_id=request_id,
            after_state={
                "code": code,
                "document_type": document_type,
                "revision": revision,
                "checksum_sha256": stored.checksum_sha256,
                "file_size_bytes": stored.file_size_bytes,
                "is_confidential_financial": conf_flag,
            },
        )
        if commit:
            db.commit()
    except Exception:
        db.rollback()
        delete_document_file(
            storage_root=settings.document_storage_path, storage_ref=stored.storage_ref
        )
        raise
    return doc


@router.post("/documents/upload", response_model=DocumentDTO, status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    document_type: str = Form(...),
    certificate_number: str | None = Form(default=None),
    issuing_org: str | None = Form(default=None),
    supplier_id: str | None = Form(default=None),
    manufacturer: str | None = Form(default=None),
    heat_number: str | None = Form(default=None),
    batch_number: str | None = Form(default=None),
    material_grade_id: str | None = Form(default=None),
    specification: str | None = Form(default=None),
    issue_date: str | None = Form(default=None),
    expiry_date: str | None = Form(default=None),
    remarks: str | None = Form(default=None),
    test_data_json: str | None = Form(default=None),
    is_confidential_financial: bool = Form(default=False),
    batch_id: str | None = Form(default=None),
    material_item_id: str | None = Form(default=None),
    inspection_id: str | None = Form(default=None),
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentDTO:
    assert ctx.organization is not None
    doc_type = document_type.strip().upper()
    if doc_type in CERT_DOCUMENT_TYPES:
        _require_any_permission(ctx, ("certificates.upload", "certificates.manage"))
    else:
        _require_any_permission(ctx, ("documents.upload",))

    if (
        bool(is_confidential_financial or doc_type == "PURCHASE_INVOICE")
        and "financial.read" not in ctx.permissions
    ):
        raise AuthError(
            403,
            "FORBIDDEN",
            "Permission financial.read is required to upload confidential financial documents.",
        )

    parsed_test_data: dict[str, Any] | None = None
    if test_data_json and test_data_json.strip():
        try:
            obj = json.loads(test_data_json)
            if not isinstance(obj, dict):
                raise ValueError("test_data_json must be a JSON object.")
            parsed_test_data = obj
        except ValueError as exc:
            raise AuthError(422, "INVALID_TEST_DATA", str(exc)) from exc

    content = bytearray()
    max_bytes = get_settings().document_max_size_bytes
    while chunk := await file.read(65536):
        content.extend(chunk)
        if len(content) > max_bytes:
            raise AuthError(
                413,
                "FILE_TOO_LARGE",
                f"Document exceeds maximum allowed size ({max_bytes} bytes).",
            )
    def _persist_upload() -> DocumentDTO:
        doc = _store_document_record(
            db,
            ctx=ctx,
            request_id=_req_id(request),
            file=file,
            content=bytes(content),
            document_type=doc_type,
            certificate_number=certificate_number,
            issuing_org=issuing_org,
            supplier_id=_parse_optional_uuid(supplier_id, "supplier_id"),
            manufacturer=manufacturer,
            heat_number=heat_number,
            batch_number=batch_number,
            material_grade_id=_parse_optional_uuid(material_grade_id, "material_grade_id"),
            specification=specification,
            issue_date=_parse_optional_date(issue_date, "issue_date"),
            expiry_date=_parse_optional_date(expiry_date, "expiry_date"),
            remarks=remarks,
            test_data=parsed_test_data,
            is_confidential_financial=is_confidential_financial,
            batch_id=_parse_optional_uuid(batch_id, "batch_id"),
            material_item_id=_parse_optional_uuid(material_item_id, "material_item_id"),
            inspection_id=_parse_optional_uuid(inspection_id, "inspection_id"),
        )
        today_local = factory_today(ctx.organization.timezone)
        return _document_dto(
            db,
            doc,
            today_local=today_local,
            include_details=True,
            can_read_suppliers=("suppliers.read" in ctx.permissions),
        )

    return await run_in_threadpool(_persist_upload)


@router.get("/documents", response_model=PageResponse[DocumentDTO])
def list_documents(
    category: str = Query(default=""),  # 'certificates' | 'documents' | ''
    document_type: str = Query(default=""),
    verification_status: str = Query(default=""),
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[DocumentDTO]:
    assert ctx.organization is not None
    can_cert = "certificates.read" in ctx.permissions
    can_doc = "documents.read" in ctx.permissions
    if category == "certificates" and not can_cert:
        raise AuthError(403, "FORBIDDEN", "Permission certificates.read is required.")
    if category == "documents" and not can_doc:
        raise AuthError(403, "FORBIDDEN", "Permission documents.read is required.")
    if not can_cert and not can_doc:
        raise AuthError(
            403, "FORBIDDEN", "Permission certificates.read or documents.read is required."
        )
    can_fin = "financial.read" in ctx.permissions
    can_sup = "suppliers.read" in ctx.permissions
    today_local = factory_today(ctx.organization.timezone)

    q = select(Document).where(Document.org_id == ctx.organization.id)
    if not can_fin:
        q = q.where(
            Document.is_confidential_financial.is_(False),
            Document.document_type != "PURCHASE_INVOICE",
        )
    if not can_cert:
        q = q.where(Document.document_type.notin_(CERT_DOCUMENT_TYPES))
    if not can_doc:
        q = q.where(Document.document_type.in_(CERT_DOCUMENT_TYPES))
    if sample_filter == "sample":
        q = q.where(Document.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(Document.is_demo.is_(False))
    if category == "certificates":
        q = q.where(Document.document_type.in_(CERT_DOCUMENT_TYPES))
    elif category == "documents":
        q = q.where(Document.document_type.notin_(CERT_DOCUMENT_TYPES))
    if document_type.strip():
        q = q.where(Document.document_type == document_type.strip().upper())
    if verification_status.strip():
        q = q.where(Document.verification_status == verification_status.strip().upper())
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                Document.code.ilike(pat),
                Document.certificate_number.ilike(pat),
                Document.heat_number.ilike(pat),
                Document.batch_number.ilike(pat),
                Document.original_filename.ilike(pat),
                Document.issuing_org.ilike(pat),
                Document.manufacturer.ilike(pat),
            )
        )

    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(Document.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[
            _document_dto(
                db, d, today_local=today_local, include_details=True, can_read_suppliers=can_sup
            )
            for d in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/documents/{document_id}", response_model=DocumentDTO)
def get_document_detail(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentDTO:
    assert ctx.organization is not None
    doc = db.scalar(
        select(Document).where(Document.org_id == ctx.organization.id, Document.id == document_id)
    )
    if doc is None:
        raise AuthError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    req_perm = "certificates.read" if doc.document_type in CERT_DOCUMENT_TYPES else "documents.read"
    if req_perm not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", f"Permission {req_perm} is required.")
    if _is_confidential_doc(doc) and "financial.read" not in ctx.permissions:
        raise AuthError(
            403, "FORBIDDEN", "Permission financial.read is required for this document."
        )
    today_local = factory_today(ctx.organization.timezone)
    return _document_dto(
        db,
        doc,
        today_local=today_local,
        include_details=True,
        can_read_suppliers=("suppliers.read" in ctx.permissions),
    )


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: uuid.UUID,
    inline: bool = Query(default=False),
    ctx: AuthContext = Depends(require_permission("documents.download")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    doc = db.scalar(
        select(Document).where(Document.org_id == ctx.organization.id, Document.id == document_id)
    )
    if doc is None:
        raise AuthError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    req_perm = "certificates.read" if doc.document_type in CERT_DOCUMENT_TYPES else "documents.read"
    if req_perm not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", f"Permission {req_perm} is required.")
    if _is_confidential_doc(doc) and "financial.read" not in ctx.permissions:
        raise AuthError(
            403, "FORBIDDEN", "Permission financial.read is required for this document."
        )
    if not doc.storage_ref:
        raise AuthError(404, "FILE_MISSING", "No stored file is attached to this document.")

    settings = get_settings()
    try:
        raw = read_document_bytes(
            storage_root=settings.document_storage_path, storage_ref=doc.storage_ref
        )
    except DocumentStorageError as exc:
        raise AuthError(404, "FILE_MISSING", str(exc)) from exc

    safe_dl = (doc.original_filename or "document").replace('"', "_")
    disposition = "inline" if inline else "attachment"
    return Response(
        content=raw,
        media_type=doc.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_dl}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/documents/{document_id}/verify-checksum", response_model=ChecksumVerifyDTO)
def verify_document_checksum(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ChecksumVerifyDTO:
    assert ctx.organization is not None
    doc = db.scalar(
        select(Document).where(Document.org_id == ctx.organization.id, Document.id == document_id)
    )
    if doc is None:
        raise AuthError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    req_perm = "certificates.read" if doc.document_type in CERT_DOCUMENT_TYPES else "documents.read"
    if req_perm not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", f"Permission {req_perm} is required.")
    if _is_confidential_doc(doc) and "financial.read" not in ctx.permissions:
        raise AuthError(
            403, "FORBIDDEN", "Permission financial.read is required for this document."
        )
    if not doc.storage_ref:
        raise AuthError(404, "FILE_MISSING", "No stored file attached.")
    settings = get_settings()
    try:
        raw = read_document_bytes(
            storage_root=settings.document_storage_path, storage_ref=doc.storage_ref
        )
    except DocumentStorageError as exc:
        raise AuthError(404, "FILE_MISSING", str(exc)) from exc
    computed = hashlib.sha256(raw).hexdigest()
    ok = computed == doc.checksum_sha256
    return ChecksumVerifyDTO(
        document_id=doc.id,
        stored_checksum_sha256=doc.checksum_sha256,
        computed_checksum_sha256=computed,
        integrity_ok=ok,
        integrity_note=(
            "SHA-256 checksum matches the stored upload record (confirms file integrity only, "
            "NOT the authenticity of the issuing manufacturer)."
            if ok
            else "ALERT: Computed SHA-256 checksum does NOT match the stored upload record!"
        ),
    )


@router.post("/documents/{document_id}/verify", response_model=DocumentDTO)
def verify_certificate(
    document_id: uuid.UUID,
    payload: VerifyDocumentRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("certificates.verify")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentDTO:
    assert ctx.organization is not None
    doc = db.scalar(
        select(Document)
        .where(Document.org_id == ctx.organization.id, Document.id == document_id)
        .with_for_update()
    )
    if doc is None:
        raise AuthError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    if _is_confidential_doc(doc) and "financial.read" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission financial.read is required.")
    if doc.verification_status in {"SUPERSEDED", "REVOKED"}:
        raise AuthError(
            409,
            "DOCUMENT_CLOSED",
            f"Document is {doc.verification_status} and cannot be re-verified.",
        )
    doc.verification_status = payload.decision
    doc.verified_by_user_id = ctx.user.id
    doc.verified_at = utc_now()
    if payload.remarks and payload.remarks.strip():
        doc.remarks = (
            f"{doc.remarks}\n[Verification] {payload.remarks.strip()}"
            if doc.remarks
            else payload.remarks.strip()
        )
    record_audit_event(
        db,
        action=f"CERTIFICATE_{payload.decision}",
        entity_type="document",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=doc.id,
        request_id=_req_id(request),
        after_state={"code": doc.code, "verification_status": doc.verification_status},
    )
    db.commit()
    today_local = factory_today(ctx.organization.timezone)
    return _document_dto(db, doc, today_local=today_local, include_details=True)


@router.post("/documents/{document_id}/revoke", response_model=DocumentDTO)
def revoke_certificate(
    document_id: uuid.UUID,
    payload: RevokeDocumentRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("certificates.revoke")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentDTO:
    assert ctx.organization is not None
    doc = db.scalar(
        select(Document)
        .where(Document.org_id == ctx.organization.id, Document.id == document_id)
        .with_for_update()
    )
    if doc is None:
        raise AuthError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    if _is_confidential_doc(doc) and "financial.read" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission financial.read is required.")
    doc.verification_status = "REVOKED"
    doc.revocation_reason = payload.reason.strip()
    record_audit_event(
        db,
        action="CERTIFICATE_REVOKED",
        entity_type="document",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=doc.id,
        request_id=_req_id(request),
        after_state={"code": doc.code, "reason": doc.revocation_reason},
    )
    db.commit()
    today_local = factory_today(ctx.organization.timezone)
    return _document_dto(db, doc, today_local=today_local, include_details=True)


@router.post("/documents/{document_id}/supersede", response_model=DocumentDTO, status_code=201)
async def supersede_document(
    document_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    remarks: str | None = Form(default=None),
    ctx: AuthContext = Depends(require_permission("certificates.upload")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentDTO:
    """Atomically create a new certificate revision without rewriting historical inspection links.

    Historical inspection-to-document links remain pinned to the exact document revision
    used during the inspection. Only batch and material item links carry forward.
    """
    assert ctx.organization is not None
    org_id = ctx.organization.id
    settings = get_settings()

    buf = bytearray()
    max_bytes = settings.document_max_size_bytes
    while chunk := await file.read(65536):
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise AuthError(
                413,
                "FILE_TOO_LARGE",
                f"Document exceeds maximum allowed size ({max_bytes} bytes).",
            )
    content = bytes(buf)

    def _run_supersede() -> DocumentDTO:
        old_locked = db.scalar(
            select(Document)
            .where(Document.org_id == org_id, Document.id == document_id)
            .with_for_update()
        )
        if old_locked is None:
            raise AuthError(404, "DOCUMENT_NOT_FOUND", "Original document not found.")
        if _is_confidential_doc(old_locked) and "financial.read" not in ctx.permissions:
            raise AuthError(403, "FORBIDDEN", "Permission financial.read is required.")
        if (
            old_locked.verification_status == "SUPERSEDED"
            or old_locked.superseded_by_id is not None
        ):
            raise AuthError(
                409,
                "ALREADY_SUPERSEDED",
                "This document revision has already been superseded. "
                "Supersede the latest revision.",
            )
        old_links = list(
            db.scalars(
                select(DocumentLink).where(
                    DocumentLink.org_id == org_id,
                    DocumentLink.document_id == old_locked.id,
                )
            ).all()
        )
        base_code = re.sub(r"-R\d+$", "", old_locked.code) if old_locked.code else None
        new_doc = _store_document_record(
            db,
            ctx=ctx,
            request_id=_req_id(request),
            file=file,
            content=content,
            document_type=old_locked.document_type,
            certificate_number=old_locked.certificate_number,
            issuing_org=old_locked.issuing_org,
            supplier_id=old_locked.supplier_id,
            manufacturer=old_locked.manufacturer,
            heat_number=old_locked.heat_number,
            batch_number=old_locked.batch_number,
            material_grade_id=old_locked.material_grade_id,
            specification=old_locked.specification,
            issue_date=old_locked.issue_date,
            expiry_date=old_locked.expiry_date,
            remarks=remarks or old_locked.remarks,
            test_data=old_locked.test_data,
            is_confidential_financial=old_locked.is_confidential_financial,
            batch_id=None,
            material_item_id=None,
            inspection_id=None,
            revision=old_locked.revision + 1,
            code_override=f"{base_code}-R{old_locked.revision + 1}" if base_code else None,
            commit=False,
        )
        new_doc.is_demo = old_locked.is_demo
        staged_ref = new_doc.storage_ref
        try:
            for lnk in old_links:
                if lnk.batch_id is not None or lnk.material_item_id is not None:
                    db.add(
                        DocumentLink(
                            org_id=org_id,
                            document_id=new_doc.id,
                            batch_id=lnk.batch_id,
                            material_item_id=lnk.material_item_id,
                            inspection_id=None,
                        )
                    )
            old_locked.verification_status = "SUPERSEDED"
            old_locked.superseded_by_id = new_doc.id
            record_audit_event(
                db,
                action="CERTIFICATE_SUPERSEDED",
                entity_type="document",
                org_id=org_id,
                actor_user_id=ctx.user.id,
                entity_id=old_locked.id,
                request_id=_req_id(request),
                after_state={
                    "old_document_id": str(old_locked.id),
                    "old_code": old_locked.code,
                    "new_document_id": str(new_doc.id),
                    "new_code": new_doc.code,
                    "new_revision": new_doc.revision,
                    "copied_non_inspection_links": sum(
                        1
                        for lnk in old_links
                        if lnk.batch_id is not None or lnk.material_item_id is not None
                    ),
                },
            )
            db.commit()
        except Exception:
            db.rollback()
            if staged_ref:
                delete_document_file(
                    storage_root=settings.document_storage_path, storage_ref=staged_ref
                )
            raise

        today_local = factory_today(ctx.organization.timezone)
        return _document_dto(
            db,
            new_doc,
            today_local=today_local,
            include_details=True,
            can_read_suppliers=("suppliers.read" in ctx.permissions),
        )

    return await run_in_threadpool(_run_supersede)


@router.post("/documents/{document_id}/links", response_model=DocumentDTO)
def add_document_link(
    document_id: uuid.UUID,
    payload: DocumentLinkInput,
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> DocumentDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    targets = sum(
        1 for v in (payload.batch_id, payload.material_item_id, payload.inspection_id) if v
    )
    if targets != 1:
        raise AuthError(422, "INVALID_LINK", "Specify exactly one batch, item, or inspection.")
    doc = db.scalar(select(Document).where(Document.org_id == org_id, Document.id == document_id))
    if doc is None:
        raise AuthError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    if doc.document_type in CERT_DOCUMENT_TYPES:
        _require_any_permission(ctx, ("certificates.upload", "certificates.manage"))
    else:
        _require_any_permission(ctx, ("documents.upload",))
    if _is_confidential_doc(doc) and "financial.read" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission financial.read is required.")
    if doc.verification_status in {"REVOKED", "SUPERSEDED"}:
        raise AuthError(
            409,
            "DOCUMENT_CLOSED",
            f"Cannot add links to a {doc.verification_status} document.",
        )
    if payload.batch_id is not None:
        if (
            db.scalar(
                select(MaterialBatch.id).where(
                    MaterialBatch.org_id == org_id, MaterialBatch.id == payload.batch_id
                )
            )
            is None
        ):
            raise AuthError(404, "BATCH_NOT_FOUND", "Batch not found.")
    if payload.material_item_id is not None:
        if (
            db.scalar(
                select(MaterialItem.id).where(
                    MaterialItem.org_id == org_id, MaterialItem.id == payload.material_item_id
                )
            )
            is None
        ):
            raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    if payload.inspection_id is not None:
        if (
            db.scalar(
                select(Inspection.id).where(
                    Inspection.org_id == org_id, Inspection.id == payload.inspection_id
                )
            )
            is None
        ):
            raise AuthError(404, "INSPECTION_NOT_FOUND", "Inspection not found.")
    dup = db.scalar(
        select(DocumentLink.id).where(
            DocumentLink.org_id == org_id,
            DocumentLink.document_id == doc.id,
            DocumentLink.batch_id == payload.batch_id,
            DocumentLink.material_item_id == payload.material_item_id,
            DocumentLink.inspection_id == payload.inspection_id,
        )
    )
    if dup is not None:
        raise AuthError(409, "DUPLICATE_LINK", "This document is already linked to that target.")
    db.add(
        DocumentLink(
            org_id=org_id,
            document_id=doc.id,
            batch_id=payload.batch_id,
            material_item_id=payload.material_item_id,
            inspection_id=payload.inspection_id,
        )
    )
    db.commit()
    today_local = factory_today(ctx.organization.timezone)
    return _document_dto(
        db,
        doc,
        today_local=today_local,
        include_details=True,
        can_read_suppliers=("suppliers.read" in ctx.permissions),
    )


@router.get("/inventory/items/{item_id}/documents", response_model=list[DocumentDTO])
def list_item_documents(
    item_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("organization.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[DocumentDTO]:
    """Return directly linked AND inherited batch documents (no duplicate files on disk)."""
    assert ctx.organization is not None
    can_cert = "certificates.read" in ctx.permissions
    can_doc = "documents.read" in ctx.permissions
    if not can_cert and not can_doc:
        raise AuthError(
            403, "FORBIDDEN", "Permission certificates.read or documents.read is required."
        )
    org_id = ctx.organization.id
    can_fin = "financial.read" in ctx.permissions
    can_sup = "suppliers.read" in ctx.permissions
    today_local = factory_today(ctx.organization.timezone)

    item = db.scalar(
        select(MaterialItem).where(MaterialItem.org_id == org_id, MaterialItem.id == item_id)
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")

    direct_ids = list(
        db.scalars(
            select(DocumentLink.document_id).where(
                DocumentLink.org_id == org_id,
                DocumentLink.material_item_id == item.id,
            )
        ).all()
    )
    batch_ids = list(
        db.scalars(
            select(DocumentLink.document_id).where(
                DocumentLink.org_id == org_id,
                DocumentLink.batch_id == item.batch_id,
            )
        ).all()
    )
    seen: set[uuid.UUID] = set()
    results: list[DocumentDTO] = []
    for source_label, ids in (("DIRECT", direct_ids), ("INHERITED_BATCH", batch_ids)):
        if not ids:
            continue
        docs = list(
            db.scalars(
                select(Document)
                .where(Document.org_id == org_id, Document.id.in_(ids))
                .order_by(desc(Document.created_at))
            ).all()
        )
        for d in docs:
            if d.id in seen:
                continue
            if _is_confidential_doc(d) and not can_fin:
                continue
            if d.document_type in CERT_DOCUMENT_TYPES and not can_cert:
                continue
            if d.document_type not in CERT_DOCUMENT_TYPES and not can_doc:
                continue
            seen.add(d.id)
            results.append(
                _document_dto(
                    db,
                    d,
                    today_local=today_local,
                    source=source_label,
                    include_details=True,
                    can_read_suppliers=can_sup,
                )
            )
    return results


# ---------------------------------------------------------------------------
# 5. Non-Conformance Reports (NCR)
# ---------------------------------------------------------------------------


@router.get("/quality/ncrs", response_model=PageResponse[NcrDTO])
def list_ncrs(
    status: str = Query(default=""),
    severity: str = Query(default=""),
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    batch_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    blocks_production: bool | None = Query(default=None),  # noqa: B008
    sample_filter: str = Query(default="all", pattern="^(all|sample|operational)$"),
    search: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("ncr.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> PageResponse[NcrDTO]:
    assert ctx.organization is not None
    q = select(NonConformanceReport).where(NonConformanceReport.org_id == ctx.organization.id)
    if sample_filter == "sample":
        q = q.where(NonConformanceReport.is_demo.is_(True))
    elif sample_filter == "operational":
        q = q.where(NonConformanceReport.is_demo.is_(False))
    if status.strip():
        q = q.where(NonConformanceReport.status == status.strip().upper())
    if severity.strip():
        q = q.where(NonConformanceReport.severity == severity.strip().upper())
    if material_item_id is not None:
        q = q.where(NonConformanceReport.material_item_id == material_item_id)
    if batch_id is not None:
        q = q.where(NonConformanceReport.batch_id == batch_id)
    if blocks_production is not None:
        q = q.where(NonConformanceReport.blocks_production.is_(blocks_production))
    if search.strip():
        pat = f"%{search.strip()}%"
        q = q.where(
            or_(
                NonConformanceReport.code.ilike(pat),
                NonConformanceReport.problem_category.ilike(pat),
                NonConformanceReport.description.ilike(pat),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(
        db.scalars(
            q.order_by(desc(NonConformanceReport.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return PageResponse(
        items=[_ncr_dto(db, n) for n in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/quality/ncrs", response_model=NcrDTO, status_code=201)
def create_ncr(
    payload: CreateNcrRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("ncr.create")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> NcrDTO:
    assert ctx.organization is not None
    org_id = ctx.organization.id
    if payload.material_item_id is not None and not db.scalar(
        select(MaterialItem.id).where(
            MaterialItem.org_id == org_id, MaterialItem.id == payload.material_item_id
        )
    ):
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
    if payload.batch_id is not None and not db.scalar(
        select(MaterialBatch.id).where(
            MaterialBatch.org_id == org_id, MaterialBatch.id == payload.batch_id
        )
    ):
        raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
    if payload.inspection_id is not None and not db.scalar(
        select(Inspection.id).where(
            Inspection.org_id == org_id, Inspection.id == payload.inspection_id
        )
    ):
        raise AuthError(404, "INSPECTION_NOT_FOUND", "Inspection not found.")
    if payload.responsible_user_id is not None:
        from app.models.organization import OrganizationMembership

        if not db.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.org_id == org_id,
                OrganizationMembership.user_id == payload.responsible_user_id,
            )
        ):
            raise AuthError(
                404, "USER_NOT_IN_ORG", "Responsible user does not belong to this organization."
            )

    code = allocate_code(db, org_id=org_id, entity_key="ncr")
    ncr = NonConformanceReport(
        org_id=org_id,
        code=code,
        material_item_id=payload.material_item_id,
        batch_id=payload.batch_id,
        inspection_id=payload.inspection_id,
        problem_category=payload.problem_category.strip(),
        description=payload.description.strip(),
        affected_qty=payload.affected_qty,
        unit=payload.unit.strip() if payload.unit else None,
        severity=payload.severity,
        responsible_user_id=payload.responsible_user_id,
        target_date=payload.target_date,
        disposition_decision=payload.disposition_decision,
        blocks_production=payload.blocks_production,
        status="OPEN",
    )
    db.add(ncr)
    db.flush()
    record_audit_event(
        db,
        action="NCR_CREATED",
        entity_type="ncr",
        org_id=org_id,
        actor_user_id=ctx.user.id,
        entity_id=ncr.id,
        request_id=_req_id(request),
        after_state={
            "code": code,
            "severity": ncr.severity,
            "blocks_production": ncr.blocks_production,
        },
    )
    db.commit()
    return _ncr_dto(db, ncr)


@router.patch("/quality/ncrs/{ncr_id}", response_model=NcrDTO)
def update_ncr(
    ncr_id: uuid.UUID,
    payload: UpdateNcrRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("ncr.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> NcrDTO:
    assert ctx.organization is not None
    ncr = db.scalar(
        select(NonConformanceReport)
        .where(
            NonConformanceReport.org_id == ctx.organization.id,
            NonConformanceReport.id == ncr_id,
        )
        .with_for_update()
    )
    if ncr is None:
        raise AuthError(404, "NCR_NOT_FOUND", "Non-conformance report not found.")
    if ncr.status == "CLOSED":
        raise AuthError(409, "NCR_CLOSED", "Closed NCRs cannot be modified.")
    if ncr.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "NCR was modified by another request.")

    if payload.status is not None:
        ncr.status = payload.status
    if payload.severity is not None:
        ncr.severity = payload.severity
    if payload.responsible_user_id is not None:
        from app.models.organization import OrganizationMembership

        if not db.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.org_id == ctx.organization.id,
                OrganizationMembership.user_id == payload.responsible_user_id,
            )
        ):
            raise AuthError(
                404, "USER_NOT_IN_ORG", "Responsible user does not belong to this organization."
            )
        ncr.responsible_user_id = payload.responsible_user_id
    if payload.corrective_action is not None:
        ncr.corrective_action = payload.corrective_action.strip()
    if payload.target_date is not None:
        ncr.target_date = payload.target_date
    if payload.disposition_decision is not None:
        ncr.disposition_decision = payload.disposition_decision
    if payload.blocks_production is not None:
        ncr.blocks_production = payload.blocks_production
    ncr.version += 1
    record_audit_event(
        db,
        action="NCR_UPDATED",
        entity_type="ncr",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=ncr.id,
        request_id=_req_id(request),
        after_state={"code": ncr.code, "status": ncr.status, "version": ncr.version},
    )
    db.commit()
    return _ncr_dto(db, ncr)


@router.post("/quality/ncrs/{ncr_id}/close", response_model=NcrDTO)
def close_ncr(
    ncr_id: uuid.UUID,
    payload: CloseNcrRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("ncr.close")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> NcrDTO:
    assert ctx.organization is not None
    ncr = db.scalar(
        select(NonConformanceReport)
        .where(
            NonConformanceReport.org_id == ctx.organization.id,
            NonConformanceReport.id == ncr_id,
        )
        .with_for_update()
    )
    if ncr is None:
        raise AuthError(404, "NCR_NOT_FOUND", "Non-conformance report not found.")
    if ncr.status == "CLOSED":
        raise AuthError(409, "NCR_CLOSED", "NCR is already closed.")
    if ncr.version != payload.version:
        raise AuthError(409, "VERSION_CONFLICT", "NCR was modified by another request.")

    ncr.status = "CLOSED"
    ncr.resolution = payload.resolution.strip()
    if payload.disposition_decision is not None:
        ncr.disposition_decision = payload.disposition_decision
    ncr.closed_by_user_id = ctx.user.id
    ncr.closed_at = utc_now()
    ncr.version += 1
    record_audit_event(
        db,
        action="NCR_CLOSED",
        entity_type="ncr",
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        entity_id=ncr.id,
        request_id=_req_id(request),
        after_state={"code": ncr.code, "status": "CLOSED", "resolution": ncr.resolution},
    )
    db.commit()
    return _ncr_dto(db, ncr)
