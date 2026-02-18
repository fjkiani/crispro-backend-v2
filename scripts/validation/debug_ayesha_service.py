
import asyncio
import os
import sys
import logging

# Setup Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Ensure project root
sys.path.append(os.getcwd())

from api.services.ayesha_fit.service import run_therapy_fit_analysis
from api.services.ayesha_fit.builder import build_profile_for_level

async def debug_service():
    print("Debugging run_therapy_fit_analysis...")
    
    # 1. Build Profile (S1)
    try:
        profile = build_profile_for_level("l2", scenario_id="L2A_HRDhi_TMBhi")
        print(f"Profile Built. Histology: {profile.get('disease')}, Mutations: {len(profile.get('molecular_profile', {}).get('mutations', []))}")
    except Exception as e:
        print(f"Profile Build Failed: {e}")
        return

    # 2. Run Analysis
    try:
        # Direct call
        result = await run_therapy_fit_analysis(profile, "L2", is_preview=True)
        
        drugs = result.get("drugs", [])
        print(f"\nAnalysis Complete. Result Keys: {result.keys()}")
        print(f"Drugs Found: {len(drugs)}")
        
        if len(drugs) > 0:
            print("Top Drug:", drugs[0].get("name"))
            print("Band:", drugs[0].get("clinical_band"))
            print("Mechanism Strip:", drugs[0].get("mechanism_strip"))
        else:
            print("❌ No drugs returned! Checking inputs...")
            print("Inputs Used:", result.get("mutations_used"), result.get("tumor_context_used"))
            
    except Exception as e:
        print(f"❌ Analysis Logic Failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(debug_service())
