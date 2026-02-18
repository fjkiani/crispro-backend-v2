import asyncio
import json
from api.services.holistic_score_service import get_holistic_score_service
from pydantic.tools import parse_obj_as

async def dump_json():
    service = get_holistic_score_service()
    
    # Mock Data
    trial = {
        "nct_id": "NCT_DEBUG",
        "title": "Debug Trial for RankingTrace",
        "eligibility_requirements": {"requires_folr1": True},
        "conditions": ["Ovarian Cancer"],
        "moa_vector": {"folr1": 1.0}
    }
    
    patient = {
        "disease": "Ovarian Cancer",
        "biomarkers": {"folr1": "POSITIVE"}
    }
    
    # Score
    result = await service.compute_holistic_score(patient, trial)
    
    # Convert Pydantic/Object to Dict
    if hasattr(result, "to_dict"):
        data = result.to_dict()
    elif hasattr(result, "dict"):
        data = result.dict()
    else:
        data = result.__dict__
        
    print(json.dumps(data, indent=2, default=str))

if __name__ == "__main__":
    asyncio.run(dump_json())
