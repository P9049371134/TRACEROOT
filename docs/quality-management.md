# Quality Management — Phase 1E.1

TRACEROOT 2.0 implements an append-only industrial quality management system integrated directly with PostgreSQL inventory controls.

## Core Principles
1. **Rejection is separated from physical scrap.** Rejecting material during quarantine resolution moves stock from `QUARANTINED` to `REJECTED` with an explicit disposition choice (`RETURN_TO_SUPPLIER`, `REWORK_REQUIRED`, `REINSPECTION_REQUIRED`, `APPROVED_FOR_SCRAP`, `REMAIN_ON_HOLD`). No `ScrapRecord` or financial write-off is created automatically. Physical disposal requires explicit `inventory.scrap` authorization via `POST /api/v1/inventory/scrap-rejected`.
2. **Accurate mixed quarantine outcomes.** If a quarantine lot has both approved and rejected quantities and zero remaining quantity, its final status is `MIXED` (e.g., `15 kg = 10 kg approved + 5 kg rejected + 0 kg remaining`).
3. **Replay-safe idempotency.** `quarantine_resolutions` is append-only (enforced by a PostgreSQL trigger) and stores `(org_id, idempotency_key, request_hash)`. Retries with identical payloads return `replayed: true` even after the lot is closed or versions advance; conflicting reuse returns HTTP `409 IDEMPOTENCY_CONFLICT`.
4. **Exact minor-unit cost reconciliation.** Repeated partial resolutions allocate proportional INR cost and absorb rounding residuals on the final resolution so the sum of resolutions equals the lot's original `allocated_cost_inr`.
5. **Production eligibility.** Only `PASSED` material without an active blocking NCR (`blocks_production = true`) can be reserved or issued. `CONDITIONAL`, `PENDING`, `ON_HOLD`, `FAILED`, and `REJECTED` remain blocked.
6. **Human approval required.** Automated Decimal dimensional evaluation calculates deviation and `PASS`/`FAIL`/`MANUAL` status, but never silently replaces the inspector's required final decision.

## Historical Diagnostics
Pre-1E.1 quarantine rejections that created automatic scrap records with `idempotency_key LIKE 'qrn-scr:%'` are surfaced as read-only `WARNING` entries (`LEGACY_AUTO_SCRAP_FROM_QUARANTINE`) in `GET /api/v1/inventory/reconciliation`. Historical records are never silently rewritten.
