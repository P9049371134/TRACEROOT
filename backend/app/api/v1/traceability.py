"""API endpoints for Phase 1E.2 Material Genealogy, Traceability, Timeline, Recall & Exports."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, get_db, require_permission
from app.core.tz import resolve_tz
from app.db.base import utc_now
from app.schemas.traceability import (
    ExplorerCategory,
    GenealogyGraphDTO,
    GenealogyIntegrityReportDTO,
    RecallImpactRequest,
    RecallImpactResponse,
    TimelineEventDTO,
    TraceabilityExplorerResponse,
    TraceabilitySearchResponse,
    TreeNodeDTO,
)
from app.services.auth_service import AuthError
from app.services.export_service import (
    export_csv,
    export_pdf,
    export_xlsx,
    format_local_timestamp,
)
from app.services.genealogy_service import (
    analyse_recall_impact,
    build_factory_network_graph,
    build_genealogy_graph,
    get_material_timeline,
    get_tree_children,
    global_traceability_search,
    list_traceability_explorer,
    run_genealogy_integrity_check,
)
from app.services.graph_export import render_graph_png, render_graph_svg

router = APIRouter(prefix="/traceability", tags=["traceability"])


def _check_direction_permission(ctx: AuthContext, direction: str) -> None:
    if direction == "forward" and "traceability.forward" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission traceability.forward is required.")
    if direction == "reverse" and "traceability.reverse" not in ctx.permissions:
        raise AuthError(403, "FORBIDDEN", "Permission traceability.reverse is required.")
    if direction == "both" and not (
        "traceability.forward" in ctx.permissions or "traceability.reverse" in ctx.permissions
    ):
        raise AuthError(
            403,
            "FORBIDDEN",
            "Permission traceability.forward or traceability.reverse is required.",
        )


@router.get("/explorer", response_model=TraceabilityExplorerResponse)
def explore_traceable_materials(
    category: ExplorerCategory = Query(default="all"),  # noqa: B008
    q: str = Query(default="", max_length=120),
    supplier_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    grade_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    shape: str = Query(default="", max_length=40),
    quality_status: str = Query(default="", max_length=40),
    status: str = Query(default="", max_length=40),
    warehouse_id: uuid.UUID | None = Query(default=None),  # noqa: B008
    date_from: date | None = Query(default=None),  # noqa: B008
    date_to: date | None = Query(default=None),  # noqa: B008
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    ctx: AuthContext = Depends(require_permission("traceability.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TraceabilityExplorerResponse:
    assert ctx.organization is not None
    return list_traceability_explorer(
        db,
        org_id=ctx.organization.id,
        category=category,
        q=q,
        supplier_id=supplier_id,
        grade_id=grade_id,
        shape=shape,
        quality_status=quality_status,
        status=status,
        warehouse_id=warehouse_id,
        date_from=date_from,
        date_to=date_to,
        sample_filter=sample_filter,
        page=page,
        page_size=page_size,
        can_read_assemblies=("assemblies.read" in ctx.permissions),
        can_read_suppliers=("suppliers.read" in ctx.permissions),
    )


@router.get("/network", response_model=GenealogyGraphDTO)
def get_factory_network(
    max_nodes: int = Query(default=100, ge=20, le=200),
    connected_only: bool = Query(default=True),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("traceability.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> GenealogyGraphDTO:
    assert ctx.organization is not None
    return build_factory_network_graph(
        db,
        org_id=ctx.organization.id,
        max_nodes=max_nodes,
        connected_only=connected_only,
        sample_filter=sample_filter,
        can_read_suppliers=("suppliers.read" in ctx.permissions),
        can_read_assemblies=("assemblies.read" in ctx.permissions),
    )


@router.get("/search", response_model=TraceabilitySearchResponse)
def search_traceability(
    q: str = Query(default="", max_length=120),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    limit_per_group: int = Query(default=8, ge=1, le=25),
    ctx: AuthContext = Depends(require_permission("traceability.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> TraceabilitySearchResponse:
    assert ctx.organization is not None
    return global_traceability_search(
        db,
        org_id=ctx.organization.id,
        query=q,
        limit_per_group=limit_per_group,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_certs=("certificates.read" in ctx.permissions),
        can_read_general_docs=("documents.read" in ctx.permissions),
        permissions=ctx.permissions,
        sample_filter=sample_filter,
    )


@router.get("/graph", response_model=GenealogyGraphDTO)
def get_genealogy_graph(
    root_type: Literal["MATERIAL_ITEM", "MATERIAL_BATCH", "PRODUCT", "PRODUCT_INSTANCE"] = Query(
        default="MATERIAL_ITEM"
    ),
    root_id: uuid.UUID = Query(...),  # noqa: B008
    direction: Literal["forward", "reverse", "both"] = Query(default="both"),
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    max_depth: int = Query(default=8, ge=1, le=32),
    max_nodes: int = Query(default=150, ge=10, le=500),
    include_evidence: bool = Query(default=True),
    ctx: AuthContext = Depends(require_permission("traceability.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> GenealogyGraphDTO:
    assert ctx.organization is not None
    _check_direction_permission(ctx, direction)
    return build_genealogy_graph(
        db,
        org_id=ctx.organization.id,
        root_type=root_type,
        root_id=root_id,
        direction=direction,
        max_depth=max_depth,
        max_nodes=max_nodes,
        include_evidence=include_evidence,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_certs=("certificates.read" in ctx.permissions),
        can_read_general_docs=("documents.read" in ctx.permissions),
        can_read_suppliers=("suppliers.read" in ctx.permissions),
        sample_filter=sample_filter,
    )


@router.get("/tree/children", response_model=list[TreeNodeDTO])
def list_tree_children(
    node_type: str = Query(...),
    entity_id: uuid.UUID = Query(...),  # noqa: B008
    ctx: AuthContext = Depends(require_permission("traceability.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[TreeNodeDTO]:
    assert ctx.organization is not None
    _check_direction_permission(ctx, "forward")
    return get_tree_children(
        db,
        org_id=ctx.organization.id,
        node_type=node_type.strip().upper(),
        entity_id=entity_id,
    )


@router.get("/items/{item_id}/timeline", response_model=list[TimelineEventDTO])
def list_item_timeline(
    item_id: uuid.UUID,
    event_type: str = Query(default=""),
    ctx: AuthContext = Depends(require_permission("traceability.read")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[TimelineEventDTO]:
    assert ctx.organization is not None
    return get_material_timeline(
        db,
        org=ctx.organization,
        item_id=item_id,
        event_type_filter=event_type,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_docs=(
            "certificates.read" in ctx.permissions or "documents.read" in ctx.permissions
        ),
    )


@router.post("/recall/analyse", response_model=RecallImpactResponse)
def run_recall_impact_analysis(
    payload: RecallImpactRequest,
    sample_filter: Literal["all", "sample", "operational"] = Query(default="all"),
    ctx: AuthContext = Depends(require_permission("recall.analyse")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> RecallImpactResponse:
    """READ-ONLY recall impact analysis. Never mutates inventory, quality, or supplier data."""
    assert ctx.organization is not None
    return analyse_recall_impact(
        db,
        org_id=ctx.organization.id,
        payload=payload,
        can_read_financial=("financial.read" in ctx.permissions),
        can_read_certs=("certificates.read" in ctx.permissions),
        can_read_general_docs=("documents.read" in ctx.permissions),
        can_read_suppliers=("suppliers.read" in ctx.permissions),
        sample_filter=sample_filter,
    )


@router.get("/integrity", response_model=GenealogyIntegrityReportDTO)
def check_genealogy_integrity(
    ctx: AuthContext = Depends(require_permission("traceability.integrity")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> GenealogyIntegrityReportDTO:
    """Read-only DAG cycle and self-reference diagnostic across the active organization."""
    assert ctx.organization is not None
    return run_genealogy_integrity_check(db, org_id=ctx.organization.id)


@router.get("/reports/{report_type}/export")
def export_traceability_report(
    report_type: Literal["provenance", "forward", "reverse", "timeline", "relationships", "recall"],
    root_type: Literal["MATERIAL_ITEM", "MATERIAL_BATCH", "PRODUCT", "PRODUCT_INSTANCE"] = Query(
        default="MATERIAL_ITEM"
    ),
    root_id: uuid.UUID = Query(...),  # noqa: B008
    fmt: Literal["csv", "xlsx", "pdf", "svg", "png"] = Query(default="csv", alias="format"),
    max_depth: int = Query(default=10, ge=1, le=32),
    ctx: AuthContext = Depends(require_permission("traceability.export")),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    assert ctx.organization is not None
    org = ctx.organization
    tz = resolve_tz(org.timezone or "Asia/Kolkata")
    generated_local = format_local_timestamp(utc_now().astimezone(tz), org.timezone)
    can_fin = "financial.read" in ctx.permissions
    can_certs = "certificates.read" in ctx.permissions
    can_general_docs = "documents.read" in ctx.permissions
    can_docs = can_certs or can_general_docs
    can_sup = "suppliers.read" in ctx.permissions
    if report_type in {"forward", "reverse", "provenance", "relationships"}:
        req_dir = (
            "forward"
            if report_type == "forward"
            else ("reverse" if report_type == "reverse" else "both")
        )
        _check_direction_permission(ctx, req_dir)

    headers: list[str]
    rows: list[list[Any]] = []
    title = f"Traceability — {report_type.title()}"
    filters = f"Root: {root_type} {root_id} | Max depth: {max_depth}"

    if report_type == "timeline":
        if root_type != "MATERIAL_ITEM":
            raise AuthError(
                422, "INVALID_ROOT", "Timeline export requires root_type=MATERIAL_ITEM."
            )
        events = get_material_timeline(
            db, org=org, item_id=root_id, can_read_financial=can_fin, can_read_docs=can_docs
        )
        headers = ["Event Time", "Event Type", "Reference", "Actor", "Qty", "Unit", "Summary"]
        rows = [
            [
                e.timestamp_local,
                e.event_type,
                e.reference_code or "",
                e.actor_name or "System",
                e.quantity or "",
                e.unit or "",
                e.summary,
            ]
            for e in events
        ]
    elif report_type == "recall":
        if "recall.analyse" not in ctx.permissions:
            raise AuthError(403, "FORBIDDEN", "Permission recall.analyse is required.")
        rec_src = "MATERIAL_BATCH" if root_type == "MATERIAL_BATCH" else "MATERIAL_ITEM"
        rec = analyse_recall_impact(
            db,
            org_id=org.id,
            payload=RecallImpactRequest(
                source_type=rec_src, source_id=root_id, max_depth=max_depth
            ),
            can_read_financial=can_fin,
            can_read_docs=can_docs,
            can_read_certs=can_certs,
            can_read_general_docs=can_general_docs,
            can_read_suppliers=can_sup,
        )
        title = f"Recall Impact Report ({rec.source_label})"
        if rec.truncated:
            filters += " | TRUNCATED RESULTS"
        headers = [
            "Material Code",
            "Batch",
            "Heat No",
            "Grade",
            "Impact Class",
            "Depth",
            "Quality",
            "Available",
            "Reserved",
            "Issued",
            "Quarantined",
            "Unit",
        ]
        rows = [
            [
                i.material_code,
                i.batch_code,
                i.heat_number,
                i.grade_name,
                i.impact_class,
                i.depth,
                i.quality_status,
                i.available_qty,
                i.reserved_qty,
                i.issued_qty,
                i.quarantined_qty,
                i.unit,
            ]
            for i in rec.affected_items
        ]
    else:
        direction = (
            "forward"
            if report_type == "forward"
            else ("reverse" if report_type == "reverse" else "both")
        )
        graph = build_genealogy_graph(
            db,
            org_id=org.id,
            root_type=root_type,
            root_id=root_id,
            direction=direction,
            max_depth=max_depth,
            max_nodes=300,
            include_evidence=True,
            can_read_financial=can_fin,
            can_read_docs=can_docs,
            can_read_certs=can_certs,
            can_read_general_docs=can_general_docs,
            can_read_suppliers=can_sup,
        )
        if graph.truncated:
            filters += " | WARNING: TRUNCATED GRAPH"
        if report_type == "relationships":
            headers = ["Source", "Relationship", "Category", "Target", "Depth"]
            rows = [[e.source, e.edge_type, e.category, e.target, e.depth] for e in graph.edges]
        else:
            headers = [
                "Node Type",
                "Code",
                "Label",
                "Grade",
                "Dimensions",
                "Qty",
                "Unit",
                "Quality",
                "Status",
                "Provenance",
            ]
            rows = [
                [
                    n.entity_type,
                    n.label,
                    n.subtitle or "",
                    n.grade_name or "",
                    n.dimensions_label or "",
                    n.quantity or "",
                    n.unit or "",
                    n.quality_status or "",
                    n.stock_status or "",
                    n.provenance_label or "",
                ]
                for n in graph.nodes
            ]

    if fmt in {"svg", "png"}:
        if report_type == "timeline":
            raise AuthError(422, "UNSUPPORTED_FORMAT", "SVG/PNG export applies to graph reports.")
        g_dir = (
            "forward"
            if report_type in {"forward", "recall"}
            else ("reverse" if report_type == "reverse" else "both")
        )
        g_dto = build_genealogy_graph(
            db,
            org_id=org.id,
            root_type=root_type,
            root_id=root_id,
            direction=g_dir,
            max_depth=max_depth,
            max_nodes=250,
            include_evidence=True,
            can_read_financial=can_fin,
            can_read_docs=can_docs,
            can_read_certs=can_certs,
            can_read_general_docs=can_general_docs,
            can_read_suppliers=can_sup,
        )
        if fmt == "svg":
            data = render_graph_svg(
                g_dto, factory_name=org.name, generated_at_local=generated_local
            )
            media = "image/svg+xml"
        else:
            data = render_graph_png(
                g_dto, factory_name=org.name, generated_at_local=generated_local
            )
            media = "image/png"
        return Response(
            content=data,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="traceroot-{report_type}.{fmt}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )

    if fmt == "xlsx":
        data = export_xlsx(
            title=title,
            factory_name=org.name,
            generated_at_local=generated_local,
            filters_summary=filters,
            headers=headers,
            rows=rows,
        )
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif fmt == "pdf":
        data = export_pdf(
            title=title,
            factory_name=org.name,
            generated_at_local=generated_local,
            filters_summary=filters,
            headers=headers,
            rows=rows,
        )
        media = "application/pdf"
    else:
        data = export_csv(
            title=title,
            factory_name=org.name,
            generated_at_local=generated_local,
            filters_summary=filters,
            headers=headers,
            rows=rows,
        )
        media = "text/csv; charset=utf-8"

    filename = f"traceroot-{report_type}.{fmt}"
    return Response(
        content=data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )
