# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Docker daemon unreachable | Docker Desktop stopped | Start Docker Desktop and wait for engine ready. |
| Port `8080` or `5432` already in use | Another service or Compose project bound | Set `FRONTEND_PORT=8081` or `POSTGRES_PORT=5433` in `.env`. |
| `alembic` auth error | `.env` not loaded in shell | Run `set -a && source .env && set +a` before CLI commands. |
| `SAFETY ABORT: TEST_DATABASE_URL` | Test URL pointed at `traceroot` | Point `TEST_DATABASE_URL` to disposable `traceroot_test`. |
| `409 ORDER_REFERENCE_MISMATCH` | Product belongs to another order | Dispatch against matching Sales Order code. |
| `409 LINE_DRAWING_REVISION_MISSING` | Missing cutting/job-card drawing rev evidence | Verify job card / cutting op links to required DXF revision. |
| `409 MIXED_DEMO_OPERATIONAL` | Mixing `is_demo=true` & operational records | Keep sample and live workflows separate. |
| DXF import rejects entities | Unsupported CAD entity or open contour | Check validation report & repair in CAD or new revision. |
| Low disk space | Unused Docker build cache | Run `docker builder prune` (never `volume prune`). |
