# Master Data, Calculations & Goods Receipt — TRACEROOT 2.0 (Phase 1D.1)

## Master Data Modules (`/api/v1/master`)

All master data records are organization-scoped, concurrency-protected (`version`), auditable, and archived via `is_active = false` instead of destructive deletion:

- **Suppliers** (`SUP-000001`): vendor name, contact, optional 15-char GSTIN, address, city/state/country.
- **Customers** (`CUS-000001`): customer name, contact, optional GSTIN, address, city/state/country.
- **Material Grades** (`GRD-000001`): family (`MILD_STEEL`, `CARBON_STEEL`, `STAINLESS_STEEL`, `ALLOY_STEEL`, `ALUMINIUM`, `COPPER`, `BRASS`, `OTHER`), standard, configurable positive `density_kg_m3`, and reference source. Historical `material_items` always store `density_snapshot_kg_m3` so changing a grade never mutates historical weights.
- **Warehouses** (`WH-000001`) & **Storage Locations** (`LOC-000001`): hierarchical zones, racks, bins, yards, shop floor, quarantine, scrap bays. Hierarchy cycles are blocked server-side; inactive locations cannot receive goods.

## Concurrency-Safe Identifier Sequences

Implemented in `backend/app/services/sequence_service.py` using `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` on `identifier_sequences`. Guarantees zero duplicate codes under simultaneous requests without `COUNT(*)` queries and never reuses codes after archiving.

Prefixes: `SUP-`, `CUS-`, `GRD-`, `WH-`, `LOC-`, `BAT-`, `MAT-`, `GRN-` (6-digit zero padding).

## Authoritative Decimal Engineering Calculations

Implemented in `backend/app/services/calculation_service.py` using Python `Decimal` (`prec=28`, zero binary floats):

- **Rectangular Sheet / Plate:** `area_mm2 = length_mm × width_mm`
- **Circular Plate:** `area_mm2 = π × diameter_mm² / 4`
- **Ring / Washer:** `area_mm2 = π × (outer_diameter_mm² − inner_diameter_mm²) / 4` (enforces `inner < outer`)
- **Triangular Plate:** `area_mm2 = base_mm × perpendicular_height_mm / 2`
- **Irregular Sheet:** **never** estimated from bounding box; remains `UNKNOWN` unless `declared_area_mm2` is explicitly supplied (`DECLARED_MEASURED`).
- **Volume:** `volume_mm3 = area_mm2 × thickness_mm`
- **Estimated Weight:** `weight_kg = volume_mm3 × density_kg_m3 / 1,000,000,000`
- **Measured Weight:** stored separately (`measured_weight_kg`) and never overwritten by theoretical weight.
- **INR Cost:** `PER_KG`, `PER_ITEM`, or `PER_BATCH`. Final INR amounts rounded using **`ROUND_HALF_UP`** to `0.01`. Unrounded totals retained in calculation preview.

Reference verification (`2500 × 1250 × 3 mm`, `7930 kg/m³`, `qty=5`, `INR 220/kg`):
- Area/sheet: `3,125,000 mm²`
- Volume/sheet: `9,375,000 mm³`
- Weight/sheet: `74.34375 kg`
- Total weight: `371.71875 kg`
- Unrounded total cost: `INR 81,778.125`
- Displayed total cost (`ROUND_HALF_UP`): **`INR 81,778.13`**

## Atomic Goods Receipt & Tracking Modes

`POST /api/v1/inventory/receipts` executes inside a single PostgreSQL transaction with request-level idempotency (`goods_receipts.idempotency_key` + SHA-256 `request_hash`):
- Identical replay returns the original snapshot (`replayed: true`) with zero duplicates.
- Conflicting payload reusing the same key returns **HTTP 409**.
- **`SERIALIZED`:** receiving `N` sheets creates `1` batch + `N` unique `MAT-` items (`1 pcs` each) + `N` immutable `stock_ledger` entries (`EXTERNAL_IN → AVAILABLE`).
- **`LOT_QUANTITY`:** preserves decimal quantities in actual units (`kg`, `tonne`, `m`, etc.).
- **Quality gate:** all newly received materials default strictly to **`PENDING`** inspection (`usable_for_production = false`). Only `PASSED` + `AVAILABLE` stock appears under `usable_only=true`.

## Response-Field Financial Confidentiality

Callers without **`financial.read`** receive redacted `null` values for `unit_cost`, `total_cost`, `purchase_cost`, `unit_price`, `pricing_mode`, `purchase_order_ref`, and `invoice_ref` (and `supplier_name` when lacking `suppliers.read`). Enforced directly on the backend.

## Password Recovery & Least-Privilege Runtime DB Role

- Password recovery CLI: `docker compose exec backend python -m app.cli.reset_password`
- Least-privilege PostgreSQL runtime role setup script: `scripts/setup_db_runtime_role.sql` (DML only; revokes `UPDATE`/`DELETE`/`TRUNCATE` on append-only tables and `alembic_version`).
