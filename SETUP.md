# Setup Guide (Docker Compose)

1. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
2. Edit `.env` and set a strong random `POSTGRES_PASSWORD` (for example generated via `openssl rand -hex 24`). Update `DATABASE_URL` to match.
3. Build and start all services (PostgreSQL 16, Alembic migration job, FastAPI backend, Nginx + React frontend):
   ```bash
   docker compose up -d --build
   ```
4. Verify readiness:
   ```bash
   curl -sf http://127.0.0.1:8080/api/v1/ready
   ```
5. Bootstrap your first factory and administrator (interactive prompts with hidden password entry — never hardcoded!):
   ```bash
   docker exec -it traceroot-backend-1 python -m app.cli.bootstrap_admin
   ```
6. Open **http://127.0.0.1:8080** and sign in.

## Optional Fictional Sample Data (`is_demo=true`)
Replace `<ORG_CODE>` with the factory code you created in step 5:
```bash
# Dry run first (read-only)
docker exec traceroot-backend-1 python -m app.cli.seed_commercial_scenario --org-code <ORG_CODE> --dry-run
# Apply (all records tagged is_demo=true)
docker exec traceroot-backend-1 python -m app.cli.seed_commercial_scenario --org-code <ORG_CODE> --apply
# Verify relational connectivity, reverse traceability & stock conservation
docker exec traceroot-backend-1 python -m app.cli.seed_commercial_scenario --org-code <ORG_CODE> --verify
```
