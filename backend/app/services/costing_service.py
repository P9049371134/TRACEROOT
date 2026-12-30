"""Exact Decimal manufacturing cost estimation & customer-facing Quotation PDF renderer.

Prevents double counting of electricity/labour/consumables/maintenance already baked into
a machine's hourly_operating_cost_inr, cleanly distinguishes profit margin from markup,
and strictly hides all internal costs/profit/margin from customer-facing PDFs.
"""

from __future__ import annotations

import io
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

ZERO = Decimal("0")
TWO_DP = Decimal("0.01")
FOUR_DP = Decimal("0.0001")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def calculate_manufacturing_cost(
    *,
    quantity: Decimal,
    supply_mode: str = "FACTORY_INVENTORY",
    material_cost_per_unit_inr: Decimal = ZERO,
    scrap_weight_kg_per_unit: Decimal = ZERO,
    scrap_recovery_rate_per_kg_inr: Decimal = ZERO,
    cutting_perimeter_mm: Decimal = ZERO,
    cutting_speed_mm_per_min: Decimal = ZERO,
    pierce_count: int = 0,
    piercing_time_sec: Decimal = ZERO,
    piercing_cost_inr: Decimal = ZERO,
    setup_time_minutes: Decimal = ZERO,
    setup_cost_inr: Decimal = ZERO,
    hourly_operating_cost_inr: Decimal = ZERO,
    electricity_cost_per_hr_inr: Decimal = ZERO,
    labour_cost_per_hr_inr: Decimal = ZERO,
    consumables_cost_per_hr_inr: Decimal = ZERO,
    maintenance_cost_per_hr_inr: Decimal = ZERO,
    includes_in_hourly: dict[str, bool] | None = None,
    secondary_ops_inr: Decimal = ZERO,
    inspection_inr: Decimal = ZERO,
    packaging_inr: Decimal = ZERO,
    transport_inr: Decimal = ZERO,
    overhead_pct: Decimal = ZERO,
    pricing_mode: str = "MARGIN",
    target_pct: Decimal = Decimal("20"),
    manual_unit_price_inr: Decimal | None = None,
) -> dict[str, Any]:
    """Calculate exact Decimal cost breakdown & selling price (margin vs markup)."""
    inc = includes_in_hourly or {}
    qty = max(Decimal("0.0001"), quantity)

    # Material cost (zero when customer supplies raw material)
    material_total = (
        ZERO if supply_mode == "CUSTOMER_SUPPLIED" else _q2(material_cost_per_unit_inr * qty)
    )
    scrap_credit = (
        ZERO
        if supply_mode == "CUSTOMER_SUPPLIED"
        else _q2(scrap_weight_kg_per_unit * scrap_recovery_rate_per_kg_inr * qty)
    )

    # Cutting + piercing time (minutes)
    cut_min_per_unit = (
        (cutting_perimeter_mm / cutting_speed_mm_per_min)
        if cutting_speed_mm_per_min > ZERO and cutting_perimeter_mm > ZERO
        else ZERO
    )
    pierce_min_per_unit = (Decimal(pierce_count) * piercing_time_sec) / Decimal("60")
    total_run_minutes = (cut_min_per_unit + pierce_min_per_unit) * qty
    total_run_hours = total_run_minutes / Decimal("60")
    total_pierces = pierce_count * int(qty.to_integral_value(rounding=ROUND_HALF_UP))

    # Avoid double-counting categories already included in hourly_operating_cost_inr
    machine_base = _q2(hourly_operating_cost_inr * total_run_hours)
    elec_cost = ZERO if inc.get("electricity") else _q2(electricity_cost_per_hr_inr * total_run_hours)
    labour_cost = ZERO if inc.get("labour") else _q2(labour_cost_per_hr_inr * total_run_hours)
    cons_cost = ZERO if inc.get("consumables") else _q2(consumables_cost_per_hr_inr * total_run_hours)
    maint_cost = ZERO if inc.get("maintenance") else _q2(maintenance_cost_per_hr_inr * total_run_hours)
    pierce_cost = _q2(piercing_cost_inr * Decimal(total_pierces))

    subtotal_direct = (
        material_total
        + setup_cost_inr
        + machine_base
        + elec_cost
        + labour_cost
        + cons_cost
        + maint_cost
        + pierce_cost
        + secondary_ops_inr
        + inspection_inr
        + packaging_inr
        + transport_inr
        - scrap_credit
    )
    subtotal_direct = max(ZERO, _q2(subtotal_direct))
    overhead_inr = _q2(subtotal_direct * (overhead_pct / Decimal("100")))
    total_internal_cost = _q2(subtotal_direct + overhead_inr)
    unit_internal_cost = _q2(total_internal_cost / qty)

    # Selling price: strictly distinguish PROFIT MARGIN from MARKUP
    mode = pricing_mode.upper()
    if mode == "MANUAL" and manual_unit_price_inr is not None:
        unit_price = _q2(manual_unit_price_inr)
    elif mode == "MARKUP":
        unit_price = _q2(unit_internal_cost * (Decimal("1") + target_pct / Decimal("100")))
    else:  # MARGIN: price = cost / (1 - margin)
        if target_pct >= Decimal("100"):
            raise ValueError("Profit margin percentage must be less than 100%.")
        denom = Decimal("1") - (target_pct / Decimal("100"))
        unit_price = _q2(unit_internal_cost / denom) if denom > ZERO else unit_internal_cost

    line_total = _q2(unit_price * qty)
    profit = _q2(line_total - total_internal_cost)
    actual_margin_pct = (
        _q2((profit / line_total) * Decimal("100")) if line_total > ZERO else None
    )
    actual_markup_pct = (
        _q2((profit / total_internal_cost) * Decimal("100"))
        if total_internal_cost > ZERO
        else None
    )

    return {
        "quantity": str(qty),
        "supply_mode": supply_mode,
        "material_cost_inr": str(_q2(material_total)),
        "scrap_recovery_credit_inr": str(_q2(scrap_credit)),
        "setup_cost_inr": str(_q2(setup_cost_inr)),
        "setup_time_minutes": str(setup_time_minutes),
        "total_run_minutes": str(_q2(total_run_minutes)),
        "machine_operating_cost_inr": str(_q2(machine_base)),
        "electricity_cost_inr": str(_q2(elec_cost)),
        "labour_cost_inr": str(_q2(labour_cost)),
        "consumables_cost_inr": str(_q2(cons_cost)),
        "maintenance_cost_inr": str(_q2(maint_cost)),
        "piercing_cost_inr": str(_q2(pierce_cost)),
        "excluded_double_count_categories": [k for k, v in inc.items() if v],
        "secondary_ops_inr": str(_q2(secondary_ops_inr)),
        "inspection_inr": str(_q2(inspection_inr)),
        "packaging_inr": str(_q2(packaging_inr)),
        "transport_inr": str(_q2(transport_inr)),
        "overhead_inr": str(overhead_inr),
        "total_internal_cost_inr": str(total_internal_cost),
        "unit_internal_cost_inr": str(unit_internal_cost),
        "pricing_mode": mode,
        "target_pct": str(target_pct),
        "unit_price_inr": str(unit_price),
        "line_total_inr": str(line_total),
        "profit_inr": str(profit),
        "actual_margin_pct": str(actual_margin_pct) if actual_margin_pct is not None else None,
        "actual_markup_pct": str(actual_markup_pct) if actual_markup_pct is not None else None,
    }


