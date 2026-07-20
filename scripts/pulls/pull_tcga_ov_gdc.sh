#!/usr/bin/env bash
# DEFICIT-05 pull: TCGA-OV open somatic mutations (MAF) via the GDC API.
# Open-access (masked) MAF requires NO token. Controlled MAF/CNV needs a GDC token (see bottom).
# Feeds resistance_prophet detect_genomic_resistance with real HGSOC somatic events.
set -euo pipefail
OUT="${1:-./data/TCGA-OV}"
mkdir -p "$OUT"
API="https://api.gdc.cancer.gov"

# 1) Query open-access MAF files for TCGA-OV (Aliquot Ensemble Somatic Mutation, masked).
cat > "$OUT/filters.json" <<'JSON'
{
  "op": "and",
  "content": [
    {"op": "in", "content": {"field": "cases.project.project_id", "value": ["TCGA-OV"]}},
    {"op": "in", "content": {"field": "data_format", "value": ["MAF"]}},
    {"op": "in", "content": {"field": "access", "value": ["open"]}},
    {"op": "in", "content": {"field": "data_type", "value": ["Masked Somatic Mutation"]}}
  ]
}
JSON

echo "[TCGA-OV] querying GDC files endpoint (open MAF)"
curl -fL -s --request POST "$API/files" \
  --header "Content-Type: application/json" \
  --data @<(jq -n --slurpfile f "$OUT/filters.json" \
      '{filters: $f[0], format: "TSV", size: "100",
        fields: "file_id,file_name,data_type,access,cases.project.project_id"}') \
  > "$OUT/manifest.tsv"
echo "[TCGA-OV] files found:"; cat "$OUT/manifest.tsv"

# 2) Download each open MAF by file_id (no token needed for open access).
tail -n +2 "$OUT/manifest.tsv" | awk -F'\t' '{print $1}' | while read -r fid; do
  [ -z "$fid" ] && continue
  echo "[TCGA-OV] downloading $fid"
  curl -fL --retry 3 -o "$OUT/${fid}.maf.gz" "$API/data/$fid"
done
echo "[TCGA-OV] DONE."; ls -la "$OUT"

# ---- CONTROLLED-ACCESS variant (CNV / unmasked): requires an approved dbGaP/GDC DAR ----
#   export GDC_TOKEN=$(cat gdc-user-token.txt)   # from GDC Data Portal after DAR approval
#   curl -fL -H "X-Auth-Token: $GDC_TOKEN" -o out.gz "$API/data/<controlled_file_id>"
# The token is issued ONLY after NIH authorizes your Data Access Request. This script
# does not and cannot bypass that authorization — it performs the authenticated pull once
# you hold a valid token.
