
import asyncio
import os
import sys

# Ensure project root is in path
sys.path.append(os.getcwd())

from api.schemas.ayesha_target import CandidateQuery
from api.services.therapy_fit.service import targeted_therapy_service

async def verify_logic():
    print("running Verification: TargetedTherapyService Logic (Direct Call)\n")
    
    # query simulating Rising ctDNA (Resistance)
    query = CandidateQuery(
        patient_id="VERIFY_001",
        disease_context={
            "histology": "High Grade Serous Ovarian Cancer", # Must contain 'ovarian'
            "stage": "IV",
            "tumor_context": {"ctdna_status": "RISING"}, 
            "ctdna_status": "RISING" 
        },
        simulate_prognosis="GOOD", 
        molecular_profile={}
    )
    
    print(f"Input Context: {query.disease_context}")
    
    try:
        brief = await targeted_therapy_service.generate_brief(query)
        print("\nGenerated Brief Options:")
        
        found_warning = False
        found_banding = False
        
        for opt in brief.options:
            name = opt.drug_name # Correct schema field
            band = getattr(opt, "clinical_band", "N/A")
            warning = "None"
            if opt.mechanism_strip and opt.mechanism_strip.escape_warning:
                warning = opt.mechanism_strip.escape_warning
                found_warning = True
                
            if band != "N/A":
                found_banding = True
                
            print(f"- {name} | Band: {band} | Warning: {warning}")
            
        print("\n--- Verification Results ---")
        if found_banding:
            print("✅ Calibration Bands: PRESENT")
        else:
            print("❌ Calibration Bands: MISSING")
            
        if found_warning:
            print("✅ Resistance Wiring: DETECTED (Escape Warning Found)")
        else:
            print("❌ Resistance Wiring: FAILED (No warnings found)")
            
    except Exception as e:
        print(f"❌ Execution Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(verify_logic())
