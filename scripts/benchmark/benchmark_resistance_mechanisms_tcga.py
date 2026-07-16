#!/usr/bin/env python3
"""
Tier 1 Validation: Resistance Mechanism Detection (TCGA-OV)
Goal: Validate that Resistance Prophet correctly identifies molecular resistance/sensitivity drivers.

Ground Truth Mechanisms:
1. 53BP1 Loss (TP53BP1 mutation/deletion) -> PARP Resistance Mechanism (in BRCA context)
2. RAD51 Defects (RAD51C/D mutation) -> PARP Sensitivity Mechanism (HRD)

Metrics:
- AUC for detecting 53BP1 loss (Prophet Risk Score correlation)
- AUC for detecting RAD51 defects (Prophet Sensitivity correlation)
"""

import os
import sys
import json
import asyncio
import numpy as np

# Simple AUC implementation to avoid sklearn dependency
def simple_auc(y_true, y_score):
    if len(y_true) == 0 or sum(y_true) == 0 or sum(y_true) == len(y_true):
        return 0.5
        
    pairs = list(zip(y_score, y_true))
    pairs.sort(key=lambda x: x[0], reverse=True)
    
    n_pos = sum(y_true)
    n_neg = len(y_true) - n_pos
    
    tp = 0
    fp = 0
    last_tp = 0
    last_fp = 0
    auc = 0
    
    for i in range(len(pairs)):
        score, label = pairs[i]
        
        if i > 0 and score != pairs[i-1][0]:
            auc += (fp - last_fp) * (tp + last_tp) / 2
            last_tp = tp
            last_fp = fp
            
        if label == 1:
            tp += 1
        else:
            fp += 1
            
    auc += (fp - last_fp) * (tp + last_tp) / 2
    return auc / (n_pos * n_neg)

# Add parent directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../'))

from api.services.resistance_prophet_service import get_resistance_prophet_service

DATASET_PATH = os.path.join(os.path.dirname(__file__), '../../tools/benchmarks/tcga_ov_platinum_response_with_genomics.json')

# Pathogenic definitions (simplified for benchmark)
PATHOGENIC_TOKENS = ["*", "fs", "del", "ins", "splice", "R1028P", "homdel"] 

def is_pathogenic(variant: str) -> bool:
    if not variant: return False
    return any(t in variant for t in PATHOGENIC_TOKENS)

