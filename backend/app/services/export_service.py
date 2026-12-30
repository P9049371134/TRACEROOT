"""Streaming CSV, Excel (XLSX), and PDF report exporters with formula-injection protection."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
MAX_EXPORT_ROWS = 10_000


def sanitize_spreadsheet_cell(value: Any) -> str:
    """Prevent CSV/XLSX formula injection (OWASP CWE-1236)."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in _FORMULA_PREFIXES:
        return f"'{s}"
    return s


def export_csv(
    *,
    title: str,
    factory_name: str,
    generated_at_local: str,
    filters_summary: str,
    headers: list[str],
    rows: list[list[Any]],
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([sanitize_spreadsheet_cell(title)])
    writer.writerow(["Factory", sanitize_spreadsheet_cell(factory_name)])
    writer.writerow(["Generated", sanitize_spreadsheet_cell(generated_at_local)])
    if filters_summary:
        writer.writerow(["Filters", sanitize_spreadsheet_cell(filters_summary)])
    writer.writerow([])
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    for row in rows[:MAX_EXPORT_ROWS]:
        writer.writerow([sanitize_spreadsheet_cell(cell) for cell in row])
    if len(rows) > MAX_EXPORT_ROWS:
        writer.writerow([f"TRUNCATED: Export capped at {MAX_EXPORT_ROWS} rows."])
    return buf.getvalue().encode("utf-8-sig")


def export_xlsx(
    *,
    title: str,
    factory_name: str,
    generated_at_local: str,
    filters_summary: str,
    headers: list[str],
    rows: list[list[Any]],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([sanitize_spreadsheet_cell(title)])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append(["Factory", sanitize_spreadsheet_cell(factory_name)])
    ws.append(["Generated", sanitize_spreadsheet_cell(generated_at_local)])
    if filters_summary:
        ws.append(["Filters", sanitize_spreadsheet_cell(filters_summary)])
    ws.append([])

    header_row_idx = ws.max_row + 1
    ws.append([sanitize_spreadsheet_cell(h) for h in headers])
    for col_idx in range(1, len(headers) + 1):
        ws.cell(row=header_row_idx, column=col_idx).font = Font(bold=True)

    for row in rows[:MAX_EXPORT_ROWS]:
        ws.append([sanitize_spreadsheet_cell(cell) for cell in row])
    if len(rows) > MAX_EXPORT_ROWS:
        ws.append([f"TRUNCATED: Export capped at {MAX_EXPORT_ROWS} rows."])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_pdf(
    *,
    title: str,
    factory_name: str,
    generated_at_local: str,
    filters_summary: str,
    headers: list[str],
    rows: list[list[Any]],
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=28, bottomMargin=24
    )
    styles = getSampleStyleSheet()
    elements: list[Any] = [
        Paragraph(f"<b>TRACEROOT 2.0 — {xml_escape(title)}</b>", styles["Title"]),
        Paragraph(
            f"Factory: {xml_escape(factory_name)} &nbsp;|&nbsp; "
            f"Generated: {xml_escape(generated_at_local)}"
            + (
                f" &nbsp;|&nbsp; Filters: {xml_escape(filters_summary)}"
                if filters_summary
                else ""
            ),
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]

    table_data = [[str(h) for h in headers]]
    for row in rows[:500]:  # safeguard memory for large ad-hoc PDFs
        table_data.append(["" if c is None else str(c)[:48] for c in row])

    tbl = Table(table_data, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1b2538")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    elements.append(tbl)
    if len(rows) > 500:
        elements.append(Spacer(1, 8))
        elements.append(
            Paragraph(
                f"Note: Showing first 500 of {len(rows)} rows in PDF. "
                "Export CSV/XLSX for the complete dataset.",
                styles["Italic"],
            )
        )
    doc.build(elements)
    return buf.getvalue()


def format_local_timestamp(dt: datetime, tz_label: str) -> str:
    return f"{dt.strftime('%d %b %Y, %H:%M')} ({tz_label})"
