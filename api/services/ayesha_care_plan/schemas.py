"""
Ayesha Care Plan Schemas

Request and Response models for Ayesha's complete care plan v2.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional, Union

# Pydantic v1/v2 compatibility
try:
    from pydantic import field_validator as _field_validator  # type: ignore
    def compat_field_validator(*fields: str, mode: str = "before"):
        return _field_validator(*fields, mode=mode)
except Exception:  # pragma: no cover
    from pydantic import validator as _validator  # type: ignore
    def compat_field_validator(*fields: str, mode: str = "before"):
        return _validator(*fields, pre=(mode == "before"))


class MechanismChip(BaseModel):
    """
    CIC v1: Single mechanism chip (aligned with mechanism_map_service).
    """
    pathway: str
    burden: float = Field(..., description="Pathway burden (0.0 - 1.0)")
    color: str = Field(..., description="UI color: success | warning | default | error")
    label: str = Field(..., description="Display label (e.g., '82%' or 'Awaiting NGS')")
    tooltip: str = Field(..., description="Clinical interpretation")
    status: str = Field(..., description="computed | awaiting_ngs")

class MechanismMap(BaseModel):
    """
    CIC v1: Full mechanism vector map.
    """
    contract_version: str = Field("cic.v1", description="Contract version")
    status: str = Field(..., description="Global status: computed | awaiting_ngs | error")
    chips: List[MechanismChip] = Field(..., description="List of mechanism chips")
    message: str = Field(..., description="User-facing status message")
    provenance: Dict[str, Any] = Field(..., description="Audit trail")

class ResistanceSignal(BaseModel):
    """CIC v1: Single resistance signal"""
    name: str
    met: Optional[bool] = Field(None, description="Signal met? None if data missing")
    missing_inputs: List[str] = Field(default_factory=list)
    details: Dict[str, Any] = Field(default_factory=dict)

class ResistanceAlertCIC(BaseModel):
    """CIC v1: Resistance alert contract"""
    status: str = Field(..., description="awaiting_baseline | active | clear")
    rule: str = Field("2_of_3", description="Rule used (e.g., '2_of_3')")
    signals: List[ResistanceSignal] = Field(default_factory=list)
    provenance: Dict[str, Any]


class CompleteCareV2Request(BaseModel):
    """Request schema for complete care plan v2"""
    
    # Patient profile
    ca125_value: Optional[float] = Field(
        None,
        description="Current CA-125 value in U/mL (optional; omit if not available)",
        example=2842.0
    )
    ca125_series: Optional[List[List[float]]] = Field(
        None,
        description=(
            "Serial CA-125 readings as [[value_u_ml, timestamp_days], ...] tuples. "
            "When provided, activates full trajectory kinetics engine (Signal 3 live). "
            "timestamp_days=0 is treatment start. Example: [[2842, 0], [1200, 21], [480, 42]]. "
            "Minimum 2 readings required for trajectory computation."
        ),
        example=[[2842.0, 0], [1200.0, 21], [480.0, 42]]
    )
    ca125_baseline: Optional[float] = Field(
        None,
        description="CA-125 baseline before treatment. If omitted, first reading in ca125_series is used.",
        example=2842.0
    )
    ca125_chemo_dates: Optional[List[str]] = Field(
        None,
        description=(
            "ISO 8601 chemo cycle start dates for KELIM API call. "
            "Example: ['2025-11-17', '2025-12-08', '2025-12-29']. "
            "Required for live KELIM API scoring; falls back to local engine if omitted."
        ),
        example=["2025-11-17", "2025-12-08", "2025-12-29"]
    )
    histotype: str = Field(
        default="HGSOC",
        description="Cancer histotype for KELIM calibration. HGSOC applies MUC16 confidence discount."
    )
    
    @compat_field_validator('ca125_value', mode='before')
    @classmethod
    def parse_ca125_value(cls, v: Union[str, float, int, None]) -> Optional[float]:
        """Convert string 'No', 'None', etc. to None, otherwise convert to float"""
        if v is None:
            return None
        if isinstance(v, str):
            v_lower = v.lower().strip()
            if v_lower in ['no', 'none', 'null', 'n/a', 'na', '']:
                return None
            try:
                return float(v)
            except ValueError:
                return None
        if isinstance(v, (int, float)):
            return float(v)
        return None
    
    stage: str = Field(..., description="Cancer stage", example="IVB")
    treatment_line: str = Field(default="either", description="Treatment line preference: first-line | recurrent | either")
    germline_status: str = Field(default="negative", description="Germline mutation status")
    treatment_history: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Prior treatment history (optional)")
    germline_variants: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Germline variants (optional)")

    # IO selection inputs (optional; RUO)
    patient_age: Optional[int] = Field(None, description="Patient age (optional; used for IO irAE risk adjustment)")
    autoimmune_history: Optional[List[str]] = Field(default_factory=list, description="Autoimmune history (optional; increases IO irAE risk)")

    # Clinical details
    has_ascites: bool = Field(default=False, description="Presence of ascites")
    has_peritoneal_disease: bool = Field(default=False, description="Presence of peritoneal disease")
    ecog_status: Optional[int] = Field(None, description="ECOG performance status (0-4)")
    location_state: str = Field(default="NY", description="State for location filtering")
    
    # Optional NGS data (when available)
    tumor_context: Optional[Dict[str, Any]] = Field(None, description="Tumor NGS data (somatic mutations, HRD, TMB, MSI)")

    # SAE mechanism vector — activates holistic scoring + mechanism-fit ranking in trial_service.
    # Named-axis dict: {ddr, mapk, pi3k, vegf, her2, io, efflux, rss} all 0.0-1.0.
    # Without this field, trials are ranked by MoA-confidence only (offline fallback).
    sae_mechanism_vector: Optional[Dict[str, float]] = Field(
        None,
        description=(
            "8D SAE mechanism vector (ddr/mapk/pi3k/vegf/her2/io/efflux/rss). "
            "Activates mechanism-fit ranking and holistic scoring. "
            "If omitted, offline MoA-confidence sort is used."
        )
    )

    # Optional drug query (for WIWFM)
    drug_query: Optional[str] = Field(None, description="Specific drug to evaluate (e.g., 'Olaparib')")
    
    # Optional food query
    food_query: Optional[str] = Field(None, description="Food/supplement to validate (e.g., 'curcumin')")

    
    # Flags
    include_trials: bool = Field(default=True, description="Include clinical trials")
    include_soc: bool = Field(default=True, description="Include SOC recommendation")
    include_ca125: bool = Field(default=True, description="Include CA-125 intelligence")
    include_wiwfm: bool = Field(default=True, description="Include drug efficacy (WIWFM)")
    include_io_selection: bool = Field(default=True, description="Include safest IO selection (irAE + eligibility) (RUO)")
    include_food: bool = Field(default=False, description="Include food validator")
    include_resistance: bool = Field(default=False, description="Include resistance playbook")
    include_resistance_prediction: bool = Field(default=False, description="Include Resistance Prophet prediction (Manager Q7: opt-in)")
    
    max_trials: int = Field(default=10, description="Maximum number of trials to return")

    # ── Lite first-paint mode flags ──────────────────────────────────────────
    skip_auxiliary_parallel_requests: bool = Field(
        default=False,
        description=(
            "Lite first-paint mode. When True, skips BEFORE execution: food validator, "
            "supplement recommendations, resistance playbook, SAE Phase 2 (sae_features, "
            "resistance_alert, Evo2 injection). "
            "Core data still runs: WIWFM, trials, SOC, CA-125, IO selection, "
            "mechanism map, next-test recommender, hint tiles. "
            "Use for Ayesha landing page first render; load deferred data after first paint."
        )
    )
    skip_resistance_prophet: bool = Field(
        default=False,
        description=(
            "Lite first-paint mode. When True, skips the Resistance Prophet prediction "
            "before it runs. include_resistance_prediction is already opt-in/False by default; "
            "this flag is an explicit belt-and-suspenders suppressor for first-paint calls. "
            "Has no effect when include_resistance_prediction=False (the default). "
            "Does NOT affect Synthetic Lethality — SL is a separate service "
            "on /api/agents/synthetic_lethality and is not called by complete_care_v2."
        )
    )


class CompleteCareV2Response(BaseModel):
    """Response schema for complete care plan v2"""
    trials: Optional[Dict[str, Any]] = Field(None, description="Clinical trials results")
    soc_recommendation: Optional[Dict[str, Any]] = Field(None, description="Standard of care recommendation")
    ca125_intelligence: Optional[Dict[str, Any]] = Field(None, description="CA-125 analysis and monitoring")
    wiwfm: Optional[Dict[str, Any]] = Field(None, description="Drug efficacy predictions (WIWFM)")
    io_selection: Optional[Dict[str, Any]] = Field(None, description="Safest IO regimen selection (RUO)")
    food_validation: Optional[Dict[str, Any]] = Field(None, description="Food/supplement validation")
    supplement_recommendations: Optional[Dict[str, Any]] = Field(None, description="Supplement recommendations based on drugs + treatment line")
    resistance_playbook: Optional[Dict[str, Any]] = Field(None, description="Resistance planning")
    
    # Phase 1 SAE Services (Manager-approved)
    next_test_recommender: Optional[Dict[str, Any]] = Field(None, description="Prioritized next-test recommendations (HRD→ctDNA→SLFN11→ABCB1)")
    hint_tiles: Optional[Dict[str, Any]] = Field(None, description="Clinician action hints (max 4 tiles)")
    mechanism_map: Optional[MechanismMap] = Field(None, description="Pathway burden visualization (CIC v1)")
    
    # Phase 2 SAE Services (Manager-approved, integrated Jan 13, 2025)
    sae_features: Optional[Dict[str, Any]] = Field(None, description="SAE feature bundle (post-NGS): DNA repair capacity, mechanism vector, resistance signals")
    resistance_alert: Optional[Union[Dict[str, Any], ResistanceAlertCIC]] = Field(None, description="Resistance detection (CIC v1)")
    
    # Resistance Prophet (Manager-approved, integrated Jan 14, 2025)
    resistance_prediction: Optional[Dict[str, Any]] = Field(None, description="Resistance Prophet early warning (predicts treatment failure 3-6 months early)")
    
    # CA-125 kinetics safety alerts (computed in orchestrator, surfaced here)
    safety_alerts: Optional[List[Dict[str, Any]]] = Field(
        None,
        description=(
            "CA-125 kinetics safety alerts (Signal 3, KELIM watch, Rustin fallback). "
            "RUO — not for clinical use. For physician review only."
        )
    )
    
    summary: Dict[str, Any] = Field(..., description="Summary of care plan components")
    provenance: Dict[str, Any] = Field(..., description="Data sources and orchestration metadata")
