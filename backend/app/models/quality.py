"""Certificates/documents, inspection templates, append-only inspections & NCR models."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    MEASURE_NUMERIC,
    Base,
    OptimisticLockMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    utc_now,
)
from app.models.enums import VerificationStatus


class InspectionTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Versioned reusable quality inspection criteria template.

    Updates create a new revision so historical inspection records always reference
    the exact criteria and tolerances applied at inspection time.
    """

    __tablename__ = "inspection_templates"
    __table_args__ = (
        UniqueConstraint("org_id", "code", "version_num", name="uq_ins_templates_org_code_ver"),
        UniqueConstraint("org_id", "id", name="uq_ins_templates_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_ins_tpl_org_grade",
        ),
        CheckConstraint("version_num >= 1", name="version_num_positive"),
        Index("ix_ins_templates_org_active", "org_id", "is_active"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version_num: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    material_grade_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    inspection_type: Mapped[str] = mapped_column(String(40), nullable=False, default="INCOMING")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # List of {name, unit, expected, lower_tol, upper_tol, required, inclusive}
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    mandatory_remarks: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Document(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Metadata for MTCs, supplier certificates, invoices, inspection reports & drawings.

    Binary files are NEVER stored as base64 in database rows; storage_ref points
    to org-scoped local persistent file storage served only via authenticated APIs.
    """

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_documents_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "supplier_id"],
            ["suppliers.org_id", "suppliers.id"],
            ondelete="RESTRICT",
            name="fk_documents_org_supplier",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_documents_org_grade",
        ),
        ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["verified_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "superseded_by_id"],
            ["documents.org_id", "documents.id"],
            ondelete="RESTRICT",
            name="fk_documents_org_superseded",
        ),
        CheckConstraint(
            "document_type IN ("
            "'MTC', 'SUPPLIER_CERT', 'MANUFACTURER_CERT', 'CHEMICAL_REPORT', "
            "'MECHANICAL_REPORT', 'INSPECTION_REPORT', 'PURCHASE_INVOICE', "
            "'DELIVERY_CHALLAN', 'ENGINEERING_DRAWING', 'DXF_DRAWING', 'OTHER'"
            ")",
            name="document_type_valid",
        ),
        CheckConstraint(
            "verification_status IN ("
            "'MISSING', 'UPLOADED', 'AWAITING_VERIFICATION', 'PENDING_VERIFICATION', "
            "'VERIFIED', 'REJECTED', 'EXPIRED', 'SUPERSEDED', 'REVOKED'"
            ")",
            name="verification_status_valid",
        ),
        CheckConstraint(
            "file_size_bytes IS NULL OR file_size_bytes >= 0",
            name="file_size_non_neg",
        ),
        CheckConstraint("revision >= 1", name="revision_positive"),
        Index("ix_documents_org_cert_no", "org_id", "certificate_number"),
        Index("ix_documents_org_type_status", "org_id", "document_type", "verification_status"),
        Index("ix_documents_org_checksum", "org_id", "checksum_sha256"),
        Index(
            "ix_docs_org_cert_lower",
            "org_id",
            func.lower(text("certificate_number")),
            postgresql_where=text("certificate_number IS NOT NULL"),
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    certificate_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    document_type: Mapped[str] = mapped_column(String(40), nullable=False)
    issuing_org: Mapped[str | None] = mapped_column(String(200), nullable=True)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    manufacturer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    heat_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    batch_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    material_grade_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    specification: Mapped[str | None] = mapped_column(String(160), nullable=True)

    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    storage_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=VerificationStatus.UPLOADED.value
        if hasattr(VerificationStatus, "UPLOADED")
        else "UPLOADED",
    )
    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_confidential_financial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Manually recorded structured chemical / mechanical properties from supplier MTC
    test_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class Inspection(UUIDPrimaryKeyMixin, Base):
    """Append-only quality inspection record linked to a batch or physical material item."""

    __tablename__ = "inspections"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_inspections_org_code"),
        UniqueConstraint("org_id", "id", name="uq_inspections_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            ondelete="RESTRICT",
            name="fk_inspections_org_batch",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_inspections_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_instance_id"],
            ["product_instances.org_id", "product_instances.id"],
            ondelete="RESTRICT",
            name="fk_inspections_org_product_instance",
        ),
        ForeignKeyConstraint(
            ["org_id", "quarantine_lot_id"],
            ["quarantine_lots.org_id", "quarantine_lots.id"],
            ondelete="RESTRICT",
            name="fk_inspections_org_quarantine",
        ),
        ForeignKeyConstraint(
            ["org_id", "template_id"],
            ["inspection_templates.org_id", "inspection_templates.id"],
            ondelete="RESTRICT",
            name="fk_inspections_org_template",
        ),
        ForeignKeyConstraint(["inspector_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "supersedes_inspection_id"],
            ["inspections.org_id", "inspections.id"],
            ondelete="RESTRICT",
            name="fk_inspections_org_supersedes",
        ),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint(
            "num_nonnulls(batch_id, material_item_id, product_instance_id) = 1",
            name="exactly_one_target",
        ),
        CheckConstraint(
            "supersedes_inspection_id IS NULL OR supersedes_inspection_id <> id",
            name="no_self_supersede",
        ),
        CheckConstraint(
            "inspection_type IN ("
            "'INCOMING', 'VISUAL', 'DIMENSIONAL', 'MATERIAL_VERIFICATION', "
            "'CERTIFICATE_VERIFICATION', 'RETURN_INSPECTION', 'REINSPECTION', "
            "'FINAL_INSPECTION', 'ULTRASONIC', 'MAGNETIC_PARTICLE', 'DYE_PENETRANT', "
            "'HARDNESS', 'CHEMICAL_PMI', 'OTHER'"
            ")",
            name="inspection_type_valid",
        ),
        CheckConstraint(
            "result IN ('PASS', 'CONDITIONAL', 'FAIL', 'PENDING')",
            name="result_valid",
        ),
        Index("ix_inspections_org_item", "org_id", "material_item_id"),
        Index("ix_inspections_org_batch", "org_id", "batch_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    material_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    product_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    quarantine_lot_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    template_version: Mapped[int | None] = mapped_column(Integer, nullable=True)

    inspector_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    inspector_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    inspection_date: Mapped[date] = mapped_column(Date, nullable=False)
    inspection_type: Mapped[str] = mapped_column(String(40), nullable=False)
    result: Mapped[str] = mapped_column(String(24), nullable=False)
    evaluation_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    measurements: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    expected_specs: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    corrective_action_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)

    supersedes_inspection_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class DocumentLink(UUIDPrimaryKeyMixin, Base):
    """Associates a certificate/document with a batch, material item, inspection, or supplier."""

    __tablename__ = "document_links"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "document_id"],
            ["documents.org_id", "documents.id"],
            ondelete="RESTRICT",
            name="fk_doc_links_org_document",
        ),
        ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            ondelete="RESTRICT",
            name="fk_doc_links_org_batch",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_doc_links_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "inspection_id"],
            ["inspections.org_id", "inspections.id"],
            ondelete="RESTRICT",
            name="fk_doc_links_org_inspection",
        ),
        CheckConstraint(
            "num_nonnulls(batch_id, material_item_id, inspection_id) = 1",
            name="exactly_one_target",
        ),
        Index("ix_doc_links_org_document", "org_id", "document_id"),
        Index("ix_doc_links_org_batch", "org_id", "batch_id"),
        Index("ix_doc_links_org_item", "org_id", "material_item_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    material_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class NonConformanceReport(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Non-Conformance Report (NCR) tracking quality issues, holds, actions & closure."""

    __tablename__ = "non_conformance_reports"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_ncr_org_code"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_ncr_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            ondelete="RESTRICT",
            name="fk_ncr_org_batch",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_instance_id"],
            ["product_instances.org_id", "product_instances.id"],
            ondelete="RESTRICT",
            name="fk_ncr_org_product_instance",
        ),
        ForeignKeyConstraint(
            ["org_id", "inspection_id"],
            ["inspections.org_id", "inspections.id"],
            ondelete="RESTRICT",
            name="fk_ncr_org_inspection",
        ),
        ForeignKeyConstraint(["responsible_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["closed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint(
            "affected_qty IS NULL OR affected_qty > 0",
            name="affected_qty_positive",
        ),
        CheckConstraint(
            "severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')",
            name="severity_valid",
        ),
        CheckConstraint(
            "status IN ("
            "'OPEN', 'UNDER_REVIEW', 'CORRECTIVE_ACTION', "
            "'AWAITING_REINSPECTION', 'RESOLVED', 'CLOSED'"
            ")",
            name="status_valid",
        ),
        CheckConstraint(
            "disposition_decision IS NULL OR disposition_decision IN ("
            "'RETURN_TO_SUPPLIER', 'REWORK_REQUIRED', 'REINSPECTION_REQUIRED', "
            "'APPROVED_FOR_SCRAP', 'REMAIN_ON_HOLD'"
            ")",
            name="disposition_valid",
        ),
        Index("ix_ncr_org_status", "org_id", "status"),
        Index("ix_ncr_org_item", "org_id", "material_item_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    product_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    inspection_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    problem_category: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    affected_qty: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="MEDIUM")

    responsible_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    corrective_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    disposition_decision: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    blocks_production: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="OPEN")

    closed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
