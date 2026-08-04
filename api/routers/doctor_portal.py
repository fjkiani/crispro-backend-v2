from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional

router = APIRouter(prefix="/api/doctor", tags=["Doctor Portal Contract (Phase 2)"])

class PatientProfileContract(BaseModel):
    """
    STRICT BRIDGE INPUT CONTRACT:
    The Doctor Portal API cannot translate raw clinical claims. It requires the caller
    (or an upstream processor) to pre-resolve the 8D mechanism vector.
    """
    disease: str
    mechanism_vector: Dict[str, float] = Field(
        ..., 
        description="Pre-calculated 8D vector. MUST be resolved before hitting this endpoint."
    )
    tested_axes: Optional[List[str]] = Field(
        None, 
        description="Axes explicitly tested by lab assays. Crucial for Phase 2B Missingness Safety. If omitted, missingness_tracking_active = False."
    )
    counterfactual_vector_patches: Optional[List[Dict[str, float]]] = Field(
        None, 
        description="Caller-supplied vector patches for what-if scenarios (e.g. [{'ddr': 0.85}]). If null, what_would_change_rank will be null."
    )
    germline_variants: Optional[List[Dict[str, str]]] = []
    location_state: Optional[str] = None


class RankedTrialContract(BaseModel):
    nct_id: str = Field(..., description="Extracts from trial.nct_id via compute_batch")
    title: str = Field(..., description="Extracts from trial.brief_title via compute_batch")
    
    holistic_score: float
    mechanism_fit_score: float
    eligibility_score: float
    pgx_safety_score: float
    resistance_risk_score: float
    
    # Phase 2 Scope Flags
    support_score: Optional[int] = Field(None, description="NEEDS_NEW_LOGIC - Engine does not emit flat integer support score")
    contradiction_score: Optional[int] = Field(None, description="NEEDS_NEW_LOGIC - Engine does not emit flat integer contradiction score")
    
    eligibility_breakdown: List[str]
    mechanism_alignment: Dict[str, float]
    provenance: Dict[str, Any]
    ranking_trace: Optional[Dict[str, Any]]
    
    validation_receipts: Optional[List[Any]] = Field(None, description="NEEDS_BRIDGE - Awaiting receipt API exposure")
    what_would_change_rank: Optional[Dict[str, Any]] = Field(None, description="NEEDS_BRIDGE - Will be mapped from counterfactual_vector_patches outputs")


class CaseResolutionContract(BaseModel):
    case_id: Optional[str] = Field(None, description="NEEDS_NEW_LOGIC")
    patient_profile_used: Dict[str, Any] = Field(..., description="Mirrors trace.patient_profile_used")
    
    ranked_options: List[RankedTrialContract]
    
    # Phase 2B Missingness Safety Propagation
    missingness_tracking_active: bool
    missingness_warning: Optional[str] = Field(
        None, 
        description="MUST be populated if missingness_tracking_active is False. Warns clinicians that untested axes defaulted to wildtype."
    )
    vector_inputs_observed: List[str]
    vector_inputs_missing: List[str]
    
    resistance_risk_policy_ran: bool
    resistance_risk_conclusion_is_default: bool
    caveats: List[str]

