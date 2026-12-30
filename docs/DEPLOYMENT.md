# Deployment Guide

- **Local Factory LAN / Single Host:** Use `compose.yaml` with strong random `.env` credentials.
- **HTTPS Production Requirements:**
  - Set `ENVIRONMENT=production`, `DOCS_ENABLED=false`, `SESSION_COOKIE_SECURE=true`.
  - Terminate TLS in front of Nginx (Caddy/Traefik/Nginx reverse proxy).
  - Run PostgreSQL runtime connections with a least-privilege role (`scripts/setup_db_runtime_role.sql`).
  - Back up both PostgreSQL (`pg_dump -Fc`) and the `traceroot_docs` volume off-host on a schedule.
- **Safe Shutdown (preserves all data):** `docker compose stop`
- **NEVER run** `docker compose down -v` on a production or active factory host.
