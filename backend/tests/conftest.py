"""Shared test fixtures with fail-closed database isolation safeguard."""

from __future__ import annotations

import os
from collections.abc import Generator
from urllib.parse import urlparse

import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi import FastAPI
from fastapi.testclient import TestClient


def pytest_sessionstart(session: pytest.Session) -> None:
    """Fail closed if TEST_DATABASE_URL points at the live 'traceroot' or 'postgres' DB."""
    del session
    test_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if test_url:
        db_name = urlparse(test_url).path.lstrip("/")
        if db_name in {"traceroot", "postgres", ""}:
            raise pytest.UsageError(
                f"SAFETY ABORT: TEST_DATABASE_URL points to non-disposable database '{db_name}'!"
            )


@pytest.fixture()
def test_settings() -> Settings:
    return Settings(
        environment="test",
        database_url="postgresql+psycopg://traceroot:unused@127.0.0.1:59999/traceroot_missing",
        db_connect_timeout_seconds=1,
        cors_origins="http://localhost:5173",
        build_commit="test-sha",
    )


@pytest.fixture()
def app(test_settings: Settings) -> FastAPI:
    return create_app(test_settings)


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
