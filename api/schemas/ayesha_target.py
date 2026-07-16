from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

# --- Sub-Components (The "Why") ---

class ScoreProvenance(BaseModel):
    """Traceability for a single score component."""
    value: float
    source: str = Field(..., description="Source of truth: 'WIWFM', 'Heuristic', 'SafetyService', 'ClinicalTrialSearch'")
    confidence: str = Field("UNKNOWN", description="Confidence level of this signal (HIGH/MED/LOW)")

class GateEvent(BaseModel):
    """Explicit record of a logic gate firing."""
    gate_name: str      # e.g., "MBD4_LOSS_PENALTY", "PROGNOSIS_OVERRIDE"
    verdict: str        # "PENALTY", "BOOST", "KILLSWITCH", "FILTER"
    impact_factor: float # Multiplier or additive effect implies direction
    description: str    # Human readable reason

class MechanismStrip(BaseModel):
    """The 'Explain' Layer (7D)"""
    top_axes: List[str]
    escape_warning: Optional[str] = None

# --- Core Weapon (The Option) ---

class RankedOptionV1(BaseModel):
    """
    Manager-Grade Ranked Option.
    No magic numbers. Every score has a ledger.
    """
    rank: int
    drug_name: str  # Canonical ID
    final_score: float
    
    # UI Facade (Simple consumption)
    rationale: str         # Consolidated human string
    safety_flag: str       # "SAFE", "CAUTION", "DANGER"
    trials_count: int
    evidence_tier: str
    
    # The "Ledger" (Auditability)
    impact_score: ScoreProvenance
    safety_mult: ScoreProvenance
    access_bonus: ScoreProvenance
    
    gates_fired: List[GateEvent] = []
    
    # Metadata
    drug_class: str
    mechanism: str
    targets: List[str]
    
    # Optional 7D context (if available)
    mechanism_strip: Optional[MechanismStrip] = None
    
    # Phase 4 Remediation: Calibration
    clinical_band: Optional[str] = Field(None, description="A (Preferred), B (Good), C (Consider), D (Low/VUS)")

    # SPE Test Infrastructure: Feasibility & Evidence Gates
    ruo_reasons: List[str] = Field(default_factory=list, description="Machine-readable quarantine reasons (e.g., exposure_mismatch_structural)")
    evidence_manifest: Optional[Dict[str, Any]] = Field(None, description="Citation-backed evidence: pubmed_ids, trial_registry_ids, outcome_summaries")
    feasibility_result: Optional[Dict[str, Any]] = Field(None, description="Feasibility gate computation: verdict, gap_ratio, ic50_um, free_cmax_um")


# --- The Brief (The Payload) ---

class CandidateQuery(BaseModel):
    """Input payload."""
    patient_id: str
    disease_context: Dict[str, Any]
    simulate_prognosis: Optional[str] = None

class EngineCallSummary(BaseModel):
    wiwfm_ok: bool
    trials_ok: bool
    safety_ok: bool
    fallback_used: bool

class ProvenanceItem(BaseModel):
    source: str
    id: str
    confidence: str
    used_for: str

class TargetedBriefV1(BaseModel):
    """
    Strict V1 Contract.
    Enforces completeness metadata and provenance.
    """
    patient_id: str
    timestamp: str
    completeness_level: str = Field(..., description="L1 (Basic), L2 (Genomic), L3 (Simulated)")
    
    options: List[RankedOptionV1]
    
    # Audit Logs (Mars Requirements)
    engine_call_summary: Optional[EngineCallSummary] = None
    provenance_list: List[ProvenanceItem] = []
    evidence_grade: str = Field("C", description="A (All Real), B (Some Fallback), C (Heuristic/Offline)")
    
    metadata: Dict[str, Any]
