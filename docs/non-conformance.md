# Non-Conformance Reports (NCR)

NCRs (`non_conformance_reports`, code prefix `NCR-`) track quality defects, containment holds, corrective actions, and explicit closure approvals.

## Lifecycle
`OPEN` → `UNDER_REVIEW` → `CORRECTIVE_ACTION` → `AWAITING_REINSPECTION` → `RESOLVED` → `CLOSED`

- **Production Blocking:** When `blocks_production = true` and status is not `RESOLVED` or `CLOSED`, `inventory_tx_service._ensure_production_eligible()` blocks reserving or issuing the linked material item or any item in the linked batch with HTTP `409 NCR_BLOCKED`.
- **Explicit Closure:** NCRs can **never** be closed automatically by entering an inspection or through `PATCH`. Closure requires `POST /api/v1/quality/ncrs/{id}/close` with `ncr.close` permission, optimistic concurrency version, and mandatory resolution text.
- **Dispositions:** `RETURN_TO_SUPPLIER`, `REWORK_REQUIRED`, `REINSPECTION_REQUIRED`, `APPROVED_FOR_SCRAP`, `REMAIN_ON_HOLD`.
