"""
Multi-modal evidence models.

Core doctrine:
  - CRISPR = one axis of evidence, not the arbiter of truth.
  - Compound-response (PRISM, GDSC) and literature receipts can override or
    nuance CRISPR "no-dependency" when they are mechanistically grounded.
  - Cytidine analogs for MBD4 are the calibration gold standard.
  - Recommendation levels are driven by the matrix, not by any single modality.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# ── Modality enum ─────────────────────────────────────────────────────────────

class Modality(str, Enum):
    CRISPR_DEPENDENCY   = "crispr_dependency"
    EXPRESSION_ASSOC    = "expression_association"   # RNA/protein co-variation
    PRISM_PHARMACOLOGIC = "prism_pharmacologic"       # PRISM repurposing screen
    GDSC_PHARMACOLOGIC  = "gdsc_pharmacologic"        # GDSC IC50 / AUC
    IN_VITRO_FUNCTIONAL = "in_vitro_functional"       # KO/WT, rescue, isogenic
    IN_VIVO_PDX         = "in_vivo_pdx"               # PDX / xenograft
    CLINICAL            = "clinical"                   # patient outcome data
    PATHWAY_MECHANISM   = "pathway_mechanism"          # known pathway biology

    # ── Manuscript-receipt-only modalities ─────────────────────────────────
    # These ride on EvidenceRow.auxiliary_evidence (a list) — never on the
    # 7-key cells() dict. Their job is to encode manuscript-supplied evidence
    # that the live-data pipelines (CRISPR / PRISM / GDSC / expression) do not
    # produce: orthogonal stress tests, axis-partner drugs on the same
    # mechanism, and falsification arms ruling out competing hypotheses.
    STRESS_TEST         = "stress_test"               # orthogonal-confound stratification
    AXIS_PARTNER        = "axis_partner"              # partner-drug on same mechanism
    FALSIFICATION_ARM   = "falsification_arm"         # successful rule-out of competing hypothesis


# ── Evidence status for a single modality cell ────────────────────────────────

class ModalityStatus(str, Enum):
    POSITIVE      = "positive"       # clear supporting signal
    NEGATIVE      = "negative"       # tested, no signal
    MIXED         = "mixed"          # contradictory / context-dependent
    MISSING       = "missing"        # not interrogated / data unavailable
    CONFOUNDED    = "confounded"     # signal exists but is MSI/MMR or other confound


# ── Single modality evidence cell ─────────────────────────────────────────────

class ModalityEvidence(BaseModel):
    """One cell in the evidence matrix: (candidate_axis, modality)."""

    # Reject unknown kwargs — catches stale ``delta_ic50_log2`` references after
    # the rename to ``delta_ln_ic50`` and any future drift on this contract.
    model_config = ConfigDict(extra="forbid")

    modality: Modality
    status: ModalityStatus = ModalityStatus.MISSING

    # Quantitative fields — only those relevant to this modality are filled
    delta_dep: Optional[float] = Field(None, description="Chronos delta-dependency (CRISPR)")
    p_value: Optional[float] = None
    fdr: Optional[float] = None
    effect_size: Optional[float] = Field(None, description="Cohen's d or similar")
    n_mut: Optional[int] = None
    n_wt: Optional[int] = None

    # Pharmacologic fields
    delta_auc: Optional[float] = Field(None, description="ΔAUC or ΔZ-score (drug screen)")
    delta_ln_ic50: Optional[float] = Field(
        None,
        description=(
            "Δ in natural-log IC50 (mutant minus WT); negative = mutant more sensitive. "
            "Renamed from delta_ic50_log2 to match GDSC loader (gdsc_biomarker_stratify) "
            "which emits LN_IC50 deltas, not log2. Full rename across the codebase, "
            "no shim retained."
        ),
    )
    drug_screen_dataset: Optional[str] = None   # "PRISM_repurposing", "GDSC1", etc.
    stratifier: Optional[str] = Field(
        None,
        description="Stratification used: 'MBD4_LOF_vs_WT', 'MSI_H_vs_MSS', etc.",
    )
    metric: Optional[str] = Field(
        None,
        description=(
            "Free-text label for the metric backing delta_ln_ic50 / delta_auc "
            "(e.g. 'LN_IC50', 'AUC', 'Z_SCORE'). Lets one cell carry one metric "
            "cleanly; multi-metric receipts use auxiliary_evidence list."
        ),
    )

    # Narrative / receipt
    summary: Optional[str] = Field(None, description="Human-readable evidence summary")
    pmids: List[str] = Field(default_factory=list)
    is_confound_flagged: bool = Field(
        False, description="True if signal may be MSI/MMR confounded not MBD4-specific"
    )
    notes: Optional[str] = None

    # ── Provenance ─────────────────────────────────────────────────────────
    # Distinguishes a manuscript-supplied receipt cell from a live-data cell
    # (CRISPR/PRISM/GDSC pipeline output) or a rule-based cell. Frontend +
    # drug-bridge can use this to label "On page because static panel" vs
    # "On page because manuscript-backed recommendation".
    origin_system: str = Field(
        "manuscript_receipt",
        description=(
            "Provenance of this evidence cell. One of: "
            "'manuscript_receipt' | 'live_gdsc' | 'live_prism' | 'live_crispr' | "
            "'evo2_rule' | 'rs_heuristic' | 'kb_inference' | 'static_panel' | 'unknown'."
        ),
    )


# ── Candidate axis row ────────────────────────────────────────────────────────

class CandidateAxis(str, Enum):
    """Standard candidate therapy axes for MBD4-related biology."""
    CYTIDINE_ANALOGS = "cytidine_analogs"    # Gemcitabine, cytarabine — calibration gold std
    PARP_INHIBITORS  = "parp_inhibitors"     # Olaparib, niraparib, talazoparib, rucaparib
    ATR_WEE1         = "atr_wee1"            # ATR/WEE1 inhibitors (checkpoint replication)
    WRN              = "wrn"                 # WRN helicase (MSI-context SL)
    IMMUNOTHERAPY    = "immunotherapy"       # PD-1/PD-L1 (hypermutator / MSI-H)
    PKMYT1           = "pkmyt1"              # PKMYT1 checkpoint kinase — RS-specific SL
    CUSTOM           = "custom"              # Any gene/drug pair injected at query time


# ── Full row in the evidence matrix ──────────────────────────────────────────

class EvidenceRow(BaseModel):
    """One candidate axis with all modality cells filled or marked MISSING."""

    axis: CandidateAxis
    axis_label: str   # human-readable (e.g. "PARP Inhibitors (olaparib, niraparib)")
    mechanism: str    # pathway biology / known roles

    # One cell per modality
    crispr: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.CRISPR_DEPENDENCY)
    )
    expression: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.EXPRESSION_ASSOC)
    )
    prism: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.PRISM_PHARMACOLOGIC)
    )
    gdsc: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.GDSC_PHARMACOLOGIC)
    )
    in_vitro: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.IN_VITRO_FUNCTIONAL)
    )
    in_vivo: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.IN_VIVO_PDX)
    )
    clinical: ModalityEvidence = Field(
        default_factory=lambda: ModalityEvidence(modality=Modality.CLINICAL)
    )

    # ── Auxiliary evidence (open-ended list) ───────────────────────────────
    # Open-ended list of manuscript-receipt cells that the fixed 7-key cells()
    # dict cannot hold: stress tests, axis partners, falsification arms, and
    # any future modality types added under the manuscript-receipt origin.
    # _weighted_score() and _n_positive_modalities() in modality_fuser.py sum
    # over this list in a separate pass from cells(); the existing 7-modality
    # rubric is unchanged.
    auxiliary_evidence: List[ModalityEvidence] = Field(
        default_factory=list,
        description=(
            "Auxiliary manuscript-receipt cells (stress_test / axis_partner / "
            "falsification_arm modalities). Counted by the fuser in a parallel "
            "summation pass; not surfaced through cells()."
        ),
    )

    # ── Manuscript claim typing ────────────────────────────────────────────
    # Typed annotation that lets downstream consumers distinguish a
    # manuscript-backed primary candidate from generic pathway alignment
    # without changing tier semantics.
    manuscript_claim_type: Optional[str] = Field(
        None,
        description=(
            "Manuscript-level claim type for this row. One of: "
            "'validated_benchmark' | 'primary_new_candidate_axis' | "
            "'falsified_mechanism' | 'confounded_signal' | None. "
            "None = no manuscript claim attached (live-data-only row)."
        ),
    )

    # ── Falsification narrative ────────────────────────────────────────────
    # First-class prose attached to rows where manuscript_claim_type ==
    # "falsified_mechanism". Sourced from literature_receipts._FALSIFICATION_NARRATIVES
    # at Step 4d of matrix_builder. Rendered verbatim by the fuser's
    # _build_interpretation() so a tumor-board reader sees explicitly which
    # standard-of-care drugs are being disqualified and why.
    falsification_narrative: Optional[str] = Field(
        None,
        description=(
            "User-facing prose explaining why this axis is being actively "
            "disqualified by manuscript evidence (when claim type is "
            "'falsified_mechanism'). None for all other axes."
        ),
    )

    # Derived
    overall_evidence_level: Optional[str] = Field(
        None,
        description="High / Moderate / Mechanistic-only / Negative (computed by fuser)",
    )
    recommendation_tier: Optional[str] = Field(
        None,
        description="Validated SL lever / Strong candidate / Mechanistic candidate / Not supported",
    )
    tier_fusion_rule_id: Optional[str] = Field(
        None,
        description="Stable branch id from modality_fuser tier assignment (audit).",
    )
    tier_fusion_rule_detail: Optional[str] = Field(
        None,
        description="n_positive, weighted score, modality statuses, and branch rationale.",
    )
    mechanistic_hypothesis_note: Optional[str] = Field(
        None,
        description="Explicit: pathway text / summaries ≠ ModalityStatus.POSITIVE.",
    )
    bridge_recommended_drugs_policy: Optional[str] = Field(
        None,
        description="eligible_matrix_positive_tier | excluded_negative_tier (v3_contract drug gate).",
    )
    interpretation: Optional[str] = None
    crispr_pharmacologic_agreement: Optional[str] = Field(
        None,
        description="'agree_positive' | 'agree_negative' | 'disagree_crispr_neg_pharma_pos' | "
                    "'disagree_crispr_pos_pharma_neg' | 'insufficient_data'",
    )

    def cells(self) -> Dict[str, ModalityEvidence]:
        return {
            "crispr": self.crispr,
            "expression": self.expression,
            "prism": self.prism,
            "gdsc": self.gdsc,
            "in_vitro": self.in_vitro,
            "in_vivo": self.in_vivo,
            "clinical": self.clinical,
        }

    def positive_modalities(self) -> List[str]:
        return [k for k, v in self.cells().items() if v.status == ModalityStatus.POSITIVE]

    def missing_modalities(self) -> List[str]:
        return [k for k, v in self.cells().items() if v.status == ModalityStatus.MISSING]

    # ── Auxiliary-evidence helpers ─────────────────────────────────────────
    # These pair with the fuser's parallel summation pass over
    # ``auxiliary_evidence`` and the typed ``manuscript_claim_type`` branch.
    def auxiliary_positive_modalities(self) -> List[str]:
        """Modality names of POSITIVE auxiliary cells (duplicates allowed)."""
        return [
            ev.modality.value
            for ev in self.auxiliary_evidence
            if ev.status == ModalityStatus.POSITIVE
        ]

    def auxiliary_stress_test_count(self) -> int:
        """Count POSITIVE stress_test cells in auxiliary_evidence."""
        return sum(
            1
            for ev in self.auxiliary_evidence
            if ev.modality == Modality.STRESS_TEST
            and ev.status == ModalityStatus.POSITIVE
        )


# ── Combinatorial vulnerability ───────────────────────────────────────────────

class CombinationVulnerability(BaseModel):
    """
    Two-pathway convergence creating emergent SL that neither pathway alone produces.

    Examples:
      BER deficiency (MBD4-LOF) × checkpoint inhibition (ATR/WEE1):
        Neither pathway alone reaches Strong, but combined they create mitotic catastrophe.
      Chromatin remodeling loss (ARID1A-LOF) × ATR checkpoint:
        REALIZED — CRISPR data present, combined tier = Strong.
    """
    pathway_a: str                     # e.g. "BER_deficiency"
    pathway_a_gene: str                # e.g. "MBD4"
    pathway_b: str                     # e.g. "checkpoint_inhibition"
    pathway_b_targets: List[str]       # e.g. ["ATR", "CHK1", "WEE1"]
    convergence_mechanism: str         # e.g. "mitotic_catastrophe"

    pathway_a_alone_tier: str          # What pathway A gets alone (e.g. "Mechanistic candidate only")
    pathway_b_alone_tier: str          # What pathway B gets alone (e.g. "Mechanistic candidate only")
    combined_tier: Optional[str] = None  # Projected combined tier (None = insufficient data)

    data_gaps: List[str] = Field(default_factory=list)
    # Exact data needed to unlock combinatorial tier. Empty = tier already realized.

    rs_score: Optional[float] = None   # RS score for this combination
    rs_level: Optional[str] = None     # RS level

    rationale: str                     # One-paragraph mechanistic chain


# ── Full evidence matrix ──────────────────────────────────────────────────────

class EvidenceMatrix(BaseModel):
    """Complete multi-modal evidence matrix for a query gene."""

    query_gene: str
    cancer_type: Optional[str] = None
    depmap_release: str = "unknown"
    rows: List[EvidenceRow] = Field(default_factory=list)
    calibration_axis: str = Field(
        "cytidine_analogs",
        description="The gold-standard axis used to define 'high evidence' threshold",
    )
    gold_standard_summary: Optional[str] = Field(
        None,
        description="One-paragraph description of the calibration axis evidence pattern",
    )
    notes: List[str] = Field(default_factory=list)
    rs_score: Optional[Any] = Field(
        None,
        description="RSScore object if rs_features were provided in the query input",
    )
    combination_vulnerabilities: List["CombinationVulnerability"] = Field(
        default_factory=list,
        description="Combinatorial two-pathway vulnerabilities detected for this gene/cancer context",
    )

    def get_row(self, axis: CandidateAxis) -> Optional[EvidenceRow]:
        for r in self.rows:
            if r.axis == axis:
                return r
        return None

    def recommendation_summary(self) -> Dict[str, str]:
        """Quick lookup: axis_label → recommendation_tier."""
        return {r.axis_label: (r.recommendation_tier or "Unknown") for r in self.rows}


# ── Multi-modal query input ───────────────────────────────────────────────────

class MultiModalQueryInput(BaseModel):
    """Input to the multi-modal analysis endpoint."""

    gene: str = Field(..., description="Hugo gene symbol (e.g. MBD4)")
    mutation_type: str = Field("loss_of_function")
    cancer_type: Optional[str] = None
    axes: List[CandidateAxis] = Field(
        default_factory=lambda: list(CandidateAxis),
        description="Which candidate axes to evaluate. Defaults to all.",
    )
    include_pharmacologic_stratification: bool = True
    include_literature_receipts: bool = True
    include_calibration_narrative: bool = True
    # Stratification sub-filters
    stratify_by_msi: bool = Field(
        True,
        description="Separately stratify pharmacologic screens by MSI-H vs MSS",
    )
    # RS context — optional patient replication stress profile
    rs_features: Optional[Any] = Field(
        None,
        description=(
            "RSFeatureSet: patient genomic features for Replication Stress scoring. "
            "When provided, RS score is computed and used to modulate tier assignment "
            "for ATR/WEE1 and PKMYT1 axes only. "
            "Import RSFeatureSet from sl_agent.multimodal.replication_stress."
        ),
    )


# ── Multi-modal analysis result ───────────────────────────────────────────────

class ModalityAgreementReport(BaseModel):
    """Structured report on where CRISPR and pharmacologic screens agree/disagree."""
    axis_label: str
    agreement_category: str
    crispr_summary: str
    pharmacologic_summary: str
    interpretation_change: bool = Field(
        False,
        description="True if the disagreement materially changes our conclusion",
    )
    conclusion: str


class MultiModalResult(BaseModel):
    """Top-level output of the multi-modal analysis pipeline."""

    query_gene: str
    cancer_type: Optional[str]
    evidence_matrix: EvidenceMatrix
    agreement_report: List[ModalityAgreementReport]
    updated_narrative: str = Field(
        ...,
        description="Updated interpretation referencing all modalities explicitly",
    )
    recommendation_map: Dict[str, str] = Field(
        default_factory=dict,
        description="axis_label → recommendation_tier mapping",
    )
    guardrails_applied: List[str] = Field(
        default_factory=list,
        description="List of guardrail rules that were triggered during analysis",
    )
    warnings: List[str] = Field(default_factory=list)
