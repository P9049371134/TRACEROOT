"""SQLAlchemy 2.x declarative base and reusable architectural mixins.

Phase 1A defines ONLY base conventions and mixins for future domain models.
No manufacturing domain tables are declared in this phase.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, MetaData, Numeric, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Consistent constraint naming convention for reproducible Alembic migrations.
NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

# Standard precision types for Indian MSME manufacturing & INR financials.
MONEY_NUMERIC = Numeric(14, 2)     # INR currency values (up to 999,999,999,999.99)
MEASURE_NUMERIC = Numeric(14, 4)   # mm lengths/thicknesses, generic quantities, m² areas
WEIGHT_NUMERIC = Numeric(18, 6)    # kg weights (preserves 74.34375 kg without rounding loss)
AREA_NUMERIC = Numeric(18, 4)      # mm² engineering surface areas
PERCENT_NUMERIC = Numeric(7, 4)    # utilization/wastage/tax percentages


def utc_now() -> datetime:
    """Return timezone-aware current UTC timestamp."""
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Base declarative class shared by all future ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class UUIDPrimaryKeyMixin:
    """UUID internal primary key (paired with human-readable manufacturing codes)."""

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )


class TenantMixin:
    """Organization-level isolation key for multi-tenant factory readiness."""

    org_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
        index=True,
    )


class TimestampMixin:
    """UTC creation and modification timestamps (displayed in Asia/Kolkata on UI)."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )


class OptimisticLockMixin:
    """Integer row version counter for concurrent inventory/sheet update protection."""

    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
    )


class SoftArchiveMixin:
    """Soft-archive markers preserving genealogy and audit history."""

    is_archived: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
    )
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
