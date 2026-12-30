# Legacy Feature Parity Checklist

Reference baseline: `legacy/TRACEROOT_FINAL (1).html` (SHA-256: `d618dbf6805292a97e7b548841a42025037e7670ab14c0cd6021eaae8712a29b`).

All legacy manufacturing features remain **Pending Migration** until actually implemented and verified with automated tests in TRACEROOT 2.0.

| # | Legacy Feature (Prototype) | Legacy Reference Lines | Target Phase | Migration Status |
|---|---|---|---|---|
| 1 | Material registration & editing (root + inherited child metadata) | 204–265, 498–543 | 1B / 1D / 1F | Schema Ready (1B); Services/UI Pending |
| 2 | 6-bucket stock model (`available`, `reserved`, `issued`, `installed`, `removed`, `scrapped`) + `consumed_by_cutting` | 138–140, 193–196, 313–330 | 1B / 1D | Schema Ready (1B); Services Pending |
| 3 | Cutting operation & child-piece creation ledger | 267–310, 642–680 | 1B / 1E / 1F | Schema Ready (1B); Services/UI Pending |
| 4 | Parent–child genealogy tree, ancestor/descendant traversal & cycle guard | 179–184, 625–640 | 1B / 1E / 1F | Edge Table + Self-Ref Guard (1B); Recursive Cycle Guard/UI Pending |
| 5 | MTC certificate metadata, verification status & file storage (upgrade >400 KB limit) | 142, 346–356, 695–713 | 1B / 1E / 1F | Metadata Schema Ready (1B); File Storage/UI Pending |
| 6 | Append-only quality inspections & status mapping (enforce hold/fail blocks) | 333–345, 703–709 | 1B / 1E / 1F | Schema Ready (1B); Gate Enforcement/UI Pending |
| 7 | Products & component assignment lifecycle (`Assigned → Issued → Installed → Removed/Scrapped/Cancelled`) | 358–404, 715–740 | 1B / 1E / 1F | Schema + Single-Install Index Ready (1B); Services/UI Pending |
| 8 | Soft archive / restore (preserving genealogy & audit history) | 405–410, 543 | 1B / 1D / 1F | Schema Ready (1B); Services/UI Pending |
| 9 | Data integrity checker (`checkIntegrity`) | 412–424, 796 | 1E / 1G | Pending |
| 10 | Append-only event history (`pushHist`) | 190–192 | 1B / 1D | Schema Ready (`audit_logs`, `stock_ledger`); Services Pending |
| 11 | QR generation (SVG/PNG, level Q, `TRACEROOT://MATERIAL/<ID>`) — remove CDN dependency | 9–10, 201, 426–440, 595–599 | 1B / 1F | Metadata Schema Ready (`qr_identifiers`); Generator/UI Pending |
| 12 | QR scanning (camera `BarcodeDetector`/local `jsQR`, image upload, manual lookup) | 202, 586–623 | 1F | Scan Log Schema Ready (1B); Scanner/UI Pending |
| 13 | Dashboard live aggregations & attention queue | 463–496 | 1F | Pending |
| 14 | Material Registry search, filters & detail view | 498–566 | 1F | Pending |
| 15 | Inventory & Stock multi-filter table (include `removed` column fix) | 682–693 | 1F | Pending |
| 16 | Two-way traceability search (Material → Products, Product → Materials, Heat → Products) | 742–759 | 1E / 1F | Pending |
| 17 | 9 standard reports & CSV export (fix CSV formula injection) | 169, 761–776 | 1F | Pending |
| 18 | Deterministic rule-based Analyzer (`RuleEngine`: missing, gaps, quality, allocation, heat, risk) | 889–1062 | 1E / 1F | Pending |
| 19 | Demo role switcher → replaced by real Argon2id/JWT auth & RBAC | 830–887 | 1B / 1C | User/Role/Membership Schema Ready (1B); Auth Pending (1C) |
| 20 | Settings (factory name, `qrBase`, operator) & admin controls | 778–796 | 1C / 1F | Org Defaults Schema Ready (1B); API/UI Pending |
| 21 | JSON backup export/import → validated dry-run PostgreSQL migration importer | 794–795 | 1G | Pending |
| 22 | Demo dataset (`seedDemo`) → opt-in dev/staging fixture | 801–824 | 1G | Pending |

## Known Legacy Bugs to Fix During Migration
- `UI_PERM.submitMaterial` (line 875) checks `material.register` even when editing existing materials.
- `setProdStatus` (line 737) skips validation and audit history logging.
- `performCutting` (lines 268–310) lacks parent-sheet dimension & thickness validation.
- `performCutting` and `assignComponent` do not block `Failed` / `On Hold` material.
- `toCSV` (line 169) lacks CSV formula-injection neutralization.
- `importBackup` (line 795) skips `ID_RE` validation (stored-XSS vector via inline `onclick`).
- `removed` stock bucket missing from inventory table (line 693) and material register CSV (line 763).
- `submitCert` (line 712) missing `try/catch` around `fileToData`.
- `downloadQR` (line 436) and `decodeImage` (line 612) leak object URLs on completion/error.
