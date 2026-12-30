"""Authoritative Phase 1E.2 Material Genealogy, Traceability, Timeline & Recall Service.

Uses PostgreSQL recursive CTEs with bounded depth, node limits, path-based cycle guards,
and advisory-lock serialization on writes. NEVER duplicates physical material records
and NEVER silently mutates historical evidence or inventory during read-only recall analysis.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.orm import Session

from app.core.tz import resolve_tz
from app.db.base import utc_now
from app.models.cutting import CuttingInput, CuttingOperation, CuttingOutput
from app.models.inventory_ops import (
    LocationTransfer,
    MaterialReturn,
    QuarantineLot,
    ScrapRecord,
)
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import (
    MaterialBatch,
    MaterialGenealogy,
    MaterialItem,
    StockLedgerEntry,
)
from app.models.organization import Organization, User
from app.models.party import Customer, Supplier
from app.models.product import (
    Assembly,
    AssemblyWorkOrder,
    Product,
    ProductAssignment,
    ProductInstance,
)
from app.models.quality import Document, DocumentLink, Inspection, NonConformanceReport
from app.schemas.traceability import (
    ExplorerCategory,
    ExplorerItemDTO,
    ExplorerSummaryDTO,
    GenealogyGraphDTO,
    GenealogyIntegrityReportDTO,
    GraphEdgeDTO,
    GraphNodeDTO,
    GraphNodeType,
    IntegrityIssueDTO,
    RecallAffectedItemDTO,
    RecallAffectedProductDTO,
    RecallBatchOptionDTO,
    RecallImpactRequest,
    RecallImpactResponse,
    SearchHitDTO,
    TimelineEventDTO,
    TraceabilityExplorerResponse,
    TraceabilitySearchResponse,
    TreeNodeDTO,
)
from app.services.auth_service import AuthError
from app.services.inventory_tx_service import get_effective_quality

ZERO = Decimal("0")

CERT_TYPES = frozenset(
    {
        "MTC",
        "SUPPLIER_CERT",
        "MANUFACTURER_CERT",
        "CHEMICAL_REPORT",
        "MECHANICAL_REPORT",
    }
)


def _node_id(prefix: str, eid: uuid.UUID) -> str:
    return f"{prefix}:{eid}"


def _fmt_dims(item: MaterialItem) -> str | None:
    parts: list[str] = []
    if item.length_mm is not None and item.width_mm is not None:
        parts.append(f"{item.length_mm.normalize():f}×{item.width_mm.normalize():f} mm")
    elif item.diameter_mm is not None:
        if item.inner_diameter_mm is not None:
            parts.append(
                f"Ø{item.diameter_mm.normalize():f}/Ø{item.inner_diameter_mm.normalize():f} mm"
            )
        else:
            parts.append(f"Ø{item.diameter_mm.normalize():f} mm")
    elif item.base_mm is not None and item.height_mm is not None:
        parts.append(f"{item.base_mm.normalize():f}×{item.height_mm.normalize():f} mm")
    if item.thickness_mm is not None:
        parts.append(f"t={item.thickness_mm.normalize():f} mm")
    return " · ".join(parts) if parts else None


def _item_node_type(item: MaterialItem) -> GraphNodeType:
    if item.status == "SCRAPPED" or item.scrapped_qty >= item.original_qty:
        return "SCRAP"
    if item.shape_type == "REUSABLE_REMNANT":
        return "REUSABLE_REMNANT"
    if item.shape_type == "CUT_COMPONENT":
        return "COMPONENT"
    if item.material_category in {"SHEET", "PLATE", "COIL", "BAR", "PIPE"}:
        return "RAW_MATERIAL"
    return "MATERIAL_ITEM"


def _is_confidential_doc(doc: Document) -> bool:
    return doc.is_confidential_financial or doc.document_type == "PURCHASE_INVOICE"


# ---------------------------------------------------------------------------
# 1. Controlled Genealogy Edge Writer (with advisory lock & cycle check)
# ---------------------------------------------------------------------------


def add_genealogy_edge(
    db: Session,
    *,
    org_id: uuid.UUID,
    parent_item_id: uuid.UUID,
    child_item_id: uuid.UUID,
    relationship_type: str,
    cutting_operation_id: uuid.UUID | None = None,
) -> MaterialGenealogy:
    """Create a DAG-safe material genealogy edge (serialized per org via advisory lock)."""
    if parent_item_id == child_item_id:
        raise AuthError(422, "SELF_REFERENCE", "A material cannot be its own parent.")
    if relationship_type not in {"CUT_FROM", "REMNANT_FROM", "SPLIT_FROM"}:
        raise AuthError(422, "INVALID_RELATIONSHIP", f"Unsupported edge type: {relationship_type}")

    parent = db.scalar(
        select(MaterialItem).where(
            MaterialItem.org_id == org_id, MaterialItem.id == parent_item_id
        )
    )
    child = db.scalar(
        select(MaterialItem).where(
            MaterialItem.org_id == org_id, MaterialItem.id == child_item_id
        )
    )
    if parent is None or child is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Parent or child material item not found.")

    if cutting_operation_id is not None:
        op = db.scalar(
            select(CuttingOperation.id).where(
                CuttingOperation.org_id == org_id,
                CuttingOperation.id == cutting_operation_id,
            )
        )
        if op is None:
            raise AuthError(404, "CUTTING_OP_NOT_FOUND", "Cutting operation not found.")

    # Duplicate check
    dup = db.scalar(
        select(MaterialGenealogy.id).where(
            MaterialGenealogy.org_id == org_id,
            MaterialGenealogy.parent_item_id == parent_item_id,
            MaterialGenealogy.child_item_id == child_item_id,
        )
    )
    if dup is not None:
        raise AuthError(409, "DUPLICATE_EDGE", "This genealogy relationship already exists.")

    # Per-org transaction-scoped advisory lock matches trg_genealogy_prevent_cycle
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:oid, 9008))"),
        {"oid": str(org_id)},
    )

    # Check if parent is reachable from child (would create a cycle)
    cycle_row = db.execute(
        text(
            """
            WITH RECURSIVE descendants(item_id, depth, path) AS (
                SELECT g.child_item_id, 1, ARRAY[CAST(:child_id AS uuid), g.child_item_id]
                FROM material_genealogy g
                WHERE g.org_id = CAST(:org_id AS uuid)
                  AND g.parent_item_id = CAST(:child_id AS uuid)
                UNION ALL
                SELECT g.child_item_id, d.depth + 1, d.path || g.child_item_id
                FROM material_genealogy g
                JOIN descendants d ON g.parent_item_id = d.item_id
                WHERE g.org_id = CAST(:org_id AS uuid)
                  AND d.depth < 64
                  AND NOT (g.child_item_id = ANY(d.path))
            )
            SELECT 1 FROM descendants WHERE item_id = CAST(:parent_id AS uuid) LIMIT 1
            """
        ),
        {
            "org_id": str(org_id),
            "parent_id": str(parent_item_id),
            "child_id": str(child_item_id),
        },
    ).first()
    if cycle_row is not None:
        raise AuthError(
            409,
            "GENEALOGY_CYCLE",
            "Adding this relationship would create a circular material genealogy.",
        )

    # Compute generation depth as parent's max ancestor depth + 1
    parent_depth = db.execute(
        text(
            """
            WITH RECURSIVE anc(item_id, depth, path) AS (
                SELECT g.parent_item_id, 1, ARRAY[CAST(:pid AS uuid), g.parent_item_id]
                FROM material_genealogy g
                WHERE g.org_id = CAST(:org_id AS uuid)
                  AND g.child_item_id = CAST(:pid AS uuid)
                UNION ALL
                SELECT g.parent_item_id, a.depth + 1, a.path || g.parent_item_id
                FROM material_genealogy g
                JOIN anc a ON g.child_item_id = a.item_id
                WHERE g.org_id = CAST(:org_id AS uuid)
                  AND a.depth < 64
                  AND NOT (g.parent_item_id = ANY(a.path))
            )
            SELECT COALESCE(MAX(depth), 0) FROM anc
            """
        ),
        {"org_id": str(org_id), "pid": str(parent_item_id)},
    ).scalar()
    edge = MaterialGenealogy(
        org_id=org_id,
        parent_item_id=parent_item_id,
        child_item_id=child_item_id,
        cutting_operation_id=cutting_operation_id,
        relationship_type=relationship_type,
        generation_depth=int(parent_depth or 0) + 1,
    )
    db.add(edge)
    db.flush()
    return edge


# ---------------------------------------------------------------------------
# 2. Bounded Recursive Graph Traversal (Forward / Reverse / Both)
# ---------------------------------------------------------------------------


def _traverse_item_ids(
    db: Session,
    *,
    org_id: uuid.UUID,
    seed_ids: list[uuid.UUID],
    direction: str,
    max_depth: int,
    max_nodes: int,
) -> tuple[dict[uuid.UUID, int], set[uuid.UUID], bool, bool, bool, bool, list[str]]:
    """Return (item_depths, op_ids, truncated, depth_limit_reached, node_limit_reached,
    cycle_detected, incomplete_reasons) using bounded static recursive CTEs.

    Walks to ``max_depth + 1`` purely to detect whether real unvisited nodes exist beyond
    ``max_depth``; naturally terminated branches are NEVER flagged as truncated.
    """
    if not seed_ids:
        return {}, set(), False, False, False, False, []

    db.execute(text("SET LOCAL statement_timeout = '5000ms'"))

    depths: dict[uuid.UUID, int] = {sid: 0 for sid in seed_ids}
    depth_limit_reached = False
    node_limit_reached = False
    cycle_detected = False
    incomplete_reasons: list[str] = []

    def _run_cte(go_forward: bool) -> list[tuple[uuid.UUID, int, bool]]:
        # Cap intermediate row expansion conservatively on dense diamond graphs
        probe_limit = max_nodes + 1
        if go_forward:
            sql = text(
                """
                WITH RECURSIVE walk(item_id, depth, path, is_cycle) AS (
                    SELECT u.id, 0, ARRAY[u.id], false
                    FROM unnest(CAST(:seeds AS uuid[])) AS u(id)
                    UNION ALL
                    SELECT g.child_item_id, w.depth + 1,
                           w.path || g.child_item_id,
                           (g.child_item_id = ANY(w.path))
                    FROM material_genealogy g
                    JOIN walk w ON g.parent_item_id = w.item_id
                    WHERE g.org_id = CAST(:org_id AS uuid)
                      AND NOT w.is_cycle
                      AND w.depth < :probe_depth
                )
                SELECT item_id, MIN(depth) AS min_depth, bool_or(is_cycle) AS any_cycle
                FROM walk
                GROUP BY item_id
                ORDER BY MIN(depth) ASC
                LIMIT :lim
                """
            )
        else:
            sql = text(
                """
                WITH RECURSIVE walk(item_id, depth, path, is_cycle) AS (
                    SELECT u.id, 0, ARRAY[u.id], false
                    FROM unnest(CAST(:seeds AS uuid[])) AS u(id)
                    UNION ALL
                    SELECT g.parent_item_id, w.depth + 1,
                           w.path || g.parent_item_id,
                           (g.parent_item_id = ANY(w.path))
                    FROM material_genealogy g
                    JOIN walk w ON g.child_item_id = w.item_id
                    WHERE g.org_id = CAST(:org_id AS uuid)
                      AND NOT w.is_cycle
                      AND w.depth < :probe_depth
                )
                SELECT item_id, MIN(depth) AS min_depth, bool_or(is_cycle) AS any_cycle
                FROM walk
                GROUP BY item_id
                ORDER BY MIN(depth) ASC
                LIMIT :lim
                """
            )
        rows = db.execute(
            sql,
            {
                "org_id": str(org_id),
                "seeds": [str(s) for s in seed_ids],
                "probe_depth": max_depth + 1,
                "lim": probe_limit,
            },
        ).all()
        return [(r[0], int(r[1]), bool(r[2])) for r in rows]

    for go_fwd in (
        (True,)
        if direction == "forward"
        else ((False,) if direction == "reverse" else (True, False))
    ):
        cte_rows = _run_cte(go_fwd)
        if len(cte_rows) > max_nodes:
            node_limit_reached = True
        for iid, d, cyc in cte_rows:
            if cyc:
                cycle_detected = True
            if d > max_depth:
                depth_limit_reached = True
                continue
            if iid not in depths or d < depths[iid]:
                depths[iid] = d

    if len(depths) > max_nodes:
        sorted_items = sorted(depths.items(), key=lambda kv: (kv[1], str(kv[0])))[:max_nodes]
        depths = dict(sorted_items)
        node_limit_reached = True

    if depth_limit_reached:
        incomplete_reasons.append(f"Additional materials exist beyond max_depth={max_depth}.")
    if node_limit_reached:
        incomplete_reasons.append(f"Graph node limit ({max_nodes}) reached.")
    if cycle_detected:
        incomplete_reasons.append("Pre-existing circular relationship detected and halted.")
    truncated = depth_limit_reached or node_limit_reached

    # Collect cutting operation IDs attached to discovered edges (batched, no N+1)
    op_ids: set[uuid.UUID] = set()
    if depths:
        id_list = list(depths.keys())
        for oid in db.scalars(
            select(MaterialGenealogy.cutting_operation_id).where(
                MaterialGenealogy.org_id == org_id,
                MaterialGenealogy.cutting_operation_id.is_not(None),
                or_(
                    MaterialGenealogy.parent_item_id.in_(id_list),
                    MaterialGenealogy.child_item_id.in_(id_list),
                ),
            )
        ).all():
            if oid is not None:
                op_ids.add(oid)
        for oid in db.scalars(
            select(CuttingInput.cutting_operation_id).where(
                CuttingInput.org_id == org_id,
                CuttingInput.material_item_id.in_(id_list),
            )
        ).all():
            op_ids.add(oid)
        for oid in db.scalars(
            select(CuttingOutput.cutting_operation_id).where(
                CuttingOutput.org_id == org_id,
                CuttingOutput.material_item_id.in_(id_list),
            )
        ).all():
            op_ids.add(oid)

    return (
        depths,
        op_ids,
        truncated,
        depth_limit_reached,
        node_limit_reached,
        cycle_detected,
        incomplete_reasons,
    )


def build_genealogy_graph(
    db: Session,
    *,
    org_id: uuid.UUID,
    root_type: str,
    root_id: uuid.UUID,
    direction: str = "both",
    max_depth: int = 8,
    max_nodes: int = 150,
    include_evidence: bool = True,
    can_read_financial: bool = False,
    can_read_docs: bool = True,
    can_read_certs: bool | None = None,
    can_read_general_docs: bool | None = None,
    can_read_suppliers: bool = True,
    sample_filter: str = "all",
) -> GenealogyGraphDTO:
    """Build a permission-filtered, deduplicated directed genealogy graph from real DB rows."""
    eff_certs = can_read_docs if can_read_certs is None else can_read_certs
    eff_general_docs = can_read_docs if can_read_general_docs is None else can_read_general_docs
    seed_item_ids: list[uuid.UUID] = []
    root_code = ""
    root_node_id = ""
    warnings: list[str] = []

    if root_type == "MATERIAL_ITEM":
        item = db.scalar(
            select(MaterialItem).where(MaterialItem.org_id == org_id, MaterialItem.id == root_id)
        )
        if item is None:
            raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
        seed_item_ids = [item.id]
        root_code = item.code
        root_node_id = _node_id("item", item.id)
    elif root_type == "MATERIAL_BATCH":
        batch = db.scalar(
            select(MaterialBatch).where(
                MaterialBatch.org_id == org_id, MaterialBatch.id == root_id
            )
        )
        if batch is None:
            raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
        seed_item_ids = list(
            db.scalars(
                select(MaterialItem.id).where(
                    MaterialItem.org_id == org_id, MaterialItem.batch_id == batch.id
                )
            ).all()
        )
        root_code = batch.code
        root_node_id = _node_id("batch", batch.id)
    elif root_type == "PRODUCT_INSTANCE":
        inst = db.scalar(
            select(ProductInstance).where(
                ProductInstance.org_id == org_id, ProductInstance.id == root_id
            )
        )
        if inst is None:
            raise AuthError(404, "PRODUCT_NOT_FOUND", "Product instance not found.")
        seed_item_ids = list(
            db.scalars(
                select(ProductAssignment.material_item_id).where(
                    ProductAssignment.org_id == org_id,
                    ProductAssignment.product_instance_id == inst.id,
                )
            ).all()
        )
        root_code = inst.serial_number
        root_node_id = _node_id("product_instance", inst.id)
    elif root_type == "PRODUCT":
        prod = db.scalar(select(Product).where(Product.org_id == org_id, Product.id == root_id))
        if prod is None:
            raise AuthError(404, "PRODUCT_NOT_FOUND", "Product not found.")
        seed_item_ids = list(
            db.scalars(
                select(ProductAssignment.material_item_id).where(
                    ProductAssignment.org_id == org_id, ProductAssignment.product_id == prod.id
                )
            ).all()
        )
        root_code = prod.code
        root_node_id = _node_id("product", prod.id)
    else:
        raise AuthError(422, "UNSUPPORTED_ROOT", f"Unsupported root type: {root_type}")

    (
        depths,
        op_ids,
        truncated,
        depth_limit_reached,
        node_limit_reached,
        cycle_detected,
        incomplete_reasons,
    ) = _traverse_item_ids(
        db,
        org_id=org_id,
        seed_ids=seed_item_ids,
        direction=direction,
        max_depth=max_depth,
        max_nodes=max_nodes,
    )
    warnings.extend(incomplete_reasons)

    nodes_map: dict[str, GraphNodeDTO] = {}
    edges_map: dict[str, GraphEdgeDTO] = {}
    has_multi_input_uncertainty = False

    def _add_node(node: GraphNodeDTO) -> None:
        if node.id not in nodes_map:
            nodes_map[node.id] = node

    def _add_edge(edge: GraphEdgeDTO) -> None:
        if edge.id not in edges_map:
            edges_map[edge.id] = edge

    item_ids = list(depths.keys())
    items_by_id: dict[uuid.UUID, MaterialItem] = {}
    batches_by_id: dict[uuid.UUID, MaterialBatch] = {}
    grades_by_id: dict[uuid.UUID, MaterialGrade] = {}
    suppliers_by_id: dict[uuid.UUID, Supplier] = {}

    if item_ids:
        iq = select(MaterialItem).where(
            MaterialItem.org_id == org_id, MaterialItem.id.in_(item_ids)
        )
        if sample_filter == "sample":
            iq = iq.where(MaterialItem.is_demo.is_(True))
        elif sample_filter == "operational":
            iq = iq.where(MaterialItem.is_demo.is_(False))
        item_rows = list(db.scalars(iq).all())
        items_by_id = {i.id: i for i in item_rows}
        batch_ids = {i.batch_id for i in item_rows}
        if root_type == "MATERIAL_BATCH":
            batch_ids.add(root_id)
        if batch_ids:
            batches_by_id = {
                b.id: b
                for b in db.scalars(
                    select(MaterialBatch).where(
                        MaterialBatch.org_id == org_id, MaterialBatch.id.in_(batch_ids)
                    )
                ).all()
            }
        grade_ids = {i.material_grade_id for i in item_rows} | {
            b.material_grade_id for b in batches_by_id.values()
        }
        if grade_ids:
            grades_by_id = {
                g.id: g
                for g in db.scalars(
                    select(MaterialGrade).where(
                        MaterialGrade.org_id == org_id, MaterialGrade.id.in_(grade_ids)
                    )
                ).all()
            }
        sup_ids = {b.supplier_id for b in batches_by_id.values() if b.supplier_id is not None}
        if sup_ids:
            suppliers_by_id = {
                s.id: s
                for s in db.scalars(
                    select(Supplier).where(Supplier.org_id == org_id, Supplier.id.in_(sup_ids))
                ).all()
            }

    # Add Batch & Supplier nodes (upstream provenance — NO financial fields!)
    for batch in batches_by_id.values():
        b_nid = _node_id("batch", batch.id)
        grade = grades_by_id.get(batch.material_grade_id)
        _add_node(
            GraphNodeDTO(
                id=b_nid,
                entity_type="MATERIAL_BATCH",
                entity_id=batch.id,
                label=batch.code,
                subtitle=f"Heat: {batch.heat_number}",
                grade_name=grade.grade_name if grade else None,
                quantity=str(batch.original_quantity),
                unit=batch.unit,
                quality_status=batch.quality_disposition,
                is_root=(b_nid == root_node_id),
                route_href=f"/inventory/batches/{batch.id}",
                metadata={
                    "heat_number": batch.heat_number,
                    "received_date": batch.received_date.isoformat(),
                },
            )
        )
        if batch.supplier_id and batch.supplier_id in suppliers_by_id and can_read_suppliers:
            sup = suppliers_by_id[batch.supplier_id]
            s_nid = _node_id("supplier", sup.id)
            _add_node(
                GraphNodeDTO(
                    id=s_nid,
                    entity_type="SUPPLIER",
                    entity_id=sup.id,
                    label=sup.code,
                    subtitle=sup.company_name,
                    route_href="/suppliers",
                )
            )
            _add_edge(
                GraphEdgeDTO(
                    id=f"e:sup:{batch.id}:{sup.id}",
                    source=s_nid,
                    target=b_nid,
                    edge_type="SUPPLIED_BY",
                    category="RECEIPT",
                    label="SUPPLIED",
                )
            )

    # Add Material Item nodes & RECEIVED_IN_BATCH edges
    for iid, item in items_by_id.items():
        i_nid = _node_id("item", iid)
        batch = batches_by_id.get(item.batch_id)
        grade = grades_by_id.get(item.material_grade_id)
        eff_q = get_effective_quality(item, batch)[0] if batch else item.quality_disposition
        _add_node(
            GraphNodeDTO(
                id=i_nid,
                entity_type=_item_node_type(item),
                entity_id=item.id,
                label=item.code,
                subtitle=item.description[:48],
                shape_type=item.shape_type,
                grade_name=grade.grade_name if grade else None,
                dimensions_label=_fmt_dims(item),
                quantity=str(item.available_qty),
                unit=item.unit,
                quality_status=eff_q,
                stock_status=item.status,
                is_root=(i_nid == root_node_id),
                route_href=f"/inventory/items/{item.id}",
                metadata={
                    "tracking_mode": item.tracking_mode,
                    "original_qty": str(item.original_qty),
                    "reserved_qty": str(item.reserved_qty),
                    "issued_qty": str(item.issued_qty),
                    "quarantined_qty": str(item.quarantined_qty),
                    "rejected_qty": str(item.rejected_qty),
                    "scrapped_qty": str(item.scrapped_qty),
                    "consumed_qty": str(item.consumed_by_cutting_qty),
                    "depth": depths.get(iid, 0),
                },
            )
        )
        if batch:
            _add_edge(
                GraphEdgeDTO(
                    id=f"e:rec:{batch.id}:{item.id}",
                    source=_node_id("batch", batch.id),
                    target=i_nid,
                    edge_type="RECEIVED_IN_BATCH",
                    category="RECEIPT",
                    label="RECEIVED",
                    depth=depths.get(iid, 0),
                )
            )

    # Transformation edges from material_genealogy
    if item_ids:
        g_edges = list(
            db.scalars(
                select(MaterialGenealogy).where(
                    MaterialGenealogy.org_id == org_id,
                    MaterialGenealogy.parent_item_id.in_(item_ids),
                    MaterialGenealogy.child_item_id.in_(item_ids),
                )
            ).all()
        )
        for ge in g_edges:
            etype = "REMNANT_OF" if ge.relationship_type == "REMNANT_FROM" else "DERIVED_FROM"
            _add_edge(
                GraphEdgeDTO(
                    id=f"e:gen:{ge.id}",
                    source=_node_id("item", ge.parent_item_id),
                    target=_node_id("item", ge.child_item_id),
                    edge_type=etype,
                    category="TRANSFORMATION",
                    label=ge.relationship_type.replace("_", " "),
                    depth=ge.generation_depth,
                )
            )

    # Cutting operations & multi-input provenance check
    if op_ids:
        ops = list(
            db.scalars(
                select(CuttingOperation).where(
                    CuttingOperation.org_id == org_id, CuttingOperation.id.in_(op_ids)
                )
            ).all()
        )
        inputs_by_op: dict[uuid.UUID, list[CuttingInput]] = {}
        for cin in db.scalars(
            select(CuttingInput).where(
                CuttingInput.org_id == org_id, CuttingInput.cutting_operation_id.in_(op_ids)
            )
        ).all():
            inputs_by_op.setdefault(cin.cutting_operation_id, []).append(cin)
        outputs_by_op: dict[uuid.UUID, list[CuttingOutput]] = {}
        for cout in db.scalars(
            select(CuttingOutput).where(
                CuttingOutput.org_id == org_id, CuttingOutput.cutting_operation_id.in_(op_ids)
            )
        ).all():
            outputs_by_op.setdefault(cout.cutting_operation_id, []).append(cout)

        for op in ops:
            o_nid = _node_id("op", op.id)
            op_inputs = inputs_by_op.get(op.id, [])
            if len(op_inputs) > 1:
                has_multi_input_uncertainty = True
                warnings.append(
                    f"Operation {op.code} consumed {len(op_inputs)} input materials; "
                    "exact child-to-single-parent provenance cannot be guaranteed."
                )
            _add_node(
                GraphNodeDTO(
                    id=o_nid,
                    entity_type="CUTTING_OPERATION",
                    entity_id=op.id,
                    label=op.code,
                    subtitle=f"{op.cutting_method} ({op.status})",
                    stock_status=op.status,
                )
            )
            for cin in op_inputs:
                if cin.material_item_id in items_by_id:
                    _add_edge(
                        GraphEdgeDTO(
                            id=f"e:cin:{cin.id}",
                            source=_node_id("item", cin.material_item_id),
                            target=o_nid,
                            edge_type="CONSUMED_BY",
                            category="TRANSFORMATION",
                            label=f"IN {cin.consumed_qty.normalize():f} {cin.unit}",
                        )
                    )
            for cout in outputs_by_op.get(op.id, []):
                if cout.material_item_id and cout.material_item_id in items_by_id:
                    _add_edge(
                        GraphEdgeDTO(
                            id=f"e:cout:{cout.id}",
                            source=o_nid,
                            target=_node_id("item", cout.material_item_id),
                            edge_type="PRODUCED_BY",
                            category="TRANSFORMATION",
                            label=cout.output_class.replace("_", " "),
                        )
                    )

    # Product assignments (current & historical)
    if item_ids:
        asgs = list(
            db.scalars(
                select(ProductAssignment).where(
                    ProductAssignment.org_id == org_id,
                    ProductAssignment.material_item_id.in_(item_ids),
                )
            ).all()
        )
        prod_ids = {a.product_id for a in asgs}
        inst_ids = {a.product_instance_id for a in asgs if a.product_instance_id is not None}
        products_by_id = (
            {
                p.id: p
                for p in db.scalars(
                    select(Product).where(Product.org_id == org_id, Product.id.in_(prod_ids))
                ).all()
            }
            if prod_ids
            else {}
        )
        inst_sn_by_id = (
            {
                pi.id: pi.serial_number
                for pi in db.scalars(
                    select(ProductInstance).where(
                        ProductInstance.org_id == org_id, ProductInstance.id.in_(inst_ids)
                    )
                ).all()
            }
            if inst_ids
            else {}
        )
        for a in asgs:
            prod = products_by_id.get(a.product_id)
            if prod is None:
                continue
            sn_label = (
                inst_sn_by_id.get(a.product_instance_id)
                if a.product_instance_id is not None
                else None
            )
            if a.product_instance_id is not None:
                p_nid = _node_id("product_instance", a.product_instance_id)
                _add_node(
                    GraphNodeDTO(
                        id=p_nid,
                        entity_type="PRODUCT_INSTANCE",
                        entity_id=a.product_instance_id,
                        label=sn_label or prod.code,
                        subtitle=f"{prod.code} — {prod.name}",
                        stock_status=prod.status,
                        is_root=(p_nid == root_node_id),
                        route_href=f"/manufacturing/assemblies?instanceId={a.product_instance_id}",
                    )
                )
            else:
                p_nid = _node_id("product", prod.id)
                _add_node(
                    GraphNodeDTO(
                        id=p_nid,
                        entity_type="PRODUCT",
                        entity_id=prod.id,
                        label=prod.code,
                        subtitle=prod.name,
                        stock_status=prod.status,
                        is_root=(p_nid == root_node_id),
                        route_href="/manufacturing/finished-products",
                    )
                )
            etype = "REMOVED_FROM" if a.status == "REMOVED" else "INSTALLED_IN"
            _add_edge(
                GraphEdgeDTO(
                    id=f"e:asg:{a.id}",
                    source=_node_id("item", a.material_item_id),
                    target=p_nid,
                    edge_type=etype,
                    category="ASSEMBLY",
                    label=f"{a.status} ({a.position_label})",
                )
            )

    # Supporting evidence (optional, permission-filtered!)
    if include_evidence and item_ids:
        batch_id_list = list(batches_by_id.keys())
        # Inspections
        ins_conds: list[Any] = [Inspection.material_item_id.in_(item_ids)]
        if batch_id_list:
            ins_conds.append(Inspection.batch_id.in_(batch_id_list))
        ins_rows = list(
            db.scalars(
                select(Inspection).where(
                    Inspection.org_id == org_id,
                    or_(*ins_conds),
                )
            ).all()
        )
        for ins in ins_rows:
            in_nid = _node_id("ins", ins.id)
            _add_node(
                GraphNodeDTO(
                    id=in_nid,
                    entity_type="INSPECTION",
                    entity_id=ins.id,
                    label=ins.code,
                    subtitle=f"{ins.inspection_type} ({ins.inspection_date.isoformat()})",
                    quality_status=ins.result,
                    route_href="/inspections",
                )
            )
            target_nid = (
                _node_id("item", ins.material_item_id)
                if ins.material_item_id
                else (_node_id("batch", ins.batch_id) if ins.batch_id else "")
            )
            if target_nid:
                _add_edge(
                    GraphEdgeDTO(
                        id=f"e:ins:{ins.id}",
                        source=target_nid,
                        target=in_nid,
                        edge_type="INSPECTED_BY",
                        category="QUALITY",
                        label=ins.result,
                    )
                )

        # NCRs
        ncr_conds: list[Any] = [NonConformanceReport.material_item_id.in_(item_ids)]
        if batch_id_list:
            ncr_conds.append(NonConformanceReport.batch_id.in_(batch_id_list))
        ncr_rows = list(
            db.scalars(
                select(NonConformanceReport).where(
                    NonConformanceReport.org_id == org_id,
                    or_(*ncr_conds),
                )
            ).all()
        )
        for ncr in ncr_rows:
            n_nid = _node_id("ncr", ncr.id)
            _add_node(
                GraphNodeDTO(
                    id=n_nid,
                    entity_type="NCR",
                    entity_id=ncr.id,
                    label=ncr.code,
                    subtitle=ncr.problem_category,
                    quality_status=ncr.severity,
                    stock_status=ncr.status,
                    route_href="/quality/ncrs",
                )
            )
            target_nid = (
                _node_id("item", ncr.material_item_id)
                if ncr.material_item_id
                else (_node_id("batch", ncr.batch_id) if ncr.batch_id else "")
            )
            if target_nid:
                _add_edge(
                    GraphEdgeDTO(
                        id=f"e:ncr:{ncr.id}",
                        source=target_nid,
                        target=n_nid,
                        edge_type="AFFECTED_BY_NCR",
                        category="QUALITY",
                        label=ncr.severity,
                    )
                )

        # Certificates & documents (strictly respects cert vs doc & financial gating!)
        if eff_certs or eff_general_docs:
            ins_ids = [i.id for i in ins_rows]
            dl_conds: list[Any] = [DocumentLink.material_item_id.in_(item_ids)]
            if batch_id_list:
                dl_conds.append(DocumentLink.batch_id.in_(batch_id_list))
            if ins_ids:
                dl_conds.append(DocumentLink.inspection_id.in_(ins_ids))
            d_links = list(
                db.scalars(
                    select(DocumentLink).where(
                        DocumentLink.org_id == org_id,
                        or_(*dl_conds),
                    )
                ).all()
            )
            doc_ids = {dl.document_id for dl in d_links}
            if doc_ids:
                docs = {
                    d.id: d
                    for d in db.scalars(
                        select(Document).where(Document.org_id == org_id, Document.id.in_(doc_ids))
                    ).all()
                }
                for dl in d_links:
                    doc = docs.get(dl.document_id)
                    if doc is None:
                        continue
                    if _is_confidential_doc(doc) and not can_read_financial:
                        continue
                    if doc.document_type in CERT_TYPES and not eff_certs:
                        continue
                    if doc.document_type not in CERT_TYPES and not eff_general_docs:
                        continue
                    d_nid = _node_id("doc", doc.id)
                    if dl.inspection_id is not None:
                        prov = "HISTORICAL_INSPECTION_EVIDENCE"
                        src_nid = _node_id("ins", dl.inspection_id)
                    elif dl.material_item_id is not None:
                        prov = "DIRECT"
                        src_nid = _node_id("item", dl.material_item_id)
                    elif dl.batch_id is not None:
                        prov = "INHERITED_BATCH"
                        src_nid = _node_id("batch", dl.batch_id)
                    else:
                        continue
                    _add_node(
                        GraphNodeDTO(
                            id=d_nid,
                            entity_type="CERTIFICATE",
                            entity_id=doc.id,
                            label=doc.code or doc.certificate_number or "DOC",
                            subtitle=f"{doc.document_type} v{doc.revision}",
                            quality_status=doc.verification_status,
                            provenance_label=prov,
                            route_href="/quality/certificates"
                            if doc.document_type in CERT_TYPES
                            else "/quality/documents",
                            metadata={
                                "revision": doc.revision,
                                "checksum_sha256": doc.checksum_sha256,
                                "verification_status": doc.verification_status,
                                "provenance": prov,
                            },
                        )
                    )
                    _add_edge(
                        GraphEdgeDTO(
                            id=f"e:doc:{dl.id}",
                            source=src_nid,
                            target=d_nid,
                            edge_type="CERTIFIED_BY",
                            category="EVIDENCE",
                            label=f"v{doc.revision} ({prov.replace('_', ' ')})",
                        )
                    )

    return GenealogyGraphDTO(
        root_entity_type=root_type,
        root_entity_id=root_id,
        root_code=root_code,
        direction=direction,
        max_depth=max_depth,
        node_limit=max_nodes,
        truncated=truncated,
        depth_limit_reached=depth_limit_reached,
        node_limit_reached=node_limit_reached,
        cycle_detected=cycle_detected,
        has_multi_input_uncertainty=has_multi_input_uncertainty,
        incomplete_reasons=incomplete_reasons,
        warnings=warnings,
        nodes=list(nodes_map.values()),
        edges=list(edges_map.values()),
    )


# ---------------------------------------------------------------------------
# 3. Lazy Tree Expansion & Chronological Manufacturing Timeline
# ---------------------------------------------------------------------------


def get_tree_children(
    db: Session,
    *,
    org_id: uuid.UUID,
    node_type: str,
    entity_id: uuid.UUID,
) -> list[TreeNodeDTO]:
    children: list[TreeNodeDTO] = []
    if node_type == "MATERIAL_BATCH":
        items = list(
            db.scalars(
                select(MaterialItem)
                .where(MaterialItem.org_id == org_id, MaterialItem.batch_id == entity_id)
                .order_by(MaterialItem.code.asc())
            ).all()
        )
        for it in items:
            has_kids = bool(
                db.scalar(
                    select(MaterialGenealogy.id).where(
                        MaterialGenealogy.org_id == org_id,
                        MaterialGenealogy.parent_item_id == it.id,
                    )
                )
            )
            children.append(
                TreeNodeDTO(
                    id=_node_id("item", it.id),
                    entity_type=_item_node_type(it),
                    entity_id=it.id,
                    code=it.code,
                    label=it.description,
                    relationship_label="RECEIVED IN BATCH",
                    quality_status=it.quality_disposition,
                    stock_status=it.status,
                    quantity=str(it.available_qty),
                    unit=it.unit,
                    has_children=has_kids,
                    route_href=f"/inventory/items/{it.id}",
                )
            )
    elif node_type in {"MATERIAL_ITEM", "RAW_MATERIAL", "COMPONENT", "REUSABLE_REMNANT"}:
        rows = db.execute(
            select(MaterialGenealogy, MaterialItem)
            .join(MaterialItem, MaterialItem.id == MaterialGenealogy.child_item_id)
            .where(
                MaterialGenealogy.org_id == org_id,
                MaterialGenealogy.parent_item_id == entity_id,
            )
            .order_by(MaterialItem.code.asc())
        ).all()
        for ge, it in rows:
            has_kids = bool(
                db.scalar(
                    select(MaterialGenealogy.id).where(
                        MaterialGenealogy.org_id == org_id,
                        MaterialGenealogy.parent_item_id == it.id,
                    )
                )
            )
            children.append(
                TreeNodeDTO(
                    id=_node_id("item", it.id),
                    entity_type=_item_node_type(it),
                    entity_id=it.id,
                    code=it.code,
                    label=it.description,
                    relationship_label=ge.relationship_type.replace("_", " "),
                    quality_status=it.quality_disposition,
                    stock_status=it.status,
                    quantity=str(it.available_qty),
                    unit=it.unit,
                    has_children=has_kids,
                    route_href=f"/inventory/items/{it.id}",
                )
            )
    return children


def get_material_timeline(
    db: Session,
    *,
    org: Organization,
    item_id: uuid.UUID,
    event_type_filter: str = "",
    can_read_financial: bool = False,
    can_read_docs: bool = True,
) -> list[TimelineEventDTO]:
    """Chronological manufacturing timeline with real timestamps in the factory timezone."""
    org_id = org.id
    tz = resolve_tz(org.timezone or "Asia/Kolkata")
    item = db.scalar(
        select(MaterialItem).where(MaterialItem.org_id == org_id, MaterialItem.id == item_id)
    )
    if item is None:
        raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")

    user_cache: dict[uuid.UUID, str] = {}

    def _uname(uid: uuid.UUID | None) -> str | None:
        if uid is None:
            return None
        if uid not in user_cache:
            user_cache[uid] = db.scalar(select(User.full_name).where(User.id == uid)) or "Unknown"
        return user_cache[uid]

    def _fmt_local(dt: Any) -> str:
        return f"{dt.astimezone(tz).strftime('%d %b %Y, %H:%M:%S')} ({org.timezone})"

    events: list[TimelineEventDTO] = []

    for e in db.scalars(
        select(StockLedgerEntry).where(
            StockLedgerEntry.org_id == org_id, StockLedgerEntry.material_item_id == item.id
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(e.id),
                event_type=f"STOCK_{e.reason}",
                timestamp_utc=e.created_at.isoformat(),
                timestamp_local=_fmt_local(e.created_at),
                actor_name=_uname(e.actor_user_id),
                reference_code=e.operation_type,
                quantity=str(e.quantity),
                unit=e.unit,
                summary=f"{e.source_bucket} → {e.destination_bucket}"
                + (f": {e.notes}" if e.notes else ""),
                entity_type="STOCK_LEDGER",
                entity_id=e.id,
            )
        )

    for trf in db.scalars(
        select(LocationTransfer).where(
            LocationTransfer.org_id == org_id, LocationTransfer.material_item_id == item.id
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(trf.id),
                event_type="TRANSFER",
                timestamp_utc=trf.transferred_at.isoformat(),
                timestamp_local=_fmt_local(trf.transferred_at),
                actor_name=_uname(trf.transferred_by_user_id),
                reference_code=trf.code,
                quantity=str(trf.quantity),
                unit=trf.unit,
                summary=f"Location transfer ({trf.status}): {trf.reason}",
                entity_type="TRANSFER",
                entity_id=trf.id,
            )
        )

    for ins in db.scalars(
        select(Inspection).where(
            Inspection.org_id == org_id,
            or_(Inspection.material_item_id == item.id, Inspection.batch_id == item.batch_id),
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(ins.id),
                event_type="INSPECTION",
                timestamp_utc=ins.recorded_at.isoformat(),
                timestamp_local=_fmt_local(ins.recorded_at),
                actor_name=ins.inspector_name or _uname(ins.inspector_user_id),
                reference_code=ins.code,
                summary=f"{ins.inspection_type} — {ins.result}"
                + (f": {ins.remarks}" if ins.remarks else ""),
                entity_type="INSPECTION",
                entity_id=ins.id,
            )
        )

    for ql in db.scalars(
        select(QuarantineLot).where(
            QuarantineLot.org_id == org_id, QuarantineLot.material_item_id == item.id
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(ql.id),
                event_type="QUARANTINE",
                timestamp_utc=ql.created_at.isoformat(),
                timestamp_local=_fmt_local(ql.created_at),
                actor_name=_uname(ql.resolved_by_user_id),
                reference_code=ql.code,
                quantity=str(ql.original_qty),
                unit=ql.unit,
                summary=f"Quarantine {ql.status}: {ql.reason}",
                entity_type="QUARANTINE",
                entity_id=ql.id,
            )
        )

    for ncr in db.scalars(
        select(NonConformanceReport).where(
            NonConformanceReport.org_id == org_id,
            or_(
                NonConformanceReport.material_item_id == item.id,
                NonConformanceReport.batch_id == item.batch_id,
            ),
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(ncr.id),
                event_type="NCR",
                timestamp_utc=ncr.created_at.isoformat(),
                timestamp_local=_fmt_local(ncr.created_at),
                actor_name=_uname(ncr.responsible_user_id),
                reference_code=ncr.code,
                quantity=str(ncr.affected_qty) if ncr.affected_qty is not None else None,
                unit=ncr.unit,
                summary=f"NCR ({ncr.severity}, {ncr.status}): {ncr.problem_category}",
                entity_type="NCR",
                entity_id=ncr.id,
            )
        )

    if can_read_docs:
        d_ids = list(
            db.scalars(
                select(DocumentLink.document_id).where(
                    DocumentLink.org_id == org_id,
                    or_(
                        DocumentLink.material_item_id == item.id,
                        DocumentLink.batch_id == item.batch_id,
                    ),
                )
            ).all()
        )
        if d_ids:
            for d in db.scalars(
                select(Document).where(Document.org_id == org_id, Document.id.in_(d_ids))
            ).all():
                if _is_confidential_doc(d) and not can_read_financial:
                    continue
                if d.uploaded_at:
                    events.append(
                        TimelineEventDTO(
                            event_id=f"{d.id}:up",
                            event_type="CERTIFICATE_UPLOAD",
                            timestamp_utc=d.uploaded_at.isoformat(),
                            timestamp_local=_fmt_local(d.uploaded_at),
                            actor_name=_uname(d.uploaded_by_user_id),
                            reference_code=d.code or d.certificate_number,
                            summary=(
                                f"Uploaded {d.document_type} v{d.revision} "
                                f"({d.original_filename})"
                            ),
                            entity_type="CERTIFICATE",
                            entity_id=d.id,
                        )
                    )
                if d.verified_at:
                    events.append(
                        TimelineEventDTO(
                            event_id=f"{d.id}:ver",
                            event_type="CERTIFICATE_VERIFY",
                            timestamp_utc=d.verified_at.isoformat(),
                            timestamp_local=_fmt_local(d.verified_at),
                            actor_name=_uname(d.verified_by_user_id),
                            reference_code=d.code or d.certificate_number,
                            summary=f"Certificate {d.verification_status} (v{d.revision})",
                            entity_type="CERTIFICATE",
                            entity_id=d.id,
                        )
                    )

    for asg in db.scalars(
        select(ProductAssignment).where(
            ProductAssignment.org_id == org_id, ProductAssignment.material_item_id == item.id
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(asg.id),
                event_type="ASSEMBLY_ASSIGNMENT",
                timestamp_utc=(asg.installed_at or asg.assigned_at).isoformat(),
                timestamp_local=_fmt_local(asg.installed_at or asg.assigned_at),
                actor_name=_uname(asg.assigned_by_user_id),
                reference_code=asg.position_label,
                quantity=str(asg.quantity),
                unit=asg.unit,
                summary=f"Product assignment {asg.status} ({asg.position_label})",
                entity_type="PRODUCT_ASSIGNMENT",
                entity_id=asg.id,
            )
        )

    for r in db.scalars(
        select(MaterialReturn).where(
            MaterialReturn.org_id == org_id, MaterialReturn.material_item_id == item.id
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(r.id),
                event_type="RETURN",
                timestamp_utc=r.returned_at.isoformat(),
                timestamp_local=_fmt_local(r.returned_at),
                actor_name=_uname(r.returned_by_user_id),
                reference_code=r.code,
                quantity=str(r.quantity),
                unit=r.unit,
                summary=f"Returned ({r.condition}): {r.reason}",
                entity_type="RETURN",
                entity_id=r.id,
            )
        )

    for s in db.scalars(
        select(ScrapRecord).where(
            ScrapRecord.org_id == org_id, ScrapRecord.material_item_id == item.id
        )
    ).all():
        events.append(
            TimelineEventDTO(
                event_id=str(s.id),
                event_type="SCRAP",
                timestamp_utc=s.scrapped_at.isoformat(),
                timestamp_local=_fmt_local(s.scrapped_at),
                actor_name=_uname(s.scrapped_by_user_id),
                reference_code=s.code,
                quantity=str(s.quantity),
                unit=s.unit,
                summary=f"Scrap ({s.reason_code}): {s.remarks}",
                entity_type="SCRAP",
                entity_id=s.id,
            )
        )

    # Sort descending chronologically
    events.sort(key=lambda ev: ev.timestamp_utc, reverse=True)
    if event_type_filter.strip():
        et = event_type_filter.strip().upper()
        events = [e for e in events if et in e.event_type.upper()]
    return events


# ---------------------------------------------------------------------------
# 4. Global Traceability Search (org-isolated & permission-filtered)
# ---------------------------------------------------------------------------


def global_traceability_search(
    db: Session,
    *,
    org_id: uuid.UUID,
    query: str,
    limit_per_group: int = 8,
    can_read_financial: bool = False,
    can_read_docs: bool = True,
    can_read_certs: bool | None = None,
    can_read_general_docs: bool | None = None,
    permissions: frozenset[str] | None = None,
    sample_filter: str = "all",
) -> TraceabilitySearchResponse:
    term = query.strip()
    if not term:
        return TraceabilitySearchResponse(query="", total_hits=0, groups={})
    pat = f"%{term}%"
    groups: dict[str, list[SearchHitDTO]] = {}
    eff_certs = can_read_docs if can_read_certs is None else can_read_certs
    eff_general_docs = can_read_docs if can_read_general_docs is None else can_read_general_docs

    def _has(perm: str) -> bool:
        return True if permissions is None else perm in permissions

    want_demo: bool | None = (
        True if sample_filter == "sample" else (False if sample_filter == "operational" else None)
    )

    if _has("inventory.read") or _has("materials.read"):
        iq = select(MaterialItem).where(
            MaterialItem.org_id == org_id,
            or_(
                MaterialItem.code.ilike(pat),
                MaterialItem.legacy_code.ilike(pat),
                MaterialItem.description.ilike(pat),
            ),
        )
        if want_demo is not None:
            iq = iq.where(MaterialItem.is_demo.is_(want_demo))
        items = list(db.scalars(iq.order_by(MaterialItem.code.asc()).limit(limit_per_group)).all())
    else:
        items = []
    if items:
        groups["materials"] = [
            SearchHitDTO(
                entity_type="MATERIAL_ITEM",
                entity_id=i.id,
                code=i.code,
                title=i.description,
                subtitle=f"{i.shape_type} · Avail {i.available_qty} {i.unit}"
                + (f" · Legacy {i.legacy_code}" if i.legacy_code else ""),
                status=i.quality_disposition,
                route_href=f"/traceability?rootType=MATERIAL_ITEM&rootId={i.id}",
            )
            for i in items
        ]

    if _has("inventory.read"):
        bq = select(MaterialBatch).where(
            MaterialBatch.org_id == org_id,
            or_(
                MaterialBatch.code.ilike(pat),
                MaterialBatch.heat_number.ilike(pat),
                MaterialBatch.supplier_lot_number.ilike(pat),
            ),
        )
        if want_demo is not None:
            bq = bq.where(MaterialBatch.is_demo.is_(want_demo))
        batches = list(
            db.scalars(bq.order_by(desc(MaterialBatch.received_date)).limit(limit_per_group)).all()
        )
    else:
        batches = []
    if batches:
        groups["batches"] = [
            SearchHitDTO(
                entity_type="MATERIAL_BATCH",
                entity_id=b.id,
                code=b.code,
                title=f"Heat: {b.heat_number}",
                subtitle=f"Received {b.received_date.isoformat()}"
                + (f" · Lot {b.supplier_lot_number}" if b.supplier_lot_number else ""),
                status=b.quality_disposition,
                route_href=f"/traceability?rootType=MATERIAL_BATCH&rootId={b.id}",
            )
            for b in batches
        ]

    if _has("quality.read"):
        ins_rows = list(
            db.scalars(
                select(Inspection)
                .where(Inspection.org_id == org_id, Inspection.code.ilike(pat))
                .limit(limit_per_group)
            ).all()
        )
    else:
        ins_rows = []
    if ins_rows:
        groups["inspections"] = [
            SearchHitDTO(
                entity_type="INSPECTION",
                entity_id=i.id,
                code=i.code,
                title=f"{i.inspection_type} Inspection",
                subtitle=i.inspection_date.isoformat(),
                status=i.result,
                route_href="/inspections",
            )
            for i in ins_rows
        ]

    if eff_certs or eff_general_docs:
        dq = select(Document).where(
            Document.org_id == org_id,
            or_(
                Document.code.ilike(pat),
                Document.certificate_number.ilike(pat),
                Document.heat_number.ilike(pat),
            ),
        )
        if not eff_certs:
            dq = dq.where(Document.document_type.notin_(CERT_TYPES))
        if not eff_general_docs:
            dq = dq.where(Document.document_type.in_(CERT_TYPES))
        if want_demo is not None:
            dq = dq.where(Document.is_demo.is_(want_demo))
        if not can_read_financial:
            dq = dq.where(
                Document.is_confidential_financial.is_(False),
                Document.document_type != "PURCHASE_INVOICE",
            )
        docs = list(db.scalars(dq.limit(limit_per_group)).all())
        if docs:
            groups["certificates"] = [
                SearchHitDTO(
                    entity_type="CERTIFICATE",
                    entity_id=d.id,
                    code=d.code or d.certificate_number or "DOC",
                    title=f"{d.document_type} v{d.revision}",
                    subtitle=d.certificate_number or d.original_filename,
                    status=d.verification_status,
                    route_href="/quality/certificates"
                    if d.document_type in CERT_TYPES
                    else "/quality/documents",
                )
                for d in docs
            ]

    if _has("ncr.read"):
        nq = select(NonConformanceReport).where(
            NonConformanceReport.org_id == org_id,
            or_(
                NonConformanceReport.code.ilike(pat),
                NonConformanceReport.problem_category.ilike(pat),
            ),
        )
        if want_demo is not None:
            nq = nq.where(NonConformanceReport.is_demo.is_(want_demo))
        ncrs = list(db.scalars(nq.limit(limit_per_group)).all())
    else:
        ncrs = []
    if ncrs:
        groups["ncrs"] = [
            SearchHitDTO(
                entity_type="NCR",
                entity_id=n.id,
                code=n.code,
                title=n.problem_category,
                subtitle=n.severity,
                status=n.status,
                route_href="/quality/ncrs",
            )
            for n in ncrs
        ]

    if _has("cutting.read"):
        oq = select(CuttingOperation).where(
            CuttingOperation.org_id == org_id, CuttingOperation.code.ilike(pat)
        )
        if want_demo is not None:
            oq = oq.where(CuttingOperation.is_demo.is_(want_demo))
        ops = list(db.scalars(oq.limit(limit_per_group)).all())
    else:
        ops = []
    if ops:
        groups["cutting_operations"] = [
            SearchHitDTO(
                entity_type="CUTTING_OPERATION",
                entity_id=o.id,
                code=o.code,
                title=f"{o.cutting_method} Cutting",
                subtitle=o.title or o.production_ref,
                status=o.status,
                route_href=f"/manufacturing/cutting/{o.id}",
            )
            for o in ops
        ]

    if _has("products.read"):
        pq = select(Product).where(
            Product.org_id == org_id,
            or_(Product.code.ilike(pat), Product.name.ilike(pat)),
        )
        if want_demo is not None:
            pq = pq.where(Product.is_demo.is_(want_demo))
        prods = list(db.scalars(pq.limit(limit_per_group)).all())
    else:
        prods = []
    if prods:
        groups["products"] = [
            SearchHitDTO(
                entity_type="PRODUCT",
                entity_id=p.id,
                code=p.code,
                title=p.name,
                subtitle=p.product_type,
                status=p.status,
                route_href=f"/traceability?rootType=PRODUCT&rootId={p.id}",
            )
            for p in prods
        ]

    if _has("assemblies.read"):
        piq = select(ProductInstance).where(
            ProductInstance.org_id == org_id,
            ProductInstance.serial_number.ilike(pat),
        )
        if want_demo is not None:
            piq = piq.where(ProductInstance.is_demo.is_(want_demo))
        insts = list(db.scalars(piq.limit(limit_per_group)).all())
    else:
        insts = []
    if insts:
        groups["product_instances"] = [
            SearchHitDTO(
                entity_type="PRODUCT_INSTANCE",
                entity_id=pi.id,
                code=pi.serial_number,
                title=f"Serial {pi.serial_number}",
                subtitle=pi.status,
                status=pi.quality_disposition,
                route_href=f"/traceability?rootType=PRODUCT_INSTANCE&rootId={pi.id}",
            )
            for pi in insts
        ]

    if _has("assemblies.read"):
        aq = select(Assembly).where(
            Assembly.org_id == org_id,
            or_(Assembly.code.ilike(pat), Assembly.name.ilike(pat)),
        )
        if want_demo is not None:
            aq = aq.where(Assembly.is_demo.is_(want_demo))
        asms = list(db.scalars(aq.limit(limit_per_group)).all())
    else:
        asms = []
    if asms:
        groups["assemblies"] = [
            SearchHitDTO(
                entity_type="ASSEMBLY",
                entity_id=a.id,
                code=a.code,
                title=a.name,
                subtitle=f"Rev {a.revision}",
                route_href="/manufacturing/work-orders",
            )
            for a in asms
        ]

    if _has("assemblies.read"):
        woq = select(AssemblyWorkOrder).where(
            AssemblyWorkOrder.org_id == org_id,
            or_(
                AssemblyWorkOrder.code.ilike(pat),
                AssemblyWorkOrder.production_ref.ilike(pat),
            ),
        )
        wos = list(db.scalars(woq.limit(limit_per_group)).all())
        if wos:
            groups["work_orders"] = [
                SearchHitDTO(
                    entity_type="WORK_ORDER",
                    entity_id=w.id,
                    code=w.code,
                    title=w.production_ref or f"Work Order {w.code}",
                    subtitle=f"{w.completed_quantity}/{w.target_quantity} completed",
                    status=w.status,
                    route_href="/manufacturing/work-orders",
                )
                for w in wos
            ]

    if _has("suppliers.read"):
        sups = list(
            db.scalars(
                select(Supplier)
                .where(
                    Supplier.org_id == org_id,
                    or_(Supplier.code.ilike(pat), Supplier.company_name.ilike(pat)),
                )
                .limit(limit_per_group)
            ).all()
        )
        if sups:
            groups["suppliers"] = [
                SearchHitDTO(
                    entity_type="SUPPLIER",
                    entity_id=s.id,
                    code=s.code,
                    title=s.company_name,
                    subtitle=s.city or s.contact_person,
                    status="ACTIVE" if s.is_active else "INACTIVE",
                    route_href="/suppliers",
                )
                for s in sups
            ]

    if _has("customers.read"):
        custs = list(
            db.scalars(
                select(Customer)
                .where(
                    Customer.org_id == org_id,
                    or_(Customer.code.ilike(pat), Customer.company_name.ilike(pat)),
                )
                .limit(limit_per_group)
            ).all()
        )
        if custs:
            groups["customers"] = [
                SearchHitDTO(
                    entity_type="CUSTOMER",
                    entity_id=c.id,
                    code=c.code,
                    title=c.company_name,
                    subtitle=c.city or c.contact_person,
                    status="ACTIVE" if c.is_active else "INACTIVE",
                    route_href="/customers",
                )
                for c in custs
            ]

    total = sum(len(v) for v in groups.values())
    return TraceabilitySearchResponse(query=term, total_hits=total, groups=groups)


# ---------------------------------------------------------------------------
# 5. READ-ONLY Recall Impact Analysis (handles heat-number ambiguity!)
# ---------------------------------------------------------------------------


def analyse_recall_impact(
    db: Session,
    *,
    org_id: uuid.UUID,
    payload: RecallImpactRequest,
    can_read_financial: bool = False,
    can_read_docs: bool = True,
    can_read_certs: bool | None = None,
    can_read_general_docs: bool | None = None,
    can_read_suppliers: bool = True,
    sample_filter: str = "all",
) -> RecallImpactResponse:
    eff_certs = can_read_docs if can_read_certs is None else can_read_certs
    eff_general_docs = can_read_docs if can_read_general_docs is None else can_read_general_docs
    seed_item_ids: list[uuid.UUID] = []
    warnings: list[str] = []
    matching_batches: list[RecallBatchOptionDTO] = []
    ambiguous = False
    source_label = ""
    graph_root_type = "MATERIAL_ITEM"
    graph_root_id: uuid.UUID | None = None

    if payload.source_type == "HEAT_NUMBER":
        heat = (payload.source_value or "").strip()
        if not heat:
            raise AuthError(422, "HEAT_REQUIRED", "Enter a heat number to analyse.")
        source_label = f"Heat Number: {heat}"
        batches = list(
            db.scalars(
                select(MaterialBatch).where(
                    MaterialBatch.org_id == org_id,
                    func.lower(MaterialBatch.heat_number) == heat.lower(),
                )
            ).all()
        )
        if not batches:
            raise AuthError(404, "HEAT_NOT_FOUND", f"No batches found for heat number '{heat}'.")
        for b in batches:
            sup_name = (
                db.scalar(select(Supplier.company_name).where(Supplier.id == b.supplier_id))
                if (b.supplier_id and can_read_suppliers)
                else None
            )
            g_name = db.scalar(
                select(MaterialGrade.grade_name).where(MaterialGrade.id == b.material_grade_id)
            )
            matching_batches.append(
                RecallBatchOptionDTO(
                    batch_id=b.id,
                    batch_code=b.code,
                    heat_number=b.heat_number,
                    supplier_id=b.supplier_id,
                    supplier_name=sup_name,
                    grade_name=g_name or "",
                    received_date=b.received_date.isoformat(),
                )
            )
        distinct_suppliers = {b.supplier_id for b in batches}
        if len(batches) > 1 and payload.selected_batch_id is None:
            ambiguous = True
            if len(distinct_suppliers) > 1:
                warnings.append(
                    f"Heat number '{heat}' exists across {len(distinct_suppliers)} "
                    "different suppliers. "
                    "Select the specific batch below — identical heat numbers across suppliers "
                    "are NOT assumed to be the same material."
                )
            else:
                warnings.append(
                    f"Heat number '{heat}' matches {len(batches)} batches. Select a specific batch."
                )
            return RecallImpactResponse(
                source_type=payload.source_type,
                source_label=source_label,
                ambiguous_heat_number=True,
                matching_batches=matching_batches,
                warnings=warnings,
                summary_counts={
                    "matching_batches": len(batches),
                    "affected_items": 0,
                    "affected_products": 0,
                },
                stock_totals_by_unit={},
                affected_items=[],
                affected_products=[],
                quality_records=[],
            )
        chosen = (
            next((b for b in batches if b.id == payload.selected_batch_id), None)
            if payload.selected_batch_id
            else batches[0]
        )
        if chosen is None:
            raise AuthError(
                404, "BATCH_NOT_FOUND", "Selected batch does not match this heat number."
            )
        seed_item_ids = list(
            db.scalars(
                select(MaterialItem.id).where(
                    MaterialItem.org_id == org_id, MaterialItem.batch_id == chosen.id
                )
            ).all()
        )
        graph_root_type = "MATERIAL_BATCH"
        graph_root_id = chosen.id
        source_label = f"Heat {chosen.heat_number} ({chosen.code})"

    elif payload.source_type == "MATERIAL_BATCH":
        if payload.source_id is None:
            raise AuthError(422, "SOURCE_ID_REQUIRED", "Select a material batch.")
        b_opt = db.scalar(
            select(MaterialBatch).where(
                MaterialBatch.org_id == org_id, MaterialBatch.id == payload.source_id
            )
        )
        if b_opt is None:
            raise AuthError(404, "BATCH_NOT_FOUND", "Material batch not found.")
        seed_item_ids = list(
            db.scalars(
                select(MaterialItem.id).where(
                    MaterialItem.org_id == org_id, MaterialItem.batch_id == b_opt.id
                )
            ).all()
        )
        source_label = f"Batch {b_opt.code} (Heat {b_opt.heat_number})"
        graph_root_type = "MATERIAL_BATCH"
        graph_root_id = b_opt.id

    elif payload.source_type == "MATERIAL_ITEM":
        if payload.source_id is None:
            raise AuthError(422, "SOURCE_ID_REQUIRED", "Select a material item.")
        it = db.scalar(
            select(MaterialItem).where(
                MaterialItem.org_id == org_id, MaterialItem.id == payload.source_id
            )
        )
        if it is None:
            raise AuthError(404, "MATERIAL_NOT_FOUND", "Material item not found.")
        seed_item_ids = [it.id]
        source_label = f"Material {it.code}"
        graph_root_type = "MATERIAL_ITEM"
        graph_root_id = it.id

    elif payload.source_type == "CERTIFICATE":
        if payload.source_id is None:
            raise AuthError(422, "SOURCE_ID_REQUIRED", "Select a certificate.")
        doc = db.scalar(
            select(Document).where(Document.org_id == org_id, Document.id == payload.source_id)
        )
        if doc is None:
            raise AuthError(404, "DOCUMENT_NOT_FOUND", "Certificate not found.")
        if _is_confidential_doc(doc) and not can_read_financial:
            raise AuthError(403, "FORBIDDEN", "Permission financial.read is required.")
        source_label = f"Certificate {doc.code or doc.certificate_number}"
        d_links = list(
            db.scalars(
                select(DocumentLink).where(
                    DocumentLink.org_id == org_id, DocumentLink.document_id == doc.id
                )
            ).all()
        )
        for lnk in d_links:
            if lnk.material_item_id:
                seed_item_ids.append(lnk.material_item_id)
            if lnk.batch_id:
                seed_item_ids.extend(
                    db.scalars(
                        select(MaterialItem.id).where(
                            MaterialItem.org_id == org_id, MaterialItem.batch_id == lnk.batch_id
                        )
                    ).all()
                )
        seed_item_ids = list(dict.fromkeys(seed_item_ids))
        if seed_item_ids:
            graph_root_id = seed_item_ids[0]

    elif payload.source_type == "NCR":
        if payload.source_id is None:
            raise AuthError(422, "SOURCE_ID_REQUIRED", "Select an NCR.")
        ncr = db.scalar(
            select(NonConformanceReport).where(
                NonConformanceReport.org_id == org_id, NonConformanceReport.id == payload.source_id
            )
        )
        if ncr is None:
            raise AuthError(404, "NCR_NOT_FOUND", "NCR not found.")
        source_label = f"NCR {ncr.code}"
        if ncr.material_item_id:
            seed_item_ids.append(ncr.material_item_id)
        if ncr.batch_id:
            seed_item_ids.extend(
                db.scalars(
                    select(MaterialItem.id).where(
                        MaterialItem.org_id == org_id, MaterialItem.batch_id == ncr.batch_id
                    )
                ).all()
            )
        seed_item_ids = list(dict.fromkeys(seed_item_ids))
        if seed_item_ids:
            graph_root_id = seed_item_ids[0]

    elif payload.source_type == "SUPPLIER_LOT":
        lot_ref = (payload.source_value or "").strip()
        if not lot_ref:
            raise AuthError(422, "LOT_REQUIRED", "Enter a supplier lot reference.")
        source_label = f"Supplier Lot: {lot_ref}"
        b_ids = list(
            db.scalars(
                select(MaterialBatch.id).where(
                    MaterialBatch.org_id == org_id,
                    func.lower(MaterialBatch.supplier_lot_number) == lot_ref.lower(),
                )
            ).all()
        )
        if b_ids:
            seed_item_ids = list(
                db.scalars(
                    select(MaterialItem.id).where(
                        MaterialItem.org_id == org_id, MaterialItem.batch_id.in_(b_ids)
                    )
                ).all()
            )
            graph_root_type = "MATERIAL_BATCH"
            graph_root_id = b_ids[0]

    elif payload.source_type == "SUPPLIER":
        if payload.source_id is None:
            raise AuthError(422, "SOURCE_ID_REQUIRED", "Select a supplier.")
        sup = db.scalar(
            select(Supplier).where(Supplier.org_id == org_id, Supplier.id == payload.source_id)
        )
        if sup is None:
            raise AuthError(404, "SUPPLIER_NOT_FOUND", "Supplier not found.")
        source_label = (
            f"Supplier: {sup.company_name}" if can_read_suppliers else f"Supplier: {sup.code}"
        )
        warnings.append(
            "Supplier-level review lists all batches received from this supplier; "
            "unrelated batches are NOT automatically defective without a specific "
            "heat or batch finding."
        )
        b_ids = list(
            db.scalars(
                select(MaterialBatch.id).where(
                    MaterialBatch.org_id == org_id, MaterialBatch.supplier_id == sup.id
                )
            ).all()
        )
        if b_ids:
            seed_item_ids = list(
                db.scalars(
                    select(MaterialItem.id).where(
                        MaterialItem.org_id == org_id, MaterialItem.batch_id.in_(b_ids)
                    )
                ).all()
            )
            graph_root_type = "MATERIAL_BATCH"
            graph_root_id = b_ids[0]

    (
        depths,
        op_ids,
        truncated,
        depth_limit_reached,
        node_limit_reached,
        cycle_detected,
        incomplete_reasons,
    ) = _traverse_item_ids(
        db,
        org_id=org_id,
        seed_ids=seed_item_ids,
        direction="forward",
        max_depth=payload.max_depth,
        max_nodes=payload.max_nodes,
    )
    warnings.extend(incomplete_reasons)

    # Single bulk GROUP BY query eliminates N+1 CuttingInput counts per operation
    multi_input_child_ids: set[uuid.UUID] = set()
    if op_ids:
        multi_ops = list(
            db.scalars(
                select(CuttingInput.cutting_operation_id)
                .where(
                    CuttingInput.org_id == org_id,
                    CuttingInput.cutting_operation_id.in_(op_ids),
                )
                .group_by(CuttingInput.cutting_operation_id)
                .having(func.count(CuttingInput.id) > 1)
            ).all()
        )
        if multi_ops:
            for out_item_id in db.scalars(
                select(CuttingOutput.material_item_id).where(
                    CuttingOutput.org_id == org_id,
                    CuttingOutput.cutting_operation_id.in_(multi_ops),
                    CuttingOutput.material_item_id.is_not(None),
                )
            ).all():
                if out_item_id is not None:
                    multi_input_child_ids.add(out_item_id)

    has_multi_input_uncertainty = bool(multi_input_child_ids)
    if has_multi_input_uncertainty:
        warnings.append(
            "One or more downstream operations combined multiple input materials; "
            "those descendants are marked AMBIGUOUS_MULTI_INPUT."
        )

    affected_items: list[RecallAffectedItemDTO] = []
    stock_by_unit: dict[str, dict[str, Decimal]] = {}
    all_item_ids = list(depths.keys())

    if all_item_ids:
        rows = db.execute(
            select(MaterialItem, MaterialBatch, MaterialGrade.grade_name)
            .join(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
            .join(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
            .where(MaterialItem.org_id == org_id, MaterialItem.id.in_(all_item_ids))
            .order_by(MaterialItem.code.asc())
        ).all()
        for it, b, g_name in rows:
            d = depths[it.id]
            if it.id in multi_input_child_ids:
                impact_cls: Any = "AMBIGUOUS_MULTI_INPUT"
            elif d == 0:
                impact_cls = "CONFIRMED_DIRECT"
            else:
                impact_cls = "POTENTIALLY_AFFECTED"
            eff_q = get_effective_quality(it, b)[0]
            affected_items.append(
                RecallAffectedItemDTO(
                    material_item_id=it.id,
                    material_code=it.code,
                    batch_code=b.code,
                    heat_number=b.heat_number,
                    grade_name=g_name,
                    shape_type=it.shape_type,
                    impact_class=impact_cls,
                    depth=d,
                    quality_status=eff_q,
                    stock_status=it.status,
                    available_qty=str(it.available_qty),
                    reserved_qty=str(it.reserved_qty),
                    issued_qty=str(it.issued_qty),
                    quarantined_qty=str(it.quarantined_qty),
                    rejected_qty=str(it.rejected_qty),
                    scrapped_qty=str(it.scrapped_qty),
                    consumed_qty=str(it.consumed_by_cutting_qty),
                    unit=it.unit,
                )
            )
            # NEVER double-count consumed parent sheets as available inventory!
            ub = stock_by_unit.setdefault(
                it.unit,
                {
                    "available": ZERO,
                    "reserved": ZERO,
                    "issued": ZERO,
                    "quarantined": ZERO,
                    "rejected": ZERO,
                    "scrapped": ZERO,
                    "consumed": ZERO,
                },
            )
            ub["available"] += it.available_qty
            ub["reserved"] += it.reserved_qty
            ub["issued"] += it.issued_qty
            ub["quarantined"] += it.quarantined_qty
            ub["rejected"] += it.rejected_qty
            ub["scrapped"] += it.scrapped_qty
            ub["consumed"] += it.consumed_by_cutting_qty

    # Affected products (current vs historical installations!)
    affected_products: list[RecallAffectedProductDTO] = []
    if all_item_ids:
        pa_rows = db.execute(
            select(ProductAssignment, Product, MaterialItem.code, ProductInstance.serial_number)
            .join(Product, Product.id == ProductAssignment.product_id)
            .join(MaterialItem, MaterialItem.id == ProductAssignment.material_item_id)
            .outerjoin(
                ProductInstance, ProductInstance.id == ProductAssignment.product_instance_id
            )
            .where(
                ProductAssignment.org_id == org_id,
                ProductAssignment.material_item_id.in_(all_item_ids),
            )
        ).all()
        for asg, prod, m_code, serial in pa_rows:
            affected_products.append(
                RecallAffectedProductDTO(
                    assignment_id=asg.id,
                    product_id=prod.id,
                    product_code=prod.code,
                    product_name=prod.name,
                    serial_number=serial,
                    material_item_id=asg.material_item_id,
                    material_code=m_code,
                    position_label=asg.position_label,
                    assignment_status=asg.status,
                    is_current=asg.status in {"ASSIGNED", "ISSUED", "INSTALLED"},
                    installed_at=asg.installed_at.isoformat() if asg.installed_at else None,
                    removed_at=asg.removed_at.isoformat() if asg.removed_at else None,
                )
            )

    # Relevant quality records (include both item-level AND batch-level inspections & NCRs)
    quality_records: list[dict[str, Any]] = []
    if all_item_ids:
        all_batch_ids = set(
            db.scalars(
                select(MaterialItem.batch_id).where(
                    MaterialItem.org_id == org_id, MaterialItem.id.in_(all_item_ids)
                )
            ).all()
        )
        ins_conds: list[Any] = [Inspection.material_item_id.in_(all_item_ids)]
        ncr_conds: list[Any] = [NonConformanceReport.material_item_id.in_(all_item_ids)]
        if all_batch_ids:
            ins_conds.append(Inspection.batch_id.in_(all_batch_ids))
            ncr_conds.append(NonConformanceReport.batch_id.in_(all_batch_ids))
        for ins in db.scalars(
            select(Inspection).where(Inspection.org_id == org_id, or_(*ins_conds))
        ).all():
            quality_records.append(
                {
                    "type": "INSPECTION",
                    "code": ins.code,
                    "status": ins.result,
                    "date": ins.inspection_date.isoformat(),
                    "remarks": ins.remarks,
                }
            )
        for ncr in db.scalars(
            select(NonConformanceReport).where(
                NonConformanceReport.org_id == org_id, or_(*ncr_conds)
            )
        ).all():
            quality_records.append(
                {
                    "type": "NCR",
                    "code": ncr.code,
                    "status": ncr.status,
                    "severity": ncr.severity,
                    "remarks": ncr.problem_category,
                }
            )

    graph = (
        build_genealogy_graph(
            db,
            org_id=org_id,
            root_type=graph_root_type,
            root_id=graph_root_id,
            direction="forward",
            max_depth=payload.max_depth,
            max_nodes=min(payload.max_nodes, 150),
            include_evidence=True,
            can_read_financial=can_read_financial,
            can_read_docs=can_read_docs,
            can_read_certs=eff_certs,
            can_read_general_docs=eff_general_docs,
            can_read_suppliers=can_read_suppliers,
            sample_filter=sample_filter,
        )
        if graph_root_id is not None
        else None
    )

    return RecallImpactResponse(
        source_type=payload.source_type,
        source_label=source_label,
        ambiguous_heat_number=ambiguous,
        matching_batches=matching_batches,
        has_multi_input_uncertainty=has_multi_input_uncertainty,
        truncated=truncated,
        depth_limit_reached=depth_limit_reached,
        node_limit_reached=node_limit_reached,
        cycle_detected=cycle_detected,
        incomplete_reasons=incomplete_reasons,
        warnings=warnings,
        summary_counts={
            "affected_items": len(affected_items),
            "confirmed_direct": sum(
                1 for x in affected_items if x.impact_class == "CONFIRMED_DIRECT"
            ),
            "potentially_affected": sum(
                1 for x in affected_items if x.impact_class == "POTENTIALLY_AFFECTED"
            ),
            "ambiguous_multi_input": sum(
                1 for x in affected_items if x.impact_class == "AMBIGUOUS_MULTI_INPUT"
            ),
            "current_installations": sum(1 for p in affected_products if p.is_current),
            "historical_installations": sum(1 for p in affected_products if not p.is_current),
            "quality_records": len(quality_records),
        },
        stock_totals_by_unit={
            u: {k: str(v) for k, v in vals.items()} for u, vals in sorted(stock_by_unit.items())
        },
        affected_items=affected_items,
        affected_products=affected_products,
        quality_records=quality_records,
        graph=graph,
    )


# ---------------------------------------------------------------------------
# 6. Read-Only Genealogy Integrity Diagnostic
# ---------------------------------------------------------------------------


def run_genealogy_integrity_check(
    db: Session, *, org_id: uuid.UUID
) -> GenealogyIntegrityReportDTO:
    issues: list[IntegrityIssueDTO] = []
    edges = list(
        db.scalars(select(MaterialGenealogy).where(MaterialGenealogy.org_id == org_id)).all()
    )
    adj: dict[uuid.UUID, list[uuid.UUID]] = {}
    for e in edges:
        if e.parent_item_id == e.child_item_id:
            issues.append(
                IntegrityIssueDTO(
                    check_type="SELF_REFERENCE",
                    severity="CRITICAL",
                    entity_type="material_genealogy",
                    entity_id=e.id,
                    message="Self-referencing genealogy edge found.",
                )
            )
        adj.setdefault(e.parent_item_id, []).append(e.child_item_id)

    # Iterative 3-color DFS cycle detection over org edges (safe for arbitrarily deep graphs)
    color: dict[uuid.UUID, int] = {}  # 0=unvisited, 1=visiting, 2=done

    for start in list(adj.keys()):
        if color.get(start, 0) != 0:
            continue
        stack: list[tuple[uuid.UUID, int]] = [(start, 0)]
        color[start] = 1
        while stack:
            u, idx = stack[-1]
            nbrs = adj.get(u, ())
            if idx >= len(nbrs):
                color[u] = 2
                stack.pop()
                continue
            stack[-1] = (u, idx + 1)
            v = nbrs[idx]
            st = color.get(v, 0)
            if st == 1:
                issues.append(
                    IntegrityIssueDTO(
                        check_type="CYCLE_DETECTED",
                        severity="CRITICAL",
                        entity_type="material_item",
                        entity_id=v,
                        message=f"Circular lineage edge detected involving node {u} → {v}.",
                    )
                )
            elif st == 0:
                color[v] = 1
                stack.append((v, 0))

    return GenealogyIntegrityReportDTO(
        generated_at=utc_now().isoformat(),
        edges_checked=len(edges),
        is_healthy=len(issues) == 0,
        issue_count=len(issues),
        issues=issues,
    )


def _item_material_type_label(item: MaterialItem) -> str:
    shape = (item.shape_type or "").upper()
    if shape == "REUSABLE_REMNANT" or item.code.startswith("REM-"):
        return "Remnant"
    if shape in ("CUT_COMPONENT", "RING", "TRIANGULAR_PLATE") or item.code.startswith("CMP-"):
        return "Component"
    return "Raw Material"


def list_traceability_explorer(
    db: Session,
    *,
    org_id: uuid.UUID,
    category: ExplorerCategory = "all",
    q: str = "",
    supplier_id: uuid.UUID | None = None,
    grade_id: uuid.UUID | None = None,
    shape: str = "",
    quality_status: str = "",
    status: str = "",
    warehouse_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sample_filter: str = "all",
    page: int = 1,
    page_size: int = 25,
    can_read_assemblies: bool = True,
    can_read_suppliers: bool = True,
) -> TraceabilityExplorerResponse:
    """Default paginated explorer listing all authorized traceable records & live counts."""
    want_demo: bool | None = (
        True if sample_filter == "sample" else False if sample_filter == "operational" else None
    )
    eff_size = max(1, min(100, page_size))
    eff_page = max(1, page)
    offset = (eff_page - 1) * eff_size

    # Live summary counts (org + sample_filter scoped, never hardcoded)
    mi_base = [MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False)]
    mb_base = [MaterialBatch.org_id == org_id, MaterialBatch.is_archived.is_(False)]
    pi_base = [ProductInstance.org_id == org_id]
    if want_demo is not None:
        mi_base.append(MaterialItem.is_demo.is_(want_demo))
        mb_base.append(MaterialBatch.is_demo.is_(want_demo))
        pi_base.append(ProductInstance.is_demo.is_(want_demo))

    rem_cond = or_(MaterialItem.shape_type == "REUSABLE_REMNANT", MaterialItem.code.like("REM-%"))
    cmp_cond = or_(
        MaterialItem.shape_type.in_(("CUT_COMPONENT", "RING", "TRIANGULAR_PLATE")),
        MaterialItem.code.like("CMP-%"),
    )
    raw_cond = ~or_(rem_cond, cmp_cond)

    all_mat_cnt = db.scalar(select(func.count(MaterialItem.id)).where(*mi_base)) or 0
    raw_cnt = db.scalar(select(func.count(MaterialItem.id)).where(*mi_base, raw_cond)) or 0
    cmp_cnt = db.scalar(select(func.count(MaterialItem.id)).where(*mi_base, cmp_cond)) or 0
    rem_cnt = db.scalar(select(func.count(MaterialItem.id)).where(*mi_base, rem_cond)) or 0
    consumed_cnt = (
        db.scalar(
            select(func.count(MaterialItem.id)).where(
                *mi_base,
                or_(MaterialItem.status == "CONSUMED", MaterialItem.consumed_by_cutting_qty > 0),
            )
        )
        or 0
    )
    quar_cnt = (
        db.scalar(
            select(func.count(MaterialItem.id)).where(
                *mi_base,
                or_(
                    MaterialItem.status == "QUARANTINED",
                    MaterialItem.quarantined_qty > 0,
                    MaterialItem.quality_disposition == "ON_HOLD",
                ),
            )
        )
        or 0
    )
    rej_cnt = (
        db.scalar(
            select(func.count(MaterialItem.id)).where(
                *mi_base,
                or_(
                    MaterialItem.rejected_qty > 0,
                    MaterialItem.quality_disposition.in_(("REJECTED", "FAILED")),
                ),
            )
        )
        or 0
    )
    batch_cnt = db.scalar(select(func.count(MaterialBatch.id)).where(*mb_base)) or 0
    fp_cnt = (
        db.scalar(select(func.count(ProductInstance.id)).where(*pi_base)) or 0
        if can_read_assemblies
        else 0
    )
    summary = ExplorerSummaryDTO(
        all_materials=int(all_mat_cnt),
        raw_materials=int(raw_cnt),
        batches=int(batch_cnt),
        components=int(cmp_cnt),
        remnants=int(rem_cnt),
        finished_products=int(fp_cnt),
        consumed=int(consumed_cnt),
        quarantined=int(quar_cnt),
        rejected=int(rej_cnt),
    )

    q_clean = q.strip()
    pat = f"%{q_clean}%" if q_clean else None
    items_out: list[ExplorerItemDTO] = []

    if category == "batches":
        conds = list(mb_base)
        if supplier_id is not None and can_read_suppliers:
            conds.append(MaterialBatch.supplier_id == supplier_id)
        if grade_id is not None:
            conds.append(MaterialBatch.material_grade_id == grade_id)
        if quality_status:
            conds.append(MaterialBatch.quality_disposition == quality_status.upper())
        if date_from is not None:
            conds.append(MaterialBatch.received_date >= date_from)
        if date_to is not None:
            conds.append(MaterialBatch.received_date <= date_to)
        if pat:
            conds.append(
                or_(
                    MaterialBatch.code.ilike(pat),
                    MaterialBatch.heat_number.ilike(pat),
                    MaterialBatch.supplier_lot_number.ilike(pat),
                )
            )
        total = int(db.scalar(select(func.count(MaterialBatch.id)).where(*conds)) or 0)
        rows = db.execute(
            select(MaterialBatch, MaterialGrade.grade_name, Supplier.company_name)
            .outerjoin(MaterialGrade, MaterialGrade.id == MaterialBatch.material_grade_id)
            .outerjoin(Supplier, Supplier.id == MaterialBatch.supplier_id)
            .where(*conds)
            .order_by(MaterialBatch.created_at.desc(), MaterialBatch.code.desc())
            .offset(offset)
            .limit(eff_size)
        ).all()
        for b, gname, sname in rows:
            sup_desc = sname if (can_read_suppliers and sname) else "Supplier"
            items_out.append(
                ExplorerItemDTO(
                    entity_type="MATERIAL_BATCH",
                    entity_id=b.id,
                    code=b.code,
                    description=f"{sup_desc} · Lot {b.supplier_lot_number or '—'}",
                    material_type="Batch",
                    grade_name=gname,
                    dimensions=f"{b.original_quantity} {b.unit}",
                    batch_code=b.code,
                    heat_number=b.heat_number,
                    status="RECEIVED",
                    quality_status=b.quality_disposition,
                    storage_location="—",
                    is_demo=bool(b.is_demo),
                    has_lineage=True,
                    created_date=b.received_date.isoformat() if b.received_date else None,
                    detail_href=f"/inventory/batches/{b.id}",
                    recall_href=f"/traceability/recall?sourceType=MATERIAL_BATCH&q={b.code}",
                )
            )
        return TraceabilityExplorerResponse(
            category=category,
            sample_filter=sample_filter,  # type: ignore[arg-type]
            summary=summary,
            items=items_out,
            total=total,
            page=eff_page,
            page_size=eff_size,
        )

    if category == "finished_products":
        if not can_read_assemblies:
            return TraceabilityExplorerResponse(
                category=category,
                sample_filter=sample_filter,  # type: ignore[arg-type]
                summary=summary,
                items=[],
                total=0,
                page=eff_page,
                page_size=eff_size,
            )
        conds = list(pi_base)
        if status:
            conds.append(ProductInstance.status == status.upper())
        if quality_status:
            conds.append(ProductInstance.quality_disposition == quality_status.upper())
        if date_from is not None:
            conds.append(func.date(ProductInstance.created_at) >= date_from)
        if date_to is not None:
            conds.append(func.date(ProductInstance.created_at) <= date_to)
        if pat:
            conds.append(
                or_(
                    ProductInstance.serial_number.ilike(pat),
                    Product.code.ilike(pat),
                    Product.name.ilike(pat),
                )
            )
        total = int(
            db.scalar(
                select(func.count(ProductInstance.id))
                .join(Product, Product.id == ProductInstance.product_id)
                .where(*conds)
            )
            or 0
        )
        rows = db.execute(
            select(ProductInstance, Product.code, Product.name)
            .join(Product, Product.id == ProductInstance.product_id)
            .where(*conds)
            .order_by(ProductInstance.created_at.desc(), ProductInstance.serial_number.desc())
            .offset(offset)
            .limit(eff_size)
        ).all()
        inst_ids = [r[0].id for r in rows]
        lin_set: set[uuid.UUID] = set()
        if inst_ids:
            lin_set = set(
                db.scalars(
                    select(ProductAssignment.product_instance_id).where(
                        ProductAssignment.org_id == org_id,
                        ProductAssignment.product_instance_id.in_(inst_ids),
                    )
                ).all()
            )
        for pi, pcode, pname in rows:
            items_out.append(
                ExplorerItemDTO(
                    entity_type="PRODUCT_INSTANCE",
                    entity_id=pi.id,
                    code=pi.serial_number,
                    description=f"{pcode} — {pname}",
                    material_type="Finished Product",
                    status=pi.status,
                    quality_status=pi.quality_disposition,
                    storage_location="Assembly",
                    is_demo=bool(pi.is_demo),
                    has_lineage=pi.id in lin_set,
                    created_date=pi.created_at.date().isoformat() if pi.created_at else None,
                    detail_href=f"/manufacturing/assembly/{pi.id}",
                    recall_href=None,
                )
            )
        return TraceabilityExplorerResponse(
            category=category,
            sample_filter=sample_filter,  # type: ignore[arg-type]
            summary=summary,
            items=items_out,
            total=total,
            page=eff_page,
            page_size=eff_size,
        )

    # Default / material-item categories
    conds = list(mi_base)
    if category == "raw":
        conds.append(raw_cond)
    elif category == "components":
        conds.append(cmp_cond)
    elif category == "remnants":
        conds.append(rem_cond)
    elif category == "consumed":
        conds.append(
            or_(MaterialItem.status == "CONSUMED", MaterialItem.consumed_by_cutting_qty > 0)
        )
    elif category == "quarantined":
        conds.append(
            or_(
                MaterialItem.status == "QUARANTINED",
                MaterialItem.quarantined_qty > 0,
                MaterialItem.quality_disposition == "ON_HOLD",
            )
        )
    elif category == "rejected":
        conds.append(
            or_(
                MaterialItem.rejected_qty > 0,
                MaterialItem.quality_disposition.in_(("REJECTED", "FAILED")),
            )
        )

    if supplier_id is not None and can_read_suppliers:
        conds.append(MaterialBatch.supplier_id == supplier_id)
    if grade_id is not None:
        conds.append(MaterialItem.material_grade_id == grade_id)
    if shape:
        conds.append(MaterialItem.shape_type == shape.upper())
    if quality_status:
        conds.append(MaterialItem.quality_disposition == quality_status.upper())
    if status:
        conds.append(MaterialItem.status == status.upper())
    if warehouse_id is not None:
        conds.append(MaterialItem.warehouse_id == warehouse_id)
    if date_from is not None:
        conds.append(func.date(MaterialItem.created_at) >= date_from)
    if date_to is not None:
        conds.append(func.date(MaterialItem.created_at) <= date_to)
    if pat:
        conds.append(
            or_(
                MaterialItem.code.ilike(pat),
                MaterialItem.legacy_code.ilike(pat),
                MaterialItem.description.ilike(pat),
                MaterialBatch.code.ilike(pat),
                MaterialBatch.heat_number.ilike(pat),
            )
        )

    total = int(
        db.scalar(
            select(func.count(MaterialItem.id))
            .outerjoin(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
            .where(*conds)
        )
        or 0
    )

    rows = db.execute(
        select(
            MaterialItem,
            MaterialBatch.code,
            MaterialBatch.heat_number,
            MaterialGrade.grade_name,
            Warehouse.code,
            StorageLocation.code,
        )
        .outerjoin(MaterialBatch, MaterialBatch.id == MaterialItem.batch_id)
        .outerjoin(MaterialGrade, MaterialGrade.id == MaterialItem.material_grade_id)
        .outerjoin(Warehouse, Warehouse.id == MaterialItem.warehouse_id)
        .outerjoin(StorageLocation, StorageLocation.id == MaterialItem.storage_location_id)
        .where(*conds)
        .order_by(MaterialItem.created_at.desc(), MaterialItem.code.desc())
        .offset(offset)
        .limit(eff_size)
    ).all()

    page_ids = [r[0].id for r in rows]
    linked_ids: set[uuid.UUID] = set()
    if page_ids:
        linked_ids.update(
            db.scalars(
                select(MaterialGenealogy.parent_item_id).where(
                    MaterialGenealogy.org_id == org_id,
                    MaterialGenealogy.parent_item_id.in_(page_ids),
                )
            ).all()
        )
        linked_ids.update(
            db.scalars(
                select(MaterialGenealogy.child_item_id).where(
                    MaterialGenealogy.org_id == org_id,
                    MaterialGenealogy.child_item_id.in_(page_ids),
                )
            ).all()
        )
        linked_ids.update(
            db.scalars(
                select(ProductAssignment.material_item_id).where(
                    ProductAssignment.org_id == org_id,
                    ProductAssignment.material_item_id.in_(page_ids),
                )
            ).all()
        )

    for it, bcode, heat_no, gname, wh_code, loc_code in rows:
        storage = " / ".join(p for p in (wh_code, loc_code) if p) or "—"
        items_out.append(
            ExplorerItemDTO(
                entity_type="MATERIAL_ITEM",
                entity_id=it.id,
                code=it.code,
                description=it.description or it.shape_type.replace("_", " ").title(),
                material_type=_item_material_type_label(it),
                shape_type=it.shape_type,
                grade_name=gname,
                dimensions=_fmt_dims(it),
                geometry_json=it.geometry_json if isinstance(it.geometry_json, dict) else None,
                length_mm=float(it.length_mm) if it.length_mm is not None else None,
                width_mm=float(it.width_mm) if it.width_mm is not None else None,
                diameter_mm=float(it.diameter_mm) if it.diameter_mm is not None else None,
                inner_diameter_mm=(
                    float(it.inner_diameter_mm) if it.inner_diameter_mm is not None else None
                ),
                thickness_mm=float(it.thickness_mm) if it.thickness_mm is not None else None,
                batch_code=bcode,
                heat_number=heat_no,
                status=it.status,
                quality_status=it.quality_disposition,
                storage_location=storage,
                is_demo=bool(it.is_demo),
                has_lineage=it.id in linked_ids,
                created_date=it.created_at.date().isoformat() if it.created_at else None,
                detail_href=f"/inventory/items/{it.id}",
                recall_href=f"/traceability/recall?sourceType=MATERIAL_ITEM&q={it.code}",
            )
        )

    return TraceabilityExplorerResponse(
        category=category,
        sample_filter=sample_filter,  # type: ignore[arg-type]
        summary=summary,
        items=items_out,
        total=total,
        page=eff_page,
        page_size=eff_size,
    )


def build_factory_network_graph(
    db: Session,
    *,
    org_id: uuid.UUID,
    max_nodes: int = 100,
    connected_only: bool = True,
    sample_filter: str = "all",
    can_read_suppliers: bool = True,
    can_read_assemblies: bool = True,
) -> GenealogyGraphDTO:
    """Bounded factory-wide material relationship graph using only actual DB edges."""
    want_demo: bool | None = (
        True if sample_filter == "sample" else False if sample_filter == "operational" else None
    )
    eff_limit = max(20, min(200, max_nodes))
    nodes: dict[str, GraphNodeDTO] = {}
    edges: dict[str, GraphEdgeDTO] = {}
    warnings: list[str] = []
    truncated = False

    def add_node(dto: GraphNodeDTO) -> bool:
        nonlocal truncated
        if dto.id in nodes:
            return True
        if len(nodes) >= eff_limit:
            truncated = True
            return False
        nodes[dto.id] = dto
        return True

    # Pull actual genealogy edges (most recent cutting/product chains first)
    eq = (
        select(MaterialGenealogy)
        .join(MaterialItem, MaterialItem.id == MaterialGenealogy.parent_item_id)
        .where(MaterialGenealogy.org_id == org_id)
    )
    if want_demo is not None:
        eq = eq.where(MaterialItem.is_demo.is_(want_demo))
    gen_edges = list(
        db.scalars(eq.order_by(MaterialGenealogy.created_at.desc()).limit(eff_limit * 2)).all()
    )
    item_ids: set[uuid.UUID] = set()
    op_ids: set[uuid.UUID] = set()
    for ge in gen_edges:
        item_ids.add(ge.parent_item_id)
        item_ids.add(ge.child_item_id)
        if ge.cutting_operation_id:
            op_ids.add(ge.cutting_operation_id)

    # Optionally include disconnected items if requested
    if not connected_only or not item_ids:
        iq = select(MaterialItem.id).where(
            MaterialItem.org_id == org_id, MaterialItem.is_archived.is_(False)
        )
        if want_demo is not None:
            iq = iq.where(MaterialItem.is_demo.is_(want_demo))
        for iid in db.scalars(iq.order_by(MaterialItem.created_at.desc()).limit(eff_limit)).all():
            item_ids.add(iid)

    items = (
        list(
            db.scalars(
                select(MaterialItem).where(
                    MaterialItem.org_id == org_id, MaterialItem.id.in_(item_ids)
                )
            ).all()
        )
        if item_ids
        else []
    )
    item_map = {it.id: it for it in items}
    batch_ids = {it.batch_id for it in items if it.batch_id}
    grade_ids = {it.material_grade_id for it in items if it.material_grade_id}
    grade_map = (
        dict(
            db.execute(
                select(MaterialGrade.id, MaterialGrade.grade_name).where(
                    MaterialGrade.id.in_(grade_ids)
                )
            ).all()
        )
        if grade_ids
        else {}
    )
    batches = (
        list(
            db.scalars(
                select(MaterialBatch).where(
                    MaterialBatch.org_id == org_id, MaterialBatch.id.in_(batch_ids)
                )
            ).all()
        )
        if batch_ids
        else []
    )
    batch_map = {b.id: b for b in batches}
    sup_ids = {b.supplier_id for b in batches if b.supplier_id} if can_read_suppliers else set()
    sup_map = (
        {
            s.id: s
            for s in db.scalars(
                select(Supplier).where(Supplier.org_id == org_id, Supplier.id.in_(sup_ids))
            ).all()
        }
        if sup_ids
        else {}
    )
    ops = (
        {
            o.id: o
            for o in db.scalars(
                select(CuttingOperation).where(
                    CuttingOperation.org_id == org_id, CuttingOperation.id.in_(op_ids)
                )
            ).all()
        }
        if op_ids
        else {}
    )

    for it in items:
        b = batch_map.get(it.batch_id) if it.batch_id else None
        nid = _node_id("ITEM", it.id)
        add_node(
            GraphNodeDTO(
                id=nid,
                entity_type=_item_node_type(it),
                entity_id=it.id,
                code=it.code,
                label=it.code,
                subtitle=f"{grade_map.get(it.material_grade_id, '')} · {_fmt_dims(it) or ''}".strip(
                    " ·"
                ),
                quality_status=it.quality_disposition,
                stock_status=it.status,
                route_href=f"/inventory/items/{it.id}",
                metadata={"batch_code": b.code if b else None, "is_demo": bool(it.is_demo)},
            )
        )

    for b in batches:
        bnid = _node_id("BATCH", b.id)
        if not add_node(
            GraphNodeDTO(
                id=bnid,
                entity_type="MATERIAL_BATCH",
                entity_id=b.id,
                code=b.code,
                label=b.code,
                subtitle=f"Heat: {b.heat_number}",
                quality_status=b.quality_disposition,
                route_href=f"/inventory/batches/{b.id}",
            )
        ):
            continue
        if b.supplier_id and b.supplier_id in sup_map:
            sup = sup_map[b.supplier_id]
            snid = _node_id("SUP", sup.id)
            if add_node(
                GraphNodeDTO(
                    id=snid,
                    entity_type="SUPPLIER",
                    entity_id=sup.id,
                    code=sup.code,
                    label=sup.company_name,
                )
            ):
                eid = f"{snid}->{bnid}:SUPPLIED"
                edges[eid] = GraphEdgeDTO(
                    id=eid,
                    source=snid,
                    target=bnid,
                    edge_type="SUPPLIED_BY",
                    category="RECEIPT",
                    label="SUPPLIED",
                )

    for it in items:
        if (
            it.batch_id
            and _node_id("BATCH", it.batch_id) in nodes
            and _node_id("ITEM", it.id) in nodes
        ):
            src = _node_id("BATCH", it.batch_id)
            dst = _node_id("ITEM", it.id)
            eid = f"{src}->{dst}:RECEIVED"
            edges[eid] = GraphEdgeDTO(
                id=eid,
                source=src,
                target=dst,
                edge_type="RECEIVED_IN_BATCH",
                category="RECEIPT",
                label="RECEIVED",
            )

    for oid, op in ops.items():
        onid = _node_id("CUT", oid)
        add_node(
            GraphNodeDTO(
                id=onid,
                entity_type="CUTTING_OPERATION",
                entity_id=oid,
                code=op.code,
                label=op.code,
                subtitle=f"{op.cutting_method} ({op.status})",
                stock_status=op.status,
                route_href=f"/manufacturing/cutting/{oid}",
            )
        )

    for ge in gen_edges:
        p = item_map.get(ge.parent_item_id)
        ch = item_map.get(ge.child_item_id)
        if not p or not ch:
            continue
        pnid = _node_id("ITEM", p.id)
        cnid = _node_id("ITEM", ch.id)
        if pnid not in nodes or cnid not in nodes:
            continue
        if ge.cutting_operation_id and _node_id("CUT", ge.cutting_operation_id) in nodes:
            onid = _node_id("CUT", ge.cutting_operation_id)
            e1 = f"{pnid}->{onid}:CUT_IN"
            edges[e1] = GraphEdgeDTO(
                id=e1,
                source=pnid,
                target=onid,
                edge_type="CONSUMED_BY",
                category="TRANSFORMATION",
                label="CUT INPUT",
            )
            e2 = f"{onid}->{cnid}:CUT_OUT"
            edges[e2] = GraphEdgeDTO(
                id=e2,
                source=onid,
                target=cnid,
                edge_type="REMNANT_OF" if ch.shape_type == "REUSABLE_REMNANT" else "PRODUCED_BY",
                category="TRANSFORMATION",
                label="REMNANT" if ch.shape_type == "REUSABLE_REMNANT" else "COMPONENT",
            )
        else:
            eid = f"{pnid}->{cnid}:{ge.relationship_type}"
            edges[eid] = GraphEdgeDTO(
                id=eid,
                source=pnid,
                target=cnid,
                edge_type="DERIVED_FROM",
                category="TRANSFORMATION",
                label=ge.relationship_type.replace("_", " "),
            )

    if can_read_assemblies and item_map:
        assigns = list(
            db.scalars(
                select(ProductAssignment).where(
                    ProductAssignment.org_id == org_id,
                    ProductAssignment.material_item_id.in_(item_map.keys()),
                )
            ).all()
        )
        inst_ids = {a.product_instance_id for a in assigns if a.product_instance_id}
        inst_map = (
            {
                pi.id: pi
                for pi in db.scalars(
                    select(ProductInstance).where(
                        ProductInstance.org_id == org_id, ProductInstance.id.in_(inst_ids)
                    )
                ).all()
            }
            if inst_ids
            else {}
        )
        for a in assigns:
            if not a.product_instance_id or a.product_instance_id not in inst_map:
                continue
            pi = inst_map[a.product_instance_id]
            inid = _node_id("ITEM", a.material_item_id)
            pnid = _node_id("PRD_INST", pi.id)
            if inid not in nodes:
                continue
            if add_node(
                GraphNodeDTO(
                    id=pnid,
                    entity_type="PRODUCT_INSTANCE",
                    entity_id=pi.id,
                    code=pi.serial_number,
                    label=pi.serial_number,
                    subtitle=pi.status,
                    quality_status=pi.quality_disposition,
                    stock_status=pi.status,
                    route_href=f"/manufacturing/assembly/{pi.id}",
                )
            ):
                lbl = (
                    f"INSTALLED ({a.position_label})"
                    if a.status == "INSTALLED"
                    else f"REMOVED ({a.position_label})"
                )
                eid = f"{inid}->{pnid}:{a.id}"
                edges[eid] = GraphEdgeDTO(
                    id=eid,
                    source=inid,
                    target=pnid,
                    edge_type="INSTALLED_IN" if a.status == "INSTALLED" else "REMOVED_FROM",
                    category="ASSEMBLY",
                    label=lbl,
                )

    if truncated:
        warnings.append(
            f"Factory network capped at {eff_limit} nodes for browser performance. "
            "Use filters or click any material row to inspect its complete lineage."
        )

    return GenealogyGraphDTO(
        root_entity_type="ORGANIZATION",
        root_entity_id=org_id,
        root_code="FACTORY-NETWORK",
        direction="both",
        max_depth=8,
        node_limit=eff_limit,
        truncated=truncated,
        node_limit_reached=truncated,
        incomplete_reasons=["NODE_LIMIT_REACHED"] if truncated else [],
        warnings=warnings,
        nodes=list(nodes.values()),
        edges=list(edges.values()),
    )
