# QR Code Identification

TRACEROOT 2.0 generates standards-compatible QR codes locally via **Segno** (BSD-3-Clause, `micro=False`) and verifies generated outputs using **zxing-cpp** (Apache-2.0). Zero external QR APIs are called.

## Payload Modes

- **INTERNAL (default, recommended for shop floor):** Compact opaque identifier (e.g. `IDN-000001`). Works completely offline without depending on any public domain.
- **PUBLIC_URL:** Formatted as `<PUBLIC_VERIFY_BASE_URL>/verify/<opaque-token>`. Generates environment warnings when `PUBLIC_VERIFY_BASE_URL` uses HTTP, `localhost`, `127.0.0.1`, `.local`, or tunnel hostnames. Never permanently engrave development URLs.
- **LEGACY:** Supports existing `TRACEROOT://MATERIAL/<CODE>` payloads scoped strictly inside the authenticated organization.

## Export Specifications

- Pure-vector **SVG** (`mm` dimensions, integer `viewBox`, quiet zone `>= 4` modules, crisp monochrome module `<path>`, zero scripts or external references).
- High-contrast **PNG** (150–1200 DPI, default 300 DPI).
- Printable **PDF** labels (single & multi-label A4/thermal grids).
- Never embeds passwords, session tokens, employee PII, supplier pricing, or internal database UUIDs.
