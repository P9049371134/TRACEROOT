# Controlled Public Verification

Public verification allows customers to verify an explicitly published identifier at `/verify/<opaque-token>` (`GET /api/v1/public/verify/{token}`).

## Default Security Posture

- **Disabled by default:** `PUBLIC_VERIFY_ENABLED=false` returns HTTP `404`.
- **Explicit publication required:** Only identifiers explicitly approved via `POST /api/v1/identifiers/{id}/publish` (`identifiers.publish` permission) respond with data.
- **Uniform `UNAVAILABLE` response:** Unknown tokens and unpublished tokens return identical JSON payloads to prevent enumeration.
- **Rate-limited per IP:** Configured by `PUBLIC_VERIFY_RATE_LIMIT_PER_MIN` (default `60`).

## Strictly Allowlisted Response Fields

When enabled and published, only non-sensitive fields are returned:
- `status` (`VERIFIED`, `REVOKED`, `REPLACED`, `UNAVAILABLE`)
- `manufacturer_display_name`, `component_code`, `material_grade`, `manufacturing_date`, `quality_status`, `certificate_summary`, `public_notes`, `last_updated`
- Mandatory authenticity disclaimer noting that digital verification confirms the registered identifier only.

Never exposed: database UUIDs, supplier names, heat numbers, invoices, purchase prices, stock balances, employee identities, or session metadata.
