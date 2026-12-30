"""Version 1 API router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    analytics,
    assembly,
    auth,
    commercial,
    cutting,
    employees,
    engineering,
    identifiers,
    inventory,
    inventory_ops,
    master_data,
    production,
    quality_docs,
    system,
    traceability,
)

api_v1_router = APIRouter()
api_v1_router.include_router(system.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(employees.router)
api_v1_router.include_router(master_data.router)
api_v1_router.include_router(inventory.router)
api_v1_router.include_router(inventory_ops.router)
api_v1_router.include_router(analytics.router)
api_v1_router.include_router(quality_docs.router)
api_v1_router.include_router(traceability.router)
api_v1_router.include_router(identifiers.router)
api_v1_router.include_router(cutting.router)
api_v1_router.include_router(assembly.router)
api_v1_router.include_router(engineering.router)
api_v1_router.include_router(commercial.router)
api_v1_router.include_router(production.router)
