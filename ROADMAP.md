# TRACEROOT 2.0 — Roadmap

## Completed (Alpha Freeze — Dec 2026)
- Foundation, Docker Compose, PostgreSQL 16, Alembic `0001`–`0015_dispatch_fulfillments`
- Auth, RBAC, multi-org isolation, audit logs
- Raw material inventory, exact Decimal/paise financial allocation, quarantine & NCRs
- Material genealogy, Traceability Explorer, Recall Impact, QR/Data Matrix & Label Designer
- DXF import/viewer, true-shape heuristic nesting, cutting operations & remnant management
- Cost calculator, quotations + redacted PDF, Sales/Production Orders, interactive Gantt
- Strict dispatch fulfillment (`0015`), Delivery Challan PDF, EN/HI/MR Operator Mode
- Schematic 3D extruded assembly viewer, onboarding wizard & transactional CSV import

## Planned Next
- Native `.xlsx` spreadsheet import in Onboarding Wizard (currently CSV UTF-8)
- Persistent 3D CAD assembly mating coordinates (upgrade from `SCHEMATIC LAYOUT`)
- Automated e-invoice / GST e-Way Bill export integration for Indian MSMEs
- Advanced multi-sheet genetic/simulated-annealing nesting optimization
- Mobile PWA offline barcode scan queue for shop floors with intermittent Wi-Fi
- Automated scheduled PostgreSQL + document backups with cloud storage target
- Expanded Playwright CI E2E suite covering full dark-mode and Marathi operator checks
