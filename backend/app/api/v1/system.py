"""System health, database readiness, and version endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine

from app.core.config import Settings
from app.db.session import check_database_readiness
from app.schemas.system import (
    BusinessDefaults,
    DatabaseStatus,
    HealthResponse,
    ReadinessResponse,
    VersionResponse,
)

router = APIRouter(tags=["system"])


def _request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


@router.get("/health", response_model=HealthResponse, summary="Application liveness check")
def get_health(request: Request) -> HealthResponse:
    """Return immediate application liveness without hitting external dependencies."""
    settings: Settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        timestamp_utc=datetime.now(UTC).isoformat(),
        request_id=_request_id(request),
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Dependencies not ready"}},
    summary="Database and migration readiness check",
)
def get_readiness(request: Request) -> JSONResponse:
    """Verify PostgreSQL connectivity and confirm Alembic migrations are at head."""
    settings: Settings = request.app.state.settings
    engine: Engine = request.app.state.db_engine
    readiness = check_database_readiness(engine)

    payload = ReadinessResponse(
        status=readiness.status,
        service=settings.app_name,
        timestamp_utc=datetime.now(UTC).isoformat(),
        request_id=_request_id(request),
        database=DatabaseStatus(
            connected=readiness.connected,
            migration_status=readiness.migration_status,
            current_revision=readiness.current_revision,
            expected_revision=readiness.expected_revision,
        ),
        reason=readiness.reason,
    )
    http_status = (
        status.HTTP_200_OK
        if readiness.status == "ready"
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=http_status, content=payload.model_dump())


@router.get("/version", response_model=VersionResponse, summary="Application version and defaults")
def get_version(request: Request) -> VersionResponse:
    """Return safe application version, build metadata, and business defaults."""
    settings: Settings = request.app.state.settings
    return VersionResponse(
        name=settings.app_name,
        version=settings.app_version,
        api_version="v1",
        environment=settings.environment,
        build_commit=settings.build_commit,
        business_defaults=BusinessDefaults(
            currency=settings.default_currency,
            length_unit=settings.default_length_unit,
            weight_unit=settings.default_weight_unit,
            area_unit=settings.default_area_unit,
            display_timezone=settings.display_timezone,
            storage_timezone=settings.storage_timezone,
        ),
    )
