# Changelog

All notable milestones of TRACEROOT 2.0 are documented here.

## [2.0.0-alpha.1] — 2026-12-30 (Project Freeze Baseline)
### Added
- **Authentication & RBAC:** Server-side Argon2id sessions, CSRF protection, multi-org isolation, 7 roles, employee invitations, and `financial.read` redaction.
- **Inventory & Reconciliation:** Master data (suppliers, customers, grades, warehouses, racks), goods receipt, atomic transactions, reservations, returns, quarantine (mixed outcomes), rejected material separation, scrap tracking, and paise-exact `Decimal` allocation.
- **Quality & Traceability:** Inspection templates, pinned certificate revisions, NCR lifecycle, Traceability Explorer, Factory Network view, Recall Impact Analysis, QR & Data Matrix generation, and 6-preset Industrial Label Designer (`20×20` to `100×50` mm).
- **Engineering & Nesting:** DXF import/validation/immutable revisions (`ezdxf 1.4.5`), Component Library, Shapely 2.x true-shape heuristic nesting, remnant recommendations, R2010 DXF export, and authoritative `CuttingInput` generation.
- **Commercial & Production:** Authoritative heterogeneous nesting-to-costing (`POST /api/v1/commercial/estimate-from-nesting`), anti-double-counting machine rate profiles, quotation lifecycle + redacted PDF export, Sales Orders, Production Orders, interactive Day/Week/Month Gantt timeline with drag-reschedule & conflict revert, and EN/HI/MR Operator Mode.
- **Dispatch & Fulfillment (`0015_dispatch_fulfillments`):** Structured `DispatchFulfillment` table, required `sales_order_line_index`, separate BOM revision & authoritative drawing revision enforcement, **Create Dispatch** UI with QR/serial scan, and printable A4 Delivery Challan PDF.
- **3D Visualization & Onboarding:** Three.js extruded assembly viewer (`SCHEMATIC LAYOUT` labelled), 10-step live Onboarding Wizard, transactional CSV master-data import, and checkpoint-recoverable commercial sample seeder with full reverse traceability.
- **Safety Guards:** Fail-closed test DB safeguards in `backend/tests/conftest.py`, `test_migrations.py`, and `backend/migrations/env.py` (including SQLAlchemy 2.0 commit fix).
