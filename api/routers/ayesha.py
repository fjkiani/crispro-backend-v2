"""
Ayesha Complete Care Router

Unified endpoint for complete care planning (drugs + foods)
"""

from fastapi import APIRouter, HTTPException
from typing import Dict, Any, List, Optional
import logging

from api.services.ayesha_care_plan.orchestrator import get_ayesha_care_plan_orchestrator
from api.services.ayesha_care_plan.schemas import CompleteCareV2Request

# Targeted Therapy Engine Imports (Zeta)
from api.services.therapy_fit.service import targeted_therapy_service
from api.schemas.ayesha_target import CandidateQuery, TargetedBriefV1


router = APIRouter(prefix="/api/ayesha", tags=["ayesha"])
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical endpoint map (backend source of truth)
# ---------------------------------------------------------------------------
# Ayesha complete care:
# - Compatibility endpoint (kept stable): POST /api/ayesha/complete_care_plan
# - Also exists elsewhere in the codebase: POST /api/ayesha/complete_care_v2, POST /api/complete_care/v2
#
# Note: CoPilot and the Tests page should treat /complete_care_plan as the compat alias.


@router.post("/targeted-brief", response_model=TargetedBriefV1, tags=["Ayesha"])
async def generate_targeted_brief(query: CandidateQuery):
    """
    ZETA ENGINE V1 (HARDENED): 
    Generates a ranked list of targeted therapies based on patient context.
    Returns provenance-rich V1 briefing.
    """
    return targeted_therapy_service.generate_brief(query)


@router.post("/complete_care_plan")
async def complete_care_plan(request: Dict[str, Any]):
    """
    Unified Complete Care Plan Endpoint (Adapter to V2)
    
    Orchestrates holistic care recommendations via V2 Modular Architecture.
    Refactored Jan 2026 to remove legacy code.
    """
    try:
        if not isinstance(request, dict):
            raise HTTPException(status_code=400, detail="Invalid payload - expected JSON object")
        
        patient_context = request.get("patient_context", {})
        mutations = request.get("mutations", [])
        
        # 1. Map V1 Request -> V2 Request
        # 1. Map V1 Request -> V2 Request
        
        # Map mutations to tumor_context
        tumor_context = {
            "somatic_mutations": mutations,
            "biomarkers": patient_context.get("biomarkers", {})
        }
        
        # 1b. Apply Preview Scenario (if requested)
        scenario_id = request.get("scenario_id")
        scenario_ca125 = None
        if scenario_id:
            try:
                from api.services.ayesha_fit.builder import build_ayesha_profile
                from api.services.ayesha_fit.scenarios import SCENARIOS, DEFAULT_SCENARIO_ID, get_scenario_metadata
                from api.services.therapy_fit.service import targeted_therapy_service
                from api.schemas.ayesha_target import CandidateQuery, TargetedBrief
                from api.services.resistance_prophet.scenarios import apply_scenario_to_context, get_scenario
                tumor_context = apply_scenario_to_context(tumor_context, scenario_id)
                scn_def = get_scenario(scenario_id)
                if scn_def and "ca125_value" in scn_def:
                    scenario_ca125 = scn_def["ca125_value"]
                logger.info(f"Applied preview scenario: {scenario_id}")
            except ImportError:
                logger.warning("Scenarios module not found, skipping preview injection")
            except Exception as e:
                logger.error(f"Failed to apply scenario {scenario_id}: {e}")

        # ── Biomarker Store Merge ─────────────────────────────────────────────────
        # If the frontend has submitted biomarkers via PATCH /api/ayesha/profile/biomarker,
        # merge them into tumor_context and ca125_value NOW, before scoring runs.
        # This is what makes the entry forms actually affect downstream axis scores.
        patient_id_for_store = (
            request.get("patient_id")
            or patient_context.get("patient_id")
            or "ayesha-digital-twin"
        )
        stored_biomarkers = _BIOMARKER_STORE.get(patient_id_for_store, {})
        if stored_biomarkers:
            logger.info(
                f"Merging stored biomarkers for {patient_id_for_store}: "
                f"{list(stored_biomarkers.keys())}"
            )
            # HRD → tumor_context.hrd_score
            if "hrd" in stored_biomarkers:
                hrd_data = stored_biomarkers["hrd"]
                tumor_context["hrd_score"] = hrd_data.get("hrd_score")
                tumor_context["hrd_status"] = hrd_data.get("hrd_status")
            # ctDNA → tumor_context.ctdna_detected / vaf_percent
            if "ctdna" in stored_biomarkers:
                ctdna_data = stored_biomarkers["ctdna"]
                tumor_context["ctdna_detected"] = ctdna_data.get("ctdna_detected")
                tumor_context["ctdna_vaf_percent"] = ctdna_data.get("vaf_percent")
            # repair_capacity → tumor_context.repair_capacity
            if "repair_capacity" in stored_biomarkers:
                rc_data = stored_biomarkers["repair_capacity"]
                tumor_context["repair_capacity"] = rc_data.get("repair_capacity")
            # CA-125 → top-level ca125_value (overrides scenario if present)
            if "ca125" in stored_biomarkers:
                ca125_data = stored_biomarkers["ca125"]
                scenario_ca125 = ca125_data.get("ca125_value") or scenario_ca125

        v2_request_data = {
            # Default to IVB for Ayesha if not specified
            "stage": patient_context.get("stage", "IVB"),
            "treatment_line": "either", # Default
            "germline_status": patient_context.get("germline_status", "unknown"),
            "treatment_history": patient_context.get("treatment_history", []),
            
            "tumor_context": tumor_context,
            
            # Injected Scalar (if present in scenario)
            "ca125_value": scenario_ca125 if scenario_ca125 is not None else patient_context.get("ca125_value"),
            
            # Flags - Enable all for complete plan
            "include_trials": True,
            "include_soc": True,
            "include_ca125": True,
            "include_wiwfm": True,
            "include_food": True, # Now supports derived foods
            "include_resistance": True,
            "include_resistance_prediction": True, # Enable Prophet by default for demo
        }
        
        # Use Pydantic validation
        v2_req = CompleteCareV2Request(**v2_request_data)
        
        # 2. Call V2 Orchestrator
        orchestrator = get_ayesha_care_plan_orchestrator()
        v2_response = await orchestrator.get_complete_care_plan(v2_req)
        
        # 3. Map V2 Response -> V1 Response Structure (Best Effort Compatibility)
        # The V2 response is richer but structured differently. 
        # We return the V2 response structure directly as it is a superset, 
        # assuming the frontend can handle the improved structure or is robust.
        # If strict V1 schema compliance is needed, we would need a mapper here.
        # Given "deprecate" instruction, returning the new payload is usually acceptable.
        
        return v2_response
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Complete care plan adapter failed: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Internal server error: {str(e)}"
        )


