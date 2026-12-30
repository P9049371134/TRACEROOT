"""Phase 1A baseline migration.

Initializes Alembic revision tracking without creating manufacturing domain tables.
Domain tables are introduced in Phase 1B.

Revision ID: 0001_phase_1a_baseline
Revises:
Create Date: 2026-12-28 17:16:00+00:00
"""
from __future__ import annotations

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "0001_phase_1a_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """No-op baseline establishing revision tracking in alembic_version."""


def downgrade() -> None:
    """No-op baseline downgrade."""
