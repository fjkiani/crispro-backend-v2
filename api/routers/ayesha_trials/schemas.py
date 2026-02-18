"""
Ayesha Trials Router - Schemas

Request and Response models for Ayesha trial search.
"""
from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional


class AyeshaTrialSearchRequest(BaseModel):
    """Request schema for Ayesha trial search"""
    ca125_value: Optional[float] = Field(
        None,
        description="Current CA-125 value in U/mL (optional; omit if not available)",
        example=2842.0
    )
    stage: str = Field(..., description="Cancer stage", example="IVB")
    treatment_line: str = Field(
        default="either",
        description="Treatment line preference: first-line | recurrent | either",
        example="either"
    )
    germline_status: str = Field(..., description="Germline mutation status", example="negative")
    location_state: str = Field(default="NY", description="State for location filtering")
    has_ascites: bool = Field(default=False, description="Presence of ascites")
    has_peritoneal_disease: bool = Field(default=False, description="Presence of peritoneal disease")
    ecog_status: Optional[int] = Field(None, description="ECOG performance status (0-4)")
    max_results: int = Field(default=10, description="Maximum number of trials to return")

    # Tumor context (from pathology/IHC) - optional but strongly improves matching
    tumor_context: Optional[Dict[str, Any]] = Field(
        None,
        description="Tumor context dict (e.g., PD-L1 CPS, p53 mutant type, ER/PR, MMR, HER2, FOLR1, NTRK)."
    )
    
    # ⚔️ P0 FIX #4: SAE mechanism vector for mechanism fit ranking (Manager's P4 - Jan 13, 2025)
    sae_mechanism_vector: Optional[Dict[str, float]] = Field(
        None, 
        description="SAE mechanism vector (7D: DDR/MAPK/PI3K/VEGF/HER2/IO/Efflux) for mechanism fit ranking"
    )

    # Optional but important: enables PGx Safety term in holistic scoring
    germline_variants: Optional[List[Dict[str, str]]] = Field(
        None,
        description="Optional germline pharmacogene variants (e.g., DPYD/UGT1A1/TPMT) as {gene, variant} dicts."
    )

    # Optional but important: enables Resistance Risk term in holistic scoring
    sae_features: Optional[Dict[str, Any]] = Field(
        None,
        description="Optional SAE features object (post-NGS). Enables resistance-risk component in holistic scoring."
    )


class AyeshaTrialSearchResponse(BaseModel):
    """Response schema for Ayesha trial search"""
    trials: List[Dict[str, Any]] = Field(..., description="Ranked trials with eligibility and reasoning")
    soc_recommendation: Dict[str, Any] = Field(..., description="Standard of care recommendation")
    ca125_intelligence: Dict[str, Any] = Field(..., description="CA-125 analysis and monitoring plan")
    ngs_fast_track: Dict[str, Any] = Field(..., description="NGS fast-track checklist to unlock WIWFM")
    summary: Dict[str, Any] = Field(..., description="Summary statistics")
    provenance: Dict[str, Any] = Field(..., description="Data sources and calculation methods")