def render_quotation_pdf(
    *,
    factory_name: str,
    factory_address: str | None,
    factory_gstin: str | None,
    customer_name: str,
    customer_address: str | None,
    customer_gstin: str | None,
    quote_code: str,
    revision_number: int,
    valid_until: str | None,
    delivery_estimate: str | None,
    payment_terms: str | None,
    tax_name: str | None,
    tax_rate_pct: str,
    subtotal_inr: str,
    discount_amount_inr: str,
    taxable_amount_inr: str,
    tax_amount_inr: str,
    grand_total_inr: str,
    lines: list[dict[str, Any]],
    notes: str | None = None,
    conditions: str | None = None,
) -> bytes:
    """Generate a clean customer-facing Quotation PDF (ZERO internal cost/profit/margin leaked!)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4

    # Header bar
    c.setFillColor(colors.HexColor("#1b2533"))
    c.rect(0, height - 32 * mm, width, 32 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(16 * mm, height - 14 * mm, factory_name)
    c.setFont("Helvetica", 8.5)
    if factory_address:
        c.drawString(16 * mm, height - 20 * mm, factory_address[:100])
    if factory_gstin:
        c.drawString(16 * mm, height - 25 * mm, f"GSTIN: {factory_gstin}")

    c.setFont("Helvetica-Bold", 14)
    c.drawRightString(width - 16 * mm, height - 14 * mm, "QUOTATION")
    c.setFont("Helvetica", 9)
    c.drawRightString(width - 16 * mm, height - 20 * mm, f"{quote_code}  (Rev {revision_number})")
    if valid_until:
        c.drawRightString(width - 16 * mm, height - 25 * mm, f"Valid Until: {valid_until}")

    # Customer block
    y = height - 44 * mm
    c.setFillColor(colors.HexColor("#1d2430"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(16 * mm, y, "PREPARED FOR:")
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(16 * mm, y - 5 * mm, customer_name)
    c.setFont("Helvetica", 8.5)
    if customer_address:
        c.drawString(16 * mm, y - 10 * mm, customer_address[:100])
    if customer_gstin:
        c.drawString(16 * mm, y - 15 * mm, f"GSTIN: {customer_gstin}")

    # Line items table header (NO internal cost, profit, or margin!)
    y -= 28 * mm
    c.setFillColor(colors.HexColor("#e4e8ee"))
    c.rect(16 * mm, y - 6 * mm, width - 32 * mm, 7 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor("#1b2533"))
    c.setFont("Helvetica-Bold", 8)
    c.drawString(18 * mm, y - 4 * mm, "#")
    c.drawString(26 * mm, y - 4 * mm, "Description")
    c.drawString(108 * mm, y - 4 * mm, "HSN/SAC")
    c.drawRightString(135 * mm, y - 4 * mm, "Qty")
    c.drawRightString(162 * mm, y - 4 * mm, "Rate (INR)")
    c.drawRightString(width - 18 * mm, y - 4 * mm, "Amount (INR)")

    y -= 11 * mm
    c.setFont("Helvetica", 8.5)
    for ln in lines:
        c.setFillColor(colors.HexColor("#1d2430"))
        c.drawString(18 * mm, y, str(ln["line_number"]))
        c.drawString(26 * mm, y, str(ln["description"])[:48])
        c.drawString(108 * mm, y, str(ln.get("hsn_sac_code") or "—"))
        c.drawRightString(135 * mm, y, f"{ln['quantity']} {ln.get('unit', 'pcs')}")
        c.drawRightString(162 * mm, y, str(ln["unit_price_inr"]))
        c.drawRightString(width - 18 * mm, y, str(ln["line_total_inr"]))
        c.setStrokeColor(colors.HexColor("#e4e8ee"))
        c.line(16 * mm, y - 2 * mm, width - 16 * mm, y - 2 * mm)
        y -= 7 * mm

    # Totals block
    y -= 6 * mm
    rx = width - 18 * mm
    lx = 128 * mm
    c.setFont("Helvetica", 9)
    for label, val in [
        ("Subtotal:", f"INR {subtotal_inr}"),
        ("Discount:", f"- INR {discount_amount_inr}"),
        ("Taxable Amount:", f"INR {taxable_amount_inr}"),
        (f"{tax_name or 'Tax'} ({tax_rate_pct}%):", f"INR {tax_amount_inr}"),
    ]:
        c.drawString(lx, y, label)
        c.drawRightString(rx, y, val)
        y -= 5.5 * mm

    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(colors.HexColor("#065f46"))
    c.drawString(lx, y - 1 * mm, "Grand Total:")
    c.drawRightString(rx, y - 1 * mm, f"INR {grand_total_inr}")

    # Terms
    y -= 16 * mm
    c.setFillColor(colors.HexColor("#1d2430"))
    c.setFont("Helvetica-Bold", 8.5)
    if delivery_estimate:
        c.drawString(16 * mm, y, f"Delivery Estimate: {delivery_estimate}")
        y -= 5 * mm
    if payment_terms:
        c.drawString(16 * mm, y, f"Payment Terms: {payment_terms}")
        y -= 5 * mm
    c.setFont("Helvetica", 8)
    if notes:
        c.drawString(16 * mm, y, f"Notes: {notes[:110]}")
        y -= 5 * mm
    if conditions:
        c.drawString(16 * mm, y, f"Conditions: {conditions[:110]}")

    # Signature line
    c.setFont("Helvetica-Bold", 8.5)
    c.drawRightString(width - 16 * mm, 28 * mm, f"For {factory_name}")
    c.line(width - 70 * mm, 18 * mm, width - 16 * mm, 18 * mm)
    c.setFont("Helvetica", 7.5)
    c.drawRightString(width - 16 * mm, 14 * mm, "Authorized Signatory")

    c.showPage()
    c.save()
    return buf.getvalue()
