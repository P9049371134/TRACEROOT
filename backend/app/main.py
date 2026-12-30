"""FastAPI application factory and ASGI entry point."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from app.db.session import build_engine, build_session_factory
from app.services.inventory_tx_service import expire_all_orgs_overdue_reservations

logger = logging.getLogger("traceroot.app")


async def _reservation_expiry_loop(
    session_factory: sessionmaker[Session], interval_seconds: int
) -> None:
    """Periodic multi-worker-safe reservation expiry task (uses SKIP LOCKED + idempotency)."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            expired = await asyncio.to_thread(expire_all_orgs_overdue_reservations, session_factory)
            if expired > 0:
                logger.info(
                    "reservations_auto_expired",
                    extra={"extra_fields": {"expired_count": expired}},
                )
        except Exception:
            logger.exception("reservation_expiry_cycle_failed")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Construct and configure the TRACEROOT 2.0 FastAPI application."""
    app_settings = settings or get_settings()
    app_settings.validate_production_security()
    configure_logging(app_settings.log_level)

    docs_url = "/docs" if app_settings.docs_enabled else None
    redoc_url = "/redoc" if app_settings.docs_enabled else None
    openapi_url = "/openapi.json" if app_settings.docs_enabled else None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
        engine = build_engine(app_settings)
        sf = build_session_factory(engine)
        application.state.db_engine = engine
        application.state.session_factory = sf

        expiry_task: asyncio.Task[None] | None = None
        if app_settings.reservation_expiry_interval_seconds > 0:
            # Startup catch-up for any overdue reservations (safe if DB not yet migrated).
            try:
                caught_up = await asyncio.to_thread(expire_all_orgs_overdue_reservations, sf)
                if caught_up > 0:
                    logger.info(
                        "reservations_startup_expired",
                        extra={"extra_fields": {"expired_count": caught_up}},
                    )
            except Exception:
                logger.warning("reservation_expiry_startup_skipped")
            expiry_task = asyncio.create_task(
                _reservation_expiry_loop(sf, app_settings.reservation_expiry_interval_seconds)
            )

        logger.info(
            "application_started",
            extra={
                "extra_fields": {
                    "version": app_settings.app_version,
                    "environment": app_settings.environment,
                }
            },
        )
        try:
            yield
        finally:
            if expiry_task is not None:
                expiry_task.cancel()
                with suppress(asyncio.CancelledError):
                    await expiry_task
            engine.dispose()
            logger.info("application_stopped")

    application = FastAPI(
        title=app_settings.app_name,
        version=app_settings.app_version,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        lifespan=lifespan,
    )
    application.state.settings = app_settings

    # Middleware runs outer-to-inner; RequestContextMiddleware wraps CORS/routes.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            REQUEST_ID_HEADER,
            app_settings.csrf_header_name,
        ],
        expose_headers=[REQUEST_ID_HEADER],
    )
    application.add_middleware(RequestContextMiddleware)

    register_exception_handlers(application)
    application.include_router(api_v1_router, prefix=app_settings.api_v1_prefix)

    return application


# Use `uvicorn --factory app.main:create_app` to avoid import-time side effects.
