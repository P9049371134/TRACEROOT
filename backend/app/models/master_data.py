"""Configurable material grades, warehouses, and storage locations."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OptimisticLockMixin, TimestampMixin, UUIDPrimaryKeyMixin


class MaterialGrade(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Organization-configurable material grade and density master.

    Density is strictly positive and stored in kg/m³. Individual MaterialItems
    snapshot density at creation/calculation time so historical weights stay
    reproducible even if grade reference data is later updated.
    """

    __tablename__ = "material_grades"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_material_grades_org_code"),
        UniqueConstraint("org_id", "id", name="uq_material_grades_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(grade_name) <> ''", name="grade_name_non_empty"),
        CheckConstraint(
            "material_family IN ("
            "'CARBON_STEEL', 'MILD_STEEL', 'STAINLESS_STEEL', 'ALLOY_STEEL', "
            "'ALUMINIUM', 'COPPER', 'BRASS', 'OTHER'"
            ")",
            name="material_family_valid",
        ),
        CheckConstraint("density_kg_m3 > 0", name="density_positive"),
        Index("ix_material_grades_org_family", "org_id", "material_family"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    material_family: Mapped[str] = mapped_column(String(40), nullable=False)
    grade_name: Mapped[str] = mapped_column(String(120), nullable=False)
    specification_standard: Mapped[str | None] = mapped_column(String(120), nullable=True)
    density_kg_m3: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    density_source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Warehouse(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Physical warehouse or yard belonging to an organization."""

    __tablename__ = "warehouses"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_warehouses_org_code"),
        UniqueConstraint("org_id", "id", name="uq_warehouses_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class StorageLocation(UUIDPrimaryKeyMixin, TimestampMixin, OptimisticLockMixin, Base):
    """Rack, bin, yard bay, shop-floor, quarantine, or scrap location inside a warehouse."""

    __tablename__ = "storage_locations"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_storage_locations_org_code"),
        UniqueConstraint("org_id", "id", name="uq_storage_locations_org_id_id"),
        ForeignKeyConstraint(["org_id"], ["organizations.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(
            ["org_id", "warehouse_id"],
            ["warehouses.org_id", "warehouses.id"],
            ondelete="RESTRICT",
            name="fk_storage_locations_org_warehouse",
        ),
        ForeignKeyConstraint(
            ["org_id", "parent_location_id"],
            ["storage_locations.org_id", "storage_locations.id"],
            ondelete="RESTRICT",
            name="fk_storage_locations_org_parent",
        ),
        CheckConstraint("btrim(code) <> ''", name="code_non_empty"),
        CheckConstraint("btrim(name) <> ''", name="name_non_empty"),
        CheckConstraint(
            "parent_location_id IS NULL OR parent_location_id <> id",
            name="no_self_parent",
        ),
        CheckConstraint(
            "location_type IN ("
            "'ZONE', 'RACK', 'BIN', 'YARD', 'SHOP_FLOOR', 'QUARANTINE', 'SCRAP_BAY'"
            ")",
            name="location_type_valid",
        ),
        CheckConstraint(
            "capacity_qty IS NULL OR capacity_qty > 0",
            name="capacity_qty_positive",
        ),
        Index("ix_storage_locations_warehouse", "org_id", "warehouse_id"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_location_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    location_type: Mapped[str] = mapped_column(String(32), nullable=False)
    rack_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    bin_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    capacity_qty: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    capacity_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
