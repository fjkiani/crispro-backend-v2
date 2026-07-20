#!/usr/bin/env bash
# DEFICIT-04 pull: GSE160626 — platinum-sensitive vs resistant OV RNA-seq (OPEN access).
# No credentials required. Unlocks resistance_prophet detect_transcriptomic_risk
# (expression_gate_status LOCKED_NO_EXPRESSION -> supplies a real TPM matrix).
set -euo pipefail
OUT="${1:-./data/GSE160626}"
mkdir -p "$OUT"
BASE="https://ftp.ncbi.nlm.nih.gov/geo/series/GSE160nnn/GSE160626/suppl"
FILE="GSE160626_ov_gene_TPM_profile.txt.gz"

echo "[GSE160626] downloading open TPM matrix -> $OUT/$FILE"
curl -fL --retry 3 -o "$OUT/$FILE" "$BASE/$FILE"

echo "[GSE160626] verifying gzip integrity"
gzip -t "$OUT/$FILE"
echo "[GSE160626] rows x cols:"
zcat "$OUT/$FILE" | head -1 | awk -F'\t' '{print "columns:", NF}'
echo "genes: $(zcat "$OUT/$FILE" | tail -n +2 | wc -l)"
echo "[GSE160626] DONE. sha256:"
sha256sum "$OUT/$FILE"
# Response labels: parse from GEO series matrix (sample characteristics) — open:
#   https://ftp.ncbi.nlm.nih.gov/geo/series/GSE160nnn/GSE160626/matrix/GSE160626_series_matrix.txt.gz
