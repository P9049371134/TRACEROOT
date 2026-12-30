# Manual 2D Cutting Planner

Available at **Manufacturing → Cutting Planner** (`/manufacturing/cutting/new`).

This is a **deterministic manual placement workspace** — it does **not** perform automated nesting optimization (scheduled for a future phase).

## Capabilities

- True-proportion millimetre-coordinate SVG canvas with engineering grid, zoom/fit, drag-and-drop placement, numeric X/Y/rotation editing, duplicate, and delete.
- Supported parametric shapes: `RECTANGLE`, `SQUARE`, `CIRCLE`, `RING` (with inner cutout hole), `TRIANGLE`.
- Configurable `edge_margin_mm`, `part_spacing_mm`, and `kerf_width_mm`.
- Authoritative backend **Shapely 2.2** validation (`POST /api/v1/cutting/validate-layout`):
  - Containment within sheet bounds minus edge margin
  - Pairwise non-overlap and minimum clearance (`part_spacing_mm + kerf_width_mm`)
  - Exact disconnected remaining polygon derivation via `difference()`
- Clearly distinguishes `MANUAL_PLAN`, `GEOMETRY_VALIDATED`, and `EXECUTED` layouts.
