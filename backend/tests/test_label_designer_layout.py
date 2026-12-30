"""Comprehensive tests for adaptive industrial label designer layout & PDF rendering."""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
from app.services.barcode_service import (
    compute_label_layout,
    decode_barcode_bytes,
    render_printable_label_pdf,
)
from PIL import Image

PRESETS = [
    ("20x20", 20.0, 20.0, 13.0, 1.2, 5.0, "VERTICAL", ["code"]),
    ("25x25", 25.0, 25.0, 16.5, 1.5, 5.5, "VERTICAL", ["code"]),
    ("30x30", 30.0, 30.0, 18.0, 1.5, 5.5, "VERTICAL", ["code", "grade"]),
    ("50x30", 50.0, 30.0, 22.0, 2.0, 7.0, "HORIZONTAL", ["code", "grade", "batch", "heat"]),
    (
        "75x50",
        75.0,
        50.0,
        30.0,
        2.5,
        8.0,
        "HORIZONTAL",
        ["code", "factory_name", "grade", "batch", "heat"],
    ),
    (
        "100x50",
        100.0,
        50.0,
        38.0,
        3.0,
        9.0,
        "HORIZONTAL",
        ["code", "factory_name", "grade", "batch", "heat", "dimensions"],
    ),
]

SAMPLE_VALUES = {
    "code": "MAT-000171",
    "factory_name": "TRACEROOT Precision Fabrication Pvt Ltd",
    "grade": "Stainless Steel 304",
    "batch": "BAT-000037",
    "heat": "HT-CONN-304R",
    "dimensions": "2500×1250×3 mm",
}


def _extract_mediabox_mm(pdf_bytes: bytes) -> tuple[float, float]:
    m = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", pdf_bytes)
    assert m is not None, "PDF missing MediaBox"
    pt_to_mm = 25.4 / 72.0
    return float(m.group(1)) * pt_to_mm, float(m.group(2)) * pt_to_mm


@pytest.mark.parametrize("code_format", ["QR", "DATA_MATRIX"])
@pytest.mark.parametrize("key,w,h,sym,margin,font_pt,expected_mode,fields", PRESETS)
def test_all_presets_layout_pdf_and_barcode_decode(
    code_format: str,
    key: str,
    w: float,
    h: float,
    sym: float,
    margin: float,
    font_pt: float,
    expected_mode: str,
    fields: list[str],
) -> None:
    payload = f"IDN-LBL-{key.upper()}"
    layout = compute_label_layout(
        payload=payload,
        code_format=code_format,  # type: ignore[arg-type]
        width_mm=w,
        height_mm=h,
        symbol_size_mm=sym,
        margin_mm=margin,
        font_size_pt=font_pt,
        fields=fields,
        values=SAMPLE_VALUES,
        layout_mode="AUTO",
        dpi=300,
    )
    assert layout.is_valid, f"{key} {code_format} invalid: {layout.errors}"
    assert layout.resolved_layout == expected_mode
    # Every selected field must appear in rendered lines (zero silent omission!)
    present_keys = {ln.field_key for ln in layout.lines}
    for f in fields:
        assert f in present_keys, f"{key} {code_format} silently dropped field {f}"
    # Identifier must never be truncated
    code_lines = [ln.text for ln in layout.lines if ln.field_key == "code"]
    assert code_lines == [SAMPLE_VALUES["code"]]
    # Symbol box must stay strictly within label bounds
    assert layout.symbol_x_mm >= margin - 0.05
    assert layout.symbol_y_mm >= margin - 0.05
    assert layout.symbol_x_mm + layout.symbol_size_mm <= w - margin + 0.05
    assert layout.symbol_y_mm + layout.symbol_size_mm <= h - margin + 0.05

    # Render exact physical single-label PDF & verify dimensions + barcode decode
    pdf_bytes = render_printable_label_pdf(
        labels=[{**SAMPLE_VALUES, "payload": payload, "code_format": code_format}],
        code_format=code_format,  # type: ignore[arg-type]
        width_mm=w,
        height_mm=h,
        symbol_size_mm=sym,
        margin_mm=margin,
        font_size_pt=font_pt,
        layout_mode="AUTO",
        fields=fields,
        dpi=300,
        cols=1,
        rows=1,
        show_border=True,
    )
    pw_mm, ph_mm = _extract_mediabox_mm(pdf_bytes)
    assert abs(pw_mm - w) < 0.25, f"Expected width {w} mm, got {pw_mm:.2f} mm"
    assert abs(ph_mm - h) < 0.25, f"Expected height {h} mm, got {ph_mm:.2f} mm"

    # Rasterize PDF with pdftoppm and independently decode via zxing-cpp
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "label.pdf"
        pdf_path.write_bytes(pdf_bytes)
        out_prefix = str(Path(tmp) / "page")
        pdftoppm_bin = shutil.which("pdftoppm")
        assert pdftoppm_bin is not None, "pdftoppm required for rendered PDF barcode decode"
        subprocess.run(  # noqa: S603
            [pdftoppm_bin, "-png", "-r", "300", "-singlefile", str(pdf_path), out_prefix],
            check=True,
            capture_output=True,
        )
        png_bytes = (Path(tmp) / "page.png").read_bytes()
        img = Image.open(io.BytesIO(png_bytes))
        assert img.width > 100 and img.height > 100
        decoded = decode_barcode_bytes(png_bytes)
        assert any(txt == payload for _, txt in decoded), (
            f"{key} {code_format} failed decode from rendered PDF; got {decoded}"
        )


