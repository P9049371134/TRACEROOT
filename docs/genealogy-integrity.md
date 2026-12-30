# Genealogy Integrity & Cycle Prevention

## Database-Enforced Acyclicity (`0008_genealogy_integrity`)
- **Self-reference check:** `CHECK (parent_item_id <> child_item_id)` + trigger check.
- **Duplicate edge prevention:** `UNIQUE (org_id, parent_item_id, child_item_id)`.
- **Cross-organization isolation:** Composite FKs `(org_id, parent_item_id)` and `(org_id, child_item_id)`.
- **Concurrent cycle prevention:** Trigger `trg_genealogy_prevent_cycle` (`BEFORE INSERT OR UPDATE ON material_genealogy`) acquires a per-organization transaction-scoped PostgreSQL advisory lock (`pg_advisory_xact_lock(hashtextextended(NEW.org_id::text, 9008))`) and runs a bounded recursive CTE checking whether `NEW.parent_item_id` is reachable from `NEW.child_item_id`.
  - Simultaneous `A → B` and `B → A` transactions are strictly serialized inside PostgreSQL; both can **never** succeed.
  - Multi-hop cycles (`A → B → C → D`, attempting `D → A`) raise SQLSTATE `23514` (`GENEALOGY_CYCLE`).
- **Read-only diagnostic:** `GET /api/v1/traceability/integrity` (`traceability.integrity`) scans org edges with DFS cycle detection without mutating any historical rows.
- **Performance:** Functional lowercase indexes (`ix_batches_org_heat_lower`, `ix_items_org_legacy_lower`, `ix_docs_org_cert_lower`, `ix_genealogy_org_op`) support fast search and bounded recursive CTE traversal (`max_depth`, `max_nodes + 1` truncation detection).
