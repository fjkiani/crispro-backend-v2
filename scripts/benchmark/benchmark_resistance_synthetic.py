#!/usr/bin/env python3
"""
Tier 2 Validation: Synthetic Mechanism Calibration
Goal: Validate that Resistance Prophet correctly interprets key molecular mechanisms when they are present.
Method: Inject synthetic mutations representing known resistance/sensitivity drivers and verify risk scores.

Scenarios:
1. BRCA1 Pathogenic (Baseline Sensitivity) -> Expect Low Risk (Sensitive to PARP)
2. BRCA1 + 53BP1 Loss (Restored HR) -> Expect High Risk (Resistance to PARP)
3. RAD51C Pathogenic (HRD) -> Expect Low Risk (Sensitive to PARP)
4. CCNE1 Amplification (Replication Stress/HR Proficient) -> Expect High Risk (Resistance)
"""

import os
import sys
import asyncio
import json

# Add parent directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../'))

from api.services.resistance_prophet_service import get_resistance_prophet_service

async def run_synthetic_benchmark():
    service = get_resistance_prophet_service()
    
    scenarios = [
        {
            "name": "BRCA1 Pathogenic (Standard Sensitive)",
            "mutations": [
                {"gene": "BRCA1", "variant": "p.C61G", "classification": "Pathogenic"},
                {"gene": "TP53", "variant": "p.R273H", "classification": "Pathogenic"}
            ],
            "expected_risk": ["LOW", "MODERATE"],
            "expected_trend": "baseline"
        },
        {
            "name": "BRCA1 + 53BP1 Loss (Resistance Mechanism)",
            "mutations": [
                {"gene": "BRCA1", "variant": "p.C61G", "classification": "Pathogenic"},
                {"gene": "TP53", "variant": "p.R273H", "classification": "Pathogenic"},
                {"gene": "TP53BP1", "variant": "p.Q123*", "classification": "Pathogenic"} # Truncation
            ],
            "expected_risk": ["HIGH", "EXTREME"],
            "expected_trend": "increase" # relative to baseline
        },
        {
            "name": "RAD51C Pathogenic (HRD/Sensitive)",
            "mutations": [
                {"gene": "RAD51C", "variant": "p.R258*", "classification": "Pathogenic"},
                {"gene": "TP53", "variant": "p.R273H", "classification": "Pathogenic"}
            ],
            "expected_risk": ["LOW", "MODERATE"],
            "expected_trend": "baseline" # similar to BRCA
        },
        {
            "name": "CCNE1 Amplification (Primary Resistance)",
            "mutations": [
                 {"gene": "TP53", "variant": "p.R273H", "classification": "Pathogenic"}
            ],
            # Note: The service might need CNV data passed differently, 
            # or we simulate it via a "mutation" entry if the logic supports it.
            # Assuming the service checks gene lists for CCNE1.
            "cnv": [{"gene": "CCNE1", "type": "amplification"}], 
            "expected_risk": ["HIGH", "EXTREME"],
            "expected_trend": "high"
        }
    ]
    
    print("\n🚀 Starting Synthetic Mechanism Validation...")
    print("-" * 100)
    print(f"{'SCENARIO':<40} | {'PROB':<6} | {'RISK':<10} | {'RESULT'}")
    print("-" * 100)
    
    baseline_prob = 0.0
    
    for i, scenario in enumerate(scenarios):
        # Prepare input
        mutations = scenario["mutations"]
        # Basic context
        patient_id = f"SYNTHETIC_{i}"
        
        # Inject CNV into mutations if supported by simple logic, 
        # otherwise we might need to update the service to accept CNV explicitly.
        # For now, let's assume the service looks at gene names in mutations for "amplification" logic 
        # OR we pass it as a mutation with "Amplification" variant which is common hack.
        if "cnv" in scenario:
            for c in scenario["cnv"]:
                mutations.append({
                    "gene": c["gene"], 
                    "variant": "Amplification", 
                    "classification": "Pathogenic"
                })
        
        try:
            print(f"DEBUG: Calling predict_resistance for {patient_id}")
            prediction = await service.predict_resistance(
                patient_id=patient_id,
                disease_type="ovarian",
                current_sae_features=None,
                baseline_sae_features=None,
                treatment_history=[{"drug": "carboplatin"}], # Prior chemo
                current_drug_class="parp_inhibitor", # Starting PARP
                mutations=mutations
            )
            print(f"DEBUG: Result for {patient_id}: {type(prediction)} {prediction}")
            
            if prediction is None:
                print(f"❌ Result is None! Skipping {patient_id}")
                continue
                
            prob = prediction.get("probability", 0.0)
            risk = prediction.get("risk_level", "LOW")
            
            # Validation Logic
            passed = False
            msg = ""
            
            if scenario["expected_trend"] == "baseline":
                baseline_prob = prob
                if risk in scenario["expected_risk"]:
                    passed = True
                else:
                    msg = f"Expected {scenario['expected_risk']}, got {risk}"
                    
            elif scenario["expected_trend"] == "increase":
                if prob > baseline_prob + 0.1: # Significant increase
                    passed = True
                    msg = f"(+{prob-baseline_prob:.2f} vs baseline)"
                else:
                    msg = f"Prob {prob:.2f} not > baseline {baseline_prob:.2f}"
                    
            elif scenario["expected_trend"] == "high":
                if risk in scenario["expected_risk"]:
                    passed = True
                else:
                    msg = f"Expected {scenario['expected_risk']}, got {risk}"

            status = "✅ PASS" if passed else "❌ FAIL"
            print(f"{scenario['name']:<40} | {prob:.2f}   | {risk:<10} | {status} {msg}")
            
        except Exception as e:
            print(f"{scenario['name']:<40} | ERROR  | {str(e)}")

    print("-" * 100)
    print("Done.")

if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(run_synthetic_benchmark())
