# Identifier Lifecycle & Anomaly Monitoring

Every identifier in `qr_identifiers` targets exactly one entity (`MATERIAL_BATCH`, `MATERIAL_ITEM`, `PRODUCT`, `PRODUCT_INSTANCE`, or `ASSEMBLY`) enforced by PostgreSQL `CHECK` constraints (`num_nonnulls(...) = 1`) and composite organization-scoped foreign keys.

## Lifecycle States

- `ACTIVE` — Valid for operational scanning and printing. Repeated registration reuses the existing active identifier.
- `REVOKED` — Permanently deactivated with mandatory audit reason. Never reused.
- `REPLACED` — Superseded by a new identifier (`replaced_by_id`, `label_revision + 1`). Database trigger `trg_qr_prevent_replacement_cycle` enforces an acyclic replacement chain using a per-org advisory lock.

## Scan History & Anomalies

- `qr_scan_events` is **strictly append-only** (DB trigger blocks `UPDATE` and `DELETE`).
- Scans are flagged `is_anomaly_flagged=true` for `REVOKED` codes, `REPLACED` codes, repeated `UNKNOWN` probes, or high-frequency bursts (`SCAN_ANOMALY_THRESHOLD` within `SCAN_ANOMALY_WINDOW_MINUTES`).
- Anomaly reviews (`PATCH /api/v1/scans/{id}/review`) append immutable `SCAN_ANOMALY_REVIEWED` records to `audit_logs` rather than mutating historical scan events.
