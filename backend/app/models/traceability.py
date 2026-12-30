"""QR/Data Matrix identifiers, scan logs, append-only audit logs, and ID sequences."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utc_now
from app.models.enums import QRCodeFormat, QRStatus


class QRIdentifier(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persistent QR / Data Matrix identifier mapped to exactly one valid target entity.

    Supports legacy `TRACEROOT://MATERIAL/<ID>` payloads, public verification
    tokens (opaque, non-sensitive), revocation, and replacement history.
    """

    __tablename__ = "qr_identifiers"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_qr_identifiers_org_id_id"),
        UniqueConstraint("org_id", "payload", name="uq_qr_identifiers_org_payload"),
        UniqueConstraint("public_token", name="uq_qr_identifiers_public_token"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "batch_id"],
            ["material_batches.org_id", "material_batches.id"],
            ondelete="RESTRICT",
            name="fk_qr_org_batch",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_item_id"],
            ["material_items.org_id", "material_items.id"],
            ondelete="RESTRICT",
            name="fk_qr_org_item",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_id"],
            ["products.org_id", "products.id"],
            ondelete="RESTRICT",
            name="fk_qr_org_product",
        ),
        ForeignKeyConstraint(
            ["org_id", "product_instance_id"],
            ["product_instances.org_id", "product_instances.id"],
            ondelete="RESTRICT",
            name="fk_qr_org_instance",
        ),
        ForeignKeyConstraint(
            ["org_id", "assembly_id"],
            ["assemblies.org_id", "assemblies.id"],
            ondelete="RESTRICT",
            name="fk_qr_org_assembly",
        ),
        ForeignKeyConstraint(
            ["org_id", "replaced_by_id"],
            ["qr_identifiers.org_id", "qr_identifiers.id"],
            ondelete="RESTRICT",
            name="fk_qr_org_replaced_by",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["published_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint(
            "payload_mode IN ('INTERNAL', 'PUBLIC_URL', 'LEGACY')",
            name="payload_mode_valid",
        ),
        CheckConstraint("label_revision >= 1", name="label_revision_positive"),
        CheckConstraint("btrim(payload) <> ''", name="payload_non_empty"),
        CheckConstraint(
            "code_format IN ('QR', 'DATA_MATRIX')",
            name="code_format_valid",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'REVOKED', 'REPLACED')",
            name="status_valid",
        ),
        CheckConstraint(
            "target_type IN ("
            "'MATERIAL_BATCH', 'MATERIAL_ITEM', 'PRODUCT', 'PRODUCT_INSTANCE', 'ASSEMBLY'"
            ")",
            name="target_type_valid",
        ),
        CheckConstraint(
            "num_nonnulls(batch_id, material_item_id, product_id, "
            "product_instance_id, assembly_id) = 1",
            name="exactly_one_target",
        ),
        CheckConstraint(
            "replaced_by_id IS NULL OR replaced_by_id <> id",
            name="no_self_replacement",
        ),
        Index("ix_qr_org_item", "org_id", "material_item_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code_format: Mapped[str] = mapped_column(
        String(24), nullable=False, default=QRCodeFormat.QR.value
    )
    payload: Mapped[str] = mapped_column(String(255), nullable=False)
    legacy_payload: Mapped[str | None] = mapped_column(String(255), nullable=True)
    public_token: Mapped[str | None] = mapped_column(String(128), nullable=True)

    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    material_item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    product_instance_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    assembly_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=QRStatus.ACTIVE.value
    )
    payload_mode: Mapped[str] = mapped_column(
        String(24), nullable=False, default="INTERNAL", server_default="INTERNAL"
    )
    label_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    human_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    is_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    public_display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    public_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class QRScanEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only scan history for traceability and duplicate-scan monitoring."""

    __tablename__ = "qr_scan_events"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "qr_identifier_id"],
            ["qr_identifiers.org_id", "qr_identifiers.id"],
            ondelete="RESTRICT",
            name="fk_qr_scans_org_qr",
        ),
        ForeignKeyConstraint(["scanned_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        Index("ix_qr_scans_org_qr_time", "org_id", "qr_identifier_id", "scanned_at"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    qr_identifier_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    scanned_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    scan_source: Mapped[str] = mapped_column(String(40), nullable=False)
    scan_result: Mapped[str] = mapped_column(
        String(24), nullable=False, default="VALID", server_default="VALID"
    )
    raw_identifier_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_anomaly_flagged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_info: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_public_scan: Mapped[bool] = mapped_column(nullable=False, default=False)
    scanned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class LabelTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Organization-scoped saved industrial label layout template."""

    __tablename__ = "label_templates"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_label_templates_org_code"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("width_mm > 0 AND height_mm > 0", name="dims_positive"),
        CheckConstraint("symbol_size_mm > 0", name="symbol_size_positive"),
        CheckConstraint("code_format IN ('QR', 'DATA_MATRIX')", name="code_format_valid"),
        CheckConstraint("orientation IN ('LANDSCAPE', 'PORTRAIT')", name="orientation_valid"),
        CheckConstraint("font_size_pt > 0", name="font_size_positive"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    template_category: Mapped[str] = mapped_column(
        String(40), nullable=False, default="SHEET", server_default="SHEET"
    )
    code_format: Mapped[str] = mapped_column(
        String(24), nullable=False, default="QR", server_default="QR"
    )
    width_mm: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False)
    height_mm: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False)
    symbol_size_mm: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False)
    margin_mm: Mapped[float] = mapped_column(
        Numeric(8, 2), nullable=False, default=2.0, server_default="2.0"
    )
    font_size_pt: Mapped[float] = mapped_column(
        Numeric(6, 2), nullable=False, default=8.0, server_default="8.0"
    )
    alignment: Mapped[str] = mapped_column(
        String(16), nullable=False, default="LEFT", server_default="LEFT"
    )
    orientation: Mapped[str] = mapped_column(
        String(16), nullable=False, default="LANDSCAPE", server_default="LANDSCAPE"
    )
    show_border: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    fields: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )


class IdentifierExportEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only audit log of printable label, SVG/PNG, bulk & engraving artwork exports."""

    __tablename__ = "identifier_export_events"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "qr_identifier_id"],
            ["qr_identifiers.org_id", "qr_identifiers.id"],
            ondelete="RESTRICT",
            name="fk_id_exports_org_qr",
        ),
        ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("copy_count >= 1", name="copy_count_positive"),
        CheckConstraint(
            "artwork_status IN "
            "('GENERATED', 'DIGITALLY_DECODED', 'PHYSICALLY_MARKED', 'PHYSICALLY_VERIFIED')",
            name="artwork_status_valid",
        ),
        Index("ix_id_exports_org_qr", "org_id", "qr_identifier_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    qr_identifier_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    export_type: Mapped[str] = mapped_column(String(40), nullable=False)
    export_format: Mapped[str] = mapped_column(String(16), nullable=False)
    artwork_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="GENERATED", server_default="GENERATED"
    )
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    label_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    copy_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class AuditLog(UUIDPrimaryKeyMixin, Base):
    """Append-only audit trail. Must never store passwords, tokens, or secrets."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(action) <> ''", name="action_non_empty"),
        CheckConstraint("btrim(entity_type) <> ''", name="entity_type_non_empty"),
        Index("ix_audit_logs_org_entity", "org_id", "entity_type", "entity_id"),
        Index("ix_audit_logs_org_time", "org_id", "created_at"),
    )

    # Nullable to allow anonymous / pre-authentication security events without fake FKs.
    org_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class IdentifierSequence(TimestampMixin, Base):
    """Concurrency-safe organization-scoped sequence counter for manufacturing codes.

    Example prefixes: MAT-000001, BAT-000001, CUT-000001, INS-000001, PRD-000001.
    """

    __tablename__ = "identifier_sequences"
    __table_args__ = (
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(entity_key) <> ''", name="entity_key_non_empty"),
        CheckConstraint("btrim(prefix) <> ''", name="prefix_non_empty"),
        CheckConstraint("next_value >= 1", name="next_value_positive"),
        CheckConstraint("padding >= 1 AND padding <= 12", name="padding_range"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    entity_key: Mapped[str] = mapped_column(String(48), primary_key=True)
    prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    next_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    padding: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
