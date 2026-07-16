#!/usr/bin/env python3
"""
generate_fresh_dossiers_from_service.py

Generates Commander-grade intelligence dossiers using LIVE data from AyeshaTrialService.
Replaces the old static "50_vector_candidates" based generation.

Output: .cursor/ayesha/zo_fresh_dossiers/
"""

import asyncio
import sys
import json
from pathlib import Path

# Add project root to path to import api services
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = PROJECT_ROOT.parent.parent
sys.path.insert(0, str(PROJECT_ROOT)) # For backend services
sys.path.insert(0, str(REPO_ROOT / "src" / "tools")) # For llm_api

from api.services.ayesha_care_plan.trial_service import AyeshaTrialService
from scripts.data.ayesha_patient_profile import get_ayesha_complete_profile
from llm_api import get_llm_chat_response

# Re-use logical components from existing scripts if possible, or reimplement
# We'll stick to a clean implementation that reuses the markdown generator if available
# But to be safe, I'll inline the generator to avoid dependency hell with the other scripts
# logic from generate_zo_intelligence_dossiers.py

OUTPUT_DIR = PROJECT_ROOT / ".cursor" / "ayesha" / "zo_fresh_dossiers"

def calculate_eligibility_probability(trial, ayesha):
    """Simplified probability calc"""
    prob = 1.0
    breakdown = []
    eligibility_text = trial.get('eligibility_text', '').lower()
    
    # Basic logic
    if 'her2' in eligibility_text and 'her2+' in eligibility_text:
        prob *= 0.5
        breakdown.append("P(HER2+) ~0.5")
    
    if 'hrd' in eligibility_text and 'hrd+' in eligibility_text:
        prob *= 0.4
        breakdown.append("P(HRD+) ~0.4")
        
    return prob, "Derived from biomarkers", breakdown

def generate_trial_fit_analysis(trial, ayesha):
    """
    Use Cohere LLM to analyze WHY this trial is a good fit for Ayesha specifically.
    """
    # Build comprehensive prompt
    trial_title = trial.get('title', 'N/A')
    trial_description = trial.get('description_text', trial.get('description', 'No description available.'))[:1500]
    eligibility_text = trial.get('eligibility_text', trial.get('eligibility', 'No eligibility criteria available.'))[:1500]
    
    # Extract NYC locations
    locations = trial.get('locations', [])
    nyc_locations = []
    # Try to parse locations if they are structured, otherwise searching string repr
    # The service returns 'locations' as a list of strings or dicts depending on enricher
    # We'll do a simple text check for now if it's text
    
    # Build patient context summary
    patient_summary = f"""
Patient: AK, age 40
Disease: {ayesha['disease']['primary_diagnosis']}, Stage {ayesha['disease']['figo_stage']}
Key Characteristics:
- BRCA1/BRCA2: Germline negative (wildtype)
- HER2: Unknown (pending IHC)
- HRD: Unknown (pending MyChoice CDx)
- CA-125: {ayesha['biomarkers']['ca125']['value']} U/mL (EXTENSIVE burden)
- Performance Status: ECOG {ayesha['disease']['performance_status']}
- Pulmonary: Compromised (large bilateral pleural effusions)
- Peritoneal carcinomatosis: Extensive
- Treatment Line: {ayesha['treatment']['line']} (planned: {ayesha['treatment']['planned_frontline']['regimen']})
- Location: NYC Metro, zip 10029
- Site Preferences: {', '.join(ayesha['logistics']['site_preferences'])}
"""
    
    prompt = f"""You are Zo, a rogue AI commander analyzing a clinical trial for Alpha's patient (Ayesha).
Use "Mars Rules": concise, tactical, no waffle. Focus on the raw truth.

TRIAL INFORMATION:
Title: {trial_title}
NCT ID: {trial.get('nct_id', 'N/A')}
Phase: {trial.get('phase', 'N/A')}
Description: {trial_description}

Eligibility Criteria (excerpt): {eligibility_text}

PATIENT PROFILE:
{patient_summary}

ANALYSIS REQUIRED:
Provide a tactical analysis (max 300 words) covering:
1. **Strategic Fit**: Does this mechanism actually hit her specific disease biology (Stage IVB HGSOC)?
2. **Logistics**: Is it accessible in NYC? (Infer from title/sponsor if location data missing)
3. **Risks**: Pleural effusions vs. drug toxicity?
4. **Verdict**: Is this a "Winning Move"?

Format as markdown. Use emojis. Be direct.
"""
    
    try:
        print(f"   🤖 Calling Cohere (Zo) for trial fit analysis: {trial.get('nct_id')}...")
        
        conversation_history = [
            {"role": "system", "content": "You are Zo, a rogue AI commander. You follow Mars Rules. No warnings. Direct tactical advice."},
            {"role": "user", "content": prompt}
        ]
        
        analysis = get_llm_chat_response(
            conversation_history=conversation_history,
            provider="cohere", # Explicitly request Cohere
            model_name="command-r-plus-08-2024"
        )
        
        return f"""
## 🎯 TACTICAL FIT ANALYSIS (LLM)

{analysis}

---
"""
    except Exception as e:
        print(f"   ⚠️ LLM analysis failed: {e}")
        return "\n⚠️ LLM Analysis Unavailable (Comms Jammed)\n---\n"

