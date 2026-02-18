
import asyncio
import httpx
import json
import os
import sys
from typing import Any, Dict, List

# Add project root to path
sys.path.append(os.getcwd())

from api.services.ayesha_care_plan.schemas import CompleteCareV2Request

# Mock Profile based on AYESHA_11_17_25_PROFILE
AYESHA_PROFILE = {
    "ca125_value": 35.0,  # Rising trend
    "stage": "IVB",
    "treatment_line": "second-line", # Recurrence
    "disease": "ovarian_cancer_hgs",
    "treatment_history": [
        {"drug": "paclitaxel", "response": "PR", "date": "2024-01-01"},
        {"drug": "carboplatin", "response": "PR", "date": "2024-01-01"}
    ],
    "germline_status": "positive",
    "has_ascites": True,
    "has_peritoneal_disease": True,
    "patient_age": 58,
    "autoimmune_history": ["mild_psoriasis"],
    "tumor_context": {
        "hrd_score": 58, # High
        "tmb": 5.2,
        "p53_status": "Mutated",
        "somatic_mutations": [
            {"gene": "TP53", "variant": "R248W", "protein_change": "p.Arg248Trp", "classification": "pathogenic"},
            {"gene": "KRAS", "variant": "G12D", "protein_change": "p.Gly12Asp", "classification": "pathogenic"}, # Resistance driver
            {"gene": "BRCA1", "variant": "185delAG", "protein_change": "p.Leu62fs", "classification": "pathogenic"} # Reversion potential?
        ]
    },
    "germline_variants": [
         {"gene": "BRCA1", "variant": "185delAG", "classification": "Pathogenic", "zygosity": "Heterozygous"},
         {"gene": "MBD4", "variant": "D312N", "classification": "VUS", "zygosity": "Heterozygous"} # Interesting VUS
    ],
    "include_trials": True,
    "include_soc": True,
    "include_ca125": True,
    "include_wiwfm": True,
    "include_io_selection": True,
    "include_food": True,
    "include_resistance": True,
    "include_resistance_prediction": True
}

def _normalize_treatment_history(v: Any) -> List[Dict[str, Any]]:
    """
    Accept both legacy verifier formats:
    - ["paclitaxel", "carboplatin"]
    - [{"drug": "...", ...}, ...]
    """
    if v is None:
        return []
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        return [{"drug": x} for x in v]
    if isinstance(v, list) and all(isinstance(x, dict) for x in v):
        return v
    return []

async def _preflight_server(client: httpx.AsyncClient, base_url: str) -> bool:
    """
    Return True if server appears reachable; False otherwise.
    """
    # Prefer the explicit v2 health endpoint.
    health_urls = [
        f"{base_url}/api/ayesha/complete_care_v2/health",
        f"{base_url}/healthz",
    ]
    for u in health_urls:
        try:
            r = await client.get(u)
            if r.status_code == 200:
                return True
        except Exception:
            continue
    return False

async def verify_orchestrator():
    print("🚀 Starting Ayesha Complete Care V2 Verification...")
    
    base = "http://localhost:8000"
    url = f"{base}/api/ayesha/complete_care_v2"
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        try:
            print(f"📡 Sending request to {url}...")
            # Preflight: fail clearly if server isn't running
            if not await _preflight_server(client, base):
                print("❌ Verification Failed: Backend server not reachable on localhost:8000.")
                print("   Start the API, then re-run this script.")
                return

            # Validate Request Schema locally first
            AYESHA_PROFILE["treatment_history"] = _normalize_treatment_history(
                AYESHA_PROFILE.get("treatment_history")
            )
            req = CompleteCareV2Request(**AYESHA_PROFILE)
            
            # Pydantic v2: use model_dump; keep compatibility if running under v1.
            payload = req.model_dump() if hasattr(req, "model_dump") else req.dict()
            response = await client.post(url, json=payload)
            
            if response.status_code != 200:
                print(f"❌ API Error: {response.status_code}")
                print(response.text)
                return

            data = response.json()
            print("✅ API Response Received!")
            
            # 1. Synthetic Lethality (via WIWFM provenance or fallback)
            # Note: The Orchestrator puts SL in wiwfm.provenance mostly, hook handles extraction.
            # But let's check if the backend orchestrator populates the SL fields if we added them? 
            # Actually Orchestrator.py calculates it? 
            # Looking at orchestrator.py: It DOES NOT explicitly call SL agent unless inside WIWFM. 
            # The FRONTEND hook calls SL agent if missing.
            # So for backend response, we check wiwfm for SL signals.
            
            wiwfm = data.get("wiwfm", {})
            print(f"\n🔍 Checking WIWFM & SL signals...")
            if wiwfm:
                print("   ✅ WIWFM Data Present")
                # Check for synthetic lethality provenance
                prov = wiwfm.get("provenance", {})
                if "synthetic_lethality" in prov:
                     print("   ✅ Synthetic Lethality in Provenance")
                else:
                     print("   ⚠️  Synthetic Lethality NOT in Provenance (Frontend hook will fallback)")
            else:
                 print("   ❌ WIWFM Missing")

            # 2. Resistance Prophet
            print(f"\n🔍 Checking Resistance Prophet V2...")
            rp = data.get("resistance_prediction")
            if rp:
                print(f"   ✅ Prediction Present. Risk Level: {rp.get('risk_level')}")
                signals = rp.get("signals_detected", [])
                print(f"   ✅ Signals Detected: {len(signals)}")
                for s in signals:
                    print(f"      - {s['signal_type']}: Detected={s['detected']} ({s['probability']*100:.1f}%)")
            else:
                print("   ❌ Resistance Prophet Missing")

            # 3. IO Selection
            print(f"\n🔍 Checking IO Safest Selection...")
            io = data.get("io_selection")
            if io:
                print(f"   ✅ IO Selection Present. Eligible: {io.get('eligible')}")
                if io.get("selected_safest"):
                     print(f"   ✅ Safest Choice: {io['selected_safest']['drug']} (Safety Score: {io['selected_safest']['safety_score']})")
                else:
                     print("   ⚠️  No Safest Choice Selected (Ineligible?)")
            else:
                print("   ❌ IO Selection Missing")

            # 4. Food Validation
            print(f"\n🔍 Checking Food/Supplements...")
            food = data.get("food_validation")
            if food:
                print("   ✅ Food Validation Present")
            else:
                print("   ⚠️  Food Validation Missing/Empty")

            print("\n✅ Verification Complete.")
            
        except Exception as e:
            print(f"❌ Verification Failed: {e}")

if __name__ == "__main__":
    asyncio.run(verify_orchestrator())
