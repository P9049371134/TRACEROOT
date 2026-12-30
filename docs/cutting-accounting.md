# Cutting Material & Financial Accounting

## Physical Accounting

For flat sheets:

`input_area_mm2 = component_output_area_mm2 + remnant_area_mm2 + scrap_area_mm2 + process_loss_area_mm2 + discrepancy_area_mm2`

- Ring inner cutouts remain separate from reusable remnants (never double-counted).
- Theoretical kerf loss (`PROCESS_LOSS`) is accounted separately from physical offcut scrap (`SCRAP`).
- Cutting-generated scrap is stored in `cutting_outputs` separately from manual inventory scrap (`scrap_records`).
- **Adaptive Curve Tessellation (Phase 1E.4B):** Circles and rings use sagitta-bounded segmentation (`DEFAULT_MAX_SAGITTA_MM = 0.002 mm`, multiple-of-4, 128–1024 segments). For 3× Ø420 mm circles on a 2500×1250 mm sheet, `N = 720` segments reduces analytical-vs-polygonal delta from **667.34 mm²** down to **5.28 mm²** (0.0013%).
- **Exact Partition Balance:** `discrepancy_area_mm2 = input_area - (polygonal_component_area + kerf_loss + reusable_remnant + scrap)` is strictly reconciled (`0.0000 mm²`). Any discrepancy exceeding `±1.0 mm²` raises an error and blocks completion. Discrepancies are never silently reassigned to scrap or process loss.
- **Kerf Allowance Model (`NOMINAL_OUTWARD_HALF_KERF`):** Nominal finished component boundaries are preserved; toolpath centreline is modeled offset outward by `kerf_width / 2` (and inward on ring inner holes). Pre-CAM geometric allowance only — lead-ins, pierces, micro-joints, and rapid moves are not modeled.
- **Read-only Historical Diagnostics:** `GET /api/v1/cutting/diagnostics` replays completed cutting operations without modifying historical records.

## Exact Minor-Unit Financial Allocation & Unknown Cost Preservation

Original input sheet cost (`total_cost`) is allocated across finished components, reusable remnants, scrap, and kerf process loss using deterministic integer-paise largest-remainder rounding (`_allocate_paise`) weighted by polygonal partition area. The sum of all allocated output costs matches the original input sheet cost **to the exact paisa**.

If input `total_cost` is `NULL` (unknown), all cutting output `allocated_cost_inr` and derived `MaterialItem.total_cost` values **remain `NULL`** — unknown cost is never coerced to `0.00 INR`. Explicit `0.00 INR` stays `0.00 INR`.

Batch reconciliation (`run_reconciliation`) sums `GOODS_RECEIPT` items only when comparing against `batch.purchase_cost`, preventing double-counting of consumed parents and derived cutting children.
