# Traceability & Genealogy Model — TRACEROOT 2.0

## Lineage Architecture

Every traceable physical item connects back to its origin receipt (`material_batches`) and forward to finished products (`product_assignments`) through explicit, immutable edges:

```text
Supplier ──► MaterialBatch (Heat / Lot / PO / MTC)
                │
                ▼
         MaterialItem (Original Sheet)
                │
         CuttingOperation ──► MaterialGenealogy
          ├── Finished Component ──► ProductAssignment ──► Product / ProductInstance
          ├── Reusable Remnant ──► CuttingOperation #2 (Generation 2+)
          │        └── Child Component ──► ProductAssignment
          └── Scrap / Process Loss
```

## Multi-Generation & Cycle Prevention

- **Database level:** `CHECK (parent_item_id <> child_item_id)` blocks direct self-references; `UNIQUE (org_id, parent_item_id, child_item_id)` prevents duplicate edges; composite org FKs prevent cross-factory edges.
- **Transactional service level (Phase 1E):** Before inserting any edge `(parent, child)`, acquire a transaction-scoped lock (or serialize per org genealogy graph) and run a PostgreSQL `WITH RECURSIVE` ancestor walk from `parent` to verify `child` is not already an ancestor. This prevents multi-hop cycles even under concurrent requests.

## Forward & Reverse Queries

- **Forward (Recall / Heat Impact):** Given a `heat_number` or `material_batch`, traverse `material_items` → recursive `material_genealogy` descendants → `product_assignments` → affected `products` / `product_instances`.
- **Reverse (Audit):** Given a `product_instance` or `qr_identifier`, walk `product_assignments` → recursive `material_genealogy` ancestors → `material_batches` → `supplier` + `documents` (MTCs) + `inspections`.

## Legacy Compatibility

- Legacy single-file IDs (e.g., `MAT-0001-A-01`) are preserved in `material_items.legacy_code` (`UNIQUE (org_id, legacy_code)`).
- Legacy QR payloads (`TRACEROOT://MATERIAL/<ID>`) are stored in `qr_identifiers.legacy_payload` so engraved steel parts remain scannable after migration (Phase 1G).
- Future public verification uses opaque `qr_identifiers.public_token` values exposing only approved non-sensitive fields.
