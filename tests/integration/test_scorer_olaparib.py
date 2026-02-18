import asyncio
import json
import sys
from api.services.therapy_fit.scoring import scorer
from api.schemas.ayesha_target import RankedOptionV1

# Mock Ayesha's Profile (Derived from previous context)
ayesha_profile = {
    "patient_id": "ayesha_doe",
    "disease": "ovarian_cancer",
    "germline_mutations": [
        {"gene": "BRCA1", "hgvs_p": "p.Glu23Valfs*17", "zygosity": "heterozygous"},
        {"gene": "TP53", "hgvs_p": "p.R273H", "zygosity": "homozygous"}
    ],
    "tumor_context": {
        "somatic_mutations": [],
        "hrd_score": 65, # Positive
        "tmb": 5,
        "microsatellite_status": "MSS"
    }
}

candidate_olaparib = {
    "drug_name": "olaparib",
    "name": "Olaparib",
    "class": "PARP Inhibitor",
    "mechanism": "PARP1/2 inhibition causing synthetic lethality in HRD+ tumors",
    "evidence_tier": "1A",
    "biomarkers_positive": ["BRCA1", "BRCA2", "HRD_High"],
    "biomarkers_negative": []
}

async def run_checkpoint():
    print("--- CHECKPOINT HOUR 48: Olaparib Wiring Test ---")
    print(f"Patient: Ayesha | Disease: {ayesha_profile['disease']}")
    print(f"Candidate: {candidate_olaparib['drug_name']}")
    
    try:
        result = await scorer.score(
            candidate=candidate_olaparib,
            context=ayesha_profile
        )
        
        print("\n--- SCORING RESULT ---")
        print(f"Final Score: {result.final_score}")
        print(f"Rationale: {result.rationale}")
        print(f"Safety Flag: {result.safety_flag}")
        
        print("\n--- PROVENANCE LEDGER (AUDIT) ---")
        print(f"IMPACT (WIWFM): {result.impact_score.value} (Source: {result.impact_score.source})")
        print(f"SAFETY (Service): {result.safety_mult.value} (Source: {result.safety_mult.source})")
        print(f"ACCESS (MoA Trials): {result.access_bonus.value} (Source: {result.access_bonus.source})")
        
        print("\n--- RAW PROVENANCE DUMP ---")
        print(json.dumps(result.model_dump(), indent=2, default=str))
        
        if result.impact_score.source == "WIWFM" and result.access_bonus.source == "MoA_Trials":
            print("\n✅ SUCCESS: Real Engines Engaged.")
        else:
            print("\n⚠️ WARNING: Fallback or Heuristic Detected. Check logs.")
            
    except Exception as e:
        print(f"\n❌ FAILURE: {str(e)}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(run_checkpoint())
