# Material Transformation & Genealogy Integration

Completed cutting operations perform atomic material transformation:

1. Source sheet (`available_qty` or associated `reserved_qty`) transitions to `CONSUMED_BY_CUTTING` (`status = 'CONSUMED'`) and its location balances are zeroed so parent sheets and derived children are never double-counted.
2. Each finished component (`CMP-xxxxxx`) and each disconnected usable remnant (`REM-xxxxxx`) receives its own serialized `MaterialItem` inheriting parent batch, grade, thickness, density snapshot, and `is_demo` provenance.
3. New outputs default to `quality_disposition = 'PENDING'` — parent inspection approval is **never** silently copied to cut outputs.
4. `MaterialGenealogy` edges (`CUT_FROM` for components, `REMNANT_FROM` for remnants) are created through the advisory-lock DAG cycle-safe `add_genealogy_edge()` helper, enabling multi-generation forward/reverse traceability and recall analysis.
5. Completed cutting operations cannot be cancelled or simply reversed like normal stock moves.
