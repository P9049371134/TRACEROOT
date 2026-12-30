# Products & Versioned Bill of Materials (BOM) — TRACEROOT 2.0

## Overview

Phase 1E.4B introduces authoritative product definitions (`products`), versioned Bills of Materials (`bom_revisions` + `bom_items`), and concurrency-safe code generation (`PRD-`, `BOM-`, `AWO-`, `PRD-I-`).

## Core Invariants

1. **Immutable Approved BOMs:** Once a `BomRevision` is transitioned to `APPROVED`, editing it is rejected with `409 BOM_IMMUTABLE`. Engineering changes must be cloned into a new revision; approving the new revision atomically marks the previous approved revision `SUPERSEDED`.
2. **Multi-Level Cycle Prevention:** Direct (`A → A`) and transitive (`A → B → A`) subassembly cycles are blocked both in the service layer and by PostgreSQL trigger `trg_bom_prevent_cycle` (serialized with an org-scoped advisory lock).
3. **Strict Material Compatibility (No Auto-Substitution):** `check_bom_availability` and `install_component` never automatically substitute a different material grade. Explicit `alt_material_grade_ids` must be configured on the BOM line and opted into with `allow_approved_alternative=true`.
4. **Sample Provenance Separation:** `is_demo=True` sample records cannot be mixed with `is_demo=False` operational records within the same assembly work order or product instance.
5. **Non-Destructive Planning:** Creating or approving an Assembly Work Order creates `ProductInstance` placeholders without consuming inventory.
