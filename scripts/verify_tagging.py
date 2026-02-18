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

async def verify_tagging():
    print("🏷️ VERIFY: Phase 3 Auditable Tagging\n")
    
    req = AyeshaTrialSearchRequest(
        stage="IVB",
        germline_status="negative",
        location_state="NY",
        max_results=50
    )
    
    try:
        resp = await search_ayesha_trials(req)
        trials = resp.trials
        print(f"Fetched {len(trials)} trials.\n")
        
        # Check specific known trials
        targets = {
            "NCT05445778": {"name": "Mirvetuximab (MIRASOL)", "expect": ["requires_folr1"]},
            "NCT06234423": {"name": "CUSP06 (Platinum Resistant)", "expect": ["requires_platinum_resistant"]},
            "NCT02502266": {"name": "Cediranib/Olaparib", "expect": ["requires_platinum_resistant"]}, # Title mentions "Platinum-Resistant"
            "NCT06315491": {"name": "CBX 12", "expect": ["requires_platinum_resistant"]}
        }

        found_count = 0
        for t in trials:
            nct = t.get("nct_id")
            if nct in targets:
                found_count += 1
                info = targets[nct]
                reqs = t.get("eligibility_requirements", {})
                
                print(f"👉 {nct} ({info['name']})")
                print(f"   Tags: {json.dumps(reqs, indent=2)}")
                
                # Validation
                failed = False
                for exp in info["expect"]:
                    if not reqs.get(exp):
                        print(f"   ❌ MISSING EXPECTED TAG: {exp}")
                        failed = True
                
                if not failed:
                    print("   ✅ Validated.")
                print("-" * 40)

        if found_count == 0:
            print("⚠️ No target trials found in search results. Check filters or fetch limit.")

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    asyncio.run(verify_tagging())
