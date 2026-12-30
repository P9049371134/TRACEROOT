"""Printable Delivery Challan & Packing List PDF generator using ReportLab."""

from __future__ import annotations

import io
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


def render_delivery_challan_pdf(
    *,
    factory_name: str,
    factory_address: str | None,
    factory_gstin: str | None,
    customer_name: str,
    customer_address: str | None,
    customer_gstin: str | None,
    challan_ref: str,
    dispatch_code: str,
    dispatch_date: str,
    sales_order_code: str,
    vehicle_number: str | None,
    transporter_name: str | None,
    status: str,
    items: list[dict[str, Any]],
) -> bytes:
    """Render an A4 Delivery Challan & Packing List PDF (no internal costs exposed)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Header band
    c.setFillColor(colors.HexColor("#1b2533"))
    c.rect(0, height - 30 * mm, width, 30 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(16 * mm, height - 13 * mm, factory_name)
    c.setFont("Helvetica", 8.5)
    if factory_address:
        c.drawString(16 * mm, height - 19 * mm, factory_address[:95])
    if factory_gstin:
        c.drawString(16 * mm, height - 24 * mm, f"GSTIN: {factory_gstin}")

    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(width - 16 * mm, height - 13 * mm, "DELIVERY CHALLAN")
    c.setFont("Helvetica", 8.5)
    c.drawRightString(width - 16 * mm, height - 19 * mm, f"DC: {challan_ref} ({dispatch_code})")
    c.drawRightString(width - 16 * mm, height - 24 * mm, f"Date: {dispatch_date}  |  {status}")

    # Consignee + Logistics
    y = height - 42 * mm
    c.setFillColor(colors.HexColor("#1d2430"))
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(16 * mm, y, "CONSIGNEE:")
    c.drawString(115 * mm, y, "LOGISTICS & ORDER:")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(16 * mm, y - 5 * mm, customer_name[:48])
    c.setFont("Helvetica", 8.5)
    if customer_address:
        c.drawString(16 * mm, y - 10 * mm, customer_address[:60])
    if customer_gstin:
        c.drawString(16 * mm, y - 15 * mm, f"GSTIN: {customer_gstin}")
    c.drawString(115 * mm, y - 5 * mm, f"Sales Order: {sales_order_code}")
    c.drawString(115 * mm, y - 10 * mm, f"Vehicle: {vehicle_number or '—'}")
    c.drawString(115 * mm, y - 15 * mm, f"Transporter: {transporter_name or '—'}")

    # Packing List Table
    y -= 28 * mm
    c.setFillColor(colors.HexColor("#e4e8ee"))
    c.rect(16 * mm, y - 6 * mm, width - 32 * mm, 7 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#1b2533"))
    c.setFont("Helvetica-Bold", 8)
    c.drawString(18 * mm, y - 4 * mm, "#")
    c.drawString(26 * mm, y - 4 * mm, "Serial No.")
    c.drawString(64 * mm, y - 4 * mm, "Product / Line Specification")
    c.drawString(138 * mm, y - 4 * mm, "SO Line")
    c.drawRightString(width - 18 * mm, y - 4 * mm, "QC / Qty")

    y -= 11 * mm
    c.setFont("Helvetica", 8.5)
    for idx, it in enumerate(items, start=1):
        if y < 35 * mm:
            c.showPage()
            y = height - 25 * mm
        c.setFillColor(colors.HexColor("#1d2430"))
        c.drawString(18 * mm, y, str(idx))
        c.drawString(26 * mm, y, str(it.get("serial_number") or "—")[:24])
        c.drawString(64 * mm, y, str(it.get("spec") or "—")[:42])
        c.drawString(138 * mm, y, f"Line {int(it.get('line_index', 0)) + 1}")
        c.drawRightString(width - 18 * mm, y, f"{it.get('qc', 'PASSED')} / {it.get('quantity', '1')}")
        c.setStrokeColor(colors.HexColor("#e4e8ee"))
        c.line(16 * mm, y - 2 * mm, width - 16 * mm, y - 2 * mm)
        y -= 7 * mm

    # Total & Signatures
    y -= 8 * mm
    c.setFont("Helvetica-Bold", 9)
    c.drawString(16 * mm, y, f"Total Dispatched Units: {len(items)}")
    y -= 22 * mm
    c.setStrokeColor(colors.HexColor("#94a3b8"))
    c.line(16 * mm, y, 76 * mm, y)
    c.line(width - 76 * mm, y, width - 16 * mm, y)
    c.setFont("Helvetica", 8)
    c.drawString(16 * mm, y - 4 * mm, "Prepared / Authorized Signatory")
    c.drawRightString(width - 16 * mm, y - 4 * mm, "Receiver Acknowledgement & Stamp")

    c.showPage()
    c.save()
    return buf.getvalue()
