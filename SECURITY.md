# Security Policy

## Reporting a Vulnerability
If you discover a security vulnerability in TRACEROOT 2.0, **do not** open a public GitHub issue with exploit details.

Please contact the repository owner privately through GitHub with:
- Affected component/endpoint
- Steps to reproduce (using disposable local data only)
- Potential impact and suggested remediation

## Security Architecture Highlights
- **Password Hashing:** Argon2id
- **Sessions:** Server-side opaque tokens (SHA-256 hashed in PostgreSQL), transmitted via `HttpOnly` + `SameSite` cookies
- **CSRF Protection:** Double-submit `X-CSRF-Token` header required on all mutating requests
- **Tenant Isolation:** Composite `(org_id, id)` foreign keys across organization-scoped tables
- **Financial Redaction:** Server-side enforcement of `financial.read` permission on costing, quotations, and reports
- **Database Isolation:** Fail-closed guards in `backend/migrations/env.py` and `backend/tests/conftest.py` block accidental test execution against live `traceroot` databases
- **Environment Hygiene:** Never commit `.env`, API keys, certificates, or unencrypted database dumps
