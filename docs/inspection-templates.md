# Versioned Inspection Templates

Reusable quality checklists are stored in `inspection_templates` (`TPL-000001`).

- **Versioned immutability:** Updating a template via `POST /api/v1/quality/templates/{id}/versions` creates a new `version_num` row and marks the prior row inactive. Past `inspections` always retain `template_id`, `template_version`, `expected_specs`, and evaluated `measurements`.
- **Dimensional Engine (`backend/app/services/dimensional_service.py`):**
  - Uses Python `Decimal` arithmetic (never binary float).
  - Supports symmetric and asymmetric tolerances (`expected - lower_tol` to `expected + upper_tol`).
  - Supports configurable `inclusive` boundary checking.
  - Rejects negative tolerances and unit mismatches (`measured_unit != unit`).
  - Treats `None` / blank measurements as `NOT_MEASURED` (never `0`).
  - Never invents industry tolerances; all limits come from authorized templates or inspector input.
- **Rules:** Templates support `mandatory_remarks` and `requires_evidence` (at least one attached document ID).