@router.post("/resistance/simulate")
async def simulate_resistance(request: Dict[str, Any]):
    """
    Resistance Lab Simulation Endpoint (Glass Box)
    
    Orchestrates a hypothetical resistance prediction based on user-tweaked parameters.
    Used by the 'Resistance Lab' frontend to show "What If" scenarios.
    """
    try:
        from api.services.resistance_prophet_service import get_resistance_prophet_service
        
        # Extract simulation parameters
        sim_germline = request.get("simulate_germline", "negative")
        sim_hrd = request.get("simulate_hrd", 42)
        sim_treatment = request.get("simulate_treatment", [])
        sim_gene_toggles = request.get("gene_toggles", {}) # { "NF1": true, "BRCA1": false ... }
        timing_context = request.get("timing_context") # Injected PatientRegimenFeatureTable
        
        # Construct synthetic/simulated features
        # We start with a baseline (e.g. Ayesha's actual data) and override
        # For the lab, we often just want to see the effect of the inputs alone
        
        current_sae_features = {
            "hrd_score": sim_hrd,
            "germline_status": sim_germline,
        }
        
        # ARSENAL INJECTION: Read Diamond SAE features + MFAP4 expression from request
        # See: .cursor/ayesha/THE_ARSENAL.mdc Section 11, Mission 2
        sae_payload = request.get("sae_features", {})
        if sae_payload:
            # Diamond features: { "27607": 0.45, "26220": 0.82, ... }
            diamond_features = sae_payload.get("features", {})
            if diamond_features:
                current_sae_features["features"] = diamond_features
            
            # MFAP4 / Transcriptomic expression: { "MFAP4": 2.3, ... }
            expression_data = sae_payload.get("expression", {})
            if expression_data:
                current_sae_features["expression"] = expression_data
        
        # Prepare treatment history format
        treatment_history = [{"drug": t} for t in sim_treatment]
        
        # Helper to convert gene toggles to simulated somatic mutations
        simulated_mutations = []
        for gene, is_mutated in sim_gene_toggles.items():
            if is_mutated:
                simulated_mutations.append({
                    "gene": gene,
                    "variant": "Loss", # Default to LoF for simulation simplicity
                    "classification": "Pathogenic",
                    "source": "simulation_toggle"
                })
        
        service = get_resistance_prophet_service()
        
        # Run prediction
        # We use a dummy patient_id "SIMULATION" to indicate this is not a permanent record request
        prediction_result = await service.predict_resistance(
            patient_id="SIMULATION",
            disease_type="ovarian_cancer", # Default for Ayesha context
            current_sae_features=current_sae_features,
            baseline_sae_features={}, # Assume no baseline for pure simulation? Or we could fetch actual Ayesha baseline.
            treatment_history=treatment_history,
            current_drug_class="parp_inhibitor", # Target of interest usually
            mutations=simulated_mutations, # Pass simulated mutations (from Toggles)
            return_object=True,
            mode="heuristic", # EXPLICIT TRUTH CONTRACT: Use Clinical Heuristic Engine
            timing_context=timing_context # Bridge the Orphan Gap
        )
        
        # Service returns a Pydantic object, dataclass, or Dict.
        # We need to ensure we return what the frontend expects:
        # { logic_steps: [], prediction: {}, recommended_tests: [] }

        # If the service returns a Pydantic model, serialize it safely.
        if hasattr(prediction_result, "model_dump"):
            data = prediction_result.model_dump()
        elif hasattr(prediction_result, "dict"):
            data = prediction_result.dict()
        else:
            data = prediction_result

        # Normalize to dict for downstream rendering (prevents .get() crashes)
        if not isinstance(data, dict):
            try:
                from dataclasses import asdict, is_dataclass
                if is_dataclass(data):
                    data = asdict(data)
                else:
                    data = vars(data)
            except Exception:
                # Last-resort fallback: empty dict + stringified payload in error
                data = {"error": f"Could not serialize prediction_result of type={type(prediction_result).__name__}"}

        # Defensive extraction — protect against missing keys
        rationale_list = data.get("rationale", []) or []
        actions_list = data.get("recommended_actions", []) or []

        # Wrap in expected frontend structure.
        response_data = {
            "prediction": data,
            "logic_steps": [
                {"step": f"Step {i+1}", "description": r, "status": "complete"}
                for i, r in enumerate(rationale_list)
            ],
            "recommended_tests": actions_list,
        }

        return response_data

    except Exception as e:
        logger.error(f"Resistance simulation failed: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))





# ---------------------------------------------------------------------------
# Biomarker Profile Update Endpoint
# ---------------------------------------------------------------------------
# Accepts PATCH from the Tests page entry forms (HRD, ctDNA, CA-125, repair capacity).
# Session-scoped in-memory store — no DB required.
# ---------------------------------------------------------------------------

from pydantic import BaseModel, Field

# In-memory session store: patient_id → { biomarker_type → value }
_BIOMARKER_STORE: Dict[str, Dict[str, Any]] = {}


class BiomarkerUpdateRequest(BaseModel):
    patient_id: str
    biomarker_type: str  # 'hrd' | 'ctdna' | 'ca125' | 'repair_capacity'
    value: Dict[str, Any]


class BiomarkerUpdateResponse(BaseModel):
    status: str
    patient_id: str
    biomarker_type: str
    stored: Dict[str, Any]


@router.patch("/profile/biomarker", response_model=BiomarkerUpdateResponse)
async def update_biomarker(request: BiomarkerUpdateRequest):
    """
    Update a single biomarker value for a patient profile (session-scoped).

    Called by the Tests page entry forms (HRD, ctDNA, CA-125, repair capacity).
    Stores the value in memory for the session; downstream endpoints can read it
    via GET /api/ayesha/profile/biomarkers/{patient_id}.

    Accepted biomarker_type values:
      - hrd: { hrd_score, hrd_status, assay, lab, date }
      - ctdna: { ctdna_detected, vaf_percent, draw_date, assay }
      - ca125: { ca125_value, date }
      - repair_capacity: { repair_capacity, date }
    """
    ALLOWED_TYPES = {"hrd", "ctdna", "ca125", "repair_capacity"}
    if request.biomarker_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"biomarker_type must be one of: {sorted(ALLOWED_TYPES)}"
        )

    if not request.patient_id or len(request.patient_id) > 128:
        raise HTTPException(status_code=422, detail="patient_id must be 1-128 characters")

    if request.patient_id not in _BIOMARKER_STORE:
        _BIOMARKER_STORE[request.patient_id] = {}

    _BIOMARKER_STORE[request.patient_id][request.biomarker_type] = request.value
    logger.info(
        f"Biomarker updated: patient={request.patient_id} type={request.biomarker_type} "
        f"keys={list(request.value.keys())}"
    )

    return BiomarkerUpdateResponse(
        status="ok",
        patient_id=request.patient_id,
        biomarker_type=request.biomarker_type,
        stored=request.value,
    )


