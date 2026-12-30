# Traceability Explorer

Accessible at `/traceability` (requires `traceability.read`, plus `traceability.forward` / `traceability.reverse` for direction checks).

## Three View Modes
1. **Graph View:** Lazy-loaded **React Flow (`@xyflow/react`) + Dagre (`@dagrejs/dagre`)** DAG visualizer (both MIT-licensed). Supports left-to-right / top-to-bottom layout, zoom, pan, minimap, fullscreen, toggleable supporting evidence, ancestor/descendant highlighting on node click, JSON graph export, accessible color + text legend, and detail drawer navigation.
2. **Hierarchical Tree View:** Expandable branches lazily fetched via `GET /api/v1/traceability/tree/children` so large factories never load all descendants upfront.
3. **Manufacturing Timeline View:** Chronological events formatted in the organization's configured timezone (`Asia/Kolkata` default) across receipts, stock ledger, transfers, returns, quarantine, inspections, certificates, NCRs, scrap, and product assignments.

## Global Search
`GET /api/v1/traceability/search` performs indexed org-isolated exact & partial matching across material codes, legacy codes, batch codes, heat numbers, supplier lot refs, inspections, certificates, NCRs, cutting operations, products, and assemblies. Confidential financial documents are omitted when callers lack `financial.read`.