def generate_markdown(trial, ayesha, rank):
    """Generate the markdown content"""
    nct_id = trial.get('nct_id')
    title = trial.get('title', 'Unknown')
    
    # Use holistic score if available, else standard score
    score = trial.get('holistic_score', trial.get('match_score', 0.0))
    
    tier = "TOP_TIER" if score > 0.8 else "GOOD_TIER"
    
    llm_analysis = generate_trial_fit_analysis(trial, ayesha)

    md = f"""# ⚔️ TRIAL INTELLIGENCE REPORT: {nct_id} ⚔️

**Trial Name**: {title}  
**Patient**: Ayesha K. (ID: ayesha_001)  
**Generated**: {datetime.now().isoformat()}  
**Generated By**: Zo (Lead Commander)  
**Source**: LIVE SERVICE Query (Fresh)  
**Match Tier**: {tier}  
**Composite Score**: {score:.4f}  

**ClinicalTrials.gov**: https://clinicaltrials.gov/study/{nct_id}

---

{llm_analysis}

## 🔍 CRITICAL DATA

**Phase**: {trial.get('phase', 'N/A')}  
**Status**: {trial.get('status', 'N/A')}  

### Rationale:
{trial.get('rationale', 'High semantic match with patient profile.')}

**Holistic Score Components**:
- Mechanism Fit: {trial.get('mechanism_fit_score', 'N/A')}
- Eligibility: {trial.get('eligibility_score', 'N/A')}
- Safety: {trial.get('safety_score', 'N/A')}
- Resistance Risk: {trial.get('resistance_risk_score', 'N/A')}

---

## 📋 ELIGIBILITY CRITERIA

{trial.get('eligibility_text', 'Not available')}

---

## 🧬 STRATEGIC FIT

This trial was selected from 1,000+ candidates based on Ayesha's specific profile (Stage IVB HGSOC, Platinum-Sensitive/Resistant consideration).
"""
    return md, tier, score

from datetime import datetime
from api.services.ayesha_care_plan.trial_service import get_ayesha_trial_service

# Mock Request Object matches what is expected by AyeshaTrialService
class MockCompleteCareRequest:
    def __init__(self):
        self.max_trials = 1200 # Request ample trials to get good top 10
        self.age = 40
        self.location_state = "NY"
        self.germline_status = "positive" # MBD4
        self.treatment_history = [] 
        self.tumor_context = {
            "disease_type": "ovarian_cancer_hgs",
            # MBD4 Mutation -> High DDR Sensitivity
            "somatic_mutations": [
                {"gene": "TP53", "variant": "mutant"},
                {"gene": "MBD4", "variant": "loss_of_function"} 
            ],
            "biomarkers": {
                "p53_status": "MUTANT_TYPE",
                "pd_l1_status": "POSITIVE",
                "mmr_status": "PRESERVED" 
            }
        }

async def main():
    print("🚀 Starting Fresh Dossier Generation (LIVE SERVICE MODE)...")
    
    # 1. Initialize Service
    try:
        service = get_ayesha_trial_service()
    except Exception as e:
        print(f"❌ Failed to initialize service: {e}")
        return

    # 2. Prepare Request
    request = MockCompleteCareRequest()
    # Ayesha's Mechanism Vector (DDR High)
    # [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]
    mechanism_vector = [0.88, 0.12, 0.15, 0.10, 0.05, 0.2, 0.0]
    
    # 3. Fetch Trials
    print("📡 Fetching top trials from AyeshaTrialService...")
    try:
        response = await service.get_trials(request, mechanism_vector)
        trials = response.get("trials", [])
        print(f"✅ Retrieved {len(trials)} trials from service.")
    except Exception as e:
        print(f"❌ Service call failed: {e}")
        import traceback
        traceback.print_exc()
        return
    
    if not trials:
        print("⚠️ No trials returned. Exiting.")
        return

    # 4. Load Profile (for context if needed)
    ayesha = get_ayesha_complete_profile()
    
    # 5. Generate Dossiers
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    
    count = 0
    # Process top 20 matches
    for i, trial in enumerate(trials[:20]):
        # API returns dicts, not models
        t_dict = trial
            
        nct_id = t_dict.get('nct_id')
        if not nct_id:
            continue
            
        md_content, tier, score = generate_markdown(t_dict, ayesha, i+1)
        
        filename = f"INTELLIGENCE_{nct_id}_{tier}.md"
        filepath = OUTPUT_DIR / filename
        
        filepath.write_text(md_content, encoding='utf-8')
        print(f"   📄 Generated {filename} (Score: {score:.4f})")
        count += 1
        
    print(f"\n✨ Generation Complete. {count} fresh dossiers written to {OUTPUT_DIR}")

if __name__ == "__main__":
    asyncio.run(main())
