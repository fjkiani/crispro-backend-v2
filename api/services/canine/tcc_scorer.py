"""
TCC Scorer — Canine Transitional Cell Carcinoma drug recommendation engine.

Input:
  - expr: Dict[str, float] — gene symbol → expression value (log2 TPM or DESeq-normalized)
  - braf_status: Optional[str] — "BRAF_V595E_positive" | "BRAF_WT" | None (unknown)
  - breed: Optional[str] — breed name (see TCC_BRAF_BREED_PRIORS for valid keys)
  - msh2_loss: Optional[bool] — True if MSH2 biallelic loss confirmed by sequencing

Output:
  - TCCResult with ranked drug recommendations, subtype call, and evidence summary

Clinical output format:
  drug → dose → mechanism → evidence_tier → BRAF_requirement → breed_note → proof

Discovery thresholds frozen from GSE110661 (Dhawan 2018 PLOS Genetics, n=33).
log2FC reference values: tumor vs normal, DESeq-normalized.

RUO: Research Use Only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any

from .tcc_gene_panels import (
    TCC_DRUG_PANEL,
    TCC_BRAF_BREED_PRIORS,
    TCC_COX2_GENES,
    TCC_LUMINAL_MARKERS,
    TCC_BASAL_MARKERS,
    TCC_PROLIFERATION_MARKERS,
    TCC_IMMUNE_MARKERS,
    TCC_PANEL_GENES_TIER_A,
    TCC_PANEL_GENES_TIER_B,
    TCC_PANEL_GENES_TIER_C,
    ALL_TCC_PANEL_GENES,
)

# ==========================================================================
# Discovery-frozen thresholds (GSE110661, Dhawan 2018, n=33)
# log2FC tumor vs normal (DESeq-normalized)
# ==========================================================================
TCC_DISCOVERY_THRESHOLDS = {
    # COX-2 pathway
    "ptgs2_log2fc_hi": 2.0,       # PTGS2 log2FC +3.09 in GSE110661; threshold for strong COX-2 signal
    "ptgs2_log2fc_lo": 0.5,
    # HER2/VEGF
    "erbb2_log2fc_hi": 1.0,       # ERBB2 log2FC +1.32 in GSE110661
    "vegfa_log2fc_hi": 1.5,       # VEGFA log2FC +2.45 in GSE110661
    # Proliferation
    "top2a_log2fc_hi": 2.5,       # TOP2A log2FC +3.66 in GSE110661
    # Immune
    "pdcd1_log2fc_hi": 1.5,       # PDCD1 log2FC +2.79 in GSE110661
    # Subtype
    "lum_bas_delta_hi": 0.5,      # Luminal if luminal_score - basal_score > 0.5
    "lum_bas_delta_lo": -0.5,     # Basal if delta < -0.5
    # BRAF prior (population-level, no expression signal)
    "braf_v595e_population_freq": 0.80,
}


# ==========================================================================
# Result container
# ==========================================================================
@dataclass
class DrugRecommendation:
    """Single drug recommendation with full clinical context."""
    rank: int
    drug: str
    verdict: str                    # PASS | QUARANTINE
    evidence_tier: str              # A | B | C
    mechanism: str
    dose_canine: str
    dose_note: str
    target_genes: List[str]
    pathway: str
    braf_requirement: Optional[str]
    subtype_preference: Optional[str]
    species_validated: bool
    score: float                    # 0-1 composite score
    score_components: Dict[str, float]
    evidence_summary: str
    evidence_refs: List[str]
    gating_flags: List[str]         # Reasons this drug was boosted or penalized
    quarantine_reason: Optional[str]


@dataclass
class TCCResult:
    """Output of the TCC scoring pipeline."""

    # Subtype
    subtype: str                    # Luminal | Basal | Indeterminate
    subtype_confidence: float       # 0-1
    lum_bas_delta: float

    # Signature scores
    cox2_score: float
    proliferation_score: float
    immune_score: float
    erbb2_vegf_score: float

    # BRAF context
    braf_status: str                # BRAF_V595E_positive | BRAF_WT | Unknown
    braf_prior_prob: float          # Prior probability of V595E given breed
    breed: str

    # MMR
    msh2_loss_confirmed: bool

    # Gene coverage
    genes_available: int
    genes_missing: List[str]
    gate_status: str                # SCORED | PARTIAL | LOCKED_NO_EXPRESSION

    # Drug recommendations (ranked, PASS only)
    recommendations: List[DrugRecommendation]

    # Quarantined drugs (always listed for transparency)
    quarantined: List[DrugRecommendation]

    provenance: Dict[str, str] = field(default_factory=lambda: {
        "discovery_dataset": "GSE110661 (Dhawan 2018 PLOS Genetics, n=33)",
        "secondary_dataset": "GSE199292 (Purdue/Knapp, n=9 Scottish Terriers)",
        "literature_refs": "Wong 2023 Genome Biol; Thomas 2023 Clin Cancer Res; Decker 2015; Grassinger 2019",
        "scoring_version": "1.0.0",
        "status": "RUO",
        "note": "log2FC thresholds frozen from GSE110661; FDR not used (pre-normalized input artifact)",
    })


# ==========================================================================
# Low-level scoring helpers (mirrors spe_engine pattern)
# ==========================================================================
def _signature_mean(expr: Dict[str, float], genes: List[str]) -> float:
    """Mean expression of available genes. Returns 0.0 if none available."""
    vals = [expr[g] for g in genes if g in expr]
    return sum(vals) / len(vals) if vals else 0.0


def _clip_normalize(value: float, lo: float, hi: float) -> float:
    """Clip to [lo, hi] and normalize to [0, 1]."""
    if hi - lo <= 1e-12:
        return 0.5
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


def _braf_prior(breed: Optional[str]) -> float:
    """Return BRAF V595E prior probability for a given breed."""
    if not breed:
        return TCC_BRAF_BREED_PRIORS["unknown"]
    key = breed.lower().replace(" ", "_").replace("-", "_")
    return TCC_BRAF_BREED_PRIORS.get(key, TCC_BRAF_BREED_PRIORS["unknown"])


# ==========================================================================
# Main scoring function
# ==========================================================================
def score_tcc(
    expr: Dict[str, float],
    braf_status: Optional[str] = None,
    breed: Optional[str] = None,
    msh2_loss: Optional[bool] = None,
) -> TCCResult:
    """
    Score a canine TCC sample and return ranked drug recommendations.

    Parameters
    ----------
    expr : Dict[str, float]
        Gene symbol → expression value (log2 TPM or DESeq-normalized log2).
        Provide as many panel genes as available; partial input is handled.
    braf_status : str, optional
        "BRAF_V595E_positive" | "BRAF_WT" | None (unknown → use breed prior)
    breed : str, optional
        Dog breed (see TCC_BRAF_BREED_PRIORS). Used to set BRAF prior if
        braf_status is unknown.
    msh2_loss : bool, optional
        True if MSH2 biallelic inactivation confirmed by sequencing.
        Required to unlock pembrolizumab recommendation.

    Returns
    -------
    TCCResult
    """
    thresholds = TCC_DISCOVERY_THRESHOLDS

    # ------------------------------------------------------------------
    # 1. Gene coverage check
    # ------------------------------------------------------------------
    available = [g for g in ALL_TCC_PANEL_GENES if g in expr]
    missing = [g for g in ALL_TCC_PANEL_GENES if g not in expr]
    n_available = len(available)
    n_total = len(ALL_TCC_PANEL_GENES)

    if n_available == 0:
        gate_status = "LOCKED_NO_EXPRESSION"
    elif n_available < n_total * 0.3:
        gate_status = "PARTIAL"
    else:
        gate_status = "SCORED"

    # ------------------------------------------------------------------
    # 2. Signature scores
    # ------------------------------------------------------------------
    lum_score = _signature_mean(expr, TCC_LUMINAL_MARKERS)
    bas_score = _signature_mean(expr, TCC_BASAL_MARKERS)
    lum_bas_delta = lum_score - bas_score

    if lum_bas_delta > thresholds["lum_bas_delta_hi"]:
        subtype = "Luminal"
        subtype_confidence = _clip_normalize(lum_bas_delta, 0.5, 3.0)
    elif lum_bas_delta < thresholds["lum_bas_delta_lo"]:
        subtype = "Basal"
        subtype_confidence = _clip_normalize(-lum_bas_delta, 0.5, 3.0)
    else:
        subtype = "Indeterminate"
        subtype_confidence = 0.5

    cox2_score = _signature_mean(expr, TCC_COX2_GENES)
    prolif_score = _signature_mean(expr, TCC_PROLIFERATION_MARKERS)
    immune_score = _signature_mean(expr, TCC_IMMUNE_MARKERS)
    erbb2_vegf_score = _signature_mean(expr, ["ERBB2", "VEGFA", "KDR"])

    # ------------------------------------------------------------------
    # 3. BRAF context
    # ------------------------------------------------------------------
    braf_prior = _braf_prior(breed)

    if braf_status == "BRAF_V595E_positive":
        resolved_braf = "BRAF_V595E_positive"
    elif braf_status == "BRAF_WT":
        resolved_braf = "BRAF_WT"
    else:
        # Unknown: use breed prior; call positive if prior >= 0.5
        resolved_braf = "BRAF_V595E_positive" if braf_prior >= 0.5 else "BRAF_WT"

    # ------------------------------------------------------------------
    # 4. Score each drug
    # ------------------------------------------------------------------
    all_recs: List[DrugRecommendation] = []

    for drug_name, drug_meta in TCC_DRUG_PANEL.items():
        score, components, flags = _score_drug(
            drug_name=drug_name,
            drug_meta=drug_meta,
            expr=expr,
            subtype=subtype,
            cox2_score=cox2_score,
            prolif_score=prolif_score,
            immune_score=immune_score,
            erbb2_vegf_score=erbb2_vegf_score,
            resolved_braf=resolved_braf,
            braf_prior=braf_prior,
            msh2_loss=msh2_loss,
            thresholds=thresholds,
        )

        rec = DrugRecommendation(
            rank=0,  # assigned after sorting
            drug=drug_name,
            verdict=drug_meta["verdict"],
            evidence_tier=drug_meta["tier"] or "QUARANTINE",
            mechanism=drug_meta["mechanism"],
            dose_canine=drug_meta["dose_canine"] or "N/A",
            dose_note=drug_meta["dose_note"] or "N/A",
            target_genes=drug_meta["target_genes"],
            pathway=drug_meta["pathway"],
            braf_requirement=drug_meta["braf_requirement"],
            subtype_preference=drug_meta["subtype_preference"],
            species_validated=drug_meta["species_validated"],
            score=score,
            score_components=components,
            evidence_summary=drug_meta["evidence_summary"],
            evidence_refs=drug_meta["evidence_refs"],
            gating_flags=flags,
            quarantine_reason=drug_meta["quarantine_reason"],
        )
        all_recs.append(rec)

    # ------------------------------------------------------------------
    # 5. Separate PASS vs QUARANTINE, rank PASS by score
    # ------------------------------------------------------------------
    pass_recs = sorted(
        [r for r in all_recs if r.verdict == "PASS"],
        key=lambda r: r.score,
        reverse=True,
    )
    quarantine_recs = [r for r in all_recs if r.verdict == "QUARANTINE"]

    for i, rec in enumerate(pass_recs):
        rec.rank = i + 1

    return TCCResult(
        subtype=subtype,
        subtype_confidence=round(subtype_confidence, 4),
        lum_bas_delta=round(lum_bas_delta, 4),
        cox2_score=round(cox2_score, 4),
        proliferation_score=round(prolif_score, 4),
        immune_score=round(immune_score, 4),
        erbb2_vegf_score=round(erbb2_vegf_score, 4),
        braf_status=resolved_braf,
        braf_prior_prob=round(braf_prior, 3),
        breed=breed or "unknown",
        msh2_loss_confirmed=bool(msh2_loss),
        genes_available=n_available,
        genes_missing=missing,
        gate_status=gate_status,
        recommendations=pass_recs,
        quarantined=quarantine_recs,
    )


# ==========================================================================
# Per-drug scoring logic
# ==========================================================================
def _score_drug(
    drug_name: str,
    drug_meta: Dict[str, Any],
    expr: Dict[str, float],
    subtype: str,
    cox2_score: float,
    prolif_score: float,
    immune_score: float,
    erbb2_vegf_score: float,
    resolved_braf: str,
    braf_prior: float,
    msh2_loss: Optional[bool],
    thresholds: Dict[str, float],
) -> Tuple[float, Dict[str, float], List[str]]:
    """
    Compute a 0-1 score for a single drug given the sample context.
    Returns (score, components_dict, gating_flags).
    """
    if drug_meta["verdict"] == "QUARANTINE":
        return 0.0, {}, ["QUARANTINED"]

    components: Dict[str, float] = {}
    flags: List[str] = []
    score = 0.0

    # Base score from evidence tier
    tier_base = {"A": 0.80, "B": 0.60, "C": 0.40}.get(drug_meta["tier"], 0.40)
    components["tier_base"] = tier_base
    score = tier_base

    # ------------------------------------------------------------------
    # Drug-specific scoring logic
    # ------------------------------------------------------------------
    if drug_name == "piroxicam":
        # COX-2 signal: PTGS2 expression
        ptgs2_expr = expr.get("PTGS2", 0.0)
        cox2_boost = _clip_normalize(ptgs2_expr, 0.0, 3.0) * 0.20
        components["cox2_boost"] = cox2_boost
        score += cox2_boost
        if ptgs2_expr > thresholds["ptgs2_log2fc_hi"]:
            flags.append(f"PTGS2 highly expressed (log2={ptgs2_expr:.2f})")

    elif drug_name == "toceranib":
        # VEGFA + ERBB2 signal
        vegfa_expr = expr.get("VEGFA", 0.0)
        erbb2_expr = expr.get("ERBB2", 0.0)
        rtk_boost = _clip_normalize(
            (vegfa_expr + erbb2_expr) / 2, 0.0, 2.0
        ) * 0.20
        components["rtk_boost"] = rtk_boost
        score += rtk_boost
        if subtype == "Luminal":
            subtype_boost = 0.05
            components["luminal_boost"] = subtype_boost
            score += subtype_boost
            flags.append("Luminal subtype: ERBB2 enriched")
        if vegfa_expr > thresholds["vegfa_log2fc_hi"]:
            flags.append(f"VEGFA highly expressed (log2={vegfa_expr:.2f})")

    elif drug_name == "trametinib":
        # MEK inhibitor: works for BRAF V595E, MAP2K1 del, NRAS
        mapk_boost = 0.0
        if resolved_braf == "BRAF_V595E_positive":
            mapk_boost = 0.15
            flags.append(f"BRAF V595E positive (prior={braf_prior:.0%})")
        elif resolved_braf == "BRAF_WT":
            # MAP2K1 or NRAS may still be active
            mapk_boost = 0.08
            flags.append("BRAF-WT: MAP2K1/NRAS pathway still targetable")
        components["mapk_boost"] = mapk_boost
        score += mapk_boost
        # Preferred over vemurafenib (no paradoxical resistance)
        flags.append("Preferred over vemurafenib (no paradoxical resistance)")

    elif drug_name == "sorafenib":
        # BRAF V595E required for full score
        if resolved_braf == "BRAF_V595E_positive":
            braf_boost = 0.15
            components["braf_boost"] = braf_boost
            score += braf_boost
            flags.append(f"BRAF V595E positive (prior={braf_prior:.0%})")
        else:
            penalty = -0.10
            components["braf_wt_penalty"] = penalty
            score += penalty
            flags.append("BRAF-WT: reduced sorafenib benefit expected")
        vegfa_expr = expr.get("VEGFA", 0.0)
        if vegfa_expr > thresholds["vegfa_log2fc_hi"]:
            vegf_boost = 0.05
            components["vegf_boost"] = vegf_boost
            score += vegf_boost

    elif drug_name == "metformin":
        # mTOR expression
        mtor_expr = expr.get("MTOR", 0.0)
        mtor_boost = _clip_normalize(mtor_expr, 0.0, 1.5) * 0.10
        components["mtor_boost"] = mtor_boost
        score += mtor_boost
        flags.append("Combination rationale: piroxicam + metformin (COX-2 + mTOR dual blockade)")

    elif drug_name == "doxorubicin":
        # TOP2A expression
        top2a_expr = expr.get("TOP2A", 0.0)
        top2a_boost = _clip_normalize(top2a_expr, 0.0, 4.0) * 0.15
        components["top2a_boost"] = top2a_boost
        score += top2a_boost
        if top2a_expr > thresholds["top2a_log2fc_hi"]:
            flags.append(f"TOP2A highly expressed (log2={top2a_expr:.2f})")

    elif drug_name == "pembrolizumab":
        # GATE: MSH2 loss required for recommendation
        if msh2_loss is True:
            msh2_boost = 0.25
            components["msh2_loss_boost"] = msh2_boost
            score += msh2_boost
            flags.append("MSH2 biallelic loss confirmed → MMR-deficient → pembrolizumab eligible")
        elif msh2_loss is False:
            penalty = -0.30
            components["msh2_intact_penalty"] = penalty
            score += penalty
            flags.append("MSH2 intact: pembrolizumab benefit unlikely without MMR-D")
        else:
            # Unknown MSH2 status: apply prior (10% prevalence)
            prior_boost = 0.10 * 0.25  # 10% chance of MSH2 loss × boost
            components["msh2_prior_boost"] = prior_boost
            score += prior_boost
            flags.append("MSH2 status unknown: confirm by sequencing before use (10% prior)")
        # PD-1 expression
        pdcd1_expr = expr.get("PDCD1", 0.0)
        if pdcd1_expr > thresholds["pdcd1_log2fc_hi"]:
            immune_boost = 0.05
            components["immune_infiltrate_boost"] = immune_boost
            score += immune_boost
            flags.append(f"PDCD1 elevated (log2={pdcd1_expr:.2f}): immune infiltrate present")

    # Clip final score to [0, 1]
    score = max(0.0, min(1.0, score))
    components["final"] = round(score, 4)

    return round(score, 4), components, flags
