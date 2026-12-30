# Development Guide

## Target Environment
Verified on macOS Apple Silicon (ARM64, MacBook Air M3, 16 GB RAM):
- Python 3.12
- Node.js 20+ (tested on Node v26.12.0 / npm 11.20.0)
- Docker Desktop / Docker Compose v2

## Environment Variables
Copy `.env.example` to `.env`. Never commit `.env` or real passwords.

| Variable | Purpose | Default |
|---|---|---|
| `APP_NAME` | Service display name | `TRACEROOT 2.0` |
| `ENVIRONMENT` | `development` / `staging` / `production` / `test` | `development` |
| `DATABASE_URL` | Required PostgreSQL connection string | `postgresql+psycopg://...` |
| `POSTGRES_DB` / `USER` / `PASSWORD` | Docker Compose DB settings | `traceroot` / `traceroot` / local placeholder |
| `CORS_ORIGINS` | Comma-separated allowed origins | `localhost:5173,127.0.0.1:5173,...` |
| `DOCS_ENABLED` | Toggle `/docs`, `/redoc`, `/openapi.json` | `true` |
| `VITE_API_BASE_URL` | Frontend API prefix | `/api/v1` |
| `TEST_DATABASE_URL` | Optional isolated PostgreSQL DB for integration tests | unset |

## Option 1: Docker Compose

Ensure Docker Desktop is running, then:

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
```

Services bind strictly to `127.0.0.1`:
- Frontend UI: `http://127.0.0.1:8080`
- Backend API: `http://127.0.0.1:8000/api/v1/health`
- Readiness probe: `http://127.0.0.1:8000/api/v1/ready`
- Version endpoint: `http://127.0.0.1:8000/api/v1/version`
- OpenAPI Docs: `http://127.0.0.1:8000/docs`
- PostgreSQL: `127.0.0.1:5432` (never publicly exposed)

Shutdown without deleting data:
```bash
docker compose down
```

## Option 2: Native Development

### Backend
```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

export DATABASE_URL="postgresql+psycopg://traceroot:change_me_local_dev_only@127.0.0.1:5432/traceroot"
alembic upgrade head
uvicorn --factory app.main:create_app --reload --host 127.0.0.1 --port 8000
```

### Frontend
```bash
cd frontend
npm ci
npm run dev
```
The Vite dev server runs on `http://127.0.0.1:5173` and proxies `/api` to `http://127.0.0.1:8000`.

## Database Migrations

```bash
cd backend
.venv/bin/alembic current
.venv/bin/alembic upgrade head
.venv/bin/alembic downgrade -1
```

## Testing & Quality Checks

### Backend
```bash
cd backend
.venv/bin/pytest -v
.venv/bin/ruff check .
.venv/bin/mypy app tests
```
To run live PostgreSQL integration tests against an isolated test database:
```bash
export TEST_DATABASE_URL="postgresql+psycopg://traceroot:pass@127.0.0.1:5432/traceroot_test"
.venv/bin/pytest -v -m integration
```

### Frontend
```bash
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

### Legacy Checksum Verification
```bash
./scripts/verify_legacy_checksum.sh
```

## First Factory Administrator Setup

No default administrator or password is created automatically. After starting the stack:

```bash
docker compose exec backend python -m app.cli.bootstrap_admin
```

Enter the factory details and admin password interactively (password input is hidden).

## Troubleshooting

- **`/api/v1/ready` returns HTTP 503 with `PostgreSQL database is unreachable`:** Ensure PostgreSQL or Docker Desktop is running and `DATABASE_URL` matches the running port and credentials.
- **`/api/v1/ready` returns HTTP 503 with `migrations_not_initialized` or `pending`:** Run `alembic upgrade head` (or `docker compose up migrate`).
- **Docker daemon socket error:** Open Docker Desktop before running `docker compose` commands.
- **CORS errors in native dev:** Ensure frontend origin (e.g. `http://127.0.0.1:5173`) is listed in `CORS_ORIGINS`.
