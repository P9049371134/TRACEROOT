# Backup & Restore Procedure

## Creating a Database + Documents Backup
```bash
set -a && source .env && set +a
docker exec traceroot-db-1 pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc > backup.dump
docker run --rm -v traceroot_docs:/data:ro -v "$(pwd):/out" alpine tar -czf /out/docs.tar.gz -C /data .
```

## Decrypting the Private GitHub Encrypted Recovery Archive
```bash
gpg --decrypt traceroot_recovery_2026-12-30.tar.gz.gpg > traceroot_recovery.tar.gz
tar -xzf traceroot_recovery.tar.gz
```

## Restoring into a Disposable Verification Database
```bash
docker exec traceroot-db-1 createdb -U "$POSTGRES_USER" traceroot_restore_check
docker exec -i traceroot-db-1 pg_restore -U "$POSTGRES_USER" -d traceroot_restore_check --no-owner < backup.dump
docker exec traceroot-db-1 psql -U "$POSTGRES_USER" -d traceroot_restore_check -c "SELECT version_num FROM alembic_version;"
docker exec traceroot-db-1 dropdb -U "$POSTGRES_USER" traceroot_restore_check
```

Always verify row counts and stock conservation before replacing any database.
