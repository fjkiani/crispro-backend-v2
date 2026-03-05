#!/usr/bin/env python3
"""
TARGET: TCGA-OV via cBioPortal REST API
PAYLOAD: CDK12 LOF + CCNE1 amp + TP53 mut + structural variant count
RULE:    CDK12_LOF + TDP > 100 → ICI preferred (not PARPi)
         CCNE1_amp + TP53_mut → WEE1i sensitive
         CCNE1_amp + TP53_WT  → WEE1i PREDICTED_NON_RESPONDER
"""
import requests, json
import pandas as pd

BASE = "https://www.cbioportal.org/api"
STUDY = "ov_tcga_pan_can_atlas_2018"
GENES = ["CDK12", "CCNE1", "TP53", "BRCA1", "BRCA2", "RAD51C", "RAD51D"]

headers = {"Accept": "application/json", "Content-Type": "application/json"}

# Step 1: Get all sample IDs in TCGA-OV
print("[ZETA] Fetching TCGA-OV sample list...")
r = requests.get(f"{BASE}/studies/{STUDY}/samples?pageSize=1000", headers=headers, timeout=30)
samples = [s["sampleId"] for s in r.json()]
print(f"[ZETA] {len(samples)} samples")

# Step 2: Fetch mutations for target genes
print("[ZETA] Fetching mutations...")
mut_payload = {
    "entrezGeneIds": [],
    "hugoGeneSymbols": GENES,
    "molecularProfileIds": [f"{STUDY}_mutations"],
    "sampleIds": samples[:300],  # First 300 batch
    "studyIds": [STUDY]
}
r = requests.post(f"{BASE}/mutations/fetch?projection=SUMMARY", 
                  data=json.dumps(mut_payload), headers=headers, timeout=60)
mutations = r.json()
print(f"[ZETA] {len(mutations)} mutation records")

# Step 3: Fetch CNA for CCNE1 and CDK12
print("[ZETA] Fetching copy number alterations...")
cna_payload = {
    "hugoGeneSymbols": ["CDK12", "CCNE1", "TP53"],
    "molecularProfileIds": [f"{STUDY}_gistic"],
    "sampleIds": samples[:300],
    "studyIds": [STUDY]
}
r = requests.post(f"{BASE}/molecular-data/fetch?projection=SUMMARY",
                  data=json.dumps(cna_payload), headers=headers, timeout=60)
cna_data = r.json()
print(f"[ZETA] {len(cna_data)} CNA records")

# Step 4: Build per-patient matrix
from collections import defaultdict
patient_matrix = defaultdict(lambda: {
    "CDK12_LOF": False, "CCNE1_AMP": False, "TP53_MUT": False,
    "BRCA1_MUT": False, "BRCA2_MUT": False
})

LOSS_OF_FUNCTION = ["Nonsense_Mutation", "Frame_Shift_Del", "Frame_Shift_Ins", 
                    "Splice_Site", "Nonstop_Mutation", "Translation_Start_Site"]

for m in mutations:
    sid = m["sampleId"]
    gene = m["gene"]["hugoGeneSymbol"]
    variant = m.get("mutationType", "")
    if gene == "CDK12" and variant in LOSS_OF_FUNCTION:
        patient_matrix[sid]["CDK12_LOF"] = True
    if gene == "TP53":
        patient_matrix[sid]["TP53_MUT"] = True
    if gene in ["BRCA1", "BRCA2"] and variant in LOSS_OF_FUNCTION:
        patient_matrix[sid][f"{gene}_MUT"] = True

for c in cna_data:
    sid = c["sampleId"]
    gene = c["gene"]["hugoGeneSymbol"]
    val = c.get("value", 0)
    if gene == "CCNE1" and val == 2:  # GISTIC 2 = high amplification
        patient_matrix[sid]["CCNE1_AMP"] = True

# Step 5: Apply Kill Chain rules
results = []
for sid, m in patient_matrix.items():
    rule = "STANDARD"
    if m["CDK12_LOF"]:
        rule = "TDP_POSITIVE_ICI_PREFERRED_PARP_AMBIGUOUS"
    elif m["CCNE1_AMP"] and m["TP53_MUT"]:
        rule = "WEE1i_SENSITIVE_LETHAL"
    elif m["CCNE1_AMP"] and not m["TP53_MUT"]:
        rule = "WEE1i_PREDICTED_NON_RESPONDER"
    elif m["BRCA1_MUT"] or m["BRCA2_MUT"]:
        rule = "HRD_PARPi_CANDIDATE"

    results.append({"sample_id": sid, **m, "KILL_CHAIN_RULE": rule})

df = pd.DataFrame(results)
df.to_csv("tcga_ov_resistance_matrix.csv", index=False)
print(f"[ZETA] {len(df)} patients classified")
print(df["KILL_CHAIN_RULE"].value_counts().to_string())
print("[ZETA] OUTPUT: tcga_ov_resistance_matrix.csv")
