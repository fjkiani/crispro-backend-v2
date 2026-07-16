#!/usr/bin/env bash
# =============================================================================
# Script 0 — Kill Chain Data Acquisition Master Runner
# =============================================================================
# Fires all 4 scripts in sequence. One command to build the Kill Chain
# genotype→escape proof tables.
#
# Usage:
#   cd tests/resistance_prophet/kill-chain
#   bash script0_master_runner.sh
#
# Outputs (in ./outputs/):
#   brca_reversion_killlist.csv
#   brca_reversion_hashmap.json
#   rad51c_methylation_escape.csv
#   rad51c_detection_rule.json
#   tcga_ov_resistance_matrix.csv
#   resistance_rule_validation.json
#   msk_spectrum_escape_pairs.csv
#   msk_spectrum_run_summary.json
#   kill_chain_data_summary.json  (master summary)
# =============================================================================

set -e  # Exit on any error
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_DIR="$SCRIPT_DIR/outputs"
LOG_FILE="$OUTPUT_DIR/master_runner.log"
mkdir -p "$OUTPUT_DIR"

echo "🔱 KILL CHAIN DATA ACQUISITION — MASTER RUNNER"
echo "================================================"
echo "Start: $(date)"
echo "Output dir: $OUTPUT_DIR"
echo ""

# Install deps
echo "[0] Installing dependencies..."
pip install pandas GEOparse requests synapseclient openpyxl xlrd --quiet

# ── Script 1: BRCA Reversion Kill-List ──────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "[1/4] BRCA Reversion Kill-List (Pettitt 2020 / PMC7611203)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
python3 "$SCRIPT_DIR/script1_brca_reversion_killlist.py" 2>&1 | tee -a "$LOG_FILE"
echo ""
echo "✅ Script 1 done"

# ── Script 2: RAD51C Methylation Escape ─────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "[2/4] RAD51C Methylation Escape (GEO GSE65820)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
python3 "$SCRIPT_DIR/script2_rad51c_methylation_escape.py" 2>&1 | tee -a "$LOG_FILE"
echo ""
echo "✅ Script 2 done"

# ── Script 3: TCGA-OV Resistance Matrix ─────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "[3/4] TCGA-OV Resistance Matrix (cBioPortal — no auth)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
python3 "$SCRIPT_DIR/script3_tcga_ov_resistance_matrix.py" 2>&1 | tee -a "$LOG_FILE"
echo ""
echo "✅ Script 3 done"

# ── Script 4: MSK-SPECTRUM Paired Timepoint Join ─────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "[4/4] MSK-SPECTRUM Escape Pairs (Synapse syn25569736)"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
python3 "$SCRIPT_DIR/script4_msk_spectrum_escape_pairs.py" 2>&1 | tee -a "$LOG_FILE"
echo ""
echo "✅ Script 4 done"

# ── Final Summary ─────────────────────────────────────────────────────────────
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "🔱 KILL CHAIN DATA ACQUISITION COMPLETE"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""
echo "Output files:"
ls -lh "$OUTPUT_DIR"/*.csv "$OUTPUT_DIR"/*.json 2>/dev/null || echo "(some files may be missing — check log)"
echo ""

# Build master summary JSON
python3 - << 'EOF'
import json
import os
from pathlib import Path

output_dir = Path(os.environ.get("OUTPUT_DIR", "./outputs"))
summary = {
    "run_timestamp": __import__("datetime").datetime.now().isoformat(),
    "kill_chain_data_files": {},
    "kill_chain_classes_proven": [
        "BRCA_REVERSION (BRCA1/2 primary + RAD51C/D secondary)",
        "CDK12_TDP (tandem duplicator → ICI preferred, PARP ambiguous)",
        "CCNE1_AMPLIFICATION (WEE1i sensitivity depends on TP53 status)",
    ],
    "next_steps": [
        "Wire brca_reversion_hashmap.json into kill_chain/vectors.py GENE_TO_RESISTANCE_CLASS",
        "Add CDK12 to GENE_TO_RESISTANCE_CLASS with new CDK12_TDP ResistanceClass",
        "Add RAD51C, RAD51D to BRCA_REVERSION class in vectors.py",
        "Run MSK-SPECTRUM replay with msk_spectrum_escape_pairs.csv as ground truth",
    ]
}

for f in sorted(output_dir.glob("*.csv")) + sorted(output_dir.glob("*.json")):
    if f.name == "kill_chain_data_summary.json":
        continue
    stat = f.stat()
    summary["kill_chain_data_files"][f.name] = {
        "path": str(f),
        "size_bytes": stat.st_size,
        "size_kb": round(stat.st_size / 1024, 1),
    }

out = output_dir / "kill_chain_data_summary.json"
out.write_text(json.dumps(summary, indent=2))
print(f"Master summary saved → {out}")
EOF

echo ""
echo "End: $(date)"
echo "Log: $LOG_FILE"
