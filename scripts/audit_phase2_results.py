import sys
import os
import asyncio
import json

# Add project root to path
sys.path.append(os.getcwd())

from api.routers.ayesha_trials.routes import search_ayesha_trials
from api.routers.ayesha_trials.schemas import AyeshaTrialSearchRequest

# Mock settings/env if needed
os.environ["OPENAI_API_KEY"] = "sk-mock" 
os.environ["COHERE_API_KEY"] = "mock"

async def audit_results():
    print("🔍 AUDIT: Phase 2 Results (Data Dump)\n")
    
    # Audit 1: NY Locations
    print("--- 1. NY Location Audit (Checking if truly in NY) ---")
    req_ny = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY",
        max_results=50
    )
    
    try:
        resp_ny = await search_ayesha_trials(req_ny)
        trials = resp_ny.trials
        print(f"Count: {len(trials)}")
        for i, t in enumerate(trials):
            locs = t.get("locations", [])
            ny_sites = []
            for l in locs:
                st = l.get("state", "")
                if st and any(s in st for s in ["NY", "NJ", "CT", "New York", "New Jersey", "Connecticut"]):
                    ny_sites.append(f"{l.get('facility', 'Unknown')} ({st})")
            
            print(f"[{i+1}] {t['nct_id']}: {t['title'][:60]}...")
            print(f"    Sites: {', '.join(ny_sites[:3])}...")
            
    except Exception as e:
        print(f"❌ Error: {e}")

    # Audit 2: First-line Bucket
    print("\n--- 2. First-line Bucket Audit (Checking for leakage) ---")
    req_1l = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY", 
        treatment_line="First-line",
        max_results=20
    )
    
    try:
        resp_1l = await search_ayesha_trials(req_1l)
        trials = resp_1l.trials
        print(f"Count: {len(trials)}")
        for i, t in enumerate(trials):
            txt = (t.get("title", "") + " " + t.get("conditions", "")).lower()
            phase = t.get("phase", "")
            print(f"[{i+1}] {t['nct_id']} ({phase}): {t['title']}")
            # Check for suspicious keywords
            if any(x in txt for x in ["recurrent", "relapsed", "refractory", "platinum-resistant"]):
                 print(f"    ⚠️ INACTIVE/SUSPICIOUS? {txt[:100]}...")
            else:
                 print(f"    ✅ Appears clean.")

    except Exception as e:
        print(f"❌ Error: {e}")

    # Audit 3: Second-line+ Bucket
    print("\n--- 3. Second-line+ Bucket Audit ---")
    req_2l = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY",
        treatment_line="Second-line+",
        max_results=20
    )
    
    try:
        resp_2l = await search_ayesha_trials(req_2l)
        trials = resp_2l.trials
        print(f"Count: {len(trials)}")
        for i, t in enumerate(trials):
            txt = (t.get("title", "") + " " + t.get("conditions", "")).lower()
            phase = t.get("phase", "")
            print(f"[{i+1}] {t['nct_id']} ({phase}): {t['title']}")

    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    asyncio.run(audit_results())
