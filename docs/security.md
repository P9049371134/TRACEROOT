# Security Architecture & Production Requirements — TRACEROOT 2.0

## Defense-in-Depth Layers (Phase 1C)

1. **Tenant Isolation:** Composite org-scoped PostgreSQL FKs physically reject cross-organization links (`materials`, `genealogy`, `cutting`, `role_assignments`, `inspections`, `documents`, `products`, `qr_identifiers`).
2. **Append-Only Historical Immutability:** PostgreSQL trigger `prevent_append_only_mutation()` blocks `UPDATE` and `DELETE` on `stock_ledger`, `inspections`, `product_assignment_history`, `qr_scan_events`, and `audit_logs` (verified by integration test `test_24`).
3. **Anonymous Security Events:** `audit_logs.org_id` and `actor_user_id` are nullable so failed logins and rate-limit events log accurately without fake foreign keys.
4. **Log & Audit Redaction:** `record_audit_event()` automatically redacts keys matching `password`, `secret`, `token`, `hash`, `cookie`, `authorization`, `credential`, and `activation`.
5. **Production Fail-Fast:** `validate_production_security()` refuses startup when `ENVIRONMENT=production` if `SESSION_COOKIE_SECURE=false` or `CORS_ORIGINS` contains `*`.
6. **Nginx Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`.

## Dependency Security Status

- **Production npm dependencies:** **0 vulnerabilities** (`react-router-dom` upgraded cleanly to `7.18.8`, resolving all 4 React Router advisories without `--force`).
- **Dev-only npm dependencies:** 8 advisories remain in `vitest@2.x` / `jsdom@25.x` (require SemVer-major upgrades; excluded from production bundle).

## Production Deployment Checklist

- Terminate TLS/HTTPS via Caddy or reverse proxy before setting `ENVIRONMENT=production` and `SESSION_COOKIE_SECURE=true`.
- Restrict `CORS_ORIGINS` to exact production HTTPS origin(s).
- Rotate PostgreSQL passwords out of `.env.example` placeholders.
- Schedule encrypted daily `pg_dump` backups + restore drills.
- Use a dedicated least-privilege PostgreSQL runtime user (without `DROP TRIGGER` / `SUPERUSER` privileges) so append-only triggers cannot be bypassed by application code.

## Remaining Limitations (Post-Phase 1C)

- No dedicated password-reset CLI yet for locked-out employees (scheduled with admin tooling).
- No invitation list/revoke UI endpoint yet (creation & acceptance implemented; pending invitations expire automatically after `INVITATION_TTL_HOURS`).
- TLS termination for local factory LAN mobile camera scanning comes with Caddy integration in deployment hardening.
- Manufacturing domain endpoints enforcing these RBAC permissions begin in Phase 1D.
