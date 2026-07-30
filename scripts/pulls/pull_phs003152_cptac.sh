#!/usr/bin/env bash
# DEFICIT-01/02 pull: dbGaP phs003152 — CPTAC HGSOC (n=242, WGS+RNA-seq, refractory-enriched).
# CONTROLLED ACCESS. The 403 is not a bug to code around — it is NIH authorization. This script
# performs the *authenticated* pull via SRA Toolkit + dbGaP repository key AFTER your DAR is
# approved. It deliberately does NOT attempt to bypass authorization (that would be unauthorized
# access to protected human-subjects data).
#
# PREREQUISITES (one-time, human steps — the actual "unblock"):
#   1. NIH eRA Commons account.
#   2. Submit a dbGaP Data Access Request (DAR) for phs003152 as PI/downloader; get IRB/institutional sign-off.
#   3. On approval, download the dbGaP repository key (.ngc) from the dbGaP "get dbGaP repository key" link.
#   4. Install SRA Toolkit (prefetch/vdb-config) and GDC/dbGaP-aware clients.
set -euo pipefail
PHS="phs003152"
NGC="${NGC_KEY:-./prj_XXXXX.ngc}"          # path to your approved dbGaP repository key
CART="${1:-./cart/${PHS}_cart.krt}"        # SRA/dbGaP cart (.krt) exported from dbGaP run selector
OUT="${2:-./data/${PHS}}"
mkdir -p "$OUT"

if [ ! -f "$NGC" ]; then
  echo "ERROR: dbGaP repository key not found at '$NGC'." >&2
  echo "       This is the authorization gate, not a network error. Complete the DAR for ${PHS} first." >&2
  echo "       Set NGC_KEY=/path/to/prj_XXXXX.ngc once approved." >&2
  exit 3
fi

echo "[${PHS}] configuring SRA toolkit with approved dbGaP key"
vdb-config --import "$NGC"

echo "[${PHS}] prefetching authorized runs from cart -> $OUT"
prefetch --ngc "$NGC" --cart "$CART" --output-directory "$OUT"

echo "[${PHS}] converting to FASTQ (WGS/RNA-seq)"
find "$OUT" -name '*.sra' | while read -r sra; do
  fasterq-dump --ngc "$NGC" --split-files --outdir "$OUT" "$sra"
done
echo "[${PHS}] DONE. Downloaded (authorized) runs:"; ls -la "$OUT"

# Response labels (platinum sensitive/resistant/refractory) come from the phs003152
# phenotype files distributed WITH the approved DAR (dbGaP 'phenotype' tar), not from a public URL.
