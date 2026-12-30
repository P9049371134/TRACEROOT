# Reusable Remnant Management

Every disconnected usable polygon region returned by Shapely `difference()` (meeting `min_remnant_area_mm2` and `min_remnant_dim_mm`) becomes an independent tracked `MaterialItem` (`REM-xxxxxx`, `material_category = 'REMNANT'`, `shape_type = 'REUSABLE_REMNANT'`).

- Disconnected regions are **never** merged into one fake physical sheet.
- Each remnant stores its exact GeoJSON polygon (`geometry_json`, `geometry_schema_version = 1`), bounding box dimensions, area (`mm²`), estimated weight (`kg`), and deterministic allocated cost (`INR`).
- Once cleared by quality inspection (`PASSED`), a verified remnant can be selected directly in the **Manual Cutting Planner** (`/manufacturing/remnants` → **Recut**), preserving multi-generation lineage back to the original raw sheet and batch.
