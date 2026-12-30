# Data Matrix ECC200 Identification

TRACEROOT 2.0 generates genuine **Data Matrix ECC200** symbols locally using **zxing-cpp** (Apache-2.0, `BarcodeFormat.DataMatrix`) and independently decodes every generated symbol in the automated test suite.

## Important Distinctions

- Data Matrix is NOT substituted with QR rendering.
- Both square and rectangular ECC200 symbols are generated with clean quiet zones (`>= 2` modules) and solid monochrome vector paths.
- **No GS1 compliance claim:** TRACEROOT implements compact internal / URL ECC200 encoding. GS1 Application Identifier workflows are not implemented in Phase 1E.3.
- Digital decoding (`DIGITALLY_DECODED`) confirms valid digital encoding only. Physical readability on laser-etched metal, dot-peened surfaces, or thermal labels must be verified on actual shop-floor hardware.
