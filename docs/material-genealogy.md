# Material Genealogy — Phase 1E.2

TRACEROOT 2.0 models manufacturing lineage as a **directed acyclic graph (DAG)** backed by PostgreSQL recursive CTEs and existing domain tables (`material_batches`, `material_items`, `material_genealogy`, `cutting_operations`, `cutting_inputs`, `cutting_outputs`, `products`, `product_instances`, `product_assignments`, `inspections`, `documents`, `document_links`, `non_conformance_reports`).

## Canonical Edge Direction & Categories
| Category | Edge Type | Direction | Meaning |
|---|---|---|---|
| `RECEIPT` | `SUPPLIED_BY` | Supplier → Batch | Supplier who delivered the batch |
| `RECEIPT` | `RECEIVED_IN_BATCH` | Batch → Material Item | Individual sheet/lot received in the batch |
| `TRANSFORMATION` | `DERIVED_FROM` | Parent Item → Child Item | Cut/split descendant lineage |
| `TRANSFORMATION` | `REMNANT_OF` | Parent Item → Remnant Item | Reusable remnant lineage |
| `TRANSFORMATION` | `CONSUMED_BY` | Input Item → Cutting Operation | Material consumed by a cutting op |
| `TRANSFORMATION` | `PRODUCED_BY` | Cutting Operation → Output Item | Output component/remnant produced |
| `ASSEMBLY` | `INSTALLED_IN` | Material Item → Product | Active product installation |
| `ASSEMBLY` | `REMOVED_FROM` | Material Item → Product | Historical removed assignment |
| `EVIDENCE` | `CERTIFIED_BY` | Batch/Item/Inspection → Document | Supporting evidence (never creates fake ancestry!) |
| `QUALITY` | `INSPECTED_BY` | Batch/Item → Inspection | Append-only inspection record |
| `QUALITY` | `AFFECTED_BY_NCR` | Batch/Item → NCR | Non-conformance report link |

## Historical Evidence Integrity
- `POST /api/v1/documents/{id}/supersede` copies **only** batch and material-item links to the new revision. Historical `inspection_id` links remain permanently pinned to the exact document revision, checksum, and verification status recorded during inspection.
- Parent/batch certificates are explicitly labeled `INHERITED_BATCH` or `HISTORICAL_INSPECTION_EVIDENCE`. A parent certificate does not automatically certify a newly cut child component.
