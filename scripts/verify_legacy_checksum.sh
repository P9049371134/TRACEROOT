#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

shasum -a 256 -c legacy/SHA256SUMS.txt
echo "Original and backup TRACEROOT HTML checksums verified."
