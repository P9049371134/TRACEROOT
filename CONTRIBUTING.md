# Contributing to TRACEROOT 2.0

Thank you for contributing to TRACEROOT 2.0! This project is an industrial material traceability and manufacturing management platform for MSMEs. **All rights reserved** unless a separate license is explicitly approved by the repository owner.

## Workflow
1. **Fork** the repository (or create a branch if you have collaborator access).
2. Create a feature or fix branch from `main`:
   ```bash
   git checkout -b feat/your-feature-name
   ```
3. Make focused, minimal commits following Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`).
4. Run all required checks before opening a Pull Request:
   - **Frontend:**
     ```bash
     cd frontend && npx tsc --noEmit && npm run lint && npx vitest run && npm run build
     ```
   - **Backend (against a disposable PostgreSQL test DB):**
     ```bash
     cd backend && TEST_DATABASE_URL="postgresql+psycopg://USER:PASS@127.0.0.1:5432/traceroot_test" pytest -q
     ```
5. Open a **Pull Request** targeting `main` and complete the PR checklist.

## Strict Safety & Integrity Rules
- Never commit `.env`, passwords, tokens, database dumps, or real factory/customer documents.
- Never point `TEST_DATABASE_URL` or `alembic` tests at a live `traceroot` database (pytest and `env.py` fail closed if misconfigured).
- Preserve exact `Decimal` arithmetic for financial and inventory calculations (no binary floating point for money).
- Keep `is_demo` sample data strictly isolated from operational records.
- Do not silently overwrite historical inspection, certificate, genealogy, or dispatch records.
