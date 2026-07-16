import requests
import json
import sys

URL = "http://127.0.0.1:8000/api/ayesha/therapy-fit/targeted-brief"

PAYLOAD = {
  "patient_id": "ayesha_doe",
  "disease_context": {
    "disease": "ovarian_cancer",
    "germline_mutations": [
        {"gene": "BRCA1", "hgvs_p": "p.Glu23Valfs*17", "zygosity": "heterozygous"},
        {"gene": "TP53", "hgvs_p": "p.R273H", "zygosity": "homozygous"}
    ],
    "tumor_context": {
        "hrd_score": 65,
        "tmb": 5,
        "microsatellite_status": "MSS"
    }
  },
  "simulate_prognosis": "L1_STANDARD"
}

def run_smoke_test():
    print(f"🔥 SMOKE TEST: POST {URL}")
    print(f"Payload: {json.dumps(PAYLOAD, indent=2)}")
    
    try:
        response = requests.post(URL, json=PAYLOAD)
        
        print(f"\nStatus: {response.status_code}")
        
        if response.status_code == 200:
            data = response.json()
            print("\n✅ SUCCESS: API Responded")
            print(f"Timestamp: {data.get('timestamp')}")
            print(f"Options Count: {len(data.get('options', []))}")
            
            # Verify Olaparib presence
            olaparib = next((o for o in data['options'] if 'olaparib' in o['drug_name'].lower()), None)
            if olaparib:
                print("\n--- OLAPARIB CHECK ---")
                print(f"Score: {olaparib['final_score']}")
                print(f"Prov Impact: {olaparib['impact_score']}")
                print(f"Prov Access: {olaparib['access_bonus']}")
                print(f"Prov Safety: {olaparib['safety_mult']}")
            else:
                print("\n⚠️ WARNING: Olaparib not found in response options.")
                
            # Verify Fallback or Real Engine usage in provenance
            if olaparib and "WIWFM" in str(olaparib['impact_score']):
                 print("\n✅ WIWFM Engine confirmed in API response.")
            else:
                 print("\n⚠️ Check provenance sources.")
                 
        else:
            print(f"\n❌ FAILED: {response.text}")
            sys.exit(1)

    except Exception as e:
        print(f"\n❌ CONNECTION ERROR: {e}")
        print("Ensure the server is running on localhost:8000")
        sys.exit(1)

if __name__ == "__main__":
    run_smoke_test()