@router.get("/profile/biomarkers/{patient_id}")
async def get_biomarkers(patient_id: str):
    """
    Retrieve all stored biomarker values for a patient (session-scoped).
    Returns empty dict if no biomarkers have been submitted yet.
    """
    return {
        "patient_id": patient_id,
        "biomarkers": _BIOMARKER_STORE.get(patient_id, {}),
    }

# ---------------------------------------------------------------------------
# lpWGS / CN Signature Scoring Endpoint
# ---------------------------------------------------------------------------
# Accepts a COSMIC CN signature vector and returns a prognosis score via
# PrognosisEngine (BriTROC Sig7 threshold, PMID 30017478).
#
# What this does:
#   - Scores Sig7 exposure against BriTROC threshold (0.25)
#   - Returns HIGH_RISK / FAVORABLE / UNCERTAIN with rationale
#
# What this does NOT do:
#   - Does not run ichorCNA or any WGS pipeline
#   - Does not accept raw BAM/FASTQ — manual CN signature input only
#   - BriTROC validation was post-treatment only (N=117)
# ---------------------------------------------------------------------------

class LpWGSScoreRequest(BaseModel):
    patient_id: str
    cn_signatures: Dict[str, float] = Field(
        ...,
        description=(
            "COSMIC CN signature exposures (float 0.0–1.0). "
            "Key 'Sig7' is required for scoring. "
            "Example: {'Sig1': 0.12, 'Sig7': 0.31, 'Sig3': 0.08}"
        )
    )
    source: str = Field(
        default="manual",
        description="Data source: 'manual' | 'ichorCNA' | 'QDNAseq'"
    )
    is_post_treatment: bool = Field(
        default=True,
        description=(
            "BriTROC validation was post-treatment only. "
            "Set False for pre-treatment samples — score will be UNCERTAIN."
        )
    )


