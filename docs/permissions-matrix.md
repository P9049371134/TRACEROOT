# Permissions Matrix — Phase 1E.1 Additions

| Permission | FACTORY_ADMIN | QUALITY_INSPECTOR | INVENTORY_MANAGER | PRODUCTION_MANAGER | VIEWER |
|---|:---:|:---:|:---:|:---:|:---:|
| `quality.hold` | ✓ | ✓ | — | — | — |
| `quality.release_hold` | ✓ | ✓ | — | — | — |
| `quality.templates.manage` | ✓ | ✓ | — | — | — |
| `certificates.upload` | ✓ | ✓ | ✓ | — | — |
| `certificates.verify` | ✓ | ✓ | — | — | — |
| `certificates.revoke` | ✓ | ✓ | — | — | — |
| `documents.read` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `documents.upload` | ✓ | ✓ | — | — | — |
| `documents.download` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `ncr.read` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `ncr.create` | ✓ | ✓ | ✓ | ✓ | — |
| `ncr.manage` | ✓ | ✓ | — | — | — |
| `ncr.close` | ✓ | ✓ | — | — | — |

Note: `financial.read` additionally gates `PURCHASE_INVOICE` and `is_confidential_financial = true` documents across all document APIs. `inventory.scrap` is explicitly required for `POST /api/v1/inventory/scrap-rejected`.

## Phase 1E.2 Additions (Traceability & Recall)

| Permission | FACTORY_ADMIN | QUALITY_INSPECTOR | INVENTORY_MANAGER | PRODUCTION_MANAGER | DESIGN_ENGINEER | VIEWER |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| `traceability.read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `traceability.forward` | ✓ | ✓ | ✓ | ✓ | — | — |
| `traceability.reverse` | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| `traceability.export` | ✓ | ✓ | ✓ | ✓ | — | — |
| `traceability.integrity` | ✓ | ✓ | — | — | — | — |
| `recall.analyse` | ✓ | ✓ | ✓ | ✓ | — | — |

## Phase 1E.3 Additions (QR, Data Matrix, Labels, Engraving & Scanning)

| Permission | FACTORY_ADMIN | PRODUCTION_MANAGER | DESIGN_ENGINEER | MACHINE_OPERATOR | QUALITY_INSPECTOR | INVENTORY_MANAGER | VIEWER |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `identifiers.read` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `identifiers.create` | ✓ | ✓ | ✓ | — | ✓ | ✓ | — |
| `identifiers.revoke` | ✓ | ✓ | — | — | ✓ | — | — |
| `identifiers.replace` | ✓ | ✓ | — | — | ✓ | ✓ | — |
| `identifiers.publish` | ✓ | — | — | — | — | — | — |
| `labels.design` | ✓ | ✓ | ✓ | — | — | ✓ | — |
| `labels.print` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| `labels.export` | ✓ | ✓ | ✓ | — | ✓ | ✓ | — |
| `engraving.export` | ✓ | ✓ | ✓ | — | — | — | — |
| `scans.perform` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — |
| `scans.history` | ✓ | ✓ | — | — | ✓ | ✓ | — |
| `scans.review` | ✓ | ✓ | — | — | ✓ | — | — |

## Phase 1E.4A Additions (Cutting Operations, Remnants & Cutting Scrap)

| Permission | FACTORY_ADMIN | PRODUCTION_MANAGER | DESIGN_ENGINEER | MACHINE_OPERATOR | QUALITY_INSPECTOR | INVENTORY_MANAGER | VIEWER |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `cutting.read` | ✓ | ✓ | ✓ | ✓ | ✓ | — | ✓ |
| `cutting.create` | ✓ | ✓ | ✓ | — | — | — | — |
| `cutting.plan` | ✓ | ✓ | ✓ | — | — | — | — |
| `cutting.approve` | ✓ | ✓ | — | — | — | — | — |
| `cutting.execute` | ✓ | ✓ | — | ✓ | — | — | — |
| `cutting.cancel` | ✓ | ✓ | — | — | — | — | — |
| `remnants.read` | ✓ | ✓ | ✓ | ✓ | — | — | — |
| `cutting_scrap.read` | ✓ | ✓ | ✓ | ✓ | — | — | — |
