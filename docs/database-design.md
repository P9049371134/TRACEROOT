# Database Design — TRACEROOT 2.0 (Phase 1B)

## Design Principles

- **Authoritative Store:** PostgreSQL 16 (no silent SQLite fallback).
- **Primary Keys:** Internal `UUID` keys paired with human-readable organization-scoped codes (`MAT-000001`, `BAT-000001`, `CUT-000001`, `INS-000001`, `PRD-000001`).
- **Hard Organization Isolation:** Every tenant-owned table enforces `UNIQUE (org_id, id)`. Child tables use composite `FOREIGN KEY (org_id, ref_id) REFERENCES parent(org_id, id)` so PostgreSQL physically rejects cross-organization references.
- **No Destructive History Deletion:** All business FKs use `ON DELETE RESTRICT`. Records are retired via `is_active` / `is_archived` flags or immutable reversal entries.
- **Numeric Precision:** Financial values use `Numeric(14, 2)` (`INR`), engineering lengths/weights/quantities use `Numeric(14, 4)` (`mm`, `kg`, `m²`), areas use `Numeric(18, 4)` (`mm²`), and densities use `Numeric(10, 3)` (`kg/m³`). Unknown measurements remain `NULL`, never `0`.
- **Timestamps:** All stored timestamps are timezone-aware `UTC`; UI displays `Asia/Kolkata` (IST).

## Entity Relationship Diagram

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ ORGANIZATION_MEMBERSHIPS : has
    USERS ||--o{ ORGANIZATION_MEMBERSHIPS : joins
    ORGANIZATION_MEMBERSHIPS ||--o{ ROLE_ASSIGNMENTS : receives
    ROLES ||--o{ ROLE_ASSIGNMENTS : grants

    ORGANIZATIONS ||--o{ SUPPLIERS : owns
    ORGANIZATIONS ||--o{ CUSTOMERS : owns
    ORGANIZATIONS ||--o{ MATERIAL_GRADES : defines
    ORGANIZATIONS ||--o{ WAREHOUSES : operates
    WAREHOUSES ||--o{ STORAGE_LOCATIONS : contains

    SUPPLIERS ||--o{ MATERIAL_BATCHES : supplies
    MATERIAL_GRADES ||--o{ MATERIAL_BATCHES : classifies
    MATERIAL_BATCHES ||--o{ MATERIAL_ITEMS : contains
    MATERIAL_GRADES ||--o{ MATERIAL_ITEMS : grades
    WAREHOUSES ||--o{ MATERIAL_ITEMS : stores
    STORAGE_LOCATIONS ||--o{ MATERIAL_ITEMS : locates

    MATERIAL_ITEMS ||--o{ STOCK_LEDGER : tracks
    MATERIAL_ITEMS ||--o{ MATERIAL_GENEALOGY : parent
    MATERIAL_ITEMS ||--o{ MATERIAL_GENEALOGY : child
    CUTTING_OPERATIONS ||--o{ CUTTING_INPUTS : consumes
    MATERIAL_ITEMS ||--o{ CUTTING_INPUTS : input
    CUTTING_OPERATIONS ||--o{ CUTTING_OUTPUTS : produces
    MATERIAL_ITEMS ||--o{ CUTTING_OUTPUTS : output
    CUTTING_OPERATIONS ||--o{ MATERIAL_GENEALOGY : creates

    DOCUMENTS ||--o{ DOCUMENT_LINKS : attaches
    MATERIAL_BATCHES ||--o{ DOCUMENT_LINKS : batch_doc
    MATERIAL_ITEMS ||--o{ DOCUMENT_LINKS : item_doc
    INSPECTIONS ||--o{ DOCUMENT_LINKS : insp_doc
    MATERIAL_BATCHES ||--o{ INSPECTIONS : batch_qc
    MATERIAL_ITEMS ||--o{ INSPECTIONS : item_qc

    CUSTOMERS ||--o{ PRODUCTS : orders
    PRODUCTS ||--o{ PRODUCT_INSTANCES : serializes
    PRODUCTS ||--o{ ASSEMBLIES : groups
    PRODUCTS ||--o{ PRODUCT_ASSIGNMENTS : requires
    MATERIAL_ITEMS ||--o{ PRODUCT_ASSIGNMENTS : installs
    PRODUCT_ASSIGNMENTS ||--o{ PRODUCT_ASSIGNMENT_HISTORY : audits

    MATERIAL_BATCHES ||--o{ QR_IDENTIFIERS : tags
    MATERIAL_ITEMS ||--o{ QR_IDENTIFIERS : tags
    PRODUCTS ||--o{ QR_IDENTIFIERS : tags
    PRODUCT_INSTANCES ||--o{ QR_IDENTIFIERS : tags
    ASSEMBLIES ||--o{ QR_IDENTIFIERS : tags
    QR_IDENTIFIERS ||--o{ QR_SCAN_EVENTS : logs

    ORGANIZATIONS ||--o{ AUDIT_LOGS : records
    ORGANIZATIONS ||--o{ IDENTIFIER_SEQUENCES : numbers
```

## Database Guarantees vs. Deferred Service-Layer Invariants

| Invariant | Enforced Now (PostgreSQL Phase 1B) | Deferred to Service Layer (Phase 1C–1E / 2) |
|---|---|---|
| Cross-org isolation | Composite FKs `(org_id, ref_id)` | JWT/session tenant scoping & RBAC guards (1C) |
| Unique codes per org | `UNIQUE (org_id, code)` | Concurrency-safe sequence allocator `SELECT FOR UPDATE` (1D) |
| Non-negative & conserved buckets | `CHECK` constraints on `material_items` | Atomic ledger + balance updates with row locks (1D) |
| Idempotent movements | `UNIQUE (org_id, idempotency_key)` | Reversal entry orchestration & tx group balancing (1D) |
| No self-referencing genealogy | `CHECK (parent_item_id <> child_item_id)` | Multi-hop cycle detection via recursive CTE under lock (1E) |
| Single active serialized install | Partial unique index `uq_product_assignments_active_serialized` | Disposition/hold gating & stock bucket transfer (1D/1E) |
| Quality hold / fail blocks | Disposition enum CHECK | Blocking cut/issue/install of `FAILED`, `REJECTED`, `ON_HOLD` (1D/1E) |
| Cutting area/mass reconciliation | Non-negative/positive CHECKs | Exact area/mass conservation within tolerance (Phase 2/3) |
| Append-only audit & inspections | Schema has no mutable update workflows | Enforce immutability via API/service & DB privileges (1C/1E) |
| Document checksum & storage | Metadata columns (no base64 blobs) | Controlled file upload/download & SHA-256 verification (1E) |

## Retention & Immutability

- **Append-only tables:** `stock_ledger`, `inspections`, `product_assignment_history`, `qr_scan_events`, `audit_logs`.
- **Database-level trigger enforcement (Phase 1C):** PostgreSQL trigger `prevent_append_only_mutation()` rejects any `UPDATE` or `DELETE` on all five append-only tables (`migration 0003_authentication`).
- **Phase 1C Auth tables:** `user_sessions` (SHA-256 hashed opaque session/CSRF tokens), `login_attempts` (persistent hashed rate-limit buckets), `employee_invitations` (SHA-256 hashed one-time activation tokens).
- `audit_logs.org_id` is nullable to record anonymous pre-authentication security events without fabricating foreign keys.
- Corrections to stock movements use reversal rows (`reversal_of_id`).
- Corrections to inspections create a new row with `supersedes_inspection_id`.
- Inactive suppliers, customers, grades, locations, and archived materials remain intact for audit and recall traceability.
