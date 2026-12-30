# Secure Local Document Storage

Binary documents are stored outside PostgreSQL in an org-scoped persistent directory (`DOCUMENT_STORAGE_PATH=/app/data/documents` backed by the named Docker volume `traceroot_docs`).

## Controls Implemented
- **Org isolation:** Files are written to `<root>/<org_id>/<uuid>.<ext>`. Database lookups enforce `org_id` scope before reading any path.
- **Path traversal protection:** Original filenames are sanitized with `os.path.basename`, and resolved disk paths must strictly reside inside `<root>`.
- **Strict allowlist (extension + magic bytes):** Only PDF (`%PDF-`), PNG (`\x89PNG\r\n\x1a\n`), and JPEG (`\xff\xd8\xff`) are accepted. SVG, HTML, scripts, and executables are rejected.
- **Size limit:** Enforced via `DOCUMENT_MAX_SIZE_BYTES` (default `15 MB`).
- **Atomic writes & rollback cleanup:** Files write to a `.tmp` sibling and atomically replace via `os.replace()`. If the DB commit fails, the orphan file is deleted immediately.
- **Authenticated delivery:** All downloads go through `GET /api/v1/documents/{id}/download` with `X-Content-Type-Options: nosniff` and `Cache-Control: private, no-store`.

## Known Limitation
- **Antivirus / malware scanning is NOT implemented** in Phase 1E.1. Treat uploaded files strictly as untrusted attachments and deploy host/perimeter scanning if required by factory policy.
