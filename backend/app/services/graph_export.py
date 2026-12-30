"""Pure Python SVG & PNG exporters for genealogy graphs (zero external rendering APIs)."""

from __future__ import annotations

import html
import io

from PIL import Image, ImageDraw

from app.schemas.traceability import GenealogyGraphDTO


def _compute_positions(graph: GenealogyGraphDTO) -> tuple[dict[str, tuple[int, int]], int, int]:
    """Simple deterministic layered layout grouped by node depth / type."""
    layers: dict[int, list[str]] = {}
    type_layer = {
        "SUPPLIER": 0,
        "MATERIAL_BATCH": 1,
        "RAW_MATERIAL": 2,
        "MATERIAL_ITEM": 2,
        "CUTTING_OPERATION": 3,
        "REUSABLE_REMNANT": 4,
        "COMPONENT": 4,
        "SCRAP": 4,
        "PRODUCT": 5,
        "PRODUCT_INSTANCE": 5,
        "ASSEMBLY": 5,
        "INSPECTION": 6,
        "CERTIFICATE": 6,
        "NCR": 6,
    }
    fixed_types = {
        "SUPPLIER",
        "MATERIAL_BATCH",
        "CERTIFICATE",
        "INSPECTION",
        "NCR",
        "PRODUCT",
        "PRODUCT_INSTANCE",
    }
    for n in graph.nodes:
        raw_d = n.metadata.get("depth")
        if isinstance(raw_d, int) and n.entity_type not in fixed_types:
            col = 2 + min(raw_d, 6)
        else:
            col = type_layer.get(n.entity_type, 2)
        layers.setdefault(col, []).append(n.id)

    sorted_cols = sorted(layers.keys())
    col_w = 240
    row_h = 92
    margin_x = 30
    header_h = 84
    positions: dict[str, tuple[int, int]] = {}
    max_rows = 1
    for ci, col_key in enumerate(sorted_cols):
        ids = layers[col_key]
        max_rows = max(max_rows, len(ids))
        for ri, nid in enumerate(ids):
            positions[nid] = (margin_x + ci * col_w, header_h + ri * row_h)

    width = max(720, margin_x * 2 + max(1, len(sorted_cols)) * col_w)
    height = max(320, header_h + max_rows * row_h + 64)
    return positions, width, height


