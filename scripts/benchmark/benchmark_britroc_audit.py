#!/usr/bin/env python3
"""
Tier 3 Comparison Audit: BriTROC-1 Longitudinal
Goal: Detailed audit of Resistance Evolution (T0 vs T1).
Output: CSV with per-patient, per-timepoint telemetry.
"""

import os
import sys
import asyncio
import csv
from collections import defaultdict
from datetime import datetime

# Add parent directory to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../'))

from api.services.resistance_prophet_service import get_resistance_prophet_service

# Paths
DATA_DIR = os.path.join(os.path.dirname(__file__), '../../data/britoc/OC/source_data')
SNV_FILE = os.path.join(DATA_DIR, 'figure_2.tsv')
CNV_FILE = os.path.join(DATA_DIR, 'figure_S25.tsv')
OUTPUT_CSV = os.path.join(os.path.dirname(__file__), 'britroc_validation_audit.csv')

# Configuration
CNV_AMPLIFICATION_THRESHOLD = 4.0

async def run_audit():
    service = get_resistance_prophet_service()
    
    # 1. Load Data (Same logic as before, but ensure careful parsing)
    patients = defaultdict(lambda: {
        "baseline_genes": set(), 
        "relapse_genes": set(),
        "outcome": "Unknown"
    })
    
    # SNV
    try:
        with open(SNV_FILE, 'r') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                pid_raw = row['britroc_number']
                pid = f"BRITROC-{pid_raw}" if not pid_raw.startswith("BRITROC") else pid_raw
                patients[pid]["outcome"] = row['pt_sensitivity_at_reg']
                g = row['gene_list']
                v = row['variant_type']
                
                if v == "shared mutation":
                    patients[pid]["baseline_genes"].add(g)
                    patients[pid]["relapse_genes"].add(g)
                elif v == "acquired mutation":
                    patients[pid]["relapse_genes"].add(g)
                elif v == "lost mutation":
                    patients[pid]["baseline_genes"].add(g)
    except FileNotFoundError:
        print("❌ SNV File Missing")
        return

    # CNV
    try:
        with open(CNV_FILE, 'r') as f:
            reader = csv.DictReader(f, delimiter='\t')
            for row in reader:
                pid = row['PATIENT_ID']
                gene = row['gene']
                try:
                    if float(row['arx']) >= CNV_AMPLIFICATION_THRESHOLD:
                        patients[pid]["baseline_genes"].add(gene)
                    if float(row['rlps']) >= CNV_AMPLIFICATION_THRESHOLD:
                        patients[pid]["relapse_genes"].add(gene)
                except: pass
    except FileNotFoundError:
        print("⚠️ CNV File Missing (Proceeding with SNV only)")

    # 2. Execution & Audit Log
    results = []
    
    print(f"🚀 Auditing {len(patients)} patients...")
    
    for pid, data in patients.items():
        outcome = data["outcome"]
        if "resistant" not in outcome.lower() and "sensitive" not in outcome.lower():
            continue

        # Run T0
        t0_genes = [{"gene": g, "variant": "Detected"} for g in data["baseline_genes"]]
        pred_t0 = await service.predict_resistance(
            patient_id=f"{pid}_T0",
            disease_type="ovarian",
            current_sae_features=None,
            baseline_sae_features=None,
            treatment_history=[], 
            current_drug_class="platinum",
            mutations=t0_genes,
            return_object=True # Use raw object for better inspection
        )
        
        # Run T1
        t1_genes = [{"gene": g, "variant": "Detected"} for g in data["relapse_genes"]]
        pred_t1 = await service.predict_resistance(
            patient_id=f"{pid}_T1",
            disease_type="ovarian",
            current_sae_features=None,
            baseline_sae_features=None,
            treatment_history=[{"drug": "carboplatin"}],
            current_drug_class="parp_inhibitor",
            mutations=t1_genes,
            return_object=True
        )
        
        # Extract Telemetry
        def extract_telemetry(pred):
            if not pred: return 0.0, "UNKNOWN", [], [], "unknown", []
            
            # Handle Dict (Legacy Shim) vs Object
            if isinstance(pred, dict):
                # Legacy keys are camelCase locally? Check shim.py
                # Usually keys are lower_case internal or CamelCase export.
                # Let's handle generic access
                prob = pred.get("probability", 0.0)
                risk = pred.get("risk_level", pred.get("riskLevel", "UNKNOWN"))
                
                signals = pred.get("signals_detected", pred.get("signalsDetected", []))
                # Signals might be dicts or objects
                sigs = []
                drivers = []
                for s in signals:
                    if isinstance(s, dict):
                        stype = s.get("signal_type", s.get("signalType", "UNKNOWN"))
                        sigs.append(stype)
                        prov = s.get("provenance", {})
                        if prov.get("detected_genes"):
                             drivers.extend([dg["gene"] for dg in prov["detected_genes"]])
                    else:
                        sigs.append(s.signal_type.value)
                        if s.provenance.get("detected_genes"):
                             drivers.extend([dg["gene"] for dg in s.provenance["detected_genes"]])
                             
                warns = pred.get("warnings", [])
                bl_src = pred.get("baseline_source", pred.get("baselineSource", "unknown"))
                return prob, risk, sigs, drivers, bl_src, warns
                
            else:
                # Object
                sigs = [s.signal_type.value for s in pred.signals_detected]
                drivers = []
                for s in pred.signals_detected:
                    if s.provenance.get("detected_genes"):
                        drivers.extend([dg["gene"] for dg in s.provenance["detected_genes"]])
                return pred.probability, pred.risk_level.value, sigs, drivers, pred.baseline_source, pred.warnings

        prob_t0, risk_t0, sigs_t0, drivers_t0, bl_t0, warn_t0 = extract_telemetry(pred_t0)
        prob_t1, risk_t1, sigs_t1, drivers_t1, bl_t1, warn_t1 = extract_telemetry(pred_t1)
        
        delta = prob_t1 - prob_t0
        
        results.append({
            "patient_id": pid,
            "outcome": outcome,
            "t0_prob": prob_t0,
            "t0_risk": risk_t0,
            "t0_drivers": ";".join(drivers_t0),
            "t1_prob": prob_t1,
            "t1_risk": risk_t1,
            "t1_drivers": ";".join(drivers_t1),
            "delta": delta,
            "warnings_t1": ";".join(warn_t1)
        })

    # 3. Export CSV
    with open(OUTPUT_CSV, 'w', newline='') as csvfile:
        fieldnames = ["patient_id", "outcome", "t0_prob", "t0_risk", "t0_drivers", 
                      "t1_prob", "t1_risk", "t1_drivers", "delta", "warnings_t1"]
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)
        
    print(f"✅ Audit CSV exported to: {OUTPUT_CSV}")

    # 4. Confusion Matrix (T1 Analysis)
    print("\n--- CONFUSION MATRIX (T1 Probability > 0.60) ---")
    threshold = 0.60
    tp, fp, tn, fn = 0, 0, 0, 0
    
    for r in results:
        is_resistant = "resistant" in r["outcome"].lower()
        pred_resistant = r["t1_prob"] > threshold
        
        if is_resistant and pred_resistant: tp += 1
        elif not is_resistant and pred_resistant: fp += 1
        elif not is_resistant and not pred_resistant: tn += 1
        elif is_resistant and not pred_resistant: fn += 1

    total = tp + fp + tn + fn
    accuracy = (tp + tn) / total if total else 0
    sensitivity = tp / (tp + fn) if (tp + fn) else 0
    specificity = tn / (tn + fp) if (tn + fp) else 0
    ppv = tp / (tp + fp) if (tp + fp) else 0
    npv = tn / (tn + fn) if (tn + fn) else 0

    print(f"Total: {total}")
    print(f"TP: {tp} | FP: {fp}")
    print(f"FN: {fn} | TN: {tn}")
    print("-" * 30)
    print(f"Accuracy:    {accuracy:.1%}")
    print(f"Sensitivity: {sensitivity:.1%}")
    print(f"Specificity: {specificity:.1%}")
    print(f"PPV:         {ppv:.1%}")
    print(f"NPV:         {npv:.1%}")

if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(run_audit())
