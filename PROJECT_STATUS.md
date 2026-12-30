# Project Status — TRACEROOT 2.0

**Stage:** `2.0.0-alpha.1` (Development Paused / Frozen for Collaboration)  
**Database Head:** `0015_dispatch_fulfillments`  
**Verified Baseline:**
- Backend `pytest`: **147 passed, 0 failed** (against isolated PostgreSQL 16 `traceroot_test`)
- Frontend `vitest`: **15/15 files, 55/55 tests passed**
- Frontend `tsc --noEmit`, `eslint .`, `npm run build`: **PASS**
- Isolated Brave Playwright E2E verified across Dashboard, Drawings, Nesting Studio, Authoritative Costing, Quotations, Interactive Gantt, Create Dispatch UI + Challan PDF, 3D Extruded Viewer, Onboarding Wizard, Hindi Operator Mode, Traceability Explorer, and Label Designer.

> **Important:** TRACEROOT 2.0 is an active alpha/pilot-candidate platform — it is **not** claiming formal production certification or zero bugs. Please complete real shop-floor pilot validation before relying on it as the sole system of record.

## Known Limitations
- **3D Viewer:** Extrudes actual profiles, holes, and thicknesses, and is clearly labelled `SCHEMATIC LAYOUT` (no persisted 3D CAD mating transforms).
- **Onboarding Import:** Supports transactional CSV UTF-8 import with column mapping, dry-run preview, atomic rollback, and duplicate skipping; Excel users save as CSV UTF-8.
- **Nesting Engine:** Heuristic true-shape packing (fast, bounded CPU) — not mathematically globally optimal.
- **Platform Testing:** Verified on macOS Apple Silicon (ARM64) with Docker Desktop; Intel macOS, Windows Docker Desktop, and Ubuntu Linux instructions are provided as standard Docker Compose setups and are **untested**.
