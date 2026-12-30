"""REST API routes for Phase 1E.4B Products, Versioned BOMs, Assembly & Component History."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.schemas.assembly import (
    AssemblyVisualizationDTO,
    AssemblyWorkOrderDTO,
    AssignmentHistoryDTO,
    BomAvailabilityResponse,
    BomCompareResponse,
    BomRevisionDTO,
    CancelAssemblyWoRequest,
    CreateAssemblyWorkOrderRequest,
    CreateBomRevisionRequest,
    CreateProductRequest,
    InspectProductInstanceRequest,
    InstallComponentRequest,
    ProductDTO,
    ProductInstanceDTO,
    RemoveComponentRequest,
    ReplaceComponentRequest,
    UpdateBomRevisionRequest,
    UpdateProductRequest,
)
from app.services.assembly_service import (
    approve_assembly_work_order,
    approve_bom_revision,
    archive_product,
    cancel_assembly_work_order,
    check_bom_availability,
    clone_bom_revision,
    compare_bom_revisions,
    create_assembly_work_order,
    create_bom_revision,
    create_product,
    get_assembly_visualization,
    get_product,
    get_product_instance,
    inspect_product_instance,
    install_component,
    list_assembly_work_orders,
    list_assignment_history,
    list_bom_revisions,
    list_product_instances,
    list_products,
    mark_ready_for_dispatch,
    remove_component,
    replace_component,
    update_bom_revision,
    update_product,
)
from app.services.auth_service import AuthError

router = APIRouter(tags=["products-bom-assembly"])


def _req_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


@router.get("/products", response_model=list[ProductDTO])
def list_products_endpoint(
    q: str = Query(default=""),
    include_archived: bool = Query(default=False),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("products.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ProductDTO]:
    assert ctx.organization is not None
    return list_products(
        db,
        org_id=ctx.organization.id,
        q=q,
        include_archived=include_archived,
        sample_filter=sample_filter,
        can_read_customers=("customers.read" in ctx.permissions),
    )


@router.post("/products", response_model=ProductDTO, status_code=201)
def create_product_endpoint(
    payload: CreateProductRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("products.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductDTO:
    assert ctx.organization is not None
    return create_product(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_customers=("customers.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.get("/products/{product_id}", response_model=ProductDTO)
def get_product_endpoint(
    product_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("products.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductDTO:
    assert ctx.organization is not None
    return get_product(
        db,
        org_id=ctx.organization.id,
        product_id=product_id,
        can_read_customers=("customers.read" in ctx.permissions),
    )


@router.put("/products/{product_id}", response_model=ProductDTO)
def update_product_endpoint(
    product_id: uuid.UUID,
    payload: UpdateProductRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("products.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductDTO:
    assert ctx.organization is not None
    return update_product(
        db,
        org_id=ctx.organization.id,
        product_id=product_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_customers=("customers.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/products/{product_id}/archive", response_model=ProductDTO)
def archive_product_endpoint(
    product_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("products.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductDTO:
    assert ctx.organization is not None
    return archive_product(
        db,
        org_id=ctx.organization.id,
        product_id=product_id,
        actor_user_id=ctx.user.id,
        can_read_customers=("customers.read" in ctx.permissions),
        request_id=_req_id(request),
    )


# ---------------------------------------------------------------------------
# Versioned Bill of Materials (BOM)
# ---------------------------------------------------------------------------


@router.get("/boms", response_model=list[BomRevisionDTO])
def list_boms_endpoint(
    product_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("bom.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[BomRevisionDTO]:
    assert ctx.organization is not None
    return list_bom_revisions(
        db, org_id=ctx.organization.id, product_id=product_id, sample_filter=sample_filter
    )


@router.post("/boms", response_model=BomRevisionDTO, status_code=201)
def create_bom_endpoint(
    payload: CreateBomRevisionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("bom.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BomRevisionDTO:
    assert ctx.organization is not None
    return create_bom_revision(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        payload=payload,
        request_id=_req_id(request),
    )


@router.put("/boms/{bom_id}", response_model=BomRevisionDTO)
def update_bom_endpoint(
    bom_id: uuid.UUID,
    payload: UpdateBomRevisionRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("bom.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BomRevisionDTO:
    assert ctx.organization is not None
    return update_bom_revision(
        db,
        org_id=ctx.organization.id,
        bom_id=bom_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        request_id=_req_id(request),
    )


@router.post("/boms/{bom_id}/approve", response_model=BomRevisionDTO)
def approve_bom_endpoint(
    bom_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("bom.approve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BomRevisionDTO:
    assert ctx.organization is not None
    return approve_bom_revision(
        db,
        org_id=ctx.organization.id,
        bom_id=bom_id,
        actor_user_id=ctx.user.id,
        request_id=_req_id(request),
    )


@router.post("/boms/{bom_id}/clone", response_model=BomRevisionDTO, status_code=201)
def clone_bom_endpoint(
    bom_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("bom.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BomRevisionDTO:
    assert ctx.organization is not None
    return clone_bom_revision(
        db,
        org_id=ctx.organization.id,
        bom_id=bom_id,
        actor_user_id=ctx.user.id,
        request_id=_req_id(request),
    )


@router.get("/boms/compare", response_model=BomCompareResponse)
def compare_boms_endpoint(
    bom_a_id: uuid.UUID = Query(...),  # noqa: B008
    bom_b_id: uuid.UUID = Query(...),  # noqa: B008
    ctx: AuthContext = Depends(require_permission("bom.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BomCompareResponse:
    assert ctx.organization is not None
    return compare_bom_revisions(
        db, org_id=ctx.organization.id, bom_a_id=bom_a_id, bom_b_id=bom_b_id
    )


@router.get("/boms/{bom_id}/availability", response_model=BomAvailabilityResponse)
def bom_availability_endpoint(
    bom_id: uuid.UUID,
    target_quantity: int = Query(default=1, ge=1, le=500),
    include_alternatives: bool = Query(default=False),
    ctx: AuthContext = Depends(require_permission("bom.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> BomAvailabilityResponse:
    assert ctx.organization is not None
    return check_bom_availability(
        db,
        org_id=ctx.organization.id,
        bom_id=bom_id,
        target_quantity=target_quantity,
        include_alternatives=include_alternatives,
    )


# ---------------------------------------------------------------------------
# Assembly Work Orders
# ---------------------------------------------------------------------------


@router.get("/assemblies/work-orders", response_model=list[AssemblyWorkOrderDTO])
def list_work_orders_endpoint(
    status: str = Query(default=""),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[AssemblyWorkOrderDTO]:
    assert ctx.organization is not None
    return list_assembly_work_orders(
        db,
        org_id=ctx.organization.id,
        status=status,
        sample_filter=sample_filter,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_customers=("customers.read" in ctx.permissions),
    )


@router.post("/assemblies/work-orders", response_model=AssemblyWorkOrderDTO, status_code=201)
def create_work_order_endpoint(
    payload: CreateAssemblyWorkOrderRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AssemblyWorkOrderDTO:
    assert ctx.organization is not None
    return create_assembly_work_order(
        db,
        org_id=ctx.organization.id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_customers=("customers.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/assemblies/work-orders/{wo_id}/approve", response_model=AssemblyWorkOrderDTO)
def approve_work_order_endpoint(
    wo_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.approve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AssemblyWorkOrderDTO:
    assert ctx.organization is not None
    return approve_assembly_work_order(
        db,
        org_id=ctx.organization.id,
        wo_id=wo_id,
        actor_user_id=ctx.user.id,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_customers=("customers.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/assemblies/work-orders/{wo_id}/cancel", response_model=AssemblyWorkOrderDTO)
def cancel_work_order_endpoint(
    wo_id: uuid.UUID,
    payload: CancelAssemblyWoRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.manage")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AssemblyWorkOrderDTO:
    assert ctx.organization is not None
    return cancel_assembly_work_order(
        db,
        org_id=ctx.organization.id,
        wo_id=wo_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_customers=("customers.read" in ctx.permissions),
        request_id=_req_id(request),
    )


# ---------------------------------------------------------------------------
# Product Instances, Install / Remove / Replace, Inspection & Visualization
# ---------------------------------------------------------------------------


@router.get("/product-instances", response_model=list[ProductInstanceDTO])
def list_instances_endpoint(
    status: str = Query(default=""),
    product_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[ProductInstanceDTO]:
    assert ctx.organization is not None
    return list_product_instances(
        db,
        org_id=ctx.organization.id,
        status=status,
        product_id=product_id,
        sample_filter=sample_filter,
        can_read_financial=("financial.read" in ctx.permissions),
    )


@router.get("/product-instances/{instance_id}", response_model=ProductInstanceDTO)
def get_instance_endpoint(
    instance_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductInstanceDTO:
    assert ctx.organization is not None
    return get_product_instance(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        can_read_financial=("financial.read" in ctx.permissions),
    )


@router.post("/product-instances/{instance_id}/install", response_model=ProductInstanceDTO)
def install_component_endpoint(
    instance_id: uuid.UUID,
    payload: InstallComponentRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.execute")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductInstanceDTO:
    assert ctx.organization is not None
    return install_component(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post(
    "/product-instances/{instance_id}/assignments/{assignment_id}/remove",
    response_model=ProductInstanceDTO,
)
def remove_component_endpoint(
    instance_id: uuid.UUID,
    assignment_id: uuid.UUID,
    payload: RemoveComponentRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.replace")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductInstanceDTO:
    assert ctx.organization is not None
    return remove_component(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        assignment_id=assignment_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post(
    "/product-instances/{instance_id}/assignments/{assignment_id}/replace",
    response_model=ProductInstanceDTO,
)
def replace_component_endpoint(
    instance_id: uuid.UUID,
    assignment_id: uuid.UUID,
    payload: ReplaceComponentRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.replace")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductInstanceDTO:
    assert ctx.organization is not None
    return replace_component(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        assignment_id=assignment_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post("/product-instances/{instance_id}/inspect", response_model=ProductInstanceDTO)
def inspect_instance_endpoint(
    instance_id: uuid.UUID,
    payload: InspectProductInstanceRequest,
    request: Request,
    ctx: AuthContext = Depends(require_permission("quality.inspect")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductInstanceDTO:
    assert ctx.organization is not None
    if payload.decision == "PASS" and "quality.approve" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.approve is required to pass.")
    if payload.decision == "FAIL" and "quality.reject" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission quality.reject is required to fail.")
    return inspect_product_instance(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.post(
    "/product-instances/{instance_id}/ready-for-dispatch", response_model=ProductInstanceDTO
)
def ready_for_dispatch_endpoint(
    instance_id: uuid.UUID,
    request: Request,
    ctx: AuthContext = Depends(require_permission("assemblies.approve")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> ProductInstanceDTO:
    assert ctx.organization is not None
    return mark_ready_for_dispatch(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        actor_user_id=ctx.user.id,
        can_read_financial=("financial.read" in ctx.permissions),
        request_id=_req_id(request),
    )


@router.get(
    "/product-instances/{instance_id}/visualization", response_model=AssemblyVisualizationDTO
)
def visualization_endpoint(
    instance_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> AssemblyVisualizationDTO:
    assert ctx.organization is not None
    return get_assembly_visualization(db, org_id=ctx.organization.id, instance_id=instance_id)


@router.get("/assemblies/history", response_model=list[AssignmentHistoryDTO])
def assignment_history_endpoint(
    instance_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    material_item_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=200, ge=1, le=500),
    ctx: AuthContext = Depends(require_permission("assemblies.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[AssignmentHistoryDTO]:
    assert ctx.organization is not None
    return list_assignment_history(
        db,
        org_id=ctx.organization.id,
        instance_id=instance_id,
        material_item_id=material_item_id,
        limit=limit,
    )
