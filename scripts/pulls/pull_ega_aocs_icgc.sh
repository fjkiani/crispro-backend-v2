#!/usr/bin/env bash
# DEFICIT-05 (and S-axis raw superset) pull: EGA EGAD00001000877 — AOCS/ICGC WGS+RNA-seq (93 donors).
# CONTROLLED ACCESS via ICGC Data Access Compliance Office (DACO). Authenticated pull with the
# official pyega3 client AFTER DACO approval. Does not bypass authorization.
#
# PREREQUISITES:
#   1. EGA account + ICGC DACO approval for the ovarian ICGC project (dataset EGAD00001000877 /
#      study EGAS00001000397).
#   2. pip install pyega3   (official EGA download client)
#   3. Credentials file ~/.ega/credentials.json : {"username":"<ega-email>","password":"<pw>"}
set -euo pipefail
DATASET="EGAD00001000877"
CREDS="${EGA_CREDS:-$HOME/.ega/credentials.json}"
OUT="${1:-./data/${DATASET}}"
mkdir -p "$OUT"

if [ ! -f "$CREDS" ]; then
  echo "ERROR: EGA credentials not found at '$CREDS' (authorization gate, not a 403 to code around)." >&2
  echo "       Obtain ICGC DACO approval for ${DATASET}, then create the credentials file." >&2
  exit 3
fi

echo "[${DATASET}] listing authorized files"
pyega3 -cf "$CREDS" files "$DATASET" | tee "$OUT/file_list.txt"

echo "[${DATASET}] downloading full dataset (only files your DACO approval covers will succeed)"
pyega3 -cf "$CREDS" fetch "$DATASET" --output-dir "$OUT"
echo "[${DATASET}] DONE."; ls -la "$OUT"
# Open (no-DAR) companions for the same cohort:
#   GEO GSE65821 (genotyping/methylation/miRNA), GSE65820 (450K methylation) — plain HTTP, no key.
