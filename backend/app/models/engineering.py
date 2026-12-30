"""Engineering drawings, immutable DXF revisions, component library & nesting job models."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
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

from app.db.base import (
    AREA_NUMERIC,
    MEASURE_NUMERIC,
    Base,
    OptimisticLockMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class EngineeringDrawing(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Org-scoped engineering drawing header with immutable DXF revisions."""

    __tablename__ = "engineering_drawings"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_eng_drawings_org_code"),
        UniqueConstraint("org_id", "drawing_number", name="uq_eng_drawings_org_number"),
        UniqueConstraint("org_id", "id", name="uq_eng_drawings_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_eng_drawings_org_customer",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(drawing_number) <> ''", name="number_non_empty"),
        CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name="status_valid"),
        Index("ix_eng_drawings_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    drawing_number: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    part_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    current_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class DrawingRevision(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Immutable uploaded DXF revision with separate original file & normalized geometry."""

    __tablename__ = "drawing_revisions"
    __table_args__ = (
        UniqueConstraint("org_id", "id", name="uq_drawing_revs_org_id_id"),
        UniqueConstraint(
            "org_id", "drawing_id", "revision_number", name="uq_drawing_revs_org_dwg_num"
        ),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "drawing_id"],
            ["engineering_drawings.org_id", "engineering_drawings.id"],
            ondelete="RESTRICT",
            name="fk_drawing_revs_org_drawing",
        ),
        ForeignKeyConstraint(["uploaded_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("revision_number >= 1", name="rev_num_positive"),
        CheckConstraint("file_size_bytes >= 0", name="file_size_non_neg"),
        CheckConstraint("length(sha256_checksum) = 64", name="sha256_len"),
        CheckConstraint(
            "approval_status IN ('DRAFT', 'APPROVED', 'SUPERSEDED', 'REJECTED')",
            name="approval_status_valid",
        ),
        Index("ix_drawing_revs_org_drawing", "org_id", "drawing_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    drawing_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    revision_label: Mapped[str] = mapped_column(String(32), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    dxf_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    declared_units: Mapped[str] = mapped_column(String(32), nullable=False, default="unitless")
    effective_units: Mapped[str] = mapped_column(String(32), nullable=False, default="mm")
    unit_scale_to_mm: Mapped[Decimal] = mapped_column(
        Numeric(18, 8), nullable=False, default=Decimal("1")
    )
    conversion_tolerance_mm: Mapped[Decimal] = mapped_column(
        Numeric(10, 5), nullable=False, default=Decimal("0.05")
    )
    layers_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    active_layers_json: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    entities_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    unsupported_entities_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    geometry_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    validation_report_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    bbox_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    net_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    hole_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    cutting_perimeter_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    contour_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pierce_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_valid_for_cutting: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    approval_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    repaired_from_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ComponentDesign(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Reusable engineering component library entry linked to drawings, grades & cutting."""

    __tablename__ = "component_designs"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_component_designs_org_code"),
        UniqueConstraint("org_id", "id", name="uq_component_designs_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "drawing_id"],
            ["engineering_drawings.org_id", "engineering_drawings.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_drawing",
        ),
        ForeignKeyConstraint(
            ["org_id", "drawing_revision_id"],
            ["drawing_revisions.org_id", "drawing_revisions.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_rev",
        ),
        ForeignKeyConstraint(
            ["org_id", "material_grade_id"],
            ["material_grades.org_id", "material_grades.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_grade",
        ),
        ForeignKeyConstraint(
            ["org_id", "customer_id"],
            ["customers.org_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_comp_designs_org_customer",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
        CheckConstraint("thickness_mm IS NULL OR thickness_mm > 0", name="thickness_pos"),
        CheckConstraint("status IN ('ACTIVE', 'ARCHIVED')", name="status_valid"),
        Index("ix_component_designs_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    revision_label: Mapped[str] = mapped_column(
        String(32), nullable=False, default="A", server_default="A"
    )
    drawing_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    drawing_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    shape_type: Mapped[str] = mapped_column(String(32), nullable=False, default="RECTANGLE")
    dimensions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    geometry_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    material_grade_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    thickness_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    net_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    hole_area_mm2: Mapped[Decimal | None] = mapped_column(AREA_NUMERIC, nullable=True)
    cutting_perimeter_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    estimated_weight_kg: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    tolerance_mm: Mapped[Decimal | None] = mapped_column(MEASURE_NUMERIC, nullable=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ACTIVE", server_default="ACTIVE"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class NestingJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Persisted heuristic nesting optimization job and candidate layouts."""

    __tablename__ = "nesting_jobs"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_nesting_jobs_org_code"),
        UniqueConstraint("org_id", "id", name="uq_nesting_jobs_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "cutting_operation_id"],
            ["cutting_operations.org_id", "cutting_operations.id"],
            ondelete="RESTRICT",
            name="fk_nesting_jobs_org_cut_op",
        ),
        ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        CheckConstraint("mode IN ('MANUAL', 'ASSISTED', 'AUTO')", name="mode_valid"),
        CheckConstraint(
            "status IN ('COMPLETED', 'PARTIAL', 'FAILED')", name="status_valid"
        ),
        Index("ix_nesting_jobs_org_status", "org_id", "status"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False, default="AUTO")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="COMPLETED")
    params_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    stock_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    parts_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    candidates_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    selected_candidate_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    best_utilization_pct: Mapped[Decimal | None] = mapped_column(
        Numeric(7, 3), nullable=True
    )
    sheets_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    execution_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cutting_operation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    is_demo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
