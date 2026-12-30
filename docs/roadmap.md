# TRACEROOT 2.0 Roadmap

## Phase 1 — Core Foundation & Legacy Parity (Split into 1A–1G)

- **Phase 1A — Project Foundation** *(Current — complete)*: Monorepo, preserved legacy backup, Git baseline, FastAPI core, PostgreSQL/Alembic foundation, React/TS/Tailwind shell, live status page, Docker Compose, automated checks, documentation.
- **Phase 1B — Database & Manufacturing Domain Models**: Organizations, users, roles, material grades (density, Indian standards), warehouses/racks, materials & serialized sheet items, stock ledger, genealogy, certificates, inspections, products, assignments, audit logs.
- **Phase 1C — Authentication & Authorization**: Argon2id password hashing, JWT/session handling, RBAC across factory roles, org-level isolation, rate limiting, security audit.
- **Phase 1D — Inventory & Stock Transactions**: Transactional stock actions with `SELECT ... FOR UPDATE`, optimistic locking, density-based sheet weight calculation, low-stock alerts, immutable double-entry ledger.
- **Phase 1E — Genealogy, Inspections & Certificates**: Parent–child cutting ledger, cycle protection, inherited metadata propagation, MTC file storage (≤25 MB, SHA-256), enforced quality-hold gates, deterministic rule-based analyzer.
- **Phase 1F — Professional Frontend & Feature Migration**: Full migration of legacy Material Registry, Detail, Genealogy, Cutting, Inventory, Certificates/Quality, Products, Search, Reports, QR/Data Matrix (locally bundled), and Settings UI.
- **Phase 1G — Legacy Data Migration & Validation**: Validated dry-run JSON importer from `TRACEROOT_FINAL (1).html`, legacy ID & QR payload compatibility, end-to-end parity tests.

## Pilot-Ready Engineering & Commercial Phases (Pre-Factory Pilot)

- **Phase 2 — Shape Designer & DXF Processing**: Parametric 2D shapes, `ezdxf` + `Shapely` + polygon clipping pipeline, explicit unsupported-entity diagnostics, unit conversion, contour/hole detection, drawing revisions, SVG preview.
- **Phase 3 — Baseline Nesting & Material Accounting**: Kerf/margin/collision validator, deterministic Bottom-Left Fill nesting (multi-sheet, remnant), non-double-counted area/remnant/scrap/weight accounting, nested DXF & PDF cutting plans.
- **Phase 4 — Interactive Cutting Workspace**: HTML5 Canvas mm workspace, grid/zoom/pan/drag/rotate/snap/align, multi-select, live collision warnings, undo/redo, cut-order simulation, execute cut into genealogy.
- **Phase 5 — Cost Estimation & Quotations**: Configurable manufacturing parameters (material, laser hourly rate, labour, consumables, pierce, scrap recovery, margin, GST/HSN-SAC), immutable quote snapshots, PDF export, estimated vs. actual variance.

## Post-Pilot Advanced Phases

- **Phase 6 — Advanced True-Shape Optimization**: No-Fit Polygon (NFP/IFP), part-in-part nesting, seeded GA + SA hybrid optimizer, layout comparison, benchmark harness.
- **Phase 7 — Production ERP, 2D Assembly & Analytics**: Customers, suppliers, sales/work orders, machine/operator scheduling, rework/dispatch, 2D multi-DXF assembly & BOM, public QR verification, executive analytics & XLSX/PDF exports.
- **Phase 8 (Optional Future)** — Genuine 3D mechanical assembly (STEP/IGES viewer). Direct CNC machine control and G-code generation remain explicitly out of scope.
