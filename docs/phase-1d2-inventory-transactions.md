# Phase 1D.2 — Atomic Inventory Transactions, Stock Control & Reconciliation

## Summary

Phase 1D.2 introduces production-grade stock control, exact financial cost allocation, unit-aware lot math, effective quality-disposition gating, controlled reversals, and read-only inventory/financial reconciliation.

## Key Fixes Carried Forward from Phase 1D.1

1. **Exact Integer-Paise Cost Allocation (`allocate_cost_inr`)**
   - Uses largest-remainder proportional allocation in exact integer paise so `sum(item.total_cost) == batch.purchase_cost` with zero rounding drift.
   - Reference case (`2500 × 1250 × 3 mm`, `7930 kg/m³`, `qty = 5`, `INR 220/kg`):
     - Weight per sheet: `74.343750 kg` (`Numeric(18, 6)`).
     - Total weight: `371.718750 kg`.
     - Unrounded total: `INR 81,778.125` → rounded batch cost: `INR 81,778.13`.
     - Allocated item costs: `16355.63, 16355.63, 16355.63, 16355.62, 16355.62` (exact sum = `81778.13`).
2. **Unit-Aware `LOT_QUANTITY` Calculations**
   - Weight-based lots (e.g. `125.5 kg × INR 220/kg = INR 27,610.00`) are never multiplied by geometric piece weight again.
   - Ambiguous combinations (`PER_ITEM` on `kg`, `SERIALIZED` with non-`pcs` unit, unsupported lot units) are rejected with `422 CALCULATION_ERROR`.
3. **Concurrent Receipt Idempotency**
   - Verified via multi-threaded `ThreadPoolExecutor` race test ensuring identical concurrent submissions produce exactly one `goods_receipts` row and zero 500 errors.

## Authoritative Stock Transaction Service (`inventory_tx_service.py`)

Every stock mutation executes inside a single PostgreSQL transaction with:
- Deterministic row locking (`MaterialBatch` → `MaterialItem`, and `MaterialLocationBalance` sorted by `storage_location_id ASC`).
- Optional optimistic concurrency (`expected_version` check returning `409 VERSION_CONFLICT`).
- Effective quality gating (`get_effective_quality(item, batch)` — batch-level `PENDING`/`ON_HOLD`/`FAILED`/`REJECTED`/`CONDITIONAL` cannot be bypassed by item-level `PASSED`; rechecked even when issuing against an existing reservation).
- Request-level idempotency keys on every operation.
- Immutable `stock_ledger` entries (`source_bucket <> destination_bucket`) and redacted `audit_logs`.

### Supported Operations

- **Reserve** (`POST /api/v1/inventory/reservations`) — serialized whole `1 pcs` or partial lot; location-balance aware.
- **Release Reservation** (`POST /api/v1/inventory/reservations/{id}/release`) — partial or full release restoring `AVAILABLE`.
- **Expire Overdue Reservations** (`POST /api/v1/inventory/reservations/expire`) — idempotent, auditable batch release.
- **Issue** (`POST /api/v1/inventory/issues`) — against an active reservation or direct from available stock.
- **Return** (`POST /api/v1/inventory/returns`) — against an open issue; partial lot returns with `requires_inspection=true` do not silently downgrade unrelated stock.
- **Location Transfer** (`POST /api/v1/inventory/transfers`) — updates `material_location_balances` via dedicated `location_transfers` table without fabricating fake `stock_ledger` bucket changes.
- **Manual Scrap** (`POST /api/v1/inventory/scrap`) — requires `reason_code` and `remarks`, stores `source_location_id` and proportional `allocated_cost_inr`, never deletes material items.
- **Controlled Reversal** (`POST /api/v1/inventory/reversals`) — supports `RESERVATION` (only `ACTIVE` & untouched), `ISSUE` (only `OPEN` & zero returns), `TRANSFER` (only `COMPLETED` while destination retains qty), and `SCRAP` (restores stock to exact `source_location_id` and records `restored_cost_inr`). Duplicate reversals are blocked by `uq_tx_reversals_target_once`.
- **Minimal QC Inspections** (`POST /api/v1/inventory/items/{id}/inspect`, `POST /api/v1/inventory/batches/{id}/inspect`) — append-only `inspections` records enforcing `quality.inspect`, `quality.approve` (`PASS`), and `quality.reject` (`FAIL`/`ON_HOLD`/`REJECT`).

## Database Migration & Immutability

- Migration: `0005_inventory_transactions` (revises `0004_master_data_and_receipt`).
- New tables: `material_location_balances`, `inventory_reservations`, `material_issues`, `material_returns`, `location_transfers`, `scrap_records`, `transaction_reversals`.
- Upgraded precision: `calculated_weight_kg`, `measured_weight_kg`, `total_estimated_weight_kg` from `Numeric(14, 4)` → `Numeric(18, 6)`.
- Idempotent backfill populates `material_location_balances` for any pre-existing items.
- PostgreSQL append-only triggers added to `material_returns` and `transaction_reversals` reusing `prevent_append_only_mutation()`.

## Read-Only Reconciliation (`GET /api/v1/inventory/reconciliation`)

Checks:
1. Stock bucket conservation (`sum(buckets) == original_qty`)
2. Immutable `stock_ledger` sums vs current buckets
3. Active reservations sum vs `reserved_qty`
4. Open issues sum vs `issued_qty`
5. Location balance sums vs `available_qty` / `reserved_qty`
6. Batch-to-item INR allocation (`sum(item.total_cost) == batch.purchase_cost`)

Strictly read-only — discrepancies are reported clearly and historical records are never silently rewritten.

## Added RBAC Permissions

- `inventory.release`
- `inventory.return`
- `inventory.reverse`
- `inventory.reconcile`
- `inventory.history`

(Registry total: 50 permissions.)

## Limitations & Deferred Scope

- Cutting operations, DXF processing, nesting, reusable remnants, and cutting waste accounting remain deferred to later phases.
- Lot splitting for quarantined partial returns (isolating returned kg independently from approved lot kg) is deferred to Phase 1E.
- Live Chrome browser automation remained unavailable in this environment due to disabled remote debugging (`DevToolsActivePort` not found); frontend workflows were verified via Vitest + React Testing Library and live API checks against Docker Compose.
