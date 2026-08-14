#!/usr/bin/env bash
set -uo pipefail
OUT=/workspace/addendum/correction/trace
mkdir -p "$OUT"
for S in IM_115 IM_152 IM_154 IM_229 IM_243 IM_306 IM_312 IM_381 IM_428 IM_434 IM_92; do
  if [ -f "$OUT/$S.trace_meta.json" ]; then echo "SKIP $S (checkpoint present)"; continue; fi
  echo "=== START $S $(date -u +%H:%M:%S) ==="
  /opt/conda/bin/Rscript item6_stage_trace.R "$S" \
      "/workspace/addendum/gate2_ref_in/$S.rawgrid.csv" "$OUT" 2>&1 \
    | grep -E '^(  seed|  ablation|TRACE|Error)'
  echo "=== END $S $(date -u +%H:%M:%S) rc=$? ==="
done
echo "ALL TRACE DONE"; ls "$OUT" | wc -l
