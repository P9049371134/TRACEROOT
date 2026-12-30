"""Tests for Alembic migration graph and PostgreSQL upgrade/downgrade verification."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_ROOT / "alembic.ini"


def _make_alembic_config(db_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_has_single_head_revision() -> None:
    cfg = _make_alembic_config("postgresql+psycopg://unused:unused@localhost:5432/unused")
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1
    assert heads[0] == "0015_dispatch_fulfillments"


@pytest.mark.integration
def test_alembic_upgrade_and_downgrade_on_live_postgresql(monkeypatch: pytest.MonkeyPatch) -> None:
    from urllib.parse import urlparse, urlunparse

    from sqlalchemy import create_engine, text

    db_url = os.getenv("TEST_DATABASE_URL")
    if not db_url:
        pytest.skip("TEST_DATABASE_URL is not configured; live migration test skipped.")

    # Fail-closed safeguard: ONLY operate on a dedicated disposable database
    parsed = urlparse(db_url)
    source_db = parsed.path.lstrip("/")
    if source_db in {"traceroot", "postgres", ""}:
        raise RuntimeError(f"SAFETY ABORT: Refusing migration test with source DB '{source_db}'.")
    temp_db = "traceroot_mig_check"
    admin_url = urlunparse(parsed._replace(path="/postgres"))
    temp_url = urlunparse(parsed._replace(path=f"/{temp_db}"))

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {temp_db} WITH (FORCE)"))
            conn.execute(text(f"CREATE DATABASE {temp_db}"))
        # Verify actual connected database identity BEFORE running any destructive migration op
        temp_engine = create_engine(temp_url)
        try:
            with temp_engine.connect() as tconn:
                actual_db = tconn.execute(text("SELECT current_database()")).scalar()
                if actual_db != temp_db or actual_db in {"traceroot", "postgres"}:
                    raise RuntimeError(f"SAFETY ABORT: Expected '{temp_db}', got '{actual_db}'.")
        finally:
            temp_engine.dispose()
        monkeypatch.setenv("ENVIRONMENT", "test")
        monkeypatch.setenv("DATABASE_URL", temp_url)
        cfg = _make_alembic_config(temp_url)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    finally:
        with admin_engine.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {temp_db} WITH (FORCE)"))
        admin_engine.dispose()
