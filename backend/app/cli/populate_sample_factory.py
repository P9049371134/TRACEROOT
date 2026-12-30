"""Idempotent, realistic Indian MSME sample factory population CLI for TRACEROOT 2.0.

Usage (inside backend/ or traceroot-backend-1 container):
    python -m app.cli.populate_sample_factory --organization TR-001 --dry-run
    python -m app.cli.populate_sample_factory --organization TR-001 --apply
    python -m app.cli.populate_sample_factory --organization TR-001 --verify

Safety invariants:
- Refuses to execute when ENVIRONMENT=production.
- Requires exact organization code match (never guesses or creates another org).
- Never modifies or resets existing user accounts, passwords, or non-sample records.
- Uses real authoritative domain services (goods_receipt_service, inventory_tx_service,
  document_storage, sequence_service, reconciliation_service).
- Never bypasses stock conservation, quality gates, or append-only triggers.
- Every generated PDF is visibly watermarked as a non-valid sample document.
- Completely idempotent: re-running --apply produces zero duplicates.
"""

from __future__ import annotations

import argparse
import io
import random
import secrets
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.tz import factory_today
from app.db.session import build_engine, build_session_factory
from app.models.inventory_ops import (
    InventoryReservation,
    LowStockThreshold,
    MaterialIssue,
    MaterialReturn,
    QuarantineLot,
    ScrapRecord,
)
from app.models.master_data import MaterialGrade, StorageLocation, Warehouse
from app.models.material import MaterialBatch, MaterialItem, StockLedgerEntry
from app.models.organization import Organization, OrganizationMembership, Role, RoleAssignment, User
from app.models.party import Customer, Supplier
from app.models.quality import (
    Document,
    DocumentLink,
    Inspection,
    InspectionTemplate,
    NonConformanceReport,
)
from app.models.traceability import AuditLog, QRIdentifier
from app.schemas.inventory_ops import (
    IssueMaterialRequest,
    RecordInspectionRequest,
    ReleaseReservationRequest,
    ReserveMaterialRequest,
    ResolveQuarantineRequest,
    ReturnMaterialRequest,
    ReverseTransactionRequest,
    ScrapFromRejectedRequest,
    ScrapMaterialRequest,
    TransferLocationRequest,
)
from app.schemas.master_data import GoodsReceiptRequest
from app.services.barcode_service import render_printable_label_pdf
from app.services.document_storage import store_validated_document
from app.services.goods_receipt_service import execute_goods_receipt
from app.services.inventory_tx_service import (
    issue_material,
    record_inspection,
    release_reservation,
    reserve_material,
    resolve_quarantine_lot,
    return_material,
    reverse_transaction,
    scrap_from_rejected,
    scrap_material,
    transfer_location,
)
from app.services.reconciliation_service import run_reconciliation
from app.services.sequence_service import allocate_code

SEED_TAG = "[SAMPLE]"
SEED_KEY_PREFIX = "sample-v1-tr001"

# ---------------------------------------------------------------------------
# Fictional Indian MSME Master Datasets (Pune / Pimpri-Chinchwad / Chakan)
# ---------------------------------------------------------------------------

SUPPLIERS: list[dict[str, str]] = [
    {
        "name": "Sahyadri Steel Supply",
        "contact": "Rajesh Kulkarni (Sample)",
        "email": "sahyadri@example.invalid",
        "phone": "+91-000-000-0101",
        "city": "Pune",
        "addr": "Plot 14, Sample Industrial Area, Bhosari",
        "notes": f"{SEED_TAG} Fictional mild steel & HR/CR sheet supplier.",
    },
    {
        "name": "Deccan Metal Traders",
        "contact": "Sneha Deshmukh (Sample)",
        "email": "deccan@example.invalid",
        "phone": "+91-000-000-0102",
        "city": "Pimpri-Chinchwad",
        "addr": "Sector 7, Fictional Metal Hub, Pimpri",
        "notes": f"{SEED_TAG} Fictional IS 2062 structural plate trader.",
    },
    {
        "name": "Pimpri Alloy Solutions",
        "contact": "Vikram Joshi (Sample)",
        "email": "pimpri.alloy@example.invalid",
        "phone": "+91-000-000-0103",
        "city": "Pimpri-Chinchwad",
        "addr": "Unit 22, Sample Alloy Park, Nigdi",
        "notes": f"{SEED_TAG} Fictional stainless steel 304/316L distributor.",
    },
    {
        "name": "Chakan Industrial Metals",
        "contact": "Amit Patil (Sample)",
        "email": "chakan.metals@example.invalid",
        "phone": "+91-000-000-0104",
        "city": "Chakan",
        "addr": "Gate 5, Sample MIDC Phase II, Chakan",
        "notes": f"{SEED_TAG} Fictional automotive-grade steel sheets & coils.",
    },
    {
        "name": "Western Maharashtra Steel",
        "contact": "Nikhil Pawar (Sample)",
        "email": "wmsteel@example.invalid",
        "phone": "+91-000-000-0105",
        "city": "Shirwal",
        "addr": "Shed 9, Sample Logistics Park, Satara Road",
        "notes": f"{SEED_TAG} Fictional heavy plate & galvanized sheet supplier.",
    },
    {
        "name": "Precision Aluminium Supply",
        "contact": "Meera Nair (Sample)",
        "email": "prec.alu@example.invalid",
        "phone": "+91-000-000-0106",
        "city": "Pune",
        "addr": "B-12, Sample Tech Estate, Hadapsar",
        "notes": f"{SEED_TAG} Fictional aluminium 6061/5052/7075 sheet specialist.",
    },
    {
        "name": "Bharat Sheet Metal Supply",
        "contact": "Suresh Gokhale (Sample)",
        "email": "bharat.sheet@example.invalid",
        "phone": "+91-000-000-0107",
        "city": "Ranjangaon",
        "addr": "Plot 88, Sample Fabrication Zone, Ranjangaon",
        "notes": f"{SEED_TAG} Fictional general sheet metal stockist.",
    },
    {
        "name": "Pune Industrial Alloys",
        "contact": "Kavita Shinde (Sample)",
        "email": "pune.alloys@example.invalid",
        "phone": "+91-000-000-0108",
        "city": "Pune",
        "addr": "Lane 3, Sample Foundry Cluster, Mundhwa",
        "notes": f"{SEED_TAG} Fictional copper, brass & specialty alloy supplier.",
    },
]

CUSTOMERS: list[dict[str, str]] = [
    {"name": "Deccan Auto Components", "sector": "Automotive components", "city": "Chakan"},
    {"name": "Sahyadri Agro Machinery", "sector": "Agricultural machinery", "city": "Baramati"},
    {"name": "Pimpri Industrial Fabricators", "sector": "Industrial fabrication", "city": "Pimpri"},
    {"name": "Vidyut Switchgear Enclosures", "sector": "Electrical enclosures", "city": "Pune"},
    {"name": "Gati Conveyor Systems", "sector": "Conveyor manufacturing", "city": "Bhosari"},
    {"name": "Annapurna Food Equipments", "sector": "Food processing equipment", "city": "Satara"},
    {"name": "Kaveri Machine Tools", "sector": "Machine tool manufacturing", "city": "Pune"},
    {"name": "Indrayani Modular Furniture", "sector": "Industrial furniture", "city": "Chakan"},
    {"name": "Vayu HVAC Fabrication", "sector": "HVAC fabrication", "city": "Hadapsar"},
    {"name": "Akshay Precision Engineering", "sector": "Precision engineering", "city": "Talegaon"},
]

GRADES: list[dict[str, Any]] = [
    ("MILD_STEEL", "Mild Steel", "IS 1079 (Sample)", "7850"),
    ("MILD_STEEL", "IS 2062 E250", "IS 2062:2011 (Sample)", "7850"),
    ("MILD_STEEL", "IS 2062 E350", "IS 2062:2011 (Sample)", "7850"),
    ("STAINLESS_STEEL", "Stainless Steel 304", "ASTM A240 (Sample)", "7930"),
    ("STAINLESS_STEEL", "Stainless Steel 316", "ASTM A240 (Sample)", "8000"),
    ("STAINLESS_STEEL", "Stainless Steel 316L", "ASTM A240 (Sample)", "8000"),
    ("STAINLESS_STEEL", "Stainless Steel 202", "ASTM A240 (Sample)", "7800"),
    ("ALUMINIUM", "Aluminium 6061", "ASTM B209 (Sample)", "2700"),
    ("ALUMINIUM", "Aluminium 5052", "ASTM B209 (Sample)", "2680"),
    ("ALUMINIUM", "Aluminium 7075", "ASTM B209 (Sample)", "2810"),
    ("COPPER", "Copper", "ASTM B152 (Sample)", "8960"),
    ("BRASS", "Brass", "ASTM B36 (Sample)", "8500"),
    ("CARBON_STEEL", "Galvanized Steel", "IS 277 (Sample)", "7850"),
    ("CARBON_STEEL", "Cold Rolled Steel", "IS 513 (Sample)", "7850"),
    ("CARBON_STEEL", "Hot Rolled Steel", "IS 1079 (Sample)", "7850"),
]

TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "Incoming Steel Sheet Inspection",
        "type": "INCOMING",
        "criteria": [
            {"name": "Thickness", "unit": "mm", "expected": "3.00", "lower_tol": "0.10", "upper_tol": "0.10", "required": True, "inclusive": True},
            {"name": "Width", "unit": "mm", "expected": "1250.00", "lower_tol": "2.00", "upper_tol": "2.00", "required": False, "inclusive": True},
        ],
    },
    {
        "name": "Stainless Steel Dimensional Inspection",
        "type": "DIMENSIONAL",
        "criteria": [
            {"name": "Thickness", "unit": "mm", "expected": "2.00", "lower_tol": "0.08", "upper_tol": "0.08", "required": True, "inclusive": True},
            {"name": "Length", "unit": "mm", "expected": "2500.00", "lower_tol": "3.00", "upper_tol": "3.00", "required": False, "inclusive": True},
        ],
    },
    {
        "name": "Aluminium Sheet Inspection",
        "type": "INCOMING",
        "criteria": [
            {"name": "Thickness", "unit": "mm", "expected": "3.00", "lower_tol": "0.12", "upper_tol": "0.12", "required": True, "inclusive": True},
        ],
    },
    {
        "name": "Circular Plate Inspection",
        "type": "DIMENSIONAL",
        "criteria": [
            {"name": "Diameter", "unit": "mm", "expected": "500.00", "lower_tol": "1.50", "upper_tol": "1.50", "required": True, "inclusive": True},
        ],
    },
    {
        "name": "Surface Quality Inspection",
        "type": "VISUAL",
        "criteria": [
            {"name": "Thickness", "unit": "mm", "expected": "1.50", "lower_tol": "0.10", "upper_tol": "0.10", "required": False, "inclusive": True},
        ],
    },
]

# Batch blueprints (26 realistic batches spanning shapes, prices, qty modes & dates)
# Fields: key, grade, sup_idx, loc_key, days_ago, category, shape, mode, qty, unit, dims, price_mode, price, heat
BATCH_SPECS: list[dict[str, Any]] = [
    # Rectangular sheets (serialized)
    {"k": "b01", "g": "Stainless Steel 304", "s": 2, "l": "RACK-B1", "d": 2, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "3"}, "pm": "PER_KG", "p": "220"},
    {"k": "b02", "g": "Stainless Steel 304", "s": 2, "l": "RACK-B1", "d": 5, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "8", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "2"}, "pm": "PER_KG", "p": "225"},
    {"k": "b03", "g": "Stainless Steel 316L", "s": 2, "l": "RACK-B2", "d": 12, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "5", "u": "pcs", "dm": {"length_mm": "3000", "width_mm": "1500", "thickness_mm": "2"}, "pm": "PER_KG", "p": "315"},
    {"k": "b04", "g": "Stainless Steel 316", "s": 2, "l": "RACK-B2", "d": 24, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "5", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "5"}, "pm": "PER_KG", "p": "295"},
    {"k": "b05", "g": "Mild Steel", "s": 0, "l": "RACK-A1", "d": 1, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "10", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "1"}, "pm": "PER_KG", "p": "68"},
    {"k": "b06", "g": "IS 2062 E250", "s": 1, "l": "RACK-A1", "d": 8, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "10", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "3"}, "pm": "PER_KG", "p": "72"},
    {"k": "b07", "g": "IS 2062 E350", "s": 1, "l": "RACK-A2", "d": 18, "c": "PLATE", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"length_mm": "3000", "width_mm": "1500", "thickness_mm": "6"}, "pm": "PER_KG", "p": "78"},
    {"k": "b08", "g": "Hot Rolled Steel", "s": 4, "l": "RACK-A2", "d": 35, "c": "PLATE", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "4", "u": "pcs", "dm": {"length_mm": "4000", "width_mm": "2000", "thickness_mm": "8"}, "pm": "PER_KG", "p": "70"},
    {"k": "b09", "g": "Cold Rolled Steel", "s": 3, "l": "RACK-A1", "d": 28, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "10", "u": "pcs", "dm": {"length_mm": "2000", "width_mm": "1000", "thickness_mm": "3"}, "pm": "PER_KG", "p": "75"},
    {"k": "b10", "g": "Galvanized Steel", "s": 6, "l": "RACK-A2", "d": 42, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "8", "u": "pcs", "dm": {"length_mm": "1220", "width_mm": "2440", "thickness_mm": "1.5"}, "pm": "PER_KG", "p": "86"},
    {"k": "b11", "g": "Aluminium 6061", "s": 5, "l": "RACK-C1", "d": 4, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "10", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "3"}, "pm": "PER_KG", "p": "290"},
    {"k": "b12", "g": "Aluminium 5052", "s": 5, "l": "RACK-C1", "d": 20, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "8", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "2"}, "pm": "PER_KG", "p": "285"},
    {"k": "b13", "g": "Aluminium 7075", "s": 5, "l": "RACK-C1", "d": 55, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "4", "u": "pcs", "dm": {"length_mm": "2000", "width_mm": "1000", "thickness_mm": "5"}, "pm": "PER_KG", "p": "540"},
    {"k": "b14", "g": "Copper", "s": 7, "l": "RACK-B1", "d": 32, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "4", "u": "pcs", "dm": {"length_mm": "2000", "width_mm": "1000", "thickness_mm": "2"}, "pm": "PER_KG", "p": "890"},
    {"k": "b15", "g": "Brass", "s": 7, "l": "RACK-B2", "d": 61, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "4", "u": "pcs", "dm": {"length_mm": "1220", "width_mm": "2440", "thickness_mm": "1.5"}, "pm": "PER_KG", "p": "640"},
    {"k": "b16", "g": "Stainless Steel 202", "s": 3, "l": "RACK-B1", "d": 49, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "1"}, "pm": "PER_KG", "p": "148"},
    # Recall / Defective scenario batch (SS304 with NCR & Quality Hold)
    {"k": "b17_recall", "g": "Stainless Steel 304", "s": 3, "l": "QC-HOLD", "d": 15, "c": "SHEET", "sh": "RECTANGULAR_SHEET", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"length_mm": "2500", "width_mm": "1250", "thickness_mm": "3"}, "pm": "PER_KG", "p": "218"},
    # Circular plates (Ø200, 350, 500, 750, 1000)
    {"k": "b18", "g": "IS 2062 E250", "s": 1, "l": "RACK-A1", "d": 9, "c": "PLATE", "sh": "CIRCULAR_SHEET", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"diameter_mm": "200", "thickness_mm": "5"}, "pm": "PER_ITEM", "p": "185"},
    {"k": "b19", "g": "Stainless Steel 304", "s": 2, "l": "RACK-B1", "d": 14, "c": "PLATE", "sh": "CIRCULAR_SHEET", "tm": "SERIALIZED", "q": "5", "u": "pcs", "dm": {"diameter_mm": "350", "thickness_mm": "3"}, "pm": "PER_KG", "p": "230"},
    {"k": "b20", "g": "IS 2062 E350", "s": 0, "l": "RACK-A2", "d": 26, "c": "PLATE", "sh": "CIRCULAR_SHEET", "tm": "SERIALIZED", "q": "5", "u": "pcs", "dm": {"diameter_mm": "500", "thickness_mm": "6"}, "pm": "PER_KG", "p": "76"},
    {"k": "b21", "g": "Mild Steel", "s": 4, "l": "RACK-A2", "d": 48, "c": "PLATE", "sh": "CIRCULAR_SHEET", "tm": "SERIALIZED", "q": "4", "u": "pcs", "dm": {"diameter_mm": "750", "thickness_mm": "8"}, "pm": "PER_KG", "p": "71"},
    {"k": "b22", "g": "Hot Rolled Steel", "s": 4, "l": "RACK-A2", "d": 72, "c": "PLATE", "sh": "CIRCULAR_SHEET", "tm": "SERIALIZED", "q": "3", "u": "pcs", "dm": {"diameter_mm": "1000", "thickness_mm": "8"}, "pm": "PER_KG", "p": "73"},
    # Rings (OD/ID 300/150, 500/250, 750/400)
    {"k": "b23", "g": "Stainless Steel 316L", "s": 2, "l": "RACK-B2", "d": 19, "c": "PLATE", "sh": "RING", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"diameter_mm": "300", "inner_diameter_mm": "150", "thickness_mm": "5"}, "pm": "PER_KG", "p": "340"},
    {"k": "b24", "g": "IS 2062 E250", "s": 1, "l": "RACK-A1", "d": 38, "c": "PLATE", "sh": "RING", "tm": "SERIALIZED", "q": "5", "u": "pcs", "dm": {"diameter_mm": "500", "inner_diameter_mm": "250", "thickness_mm": "6"}, "pm": "PER_KG", "p": "82"},
    {"k": "b25", "g": "Mild Steel", "s": 6, "l": "RACK-A2", "d": 67, "c": "PLATE", "sh": "RING", "tm": "SERIALIZED", "q": "3", "u": "pcs", "dm": {"diameter_mm": "750", "inner_diameter_mm": "400", "thickness_mm": "8"}, "pm": "PER_KG", "p": "79"},
    # Triangular plate & Irregular sheet (explicitly declared area)
    {"k": "b26", "g": "Cold Rolled Steel", "s": 6, "l": "RACK-A1", "d": 11, "c": "PLATE", "sh": "TRIANGULAR_PLATE", "tm": "SERIALIZED", "q": "6", "u": "pcs", "dm": {"base_mm": "600", "height_mm": "400", "thickness_mm": "3"}, "pm": "PER_ITEM", "p": "260"},
    {"k": "b27", "g": "Aluminium 5052", "s": 5, "l": "REM-YARD", "d": 33, "c": "REMNANT", "sh": "IRREGULAR_SHEET", "tm": "SERIALIZED", "q": "4", "u": "pcs", "dm": {"declared_area_mm2": "485000", "thickness_mm": "2"}, "pm": "PER_ITEM", "p": "980"},
    # Quantity-based LOTs (including required exact 125.5 kg lot!)
    {"k": "b28_lot125", "g": "Stainless Steel 304", "s": 2, "l": "RACK-B1", "d": 7, "c": "COIL", "sh": "OTHER", "tm": "LOT_QUANTITY", "q": "125.5", "u": "kg", "dm": {}, "pm": "PER_KG", "p": "220"},
    {"k": "b29_lotms", "g": "Mild Steel", "s": 0, "l": "RACK-A1", "d": 0, "c": "COIL", "sh": "OTHER", "tm": "LOT_QUANTITY", "q": "450", "u": "kg", "dm": {}, "pm": "PER_KG", "p": "66"},
    {"k": "b30_lotal", "g": "Aluminium 6061", "s": 5, "l": "RACK-C1", "d": 82, "c": "ROD", "sh": "ROD", "tm": "LOT_QUANTITY", "q": "180", "u": "kg", "dm": {}, "pm": "PER_KG", "p": "295"},
]


