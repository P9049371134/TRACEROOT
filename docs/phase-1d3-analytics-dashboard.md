# Phase 1D.3 — Inventory Analytics, Factory Dashboard, Quarantine & Reporting

## Summary

Phase 1D.3 delivers operational corrections and a full factory-ready user experience:
- **Quantity-level return quarantine (`quarantine_lots`)**: Inspection-required returns move `ISSUED → QUARANTINED` without exposing uninspected stock or degrading unrelated approved lot stock.
- **Factory timezone business dates (`core/tz.py`)**: Organization-aware local dates (default `Asia/Kolkata`) across `/auth/me`, goods receipts, ledger date filters, and dashboard analytics.
- **Automatic reservation expiry scheduler**: Lightweight `asyncio` background task inside FastAPI lifespan with startup catch-up, `SKIP LOCKED`, and idempotent ledger keys (multi-worker safe, no Redis/Celery).
- **Operational Factory Dashboard**: Real PostgreSQL KPIs, per-unit balances (never mixing `pcs`, `kg`, `m`), partial/restricted INR valuation handling, 6 interactive Recharts visualizations, date presets, and a dismissible first-time setup checklist.
- **Proportional 2D SVG Engineering Shape Previews**: Live previews with zoom, fit-to-view, engineering grid, dimension toggle, schematic triangle disclaimer, and `"Engineering drawing required"` state for irregular profiles.
- **Inline Master-Data Creation**: Create suppliers, material grades, warehouses, and storage locations inside `Receive Material` without losing entered form state.
- **Expandable Warehouse Hierarchy**: `Factory → Warehouse → Zone → Rack → Bin` with stored balances, restrictions, authorized value, and optional capacity utilization %.
- **Low-Stock Reorder Alerts**: Threshold rules matched strictly against production-usable stock and compatible units.
- **Reports & Exports**: All 9 reports downloadable as **CSV** (formula-injection sanitized), **Excel XLSX** (`openpyxl`), and **PDF** (`reportlab`) honoring `reports.export`, `financial.read`, and `inventory.reconcile`.

## Database Migration

- Revision: `0006_quarantine_and_alerts` (revises `0005_inventory_transactions`).
- Added `quarantined_qty` to `material_items` (updated `stock_buckets_conserved` constraint) and `material_location_balances`.
- Added `QUARANTINED` to `stock_ledger` bucket checks.
- Added `capacity_qty` / `capacity_unit` to `storage_locations`.
- Added `quarantine_lots` (with `uq_mat_returns_org_id_id` on `material_returns`) and `low_stock_thresholds`.
- Reconciliation updated with `quarantine_lots` conservation and read-only diagnostic `LEGACY_RETURN_UNQUARANTINED` for any pre-existing unquarantined returns.

## New Dependencies

- Backend: `openpyxl>=3.1.5,<4.0.0` (MIT), `reportlab>=4.2.5,<5.0.0` (BSD).
- Frontend: `lucide-react` (ISC), `recharts@^2.15.0` (MIT).

## Remaining Limitations

- Live Chrome browser automation remained unavailable in this environment (`DevToolsActivePort` not found); all UI workflows were verified via Vitest + React Testing Library (`19/19`) and full Docker Compose deployment checks.
- DXF upload/parsing, true-shape nesting, cutting operations, and genealogy graphs remain scheduled for Phases 1E and 2+.
