#!/bin/bash
# ZETA MASTER PIPELINE - runs all 4 data pulls in sequence
# Prerequisites:
#   pip install pandas GEOparse requests synapseclient openpyxl xlrd

echo "🔱 ZETA RESISTANCE DATA PIPELINE STARTING..."

echo "\n[1/4] BRCA1/2 Reversion Kill-List (Pettitt 2020)..."
python3 1_brca_reversions.py

echo "\n[2/4] RAD51C Methylation Escape (GEO GSE65820)..."
python3 2_rad51c_methylation.py

echo "\n[3/4] TCGA-OV Resistance Matrix (cBioPortal)..."
python3 3_cdk12_tdp_cbioportal.py

echo "\n[4/4] MSK-SPECTRUM Paired Timepoint Join (Synapse)..."
python3 4_msk_spectrum_join.py

echo "\n💀 PIPELINE COMPLETE. OUTPUT FILES:"
ls -lh *.csv 2>/dev/null
