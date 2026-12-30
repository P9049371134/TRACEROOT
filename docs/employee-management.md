# Employee Management & Offline Onboarding — TRACEROOT 2.0

## First Factory Administrator Bootstrap

No default administrator or password is created automatically. Run the interactive CLI inside the backend container (or native venv) so password entry is hidden and never enters shell history:

```bash
docker compose exec backend python -m app.cli.bootstrap_admin
```

The command creates the first `Organization`, ensures all 7 system roles exist, creates the `User` with Argon2id password hash, assigns `FACTORY_ADMIN`, and logs `BOOTSTRAP_FACTORY_ADMIN` inside one atomic transaction. Duplicate organization codes and duplicate emails are rejected.

## Employee Onboarding Flow (Offline-Compatible)

1. A user with `employees.create` submits `POST /api/v1/employees/invitations` (or uses **Employees → Onboard employee**).
2. The backend creates an `employee_invitations` row storing **only the SHA-256 hash** of a CSPRNG one-time token (default expiry: `72h`) and returns the raw token **once** for secure offline handoff (printed slip, in-person, or internal messenger).
3. The employee opens `/accept-invitation`:
   - **New email:** sets their own Argon2id password; global account + active org membership + initial roles are created atomically.
   - **Existing global account (works at another factory):** **must enter their existing password** to approve joining the inviting factory. The inviting admin can **never** overwrite, reset, or take over another factory's user account.

## Membership Lifecycle & Last-Admin Protection

- Deactivating a membership revokes active sessions scoped to **that factory only** — other factory memberships remain unaffected.
- Removing the `FACTORY_ADMIN` role or deactivating a `FACTORY_ADMIN` membership acquires a `SELECT ... FOR UPDATE` lock on the `organizations` row so concurrent requests cannot remove the last active Factory Administrator.
- Removing any role revokes active sessions in that organization so reduced permissions take effect immediately.