def test_long_factory_name_wraps_without_silent_truncation() -> None:
    long_name = "Maharashtra Precision Sheet Metal Fabrication & Laser Engineering Works Pvt Ltd"
    layout = compute_label_layout(
        payload="IDN-LONG-NAME",
        code_format="QR",
        width_mm=75.0,
        height_mm=50.0,
        symbol_size_mm=28.0,
        margin_mm=2.5,
        font_size_pt=8.0,
        fields=["code", "factory_name", "grade", "batch", "heat"],
        values={**SAMPLE_VALUES, "factory_name": long_name},
        layout_mode="HORIZONTAL",
        dpi=300,
    )
    assert layout.is_valid
    factory_text = " ".join(ln.text for ln in layout.lines if ln.field_key == "factory_name")
    assert "Maharashtra" in factory_text and "Pvt Ltd" in factory_text
    assert sum(1 for ln in layout.lines if ln.field_key == "factory_name") >= 2


def test_incompatible_small_label_with_too_many_fields_blocks_with_recommendation() -> None:
    layout = compute_label_layout(
        payload="IDN-OVERFULL",
        code_format="QR",
        width_mm=20.0,
        height_mm=20.0,
        symbol_size_mm=14.0,
        margin_mm=1.2,
        font_size_pt=8.0,
        fields=["code", "factory_name", "grade", "batch", "heat", "dimensions"],
        values=SAMPLE_VALUES,
        layout_mode="VERTICAL",
        dpi=203,
    )
    assert not layout.is_valid
    assert len(layout.errors) >= 1
    assert len(layout.recommendations) >= 1


def test_code_only_mode_centers_symbol_and_suppresses_text() -> None:
    layout = compute_label_layout(
        payload="IDN-CODE-ONLY",
        code_format="DATA_MATRIX",
        width_mm=40.0,
        height_mm=25.0,
        symbol_size_mm=18.0,
        margin_mm=2.0,
        font_size_pt=8.0,
        fields=["code", "grade"],
        values=SAMPLE_VALUES,
        layout_mode="CODE_ONLY",
        dpi=600,
    )
    assert layout.is_valid
    assert layout.resolved_layout == "CODE_ONLY"
    assert layout.lines == []
    assert abs(layout.symbol_x_mm - (40.0 - 18.0) / 2.0) < 0.05
    assert abs(layout.symbol_y_mm - (25.0 - 18.0) / 2.0) < 0.05


def test_203_dpi_warning_on_compact_symbol() -> None:
    layout = compute_label_layout(
        payload="IDN-COMPACT-203",
        code_format="QR",
        width_mm=20.0,
        height_mm=20.0,
        symbol_size_mm=9.0,
        margin_mm=1.2,
        font_size_pt=5.0,
        fields=["code"],
        values=SAMPLE_VALUES,
        layout_mode="VERTICAL",
        dpi=203,
    )
    assert layout.is_valid
    assert any("203 DPI" in w for w in layout.warnings)
