"""Tests for environment configuration validation."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from pydantic import ValidationError


def test_rejects_empty_database_url() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL must not be empty"):
        Settings(database_url="   ")


def test_rejects_sqlite_fallback() -> None:
    with pytest.raises(ValidationError, match="SQLite fallback is not permitted"):
        Settings(database_url="sqlite:///./local.db")


def test_accepts_psycopg_postgresql_url() -> None:
    cfg = Settings(
        database_url="postgresql+psycopg://user:pass@localhost:5432/traceroot",
    )
    assert cfg.default_currency == "INR"
    assert cfg.default_length_unit == "mm"
    assert cfg.default_weight_unit == "kg"
    assert cfg.default_area_unit == "mm2"
    assert cfg.display_timezone == "Asia/Kolkata"
    assert cfg.storage_timezone == "UTC"


def test_rejects_wildcard_cors_in_production() -> None:
    cfg = Settings(
        environment="production",
        database_url="postgresql+psycopg://user:pass@localhost:5432/traceroot",
        cors_origins="*",
    )
    with pytest.raises(ValueError, match="Wildcard CORS"):
        _ = cfg.cors_origin_list


def test_rejects_api_prefix_without_leading_slash() -> None:
    with pytest.raises(ValidationError, match="must start with"):
        Settings(
            database_url="postgresql+psycopg://user:pass@localhost:5432/traceroot",
            api_v1_prefix="api/v1",
        )
