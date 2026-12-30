"""Environment-based application configuration."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ALLOWED_PG_PREFIXES = (
    "postgresql://",
    "postgresql+psycopg://",
)


class Settings(BaseSettings):
    """Typed runtime configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application identity
    app_name: str = "TRACEROOT 2.0"
    app_version: str = "2.0.0-alpha.1"
    api_v1_prefix: str = "/api/v1"
    environment: Literal["development", "staging", "production", "test"] = "development"
    build_commit: str = "local"
    docs_enabled: bool = True
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # Database (PostgreSQL required; no silent SQLite fallback)
    database_url: str = Field(
        ...,
        description="PostgreSQL connection URL (postgresql+psycopg://user:pass@host:port/db).",
    )
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout_seconds: int = Field(default=10, ge=1, le=120)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=7200)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)

    # Security / CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Server-side sessions, cookies & CSRF
    session_cookie_name: str = "traceroot_session"
    csrf_cookie_name: str = "traceroot_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_cookie_secure: bool = False
    session_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    session_idle_timeout_minutes: int = Field(default=60, ge=5, le=1440)
    session_absolute_timeout_hours: int = Field(default=12, ge=1, le=720)
    login_max_attempts: int = Field(default=5, ge=2, le=50)
    login_window_minutes: int = Field(default=15, ge=1, le=120)
    login_lockout_minutes: int = Field(default=15, ge=1, le=240)
    invitation_ttl_hours: int = Field(default=72, ge=1, le=720)
    password_min_length: int = Field(default=10, ge=8, le=128)

    # Business & localization defaults (Indian MSME manufacturing)
    default_currency: str = "INR"
    default_length_unit: str = "mm"
    default_weight_unit: str = "kg"
    default_area_unit: str = "mm2"
    display_timezone: str = "Asia/Kolkata"
    storage_timezone: str = "UTC"
    reservation_expiry_interval_seconds: int = Field(default=60, ge=0, le=3600)

    # Local-first secure document storage (mounted persistent Docker volume)
    document_storage_path: str = "./data/documents"
    document_max_size_bytes: int = Field(default=15 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)

    # QR / Data Matrix & Public Verification (Phase 1E.3)
    # Public verification is DISABLED by default until explicitly enabled by an admin.
    public_verify_enabled: bool = False
    public_verify_base_url: str = ""
    trusted_legacy_url_origins: str = ""
    scan_anomaly_window_minutes: int = Field(default=10, ge=1, le=1440)
    scan_anomaly_threshold: int = Field(default=15, ge=2, le=500)
    public_verify_rate_limit_per_min: int = Field(default=60, ge=5, le=1000)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DATABASE_URL must not be empty.")
        if not cleaned.startswith(ALLOWED_PG_PREFIXES):
            raise ValueError(
                "DATABASE_URL must use a PostgreSQL scheme "
                "(postgresql+psycopg:// or postgresql://). SQLite fallback is not permitted."
            )
        return cleaned

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        if not cleaned.startswith("/"):
            raise ValueError("API_V1_PREFIX must start with '/'.")
        return cleaned

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [item.strip() for item in self.cors_origins.split(",") if item.strip()]
        if self.environment == "production" and "*" in origins:
            raise ValueError("Wildcard CORS origin '*' is not permitted in production.")
        return origins

    def validate_production_security(self) -> None:
        """Fail fast when insecure cookie/CORS settings are used in production."""
        if self.environment == "production":
            if not self.session_cookie_secure:
                raise ValueError(
                    "SESSION_COOKIE_SECURE must be true in production (HTTPS required)."
                )
            if self.session_cookie_samesite == "none" and not self.session_cookie_secure:
                raise ValueError("SameSite=None requires Secure cookies.")
            _ = self.cors_origin_list


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance loaded from environment."""
    return Settings()