def render_graph_svg(
    graph: GenealogyGraphDTO, *, factory_name: str, generated_at_local: str
) -> bytes:
    """Render an authorized GenealogyGraphDTO to pure monochrome/industrial vector SVG."""
    positions, width, height = _compute_positions(graph)
    lines: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Helvetica, Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#f8fafc"/>',
        f'<rect width="{width}" height="62" fill="#1b2538"/>',
        f'<text x="20" y="26" fill="#ffffff" font-size="16" font-weight="bold">'
        f'TRACEROOT 2.0 — Material Genealogy ({html.escape(graph.root_code)})</text>',
        f'<text x="20" y="47" fill="#cfd6e2" font-size="11">'
        f'Factory: {html.escape(factory_name)} | Direction: {html.escape(graph.direction)} | '
        f'Generated: {html.escape(generated_at_local)}</text>',
    ]
    if graph.truncated or graph.cycle_detected:
        warn_txt = "WARNING: INCOMPLETE / TRUNCATED RESULTS — " + "; ".join(
            graph.incomplete_reasons or ["Traversal limited"]
        )
        lines.append(
            f'<text x="20" y="{height - 20}" fill="#991b1b" font-size="11" font-weight="bold">'
            f'{html.escape(warn_txt[:140])}</text>'
        )
    else:
        lines.append(
            f'<text x="20" y="{height - 20}" fill="#475569" font-size="10">'
            f"Nodes: {len(graph.nodes)} | Edges: {len(graph.edges)} | "
            "Legend: Blue=Raw/Batch, Green=Component, Orange=Remnant, "
            "Red=NCR/Rejected, Purple=Product</text>"
        )

    # Edges
    for e in graph.edges:
        p1 = positions.get(e.source)
        p2 = positions.get(e.target)
        if not p1 or not p2:
            continue
        x1, y1 = p1[0] + 190, p1[1] + 32
        x2, y2 = p2[0], p2[1] + 32
        dash = ' stroke-dasharray="4,4"' if e.category == "EVIDENCE" else ""
        stroke = "#0f766e" if e.category == "TRANSFORMATION" else "#64748b"
        lines.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke}" '
            f'stroke-width="1.5"{dash}/>'
        )

    # Nodes
    for n in graph.nodes:
        p = positions.get(n.id)
        if not p:
            continue
        x, y = p
        fill = "#eff6ff"
        border = "#2563eb"
        if n.entity_type in {"NCR"} or n.quality_status in {"REJECTED", "FAILED"}:
            fill, border = "#fef2f2", "#dc2626"
        elif n.entity_type == "REUSABLE_REMNANT":
            fill, border = "#fff7ed", "#ea580c"
        elif n.entity_type == "COMPONENT" and n.quality_status == "PASSED":
            fill, border = "#ecfdf5", "#059669"
        elif n.entity_type in {"PRODUCT", "ASSEMBLY"}:
            fill, border = "#f5f3ff", "#7c3aed"
        elif n.entity_type == "SCRAP" or n.stock_status == "CONSUMED":
            fill, border = "#f1f5f9", "#94a3b8"
        lines.append(
            f'<rect x="{x}" y="{y}" width="190" height="64" rx="5" fill="{fill}" '
            f'stroke="{border}" stroke-width="1.5"/>'
        )
        lines.append(
            f'<text x="{x + 8}" y="{y + 18}" fill="#475569" font-size="9" font-weight="bold">'
            f'{html.escape(n.entity_type)}</text>'
        )
        lines.append(
            f'<text x="{x + 8}" y="{y + 36}" fill="#1b2538" font-size="11" font-weight="bold">'
            f'{html.escape(n.label[:24])}</text>'
        )
        sub = f"{n.grade_name or n.subtitle or ''}"[:28]
        lines.append(
            f'<text x="{x + 8}" y="{y + 52}" fill="#334155" font-size="9">{html.escape(sub)}</text>'
        )

    lines.append("</svg>")
    return "\n".join(lines).encode("utf-8")


def render_graph_png(
    graph: GenealogyGraphDTO, *, factory_name: str, generated_at_local: str
) -> bytes:
    """Render an authorized GenealogyGraphDTO to PNG locally using Pillow."""
    positions, width, height = _compute_positions(graph)
    img = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, 62], fill=(27, 37, 56))
    draw.text(
        (20, 14),
        f"TRACEROOT 2.0 - Material Genealogy ({graph.root_code})",
        fill=(255, 255, 255),
    )
    draw.text(
        (20, 36),
        f"Factory: {factory_name} | Direction: {graph.direction} | Generated: {generated_at_local}",
        fill=(207, 214, 226),
    )
    for e in graph.edges:
        p1 = positions.get(e.source)
        p2 = positions.get(e.target)
        if p1 and p2:
            draw.line([p1[0] + 190, p1[1] + 32, p2[0], p2[1] + 32], fill=(100, 116, 139), width=2)
    for n in graph.nodes:
        p = positions.get(n.id)
        if not p:
            continue
        x, y = p
        draw.rectangle(
            [x, y, x + 190, y + 64], fill=(255, 255, 255), outline=(37, 99, 235), width=2
        )
        draw.text((x + 8, y + 8), n.entity_type[:22], fill=(71, 85, 105))
        draw.text((x + 8, y + 26), n.label[:24], fill=(27, 37, 56))
        status_txt = (n.quality_status or n.stock_status or "")[:24]
        draw.text((x + 8, y + 44), status_txt, fill=(51, 65, 85))
    if graph.truncated or graph.cycle_detected:
        draw.text(
            (20, height - 26),
            "WARNING: TRUNCATED / INCOMPLETE GRAPH RESULTS",
            fill=(153, 27, 27),
        )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
