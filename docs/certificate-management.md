# Certificate & Document Management

TRACEROOT 2.0 tracks Material Test Certificates (MTCs), supplier/manufacturer certificates, chemical/mechanical reports, dimensional inspection reports, purchase invoices, delivery challans, and drawings.

## Supported Verification States
`UPLOADED`, `PENDING_VERIFICATION`, `VERIFIED`, `REJECTED`, `EXPIRED`, `SUPERSEDED`, `REVOKED`.

## Inherited Batch Discovery
Documents linked to a `material_batch` appear automatically on all member `material_item` records via `GET /api/v1/inventory/items/{item_id}/documents` labeled `source: "INHERITED_BATCH"` without duplicating the stored file. Directly linked documents are labeled `source: "DIRECT"`.

## Metadata Discrepancy Checks
On read and upload, the backend compares explicitly entered certificate metadata with linked batches/items and highlights:
- `HEAT_NUMBER_MISMATCH`
- `MATERIAL_GRADE_MISMATCH`
- `MISSING_CERTIFICATE_NUMBER`
- `MISSING_ISSUER`
- `EXPIRED_DOCUMENT`

## Revisions & Confidentiality
- Uploading a new revision via `POST /api/v1/documents/{id}/supersede` creates a new `Document` row with `revision + 1`, copies links, and marks the prior row `SUPERSEDED` while keeping the original file intact.
- `PURCHASE_INVOICE` documents are automatically flagged `is_confidential_financial = true` and gated by `financial.read` across list, detail, checksum, inherited-batch discovery, and download endpoints.

## Explicit Integrity Limitations
- A matching **SHA-256 checksum** verifies **file integrity only** (the bytes match what was uploaded). It does **NOT** verify the authenticity of the issuing manufacturer.
- **OCR / automated PDF extraction** is deferred to a future phase.
