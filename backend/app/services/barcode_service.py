"""Real industrial QR (Segno) & Data Matrix ECC200 (zxing-cpp) generator & decoder.

- Zero external APIs or network calls.
- Standards-compatible vector SVG with explicit physical mm dimensions, viewBox,
  quiet zones, and solid filled modules (no embedded rasters, scripts, or logos).
- Independent decoding verification via zxing-cpp.
- Clearly distinguishes GENERATED artwork from DIGITALLY_DECODED / PHYSICALLY_VERIFIED.
"""

from __future__ import annotations

import hashlib
import html
import io
import re
import zipfile
from dataclasses import dataclass
from typing import Literal

import segno
import zxingcpp
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm as rl_mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas as pdf_canvas

CodeFormat = Literal["QR", "DATA_MATRIX"]
ErrorLevel = Literal["L", "M", "Q", "H"]
LayoutMode = Literal["AUTO", "VERTICAL", "HORIZONTAL", "CODE_ONLY"]

DEFAULT_LABEL_FIELDS = ("code", "factory_name", "grade", "batch", "heat", "dimensions")
PT_TO_MM = 25.4 / 72.0


@dataclass(frozen=True)
class LabelLine:
    field_key: str
    text: str
    x_mm: float
    y_top_mm: float
    baseline_mm: float
    font_size_pt: float
    bold: bool
    align: Literal["left", "center", "right"]


@dataclass(frozen=True)
class LabelLayoutResult:
    is_valid: bool
    resolved_layout: Literal["VERTICAL", "HORIZONTAL", "CODE_ONLY"]
    width_mm: float
    height_mm: float
    margin_mm: float
    symbol_x_mm: float
    symbol_y_mm: float
    symbol_size_mm: float
    module_count: int
    quiet_zone_modules: int
    total_modules: int
    module_size_mm: float
    dots_per_module: float
    dpi: int
    effective_font_pt: float
    lines: list[LabelLine]
    errors: list[str]
    warnings: list[str]
    recommendations: list[str]


@dataclass(frozen=True)
class RenderedSymbol:
    content: bytes
    mime_type: str
    checksum_sha256: str
    module_count: int
    quiet_zone_modules: int
    physical_size_mm: float
    module_size_mm: float
    digitally_decoded_ok: bool
    decoded_text: str | None
    warnings: list[str]


def validate_public_base_url(url: str) -> list[str]:
    """Return environment warnings when base URL is unsafe for permanent physical engraving."""
    warnings: list[str] = []
    u = url.strip().lower()
    if not u:
        return warnings
    if not u.startswith("https://"):
        warnings.append(
            "Public verification URL does not use HTTPS. "
            "Avoid permanently engraving non-HTTPS URLs."
        )
    local_hosts = ("localhost", "127.0.0.1", "0.0.0.0", ".local", "ngrok", "trycloudflare")  # noqa: S104
    if any(h in u for h in local_hosts):
        warnings.append(
            "Public verification URL points to a temporary/local address. "
            "Do NOT use this payload for permanent physical marking or engraving."
        )
    return warnings


def decode_barcode_bytes(raw_bytes: bytes) -> list[tuple[str, str]]:
    """Decode QR and Data Matrix barcodes locally using zxing-cpp."""
    try:
        img = Image.open(io.BytesIO(raw_bytes))
    except Exception:
        return []
    found = zxingcpp.read_barcodes(img)
    return [(b.format.name, b.text) for b in found if b.text]


