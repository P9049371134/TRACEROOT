# API Reference

When `DOCS_ENABLED=true`, interactive OpenAPI docs are served at `http://127.0.0.1:8080/api/v1/docs` (or direct backend `:8000/docs`).

## Core Routers (`backend/app/api/v1/`)
- `auth` — Session login, logout, logout-all, CSRF cookie, `/auth/me`
- `employees` — Users, 7 RBAC roles, invitations, revocation
- `master_data` — Suppliers, customers, material grades, warehouses, racks, `POST /master/import-csv`
- `inventory` & `inventory_ops` — Goods receipt, reservations, issues, returns, quarantine, rejected stock, scrap, reconciliation
- `analytics` — Dashboard KPIs, trends, unit-separated balances, alerts
- `quality_docs` — Inspections, templates, pinned certificate revisions, NCRs
- `traceability` — Explorer, forward/reverse graphs, factory network, recall impact
- `identifiers` — QR / Data Matrix generation, scanning, label templates & PDFs
- `cutting` & `assembly` — Cutting operations, remnants, BOMs, assembly work orders, 2D/3D viz
- `engineering` — DXF import/validation/revisions, Component Library, Nesting Studio, DXF export
- `commercial` — Machine/material rates, `POST /commercial/estimate-cost`, `POST /commercial/estimate-from-nesting`, quotations & redacted PDF
- `production` — Enquiries, Sales Orders, Production Orders, Job Cards, Gantt `PATCH /ops/job-cards/{id}/schedule`, eligible dispatch products, strict `POST /ops/dispatches`, `GET /ops/dispatches/{id}/challan-pdf`, pilot feedback
