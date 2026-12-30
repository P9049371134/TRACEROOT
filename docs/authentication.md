# Authentication & Session Architecture — TRACEROOT 2.0

## Overview

TRACEROOT 2.0 uses **database-backed opaque server-side sessions** stored in PostgreSQL — no JWTs, no parallel token mechanisms, and zero session secrets in `localStorage` or `sessionStorage`.

## Security Controls

| Control | Implementation |
|---|---|
| Password Hashing | Argon2id (`time_cost=3`, `memory_cost=64 MiB`, `parallelism=2`) via `argon2-cffi` |
| Session Tokens | 32-byte CSPRNG opaque token in `HttpOnly` cookie (`traceroot_session`); only **SHA-256 hash** stored in `user_sessions.token_hash` |
| CSRF Protection | Per-session CSRF token in readable cookie (`traceroot_csrf`) + mandatory `X-CSRF-Token` header on all authenticated `POST`/`PUT`/`PATCH`/`DELETE` requests, verified against `user_sessions.csrf_token_hash` in constant time |
| Cookie Security | `SameSite=Lax`; `SESSION_COOKIE_SECURE=true` **enforced in production** (app fails fast otherwise); `false` permitted only for explicit localhost HTTP dev |
| Timeouts | Configurable sliding idle timeout (`60 min` default) capped by absolute expiration (`12 hr` default) |
| Rotation | Session + CSRF tokens rotate on organization switch and password change |
| Revocation | Immediate server-side revocation on logout, logout-all, session revoke, password change, account deactivation, membership deactivation, and role removal |
| Rate Limiting | Persistent PostgreSQL `login_attempts` table using hashed scope keys (`email`, `email_ip`, and higher-threshold `ip` to avoid locking out shared factory LANs) — survives restarts and multi-worker deployments |
| User Enumeration Defense | Constant-time dummy Argon2id verification for unknown emails + generic `"Invalid email or password."` response |
| Production Registration | **Disabled.** First org/admin uses interactive CLI (`bootstrap_admin`); employees use offline one-time activation invitations |

## Session Lifecycle

1. `POST /api/v1/auth/login` verifies credentials, clears failure counters, creates `user_sessions` row (auto-selecting org only when user has exactly 1 active membership), and sets `HttpOnly` session + CSRF cookies.
2. Authenticated requests resolve `token_hash` → validate active/unexpired session → validate CSRF on mutations → verify active user & active org membership → compute effective permissions server-side.
3. Multi-org users call `POST /api/v1/auth/switch-organization`; tokens rotate and frontend clears all non-system TanStack Query caches.
4. `POST /api/v1/auth/change-password` revokes **all other** sessions and rotates the current session.

## Password Recovery (Offline-Friendly)

No paid email providers are used. Account recovery is administrator-assisted / CLI-based (to be scripted via dedicated CLI recovery command on the factory server with audit logging).
