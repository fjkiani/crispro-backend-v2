#!/usr/bin/env python3
"""
Test Genomic Priors (MAPK pathway vs BRCA status) against Platinum Response in TCGA-OV.

This script executes Phase 3 of the Genotype-Adjusted KELIM Validation strategy.
We repurpose the MFAP4 logistic regression validation scaffolding to test if our
Genomic Priors (which exist entirely independently of CA-125 kinetics) can 
predict primary platinum resistance.

Priors tested:
- BRCA1 / BRCA2 mutation (Expectation: Platinum Sensitive)
- NF1 / KRAS / BRAF / MAPK1_3 (Expectation: Platinum Resistant)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import httpx
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold
from sklearn.metrics import roc_auc_score

CBIO_BASE = "https://www.cbioportal.org/api"
STUDY_ID = "ov_tcga_pan_can_atlas_2018"
SAMPLE_LIST_ID = "ov_tcga_pan_can_atlas_2018_rna_seq_v2_mrna"
MUTATION_PROFILE_ID = "ov_tcga_pan_can_atlas_2018_mutations"

# The specific genes carrying the genomic prior weights.
PRIOR_GENES = {
    "BRCA1": {"expectation": "sensitive"},
    "BRCA2": {"expectation": "sensitive"},
    "NF1": {"expectation": "resistant"},
    "KRAS": {"expectation": "resistant"}, 
    "BRAF": {"expectation": "resistant"}
}

def tcga_patient_id(sample_id: str) -> str:
    # TCGA-XX-XXXX-01 -> TCGA-XX-XXXX
    if not sample_id:
        return sample_id
    parts = sample_id.split("-")
    return "-".join(parts[:3]) if len(parts) >= 3 else sample_id


def get_entrez_ids(genes: List[str]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    with httpx.Client(timeout=60, headers={"Accept": "application/json"}) as c:
        for g in genes:
            r = c.get(f"{CBIO_BASE}/genes/{g}")
            r.raise_for_status()
            j = r.json()
            out[g] = int(j["entrezGeneId"])
    return out


def get_sample_ids(sample_list_id: str) -> List[str]:
    with httpx.Client(timeout=60, headers={"Accept": "application/json"}) as c:
        r = c.get(f"{CBIO_BASE}/sample-lists/{sample_list_id}")
        r.raise_for_status()
        j = r.json()
        return list(j.get("sampleIds") or [])


def fetch_mutations(sample_ids: List[str], entrez_ids: List[int]) -> pd.DataFrame:
    """
    Returns long format of mutations: sampleId, entrezGeneId, mutationType
    """
    rows: List[Dict] = []
    with httpx.Client(timeout=120, headers={"Accept": "application/json", "Content-Type": "application/json"}) as c:
        sample_chunk = 100
        for i in range(0, len(sample_ids), sample_chunk):
            payload = {"sampleIds": sample_ids[i : i + sample_chunk], "entrezGeneIds": entrez_ids}
            try:
                r = c.post(
                    f"{CBIO_BASE}/molecular-profiles/{MUTATION_PROFILE_ID}/molecular-data/fetch",
                    json=payload,
                )
                r.raise_for_status()
                data = r.json()
                if isinstance(data, dict) and "items" in data:
                    data = data["items"]
                elif isinstance(data, list):
                    pass # it is a list
                else:
                    data = []
                rows.extend(data or [])
            except Exception as e:
                print(f"Error fetching chunk: {e}")
                
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    keep = [c for c in ["sampleId", "entrezGeneId", "mutationType"] if c in df.columns]
    return df[keep].copy()

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--cohort_csv",
        default="oncology-coPilot/oncology-backend-minimal/scripts/validation/out/ddr_bin_ov_platinum_TRUE_SAE_v2/linked_patients.adjusted.csv",
        help="Path to the clinical cohort mapping TCGA patient IDs to platinum response"
    )
    args = ap.parse_args()

    cohort_path = Path(args.cohort_csv)
    if not cohort_path.exists():
        print(f"Cohort file not found: {cohort_path.absolute()}")
        return 1
        
    # 1. Load Clinical Platinum Response Data
    cohort = pd.read_csv(cohort_path)
    cohort["patient_id"] = cohort["patient_id"].astype(str)

    def lab(x):
        if not isinstance(x, str):
            return np.nan
        v = x.strip().lower()
        if v == "sensitive":
            return 0
        if v in ("resistant", "refractory"):
            return 1
        return np.nan

    cohort["y_platinum"] = cohort["platinum_response"].map(lab)
    cohort = cohort[cohort["y_platinum"].notna()].copy()
    cohort["y_platinum"] = cohort["y_platinum"].astype(int)
    
    # TCGA formatting
    cohort["patient_id_mapped"] = cohort["patient_id"].apply(lambda x: x[:12] if isinstance(x, str) and len(x) >= 12 else x)

    # 2. Fetch Mutation Data 
    target_genes = list(PRIOR_GENES.keys())
    print(f"Targeting Mutational Genotypes: {target_genes}")
    entrez_map = get_entrez_ids(target_genes)
    entrez_ids = [entrez_map[g] for g in target_genes]
    sample_ids = get_sample_ids(SAMPLE_LIST_ID)
    print(f"Total samples to fetch mutations for: {len(sample_ids)}")
    mut_df = fetch_mutations(sample_ids, entrez_ids)
    
    if mut_df.empty:
        print("No mutation rows returned")
        return 1

    # Map back to Gene Symbols
    rev_entrez = {v: k for k, v in entrez_map.items()}
    mut_df["Gene"] = mut_df["entrezGeneId"].map(rev_entrez)
    
    # We only care if a mutation exists (1) or not (0). We exclude silent.
    if "mutationType" in mut_df.columns:
        mut_df = mut_df[mut_df["mutationType"].str.lower() != "silent"].copy()
    
    mut_df["patient_id_mapped"] = mut_df["sampleId"].map(tcga_patient_id).apply(lambda x: x[:12] if isinstance(x, str) and len(x) >= 12 else x)
    
    # Create patient x gene binary matrix
    mut_matrix = pd.crosstab(mut_df["patient_id_mapped"], mut_df["Gene"])
    # Cap at 1 (binary yes/no for mutation presence)
    mut_matrix = mut_matrix.clip(upper=1)
    
    mut_matrix.reset_index(inplace=True)
    
    # Ensure all target genes are columns, even if 0 patients had them
    for g in target_genes:
        if g not in mut_matrix.columns:
            mut_matrix[g] = 0
            
    # 3. Merge Clinical + Mutation Profiles
    merged = cohort.merge(mut_matrix, on="patient_id_mapped", how="inner")
    # Fill NaN for patients with 0 mutations in our target genes
    for g in target_genes:
         if g in merged.columns:
             merged[g] = merged[g].fillna(0).astype(int)
    
    print(f"\nMerged Cohort size: {len(merged)}")
    print(f"Resistant patients (Platinum y=1): {int(merged['y_platinum'].sum())}")
    
    if len(merged) < 20:
        print("Not enough patients to run a meaningful model.")
        return 1

    # 4. Construct the composite Priors
    # Rule 1: BRCA Mutation = Platinum Sensitive (-1 to resistance score)
    merged["brca_prior"] = merged[["BRCA1", "BRCA2"]].max(axis=1)
    
    # Rule 2: MAPK/NF1 Mutation = Platinum Resistant (+1 to resistance score)
    merged["mapk_prior"] = merged[["NF1", "KRAS", "BRAF"]].max(axis=1)

    # Simple Logical Composite Score: (+1 for MAPK, -1 for BRCA, 0 for WT/Both)
    merged["genomic_prior_score"] = merged["mapk_prior"] - merged["brca_prior"]
    
    y = merged["y_platinum"].to_numpy()
    
    try:
        # Analyze raw AUCs
        brca_auc = roc_auc_score(y, -merged["brca_prior"].to_numpy())  # Inv because BRCA = Sensitive
        print(f"\n--- RAW AUROC SCORES ---")
        print(f"BRCA Mut Status (Predicts Sensitivity): {brca_auc:.3f}")
        
        mapk_auc = roc_auc_score(y, merged["mapk_prior"].to_numpy())
        print(f"MAPK/NF1 Pathway (Predicts Resistance): {mapk_auc:.3f}")
        
        composite_auc = roc_auc_score(y, merged["genomic_prior_score"].to_numpy())
        print(f"Composite Genomic Prior (-1/0/+1):      {composite_auc:.3f}")
    except Exception as e:
        print(f"Could not calculate raw AUC: {e}")

    # 5. Logistic Regression with Stratified CV (MFAP4 Method)
    X = merged[["brca_prior", "mapk_prior"]].to_numpy()
    
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    aucs = []
    
    try:
        for tr, te in cv.split(X, y):
            m = LogisticRegression(max_iter=500, class_weight='balanced')
            m.fit(X[tr], y[tr])
            p = m.predict_proba(X[te])[:, 1]
            aucs.append(float(roc_auc_score(y[te], p)))
            
        print(f"\n--- LOGISTIC REGRESSION 5-FOLD CV ---")
        print(f"Model: resistance ~ BRCA_mut + MAPK_mut")
        print(f"CV AUROC Mean: {np.mean(aucs):.3f} (± {np.std(aucs):.3f})")
        print(f"Fold AUROCs: {[f'{x:.3f}' for x in aucs]}")
    except Exception as e:
         print(f"CV Exception: {e}")
         
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
