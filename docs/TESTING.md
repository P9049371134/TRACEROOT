# Testing Guide

## Safety Safeguards
`backend/tests/conftest.py` fails closed if `TEST_DATABASE_URL` points to `traceroot`, `postgres`, or an empty DB name. `backend/tests/test_migrations.py` verifies `SELECT current_database() == 'traceroot_mig_check'` before any destructive operation.

## Running Backend Tests
```bash
createdb -h 127.0.0.1 -U "$POSTGRES_USER" traceroot_test
cd backend
TEST_DATABASE_URL="postgresql+psycopg://$POSTGRES_USER:$POSTGRES_PASSWORD@127.0.0.1:5432/traceroot_test" .venv/bin/pytest -q
```

## Running Frontend Checks
```bash
cd frontend
npx tsc --noEmit && npm run lint && npx vitest run && npm run build
```
