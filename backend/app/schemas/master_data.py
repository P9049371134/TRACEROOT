"""Pydantic schemas for Phase 1D.1 master data, calculations, goods receipt, and inventory."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class PageResponse[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---- Suppliers & Customers ----


class PartyCreate(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=200)
    contact_person: str | None = Field(default=None, max_length=160)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=40)
    address: str | None = None
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str = Field(default="India", max_length=80)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    external_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None


class PartyUpdate(BaseModel):
    version: int = Field(..., ge=1)
    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_person: str | None = Field(default=None, max_length=160)
    contact_email: str | None = Field(default=None, max_length=254)
    contact_phone: str | None = Field(default=None, max_length=40)
    address: str | None = None
    city: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    postal_code: str | None = Field(default=None, max_length=20)
    country: str | None = Field(default=None, max_length=80)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    external_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    is_active: bool | None = None


class PartyDTO(BaseModel):
    id: uuid.UUID
    code: str
    company_name: str
    contact_person: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str
    gstin: str | None = None
    external_reference: str | None = None
    notes: str | None = None
    is_active: bool
    version: int
    created_at: str
    updated_at: str


# ---- Material Grades ----


class MaterialGradeCreate(BaseModel):
    material_family: str = Field(..., min_length=1, max_length=40)
    grade_name: str = Field(..., min_length=1, max_length=120)
    specification_standard: str | None = Field(default=None, max_length=120)
    density_kg_m3: Decimal = Field(..., gt=0)
    density_source: str | None = Field(default=None, max_length=200)
    description: str | None = None


class MaterialGradeUpdate(BaseModel):
    version: int = Field(..., ge=1)
    material_family: str | None = Field(default=None, min_length=1, max_length=40)
    grade_name: str | None = Field(default=None, min_length=1, max_length=120)
    specification_standard: str | None = Field(default=None, max_length=120)
    density_kg_m3: Decimal | None = Field(default=None, gt=0)
    density_source: str | None = Field(default=None, max_length=200)
    description: str | None = None
    is_active: bool | None = None


class MaterialGradeDTO(BaseModel):
    id: uuid.UUID
    code: str
    material_family: str
    grade_name: str
    specification_standard: str | None = None
    density_kg_m3: str
    density_source: str | None = None
    description: str | None = None
    is_active: bool
    version: int
    created_at: str
    updated_at: str


# ---- Warehouses & Storage Locations ----


class WarehouseCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    address: str | None = None


class WarehouseUpdate(BaseModel):
    version: int = Field(..., ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    address: str | None = None
    is_active: bool | None = None


class WarehouseDTO(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    address: str | None = None
    is_active: bool
    version: int
    created_at: str
    updated_at: str


class StorageLocationCreate(BaseModel):
    warehouse_id: uuid.UUID
    parent_location_id: uuid.UUID | None = None
    name: str = Field(..., min_length=1, max_length=160)
    location_type: str = Field(..., min_length=1, max_length=32)
    rack_code: str | None = Field(default=None, max_length=64)
    bin_code: str | None = Field(default=None, max_length=64)
    description: str | None = None
    capacity_qty: Decimal | None = Field(default=None, gt=0)
    capacity_unit: str | None = Field(default=None, max_length=16)


class StorageLocationUpdate(BaseModel):
    version: int = Field(..., ge=1)
    parent_location_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    location_type: str | None = Field(default=None, min_length=1, max_length=32)
    rack_code: str | None = Field(default=None, max_length=64)
    bin_code: str | None = Field(default=None, max_length=64)
    description: str | None = None
    capacity_qty: Decimal | None = Field(default=None, gt=0)
    capacity_unit: str | None = Field(default=None, max_length=16)
    is_active: bool | None = None


class StorageLocationDTO(BaseModel):
    id: uuid.UUID
    code: str
    warehouse_id: uuid.UUID
    warehouse_name: str | None = None
    parent_location_id: uuid.UUID | None = None
    name: str
    location_type: str
    rack_code: str | None = None
    bin_code: str | None = None
    description: str | None = None
    capacity_qty: str | None = None
    capacity_unit: str | None = None
    is_active: bool
    version: int
    created_at: str
    updated_at: str


# ---- Calculations & Goods Receipt ----


class CalculationPreviewRequest(BaseModel):
    material_grade_id: uuid.UUID | None = None
    density_kg_m3: Decimal | None = Field(default=None, gt=0)
    shape_type: str
    quantity: Decimal = Field(..., gt=0)
    length_mm: Decimal | None = None
    width_mm: Decimal | None = None
    thickness_mm: Decimal | None = None
    diameter_mm: Decimal | None = None
    inner_diameter_mm: Decimal | None = None
    base_mm: Decimal | None = None
    height_mm: Decimal | None = None
    declared_area_mm2: Decimal | None = None
    measured_weight_kg: Decimal | None = None
    pricing_mode: str | None = None
    unit_price: Decimal | None = None
    tracking_mode: str = "SERIALIZED"
    unit: str = "pcs"


class CalculationPreviewDTO(BaseModel):
    area_mm2: str | None = None
    total_area_mm2: str | None = None
    total_area_m2: str | None = None
    area_provenance: str
    volume_mm3: str | None = None
    estimated_weight_kg: str | None = None
    total_estimated_weight_kg: str | None = None
    weight_provenance: str
    density_kg_m3: str
    unrounded_unit_cost_inr: str | None = None
    unrounded_total_cost_inr: str | None = None
    unit_cost_inr: str | None = None
    total_cost_inr: str | None = None
    material_ids_to_create: int


class GoodsReceiptRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=8, max_length=128)

    # Section A: Purchase info
    supplier_id: uuid.UUID
    purchase_order_ref: str | None = Field(default=None, max_length=120)
    invoice_ref: str | None = Field(default=None, max_length=120)
    received_date: date
    supplier_lot_number: str | None = Field(default=None, max_length=120)
    heat_number: str = Field(..., min_length=1, max_length=120)
    remarks: str | None = None

    # Section B: Material details
    material_grade_id: uuid.UUID
    description: str = Field(..., min_length=1, max_length=250)
    material_category: str = "SHEET"
    shape_type: str = "RECTANGULAR_SHEET"
    tracking_mode: str = "SERIALIZED"
    quantity: Decimal = Field(..., gt=0)
    unit: str = "pcs"
    length_mm: Decimal | None = None
    width_mm: Decimal | None = None
    thickness_mm: Decimal | None = None
    diameter_mm: Decimal | None = None
    inner_diameter_mm: Decimal | None = None
    base_mm: Decimal | None = None
    height_mm: Decimal | None = None
    declared_area_mm2: Decimal | None = None
    measured_weight_kg: Decimal | None = None

    # Section C: Storage
    warehouse_id: uuid.UUID
    storage_location_id: uuid.UUID

    # Section D: Financial (INR)
    pricing_mode: str | None = None
    unit_price: Decimal | None = None
    currency: str = "INR"

    # Section E: Quality (defaults strictly to PENDING)
    certificate_ref: str | None = Field(default=None, max_length=120)
    inspection_required: bool = True


class MaterialItemDTO(BaseModel):
    id: uuid.UUID
    code: str
    legacy_code: str | None = None
    batch_id: uuid.UUID
    batch_code: str
    heat_number: str
    material_grade_id: uuid.UUID
    grade_name: str
    grade_code: str
    description: str
    material_category: str
    shape_type: str
    tracking_mode: str
    length_mm: str | None = None
    width_mm: str | None = None
    thickness_mm: str | None = None
    diameter_mm: str | None = None
    inner_diameter_mm: str | None = None
    base_mm: str | None = None
    height_mm: str | None = None
    area_mm2: str | None = None
    area_provenance: str | None = None
    volume_mm3: str | None = None
    calculated_weight_kg: str | None = None
    measured_weight_kg: str | None = None
    weight_provenance: str | None = None
    density_snapshot_kg_m3: str | None = None
    warehouse_id: uuid.UUID | None = None
    warehouse_name: str | None = None
    storage_location_id: uuid.UUID | None = None
    storage_location_code: str | None = None
    original_qty: str
    available_qty: str
    reserved_qty: str
    issued_qty: str
    installed_qty: str
    removed_qty: str
    scrapped_qty: str
    cutting_eligible: bool | None = None
    consumed_by_cutting_qty: str
    quarantined_qty: str = "0"
    rejected_qty: str = "0"
    geometry_json: dict[str, Any] | None = None
    geometry_schema_version: int | None = None
    source_cutting_op_id: str | None = None
    source_cutting_op_code: str | None = None
    consuming_cutting_op_id: str | None = None
    consuming_cutting_op_code: str | None = None
    unit: str
    status: str
    quality_disposition: str
    usable_for_production: bool
    received_date: str
    # Redacted when caller lacks `financial.read`
    unit_cost: str | None = None
    total_cost: str | None = None
    currency: str | None = None
    created_at: str
    version: int


class GoodsReceiptResponse(BaseModel):
    receipt_id: uuid.UUID
    receipt_code: str
    batch_id: uuid.UUID
    batch_code: str
    heat_number: str
    item_count: int
    material_ids: list[uuid.UUID]
    material_codes: list[str]
    total_estimated_weight_kg: str | None = None
    total_cost_inr: str | None = None
    currency: str | None = None
    quality_disposition: str
    replayed: bool = False


class MaterialBatchDetailDTO(BaseModel):
    id: uuid.UUID
    code: str
    supplier_id: uuid.UUID | None = None
    supplier_name: str | None = None
    material_grade_id: uuid.UUID
    grade_code: str
    grade_name: str
    heat_number: str
    supplier_lot_number: str | None = None
    purchase_order_ref: str | None = None
    invoice_ref: str | None = None
    received_date: str
    original_quantity: str
    unit: str
    quality_disposition: str
    remarks: str | None = None
    # Redacted when caller lacks `financial.read`
    pricing_mode: str | None = None
    unit_price: str | None = None
    purchase_cost: str | None = None
    currency: str | None = None
    items: list[MaterialItemDTO]
