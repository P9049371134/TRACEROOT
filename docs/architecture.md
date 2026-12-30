# Architecture Overview

```mermaid
flowchart LR
  User["Browser / Shop-Floor Tablet"] --> Nginx["Nginx Frontend (React 18 + TS + Vite)"]
  Nginx -->|/api/v1| API["FastAPI Backend (Python 3.12)"]
  API --> DB["PostgreSQL 16 (SQLAlchemy 2.x + Alembic)"]
  API --> Docs["Document Volume (DXF, MTC PDFs)"]
  API --> Geo["Geometry Engine (ezdxf + Shapely 2.x)"]
  API --> PDF["PDF / Barcode Engine (ReportLab, segno, zxing-cpp)"]
```

- **Modular Monolith:** Clean separation across `backend/app/api/v1/`, `services/`, `models/`, `schemas/`, and `cli/`.
- **Tenant Isolation:** Composite `(org_id, id)` foreign keys across organization-scoped tables.
- **Immutable History:** Append-only inspections, pinned certificate revisions, and exact `Decimal` financial allocations.
