# TRACEROOT 2.0 — Operational Handbook

Complete operational, engineering, commercial, quality, scheduling, traceability, backup, and pilot acceptance manual for Indian MSME sheet-metal fabrication factories and CNC laser-cutting workshops.

> **Deployment Baseline:** PostgreSQL 16 · FastAPI (Python 3.12) · React 18 / TypeScript (strict) / Vite / Tailwind CSS · Alembic head `0014_commercial_production`.

---

## Table of Contents

1. [Installation & Local Deployment](#1-installation--local-deployment)
2. [Factory Setup & Onboarding Wizard](#2-factory-setup--onboarding-wizard)
3. [Administrator Handbook (RBAC, Security & Sessions)](#3-administrator-handbook-rbac-security--sessions)
4. [Shop-Floor Operator Handbook (EN / HI / MR)](#4-shop-floor-operator-handbook-en--hi--mr)
5. [Engineering, DXF Import & Automatic Nesting Guide](#5-engineering-dxf-import--automatic-nesting-guide)
6. [Manufacturing Costing & Quotations Guide](#6-manufacturing-costing--quotations-guide)
7. [Production Orders, Interactive Gantt & Dispatch Guide](#7-production-orders-interactive-gantt--dispatch-guide)
8. [Quality Management, Certificates, QR Labels & Traceability](#8-quality-management-certificates-qr-labels--traceability)
9. [Backup, Restore Rehearsal & Disaster Recovery](#9-backup-restore-rehearsal--disaster-recovery)
10. [Architecture, API Reference & Database Invariants](#10-architecture-api-reference--database-invariants)
11. [End-to-End MSME Demonstration Walkthrough](#11-end-to-end-msme-demonstration-walkthrough)
12. [Factory Pilot Acceptance Checklist & Troubleshooting](#12-factory-pilot-acceptance-checklist--troubleshooting)

---

## 1. Installation & Local Deployment

### Hardware & Runtime Prerequisites
- **CPU/RAM:** Apple Silicon (ARM64) or x86_64 host, 8 GB minimum RAM (16 GB recommended).
- **Disk:** At least 5 GB free for PostgreSQL volumes, document uploads, and backups.
- **Software:** Docker Desktop / Engine with Docker Compose v2.

### Starting the Stack
1. Copy `.env.example` to `.env` if `.env` does not exist and fill in strong local credentials (never commit `.env`).
2. Start PostgreSQL, run migrations, and launch backend + Nginx frontend:
   ```bash
   docker compose up -d --build
   ```
3. Verify service health:
   - UI (Nginx proxy): `http://127.0.0.1:8080`
   - API health: `http://127.0.0.1:8080/api/v1/health`
   - API readiness (DB connected): `http://127.0.0.1:8080/api/v1/ready`

### Safety Rules
- **NEVER** run `docker compose down -v` on a live factory host — it permanently destroys PostgreSQL volumes.
- Always run migrations through the dedicated migration owner role; runtime API containers use the least-privilege application role.
- For isolated development/testing, use a separate database (`traceroot_test`) and separate port (`8011`/`4174`).

---

## 2. Factory Setup & Onboarding Wizard

Navigate to **`/settings/onboarding`**.

The 10-step wizard automatically detects live setup status from PostgreSQL:
1. Factory Information & Branding (`/system-status`)
2. Employees, Roles & Permissions (`/employees`)
3. Warehouses & Storage Racks (`/warehouses`)
4. Material Grades & Densities (`/grades`)
5. Suppliers & Customers (`/customers`, `/suppliers`)
6. Machines & Operating Rates (`/ops/machines`)
7. Engineering DXF Drawings (`/engineering/drawings`)
8. Quality Inspection Templates (`/quality/templates`)
9. QR & Label Printer Templates (`/identify/labels`)
10. First Material Receipt & Pilot Sign-Off (`/receive`)

### Transactional CSV Master-Data Import
Bulk-onboard **Suppliers**, **Customers**, and **Material Grades** cleanly without risking overwrites:
1. Select the entity type (`suppliers`, `customers`, or `grades`).
2. Click **Download Template** for exact headers (Excel users: *Save As → CSV UTF-8*).
3. Upload the `.csv` file and map columns using the interactive dropdowns.
4. Click **Validate & Dry-Run Preview**. Review any row errors and skipped duplicate names.
5. Click **Commit Transactional Import** (`settings.manage` permission required). If **any** row has an error, the backend executes an atomic rollback — **zero partial writes** occur. Existing records with matching names are skipped and never silently overwritten.

---

## 3. Administrator Handbook (RBAC, Security & Sessions)

### Authentication & Session Architecture
- Passwords hashed with **Argon2id**.
- Server-side opaque session tokens (SHA-256 hashed in PostgreSQL), transmitted via `HttpOnly` + `SameSite` cookies (no JWTs in `localStorage`).
- CSRF double-submit protection (`X-CSRF-Token` header on all mutating calls).
- Password change, user deactivation, and logout-all-devices immediately revoke active sessions.

### Key Permissions & Financial Redaction
| Capability | Required Permission |
|---|---|
| View cost, profit, margin, purchase totals | `financial.read` (redacted server-side when absent!) |
| Manage master data, CSV import, machine rates | `settings.manage` |
| Create cutting plans & job cards | `cutting.create` |
| Reschedule Gantt timeline jobs | `cutting.plan` |
| Approve dispatches & confirm deliveries | `assemblies.approve` |
| Manage employees & invitations | `employees.manage` |

---

## 4. Shop-Floor Operator Handbook (EN / HI / MR)

Navigate to **`/ops/operator`** on any tablet or shop-floor touchscreen.
- Switch interface language anytime: **English · हिन्दी · मराठी**.
- Large touch-friendly buttons for **Start**, **Pause**, **Complete**, and **Report Issue**.
- Server enforces strict job-card transitions (`ASSIGNED → MATERIAL_VERIFIED → READY → STARTED → PAUSED → COMPLETED → QC_PENDING → ACCEPTED → CLOSED`).
- Operators record manufacturing execution status only — TRACEROOT does **not** directly actuate CNC lasers or machinery.
- Use **`/identify/scan`** with a USB scanner or camera to verify physical heat numbers, material IDs, and cutting eligibility before loading sheets onto the bed.

---

## 5. Engineering, DXF Import & Automatic Nesting Guide

### DXF Drawing Import (`/engineering/drawings`)
- Supported entities: `LINE`, `ARC`, `CIRCLE`, `ELLIPSE`, `LWPOLYLINE`, `POLYLINE`, `SPLINE`, and expanded `INSERT` blocks.
- Unsupported entities are explicitly reported — never silently ignored.
- **Material thickness is never inferred from DXF geometry.** Specify thickness explicitly during component/material linkage.
- Repairing geometry creates a new immutable `DrawingRevision` and preserves prior revision checksums (`SHA-256`).

### Automatic True-Shape Nesting (`/engineering/nesting`)
1. Pick actual eligible inventory sheets or irregular remnants (server re-verifies quality disposition, availability, and geometry).
2. Add parts directly from **Drawings**, **Component Library**, or parametric shapes (`RECTANGLE`, `CIRCLE`, `RING`, `TRIANGLE`, `HEXAGON`).
3. Click **Recommend Remnants** to check existing usable offcuts **before** cutting fresh sheets.
4. Click **Run & Save Nesting** (Shapely 2.x multi-strategy heuristic: *Fast*, *Tight Pack*, *Max Remnant*, *Min Sheets*). Supports nesting inside interior holes when enabled.
5. Click **Create Cutting Operation(s)** to create linked `CuttingOperation` **and authoritative `CuttingInput` rows** (does **not** consume stock during planning; guards against duplicate conversions).
6. Export **R2010 DXF** for machine CAM software.

---

## 6. Manufacturing Costing & Quotations Guide

### Authoritative Nesting-to-Costing (`/commercial/costing`)
- Click **Calculate Cost** from Nesting Studio (`?nestingJobId=...&candidateIndex=...`) to invoke `POST /api/v1/commercial/estimate-from-nesting`.
- Computes **per-component** area-allocated DB `MaterialItem.total_cost`, exact cutting perimeter, and exact pierce count (`1 + interior_hole_count`) — **no average perimeter substitution across heterogeneous parts!**
- Missing inventory cost is explicitly flagged (`has_unknown_material_cost: true`) — never silently fabricated.

### Anti-Double-Counting Hourly Rates
Each `MachineProfile` tracks `includes_in_hourly_json` flags (`electricity`, `labour`, `consumables`, `maintenance`). When checked, separate add-on rates for those categories are automatically zeroed out during estimation so costs are never counted twice.

### Margin vs Markup (Exact Decimal)
- **Profit Margin:** `Unit Price = Unit Cost / (1 - margin%)`
- **Markup:** `Unit Price = Unit Cost × (1 + markup%)`
- Clicking **Create Quotation** preserves each component's `cost_breakdown_json`, `machine_profile_id`, and `is_demo` flag.

### Quotation Lifecycle & Customer-Facing PDF (`/commercial/quotations`)
Strict transitions: `DRAFT → PENDING_APPROVAL → APPROVED → SENT → ACCEPTED → CONVERTED`.
- Only `ACCEPTED` quotations can convert into a `SalesOrder`.
- Revisions preserve the base quote code and increment `revision_number`.
- **Customer-facing PDF** (`/api/v1/commercial/quotations/{id}/pdf`) strictly omits internal cost, profit, and margin fields.

---

## 7. Production Orders, Interactive Gantt & Dispatch Guide

Navigate to **`/ops/orders`**.
- **Enquiries:** Log customer requirements with material specs and linked DXF drawings.
- **Sales Orders:** Created from accepted quotations; tracks partial fulfillment (`CONFIRMED → IN_PRODUCTION → PARTIALLY_DISPATCHED → COMPLETED`).
- **Production Orders:** Linked to specific Sales Orders and line items with live raw-sheet/remnant context.
- **Interactive Gantt Timeline (`Schedule / Gantt`):**
  - Switch between **DAY / WEEK / MONTH** views and **Machines / Operators** lanes.
  - Drag job bars horizontally to reschedule time slots (snaps to 30 min) or vertically across machine lanes.
  - Use **-1h / +1h Start** and **-1h / +1h Duration** buttons on the selected bar for precision adjustments.
  - Machines in `MAINTENANCE` or `DOWN` status show diagonal red hazard blocks and reject bookings (`409`).
  - Double-booking conflicts return `409` from `PATCH /api/v1/ops/job-cards/{id}/schedule` (locked with `FOR UPDATE`) and **automatically revert** the bar with a clear alert banner.
  - Shift reference: Shift A (`06:00–14:00 IST`), Shift B (`14:00–22:00 IST`).
- **QC-Gated Dispatches (`Dispatches`):**
  - Enforces exact **customer match**, **order reference match** (`ORDER_REFERENCE_MISMATCH` blocks cross-order dispatch even for the same customer!), **per-line remaining quantity** (`:L{index}` tracking, `EXCEEDS_LINE_QTY`), **`is_demo` isolation** (`MIXED_DEMO_OPERATIONAL`), **`READY_FOR_DISPATCH`** status, **`PASSED` QC**, and zero active batch/component holds.

---

## 8. Quality Management, Certificates, QR Labels & Traceability

- **Quarantine & Rejections (`/quality/*`):** Quality rejection never automatically writes off stock as scrap. Mixed resolutions accurately report `MIXED` status (`original = approved + rejected + remaining`).
- **Certificates & Revision Pinning:** Uploading Certificate V2 supersedes V1 for current use while keeping historical inspections pinned to the exact document revision (`V1` + checksum) verified at inspection time.
- **Industrial Label Designer (`/identify/labels`):** Supports `20×20`, `25×25`, `30×30`, `50×30`, `75×50`, and `100×50` mm presets with real QR/Data Matrix rendering, DPI selection (`203/300/600`), quiet-zone validation, and overflow blocking.
- **Traceability Explorer (`/traceability`):** Auto-loads authorized records across Raw Materials, Batches, Components, Remnants, and Finished Products with Graph, Tree, Timeline, Factory Network, and Recall Impact views.
- **3D Assembly Viewer (`/manufacturing/assembly/:instanceId`):** Renders real extruded component profiles with interior holes using Three.js (`THREE.ExtrudeGeometry`), supporting orbit/pan/zoom, explode slider, opacity, hide/show, and camera presets (`ISO/TOP/FRONT/SIDE`). Explicitly labelled **`SCHEMATIC LAYOUT`** when exact CAD assembly mating coordinates are not persisted.

---

## 9. Backup, Restore Rehearsal & Disaster Recovery

### Creating Verified Backups
```bash
set -a && source .env && set +a
docker exec traceroot-db-1 pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc \
  > "backups/traceroot_$(date +%Y%m%d_%H%M%S).dump"
tar -czf "backups/docs_$(date +%Y%m%d_%H%M%S).tar.gz" backend/data/documents
```

### Restoring into a Disposable Check Database (Rehearsal)
```bash
docker exec traceroot-db-1 createdb -U "$POSTGRES_USER" traceroot_restore_check
docker exec -i traceroot-db-1 pg_restore -U "$POSTGRES_USER" -d traceroot_restore_check --no-owner \
  < backups/your_backup.dump
docker exec traceroot-db-1 psql -U "$POSTGRES_USER" -d traceroot_restore_check \
  -c "SELECT count(*) FROM material_items; SELECT version_num FROM alembic_version;"
docker exec traceroot-db-1 dropdb -U "$POSTGRES_USER" traceroot_restore_check
```

---

## 10. Architecture, API Reference & Database Invariants

- **Database Invariants:**
  - Every stock-bearing row preserves `original_qty = available + reserved + issued + installed + scrapped + consumed_by_cutting + quarantined + rejected` (with exact `Decimal` / paise financial allocation).
  - Organization isolation enforced via composite `(org_id, id)` foreign keys across tenants.
  - Sample/operational separation enforced via `is_demo` across commercial, nesting, cutting, assembly, and dispatch records.
- **Core Routers (`backend/app/api/v1/`):** `auth`, `employees`, `master_data` (incl. `POST /master/import-csv`), `inventory`, `inventory_ops`, `analytics`, `quality_docs`, `traceability`, `identifiers`, `cutting`, `assembly`, `engineering`, `commercial` (incl. `POST /commercial/estimate-from-nesting`), `production` (incl. exact SO-line dispatch & `PATCH /ops/job-cards/{id}/schedule`).
- **Interactive OpenAPI Docs:** Enable `DOCS_ENABLED=true` and browse `/docs`.

---

## 11. End-to-End MSME Demonstration Walkthrough

1. Log in as factory admin on your local instance (`TR-001` or isolated demo factory).
2. Verify factory health on the Dashboard (`/`), toggle Light/Dark mode, and test `⌘K` Global Search.
3. Open **Onboarding Wizard** (`/settings/onboarding`) to review live completion and CSV import template preview.
4. Open **Drawings** (`/engineering/drawings`) and inspect an approved DXF revision → click **Send to Nesting**.
5. Open **Nesting Studio** (`/engineering/nesting`), select an eligible sheet/remnant, run nesting, export DXF, click **Calculate Cost**.
6. On **Cost Calculator** (`/commercial/costing`), verify exact per-component perimeter, hole pierces, and material allocation → click **Create Quotation**.
7. On **Quotations** (`/commercial/quotations`), transition `DRAFT → PENDING_APPROVAL → APPROVED → SENT → ACCEPTED`, download the customer-facing PDF (confirm zero internal costs visible), and convert to a **Sales Order**.
8. On **Orders & Dispatch** (`/ops/orders`), switch to **Schedule / Gantt**, toggle Day/Week/Month and Machine/Operator lanes, drag a job bar, and verify conflict auto-revert.
9. Open **Operator Mode** (`/ops/operator`) and toggle English / हिन्दी / मराठी.
10. Open an Assembly (`/manufacturing/assembly/:instanceId`), test the **3D Extruded Viewer** + Explode slider.
11. Open **Traceability Explorer** (`/traceability`) and verify full forward/backward genealogy from raw sheet to finished product.

---

## 12. Factory Pilot Acceptance Checklist & Troubleshooting

### Pre-Pilot Sign-Off Checklist
- [ ] Latest PostgreSQL dump & documents tarball backed up and restore-rehearsed.
- [ ] All automated backend tests and frontend `tsc`/`lint`/`vitest`/`build` pass.
- [ ] Zero stock conservation or financial paise reconciliation discrepancies (`/reports/reconciliation`).
- [ ] Sample data (`is_demo=true`) verified isolated from live operational records.
- [ ] Real shop-floor QR / Data Matrix labels physically printed and scanned across target presets (`20×20` through `100×50` mm).
- [ ] Operator Mode verified on actual shop-floor tablet with factory operators.
- [ ] Pilot observations logged inside `/pilot/feedback`.

### Common Troubleshooting
| Symptom | Cause | Resolution |
|---|---|---|
| `409 ORDER_REFERENCE_MISMATCH` on dispatch | Product belongs to a different sales order (even for same customer) | Dispatch against the matching `SalesOrder` code. |
| `409 EXCEEDS_LINE_QTY` on dispatch | Units exceed remaining quantity on selected SO line | Verify `sales_order_line_index` and prior dispatches. |
| `409 MIXED_DEMO_OPERATIONAL` | Attempting to mix `is_demo=true` and operational records | Keep sample and live workflows strictly separated. |
| `409` on Gantt drag-and-drop | Overlapping job window or machine in `MAINTENANCE` | Drop onto an open slot on an `AVAILABLE` machine. |
| `alembic` auth error from CLI | Missing env credentials | Load `.env` with `set -a && source .env && set +a` before running commands. |
| 3D viewer shows schematic label | Exact CAD mating transforms not stored in DB | Expected behavior — coordinates are clearly flagged `SCHEMATIC LAYOUT`. |
