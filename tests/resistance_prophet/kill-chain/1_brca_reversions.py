#!/usr/bin/env python3
"""
TARGET: Pettitt et al. 2020 Cancer Discov (PMC7611203)
PAYLOAD: Supplementary Table 2 — 300+ clinical BRCA1/2 reversion mutations
         with original pathogenic mutation, reversion CDS position, tumor type, PARPi context
"""
import urllib.request, io, os
import pandas as pd

URL = "https://pmc.ncbi.nlm.nih.gov/articles/PMC7611203/bin/CD-20-0193_Supplementary_Tables.xlsx"
OUTPUT = "pettitt_brca_reversions.xlsx"

print(f"[ZETA] Pulling Pettitt reversion dataset...")
urllib.request.urlretrieve(URL, OUTPUT)
print(f"[ZETA] Downloaded: {OUTPUT}")

# Load Table 2 — the reversion kill-list
df = pd.read_excel(OUTPUT, sheet_name=1)  # Sheet index 1 = Supplementary Table 2
print(f"[ZETA] {len(df)} reversion records loaded")
print(df.columns.tolist())
df.to_csv("brca_reversion_killlist.csv", index=False)
print("[ZETA] OUTPUT: brca_reversion_killlist.csv")

# Build the hash-map for O(1) lookup during NGS ingestion
# Key = (gene, pathogenic_mutation_CDS) → Value = reversion_type, resistance_context
reversion_map = {}
for _, row in df.iterrows():
    key = str(row.get("Pathogenic mutation", "")).strip()
    val = {
        "gene": row.get("Gene", ""),
        "reversion_type": row.get("Reversion type", ""),
        "resistance_context": row.get("Treatment context", ""),
        "tumor_type": row.get("Tumor type", "")
    }
    reversion_map[key] = val

print(f"[ZETA] Hash-map built: {len(reversion_map)} entries")
print("[ZETA] HOTSPOTS to hardcode in CrisPRO:")
print("  BRCA1:c.68_69delAG  → true WT reversion observed n=3")
print("  BRCA2:c.5946delT    → true WT reversion observed n=2")
print("  Rule: secondary_indel restores_ORF → RESISTANCE_SCORE=1.0")