class LpWGSScoreResponse(BaseModel):
    patient_id: str
    sig7_exposure: Optional[float]
    prognosis_state: str          # "POOR" (high risk) | "FAVORABLE" | "UNCERTAIN"
    sig7_threshold: float         # 0.25 (BriTROC midpoint)
    confidence: str               # "MEDIUM" (capped) | "LOW"
    rationale: List[str]
    action_recommendation: str
    source: str
    caveat: str


_LPWGS_CAVEAT = (
    "CN signature scoring based on BriTROC cohort (N=117, Macintyre et al. 2018, PMID 30017478). "
    "Sig7 threshold=0.25 is a draft heuristic (BriTROC midpoint: resistant=0.333, sensitive=0.166). "
    "Validated post-treatment only. Confidence capped at MEDIUM pending multi-cohort validation. "
    "Manual CN signature input only — no WGS pipeline runs here. RUO: Research Use Only."
)


@router.post("/lpwgs/score", response_model=LpWGSScoreResponse)
async def score_lpwgs(request: LpWGSScoreRequest):
    """
    Score lpWGS CN signatures via PrognosisEngine (BriTROC Sig7).

    Accepts a COSMIC CN signature vector (manual entry or from ichorCNA/QDNAseq output).
    Returns HIGH_RISK / FAVORABLE / UNCERTAIN based on Sig7 exposure vs BriTROC threshold.

    Validation: BriTROC-1 cohort, N=117, Macintyre et al. 2018, PMID 30017478.
    Threshold: Sig7 ≥ 0.25 = HIGH_RISK (draft heuristic, not prospectively validated).
    """
    try:
        from api.services.resistance_prophet.prognosis import PrognosisEngine
        from api.services.resistance_prophet.constants import SIG7_RISK_THRESHOLD

        # Validate Sig7 values are in [0, 1]
        for sig, val in request.cn_signatures.items():
            if not (0.0 <= val <= 1.0):
                raise HTTPException(
                    status_code=422,
                    detail=f"CN signature value for '{sig}' must be in [0.0, 1.0], got {val}"
                )

        # Build patient_data in the format PrognosisEngine expects
        patient_data = {
            "molecular_profile": {
                "signatures": {
                    "cosmic_cn_signatures": request.cn_signatures
                }
            }
        }

        engine = PrognosisEngine()
        result = engine.assess_risk(
            patient_data=patient_data,
            is_post_treatment=request.is_post_treatment
        )

        # Extract Sig7 exposure for the response
        sig7_val = request.cn_signatures.get("Sig7")

        logger.info(
            f"lpWGS scored for {request.patient_id}: "
            f"Sig7={sig7_val}, state={result.state}, source={request.source}"
        )

        return LpWGSScoreResponse(
            patient_id=request.patient_id,
            sig7_exposure=sig7_val,
            prognosis_state=result.state.value,
            sig7_threshold=SIG7_RISK_THRESHOLD,
            confidence=result.confidence,
            rationale=result.rationale,
            action_recommendation=result.action_recommendation,
            source=request.source,
            caveat=_LPWGS_CAVEAT,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"lpWGS scoring failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"lpWGS scoring failed: {str(e)}")
