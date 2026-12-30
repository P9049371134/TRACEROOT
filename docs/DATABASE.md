# Database Design & Migrations

- **Engine:** PostgreSQL 16 (`traceroot_pgdata` persistent Docker volume).
- **Migrations:** Alembic (`backend/migrations/versions/0001` through **`0015_dispatch_fulfillments`**).
- **Key Invariants:**
  - `original_qty = available + reserved + issued + installed + scrapped + consumed_by_cutting + quarantined + rejected`
  - Deterministic paise-exact `Decimal` allocation across receipts, cutting outputs, and assemblies.
  - Unique `(org_id, product_instance_id)` on `dispatch_fulfillments` preventing double fulfillment.
  - Strict `is_demo` separation preventing mixed sample and operational orders/dispatches.
- **Safety:** `backend/migrations/env.py` prints `[alembic] target_database=...`, verifies `SELECT current_database()`, refuses live `traceroot`/`postgres` when `ENVIRONMENT=test`, and calls `connection.commit()` to avoid SQLAlchemy 2.0 savepoint rollback.
