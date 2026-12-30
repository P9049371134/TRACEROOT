-- TRACEROOT 2.0 — Least-Privilege PostgreSQL Runtime Role Setup
-- Run as the database owner / superuser AFTER running Alembic migrations.
-- Replace <STRONG_RUNTIME_PASSWORD> with a generated secret before executing.
--
-- Separation of duties:
--   • Migration owner role (MIGRATION_DATABASE_URL): runs `alembic upgrade head`
--   • Application runtime role (DATABASE_URL): DML only — NO DDL, NO DROP TRIGGER, NO SUPERUSER.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'traceroot_app') THEN
        CREATE ROLE traceroot_app LOGIN PASSWORD '<STRONG_RUNTIME_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$$;

GRANT CONNECT ON DATABASE traceroot TO traceroot_app;
GRANT USAGE ON SCHEMA public TO traceroot_app;

-- Read/write on standard mutable tables
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO traceroot_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO traceroot_app;

-- Ensure future migrated tables also grant DML to runtime role
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO traceroot_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO traceroot_app;

-- Enforce least privilege on append-only audit/ledger tables at GRANT level too
-- (in addition to prevent_append_only_mutation() triggers)
REVOKE UPDATE, DELETE, TRUNCATE ON TABLE
    stock_ledger,
    inspections,
    product_assignment_history,
    qr_scan_events,
    audit_logs
FROM traceroot_app;

-- Runtime role can read alembic_version for /api/v1/ready but never alter it
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLE alembic_version FROM traceroot_app;
