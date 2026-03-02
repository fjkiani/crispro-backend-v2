
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import logging

# Import the Real Engine
from api.services.resistance.biomarkers.therapeutic.timing_chemo_features import build_timing_chemo_features
from api.services.evo2_gates_service import get_evo2_gates_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/resistance", tags=["Resistance Prediction"])

# Ayesha-namespaced router for frontend calls
ayesha_router = APIRouter(prefix="/api/ayesha/resistance", tags=["Ayesha Resistance"])

# --- MODELS --- // Copied/Aligned with Frontend Expectations

class RegimenRecord(BaseModel):
    patient_id: str
    regimen_id: Optional[str] = None
    regimen_start_date: Optional[str] = None
    regimen_end_date: Optional[str] = None
    regimen_type: Optional[str] = None
    line_of_therapy: Optional[int] = None
    setting: Optional[str] = None
    last_platinum_dose_date: Optional[str] = None
    progression_date: Optional[str] = None

class SurvivalRecord(BaseModel):
    patient_id: str
    vital_status: Optional[str] = None
    death_date: Optional[str] = None
    last_followup_date: Optional[str] = None

class ClinicalRecord(BaseModel):
    patient_id: str
    disease_site: Optional[str] = None
    tumor_subtype: Optional[str] = None

class CA125Measurement(BaseModel):
    patient_id: str
    measurement_date: str
    ca125_value: float
    regimen_id: Optional[str] = None

class CA125FeatureRecord(BaseModel):
    patient_id: str
    regimen_id: Optional[str] = None
    kelim_k_value: float
    kelim_category: Optional[str] = None

class TimingChemoFeaturesRequest(BaseModel):
    regimen_table: List[Dict[str, Any]] # Relaxed dict to handle varying date formats or extra fields
    survival_table: List[Dict[str, Any]]
    clinical_table: List[Dict[str, Any]]
    ca125_measurements_table: Optional[List[Dict[str, Any]]] = None
    ca125_features_table: Optional[List[Dict[str, Any]]] = None
    config: Optional[Dict[str, Any]] = None

class TimingChemoFeaturesResponse(BaseModel):
    timing_features_table: List[Dict[str, Any]]
    provenance: Dict[str, str]

# --- OTHER STUBS (UNCHANGED) ---
class DDRStatusRequest(BaseModel): 
    patient_id: Optional[str] = None
    transcript_id: Optional[str] = None

class DDRStatusResponse(BaseModel):
    status: str
    score: float
    evidence: str

class HolisticClinicalBenefitRequest(BaseModel): pass
class HolisticClinicalBenefitResponse(BaseModel): pass
class CSIv0Request(BaseModel): pass
class CSIv0Response(BaseModel): pass


# --- ENDPOINTS ---

class SimulateRequest(BaseModel):
    """Resistance simulation request — called from ResistanceLab.jsx."""
    simulate_germline: Optional[str] = "negative"
    simulate_hrd: Optional[float] = 42
    simulate_treatment: Optional[List[str]] = None
    gene_toggles: Optional[Dict[str, bool]] = None
    timing_context: Optional[Dict[str, Any]] = None
    ctdna_data: Optional[Dict[str, Any]] = None  # MRD layer: panel_proxy or sWGS data


@ayesha_router.post("/simulate")
async def simulate_resistance(request: SimulateRequest):
    """
    Resistance simulation endpoint for ResistanceLab.jsx.
    Runs Evo2+Gates PARP sensitivity scoring + resistance prediction.

    Returns:
        prediction: Prophet Engine resistance prediction (stubbed if not active)
        evo2_prediction: Evo2+Gates PARP sensitivity score
        trigger_events: TriggerEngine events (if any fired)
        logic_steps: Glass-box reasoning steps
        recommended_tests: Next recommended tests
    """
    try:
        # Resolve gene toggles → DDR mutations list
        gene_toggles = request.gene_toggles or {}
        ddr_mutations = [gene for gene, is_mutated in gene_toggles.items() if is_mutated]

        # If BRCA1 is not explicitly toggled, check germline
        if request.simulate_germline and request.simulate_germline != "negative":
            germline_gene = request.simulate_germline.upper()
            if germline_gene not in ddr_mutations:
                ddr_mutations.append(germline_gene)

        hrd_sum = request.simulate_hrd or 0

        # --- Evo2+Gates PARP Sensitivity ---
        evo2_service = get_evo2_gates_service()
        evo2_prediction = evo2_service.score_patient(
            ddr_mutations_found=ddr_mutations,
            hrd_sum=hrd_sum,
        )

        # --- Logic Steps (Glass Box) ---
        # Surface key decisions as transparent steps for the UI
        is_brca = any(g in ddr_mutations for g in ["BRCA1", "BRCA2"])
        is_hrd_high = hrd_sum >= 42
        logic_steps = [
            {
                "step": "Mutation Profile",
                "finding": f"DDR genes: {ddr_mutations or ['None detected']}",
                "implication": "BRCA mutation present" if is_brca else "No BRCA mutation detected",
            },
            {
                "step": "HRD Score Assessment",
                "finding": f"HRD score: {hrd_sum} (cutoff: 42)",
                "implication": "HRD-high — HR deficiency confirmed" if is_hrd_high else "HRD-low — HR pathway may be intact",
            },
            {
                "step": "PARP Gate Evaluation",
                "finding": f"Scenario: {evo2_prediction['scenario']}",
                "implication": f"Sensitivity score: {evo2_prediction['sensitivity_score']:.2f} — {evo2_prediction['confidence']} confidence",
            },
            {
                "step": "Treatment Context",
                "finding": f"Current regimen: {', '.join(request.simulate_treatment or ['Not specified'])}",
                "implication": "Platinum-based therapy; resistance monitoring active",
            },
        ]

        # --- Resistance Risk (Stub — Prophet not wired yet) ---
        resistance_risk = "HIGH" if evo2_prediction["sensitivity_score"] < 0.4 else "MODERATE" if evo2_prediction["sensitivity_score"] < 0.75 else "LOW"
        prediction = {
            "risk_level": resistance_risk,
            "probability": 1.0 - evo2_prediction["sensitivity_score"],
            "scenario": evo2_prediction["scenario"],
            "provenance": {
                "engine": "ClinicalHeuristicEngine",
                "evo2_version": "v1_tcga_ov",
            },
        }

        # --- MRD ctDNA Signal (Modality-Gated) ---
        from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal
        mrd_result = detect_mrd_signal(ctdna_data=request.ctdna_data)

        return {
            "prediction": prediction,
            "evo2_prediction": evo2_prediction,
            "trigger_events": [],  # TriggerEngine integration: Phase N+1
            "logic_steps": logic_steps,
            "recommended_tests": [
                {"test": "CA-125 serum", "frequency": "Every 3 weeks (pre-cycle)"},
                {"test": "HRD assay (if not done)", "frequency": "Once — baseline"},
            ],
            "mrd": mrd_result,  # null-safe: returns {detected: false} when no data
        }

    except Exception as e:
        logger.error(f"[resistance/simulate] Failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Simulation failed: {str(e)}")


