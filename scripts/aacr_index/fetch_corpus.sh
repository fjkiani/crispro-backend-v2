#!/usr/bin/env bash
# Fetch AACR embedding units JSONL for Phase 0 load (not committed; ~5.9MB).
# Source: fjkiani/aacr-2026 branch cursor/vectorization-ml-audit-6999
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT_DIR="${AACR_UNITS_DIR:-$ROOT/data/aacr_2026/embeddings}"
OUT_FILE="$OUT_DIR/all_units.jsonl"
URL="${AACR_UNITS_URL:-https://raw.githubusercontent.com/fjkiani/aacr-2026/cursor/vectorization-ml-audit-6999/data/embeddings/all_units.jsonl}"
MANIFEST="$ROOT/scripts/aacr_index/CORPUS_MANIFEST.json"
EXPECTED_SHA256="${AACR_UNITS_SHA256:-c0ee864090cb852b1b810fca48991817218797763cc44150cc9ac98ba037432f}"

mkdir -p "$OUT_DIR"
echo "Fetching $URL"
echo " -> $OUT_FILE"
curl -fsSL -o "$OUT_FILE" "$URL"

ACTUAL_SHA256="$(sha256sum "$OUT_FILE" | awk '{print $1}')"
LINES="$(wc -l < "$OUT_FILE" | tr -d ' ')"
BYTES="$(wc -c < "$OUT_FILE" | tr -d ' ')"

echo "lines=$LINES bytes=$BYTES"
echo "sha256=$ACTUAL_SHA256"

if [[ "$ACTUAL_SHA256" != "$EXPECTED_SHA256" ]]; then
  echo "ERROR: sha256 mismatch" >&2
  echo " expected $EXPECTED_SHA256" >&2
  echo " actual   $ACTUAL_SHA256" >&2
  exit 2
fi

# Refresh local manifest proof (gitignored data/; manifest is committed with expected digest)
cat > "$MANIFEST" <<EOF
{
  "source_url": "$URL",
  "source_ref": "fjkiani/aacr-2026@cursor/vectorization-ml-audit-6999",
  "relative_path": "data/aacr_2026/embeddings/all_units.jsonl",
  "sha256": "$ACTUAL_SHA256",
  "lines": $LINES,
  "bytes": $BYTES,
  "indexable_expected": 5287,
  "note": "JSONL is gitignored under data/. Run this script after clean clone before load. Do not claim Cloud upsert without QDRANT_* + this sha256 verified on-disk."
}
EOF

echo "OK wrote $MANIFEST"
echo "Next: PYTHONPATH=. python3 scripts/aacr_index/load_units_to_qdrant.py --units $OUT_FILE --dry-run"
