
import asyncio
import httpx
import sys

API_URL = "http://localhost:8000/api/ayesha/therapy-fit/bundle"

async def verify_bundle():
    print(f"Calling BUNDLE Endpoint: {API_URL}")
    async with httpx.AsyncClient(timeout=30.0) as client:
        # TEST 1: Baseline (Check Bands)
        print("\n--- TEST 1: Baseline (L2A_HRDhi_TMBhi) ---")
        try:
            resp = await client.post(API_URL, params={"level": "l2", "scenario_id": "L2A_HRDhi_TMBhi"})
            if resp.status_code != 200:
                print(f"❌ API Error: {resp.status_code} - {resp.text}")
                return

            data = resp.json()
            l2 = data.get("levels", {}).get("L2", {})
            drugs = l2.get("efficacy", {}).get("drugs", [])
            print(f"Drugs Found: {len(drugs)}")
            
            bands = sum(1 for d in drugs if d.get("clinical_band"))
            if bands > 0:
                print(f"✅ Clinical Bands CONFIRMED ({bands}/{len(drugs)}).")
            else:
                print("❌ Clinical Bands MISSING.")
        except Exception as e:
            print(f"❌ Test 1 Failed: {e}")

        # TEST 2: Resistance Override (Check Warning)
        print("\n--- TEST 2: Resistance Override (ctdna_status_override='RISING') ---")
        try:
            resp = await client.post(API_URL, params={
                "level": "l2", 
                "scenario_id": "L2A_HRDhi_TMBhi",
                "ctdna_status_override": "RISING"
            })
            if resp.status_code != 200:
                print(f"❌ API Error: {resp.status_code} - {resp.text}")
                return

            data = resp.json()
            drugs = data.get("levels", {}).get("L2", {}).get("efficacy", {}).get("drugs", [])
            
            warnings = 0
            for d in drugs:
                strip = d.get("mechanism_strip")
                warning = strip.get("escape_warning") if strip else None
                if warning and ("High probability" in warning or "RISING" in warning):
                    print(f" - {d.get('name')}: WARNING FOUND: {warning}")
                    warnings += 1
            
            if warnings > 0:
                print(f"✅ Resistance Wiring CONFIRMED via Router Hook ({warnings} warnings).")
            else:
                print("❌ Resistance Wiring FAILED via Router Hook (No warnings).")
                
        except Exception as e:
            print(f"❌ Test 2 Failed: {e}")

if __name__ == "__main__":
    asyncio.run(verify_bundle())
