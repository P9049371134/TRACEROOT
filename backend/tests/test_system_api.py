"""Tests for system endpoints, request IDs, and centralized error handling."""

from __future__ import annotations

import os

import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_health_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "req-health-001"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-health-001"

    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "TRACEROOT 2.0"
    assert data["request_id"] == "req-health-001"
    assert "timestamp_utc" in data


def test_invalid_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "bad header value\n"})
    assert response.status_code == 200
    returned_id = response.headers["X-Request-ID"]
    assert returned_id
    assert "bad header" not in returned_id


def test_version_endpoint_exposes_safe_defaults(client: TestClient) -> None:
    response = client.get("/api/v1/version")
    assert response.status_code == 200

    data = response.json()
    assert data["name"] == "TRACEROOT 2.0"
    assert data["api_version"] == "v1"
    assert data["build_commit"] == "test-sha"
    assert data["business_defaults"] == {
        "currency": "INR",
        "length_unit": "mm",
        "weight_unit": "kg",
        "area_unit": "mm2",
        "display_timezone": "Asia/Kolkata",
        "storage_timezone": "UTC",
    }
    # Ensure no credentials or connection strings leak.
    raw = response.text.lower()
    assert "postgresql" not in raw
    assert "database_url" not in raw
    assert "unused" not in raw


def test_ready_returns_503_when_database_disconnected(client: TestClient) -> None:
    response = client.get("/api/v1/ready")
    assert response.status_code == 503

    data = response.json()
    assert data["status"] == "not_ready"
    assert data["database"]["connected"] is False
    assert data["database"]["migration_status"] == "unknown"
    assert data["reason"] == "PostgreSQL database is unreachable."
    # Never leak password/host/DSN/driver details.
    raw = response.text.lower()
    assert "unused" not in raw
    assert "59999" not in raw
    assert "postgresql://" not in raw
    assert "psycopg" not in raw
    assert "127.0.0.1" not in raw


def test_not_found_uses_standard_error_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    data = response.json()
    assert "error" in data
    assert data["error"]["code"] == "HTTP_404"
    assert data["error"]["request_id"] == response.headers["X-Request-ID"]


def test_unhandled_exception_does_not_leak_stack_trace(app: FastAPI) -> None:
    @app.get("/api/v1/_boom")
    def boom() -> None:
        raise RuntimeError("secret-internal-failure-details")

    with TestClient(app, raise_server_exceptions=False) as local_client:
        response = local_client.get("/api/v1/_boom")

    assert response.status_code == 500
    data = response.json()
    assert data["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "secret-internal-failure-details" not in response.text
    assert "traceback" not in response.text.lower()


@pytest.mark.integration
def test_ready_returns_200_against_live_postgresql() -> None:
    db_url = os.getenv("TEST_DATABASE_URL")
    if not db_url:
        pytest.skip(
            "TEST_DATABASE_URL is not configured; live PostgreSQL integration test skipped."
        )

    live_settings = Settings(environment="test", database_url=db_url)
    live_app = create_app(live_settings)
    with TestClient(live_app) as live_client:
        response = live_client.get("/api/v1/ready")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["database"]["connected"] is True
    assert data["database"]["migration_status"] == "current"
    assert data["database"]["current_revision"] == data["database"]["expected_revision"]
