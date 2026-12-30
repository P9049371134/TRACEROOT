# Cutting Operations

TRACEROOT 2.0 tracks physical sheet-metal cutting transformations using the existing `cutting_operations`, `cutting_inputs`, and `cutting_outputs` tables.

## Lifecycle

`DRAFT` → `PLANNED` (geometry validated) → `APPROVED` → `IN_PROGRESS` → `COMPLETED` (or `CANCELLED`).

- Planning, editing, and approval **never** consume inventory.
- `POST /api/v1/cutting/operations/{id}/complete` executes inside a single atomic PostgreSQL transaction with row-level locks (`FOR UPDATE`), rechecking quality eligibility, reservation ownership, and Shapely geometry immediately before consuming the input sheet and creating outputs.
- Supported cutting methods: `LASER`, `PLASMA`, `OXY_FUEL`, `WATER_JET`, `BAND_SAW`, `SHEARING`, `MANUAL`, `OTHER`.
- Machine-specific G-code / NC instructions are intentionally out of scope.