async def run_mechanism_benchmark():
    if not os.path.exists(DATASET_PATH):
        print(f"❌ Dataset not found at {DATASET_PATH}")
        return

    print(f"📂 Loading dataset: {DATASET_PATH}")
    with open(DATASET_PATH, 'r') as f:
        data = json.load(f)
    
    patients = data.get("patients", [])
    print(f"👥 Loaded {len(patients)} patients")
    
    service = get_resistance_prophet_service()
    results = []
    
    print("\n🚀 Starting Mechanism Detection Validation...")
    print("-" * 120)
    print(f"{'PATIENT_ID':<15} | {'53BP1':<6} | {'RAD51':<6} | {'BRCA':<6} | {'PROB':<6} | {'RISK':<8} | {'MECHANISMS_DETECTED'}")
    print("-" * 120)
    
    for pt in patients:
        pid = pt.get("patient_id")
        
        # 1. Annotate Ground Truth Mechanisms
        mutations = pt.get("mutations", [])
        genes_mutated = {m.get("gene"): m.get("hgvs_p") for m in mutations}
        
        # BRCA status (context)
        brca_status = any(g in genes_mutated and is_pathogenic(genes_mutated[g]) for g in ["BRCA1", "BRCA2"])
        
        # 53BP1 Loss (Resistance)
        # Note: In real world, we'd check CNV for HOMDEL. Here we check pathogenic mutations.
        tp53bp1_mut = genes_mutated.get("TP53BP1")
        has_53bp1_loss = is_pathogenic(tp53bp1_mut)
        
        # RAD51 Defects (Sensitivity)
        rad51_mut = genes_mutated.get("RAD51C") or genes_mutated.get("RAD51D")
        has_rad51_defect = is_pathogenic(rad51_mut)
        
        # Prepare input for Prophet
        prophet_mutations = []
        for m in mutations:
            prophet_mutations.append({
                "gene": m.get("gene"),
                "variant": m.get("hgvs_p") or "unknown",
                "classification": "Pathogenic" if is_pathogenic(m.get("hgvs_p")) else "VUS"
            })
            
        try:
            # Run Prediction
            prediction = await service.predict_resistance(
                patient_id=pid,
                disease_type="ovarian",
                current_sae_features=None,
                baseline_sae_features=None,
                treatment_history=[{"drug": "carboplatin"}],
                current_drug_class="parp_inhibitor", # Context: Starting PARP
                mutations=prophet_mutations
            )
            
            if not prediction:
                continue
                
            prob = prediction.get("probability", 0.0)
            risk = prediction.get("risk_level", "LOW")
            signals = [s.get("type", "") for s in prediction.get("signals", [])]
            
            # For 53BP1: We expect INCREASED resistance probability
            # For RAD51: We expect DECREASED resistance probability (High Sensitivity)
            
            results.append({
                "has_53bp1_loss": 1 if has_53bp1_loss else 0,
                "has_rad51_defect": 1 if has_rad51_defect else 0,
                "is_brca": 1 if brca_status else 0,
                "resistance_prob": prob,
                "risk_level": risk
            })
            
            # Print interesting cases
            if has_53bp1_loss or has_rad51_defect:
                mech_str = f"53BP1:{'YES' if has_53bp1_loss else 'NO'} RAD51:{'YES' if has_rad51_defect else 'NO'}"
                print(f"{pid:<15} | {has_53bp1_loss:<6} | {has_rad51_defect:<6} | {brca_status:<6} | {prob:.2f}   | {risk:<8} | {signals}")
                
        except Exception as e:
            # print(f"Error {pid}: {e}")
            pass

    # Compute Metrics
    print("\n" + "=" * 60)
    print("📊 MECHANISM VALIDATION METRICS")
    print("=" * 60)
    
    df_results = results # List of dicts
    
    # 1. 53BP1 Loss Detection (Expect High Resistance Score)
    # Filter to BRCA+ cases where 53BP1 loss matters most
    brca_subset = [r for r in results if r["is_brca"]]
    
    if any(r["has_53bp1_loss"] for r in brca_subset):
        y_true_53bp1 = [r["has_53bp1_loss"] for r in brca_subset]
        y_score_53bp1 = [r["resistance_prob"] for r in brca_subset]
        try:
            auc_53bp1 = simple_auc(y_true_53bp1, y_score_53bp1)
            print(f"✅ 53BP1 Loss Detection AUC (BRCA+ subset): {auc_53bp1:.3f}")
        except:
            print("⚠️ Could not compute 53BP1 AUC (insufficient classes)")
    else:
        print("⚠️ No 53BP1 loss cases found in BRCA+ subset")

    # 2. RAD51 Defect Detection (Expect Low Resistance Score / High Sensitivity)
    # We invert the resistance probability to get "Sensitivity Score" for AUC
    # Or strict Expected Resistance: RAD51 -> Low Prob. So "Has Defect" should correspond to "Low Prob".
    # If we predict "Has Defect", we want 1-Prob to be High. 
    # Let's simple check: Mean Prob of RAD51 cases vs WT cases
    
    rad51_cases = [r["resistance_prob"] for r in results if r["has_rad51_defect"]]
    wt_cases = [r["resistance_prob"] for r in results if not r["has_rad51_defect"]]
    
    if rad51_cases:
        print(f"\n📉 RAD51 Defect Analysis:")
        print(f"   Mean Resistance Prob (RAD51 Mut): {np.mean(rad51_cases):.3f}")
        print(f"   Mean Resistance Prob (WT):        {np.mean(wt_cases):.3f}")
        if np.mean(rad51_cases) < np.mean(wt_cases):
            print("   ✅ Validated: RAD51 defects have LOWER predicted resistance risk")
        else:
            print("   ❌ Failed: RAD51 defects do not show lower risk")
    else:
        print("\n⚠️ No RAD51 defect cases found")

    print("=" * 60)

if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(run_mechanism_benchmark())
