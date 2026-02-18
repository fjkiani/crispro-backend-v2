
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import logging

# Import the Real Engine
from api.services.resistance.biomarkers.therapeutic.timing_chemo_features import build_timing_chemo_features

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/resistance", tags=["Resistance Prediction"])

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
