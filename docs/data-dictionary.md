# Data Dictionary — TRACEROOT 2.0 (Phase 1B)

Canonical units: **INR** (`Numeric(14,2)`), **mm / kg / qty** (`Numeric(14,4)`), **mm²** (`Numeric(18,4)`), **mm³** (`Numeric(22,4)`), **kg/m³** (`Numeric(10,3)`), timestamps in **UTC**.

| # | Table | Purpose | Key Unique / Special Constraints |
|---|---|---|---|
| 1 | `organizations` | Factory tenant configuration & defaults | `UNIQUE(code)`, 15-char optional GSTIN |
| 2 | `users` | Global user accounts (password hash ready; no auth yet) | `UNIQUE(email)` |
| 3 | `roles` | RBAC role definitions (7 planned MSME roles) | `UNIQUE(code)` |
| 4 | `organization_memberships` | User-to-organization link | `UNIQUE(org_id, user_id)`, `UNIQUE(org_id, id)` |
| 5 | `role_assignments` | Membership-to-role assignment | Composite org FK to membership |
| 6 | `suppliers` | Vendor master with optional GSTIN | `UNIQUE(org_id, code)` |
| 7 | `customers` | Customer master with optional GSTIN | `UNIQUE(org_id, code)` |
| 8 | `material_grades` | Configurable steel/alloy grades & positive density | `UNIQUE(org_id, code)`, `density_kg_m3 > 0` |
| 9 | `warehouses` | Physical warehouse/yard master | `UNIQUE(org_id, code)` |
| 10 | `storage_locations` | Zones, racks, bins, yards, quarantine, scrap bays | `UNIQUE(org_id, code)`, no self-parent |
| 11 | `material_batches` | Heat/lot receipt identity shared by multiple sheets | `UNIQUE(org_id, code)`, heat non-empty, `original_quantity > 0` |
| 12 | `material_items` | Physical sheet, lot item, component, or remnant | `UNIQUE(org_id, code)`, `UNIQUE(org_id, legacy_code)`, 7-bucket conservation CHECK, `geometry_json` JSONB + schema version |
| 13 | `stock_ledger` | Immutable double-entry stock movement log | `UNIQUE(org_id, idempotency_key)`, `quantity > 0`, `source <> dest` |
| 14 | `cutting_operations` | Cutting transformation event header | `UNIQUE(org_id, code)`, `completed_at >= started_at` |
| 15 | `cutting_inputs` | Items consumed by a cutting operation | `UNIQUE(org_id, cutting_operation_id, material_item_id)` |
| 16 | `cutting_outputs` | Finished/intermediate pieces, remnants, scrap, loss | Tracked classes require non-null `material_item_id` |
| 17 | `material_genealogy` | Directed parent → child lineage edge | `UNIQUE(org_id, parent, child)`, `parent <> child` |
| 18 | `documents` | MTC/cert/inspection/drawing metadata (no base64) | `revision >= 1`, `file_size_bytes >= 0` |
| 19 | `document_links` | Links document to batch, item, or inspection | `num_nonnulls(...) = 1` |
| 20 | `inspections` | Append-only QC inspection records | `UNIQUE(org_id, code)`, `num_nonnulls(batch, item) = 1`, no self-supersede |
| 21 | `products` | Manufactured product / work-order header | `UNIQUE(org_id, code)` |
| 22 | `product_instances` | Individual serialized unit of a product | `UNIQUE(org_id, serial_number)` |
| 23 | `assemblies` | 2D assembly/subassembly hierarchy | `UNIQUE(org_id, code, revision)`, no self-parent |
| 24 | `product_assignments` | Material item assignment to product/instance/assembly | Partial unique index blocking duplicate active serialized installs |
| 25 | `product_assignment_history` | Append-only assignment status & replacement log | Composite org FKs |
| 26 | `qr_identifiers` | QR / Data Matrix metadata & public token slot | `UNIQUE(org_id, payload)`, `UNIQUE(public_token)`, `num_nonnulls(...) = 1` |
| 27 | `qr_scan_events` | Append-only scan audit & duplicate monitoring | Composite org FK to QR |
| 28 | `audit_logs` | Append-only entity change log (no secrets) | `action` & `entity_type` non-empty |
| 29 | `identifier_sequences` | Concurrency-safe per-org code counters | PK `(org_id, entity_key)`, `next_value >= 1` |

*Note: Table count is **29** domain tables plus Alembic's `alembic_version`.*
