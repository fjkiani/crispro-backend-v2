"""
Ayesha Trials Router - Schemas

Request and Response models for Ayesha trial search.
"""
from pydantic import BaseModel, Field, field_validator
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
    include_closed: bool = Field(
        default=False,
        description="If true, include ACTIVE_NOT_RECRUITING / NOT_YET_RECRUITING; default is recruiting-only.",
    )

    blasts_pct: Optional[float] = Field(
        None,
        description="Peripheral blood blasts (%). >=5.0 triggers hematologic safety hold (RUO).",
    )
    anc: Optional[float] = Field(
        None, description="Absolute neutrophil count (×10^9/L). <1.0 triggers hematologic safety hold."
    )
    platelets: Optional[float] = Field(
        None, description="Platelet count (×10^9/L). <75 triggers hematologic safety hold."
    )
    safety_hold: Optional[bool] = Field(
        None, description="Explicit clinician safety hold flag (fail-closed trial routing when true)."
    )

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

    @field_validator("sae_mechanism_vector", mode="before")
    @classmethod
    def _strip_null_mechanism_components(cls, v):
        """JSON often sends null per axis; Dict[str, float] rejects None values → 422."""
        if v is None:
            return None
        if not isinstance(v, dict):
            return v
        out = {k: x for k, x in v.items() if x is not None}
        return out or None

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

    # CA-125 longitudinal series — activates Kill Chain 2-of-3 policy
    # Accepts {date: "YYYY-MM-DD", value: float} OR {day: int, value: float} per item.
    ca125_history: Optional[List[Dict[str, Any]]] = Field(
        None,
        description=(
            "CA-125 longitudinal series. ≥3 timepoints needed to trigger Kill Chain. "
            "Item format: {date: 'YYYY-MM-DD', value: float} OR {day: int, value: float}. "
            "RUO — not for clinical decision making."
        ),
    )

    # Anchor for day-format CA-125 items (default '2024-01-01')
    ca125_baseline_date: Optional[str] = Field(
        None,
        description="ISO date used as day=0 anchor when ca125_history uses {day, value} format.",
    )

    # HRD longitudinal series — second signal channel for 2-of-3 Kill Chain rule
    # A drop >10pts in hrd_score from baseline fires HRD_SHIFT.
    # |repair_capacity - baseline| > 0.2 fires REPAIR_SHIFT.
    # Either, combined with CA-125 rising, triggers HIGH confidence → conclusion_is_default=False.
    hrd_history: Optional[List[Dict[str, Any]]] = Field(
        None,
        description=(
            "HRD longitudinal observations. Item format: "
            "{date: 'YYYY-MM-DD', hrd_score: float, repair_capacity: float}. "
            "Enables 2-of-3 Kill Chain trigger alongside ca125_history. "
            "RUO — not for clinical decision making."
        ),
    )
    # REPAIR_SHIFT standalone channel — fired when |repair_capacity - baseline| > 0.2
    # Can also be supplied inline via hrd_history items (each item has repair_capacity).
    # Providing it standalone lets callers omit hrd_score when only repair data is available.
    repair_shift_events: Optional[List[Dict[str, Any]]] = Field(
        None,
        description=(
            "Standalone repair-capacity observations. Item format: "
            "{date: 'YYYY-MM-DD', repair_capacity: float}. "
            "REPAIR_SHIFT fires when |capacity - baseline| > 0.2. "
            "Combined with CA-125 rising, triggers 2-of-3 Kill Chain. "
            "RUO — not for clinical decision making."
        ),
    )


class AyeshaTrialSearchResponse(BaseModel):
    """Response schema for Ayesha trial search"""
    trials: List[Dict[str, Any]] = Field(..., description="Ranked trials with eligibility and reasoning")
    soc_recommendation: Dict[str, Any] = Field(..., description="Standard of care recommendation")
    ca125_intelligence: Dict[str, Any] = Field(..., description="CA-125 analysis and monitoring plan")
    ngs_fast_track: Dict[str, Any] = Field(..., description="NGS fast-track checklist to unlock WIWFM")
    summary: Dict[str, Any] = Field(..., description="Summary statistics")
    provenance: Dict[str, Any] = Field(..., description="Data sources and calculation methods")

    # Task C — Kill Chain output: always present in response; frontend renders with RUO label.
    # Fields consumed by KillChainStatusWidget.jsx:
    #   policy_ran, state, active_signals, ca125_history, resistance_risk_score, ruo_banner
    # RUO: Research Use Only — never hidden even when AWAITING.
    kill_chain_output: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Kill Chain 2-of-3 resistance policy state. Always present (AWAITING when no CA-125). "
            "Fields: policy_ran (bool), state (str), active_signals (dict), "
            "ca125_history ([{value,date}]), resistance_risk_score (float, safety: 1=safe/0=risk), "
            "ruo_banner (str). RUO — not clinical guidance."
        ),
    )
    hematologic_safety_hold: bool = Field(
        default=False,
        description="True when cytotoxic/PARPi interventional trial routing is blocked pending hematology clearance.",
    )
    clinical_safety_banner: Optional[Dict[str, Any]] = Field(
        None,
        description="Fail-closed safety banner (e.g. HOLD_FOR_HEMATOLOGY_CLEARANCE).",
    )
