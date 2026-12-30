## Summary
Describe the change clearly.

## Related Issue
Closes #

## Verification Checklist
- [ ] Frontend typecheck (`cd frontend && npx tsc --noEmit`) passes
- [ ] Frontend lint (`cd frontend && npm run lint`) passes
- [ ] Frontend tests (`cd frontend && npx vitest run`) pass
- [ ] Frontend build (`cd frontend && npm run build`) passes
- [ ] Backend tests (`cd backend && pytest`) pass against a disposable PostgreSQL DB
- [ ] No `.env`, credentials, real customer data, or database dumps committed
- [ ] Database migrations (if any) tested for upgrade/downgrade on a disposable DB
