from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import math
import json
import os
import logging

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/trials/simulator",
    tags=["trials_simulator"],
    responses={404: {"description": "Not found"}},
)

# ── 8D canonical axis order
AXES = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]

# ── MoA tag → axis contribution map (From retroactive script)
TAG_VECTORS = {
    "atr_inhibitor":       {"ddr": 0.85, "io": 0.05},
    "wee1_inhibitor":      {"ddr": 0.80, "mapk": 0.05},
    "parp_inhibitor":      {"ddr": 0.75},
    "ddr":                 {"ddr": 0.60},
    "checkpoint_inhibitor":{"io": 0.70},
    "immunotherapy":       {"io": 0.60},
    "chemotherapy":        {"ddr": 0.20, "mapk": 0.10},
    "platinum_based":      {"ddr": 0.30},
    "vegf_inhibitor":      {"vegf": 0.80},
    "her2_inhibitor":      {"her2": 0.80},
    "pi3k_inhibitor":      {"pi3k": 0.80},
    "akt_inhibitor":       {"pi3k": 0.70},
    "mtor_inhibitor":      {"pi3k": 0.65},
    "efflux_inhibitor":    {"efflux": 0.80},
    "rss_sensitive":       {"rss": 0.20},
}

def tags_to_vector(tags: List[str]) -> List[float]:
    """Build 8D vector from MoA tag list."""
    vec = {ax: 0.0 for ax in AXES}
    for tag in (tags or []):
        contrib = TAG_VECTORS.get(tag.lower(), {})
        for ax, v in contrib.items():
            vec[ax] = max(vec[ax], v)  # max across tags
    return [vec[ax] for ax in AXES]

def l2_normalize(v: List[float]) -> List[float]:
    mag = math.sqrt(sum(x*x for x in v))
    return [x/mag for x in v] if mag > 0 else [0.0]*len(v)

def cosine_sim(a: List[float], b: List[float]) -> float:
    na, nb = l2_normalize(a), l2_normalize(b)
    return max(0.0, min(1.0, sum(x*y for x, y in zip(na, nb))))

class TrialSimulationRequest(BaseModel):
    patient_vector: Dict[str, float] = Field(
        ..., 
        description="Dictionary mapping axis names (ddr, mapk, etc.) to values 0.0-1.0"
    )
    target_nct_id: Optional[str] = Field(None, description="Specific NCT ID to track in results")
    top_k: int = Field(10, description="Number of top trials to return")

class RankedTrial(BaseModel):
    rank: int
    nct_id: str
    title: str
    score: float
    is_target: bool

class SimulationResponse(BaseModel):
    total_scored: int
    top_trials: List[RankedTrial]
    target_trial: Optional[RankedTrial] = None
    delta_to_top: Optional[float] = None

@router.post("", response_model=SimulationResponse)
async def run_trial_simulation(request: TrialSimulationRequest):
    """
    Run the retroactive trial failure analysis math against the live vector DB.
    Takes a patient vector and returns ranked trials based on cosine similarity.
    """
    try:
        # Load the flat-file vector DB containing the 609 patched trials
        # LIFT-005: REBUILT registry; legacy N=609 quarantined (slop).
        db_path = os.path.join(os.path.dirname(__file__), "..", "resources", "trial_moa_vectors.REBUILT.json")
        if not os.path.exists(db_path):
            raise HTTPException(status_code=500, detail="Trial vector DB not found")
            
        with open(db_path, "r") as f:
            all_trials = json.load(f)
            
        # Extract patient vector in correct axis order
        p_vec_dict = request.patient_vector
        p_vec = [float(p_vec_dict.get(ax, 0.0)) for ax in AXES]
        
        # Guard: If patient vector is all zeros, return empty (prevents div by zero in cosine_sim)
        if sum(p_vec) == 0:
            return SimulationResponse(total_scored=0, top_trials=[])

        results = []
        for nct_id, data in all_trials.items():
            # If the JSON already provides the 8D vector, use it immediately
            moa_vec_dict = data.get("moa_vector")
            if moa_vec_dict:
                trial_vec = [float(moa_vec_dict.get(ax, 0.0)) for ax in AXES]
            else:
                # Fallback to building it from tags if moa_vector isn't directly available
                tags = data.get("tags", data.get("moa_tags", []))
                trial_vec = tags_to_vector(tags)
            
            # Skip trials with no MoA vector
            if sum(trial_vec) == 0:
                continue
                
            score = cosine_sim(p_vec, trial_vec)
            
            # Use trial_id or nct_id safely
            title = data.get("title", data.get("brief_title", "Unknown Title"))
            
            results.append({
                "nct_id": nct_id,
                "title": title[:100],  # Truncate for UI
                "score": round(score, 3)
            })
            
        # Sort descending by score
        results.sort(key=lambda x: x["score"], reverse=True)
        
        # Format response
        ranked_trials = []
        target_trial_obj = None
        
        for i, res in enumerate(results, 1):
            is_target = request.target_nct_id and res["nct_id"] == request.target_nct_id
            
            trial_obj = RankedTrial(
                rank=i,
                nct_id=res["nct_id"],
                title=res["title"],
                score=res["score"],
                is_target=is_target
            )
            
            # Collect top K
            if i <= request.top_k or is_target:
                if i <= request.top_k:
                    ranked_trials.append(trial_obj)
                
                if is_target:
                    target_trial_obj = trial_obj
                    
        # Calculate delta to #1 if target exists
        delta = None
        if target_trial_obj and len(results) > 0:
            delta = round(results[0]["score"] - target_trial_obj.score, 3)
            
        return SimulationResponse(
            total_scored=len(results),
            top_trials=ranked_trials,
            target_trial=target_trial_obj,
            delta_to_top=delta
        )
        
    except Exception as e:
        logger.error(f"Simulator error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Simulation failed: {str(e)}")
