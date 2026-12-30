"""PostgreSQL engine, connection pooling, session management, and readiness checks."""

from __future__ import annotations

import logging
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings

logger = logging.getLogger("traceroot.db")

ALEMBIC_INI_PATH = Path(__file__).resolve().parents[2] / "alembic.ini"


@dataclass(frozen=True)
class DatabaseReadiness:
    """Structured result of live PostgreSQL connectivity and migration check."""

    status: Literal["ready", "not_ready"]
    connected: bool
    migration_status: Literal["current", "pending", "not_initialized", "unknown"]
    current_revision: str | None = None
    expected_revision: str | None = None
    reason: str | None = None


def build_engine(settings: Settings) -> Engine:
    """Create a pooled SQLAlchemy 2.x PostgreSQL engine."""
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout_seconds,
        pool_recycle=settings.db_pool_recycle_seconds,
        connect_args={"connect_timeout": settings.db_connect_timeout_seconds},
        future=True,
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create SQLAlchemy session factory with explicit commit semantics."""
    return sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        class_=Session,
    )


def get_expected_head_revision() -> str | None:
    """Read the head revision ID from local Alembic migration scripts."""
    if not ALEMBIC_INI_PATH.exists():
        return None
    alembic_cfg = Config(str(ALEMBIC_INI_PATH))
    alembic_cfg.set_main_option("script_location", str(ALEMBIC_INI_PATH.parent / "migrations"))
    alembic_cfg.set_main_option("path_separator", "os")
    script = ScriptDirectory.from_config(alembic_cfg)
    return script.get_current_head()


def check_database_readiness(engine: Engine) -> DatabaseReadiness:
    """Verify live PostgreSQL connection and confirm migrations are at head.

    Never exposes connection URLs, credentials, or raw driver stack traces.
    """
    expected_rev = get_expected_head_revision()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            has_alembic_table = bool(
                conn.execute(
                    text(
                        "SELECT EXISTS ("
                        "  SELECT 1 FROM information_schema.tables "
                        "  WHERE table_schema = current_schema() "
                        "  AND table_name = 'alembic_version'"
                        ")"
                    )
                ).scalar()
            )
            if not has_alembic_table:
                return DatabaseReadiness(
                    status="not_ready",
                    connected=True,
                    migration_status="not_initialized",
                    current_revision=None,
                    expected_revision=expected_rev,
                    reason="Database migrations have not been initialized.",
                )

            current_rev = conn.execute(
                text("SELECT version_num FROM alembic_version LIMIT 1")
            ).scalar()
            current_rev_str = str(current_rev) if current_rev is not None else None
    except SQLAlchemyError as exc:
        logger.warning(
            "database_readiness_failed",
            extra={"extra_fields": {"error": type(exc).__name__}},
        )
        return DatabaseReadiness(
            status="not_ready",
            connected=False,
            migration_status="unknown",
            current_revision=None,
            expected_revision=expected_rev,
            reason="PostgreSQL database is unreachable.",
        )

    if current_rev_str is None:
        return DatabaseReadiness(
            status="not_ready",
            connected=True,
            migration_status="not_initialized",
            current_revision=None,
            expected_revision=expected_rev,
            reason="No Alembic migration revision is recorded.",
        )

    if expected_rev is not None and current_rev_str != expected_rev:
        return DatabaseReadiness(
            status="not_ready",
            connected=True,
            migration_status="pending",
            current_revision=current_rev_str,
            expected_revision=expected_rev,
            reason="Database schema migrations are not at the expected revision.",
        )

    return DatabaseReadiness(
        status="ready",
        connected=True,
        migration_status="current",
        current_revision=current_rev_str,
        expected_revision=expected_rev,
    )


def yield_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Provide a request-scoped DB session with rollback on failure and guaranteed close."""
    session = session_factory()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
