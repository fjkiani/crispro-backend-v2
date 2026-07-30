"""
Unified Patient-Trial-Dose Feasibility Score Router

THE MOAT: First end-to-end patient-trial-dose optimization.

API endpoints for computing the Holistic Score:
- POST /api/holistic-score/compute - Single patient-trial
- POST /api/holistic-score/batch - Multiple trials  
- GET /api/holistic-score/health

Research Use Only - Not for Clinical Decision Making

Owner: Zo (Lead Agent)
Created: January 2026
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, validator
from typing import Dict, List, Optional, Any
import logging
import uuid

from api.services.holistic_score_service import get_holistic_score_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/holistic-score", tags=["holistic-score"])


class PatientProfile(BaseModel):
    """Patient profile for holistic scoring."""
    mechanism_vector: Optional[List[float]] = Field(
        None, 
        description="7D mechanism vector [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]"
    )
    disease: Optional[str] = Field(None, description="Cancer type")
    age: Optional[int] = Field(None, description="Patient age")
    mutations: Optional[List[Dict[str, Any]]] = Field(
        None, 
        description="List of mutations [{gene, variant}]"
    )
    germline_variants: Optional[List[Dict[str, str]]] = Field(
        None,
        description="List of germline variants for PGx screening [{gene, variant}]"
    )
    location: Optional[Dict[str, str]] = Field(
        None,
        description="Patient location {state, city}"
    )
    sae_features: Optional[Dict[str, Any]] = Field(
        None,
        description="SAE features for resistance prediction (required for Prophet)"
    )

    @validator('mechanism_vector')
    def vector_length_check(cls, v):
        if v and len(v) != 7:
            raise ValueError('Mechanism vector must have exactly 7 elements')
        return v


class TrialData(BaseModel):
    """Trial data for holistic scoring."""
    nct_id: Optional[str] = Field(None, alias="nctId")
    title: Optional[str] = None
    brief_title: Optional[str] = None
    moa_vector: Optional[List[float]] = Field(
        None,
        description="7D mechanism of action vector"
    )
    conditions: Optional[List[str]] = Field(None, description="Trial conditions")
    overall_status: Optional[str] = Field(None, description="Recruiting status")
    minimum_age: Optional[str] = None
    maximum_age: Optional[str] = None
    locations: Optional[List[Dict[str, Any]]] = None
    biomarker_requirements: Optional[List[str]] = None
    interventions: Optional[List[Dict[str, Any]]] = None
    
    class Config:
        populate_by_name = True

    @validator('moa_vector')
    def vector_length_check(cls, v):
        if v and len(v) != 7:
            raise ValueError('MoA vector must have exactly 7 elements')
        return v


class HolisticScoreRequest(BaseModel):
    """Request for holistic score computation."""
    patient_profile: PatientProfile = Field(
        ...,
        description="Strictly typed patient profile"
    )
    trial: TrialData = Field(
        ...,
        description="Strictly typed trial data"
    )
    pharmacogenes: Optional[List[Dict[str, str]]] = Field(
        None,
        description="Pharmacogene variants [{gene, variant}] for PGx screening"
    )
    drug: Optional[str] = Field(
        None,
        description="Drug name for dosing guidance (extracted from trial if not provided)"
    )


class HolisticScoreResponse(BaseModel):
    """Response with holistic score and breakdown."""
    holistic_score: float = Field(..., description="Unified score 0.0-1.0")
    mechanism_fit_score: float = Field(..., description="Mechanism alignment 0.0-1.0")
    eligibility_score: float = Field(..., description="Eligibility probability 0.0-1.0")
    pgx_safety_score: float = Field(..., description="PGx safety 0.0-1.0 (1.0=safe)")
    resistance_risk_score: float = Field(..., description="Resistance risk 0.0-1.0 (1.0=low risk, 0.0=high risk)")
    weights: Dict[str, float] = Field(..., description="Component weights")
    interpretation: str = Field(..., description="HIGH/MEDIUM/LOW/CONTRAINDICATED")
    recommendation: str = Field(..., description="Human-readable recommendation")
    caveats: List[str] = Field(..., description="Warnings and caveats")
    mechanism_alignment: Dict[str, float] = Field(..., description="Per-pathway alignment")
    eligibility_breakdown: List[str] = Field(..., description="Eligibility criteria breakdown")
    pgx_details: Dict[str, Any] = Field(..., description="PGx screening details")
    provenance: Dict[str, Any] = Field(..., description="Service provenance")


class BatchScoreRequest(BaseModel):
    """Request for batch holistic scoring."""
    patient_profile: PatientProfile = Field(
        ...,
        description="Strictly typed patient profile"
    )
    trials: List[TrialData] = Field(
        ...,
        description="List of strictly typed trials"
    )
    pharmacogenes: Optional[List[Dict[str, str]]] = Field(
        None,
        description="Pharmacogene variants for PGx screening"
    )


class BatchScoreResponse(BaseModel):
    """Response with ranked trial scores."""
    patient_id: Optional[str] = None
    trials_scored: int
    results: List[Dict[str, Any]]


@router.post("/compute", response_model=HolisticScoreResponse)
async def compute_holistic_score(request: HolisticScoreRequest):
    """
    Compute Unified Patient-Trial-Dose Feasibility Score.
    
    **Research Use Only - Not for Clinical Decision Making**
    
    Formula: 
    Holistic Score = (0.4 × Mechanism) + (0.3 × Eligibility) + (0.15 × PGx) + (0.15 × Resistance)
    
    Returns:
        Unified score with interpretation, breakdown, and recommendations
    """
    request_id = str(uuid.uuid4())
    trial_id = request.trial.nct_id or "UNKNOWN"
    logger.info(f"[{request_id}] Holistic score request for trial: {trial_id}")
    
    try:
        service = get_holistic_score_service()
        result = await service.compute_holistic_score(
            patient_profile=request.patient_profile.model_dump(by_alias=True),
            trial=request.trial.model_dump(by_alias=True),
            pharmacogenes=request.pharmacogenes,
            drug=request.drug
        )
        
        logger.info(
            f"[{request_id}] Score: {result.holistic_score:.2f} "
            f"(fit={result.mechanism_fit_score:.2f}, "
            f"elig={result.eligibility_score:.2f}, "
            f"pgx={result.pgx_safety_score:.2f}, "
            f"res={result.resistance_risk_score:.2f})"
        )
        
        return HolisticScoreResponse(
            holistic_score=result.holistic_score,
            mechanism_fit_score=result.mechanism_fit_score,
            eligibility_score=result.eligibility_score,
            pgx_safety_score=result.pgx_safety_score,
            resistance_risk_score=result.resistance_risk_score,
            weights=result.weights,
            interpretation=result.interpretation,
            recommendation=result.recommendation,
            caveats=result.caveats,
            mechanism_alignment=result.mechanism_alignment,
            eligibility_breakdown=result.eligibility_breakdown,
            pgx_details=result.pgx_details,
            provenance=result.provenance
        )
        
    except Exception as e:
        logger.error(f"[{request_id}] Holistic score failed: {e}", exc_info=True)
        # Refined error for client
        raise HTTPException(
            status_code=500, 
            detail=f"Holistic score computation failed (Request ID: {request_id}). Internal error."
        )


@router.post("/batch", response_model=BatchScoreResponse)
async def compute_holistic_scores_batch(request: BatchScoreRequest):
    """
    Compute holistic scores for multiple trials.
    
    **Research Use Only - Not for Clinical Decision Making**
    
    Returns ranked list of trials by holistic score (descending).
    """
    request_id = str(uuid.uuid4())
    logger.info(f"[{request_id}] Batch request for {len(request.trials)} trials")
    
    try:
        service = get_holistic_score_service()
        
        # Convert Pydantic models to dicts for service
        trials_data = [t.model_dump(by_alias=True) for t in request.trials]
        patient_data = request.patient_profile.model_dump(by_alias=True)
        
        results = await service.compute_batch(
            patient_profile=patient_data,
            trials=trials_data,
            pharmacogenes=request.pharmacogenes
        )
        
        logger.info(f"[{request_id}] Batch scoring complete: {len(results)} trials scored")
        
        # Need to extract patient ID safely from dict since Pydantic model doesn't have it explicit in schema
        # but sae_features or other dicts might have it. Assuming passed in unstructured part or known context.
        # Actually PatientProfile definition above doesn't have patient_id field, but service usually expects it.
        # Ideally PatientProfile should have patient_id.
        # But for now we obey the existing schema in HolisticScoreRequest which didn't have it either (it was inside Dict).
        # We rely on whatever is in the dump.
        
        return BatchScoreResponse(
            patient_id="ANON", # Or extract if we add field
            trials_scored=len(results),
            results=results
        )
        
    except Exception as e:
        logger.error(f"[{request_id}] Batch score failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Batch computation failed (Request ID: {request_id}). Internal error."
        )


@router.get("/health")
async def health():
    """Health check for holistic score router."""
    return {
        "status": "healthy", 
        "service": "holistic-score",
        "formula": "0.4×mechanism + 0.3×eligibility + 0.15×pgx + 0.15×resistance",
        "ruo": "Research Use Only"
    }