def _render_sample_mtc_pdf(
    *,
    cert_no: str,
    supplier_name: str,
    grade_name: str,
    batch_code: str,
    heat_number: str,
    issue_date_str: str,
    revision: int,
    status_label: str,
    extra_note: str = "",
) -> bytes:
    """Generate a crisp, clearly watermarked non-valid sample MTC PDF locally."""
    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    w, h = A4

    # Diagonal watermark across page
    c.saveState()
    c.translate(w / 2, h / 2)
    c.rotate(35)
    c.setFillColorRGB(0.88, 0.88, 0.90)
    c.setFont("Helvetica-Bold", 24)
    c.drawCentredString(0, 20, "SAMPLE DOCUMENT — DEMONSTRATION ONLY")
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(0, -15, "NOT A VALID MATERIAL CERTIFICATE")
    c.restoreState()

    # Header banner
    c.setFillColorRGB(0.11, 0.15, 0.22)
    c.rect(0, h - 32 * mm, w, 32 * mm, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(18 * mm, h - 14 * mm, "SAMPLE MATERIAL TEST CERTIFICATE (FICTIONAL)")
    c.setFont("Helvetica", 9)
    c.drawString(
        18 * mm,
        h - 22 * mm,
        "SAMPLE DOCUMENT — FOR SOFTWARE DEMONSTRATION ONLY  |  NOT A VALID MATERIAL CERTIFICATE",
    )

    y = h - 46 * mm
    c.setFillColorRGB(0.1, 0.1, 0.12)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(18 * mm, y, f"Certificate No: {cert_no}   (Rev {revision})")
    y -= 8 * mm
    c.setFont("Helvetica", 9.5)
    rows = [
        ("Fictional Supplier", supplier_name),
        ("Material Grade", grade_name),
        ("Batch Reference", batch_code),
        ("Heat Number", heat_number),
        ("Sample Issue Date", issue_date_str),
        ("Workflow Status", status_label),
    ]
    for label, val in rows:
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(18 * mm, y, f"{label}:")
        c.setFont("Helvetica", 9.5)
        c.drawString(62 * mm, y, val)
        y -= 6.5 * mm

    y -= 5 * mm
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(18 * mm, y, "Illustrative Chemical Composition (% — Sample Values Only)")
    y -= 6.5 * mm
    c.setFont("Helvetica", 9)
    c.drawString(18 * mm, y, "C: 0.04   |   Mn: 1.42   |   Si: 0.38   |   P: 0.025   |   S: 0.014   |   Cr: 18.2   |   Ni: 8.1")

    y -= 10 * mm
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(18 * mm, y, "Illustrative Mechanical Properties (Sample Values Only)")
    y -= 6.5 * mm
    c.setFont("Helvetica", 9)
    c.drawString(18 * mm, y, "Yield Strength: 295 MPa   |   Tensile Strength: 610 MPa   |   Elongation: 42%")

    if extra_note:
        y -= 11 * mm
        c.setFillColorRGB(0.6, 0.1, 0.1)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(18 * mm, y, f"NOTE: {extra_note}")

    c.setFillColorRGB(0.45, 0.45, 0.5)
    c.setFont("Helvetica-Oblique", 8)
    c.drawCentredString(
        w / 2,
        14 * mm,
        "SAMPLE DOCUMENT — FOR SOFTWARE DEMONSTRATION ONLY — NOT A VALID MATERIAL CERTIFICATE",
    )
    c.showPage()
    c.save()
    return buf.getvalue()


@dataclass
class PopResult:
    summary: dict[str, Any]
    quick_ref: dict[str, str]


def _get_target_org_and_admin(db: Session, org_code: str) -> tuple[Organization, User]:
    matches = list(db.scalars(select(Organization).where(Organization.code == org_code)).all())
    if len(matches) != 1:
        raise SystemExit(
            f"ABORT: Expected exactly 1 organization with code '{org_code}', found {len(matches)}."
        )
    org = matches[0]
    admin = db.scalar(
        select(User)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .join(RoleAssignment, RoleAssignment.membership_id == OrganizationMembership.id)
        .join(Role, Role.id == RoleAssignment.role_id)
        .where(
            OrganizationMembership.org_id == org.id,
            OrganizationMembership.is_active.is_(True),
            User.is_active.is_(True),
            Role.code == "FACTORY_ADMIN",
        )
        .limit(1)
    )
    if admin is None:
        raise SystemExit(f"ABORT: No active FACTORY_ADMIN user found in organization '{org_code}'.")
    return org, admin


def _already_seeded(db: Session, org_id: uuid.UUID, seed_key: str) -> bool:
    hit = db.scalar(
        select(AuditLog.id).where(
            AuditLog.org_id == org_id,
            AuditLog.action == "SAMPLE_FACTORY_POPULATED",
            AuditLog.request_id == seed_key,
        )
    )
    return hit is not None


def populate_org(
    db: Session,
    *,
    org_code: str,
    seed: int,
    apply: bool,
    storage_root: str,
    max_doc_bytes: int,
) -> PopResult:
    org, admin = _get_target_org_and_admin(db, org_code)
    seed_key = f"{SEED_KEY_PREFIX}-{seed}"
    rng = random.Random(seed)  # noqa: S311
    today = factory_today(org.timezone or "Asia/Kolkata")

    if _already_seeded(db, org.id, seed_key):
        return PopResult(
            summary={
                "status": "ALREADY_POPULATED_IDEMPOTENT",
                "organization": f"{org.name} ({org.code})",
                "seed_key": seed_key,
                "message": "Sample dataset with this seed key already exists; zero duplicates added.",
            },
            quick_ref={},
        )

    plan = {
        "organization": f"{org.name} ({org.code})",
        "admin_actor": admin.email,
        "seed_key": seed_key,
        "suppliers": len(SUPPLIERS),
        "customers": len(CUSTOMERS),
        "grades": len(GRADES),
        "warehouses": 4,
        "storage_locations": 20,
        "batches": len(BATCH_SPECS),
        "estimated_items": sum(int(b["q"]) if b["tm"] == "SERIALIZED" else 1 for b in BATCH_SPECS),
        "inspection_templates": len(TEMPLATES),
        "sample_certificates": 15,
        "ncrs": 8,
    }
    if not apply:
        return PopResult(summary={"status": "DRY_RUN", **plan}, quick_ref={})

    # 1. Suppliers (8)
    suppliers: list[Supplier] = []
    for sp in SUPPLIERS:
        existing = db.scalar(
            select(Supplier).where(Supplier.org_id == org.id, Supplier.company_name == sp["name"])
        )
        if existing:
            suppliers.append(existing)
            continue
        code = allocate_code(db, org_id=org.id, entity_key="supplier")
        s = Supplier(
            org_id=org.id,
            code=code,
            company_name=sp["name"],
            contact_person=sp["contact"],
            contact_email=sp["email"],
            contact_phone=sp["phone"],
            address=sp["addr"],
            city=sp["city"],
            state="Maharashtra",
            country="India",
            gstin=None,
            notes=sp["notes"],
        )
        db.add(s)
        db.flush()
        suppliers.append(s)

    # 2. Customers (10)
    customers: list[Customer] = []
    for cu in CUSTOMERS:
        existing = db.scalar(
            select(Customer).where(Customer.org_id == org.id, Customer.company_name == cu["name"])
        )
        if existing:
            customers.append(existing)
            continue
        code = allocate_code(db, org_id=org.id, entity_key="customer")
        c = Customer(
            org_id=org.id,
            code=code,
            company_name=cu["name"],
            contact_person="Procurement Desk (Sample)",
            contact_email=f"{cu['name'].lower().split()[0]}@example.invalid",
            city=cu["city"],
            state="Maharashtra",
            country="India",
            gstin=None,
            notes=f"{SEED_TAG} Fictional customer — {cu['sector']}.",
        )
        db.add(c)
        db.flush()
        customers.append(c)

    # 3. Material Grades (15)
    grades: dict[str, MaterialGrade] = {}
    for fam, gname, spec, dens in GRADES:
        existing_g = db.scalar(
            select(MaterialGrade).where(
                MaterialGrade.org_id == org.id, MaterialGrade.grade_name == gname
            )
        )
        if existing_g:
            grades[gname] = existing_g
            continue
        code = allocate_code(db, org_id=org.id, entity_key="grade")
        g = MaterialGrade(
            org_id=org.id,
            code=code,
            material_family=fam,
            grade_name=gname,
            specification_standard=spec,
            density_kg_m3=Decimal(dens),
            density_source="Illustrative nominal sample value (not certified)",
            description=f"{SEED_TAG} Configurable sample grade for MSME demonstration.",
        )
        db.add(g)
        db.flush()
        grades[gname] = g

    # 4. Warehouses (4) + Hierarchical Locations (20)
    wh_defs = [
        ("WH-01", "Raw Material Warehouse", "Bay 1, Sample Plant, Chakan"),
        ("WH-02", "Production Store", "Shop Floor, Sample Plant, Chakan"),
        ("WH-03", "Quality Inspection Store", "QA Lab Wing, Sample Plant, Chakan"),
        ("WH-04", "Scrap and Remnant Yard", "East Yard, Sample Plant, Chakan"),
    ]
    whs: dict[str, Warehouse] = {}
    for wcode, wname, waddr in wh_defs:
        ew = db.scalar(select(Warehouse).where(Warehouse.org_id == org.id, Warehouse.code == wcode))
        if ew:
            whs[wcode] = ew
            continue
        w = Warehouse(org_id=org.id, code=wcode, name=wname, address=waddr)
        db.add(w)
        db.flush()
        whs[wcode] = w

    loc_defs = [
        # WH-01: 3 zones + 5 racks
        ("ZONE-A", "Zone A — Mild Steel", "WH-01", "ZONE", None),
        ("ZONE-B", "Zone B — Stainless Steel", "WH-01", "ZONE", None),
        ("ZONE-C", "Zone C — Aluminium", "WH-01", "ZONE", None),
        ("RACK-A1", "Rack A1 (MS Sheets)", "WH-01", "RACK", "ZONE-A"),
        ("RACK-A2", "Rack A2 (Plates & HR/GI)", "WH-01", "RACK", "ZONE-A"),
        ("RACK-B1", "Rack B1 (SS 304 / Copper)", "WH-01", "RACK", "ZONE-B"),
        ("RACK-B2", "Rack B2 (SS 316 / Brass)", "WH-01", "RACK", "ZONE-B"),
        ("RACK-C1", "Rack C1 (Aluminium)", "WH-01", "RACK", "ZONE-C"),
        # WH-02: 4 staging locations
        ("STAGE-LASER", "Laser Cutting Staging", "WH-02", "SHOP_FLOOR", None),
        ("STAGE-CNC", "CNC Production Staging", "WH-02", "SHOP_FLOOR", None),
        ("STAGE-ASSY", "Assembly Staging", "WH-02", "SHOP_FLOOR", None),
        ("RACK-FG", "Finished Component Rack", "WH-02", "RACK", None),
        # WH-03: 4 quality locations
        ("QC-IN", "Incoming Inspection", "WH-03", "ZONE", None),
        ("QC-HOLD", "Quarantine Area", "WH-03", "QUARANTINE", None),
        ("QC-REJ", "Rejected Material Area", "WH-03", "QUARANTINE", None),
        ("QC-REINS", "Reinspection Area", "WH-03", "ZONE", None),
        # WH-04: 4 scrap/remnant locations
        ("REM-YARD", "Reusable Sheet Remnants", "WH-04", "YARD", None),
        ("SCRAP-SS", "Stainless Steel Scrap", "WH-04", "SCRAP_BAY", None),
        ("SCRAP-MS", "Mild Steel Scrap", "WH-04", "SCRAP_BAY", None),
        ("SCRAP-AL", "Aluminium Scrap", "WH-04", "SCRAP_BAY", None),
    ]
    locs: dict[str, StorageLocation] = {}
    for lcode, lname, wkey, ltype, parent_key in loc_defs:
        el = db.scalar(
            select(StorageLocation).where(
                StorageLocation.org_id == org.id, StorageLocation.code == lcode
            )
        )
        if el:
            locs[lcode] = el
            continue
        loc = StorageLocation(
            org_id=org.id,
            warehouse_id=whs[wkey].id,
            parent_location_id=locs[parent_key].id if parent_key else None,
            code=lcode,
            name=lname,
            location_type=ltype,
        )
        db.add(loc)
        db.flush()
        locs[lcode] = loc

    db.commit()

    # 5. Goods Receipts via real execute_goods_receipt() service (30 batches / ~165+ items)
    batch_items: dict[str, list[uuid.UUID]] = {}
    batch_ids: dict[str, uuid.UUID] = {}
    batch_codes: dict[str, str] = {}
    all_item_ids: list[uuid.UUID] = []

    for idx, spec in enumerate(BATCH_SPECS, start=1):
        rec_date = today - timedelta(days=int(spec["d"]))
        sup = suppliers[int(spec["s"])]
        grd = grades[str(spec["g"])]
        loc = locs[str(spec["l"])]
        heat = f"HT-SMP-{2600 + idx:04d}"
        req_payload = GoodsReceiptRequest(
            idempotency_key=f"{seed_key}-grn-{spec['k']}",
            supplier_id=sup.id,
            purchase_order_ref=f"PO-SMP-{2026}-{idx:03d}",
            invoice_ref=f"INV-SMP-{idx:04d}",
            received_date=rec_date,
            supplier_lot_number=f"LOT-S{idx:03d}",
            heat_number=heat,
            remarks=f"{SEED_TAG} Illustrative sample receipt ({spec['g']}, sample price).",
            material_grade_id=grd.id,
            description=f"{spec['g']} {spec['c'].title()} ({spec['sh'].replace('_', ' ').title()})",
            material_category=str(spec["c"]),
            shape_type=str(spec["sh"]),
            tracking_mode=str(spec["tm"]),
            quantity=Decimal(str(spec["q"])),
            unit=str(spec["u"]),
            pricing_mode=str(spec["pm"]),
            unit_price=Decimal(str(spec["p"])),
            currency="INR",
            warehouse_id=loc.warehouse_id,
            storage_location_id=loc.id,
            **{k: Decimal(v) for k, v in spec["dm"].items()},
        )
        res = execute_goods_receipt(
            db,
            org_id=org.id,
            actor_user_id=admin.id,
            payload=req_payload,
            can_read_financial=True,
            request_id=f"{seed_key}-grn-{idx}",
        )
        b_uuid = uuid.UUID(str(res.batch_id))
        i_uuids = [uuid.UUID(str(mid)) for mid in res.material_ids]
        batch_ids[str(spec["k"])] = b_uuid
        batch_codes[str(spec["k"])] = res.batch_code
        batch_items[str(spec["k"])] = i_uuids
        all_item_ids.extend(i_uuids)

        # Mark provenance cleanly as demo records
        b_row = db.get(MaterialBatch, b_uuid)
        if b_row:
            b_row.notes = f"{SEED_TAG} seed={seed_key}"
        for mid in i_uuids:
            it_row = db.get(MaterialItem, mid)
            if it_row:
                it_row.is_demo = True
        db.commit()

    # 6. Inspection Templates (5)
    tpl_objs: list[InspectionTemplate] = []
    for t in TEMPLATES:
        et = db.scalar(
            select(InspectionTemplate).where(
                InspectionTemplate.org_id == org.id, InspectionTemplate.name == t["name"]
            )
        )
        if et:
            tpl_objs.append(et)
            continue
        tcode = allocate_code(db, org_id=org.id, entity_key="template")
        tpl = InspectionTemplate(
            org_id=org.id,
            code=tcode,
            name=t["name"],
            version_num=1,
            inspection_type=t["type"],
            description=f"{SEED_TAG} Configurable sample tolerance template.",
            criteria=t["criteria"],
            mandatory_remarks=False,
            requires_evidence=False,
            is_active=True,
        )
        db.add(tpl)
        db.flush()
        tpl_objs.append(tpl)
    db.commit()

    # 7. Quality Inspections (110+ via real record_inspection() service!)
    # Keep last 2 batches (b05 first 3 sheets, b12 first 2 sheets) PENDING for live demo!
    pending_ids = set(batch_items["b05"][:3] + batch_items["b12"][:2] + batch_items["b18"][:2])
    rejected_demo_id = batch_items["b17_recall"][0]
    inspection_count = 0
    first_pass_insp_id: uuid.UUID | None = None
    recall_insp_id: uuid.UUID | None = None

    for key, i_list in batch_items.items():
        # Batch-level incoming quality gate (keeps b05/b12/b18 PENDING for live demo)
        if key == "b17_recall":
            record_inspection(
                db,
                org_id=org.id,
                actor_user_id=admin.id,
                actor_name=admin.full_name,
                batch_id=batch_ids[key],
                payload=RecordInspectionRequest(
                    inspection_type="DIMENSIONAL",
                    decision="ON_HOLD",
                    inspection_date=today - timedelta(days=13),
                    remarks=f"{SEED_TAG} Batch placed ON_HOLD pending NCR investigation.",
                ),
                request_id=f"smp-binsp-{inspection_count + 1:04d}",
            )
            inspection_count += 1
        elif key not in {"b05", "b12", "b18"}:
            b_head = db.get(MaterialBatch, batch_ids[key])
            b_dt = (b_head.received_date if b_head else today)
            record_inspection(
                db,
                org_id=org.id,
                actor_user_id=admin.id,
                actor_name=admin.full_name,
                batch_id=batch_ids[key],
                payload=RecordInspectionRequest(
                    inspection_type="VISUAL",
                    decision="PASS",
                    inspection_date=min(b_dt, today),
                    remarks=f"{SEED_TAG} Batch-level incoming clearance (sample).",
                ),
                request_id=f"smp-binsp-{inspection_count + 1:04d}",
            )
            inspection_count += 1

        if key == "b17_recall":
            # Defective batch: hold / fail / reject inspections
            for pos, mid in enumerate(i_list):
                dec = "REJECT" if pos == 0 else ("ON_HOLD" if pos < 4 else "FAIL")
                insp_dto = record_inspection(
                    db,
                    org_id=org.id,
                    actor_user_id=admin.id,
                    actor_name=admin.full_name,
                    material_item_id=mid,
                    payload=RecordInspectionRequest(
                        inspection_type="DIMENSIONAL",
                        decision=dec,
                        inspection_date=today - timedelta(days=13),
                        measurements={"thickness_mm": "2.81" if dec != "ON_HOLD" else "2.85"},
                        remarks=f"{SEED_TAG} Thickness below nominal sample tolerance (3.00 ± 0.10 mm).",
                    ),
                    request_id=f"smp-insp-{inspection_count + 1:04d}",
                )
                inspection_count += 1
                if recall_insp_id is None:
                    recall_insp_id = uuid.UUID(str(insp_dto.id))
            db.commit()
            continue

        for pos, mid in enumerate(i_list):
            if mid in pending_ids:
                continue
            it_obj = db.get(MaterialItem, mid)
            b_obj = db.get(MaterialBatch, it_obj.batch_id) if it_obj else None
            insp_dt = (b_obj.received_date + timedelta(days=1)) if b_obj else today
            if insp_dt > today:
                insp_dt = today
            # Make ~92% PASS, ~5% CONDITIONAL (then reinspected PASS on demo items), ~3% HOLD
            dec = "PASS"
            if key == "b16" and pos == 0:
                dec = "FAIL"
            elif key == "b14" and pos == 0:
                dec = "ON_HOLD"
            insp_dto = record_inspection(
                db,
                org_id=org.id,
                actor_user_id=admin.id,
                actor_name=admin.full_name,
                material_item_id=mid,
                payload=RecordInspectionRequest(
                    inspection_type=rng.choice(["VISUAL", "DIMENSIONAL"]),
                    decision=dec,
                    inspection_date=insp_dt,
                    remarks=f"{SEED_TAG} Incoming sample check ({dec}).",
                ),
                request_id=f"smp-insp-{inspection_count + 1:04d}",
            )
            inspection_count += 1
            if key == "b01" and pos == 0 and first_pass_insp_id is None:
                first_pass_insp_id = uuid.UUID(str(insp_dto.id))
        db.commit()

    # 8. Inventory Transactions via real inventory_tx_service (reservations, issues, returns, quarantine, transfers, scrap, reversal)
    tx_count = 0

    # A. Rich multi-movement hero material: b01[0] (transfer -> reserve -> issue -> return good)
    hero_multi = batch_items["b01"][0]
    transfer_location(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=TransferLocationRequest(
            material_item_id=hero_multi,
            destination_warehouse_id=whs["WH-02"].id,
            destination_location_id=locs["STAGE-LASER"].id,
            quantity=Decimal("1"),
            reason=f"{SEED_TAG} Staged for laser cutting demo order.",
            idempotency_key=f"{seed_key}-trf-hero",
        ),
        request_id=f"{seed_key}-trf-hero",
    )
    res_hero = reserve_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=ReserveMaterialRequest(
            material_item_id=hero_multi,
            quantity=Decimal("1"),
            production_ref="WO-SMP-2026-101",
            notes=f"{SEED_TAG} Customer Deccan Auto Components bracket job.",
            idempotency_key=f"{seed_key}-res-hero",
        ),
        request_id=f"{seed_key}-res-hero",
    )
    iss_hero = issue_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=IssueMaterialRequest(
            material_item_id=hero_multi,
            reservation_id=uuid.UUID(str(res_hero.id)),
            quantity=Decimal("1"),
            production_ref="WO-SMP-2026-101",
            department="Laser Cutting Bay",
            recipient_name="Operator A (Sample)",
            issue_date=today - timedelta(days=1),
            notes=f"{SEED_TAG} Issued from reservation for nesting demo.",
            idempotency_key=f"{seed_key}-iss-hero",
        ),
        request_id=f"{seed_key}-iss-hero",
    )
    return_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=ReturnMaterialRequest(
            issue_id=uuid.UUID(str(iss_hero.id)),
            quantity=Decimal("1"),
            reason=f"{SEED_TAG} Returned unused after drawing revision.",
            condition="Good / Clean",
            destination_warehouse_id=whs["WH-01"].id,
            destination_location_id=locs["RACK-B1"].id,
            requires_inspection=False,
            idempotency_key=f"{seed_key}-ret-hero",
        ),
        request_id=f"{seed_key}-ret-hero",
    )
    tx_count += 4

    # B. Partial LOT return -> Quarantine -> MIXED resolution (100 kg lot demo on b28_lot125 = 125.5 kg!)
    lot_125 = batch_items["b28_lot125"][0]
    res_lot_dto = reserve_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=ReserveMaterialRequest(
            material_item_id=lot_125, quantity=Decimal("40"), production_ref="WO-SMP-2026-102",
            notes=f"{SEED_TAG} Partial lot reservation on 125.5 kg SS304 lot.",
            idempotency_key=f"{seed_key}-res-lot125",
        ),
        request_id=f"{seed_key}-res-lot125",
    )
    iss_lot = issue_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=IssueMaterialRequest(
            material_item_id=lot_125, reservation_id=uuid.UUID(str(res_lot_dto.id)),
            quantity=Decimal("40"), production_ref="WO-SMP-2026-102",
            department="Shearing Line", recipient_name="Operator B (Sample)",
            issue_date=today - timedelta(days=4),
            idempotency_key=f"{seed_key}-iss-lot125",
        ),
        request_id=f"{seed_key}-iss-lot125",
    )
    return_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=ReturnMaterialRequest(
            issue_id=uuid.UUID(str(iss_lot.id)), quantity=Decimal("15"),
            reason=f"{SEED_TAG} Excess returned requiring QC check.",
            condition="Minor edge scuffs",
            destination_warehouse_id=whs["WH-03"].id,
            destination_location_id=locs["QC-HOLD"].id,
            requires_inspection=True,
            idempotency_key=f"{seed_key}-ret-lot125",
        ),
        request_id=f"{seed_key}-ret-lot125",
    )
    qrn = db.scalar(
        select(QuarantineLot).where(
            QuarantineLot.org_id == org.id, QuarantineLot.material_item_id == lot_125
        )
    )
    if qrn:
        resolve_quarantine_lot(
            db, org_id=org.id, actor_user_id=admin.id, actor_name=admin.full_name,
            quarantine_lot_id=qrn.id,
            payload=ResolveQuarantineRequest(
                decision="APPROVE", quantity=Decimal("10"),
                remarks=f"{SEED_TAG} 10 kg approved after surface check.",
                idempotency_key=f"{seed_key}-qrn-app",
            ),
            can_read_financial=True, request_id=f"{seed_key}-qrn-app",
        )
        resolve_quarantine_lot(
            db, org_id=org.id, actor_user_id=admin.id, actor_name=admin.full_name,
            quarantine_lot_id=qrn.id,
            payload=ResolveQuarantineRequest(
                decision="REJECT", disposition_action="APPROVED_FOR_SCRAP",
                quantity=Decimal("5"),
                remarks=f"{SEED_TAG} 5 kg rejected for edge burrs (MIXED outcome).",
                idempotency_key=f"{seed_key}-qrn-rej",
            ),
            can_read_financial=True, request_id=f"{seed_key}-qrn-rej",
        )
    # Explicit partial transfer of 20 kg from lot_125 to CNC staging
    transfer_location(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=TransferLocationRequest(
            material_item_id=lot_125,
            destination_warehouse_id=whs["WH-02"].id,
            destination_location_id=locs["STAGE-CNC"].id,
            quantity=Decimal("20"),
            reason=f"{SEED_TAG} Partial lot transfer for CNC demo.",
            idempotency_key=f"{seed_key}-trf-lot125",
        ),
        request_id=f"{seed_key}-trf-lot125",
    )
    tx_count += 6

    # C. 20 total reservations (mix of active, released, fulfilled, reversed, expired) across passed sheets
    passed_pool = [
        mid
        for k, ids in batch_items.items()
        if k not in {"b17_recall", "b28_lot125", "b29_lotms", "b30_lotal", "b01"}
        for mid in ids
        if mid not in pending_ids
        and (db.get(MaterialItem, mid) or None) is not None
        and db.get(MaterialItem, mid).quality_disposition == "PASSED"  # type: ignore[union-attr]
        and db.get(MaterialItem, mid).available_qty == Decimal("1")  # type: ignore[union-attr]
    ]
    # Keep plenty unused! Use ~24 items for active/fulfilled/released/issued/transferred/scrapped
    for i, mid in enumerate(passed_pool[:18]):
        r_dto = reserve_material(
            db, org_id=org.id, actor_user_id=admin.id,
            payload=ReserveMaterialRequest(
                material_item_id=mid, quantity=Decimal("1"),
                production_ref=f"WO-SMP-2026-{200 + i}",
                expires_at=datetime.now(UTC) + timedelta(days=-1 if i in {10, 11} else 7),
                notes=f"{SEED_TAG} Production order for {CUSTOMERS[i % len(CUSTOMERS)]['name']}.",
                idempotency_key=f"{seed_key}-res-{i:02d}",
            ),
            request_id=f"{seed_key}-res-{i:02d}",
        )
        tx_count += 1
        if i in {6, 7}:
            release_reservation(
                db, org_id=org.id, actor_user_id=admin.id,
                reservation_id=uuid.UUID(str(r_dto.id)),
                payload=ReleaseReservationRequest(
                    reason=f"{SEED_TAG} Released due to customer schedule shift.",
                    idempotency_key=f"{seed_key}-rel-{i:02d}",
                ),
                request_id=f"{seed_key}-rel-{i:02d}",
            )
            tx_count += 1
        elif i in {8, 9}:
            iss_d = issue_material(
                db, org_id=org.id, actor_user_id=admin.id,
                payload=IssueMaterialRequest(
                    material_item_id=mid, reservation_id=uuid.UUID(str(r_dto.id)),
                    quantity=Decimal("1"), production_ref=f"WO-SMP-2026-{200 + i}",
                    department="Laser Cutting Bay", recipient_name="Operator C (Sample)",
                    issue_date=today - timedelta(days=2 + i),
                    idempotency_key=f"{seed_key}-iss-{i:02d}",
                ),
                request_id=f"{seed_key}-iss-{i:02d}",
            )
            tx_count += 1
            if i == 9:
                reverse_transaction(
                    db, org_id=org.id, actor_user_id=admin.id,
                    payload=ReverseTransactionRequest(
                        target_type="ISSUE", target_id=uuid.UUID(str(iss_d.id)),
                        reason=f"{SEED_TAG} Wrong sheet picked; issue reversed.",
                        idempotency_key=f"{seed_key}-rev-01",
                    ),
                    can_read_financial=True, request_id=f"{seed_key}-rev-01",
                )
                tx_count += 1

    # D. Warehouse transfers (8) & scrap records (4) + direct issues
    for j, mid in enumerate(passed_pool[18:26]):
        dst_loc = locs["STAGE-LASER" if j % 2 == 0 else "STAGE-CNC"]
        transfer_location(
            db, org_id=org.id, actor_user_id=admin.id,
            payload=TransferLocationRequest(
                material_item_id=mid, destination_warehouse_id=dst_loc.warehouse_id,
                destination_location_id=dst_loc.id, quantity=Decimal("1"),
                reason=f"{SEED_TAG} Staged for daily shift plan.",
                idempotency_key=f"{seed_key}-trf-{j:02d}",
            ),
            request_id=f"{seed_key}-trf-{j:02d}",
        )
        tx_count += 1

    for j, mid in enumerate(passed_pool[26:30]):
        scrap_material(
            db, org_id=org.id, actor_user_id=admin.id,
            payload=ScrapMaterialRequest(
                material_item_id=mid, quantity=Decimal("1"),
                reason_code="PHYSICAL_DAMAGE" if j % 2 == 0 else "CORROSION",
                remarks=f"{SEED_TAG} Sample handling damage recorded for analytics.",
                idempotency_key=f"{seed_key}-scr-{j:02d}",
            ),
            can_read_financial=True, request_id=f"{seed_key}-scr-{j:02d}",
        )
        tx_count += 1

    # Out-of-stock demonstration: consume/issue all qty of b30_lotal (Aluminium 6061 Rod lot) -> 0 usable
    lot_al = batch_items["b30_lotal"][0]
    issue_material(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=IssueMaterialRequest(
            material_item_id=lot_al, quantity=Decimal("180"),
            production_ref="WO-SMP-2026-305", department="CNC Turning",
            recipient_name="Operator D (Sample)", issue_date=today - timedelta(days=3),
            notes=f"{SEED_TAG} Issued full lot to trigger out-of-stock alert.",
            idempotency_key=f"{seed_key}-iss-lotal",
        ),
        request_id=f"{seed_key}-iss-lotal",
    )
    tx_count += 1

    # Direct issues on 4 sheets in b11 (Aluminium 6061 Scenario 2)
    for k_idx, mid in enumerate(batch_items["b11"][:3]):
        iss_a = issue_material(
            db, org_id=org.id, actor_user_id=admin.id,
            payload=IssueMaterialRequest(
                material_item_id=mid, quantity=Decimal("1"),
                production_ref=f"WO-ALU-2026-{400 + k_idx}",
                department="CNC Fabrication", recipient_name="Operator E (Sample)",
                issue_date=today - timedelta(days=1 + k_idx),
                idempotency_key=f"{seed_key}-iss-alu-{k_idx}",
            ),
            request_id=f"{seed_key}-iss-alu-{k_idx}",
        )
        tx_count += 1
        if k_idx == 2:
            return_material(
                db, org_id=org.id, actor_user_id=admin.id,
                payload=ReturnMaterialRequest(
                    issue_id=uuid.UUID(str(iss_a.id)), quantity=Decimal("1"),
                    reason=f"{SEED_TAG} Unused sheet returned in good condition.",
                    condition="Good", destination_warehouse_id=whs["WH-01"].id,
                    destination_location_id=locs["RACK-C1"].id, requires_inspection=False,
                    idempotency_key=f"{seed_key}-ret-alu-2",
                ),
                request_id=f"{seed_key}-ret-alu-2",
            )
            tx_count += 1

    # Explicit scrap from rejected: dispose 3 kg of the 5 kg rejected on lot_125 (leaving 2 kg REJECTED awaiting disposition!)
    scrap_from_rejected(
        db, org_id=org.id, actor_user_id=admin.id,
        payload=ScrapFromRejectedRequest(
            material_item_id=lot_125,
            source_location_id=locs["QC-HOLD"].id,
            quantity=Decimal("3"),
            remarks=f"{SEED_TAG} Authorized partial disposal of rejected lot material.",
            idempotency_key=f"{seed_key}-scrrej-01",
        ),
        can_read_financial=True, request_id=f"{seed_key}-scrrej-01",
    )
    tx_count += 1
    db.commit()

    # 9. Non-Conformance Reports (8)
    ncr_specs = [
        ("Thickness outside specified tolerance", "b17_recall", "CRITICAL", "OPEN", True),
        ("Surface scratches", "b16", "HIGH", "UNDER_REVIEW", True),
        ("Edge deformation", "b14", "MEDIUM", "OPEN", True),
        ("Corrosion", "b10", "HIGH", "CORRECTIVE_ACTION", False),
        ("Incorrect heat number", "b17_recall", "CRITICAL", "OPEN", True),
        ("Material certificate mismatch", "b03", "MEDIUM", "AWAITING_REINSPECTION", False),
        ("Dimensional deviation", "b07", "LOW", "RESOLVED", False),
        ("Damaged sheet during handling", "b06", "MEDIUM", "CLOSED", False),
    ]
    for cat, bkey, sev, st, blocks in ncr_specs:
        ncode = allocate_code(db, org_id=org.id, entity_key="ncr")
        ncr = NonConformanceReport(
            org_id=org.id,
            code=ncode,
            batch_id=batch_ids[bkey],
            material_item_id=batch_items[bkey][0],
            inspection_id=recall_insp_id if bkey == "b17_recall" else None,
            problem_category=cat,
            description=f"{SEED_TAG} Fictional NCR: {cat} observed during sample QA check.",
            affected_qty=Decimal("1"),
            unit="pcs",
            severity=sev,
            responsible_user_id=admin.id,
            status=st,
            blocks_production=blocks,
            resolution="Disposition recorded." if st in {"RESOLVED", "CLOSED"} else None,
            closed_by_user_id=admin.id if st == "CLOSED" else None,
            closed_at=datetime.now(UTC) if st == "CLOSED" else None,
        )
        db.add(ncr)
    db.commit()

    # 10. Sample MTC PDFs (15, visibly watermarked, real SHA-256 via store_validated_document)
    cert_keys = [
        ("b01", "VERIFIED", "MTC-SMP-001"),
        ("b02", "VERIFIED", "MTC-SMP-002"),
        ("b03", "PENDING_VERIFICATION", "MTC-SMP-003"),
        ("b04", "VERIFIED", "MTC-SMP-004"),
        ("b05", "PENDING_VERIFICATION", "MTC-SMP-005"),
        ("b06", "VERIFIED", "MTC-SMP-006"),
        ("b07", "VERIFIED", "MTC-SMP-007"),
        ("b08", "VERIFIED", "MTC-SMP-008"),
        ("b09", "VERIFIED", "MTC-SMP-009"),
        ("b10", "VERIFIED", "MTC-SMP-010"),
        ("b11", "VERIFIED", "MTC-SMP-011"),
        ("b12", "PENDING_VERIFICATION", "MTC-SMP-012"),
        ("b14", "VERIFIED", "MTC-SMP-013"),
        ("b17_recall", "REJECTED", "MTC-SMP-014-MISMATCH"),
    ]
    hero_cert_doc_id: uuid.UUID | None = None
    for idx_c, (bkey, vstatus, cno) in enumerate(cert_keys):
        b_row = db.get(MaterialBatch, batch_ids[bkey])
        assert b_row is not None
        sup_row = db.get(Supplier, b_row.supplier_id)
        grd_row = db.get(MaterialGrade, b_row.material_grade_id)
        heat_for_pdf = "HT-WRONG-9999" if bkey == "b17_recall" else b_row.heat_number
        note = (
            "INTENTIONAL SAMPLE HEAT NUMBER MISMATCH FOR DISCREPANCY DEMO"
            if bkey == "b17_recall"
            else ""
        )
        pdf_bytes = _render_sample_mtc_pdf(
            cert_no=cno,
            supplier_name=sup_row.company_name if sup_row else "Fictional Supplier",
            grade_name=grd_row.grade_name if grd_row else "Sample Grade",
            batch_code=b_row.code,
            heat_number=heat_for_pdf,
            issue_date_str=b_row.received_date.isoformat(),
            revision=1,
            status_label=f"{vstatus} (SAMPLE ONLY)",
            extra_note=note,
        )
        stored = store_validated_document(
            storage_root=storage_root,
            org_id=org.id,
            original_filename=f"{cno}.pdf",
            content=pdf_bytes,
            max_size_bytes=max_doc_bytes,
            declared_mime="application/pdf",
        )
        dcode = allocate_code(db, org_id=org.id, entity_key="certificate")
        doc = Document(
            org_id=org.id,
            code=dcode,
            certificate_number=cno,
            document_type="MTC",
            issuing_org=f"{sup_row.company_name if sup_row else 'Sample'} (Sample)",
            supplier_id=b_row.supplier_id,
            material_grade_id=b_row.material_grade_id,
            heat_number=heat_for_pdf,
            batch_number=b_row.code,
            original_filename=stored.safe_original_filename,
            storage_ref=stored.storage_ref,
            file_size_bytes=stored.file_size_bytes,
            mime_type=stored.mime_type,
            checksum_sha256=stored.checksum_sha256,
            issue_date=b_row.received_date,
            verification_status="SUPERSEDED" if bkey == "b01" else vstatus,
            revision=1,
            uploaded_at=datetime.now(UTC),
            uploaded_by_user_id=admin.id,
            verified_by_user_id=admin.id if vstatus in {"VERIFIED", "REJECTED"} else None,
            verified_at=datetime.now(UTC) if vstatus in {"VERIFIED", "REJECTED"} else None,
            remarks=f"{SEED_TAG} Non-valid demonstration MTC PDF.",
        )
        db.add(doc)
        db.flush()
        db.add(DocumentLink(org_id=org.id, document_id=doc.id, batch_id=b_row.id))
        if bkey == "b01" and first_pass_insp_id:
            # Pin historical inspection to V1 (Phase 1E.2 historical evidence integrity!)
            db.add(DocumentLink(org_id=org.id, document_id=doc.id, inspection_id=first_pass_insp_id))
            hero_cert_doc_id = doc.id
        if idx_c == 0:
            db.add(DocumentLink(org_id=org.id, document_id=doc.id, material_item_id=batch_items[bkey][0]))

    # 15th certificate: Revision V2 superseding V1 on b01!
    if hero_cert_doc_id:
        v1 = db.get(Document, hero_cert_doc_id)
        b1 = db.get(MaterialBatch, batch_ids["b01"])
        assert v1 is not None and b1 is not None
        pdf_v2 = _render_sample_mtc_pdf(
            cert_no="MTC-SMP-001",
            supplier_name="Pimpri Alloy Solutions",
            grade_name="Stainless Steel 304",
            batch_code=b1.code,
            heat_number=b1.heat_number,
            issue_date_str=today.isoformat(),
            revision=2,
            status_label="VERIFIED — REV 2 (SAMPLE ONLY)",
            extra_note="Supersedes Rev 1; historical INS remains pinned to Rev 1.",
        )
        s_v2 = store_validated_document(
            storage_root=storage_root,
            org_id=org.id,
            original_filename="MTC-SMP-001-Rev2.pdf",
            content=pdf_v2,
            max_size_bytes=max_doc_bytes,
            declared_mime="application/pdf",
        )
        dcode2 = allocate_code(db, org_id=org.id, entity_key="certificate")
        v2 = Document(
            org_id=org.id,
            code=dcode2,
            certificate_number="MTC-SMP-001",
            document_type="MTC",
            issuing_org="Pimpri Alloy Solutions (Sample)",
            supplier_id=b1.supplier_id,
            material_grade_id=b1.material_grade_id,
            heat_number=b1.heat_number,
            batch_number=b1.code,
            original_filename=s_v2.safe_original_filename,
            storage_ref=s_v2.storage_ref,
            file_size_bytes=s_v2.file_size_bytes,
            mime_type=s_v2.mime_type,
            checksum_sha256=s_v2.checksum_sha256,
            issue_date=today,
            verification_status="VERIFIED",
            revision=2,
            uploaded_at=datetime.now(UTC),
            uploaded_by_user_id=admin.id,
            verified_by_user_id=admin.id,
            verified_at=datetime.now(UTC),
            remarks=f"{SEED_TAG} Rev 2 superseding Rev 1 (non-valid demo MTC).",
        )
        db.add(v2)
        db.flush()
        v1.superseded_by_id = v2.id
        db.add(DocumentLink(org_id=org.id, document_id=v2.id, batch_id=b1.id))
    db.commit()

    # 11. Low-Stock Thresholds (3 LOW_STOCK + 1 OUT_OF_STOCK)
    thresholds = [
        (grades["Stainless Steel 304"], "RECTANGULAR_SHEET", Decimal("3"), "pcs", Decimal("12"), "Low-stock demo: SS304 3mm sheets below min 12 pcs."),
        (grades["Copper"], "RECTANGULAR_SHEET", Decimal("2"), "pcs", Decimal("8"), "Low-stock demo: Copper 2mm sheets below min 8 pcs."),
        (grades["Aluminium 7075"], "RECTANGULAR_SHEET", Decimal("5"), "pcs", Decimal("10"), "Low-stock demo: Al 7075 5mm sheets below min 10 pcs."),
        (grades["Aluminium 6061"], "ROD", None, "kg", Decimal("50"), "Out-of-stock demo: Al 6061 rod lot fully issued (0 kg usable)."),
    ]
    for grd, sh, thk, u, mq, note in thresholds:
        db.add(
            LowStockThreshold(
                org_id=org.id,
                material_grade_id=grd.id,
                shape_type=sh,
                thickness_mm=thk,
                unit=u,
                min_qty=mq,
                notes=f"{SEED_TAG} {note}",
            )
        )
    db.commit()

    # 12. Real QR & Data Matrix ECC200 Identifiers (INTERNAL opaque payload — NO localhost URLs!)
    qr_targets = [
        ("MATERIAL_ITEM", batch_items["b01"][0], "QR"),
        ("MATERIAL_ITEM", batch_items["b01"][1], "QR"),
        ("MATERIAL_ITEM", batch_items["b06"][0], "QR"),
        ("MATERIAL_ITEM", batch_items["b11"][0], "QR"),
        ("MATERIAL_ITEM", batch_items["b17_recall"][1], "QR"),
        ("MATERIAL_ITEM", batch_items["b19"][0], "DATA_MATRIX"),
        ("MATERIAL_ITEM", batch_items["b23"][0], "DATA_MATRIX"),
        ("MATERIAL_ITEM", batch_items["b28_lot125"][0], "DATA_MATRIX"),
        ("MATERIAL_BATCH", batch_ids["b01"], "QR"),
        ("MATERIAL_BATCH", batch_ids["b17_recall"], "QR"),
    ]
    label_specs: list[dict[str, Any]] = []
    live_qr_code = ""
    for t_type, tid, fmt in qr_targets:
        hcode = allocate_code(db, org_id=org.id, entity_key="identifier")
        target_code = (
            db.scalar(select(MaterialItem.code).where(MaterialItem.id == tid))
            if t_type == "MATERIAL_ITEM"
            else db.scalar(select(MaterialBatch.code).where(MaterialBatch.id == tid))
        ) or hcode
        qr = QRIdentifier(
            org_id=org.id,
            human_code=hcode,
            code_format=fmt,
            payload_mode="INTERNAL",
            payload=hcode,
            legacy_payload=f"TRACEROOT://MATERIAL/{target_code}",
            public_token=secrets.token_urlsafe(18),
            target_type=t_type,
            batch_id=tid if t_type == "MATERIAL_BATCH" else None,
            material_item_id=tid if t_type == "MATERIAL_ITEM" else None,
            status="ACTIVE",
            label_revision=1,
            created_by_user_id=admin.id,
            is_published=False,
        )
        db.add(qr)
        if not live_qr_code and t_type == "MATERIAL_ITEM":
            live_qr_code = hcode
        label_specs.append(
            {
                "payload": hcode,
                "code": target_code,
                "factory_name": f"{org.name} (SAMPLE)",
                "grade": fmt,
                "batch": t_type,
                "heat": None,
                "dimensions": None,
            }
        )
    db.commit()

    # Save printable sample label sheet PDF in gitignored exports/ directory
    try:
        out_dir = Path("/app/data/exports") if Path("/app/data").exists() else Path("exports")
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf_labels = render_printable_label_pdf(
            labels=label_specs[:8], code_format="QR", width_mm=75, height_mm=50, symbol_size_mm=26, cols=2, rows=4
        )
        (out_dir / f"sample_labels_{org.code}.pdf").write_bytes(pdf_labels)
    except Exception:
        pass

    # Record idempotent seed manifest in append-only audit_logs
    hero_code = db.scalar(select(MaterialItem.code).where(MaterialItem.id == hero_multi)) or ""
    rej_code = db.scalar(select(MaterialItem.code).where(MaterialItem.id == rejected_demo_id)) or ""
    lot_code = db.scalar(select(MaterialItem.code).where(MaterialItem.id == lot_125)) or ""
    al_out_code = db.scalar(select(MaterialItem.code).where(MaterialItem.id == lot_al)) or ""
    m_codes = [
        hero_code,
        db.scalar(select(MaterialItem.code).where(MaterialItem.id == batch_items["b06"][0])) or "",
        db.scalar(select(MaterialItem.code).where(MaterialItem.id == batch_items["b11"][0])) or "",
        db.scalar(select(MaterialItem.code).where(MaterialItem.id == batch_items["b19"][0])) or "",
        db.scalar(select(MaterialItem.code).where(MaterialItem.id == batch_items["b23"][0])) or "",
    ]
    quick_ref = {
        "five_interesting_materials": ", ".join(m_codes),
        "recall_batch": batch_codes["b17_recall"],
        "complete_certificate_history_material": hero_code,
        "multi_movement_material": hero_code,
        "rejected_material": rej_code,
        "mixed_quarantine_lot": lot_code,
        "live_scan_qr_code": live_qr_code,
        "out_of_stock_example": al_out_code,
    }
    record_audit_event(
        db,
        action="SAMPLE_FACTORY_POPULATED",
        entity_type="sample_seed_run",
        org_id=org.id,
        actor_user_id=admin.id,
        request_id=seed_key,
        after_state={
            "seed": seed,
            "suppliers": len(suppliers),
            "customers": len(customers),
            "grades": len(grades),
            "warehouses": len(whs),
            "locations": len(locs),
            "batches": len(batch_ids),
            "items": len(all_item_ids),
            "inspections": inspection_count,
            "transactions_executed": tx_count,
            "certificates": len(cert_keys) + 1,
            "ncrs": len(ncr_specs),
            "qr_identifiers": len(qr_targets),
            "quick_ref": quick_ref,
        },
    )
    db.commit()

    return PopResult(
        summary={
            "status": "APPLIED",
            "organization": f"{org.name} ({org.code})",
            "seed_key": seed_key,
            "suppliers": len(suppliers),
            "customers": len(customers),
            "grades": len(grades),
            "warehouses": len(whs),
            "locations": len(locs),
            "batches": len(batch_ids),
            "items": len(all_item_ids),
            "inspections": inspection_count,
            "transactions_executed": tx_count,
            "certificates": len(cert_keys) + 1,
            "ncrs": len(ncr_specs),
            "qr_identifiers": len(qr_targets),
        },
        quick_ref=quick_ref,
    )


