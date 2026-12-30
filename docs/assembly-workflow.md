# Assembly, Replacement History & Product Traceability — TRACEROOT 2.0

## Component Installation & Conserved Stock

- `POST /api/v1/product-instances/{id}/install` locks the `ProductInstance` and `MaterialItem` rows (`FOR UPDATE`), verifies optimistic versions, quality eligibility (`PASSED`), grade compatibility, and sample provenance, then moves quantity atomically from `AVAILABLE` → `INSTALLED`.
- Serialized double-installation is prevented by both row locks and the partial unique DB index `uq_product_assignments_active_serialized`.
- Every transition writes an append-only `product_assignment_history` row and `stock_ledger` entry (`reason='INSTALL'`).

## Removal & Replacement (Quarantine by Default)

- Removed or replaced components **never** return silently to `AVAILABLE`. They move atomically from `INSTALLED` → `QUARANTINED`, are relocated to the active `QUARANTINE` storage location, and automatically queue a pending `RETURN_INSPECTION` record for Quality review.
- If a component is removed or replaced on a `COMPLETED` or `READY_FOR_DISPATCH` unit, the product instance reverts to `INSPECTION` (`quality_disposition='PENDING'`) and `ready_for_dispatch_at` is cleared until re-inspected.

## Inspection & Ready-for-Dispatch Gate

`POST /api/v1/product-instances/{id}/ready-for-dispatch` requires:
1. All required (non-optional) BOM component lines satisfied.
2. Zero open `blocks_production=true` NCRs on the product instance or any currently installed component.
3. `quality_disposition == 'PASSED'` via append-only final inspection.

## Material-Only Costing & Unknown Cost Preservation

- Costing uses installed component snapshots (`unit_cost_snapshot`, `total_cost_snapshot`) — parent sheets, remnants, and finished products are never double-counted.
- Missing purchase costs remain `NULL` (`cost_status = UNKNOWN` or `PARTIAL`), never coerced to `0.00 INR`.
- All cost fields are omitted server-side when `financial.read` is absent.

## Visualization Disclaimer

The Assembly Workspace provides 3 views: **2D Schematic**, **BOM Tree**, and **Relationship Graph**. The 2D schematic renders stored parametric shapes and BOM positions — it is **not** a 3D CAD model, mechanical fit check, or interference simulation.
