# Label Printing & Template Design

Use **Identification → Label Designer** (`/identify/labels`) to create organization-scoped templates stored in `label_templates`.

## Selectable Presets (mm)

- `20 × 20 mm` (small component)
- `25 × 25 mm` (compact part)
- `30 × 30 mm` (standard part)
- `50 × 30 mm` (rack / warehouse bin)
- `75 × 50 mm` (material sheet)
- `100 × 50 mm` (batch / dispatch)

These dimensions are selectable starting points — NOT universal readability guarantees. Always test sample prints on your target thermal/laser printer at 100% scale ("Actual Size", no "Fit to Page") and scan from working distance.

## Bulk Printing

- Export **A4/grid PDF** or **ZIP of SVG / 300-DPI PNG** via `/identify/bulk`.
- Existing `ACTIVE` identifiers are reused automatically; serialized material identities are never duplicated in the registry or ZIP filenames.
- Requesting `copy_count > 1` emits an `X-Duplicate-Warning` header and UI warning to prevent accidental duplicate physical tagging.
