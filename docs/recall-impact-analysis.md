# Recall Impact Analysis (Read-Only)

Accessible at `/traceability/recall` (`POST /api/v1/traceability/recall/analyse`, permission `recall.analyse`).

## Strictly Read-Only Guarantee
Recall Impact Analysis **never** modifies inventory balances, quality dispositions, customer records, supplier status, or external notifications.

## Key Safeguards
- **Heat-number ambiguity:** Identical heat numbers received from different suppliers are **never** conflated. When multiple batches match a heat number, the API returns `ambiguous_heat_number: true` with `matching_batches` for explicit user selection.
- **Multi-input uncertainty:** Descendants produced by cutting operations with multiple inputs are flagged `AMBIGUOUS_MULTI_INPUT`.
- **Stock non-duplication:** Consumed parent sheets appear under `consumed` and are **never** counted as `available` inventory.
- **Current vs. historical installations:** Product assignments clearly separate `CURRENT` (`ASSIGNED`, `ISSUED`, `INSTALLED`) from `HISTORICAL` (`REMOVED`, `SCRAPPED`, `CANCELLED`).
- **Exports:** CSV, XLSX, and PDF exports via `GET /api/v1/traceability/reports/{type}/export` (`traceability.export`), clearly marking truncated graphs.
