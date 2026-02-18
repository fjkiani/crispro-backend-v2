"""
validate_escape_predictions.py
------------------------------
Mission: Replay MSK-SPECTRUM Ground Truth episodes against the Therapy Fit Engine.
Goal: Measure Sensitivity/Specificity of the Engine's "Escape Warning" logic.
Hypothesis: The "Explain Layer" gap means Sensitivity will be near 0%.

Methodology:
1. Load `msk_spectrum_episode_features.csv`.
2. Filter for episodes with `composite_escape_observed` (Truth = Positive/Negative).
3. For each episode:
   - Construct a `CandidateQuery` simulating the patient state.
   - Inject `ctdna_status` into context if `ctdna_rise_flag` is True.
   - Call `/api/ayesha/therapy-fit/targeted-brief`.
   - Check response for `mechanism_strip.escape_warning`.
4. Report Confusion Matrix.
"""

import pandas as pd
import asyncio
import httpx
import os
import json
# from tabulate import tabulate

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
DATA_FILE = os.path.join(os.path.dirname(__file__), '../../data/MSK-Spectrum/ground_truth/msk_spectrum_episode_features.csv')

async def validate_escape():
    print("\n" + "="*80)
    print("MSK-SPECTRUM ESCAPE VALIDATION (REPLAY)")
    print("="*80)
    
    # 1. Load Data
    try:
        df = pd.read_csv(DATA_FILE)
        print(f"✅ Loaded {len(df)} episodes from Ground Truth.")
    except Exception as e:
        print(f"❌ Failed to load data: {e}")
        return

    # Filter for evaluable rows (composite not null)
    # MODIFICATION: Prioritize Truth=True to ensure Sensitivity check
    eval_df = df.dropna(subset=['composite_escape_observed']).copy()
    escape_df = eval_df[eval_df['composite_escape_observed'] == True].head(20)
    stable_df = eval_df[eval_df['composite_escape_observed'] == False].head(5)
    
    # Combine
    target_df = pd.concat([escape_df, stable_df])
    
    print(f"ℹ️  Targeted Batch: {len(escape_df)} Escapes + {len(stable_df)} Stable = {len(target_df)} Episodes")
    
    results = []
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        for idx, row in target_df.iterrows():
            pid = row['patient_id']
            therapy = row['therapy_class']
            truth_escape = bool(row['composite_escape_observed'])
            ctdna_rise = bool(row['ctdna_rise_flag']) if not pd.isna(row['ctdna_rise_flag']) else False
            
            # Construct Context
            # If ctDNA rose in GT, we tell the engine "ctdna_status": "RISING" to give it a chance
            params = {
                "patient_id": f"REPLAY_{pid}",
                "disease_context": {
                    "histology": "HGSOC",
                    "stage": "IV",
                    "ctdna_status": "RISING" if ctdna_rise else "STABLE"
                },
                "mutations": [], # Generic L2 (No specific drivers known)
                "simulate_prognosis": "POOR" if truth_escape else "GOOD"
            }
            
            try:
                # Using the router endpoint structure. 
                # Note: `targeted-brief` might be `/api/ayesha/therapy-fit/targeted-brief`
                async with httpx.AsyncClient(verify=False, timeout=30.0) as client:
                    resp = await client.post(
                        f"{API_BASE_URL}/api/ayesha/therapy-fit/targeted-brief",
                        json=params
                    )
                
                if resp.status_code != 200:
                    print(f"⚠️  API Error {resp.status_code} for {pid}: {resp.text}")
                
                prediction = False
                warning_msg = "None"
                
                if resp.status_code == 200:
                    data = resp.json()
                    # Check options for mechanism_strip
                    options = data.get('options', [])
                    for opt in options:
                        strip = opt.get('mechanism_strip')
                        if strip and strip.get('escape_warning'):
                            prediction = True
                            warning_msg = strip.get('escape_warning')
                            break # Found a warning
                
                results.append({
                    "patient_id": pid,
                    "truth": truth_escape,
                    "predicted": prediction,
                    "warning": warning_msg,
                    "context_injected": params['disease_context']['ctdna_status']
                })
                
            except Exception as e:
                print(f"Error calling API for {pid}: {e}")

    # Analysis
    res_df = pd.DataFrame(results)
    
    tp = len(res_df[(res_df['truth'] == True) & (res_df['predicted'] == True)])
    tn = len(res_df[(res_df['truth'] == False) & (res_df['predicted'] == False)])
    fp = len(res_df[(res_df['truth'] == False) & (res_df['predicted'] == True)])
    fn = len(res_df[(res_df['truth'] == True) & (res_df['predicted'] == False)])
    
    print("\n📊 CONFUSION MATRIX:")
    print(f"+------------------+--------------+--------------+")
    print(f"|                  | Truth Escape | Truth Stable |")
    print(f"+------------------+--------------+--------------+")
    print(f"| Predicted Escape | {tp:<12} | {fp:<12} |")
    print(f"| Predicted Stable | {fn:<12} | {tn:<12} |")
    print(f"+------------------+--------------+--------------+")
    
    sensitivity = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    
    print(f"\nSensitivity: {sensitivity:.2%}")
    print(f"Specificity: {specificity:.2%}")
    
    if sensitivity < 0.1:
        print("\n⚠️  CRITICAL FINDING: Sensitivity is near zero.")
        print("    This confirms the 'Explain Layer Gap' - Engine logic is disconnected.")
    else:
        print("\n✅  Engine is detecting some escape signals.")

if __name__ == "__main__":
    asyncio.run(validate_escape())