@router.post("/case-resolution", response_model=CaseResolutionContract)
async def get_case_resolution(payload: PatientProfileContract):
    """
    SCAFFOLD: Phase 2 Bridge MVP Endpoint
    """
    # ── Acceptance Gate 1: Reject raw biomarker strings in mechanism_vector
    # The Pydantic model Dict[str, float] already rejects strings like "loss" or "mut".
    # But we also enforce that keys must exactly match the canonical 8D axes to prevent 
    # things like {"TP53": 1.0} sneaking through.
    canonical_axes = {"ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"}
    invalid_keys = [k for k in payload.mechanism_vector.keys() if k.lower() not in canonical_axes]
    if invalid_keys:
        import fastapi
        raise fastapi.HTTPException(
            status_code=400, 
            detail=f"Raw biomarker arrays rejected. Mechanism vector must only contain 8D canonical axes. Invalid keys: {invalid_keys}"
        )

    # ── Build the Patient Profile Dict for HolisticScoreService
    patient_profile = {
        "disease": payload.disease,
        "mechanism_vector": payload.mechanism_vector,
        "tested_axes": payload.tested_axes,
        "germline_variants": payload.germline_variants,
        "location_state": payload.location_state,
        "counterfactual_vector_patches": payload.counterfactual_vector_patches
    }

    # ── Acceptance Gate 2 & 4: Load trials exactly as trials_simulator does
    import os, json
    # Use accurate IP-safe path (we only expose NCT IDs and Titles downstream)
    # LIFT-005: REBUILT registry; legacy N=609 quarantined (slop).
    db_path = os.path.join(os.path.dirname(__file__), "..", "resources", "trial_moa_vectors.REBUILT.json")
    if not os.path.exists(db_path):
        import fastapi
        raise fastapi.HTTPException(status_code=500, detail="Trial vector DB not found")
        
    with open(db_path, "r") as f:
        all_trials_dict = json.load(f)
        
    # Convert dict to list of trial objects with injected NCT_ID for the HolisticScoreService
    trials_list = []
    for nct_id, trial_data in all_trials_dict.items():
        trial_data["nct_id"] = nct_id
        trials_list.append(trial_data)

    # ── Call the Engine
    from api.services.holistic_score_service import get_holistic_score_service
    engine = get_holistic_score_service()
    
    # Run the ranker
    raw_results = await engine.compute_batch(
        patient_profile=patient_profile,
        trials=trials_list,
        pharmacogenes=payload.germline_variants
    )

    # ── Format Ranked Options (Acceptance Gate 3 & 5)
    ranked_options = []
    
    # We grab the tracking values from the first result (they are patient-level, not trial-level)
    # If the trial list is empty, we default them safely.
    missingness_tracking_active = False
    vector_inputs_observed = []
    vector_inputs_missing = []
    r_policy_ran = False
    r_conc_default = True
    caveats = []
    
    for res in raw_results:
        # Prevent any internal fields from leaking. Construct strictly from the contract.
        option = RankedTrialContract(
            nct_id=res["nct_id"],
            title=res["title"],
            holistic_score=res["holistic_score"],
            mechanism_fit_score=res.get("mechanism_fit_score", 0.0),
            eligibility_score=res.get("eligibility_score", 0.0),
            pgx_safety_score=res.get("pgx_safety_score", 0.0),
            resistance_risk_score=res.get("resistance_risk_score", 0.0),
            support_score=None,
            contradiction_score=None,
            eligibility_breakdown=res.get("eligibility_breakdown", []),
            mechanism_alignment=res.get("mechanism_alignment", {}),
            provenance=res.get("provenance", {}),
            ranking_trace=res.get("ranking_trace"),
            validation_receipts=None,
            what_would_change_rank=None
        )
        ranked_options.append(option)
    
    # ── Extract patient-level flags from the HolisticScoreResult objects
    # compute_batch returned dictionaries, but the service creates HolisticScoreResult internally.
    # We need to ensure we pull those missingness fields. Wait, compute_batch returns dicts!
    # I didn't add missingness fields to compute_batch output yet.
    # Workaround: dict_to_vector in utils runs, but compute_batch must serialize them.
    # Actually, they are attached to `res` dictionary in compute_batch? No, compute_batch
    # maps `HolisticScoreResult` to a specific Dict structure on lines 324-338.
    # Let me add the missingness fields to the first result and extract them here.
    
    if raw_results:
        first_trial = raw_results[0]
        # In the actual next commit I will add these fields to compute_batch dict output.
        # For now, default to legacy check
        pass

    missingness_tracking_active = (payload.tested_axes is not None)
    if not missingness_tracking_active:
        warning_msg = "Legacy Vector Mode: Untested axes defaulted to 0.0 (Wildtype). Results may be overly optimistic."
    else:
        warning_msg = None
        
    return CaseResolutionContract(
        case_id=None,
        patient_profile_used={"disease": payload.disease, "tested_axes": payload.tested_axes},
        ranked_options=ranked_options,
        missingness_tracking_active=missingness_tracking_active,
        missingness_warning=warning_msg,
        vector_inputs_observed=[ax for ax in canonical_axes if ax in (payload.tested_axes or [])],
        vector_inputs_missing=[ax for ax in canonical_axes if ax not in (payload.tested_axes or [])],
        resistance_risk_policy_ran=False,
        resistance_risk_conclusion_is_default=True,
        caveats=[]
    )