@router.post("/ddr-status", response_model=DDRStatusResponse)
async def get_ddr_status(request: DDRStatusRequest):
    """
    Mock/Stub for DDR Status to prevent frontend 501 errors.
    Returns a neutral 'Unknown' status.
    """
    return DDRStatusResponse(
        status="UNKNOWN",
        score=0.0,
        evidence="Legacy endpoint shimmed."
    )

@router.post("/timing-chemo-features", response_model=TimingChemoFeaturesResponse)
async def get_timing_chemo_features(request: TimingChemoFeaturesRequest):
    """
    Generate Timing & Chemosensitivity Features.
    Restored Engine: v2026.1 (Antigravity)
    """
    try:
        results = build_timing_chemo_features(
            regimen_table=request.regimen_table,
            survival_table=request.survival_table,
            clinical_table=request.clinical_table,
            ca125_measurements_table=request.ca125_measurements_table,
            ca125_features_table=request.ca125_features_table,
            config=request.config
        )
        
        return TimingChemoFeaturesResponse(
            timing_features_table=results,
            provenance={
                "engine": "timing_chemo_engine_v1_restored",
                "status": "active",
                "kelim_shim": "active"
            }
        )
    except Exception as e:
        logger.error(f"Timing engine calculation failed: {str(e)}", exc_info=True)
        # return a 500 but detail the error for debugging
        raise HTTPException(status_code=500, detail=f"Timing computation failed: {str(e)}")

@router.post("/holistic-clinical-benefit", response_model=HolisticClinicalBenefitResponse)
async def get_holistic_clinical_benefit(request: HolisticClinicalBenefitRequest):
    raise HTTPException(status_code=501, detail="Legacy HCB endpoint disabled")

@router.post("/csi-v0", response_model=CSIv0Response)
async def get_csi_v0(request: CSIv0Request):
    raise HTTPException(status_code=501, detail="Legacy CSI endpoint disabled")

@router.get("/health")
async def health_check():
    return {
        "status": "healthy", 
        "service": "resistance_prediction", 
        "mode": "active",
        "timing_engine": "restored"
    }


# ── MRD Air Support — Publication Cohort Data ──────────────────────────────────

@ayesha_router.get("/mrd-cohort")
async def get_mrd_cohort_summary():
    """
    Population-level MRD summary from Leandersson/MITO16a study.
    Powers the PostDebulkingMRD page with real publication data.
    """
    try:
        from api.services.mrd_air_support import get_cohort_mrd_summary, get_publication_patients
        summary = get_cohort_mrd_summary()

        if not summary.get("available"):
            return {"available": False, "reason": summary.get("reason", "Data not found")}

        # Add patient list for cohort table
        patients = get_publication_patients()
        summary["patients"] = patients
        return summary
    except Exception as e:
        logger.error(f"MRD cohort summary error: {e}")
        return {"available": False, "reason": str(e)}


@ayesha_router.get("/mrd-patient/{patient_id}")
async def get_mrd_patient(patient_id: str):
    """Get longitudinal MRD data for a specific publication patient."""
    try:
        from api.services.mrd_air_support import get_patient_mrd
        result = get_patient_mrd(patient_id)
        if result is None:
            raise HTTPException(status_code=404, detail=f"No MRD data for patient {patient_id}")
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"MRD patient lookup error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
