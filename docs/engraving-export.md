# Engraving Artwork Export

Pure-vector engraving exports are available via `GET /api/v1/identifiers/{id}/svg?engraving=true` (requires `engraving.export` permission).

## Key Features

- Explicit physical dimensions in millimetres (`width="25.000mm"`, etc.) and clean `viewBox`.
- Single solid vector `<path>` using `shape-rendering="crispEdges"` — no rasterized images, gradients, decorative logos, scripts, or external references.
- Supports `symbol_only=true` (compact laser marking) and `inverse=true` (emits contrast verification warning).
- Every export logs an append-only `identifier_export_events` record containing the **SHA-256 checksum**, label revision, and artwork verification status:
  - `GENERATED` — Artwork emitted.
  - `DIGITALLY_DECODED` — Verified by independent local `zxing-cpp` round-trip decode.
  - `PHYSICALLY_MARKED` / `PHYSICALLY_VERIFIED` — Reserved for future operator confirmation after physical laser/dot-peen marking and shop-floor scanner verification.
