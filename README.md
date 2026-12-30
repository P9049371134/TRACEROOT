# TRACEROOT 2.0

**Industrial Material Traceability & Manufacturing Management Platform for MSMEs**

TRACEROOT 2.0 brings raw material traceability, DXF engineering, true-shape automatic nesting, cutting planning, remnant reuse, manufacturing costing, quotations, production scheduling, quality control, 3D schematic assembly visualization, and QC-gated dispatch together in one self-hosted platform designed for real sheet-metal fabrication factories and CNC laser-cutting workshops.

![Status](https://img.shields.io/badge/status-2.0.0--alpha.1%20(frozen)-amber)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-336791)
![React](https://img.shields.io/badge/React-18%20%2B%20TypeScript-61DAFB)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED)

> **License / Rights:** All rights reserved. No open-source license has been assigned. See [CONTRIBUTING.md](./CONTRIBUTING.md).

---

## Table of Contents
1. [Screenshots](#screenshots)
2. [Problem Statement](#problem-statement)
3. [Implemented Modules & Features](#implemented-modules--features)
4. [Technology Stack](#technology-stack)
5. [System Architecture](#system-architecture)
6. [Directory Structure](#directory-structure)
7. [Prerequisites](#prerequisites)
8. [Quick Start (Docker Compose)](#quick-start-docker-compose)
9. [Development Without Docker](#development-without-docker)
10. [Optional Sample Data & Demo Walkthrough](#optional-sample-data--demo-walkthrough)
11. [Running, Stopping & Backing Up](#running-stopping--backing-up)
12. [Testing & Safety Guards](#testing--safety-guards)
13. [Troubleshooting](#troubleshooting)
14. [Contributing](#contributing)
15. [Project Status & Known Limitations](#project-status--known-limitations)

---

## Screenshots

| Factory Operations Dashboard | Engineering Drawings (DXF) |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Drawings](docs/screenshots/drawings.png) |

| True-Shape Nesting Studio | Authoritative Nesting Costing |
|---|---|
| ![Nesting Studio](docs/screenshots/nesting_studio.png) | ![Cost Calculator](docs/screenshots/cost_calculator.png) |

| Interactive Gantt Schedule | Create Dispatch & Delivery Challan |
|---|---|
| ![Gantt Schedule](docs/screenshots/gantt_schedule.png) | ![Create Dispatch](docs/screenshots/create_dispatch.png) |

| Traceability Explorer | 3D Extruded Assembly View (Schematic) |
|---|---|
| ![Traceability Explorer](docs/screenshots/traceability_explorer.png) | ![Assembly 3D](docs/screenshots/assembly_3d.png) |

| Industrial Label Designer (QR/DM) | Operator Mode (Hindi / EN / MR) |
|---|---|
| ![Label Designer](docs/screenshots/label_designer.png) | ![Operator Mode](docs/screenshots/operator_mode_hi.png) |

---

## Problem Statement
Indian MSME sheet-metal and CNC laser-cutting factories routinely lose margin and auditability to:
- **Raw material wastage** and unrecorded sheet offcuts / remnants
- **Missing traceability** from finished product back to supplier heat number & mill certificate
- **Manual inventory ledgers** that drift from physical stock and hide quarantined/rejected items
- **Inefficient cutting & quoting** caused by rough guesses instead of actual perimeter, hole pierces, and nesting utilization
- **Production scheduling conflicts** across machines and operators
- **Uncontrolled dispatch** of parts missing final QC or linked to open NCRs/holds

---

## Implemented Modules & Features
- **Auth & RBAC:** Server-side Argon2id sessions, `HttpOnly` + CSRF cookies, 7 roles, multi-org isolation, invitations, and server-side `financial.read` redaction.
- **Inventory & Master Data:** Suppliers, customers, configurable material grades & densities, warehouses & hierarchical racks, goods receipt, reservations, issues, returns, quarantine (mixed outcomes), rejected stock separation, scrap tracking, and paise-exact `Decimal` financial allocation.
- **Quality & Certificates:** Authoritative inspection templates, pinned certificate revisions (`SHA-256`), NCR lifecycle.
- **Traceability & Identification:** Default auto-loaded Traceability Explorer, forward/backward graphs, Factory Network view, Recall Impact Analysis, QR & Data Matrix generation/scanning, and 6-preset Industrial Label Designer (`20×20` to `100×50` mm).
- **Engineering & Nesting:** DXF import/validation/immutable revisions (`ezdxf`), Component Library, Shapely 2.x true-shape heuristic nesting (multi-sheet, part-in-hole, R2010 DXF export), remnant recommendations, and cutting planner with authoritative `CuttingInput` rows.
- **Commercial & Production:** Authoritative heterogeneous nesting-to-costing (`POST /api/v1/commercial/estimate-from-nesting`), anti-double-counting machine rate profiles, quotation lifecycle & redacted PDFs, Sales Orders, Production Orders, interactive Day/Week/Month Gantt timeline with drag-reschedule & conflict revert, and EN/HI/MR Operator Mode.
- **Strict Dispatch & Fulfillment (`0015_dispatch_fulfillments`):** Required `sales_order_line_index`, structured `DispatchFulfillment` table, separate BOM revision & authoritative drawing revision enforcement, **Create Dispatch** UI with QR/serial scan, and printable A4 Delivery Challan PDF.
- **Assembly & 3D Visualization:** Multi-level BOMs, controlled revisions, component install/replace history, and Three.js extruded assembly viewer (`SCHEMATIC LAYOUT` labelled).
- **Onboarding & Feedback:** 10-step live Onboarding Wizard, transactional CSV master-data import (dry-run, column mapping, atomic rollback, duplicate skip), and pilot feedback tracking.

*(See [PROJECT_STATUS.md](./PROJECT_STATUS.md) for partial features and honest limitations.)*

---

## Technology Stack
- **Frontend:** React 18, TypeScript (strict), Vite 6, Tailwind CSS, React Router, TanStack Query, Three.js, React Flow (`@xyflow/react`), Vitest, ESLint
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic (`0015_dispatch_fulfillments`), Pydantic v2, Argon2id
- **Geometry & Documents:** `ezdxf 1.4.5`, Shapely 2.x, ReportLab, `segno`, `zxing-cpp`
- **Database:** PostgreSQL 16 (`postgres:16-alpine`)
- **Runtime:** Docker Compose v2, Nginx reverse proxy

---

## System Architecture

```mermaid
flowchart LR
  Browser["Browser / Tablet"] --> Nginx["Nginx Frontend (:8080)"]
  Nginx -->|/api/v1| FastAPI["FastAPI Backend (:8000)"]
  FastAPI --> PG["PostgreSQL 16 (:5432)"]
  FastAPI --> Vol["Document Volume (/app/data/documents)"]
  FastAPI --> Engine["ezdxf + Shapely + ReportLab"]
```

```mermaid
flowchart LR
  SUP["Supplier"] --> BAT["Material Batch / Heat"]
  BAT --> SHEET["Raw Sheet"]
  SHEET --> CUT["Cutting Operation"]
  CUT --> CMP["Generated Component"]
  CUT --> REM["Reusable Remnant"]
  CMP --> ASM["Assembly / Product Instance"]
  ASM --> DSP["Dispatch + Delivery Challan"]
```

```mermaid
sequenceDiagram
  participant U as User Browser
  participant A as FastAPI Auth
  participant DB as PostgreSQL
  U->>A: POST /api/v1/auth/login
  A->>DB: Verify Argon2id hash & create SHA-256 session
  A-->>U: Set HttpOnly session cookie + CSRF token
  U->>A: Mutating API request + X-CSRF-Token
  A->>DB: Validate active session, org & RBAC permission
```

---

## Directory Structure
```text
.
├── backend/                # FastAPI app, SQLAlchemy models, services, CLI, tests
│   ├── app/api/v1/         # REST routers (auth, master, inventory, engineering, commercial, ops)
│   ├── app/cli/            # bootstrap_admin, reset_password, sample seeders
│   ├── app/models/         # PostgreSQL domain models
│   ├── app/services/       # Business logic, costing, nesting, DXF, cutting, assembly, PDFs
│   ├── migrations/         # Alembic schema migrations (0001..0015)
│   └── tests/              # Pytest suite (with fail-closed DB guards)
├── frontend/               # React + TypeScript + Vite + Tailwind app
│   └── src/                # Pages, components (3D viewer, Gantt, SVG), API clients, tests
├── docs/                   # Operational handbook, architecture, guides & screenshots
├── scripts/                # DB runtime role SQL & legacy checksum verification
├── legacy/                 # Original preserved TRACEROOT HTML reference
├── .github/                # Issue/PR templates & CI workflow
└── compose.yaml            # Full Docker Compose stack
```

---

## Prerequisites
- **Git**, **Docker**, and **Docker Compose v2**
- **RAM:** 8 GB minimum (16 GB recommended)
- **Disk:** 5+ GB free
- **Platforms:**
  - **macOS Apple Silicon (ARM64):** **Tested & Verified**
  - **macOS Intel / Windows (Docker Desktop) / Ubuntu Linux:** Standard Docker Compose supported (*not directly tested on those hosts*)

---

## Quick Start (Docker Compose)
```bash
git clone https://github.com/P9049371134/TRACEROOT.git
cd TRACEROOT
cp .env.example .env
# Generate a strong password and put it in .env for POSTGRES_PASSWORD and DATABASE_URL:
openssl rand -hex 24

# Build and start PostgreSQL, migrations, FastAPI backend & Nginx frontend
docker compose up -d --build

# Verify API readiness (should return status: "ready")
curl -sf http://127.0.0.1:8080/api/v1/ready

# Create your first factory and administrator (interactive hidden password prompt)
docker exec -it traceroot-backend-1 python -m app.cli.bootstrap_admin
```
Open **http://127.0.0.1:8080** and sign in.

---

## Development Without Docker
See [DEVELOPMENT.md](./DEVELOPMENT.md) for local Python 3.12 + Node.js 22 + PostgreSQL 16 setup.

---

## Optional Sample Data & Demo Walkthrough
After bootstrapping your factory (replace `<ORG_CODE>` with your factory code):
```bash
docker exec traceroot-backend-1 python -m app.cli.seed_commercial_scenario --org-code <ORG_CODE> --dry-run
docker exec traceroot-backend-1 python -m app.cli.seed_commercial_scenario --org-code <ORG_CODE> --apply
docker exec traceroot-backend-1 python -m app.cli.seed_commercial_scenario --org-code <ORG_CODE> --verify
```
All generated records are tagged `is_demo = true` and stay strictly separated from operational data. See [docs/OPERATIONAL_HANDBOOK.md](./docs/OPERATIONAL_HANDBOOK.md) for the complete walkthrough.

---

## Running, Stopping & Backing Up
```bash
# Start existing containers
docker compose up -d

# Check status / logs
docker compose ps
docker compose logs -f backend

# Rebuild after code changes
docker compose up -d --build backend frontend

# SAFE shutdown (preserves all database & document volumes!)
docker compose stop
```
> **WARNING:** Never run `docker compose down -v` or `docker volume prune` on a live factory — it permanently deletes PostgreSQL data and uploaded documents.

For backup & restore steps, see [docs/RESTORE.md](./docs/RESTORE.md).

---

## Testing & Safety Guards
```bash
# Frontend
cd frontend && npx tsc --noEmit && npm run lint && npx vitest run && npm run build

# Backend (ONLY against a disposable test database!)
cd backend && TEST_DATABASE_URL="postgresql+psycopg://USER:PASS@127.0.0.1:5432/traceroot_test" .venv/bin/pytest -q
```
`backend/tests/conftest.py` and `backend/migrations/env.py` **fail closed** if accidentally pointed at a live `traceroot` database.

---

## Troubleshooting
See [docs/TROUBLESHOOTING.md](./docs/TROUBLESHOOTING.md) for Docker, port conflicts (`8080`/`5432`), Alembic env loading, DXF errors, disk space, and dispatch validation codes.

---

## Contributing
See [CONTRIBUTING.md](./CONTRIBUTING.md) for fork/branch/PR workflow and required checks.

---

## Project Status & Known Limitations
See [PROJECT_STATUS.md](./PROJECT_STATUS.md) and [ROADMAP.md](./ROADMAP.md).
- Baseline: `2.0.0-alpha.1` (`0015_dispatch_fulfillments`), **147/147** backend tests and **55/55** frontend tests passing.
- Not claiming production certification or zero bugs.
