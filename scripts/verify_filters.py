import sys
import os
import asyncio
from typing import List

# Add project root to path
sys.path.append(os.getcwd())

from api.routers.ayesha_trials.routes import search_ayesha_trials
from api.routers.ayesha_trials.schemas import AyeshaTrialSearchRequest

# Mock settings/env if needed
os.environ["OPENAI_API_KEY"] = "sk-mock" # Not used for discovery
os.environ["COHERE_API_KEY"] = "mock"

async def verify_filters():
    print("🧪 Starting Filter Verification...")
    
    # Test 1: Location Filter (NY)
    print("\n--- Test 1: Location Filter (NY) ---")
    req_ny = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY",
        max_results=50
    )
    
    try:
        resp_ny = await search_ayesha_trials(req_ny)
        trials_ny = resp_ny.trials
        print(f"👉 Found {len(trials_ny)} trials for NY.")
        
        failures = []
        for t in trials_ny:
            locs = t.get("locations", [])
            states = [l.get("state", "") for l in locs]
            has_ny = any(s in ["NY", "NJ", "CT", "New York", "New Jersey", "Connecticut"] for s in states)
            if not has_ny:
                failures.append(f"{t['nct_id']} (States: {states})")
                
        if failures:
            print(f"❌ NY Filter FAILED: {len(failures)} trials have no NY site.")
            for f in failures[:5]: print(f"  - {f}")
        else:
            print("✅ NY Filter PASSED.")
            
    except Exception as e:
        print(f"❌ NY Filter Crashed: {e}")

    # Test 2: Treatment Line (First-line)
    print("\n--- Test 2: Treatment Line (First-line) ---")
    req_1l = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY", # Keep NY to limit scope
        treatment_line="First-line",
        max_results=20
    )
    
    try:
        resp_1l = await search_ayesha_trials(req_1l)
        trials_1l = resp_1l.trials
        print(f"👉 Found {len(trials_1l)} trials for First-line.")
        
        failures_1l = []
        for t in trials_1l:
            txt = (t.get("title", "") + " " + t.get("conditions", "")).lower()
            # Simple check
            if not any(x in txt for x in ["primary", "newly diagnosed", "untreated", "first-line", "1l"]):
                # Might be false positive failure if logic is complex, but check anyway
                failures_1l.append(f"{t['nct_id']}: {t['title']}")
                
        if failures_1l:
            print(f"⚠️ First-line filter flagged {len(failures_1l)} potential mismatches (Manual check needed).")
            for f in failures_1l[:3]: print(f"  - {f}")
        else:
            print("✅ First-line Filter PASSED.")

    except Exception as e:
        print(f"❌ First-line Filter Crashed: {e}")

    # Test 3: Treatment Line (Second-line+)
    print("\n--- Test 3: Treatment Line (Second-line+) ---")
    req_2l = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY",
        treatment_line="Second-line+",
        max_results=20
    )
    
    try:
        resp_2l = await search_ayesha_trials(req_2l)
        trials_2l = resp_2l.trials
        print(f"👉 Found {len(trials_2l)} trials for Second-line+.")
        
        # Check integrity
        if len(trials_2l) > 0:
            print("✅ Second-line+ Filter returned results.")
        else:
            print("⚠️ Second-line+ returned 0 results (might be strict filtering or data issue).")
            
    except Exception as e:
        print(f"❌ Second-line Filter Crashed: {e}")


if __name__ == "__main__":
    asyncio.run(verify_filters())
