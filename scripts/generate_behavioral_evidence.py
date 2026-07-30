import json
import asyncio
from dataclasses import asdict
from datetime import date
from api.services.resistance_prophet_service import ResistanceProphetService

# Enumerations need custom encoder
class EnumEncoder(json.JSONEncoder):
    def default(self, obj):
        if hasattr(obj, 'value'):
            return obj.value
        return super().default(obj)

async def main():
    service = ResistanceProphetService()
    
    with open("fixtures/resistance_prophet/golden_dataset.json", "r") as f:
        fixtures = json.load(f)
        
    evidence = []
    
    for case in fixtures:
        inp = case["input"]
        result = await service.predict_resistance(
            patient_id=case["name"],
            disease_type=inp["disease_type"],
            current_sae_features=inp.get("current_sae_features", {}),
            baseline_sae_features=inp.get("baseline_sae_features"),
            treatment_history=inp.get("treatment_history"),
            current_drug_class=inp.get("current_drug_class"),
            mutations=inp.get("mutations")
        )
        
        # Convert to dict
        result_dict = asdict(result)
        evidence.append({
            "case_name": case["name"],
            "case_description": case["description"],
            "prediction": result_dict
        })
        
    timestamp = date.today().strftime("%Y%m%d")
    out_file = f"fixtures/resistance_prophet/verification_output_{timestamp}.json"
    
    with open(out_file, "w") as f:
        json.dump(evidence, f, cls=EnumEncoder, indent=2)
        
    print(f"Evidence generated at {out_file}")

if __name__ == "__main__":
    asyncio.run(main())