def _parse_svg_rects(svg_text: str) -> tuple[int, int, list[tuple[int, int, int, int]]]:
    """Extract clean integer viewBox and filled module rects from zxing-cpp / segno SVG."""
    m_vb = re.search(r'viewBox="([^"]+)"', svg_text)
    if m_vb:
        parts = [float(x) for x in m_vb.group(1).split()]
        vw, vh = int(round(parts[2])), int(round(parts[3]))
    else:
        mw = re.search(r'width="(\d+(?:\.\d+)?)', svg_text)
        mh = re.search(r'height="(\d+(?:\.\d+)?)', svg_text)
        vw = int(round(float(mw.group(1)))) if mw else 24
        vh = int(round(float(mh.group(1)))) if mh else 24

    rects: list[tuple[int, int, int, int]] = []
    # Match <path ... d="..."> OR <rect ...> — build unified SVG cleanly
    for rm in re.finditer(r"<rect[^>]*>", svg_text):
        tag = rm.group(0)
        if 'fill="#fff' in tag.lower() or 'fill="white"' in tag.lower():
            continue
        x = re.search(r'\bx="([\d.]+)"', tag)
        y = re.search(r'\by="([\d.]+)"', tag)
        w = re.search(r'\bwidth="([\d.]+)"', tag)
        h = re.search(r'\bheight="([\d.]+)"', tag)
        if x and y and w and h:
            rects.append(
                (int(round(float(x.group(1)))), int(round(float(y.group(1)))),
                 int(round(float(w.group(1)))), int(round(float(h.group(1)))))
            )
    return vw, vh, rects


def _build_qr_matrix(payload: str, error_level: ErrorLevel) -> tuple[list[list[bool]], int]:
    qr = segno.make(payload, error=error_level.lower(), micro=False)
    mat = [[bool(cell) for cell in row] for row in qr.matrix]
    return mat, len(mat)


def _build_dm_matrix(payload: str) -> tuple[list[list[bool]], int, int]:
    """Generate real ECC200 Data Matrix via zxing-cpp and sample exact module matrix."""
    bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.DataMatrix)
    # scale=1, add_quiet_zones=False yields exact 1px-per-module raster image!
    arr = zxingcpp.write_barcode_to_image(bc, scale=1, add_quiet_zones=False)
    img = Image.fromarray(arr).convert("L")
    w, h = img.size
    px = img.load()
    assert px is not None
    matrix: list[list[bool]] = []
    for y in range(h):
        row: list[bool] = []
        for x in range(w):
            val = px[x, y]
            dark = (val[0] if isinstance(val, tuple) else int(val)) < 128
            row.append(dark)
        matrix.append(row)
    return matrix, w, h


def render_symbol_svg(
    *,
    payload: str,
    code_format: CodeFormat,
    size_mm: float = 20.0,
    error_level: ErrorLevel = "M",
    quiet_zone: int = 4,
    inverse: bool = False,
    readable_text: str | None = None,
) -> RenderedSymbol:
    """Render standards-compatible pure-vector SVG with explicit mm dimensions & quiet zone."""
    warnings: list[str] = []
    if code_format == "QR":
        matrix, mod_w = _build_qr_matrix(payload, error_level)
        mod_h = mod_w
        qz = max(4, quiet_zone)
    else:
        matrix, mod_w, mod_h = _build_dm_matrix(payload)
        qz = max(2, min(quiet_zone, 4))

    if inverse:
        warnings.append(
            "Inverse (light-on-dark) artwork selected. Verify scanner compatibility "
            "and laser marking contrast before production use."
        )

    total_w_mod = mod_w + 2 * qz
    total_h_mod = mod_h + 2 * qz
    module_size_mm = size_mm / max(total_w_mod, total_h_mod)
    if module_size_mm < 0.25:
        warnings.append(
            f"Physical module size ({module_size_mm:.2f} mm) is very small (<0.25 mm). "
            "Increase symbol size or shorten the payload for reliable shop-floor scanning."
        )

    text_extra_mod = 4.0 if readable_text else 0.0
    svg_w_mm = size_mm
    svg_h_mm = size_mm * ((total_h_mod + text_extra_mod) / total_w_mod)

    bg = "#000000" if inverse else "#ffffff"
    fg = "#ffffff" if inverse else "#000000"

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{svg_w_mm:.3f}mm" height="{svg_h_mm:.3f}mm" '
        f'viewBox="0 0 {total_w_mod} {total_h_mod + text_extra_mod:.1f}" '
        'shape-rendering="crispEdges">',
        f'<rect x="0" y="0" width="{total_w_mod}" '
        f'height="{total_h_mod + text_extra_mod:.1f}" fill="{bg}"/>',
    ]
    # Emit solid vector module path (compact, crisp, zero outlines/scripts/external refs)
    d_cmds: list[str] = []
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                d_cmds.append(f"M{x + qz},{y + qz}h1v1h-1z")
    parts.append(f'<path d="{"".join(d_cmds)}" fill="{fg}"/>')

    if readable_text:
        ty = total_h_mod + 2.6
        font_sz = max(1.8, min(3.0, total_w_mod * 0.085))
        parts.append(
            f'<text x="{total_w_mod / 2:.2f}" y="{ty:.2f}" fill="{fg}" '
            f'font-family="monospace" font-size="{font_sz:.2f}" text-anchor="middle">'
            f'{html.escape(readable_text)}</text>'
        )
    parts.append("</svg>")
    svg_bytes = "\n".join(parts).encode("utf-8")

    # Independently decode a crisp raster render of the exact same matrix
    png_check = render_symbol_png(
        payload=payload,
        code_format=code_format,
        size_mm=size_mm,
        error_level=error_level,
        quiet_zone=qz,
        inverse=False,  # Always verify canonical positive matrix too
    )
    decoded_ok = png_check.digitally_decoded_ok
    decoded_text = png_check.decoded_text

    return RenderedSymbol(
        content=svg_bytes,
        mime_type="image/svg+xml",
        checksum_sha256=hashlib.sha256(svg_bytes).hexdigest(),
        module_count=max(mod_w, mod_h),
        quiet_zone_modules=qz,
        physical_size_mm=round(size_mm, 3),
        module_size_mm=round(module_size_mm, 4),
        digitally_decoded_ok=decoded_ok,
        decoded_text=decoded_text,
        warnings=warnings,
    )


