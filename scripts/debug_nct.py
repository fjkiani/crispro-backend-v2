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

async def debug_text():
    print("🔍 DEBUG: Inspecting NCT05445778 Text\n")
    
    # Force include by ID if possible, or just search NY (it was in NY results)
    req = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY",
        max_results=50 
    )
    
    try:
        resp = await search_ayesha_trials(req)
        trials = resp.trials
        
        target = None
        for t in trials:
            if t["nct_id"] == "NCT05445778":
                target = t
                break
        
        if target:
            print(f"TITLE: {target.get('title')}")
            print(f"CONDITIONS: {target.get('conditions')}")
            print(f"SUMMARY: {target.get('summary')}")
            print(f"CRITERIA: {target.get('inclusion_criteria')}")
            
            # Test regex directly
            text = (
                (target.get("title") or "") + " " + 
                (target.get("conditions") or "") + " " + 
                (target.get("inclusion_criteria") or "") + " " +
                (target.get("summary") or "")
            ).lower()
            
            import re
            patterns = [
                r"folr1[- ]positive",
                r"folate receptor[- ]alpha[- ]positive",
                r"fra[- ]positive",
                r"expressing folr1",
                r"high folr1"
            ]
            
            print("\n--- Regex Check ---")
            for p in patterns:
                match = re.search(p, text)
                print(f"Pattern '{p}': {'✅ MATCH' if match else '❌ NO MATCH'}")

        else:
            print("❌ Trial not found in search results.")

    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    asyncio.run(debug_text())
