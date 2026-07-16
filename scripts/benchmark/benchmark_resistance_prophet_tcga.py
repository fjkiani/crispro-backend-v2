#!/usr/bin/env python3
"""
Resistance Prophet Validation Benchmark
Dataset: 166 TCGA-OV patients with platinum response labels + mutation profiles.

Goal: Validate that Resistance Prophet correctly identifies platinum-resistant patients.
Metric: AUC and Confusion Matrix (Predicted High Risk vs Actual Resistant).
"""

import os
import sys
import json
import asyncio
from typing import Dict, List, Any
import numpy as np

# Add parent directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../'))

# Mock services if needed, but we'll try to import real ones
from api.services.resistance_prophet_service import get_resistance_prophet_service

# Path to validation dataset
DATASET_PATH = os.path.join(os.path.dirname(__file__), '../../tools/benchmarks/tcga_ov_platinum_response_with_genomics.json')


async def run_benchmark():
    if not os.path.exists(DATASET_PATH):
        print(f"❌ Dataset not found at {DATASET_PATH}")
        return

    print(f"📂 Loading dataset: {DATASET_PATH}")
    with open(DATASET_PATH, 'r') as f:
        data = json.load(f)
    
    patients = data.get("patients", [])
    print(f"👥 Loaded {len(patients)} patients")
    
    # Initialize service
    service = get_resistance_prophet_service()
    
    results = []
    
    print("\n🚀 Starting Validation Run...")
    print("-" * 60)
    print(f"{'PATIENT_ID':<15} | {'ACTUAL':<10} | {'PREDICTED':<10} | {'PROB':<6} | {'SIGNALS'}")
    print("-" * 60)
    
    tp = 0  # True Positive (Resistant correctly predicted)
    tn = 0  # True Negative (Sensitive correctly predicted)
    fp = 0  # False Positive (Sensitive predicted as Resistant)
    fn = 0  # False Negative (Resistant predicted as Sensitive)
    
    for pt in patients:
        pid = pt.get("patient_id")
        actual_status = pt.get("platinum_response")  # "sensitive" or "resistant"
        is_resistant = actual_status == "resistant"
        
        # Construct Tumor Context from mutations
        mutations = []
        for m in pt.get("mutations", []):
            mutations.append({
                "gene": m.get("gene"),
                "variant": m.get("hgvs_p"),
                "classification": "Pathogenic"  # Assume pathogenic for benchmark
            })
            
        tumor_context = {
            "somatic_mutations": mutations,
            "germline_variants": [],  # Could check BRCA here
            "biomarkers": {}
        }
        
        # Run Prediction (using new API signature)
        try:
            prediction = await service.predict_resistance(
                patient_id=pid,
                disease_type="ovarian",
                current_sae_features=None,  # Retrospective: genomic only
                baseline_sae_features=None,
                treatment_history=[{"drug": "carboplatin"}],  # Simulate prior chemo
                current_drug_class="platinum",
                mutations=mutations
            )
            
            risk_level = prediction.get("risk_level", "LOW")
            probability = prediction.get("probability", 0.0)
            
            # Define "Predicted Resistant" as HIGH or EXTREME risk
            predicted_resistant = risk_level in ["HIGH", "EXTREME"]
            
            # Confusion Matrix
            if is_resistant and predicted_resistant:
                tp += 1
                match = "✅"
            elif not is_resistant and not predicted_resistant:
                tn += 1
                match = "✅"
            elif not is_resistant and predicted_resistant:
                fp += 1
                match = "❌"
            else:  # is_resistant and not predicted_resistant
                fn += 1
                match = "❌"
            
            signals = [s.get("type", "") for s in prediction.get("signals", [])]
            
            print(f"{pid:<15} | {actual_status:<10} | {risk_level:<10} | {probability:.2f}   | {match} {signals}")
            
            results.append({
                "patient_id": pid,
                "actual": is_resistant,
                "predicted_prob": probability,
                "predicted_risk": risk_level
            })
            
        except Exception as e:
            print(f"⚠️ Error for {pid}: {e}")

    # Statistics
    total = len(results)
    accuracy = (tp + tn) / total if total > 0 else 0
    sensitivity = tp / (tp + fn) if (tp + fn) > 0 else 0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0
    
    print("\n" + "=" * 60)
    print("🏁 VALIDATION RESULTS")
    print("=" * 60)
    print(f"Total Patients: {total}")
    print(f"True Positives (Resistant detected): {tp}")
    print(f"False Negatives (Missed Resistance): {fn}")
    print(f"True Negatives (Sensitive cleared): {tn}")
    print(f"False Positives (False Alarm): {fp}")
    print("-" * 60)
    print(f"ACCURACY:    {accuracy:.1%}")
    print(f"SENSITIVITY: {sensitivity:.1%}")
    print(f"SPECIFICITY: {specificity:.1%}")
    print(f"PRECISION:   {precision:.1%}")
    print("=" * 60)

if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(run_benchmark())