def render_symbol_png(
    *,
    payload: str,
    code_format: CodeFormat,
    size_mm: float = 20.0,
    dpi: int = 300,
    error_level: ErrorLevel = "M",
    quiet_zone: int = 4,
    inverse: bool = False,
    readable_text: str | None = None,
) -> RenderedSymbol:
    """Render high-contrast monochrome PNG at target physical size & DPI."""
    warnings: list[str] = []
    if code_format == "QR":
        matrix, mod_w = _build_qr_matrix(payload, error_level)
        mod_h = mod_w
        qz = max(4, quiet_zone)
    else:
        matrix, mod_w, mod_h = _build_dm_matrix(payload)
        qz = max(2, min(quiet_zone, 4))

    total_w_mod = mod_w + 2 * qz
    total_h_mod = mod_h + 2 * qz
    target_px = max(180, int(round(size_mm / 25.4 * dpi)))
    scale = max(4, target_px // max(total_w_mod, total_h_mod))
    img_w = total_w_mod * scale
    text_h = int(scale * 4) if readable_text else 0
    img_h = total_h_mod * scale + text_h

    bg = (0, 0, 0) if inverse else (255, 255, 255)
    fg = (255, 255, 255) if inverse else (0, 0, 0)
    img = Image.new("RGB", (img_w, img_h), bg)
    draw = ImageDraw.Draw(img)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                x0 = (x + qz) * scale
                y0 = (y + qz) * scale
                draw.rectangle([x0, y0, x0 + scale - 1, y0 + scale - 1], fill=fg)

    if readable_text:
        draw.text((img_w // 4, total_h_mod * scale + scale), readable_text, fill=fg)

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(dpi, dpi))
    png_bytes = buf.getvalue()

    decoded = decode_barcode_bytes(png_bytes)
    matched = next((txt for _, txt in decoded if txt == payload), None)
    if matched is None and inverse:
        warnings.append("Inverse PNG was not decoded by default reader — test scanner directly.")

    module_size_mm = size_mm / max(total_w_mod, total_h_mod)
    return RenderedSymbol(
        content=png_bytes,
        mime_type="image/png",
        checksum_sha256=hashlib.sha256(png_bytes).hexdigest(),
        module_count=max(mod_w, mod_h),
        quiet_zone_modules=qz,
        physical_size_mm=round(size_mm, 3),
        module_size_mm=round(module_size_mm, 4),
        digitally_decoded_ok=(matched == payload),
        decoded_text=matched,
        warnings=warnings,
    )


def _measure_mm(text: str, font_name: str, font_size_pt: float) -> float:
    return pdfmetrics.stringWidth(text, font_name, font_size_pt) * PT_TO_MM


def _wrap_text_to_mm(
    text: str,
    max_width_mm: float,
    font_name: str,
    font_size_pt: float,
    *,
    allow_char_break: bool = True,
) -> tuple[list[str], bool]:
    """Wrap text deterministically to max_width_mm using actual ReportLab font metrics.

    Returns (lines, overflowed_single_token). Never silently truncates characters!
    """
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return [], False
    if max_width_mm <= 0.1:
        return [cleaned], True
    if _measure_mm(cleaned, font_name, font_size_pt) <= max_width_mm:
        return [cleaned], False

    words = cleaned.split(" ")
    lines: list[str] = []
    cur = ""
    hard_overflow = False
    for word in words:
        candidate = word if not cur else f"{cur} {word}"
        if _measure_mm(candidate, font_name, font_size_pt) <= max_width_mm:
            cur = candidate
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if _measure_mm(word, font_name, font_size_pt) <= max_width_mm:
            cur = word
        elif allow_char_break:
            # Break long unbroken token cleanly (never discard characters!)
            chunk = ""
            for ch in word:
                next_chunk = chunk + ch
                if _measure_mm(next_chunk, font_name, font_size_pt) <= max_width_mm:
                    chunk = next_chunk
                else:
                    if chunk:
                        lines.append(chunk)
                    if _measure_mm(ch, font_name, font_size_pt) > max_width_mm:
                        hard_overflow = True
                    chunk = ch
            cur = chunk
        else:
            lines.append(word)
            hard_overflow = True
    if cur:
        lines.append(cur)
    return lines, hard_overflow


def resolve_layout_mode(
    *,
    requested_mode: LayoutMode,
    width_mm: float,
    height_mm: float,
    has_fields: bool,
) -> Literal["VERTICAL", "HORIZONTAL", "CODE_ONLY"]:
    """Resolve effective layout mode from explicit choice or adaptive geometry."""
    if requested_mode == "CODE_ONLY" or not has_fields:
        return "CODE_ONLY"
    if requested_mode in ("VERTICAL", "HORIZONTAL"):
        return requested_mode
    # AUTO: square / narrow / tall labels stack vertically; wide landscape places code left
    if height_mm >= width_mm * 0.85:
        return "VERTICAL"
    return "HORIZONTAL"


def _field_display_text(field_key: str, values: dict[str, str | None]) -> str:
    raw = (values.get(field_key) or "").strip()
    if not raw:
        return ""
    if field_key == "batch" and not raw.lower().startswith("batch"):
        return f"Batch: {raw}"
    if field_key == "heat" and not raw.lower().startswith("heat"):
        return f"Heat: {raw}"
    return raw


def build_symbol_svg_fragment(
    *,
    payload: str,
    code_format: CodeFormat,
    error_level: ErrorLevel = "M",
) -> tuple[str, list[list[bool]], int, int, int]:
    """Generate crisp vector SVG (preserving quiet zone) and return matrix metadata."""
    if code_format == "QR":
        matrix, mod_w = _build_qr_matrix(payload, error_level)
        mod_h = mod_w
        qz = 4
    else:
        matrix, mod_w, mod_h = _build_dm_matrix(payload)
        qz = 2

    total_w = mod_w + 2 * qz
    total_h = mod_h + 2 * qz
    d_cmds = [
        f"M{x + qz},{y + qz}h1v1h-1z"
        for y, row in enumerate(matrix)
        for x, dark in enumerate(row)
        if dark
    ]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {total_w} {total_h}" shape-rendering="crispEdges">'
        f'<rect x="0" y="0" width="{total_w}" height="{total_h}" fill="#ffffff"/>'
        f'<path d="{"".join(d_cmds)}" fill="#000000"/></svg>'
    )
    return svg, matrix, mod_w, mod_h, qz


def compute_label_layout(
    *,
    payload: str,
    code_format: CodeFormat,
    width_mm: float,
    height_mm: float,
    symbol_size_mm: float,
    margin_mm: float,
    font_size_pt: float,
    fields: list[str],
    values: dict[str, str | None],
    layout_mode: LayoutMode = "AUTO",
    dpi: int = 300,
    error_level: ErrorLevel = "M",
    matrix_meta: tuple[int, int, int] | None = None,
) -> LabelLayoutResult:
    """Compute exact adaptive mm layout with real ReportLab font measurements.

    Guarantees:
    - Exact quiet zone preservation inside symbol_size_mm.
    - No silent truncation of target IDs (code).
    - No silent omission of any selected field.
    - Clear blocking errors + recommendations when space is insufficient.
    """
    errors: list[str] = []
    warnings: list[str] = []
    recommendations: list[str] = []

    if matrix_meta is None:
        if code_format == "QR":
            _, mod_w = _build_qr_matrix(payload, error_level)
            mod_h, qz = mod_w, 4
        else:
            _, mod_w, mod_h = _build_dm_matrix(payload)
            qz = 2
    else:
        mod_w, mod_h, qz = matrix_meta

    total_modules = max(mod_w + 2 * qz, mod_h + 2 * qz)
    module_count = max(mod_w, mod_h)

    inner_w = width_mm - 2 * margin_mm
    inner_h = height_mm - 2 * margin_mm
    if inner_w <= 0 or inner_h <= 0:
        errors.append("Margins exceed label dimensions. Reduce margin or increase label size.")
    if symbol_size_mm < 6.0:
        errors.append("Symbol size must be at least 6 mm for reliable industrial scanning.")
    if symbol_size_mm > inner_w + 1e-6 or symbol_size_mm > inner_h + 1e-6:
        errors.append(
            f"Symbol ({symbol_size_mm:g} mm) plus margins ({margin_mm:g} mm each side) "
            f"exceeds printable area ({max(0.0, inner_w):.1f} × {max(0.0, inner_h):.1f} mm)."
        )

    active_items: list[tuple[str, str]] = []
    if layout_mode != "CODE_ONLY":
        for key in fields:
            txt = _field_display_text(key, values)
            if txt:
                active_items.append((key, txt))

    resolved = resolve_layout_mode(
        requested_mode=layout_mode,
        width_mm=width_mm,
        height_mm=height_mm,
        has_fields=bool(active_items),
    )

    sym_mm = min(symbol_size_mm, max(1.0, inner_w), max(1.0, inner_h))
    module_size_mm = sym_mm / max(1, total_modules)
    dots_per_module = (module_size_mm / 25.4) * dpi

    if module_size_mm < 0.25:
        warnings.append(
            f"Physical module size ({module_size_mm:.2f} mm) is very small (<0.25 mm). "
            "Test on your actual printer/scanner or switch to Data Matrix / larger symbol."
        )
    elif module_size_mm < 0.35:
        warnings.append(
            f"Module size ({module_size_mm:.2f} mm) is compact (<0.35 mm). "
            "Verify print contrast and scanner distance before production runs."
        )
    if dots_per_module < 2.0:
        warnings.append(
            f"At {dpi} DPI, module width is only {dots_per_module:.1f} dots (<2 dots/module). "
            "Use 300/600 DPI or increase symbol size to avoid jagged modules."
        )
    elif dots_per_module < 3.0 and dpi == 203:
        warnings.append(
            f"At 203 DPI, module width is {dots_per_module:.1f} dots. "
            "300 DPI is recommended for sharp small labels."
        )

    gap_mm = 1.2 if min(width_mm, height_mm) <= 30 else (1.8 if width_mm <= 55 else 2.5)

    # Determine symbol coordinates and text bounding box
    if resolved == "CODE_ONLY":
        sym_x = (width_mm - sym_mm) / 2.0
        sym_y = (height_mm - sym_mm) / 2.0
        return LabelLayoutResult(
            is_valid=len(errors) == 0,
            resolved_layout=resolved,
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            symbol_x_mm=round(sym_x, 3),
            symbol_y_mm=round(sym_y, 3),
            symbol_size_mm=round(sym_mm, 3),
            module_count=module_count,
            quiet_zone_modules=qz,
            total_modules=total_modules,
            module_size_mm=round(module_size_mm, 4),
            dots_per_module=round(dots_per_module, 2),
            dpi=dpi,
            effective_font_pt=round(font_size_pt, 2),
            lines=[],
            errors=errors,
            warnings=warnings,
            recommendations=recommendations,
        )

    if resolved == "VERTICAL":
        sym_x = (width_mm - sym_mm) / 2.0
        sym_y = margin_mm
        text_box_x = margin_mm
        text_box_w = max(0.0, inner_w)
        text_box_y_top = margin_mm + sym_mm + gap_mm
        text_box_h = max(0.0, height_mm - margin_mm - text_box_y_top)
        align: Literal["left", "center", "right"] = "center"
        min_font_pt = 4.0 if min(width_mm, height_mm) <= 30 else 4.5
    else:  # HORIZONTAL
        sym_x = margin_mm
        sym_y = (height_mm - sym_mm) / 2.0
        text_box_x = margin_mm + sym_mm + gap_mm
        text_box_w = max(0.0, width_mm - margin_mm - text_box_x)
        text_box_y_top = margin_mm
        text_box_h = max(0.0, inner_h)
        align = "left"
        min_font_pt = 4.5

    if text_box_w < 3.0 or text_box_h < 2.2:
        errors.append(
            f"Not enough text space ({text_box_w:.1f} × {text_box_h:.1f} mm) "
            f"for {len(active_items)} selected field(s) in {resolved.title()} layout."
        )
        recommendations.append(
            "Reduce Symbol Size, switch to Vertical or Code-Only layout, "
            "or choose a larger label preset."
        )
        return LabelLayoutResult(
            is_valid=False,
            resolved_layout=resolved,
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            symbol_x_mm=round(sym_x, 3),
            symbol_y_mm=round(sym_y, 3),
            symbol_size_mm=round(sym_mm, 3),
            module_count=module_count,
            quiet_zone_modules=qz,
            total_modules=total_modules,
            module_size_mm=round(module_size_mm, 4),
            dots_per_module=round(dots_per_module, 2),
            dpi=dpi,
            effective_font_pt=round(min_font_pt, 2),
            lines=[],
            errors=errors,
            warnings=warnings,
            recommendations=recommendations,
        )

    def try_fit(pt_candidate: float) -> tuple[bool, list[LabelLine], list[str]]:
        built_raw: list[tuple[str, str, float, bool]] = []
        fit_issues: list[str] = []
        line_spacing = 1.24
        total_h = 0.0
        for key, txt in active_items:
            is_bold = key == "code"
            f_name = "Helvetica-Bold" if is_bold else "Helvetica"
            f_pt = pt_candidate if is_bold else max(min_font_pt, pt_candidate * 0.90)
            if is_bold:
                # Identifiers MUST NEVER wrap or truncate silently
                w_needed = _measure_mm(txt, f_name, f_pt)
                if w_needed > text_box_w + 0.05:
                    fit_issues.append(
                        f"Identifier '{txt}' ({w_needed:.1f} mm) exceeds "
                        f"available width ({text_box_w:.1f} mm) at {f_pt:.2f} pt."
                    )
                wrapped = [txt]
            else:
                wrapped, hard_ovf = _wrap_text_to_mm(
                    txt, text_box_w, f_name, f_pt, allow_char_break=True
                )
                if hard_ovf:
                    fit_issues.append(
                        f"Field '{key}' exceeds available width ({text_box_w:.1f} mm)."
                    )
            line_h = f_pt * PT_TO_MM * line_spacing
            for wline in wrapped:
                built_raw.append((key, wline, f_pt, is_bold))
                total_h += line_h
        if total_h > text_box_h + 0.08:
            fit_issues.append(
                f"Text height ({total_h:.1f} mm) exceeds available height ({text_box_h:.1f} mm)."
            )
            return False, [], fit_issues
        if fit_issues:
            return False, [], fit_issues

        # Vertically center text block in HORIZONTAL layout; top-align neatly in VERTICAL
        cur_y = (
            text_box_y_top + max(0.0, (text_box_h - total_h) / 2.0)
            if resolved == "HORIZONTAL"
            else text_box_y_top + max(0.0, (text_box_h - total_h) / 2.0)
        )
        out_lines: list[LabelLine] = []
        anchor_x = (text_box_x + text_box_w / 2.0) if align == "center" else text_box_x
        for key, wline, f_pt, is_bold in built_raw:
            line_h = f_pt * PT_TO_MM * line_spacing
            ascent_mm = f_pt * PT_TO_MM * 0.78
            baseline = cur_y + ascent_mm
            out_lines.append(
                LabelLine(
                    field_key=key,
                    text=wline,
                    x_mm=round(anchor_x, 3),
                    y_top_mm=round(cur_y, 3),
                    baseline_mm=round(baseline, 3),
                    font_size_pt=round(f_pt, 2),
                    bold=is_bold,
                    align=align,
                )
            )
            cur_y += line_h
        return True, out_lines, []

    chosen_pt = font_size_pt
    chosen_lines: list[LabelLine] = []
    last_issues: list[str] = []
    fitted = False
    pt = float(font_size_pt)
    while pt >= min_font_pt - 1e-6:
        ok, lns, issues = try_fit(max(min_font_pt, pt))
        if ok:
            chosen_pt = round(max(min_font_pt, pt), 2)
            chosen_lines = lns
            fitted = True
            break
        last_issues = issues
        if pt <= min_font_pt + 1e-6:
            break
        pt -= 0.25

    if not fitted:
        errors.extend(last_issues[:2])
        if len(active_items) > 1:
            recommendations.append(
                f"Too many fields ({len(active_items)}) for {width_mm:g}×{height_mm:g} mm. "
                "Keep only Target ID (or fewer fields), reduce symbol size, or use a larger preset."
            )
        else:
            recommendations.append(
                "Reduce symbol size, lower margin, or choose a wider/larger label preset."
            )
    elif chosen_pt < font_size_pt - 0.1:
        warnings.append(
            f"Font auto-scaled from {font_size_pt:g} pt to {chosen_pt:g} pt "
            "to keep all selected fields inside the label without clipping."
        )

    return LabelLayoutResult(
        is_valid=len(errors) == 0,
        resolved_layout=resolved,
        width_mm=width_mm,
        height_mm=height_mm,
        margin_mm=margin_mm,
        symbol_x_mm=round(sym_x, 3),
        symbol_y_mm=round(sym_y, 3),
        symbol_size_mm=round(sym_mm, 3),
        module_count=module_count,
        quiet_zone_modules=qz,
        total_modules=total_modules,
        module_size_mm=round(module_size_mm, 4),
        dots_per_module=round(dots_per_module, 2),
        dpi=dpi,
        effective_font_pt=chosen_pt,
        lines=chosen_lines,
        errors=errors,
        warnings=warnings,
        recommendations=recommendations,
    )


def render_printable_label_pdf(
    *,
    labels: list[dict[str, str | None]],
    code_format: CodeFormat,
    width_mm: float = 75.0,
    height_mm: float = 50.0,
    symbol_size_mm: float = 26.0,
    margin_mm: float = 2.5,
    font_size_pt: float = 8.0,
    layout_mode: LayoutMode = "AUTO",
    fields: list[str] | None = None,
    dpi: int = 300,
    cols: int = 2,
    rows: int = 5,
    gap_x_mm: float = 4.0,
    gap_y_mm: float = 4.0,
    start_position: int = 1,
    show_border: bool = True,
) -> bytes:
    """Render single or multi-page printable A4 PDF label sheet using adaptive mm layout."""
    buf = io.BytesIO()
    page_w, page_h = A4
    c = pdf_canvas.Canvas(buf, pagesize=A4)

    eff_fields = list(fields) if fields is not None else list(DEFAULT_LABEL_FIELDS)
    # On single-label PDF (cols=1, rows=1), size the page to exact physical mm dimensions
    # so thermal/label printers & PDF viewers see true 1:1 physical label bounds.
    is_single_label = cols == 1 and rows == 1 and len(labels) == 1
    if is_single_label:
        page_w_mm = width_mm
        page_h_mm = height_mm
        c.setPageSize((page_w_mm * rl_mm, page_h_mm * rl_mm))
        origin_x = 0.0
        origin_y_top = 0.0
    else:
        page_w_mm = page_w / rl_mm
        page_h_mm = page_h / rl_mm
        grid_w = cols * width_mm + (cols - 1) * gap_x_mm
        grid_h = rows * height_mm + (rows - 1) * gap_y_mm
        origin_x = max(5.0, (page_w_mm - grid_w) / 2.0)
        origin_y_top = max(5.0, (page_h_mm - grid_h) / 2.0)

    per_page = max(1, cols * rows)
    slot = max(0, start_position - 1)
    for idx, lbl in enumerate(labels):
        if idx > 0 and slot % per_page == 0:
            c.showPage()
        pos_in_page = slot % per_page
        col_i = pos_in_page % cols
        row_i = pos_in_page // cols
        x_mm = origin_x + col_i * (width_mm + gap_x_mm)
        y_top_mm = origin_y_top + row_i * (height_mm + gap_y_mm)
        y_mm = page_h_mm - y_top_mm - height_mm

        x_pt, y_pt = x_mm * rl_mm, y_mm * rl_mm
        w_pt, h_pt = width_mm * rl_mm, height_mm * rl_mm
        if show_border:
            c.setStrokeColorRGB(0.25, 0.30, 0.38)
            c.setLineWidth(0.5)
            c.rect(x_pt, y_pt, w_pt, h_pt)

        payload = lbl.get("payload") or ""
        lbl_fmt_raw = (lbl.get("code_format") or code_format).upper()
        lbl_fmt: CodeFormat = "DATA_MATRIX" if lbl_fmt_raw == "DATA_MATRIX" else "QR"
        if lbl_fmt == "QR":
            mat, mw = _build_qr_matrix(payload, "M")
            mh, qz = mw, 4
        else:
            mat, mw, mh = _build_dm_matrix(payload)
            qz = 2

        layout = compute_label_layout(
            payload=payload,
            code_format=lbl_fmt,
            width_mm=width_mm,
            height_mm=height_mm,
            symbol_size_mm=symbol_size_mm,
            margin_mm=margin_mm,
            font_size_pt=font_size_pt,
            fields=eff_fields,
            values=lbl,
            layout_mode=layout_mode,
            dpi=dpi,
            matrix_meta=(mw, mh, qz),
        )

        # Crisp vector quiet-zone white background + barcode modules
        total_mod = max(mw + 2 * qz, mh + 2 * qz)
        mod_pt = (layout.symbol_size_mm * rl_mm) / total_mod
        sx = x_pt + layout.symbol_x_mm * rl_mm
        sy_top = y_pt + h_pt - layout.symbol_y_mm * rl_mm
        c.setFillColorRGB(1, 1, 1)
        c.rect(
            sx,
            sy_top - layout.symbol_size_mm * rl_mm,
            layout.symbol_size_mm * rl_mm,
            layout.symbol_size_mm * rl_mm,
            stroke=0,
            fill=1,
        )
        c.setFillColorRGB(0, 0, 0)
        for my, mrow in enumerate(mat):
            for mx, dark in enumerate(mrow):
                if dark:
                    rx = sx + (mx + qz) * mod_pt
                    ry = sy_top - (my + qz + 1) * mod_pt
                    c.rect(rx, ry, mod_pt + 0.05, mod_pt + 0.05, stroke=0, fill=1)

        # Exact ReportLab text placement matching live SVG preview 1:1
        c.setFillColorRGB(0.08, 0.12, 0.20)
        for ln in layout.lines:
            fname = "Helvetica-Bold" if ln.bold else "Helvetica"
            c.setFont(fname, ln.font_size_pt)
            lx = x_pt + ln.x_mm * rl_mm
            ly = y_pt + h_pt - ln.baseline_mm * rl_mm
            if ln.align == "center":
                c.drawCentredString(lx, ly, ln.text)
            elif ln.align == "right":
                c.drawRightString(lx, ly, ln.text)
            else:
                c.drawString(lx, ly, ln.text)
        slot += 1

    c.save()
    return buf.getvalue()


def build_bulk_zip(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, raw in entries:
            zf.writestr(name, raw)
    return buf.getvalue()
