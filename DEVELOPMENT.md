# Development Guide

## Local Development Without Docker (Advanced)
Prerequisites: Python 3.12+, Node.js 22+, PostgreSQL 16+.

### 1. Database
Create two local PostgreSQL databases: `traceroot` (dev) and `traceroot_test` (isolated tests).

### 2. Backend
```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip && pip install ".[dev]"
export DATABASE_URL="postgresql+psycopg://USER:PASS@127.0.0.1:5432/traceroot"
alembic upgrade head
uvicorn --factory app.main:create_app --reload --host 127.0.0.1 --port 8000
```

### 3. Frontend
```bash
cd frontend
npm ci
VITE_DEV_PROXY_TARGET="http://127.0.0.1:8000" npm run dev
```
Open `http://127.0.0.1:5173`.

## Running Checks
```bash
# Frontend
cd frontend && npx tsc --noEmit && npm run lint && npx vitest run && npm run build

# Backend (ONLY against disposable traceroot_test!)
cd backend && TEST_DATABASE_URL="postgresql+psycopg://USER:PASS@127.0.0.1:5432/traceroot_test" .venv/bin/pytest -q
```
