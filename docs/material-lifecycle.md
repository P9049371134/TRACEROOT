# Material Lifecycle & Stock Conservation — TRACEROOT 2.0

## Tracking Modes

- **`SERIALIZED`** (`original_qty = 1`, `unit = 'pcs'`): Used for individual plates, sheets, cut components, and reusable remnants. Each physical piece carries its own UUID, code, optional geometry, and QR/Data Matrix identity.
- **`LOT_QUANTITY`**: Used for bulk or legacy quantity-tracked materials (e.g., pipes, rods, legacy kg-based imports).

## Stock Buckets & Conservation Rule

Every `material_items` row maintains 7 non-negative buckets:

```text
available_qty + reserved_qty + issued_qty + installed_qty
+ removed_qty + scrapped_qty + consumed_by_cutting_qty = original_qty
```

Enforced **directly in PostgreSQL** via `ck_material_items_stock_buckets_conserved`.

### Typical Lifecycle Flow
```text
RECEIPT ──► AVAILABLE ──► RESERVED ──► ISSUED ──► INSTALLED ──► REMOVED
               │             │           │
               ├──► SCRAPPED └───────────┴──► SCRAPPED
               │
               └──► CONSUMED_BY_CUTTING  (parent sheet consumed; child items created via cutting_outputs)
```

- A parent sheet consumed by cutting moves its quantity into `consumed_by_cutting_qty` (so parent + children are **never** simultaneously available).
- Child outputs (finished parts, intermediate parts, reusable remnants) are created as **new** `material_items` rows with `creation_source = 'CUTTING_OPERATION'`.
- **One-to-one quantity equality is NOT assumed** between input sheet and outputs: cutting transformations account for physical **area (`mm²`) and mass (`kg`)** separately:
  ```text
  input_area_mm2 ≈ component_output_area_mm2 + remnant_area_mm2 + scrap_area_mm2 + process_loss_area_mm2
  ```
  within an engineering tolerance enforced by Phase 2/3 geometry services.

## Quality Disposition Gates (Enforced in Phase 1D/1E Services)

| Disposition | Cut / Issue / Install Allowed? | Rule |
|---|---|---|
| `PASSED` | Yes | Cleared for production use. |
| `CONDITIONAL` | Controlled | Requires explicit authorization/remarks (Phase 1E policy). |
| `PENDING` | Policy-gated | Factory setting determines whether cutting requires prior QC pass; flagged in analyzer. |
| `ON_HOLD` | **No (Blocked)** | Quarantined until new inspection supersedes hold. |
| `FAILED` | **No (Blocked)** | Cannot be cut, issued, or installed. |
| `REJECTED` | **No (Blocked)** | Final rejection; disposition to scrap or supplier return only. |