def verify_org(db: Session, org_code: str, storage_root: str) -> dict[str, Any]:
    org, _admin = _get_target_org_and_admin(db, org_code)
    recon = run_reconciliation(db, org_id=org.id, can_read_financial=True)
    counts = {
        "suppliers": int(db.scalar(select(func.count(Supplier.id)).where(Supplier.org_id == org.id)) or 0),
        "customers": int(db.scalar(select(func.count(Customer.id)).where(Customer.org_id == org.id)) or 0),
        "grades": int(db.scalar(select(func.count(MaterialGrade.id)).where(MaterialGrade.org_id == org.id)) or 0),
        "warehouses": int(db.scalar(select(func.count(Warehouse.id)).where(Warehouse.org_id == org.id)) or 0),
        "locations": int(db.scalar(select(func.count(StorageLocation.id)).where(StorageLocation.org_id == org.id)) or 0),
        "batches": int(db.scalar(select(func.count(MaterialBatch.id)).where(MaterialBatch.org_id == org.id)) or 0),
        "items": int(db.scalar(select(func.count(MaterialItem.id)).where(MaterialItem.org_id == org.id)) or 0),
        "stock_ledger_entries": int(db.scalar(select(func.count(StockLedgerEntry.id)).where(StockLedgerEntry.org_id == org.id)) or 0),
        "reservations": int(db.scalar(select(func.count(InventoryReservation.id)).where(InventoryReservation.org_id == org.id)) or 0),
        "issues": int(db.scalar(select(func.count(MaterialIssue.id)).where(MaterialIssue.org_id == org.id)) or 0),
        "returns": int(db.scalar(select(func.count(MaterialReturn.id)).where(MaterialReturn.org_id == org.id)) or 0),
        "scrap_records": int(db.scalar(select(func.count(ScrapRecord.id)).where(ScrapRecord.org_id == org.id)) or 0),
        "inspections": int(db.scalar(select(func.count(Inspection.id)).where(Inspection.org_id == org.id)) or 0),
        "documents": int(db.scalar(select(func.count(Document.id)).where(Document.org_id == org.id)) or 0),
        "ncrs": int(db.scalar(select(func.count(NonConformanceReport.id)).where(NonConformanceReport.org_id == org.id)) or 0),
        "qr_identifiers": int(db.scalar(select(func.count(QRIdentifier.id)).where(QRIdentifier.org_id == org.id)) or 0),
    }
    docs = list(db.scalars(select(Document).where(Document.org_id == org.id)).all())
    missing_files = [
        d.code for d in docs if d.storage_ref and not (Path(storage_root) / d.storage_ref).is_file()
    ]
    neg_items = int(
        db.scalar(
            select(func.count(MaterialItem.id)).where(
                MaterialItem.org_id == org.id,
                (MaterialItem.available_qty < 0)
                | (MaterialItem.reserved_qty < 0)
                | (MaterialItem.issued_qty < 0)
                | (MaterialItem.quarantined_qty < 0)
                | (MaterialItem.rejected_qty < 0),
            )
        )
        or 0
    )
    return {
        "organization": f"{org.name} ({org.code})",
        "counts": counts,
        "reconciliation_healthy": recon.is_balanced,
        "reconciliation_issues": recon.discrepancy_count,
        "negative_stock_items": neg_items,
        "missing_document_files": missing_files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Populate TRACEROOT sample factory data.")
    parser.add_argument("--organization", required=True, help="Exact organization code (e.g. TR-001)")
    parser.add_argument("--seed", type=int, default=20261229, help="Deterministic RNG seed")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)

    settings = get_settings()
    if settings.environment.lower() == "production":
        print("ABORT: Sample data population is prohibited in production!", file=sys.stderr)
        return 2

    engine = build_engine(settings)
    sf = build_session_factory(engine)
    try:
        with sf() as db:
            if args.verify:
                res = verify_org(db, args.organization, settings.document_storage_path)
                print(res)
                return 0 if res["reconciliation_healthy"] and res["negative_stock_items"] == 0 and not res["missing_document_files"] else 1
            out = populate_org(
                db,
                org_code=args.organization,
                seed=args.seed,
                apply=bool(args.apply),
                storage_root=settings.document_storage_path,
                max_doc_bytes=settings.document_max_size_bytes,
            )
            print("SUMMARY:", out.summary)
            if out.quick_ref:
                print("QUICK_REF:", out.quick_ref)
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
