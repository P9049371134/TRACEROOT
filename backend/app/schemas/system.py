"""Schemas for system liveness, database readiness, and version endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    timestamp_utc: str
    request_id: str


class DatabaseStatus(BaseModel):
    connected: bool
    migration_status: Literal["current", "pending", "not_initialized", "unknown"]
    current_revision: str | None = None
    expected_revision: str | None = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    service: str
    timestamp_utc: str
    request_id: str
    database: DatabaseStatus
    reason: str | None = None


class BusinessDefaults(BaseModel):
    currency: str
    length_unit: str
    weight_unit: str
    area_unit: str
    display_timezone: str
    storage_timezone: str


class VersionResponse(BaseModel):
    name: str
    version: str
    api_version: str
    environment: str
    build_commit: str
    business_defaults: BusinessDefaults
