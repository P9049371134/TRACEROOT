"""Unit tests for Phase 5 Decimal costing, anti-double-counting, margin vs markup & PDF redaction."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.costing_service import calculate_manufacturing_cost, render_quotation_pdf


def test_margin_vs_markup_exact_decimal() -> None:
    margin_res = calculate_manufacturing_cost(
        quantity=Decimal("10"),
        material_cost_per_unit_inr=Decimal("100.00"),
        pricing_mode="MARGIN",
        target_pct=Decimal("20"),
    )
    # cost = 100, 20% margin => price = 100 / 0.80 = 125.00
    assert margin_res["unit_internal_cost_inr"] == "100.00"
    assert margin_res["unit_price_inr"] == "125.00"
    assert margin_res["actual_margin_pct"] == "20.00"
    assert margin_res["actual_markup_pct"] == "25.00"

    markup_res = calculate_manufacturing_cost(
        quantity=Decimal("10"),
        material_cost_per_unit_inr=Decimal("100.00"),
        pricing_mode="MARKUP",
        target_pct=Decimal("20"),
    )
    # cost = 100, 20% markup => price = 120.00
    assert markup_res["unit_price_inr"] == "120.00"
    assert markup_res["actual_markup_pct"] == "20.00"
    assert markup_res["actual_margin_pct"] == "16.67"


def test_no_double_counting_when_included_in_hourly_rate() -> None:
    res = calculate_manufacturing_cost(
        quantity=Decimal("1"),
        cutting_perimeter_mm=Decimal("6000"),
        cutting_speed_mm_per_min=Decimal("100"),  # 60 min = 1 hour
        hourly_operating_cost_inr=Decimal("1000.00"),
        electricity_cost_per_hr_inr=Decimal("250.00"),
        labour_cost_per_hr_inr=Decimal("300.00"),
        consumables_cost_per_hr_inr=Decimal("150.00"),
        maintenance_cost_per_hr_inr=Decimal("100.00"),
        includes_in_hourly={"electricity": True, "labour": True},
        pricing_mode="MARKUP",
        target_pct=Decimal("0"),
    )
    assert res["machine_operating_cost_inr"] == "1000.00"
    assert res["electricity_cost_inr"] == "0.00"
    assert res["labour_cost_inr"] == "0.00"
    assert res["consumables_cost_inr"] == "150.00"
    assert res["maintenance_cost_inr"] == "100.00"
    assert res["total_internal_cost_inr"] == "1250.00"
    assert set(res["excluded_double_count_categories"]) == {"electricity", "labour"}


def test_customer_supplied_material_zeroes_material_and_scrap() -> None:
    res = calculate_manufacturing_cost(
        quantity=Decimal("5"),
        supply_mode="CUSTOMER_SUPPLIED",
        material_cost_per_unit_inr=Decimal("500.00"),
        scrap_weight_kg_per_unit=Decimal("2.0"),
        scrap_recovery_rate_per_kg_inr=Decimal("40.00"),
        setup_cost_inr=Decimal("200.00"),
        pricing_mode="MARKUP",
        target_pct=Decimal("0"),
    )
    assert res["material_cost_inr"] == "0.00"
    assert res["scrap_recovery_credit_inr"] == "0.00"
    assert res["total_internal_cost_inr"] == "200.00"


def test_margin_100_percent_rejected() -> None:
    with pytest.raises(ValueError, match="less than 100%"):
        calculate_manufacturing_cost(
            quantity=Decimal("1"),
            material_cost_per_unit_inr=Decimal("100.00"),
            pricing_mode="MARGIN",
            target_pct=Decimal("100"),
        )


def test_customer_quotation_pdf_hides_internal_costs() -> None:
    pdf_bytes = render_quotation_pdf(
        factory_name="TRACEROOT Industries",
        factory_address="Pune, Maharashtra",
        factory_gstin="27AAACT0000A1Z5",
        customer_name="Sahyadri Machines Pvt Ltd",
        customer_address="Chakan MIDC",
        customer_gstin="27BBBCM0000B1Z9",
        quote_code="QTN-000001",
        revision_number=1,
        valid_until="2027-01-30",
        delivery_estimate="10 working days",
        payment_terms="30 days net",
        tax_name="GST",
        tax_rate_pct="18.000",
        subtotal_inr="12500.00",
        discount_amount_inr="0.00",
        taxable_amount_inr="12500.00",
        tax_amount_inr="2250.00",
        grand_total_inr="14750.00",
        lines=[
            {
                "line_number": 1,
                "description": "4-Bolt Mounting Flange SS304",
                "hsn_sac_code": "7326",
                "quantity": "10",
                "unit": "pcs",
                "unit_price_inr": "1250.00",
                "line_total_inr": "12500.00",
            }
        ],
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"internal_cost" not in pdf_bytes.lower()
    assert b"profit margin" not in pdf_bytes.lower()
    assert b"markup" not in pdf_bytes.lower()
