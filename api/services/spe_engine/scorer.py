"""
SPE Scorer — Deterministic scoring pipeline for HGSOC subgroup stratification.

Productized from: publications/11-artistry7-hgsoc-subgroup/scripts/validate_gse32062.py
All computations use frozen discovery thresholds (hgsoc_tcga_gdc, n=427).

Input: Dict[str, float] mapping gene symbols to expression values (log2 TPM or z-scored).
Output: SPEResult with M2, metformin, composite scores + tier assignment.

RUO: Research Use Only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .gene_panels import (
    ALL_PANEL_GENES,
    AMPK_OUTPUT_GENES,
    IGF1_SIGNAL_GENES,
    M2_EXPLORATORY_PLATINUM_AUROC,
    M2_PRODUCT_LABEL,
    M2_RISK_GENES_NEG,
    M2_RISK_GENES_POS,
    METFORMIN_WEIGHTS,
    MTOR_OUTPUT_GENES,
    PRODUCT_FORBIDDEN_M2_PLATINUM_AS_IO,
    SPE_COMPOSITE_WEIGHTS,
    TRANSPORT_NEG_GENES,
    TRANSPORT_POS_GENES,
)

# ==========================================================================
# Discovery-frozen thresholds (hgsoc_tcga_gdc, stats_manifest.json)
# ==========================================================================
DISCOVERY_THRESHOLDS = {
    "m2_risk_min": -5.685405481207688,
    "m2_risk_max": 4.071524654531012,
    "metformin_min": -0.9094129701767772,
    "metformin_max": 0.8821480156199859,
    "spe_composite_p50": 0.5863124496273246,
    "spe_composite_p75": 0.6780641936804825,
}


# ==========================================================================
# Result container
# ==========================================================================
@dataclass
class SPEResult:
    """Output of the SPE scoring pipeline."""

    m2_risk_score: float
    metformin_score: float
    spe_composite: float
    tier: str  # TIER_1_TRIPLE | TIER_2_DUAL | TIER_3_NONE
    genes_available: int
    genes_missing: List[str]
    ccne1_amp: bool
    mbd4_silent: bool
    gate_status: str  # SCORED | PARTIAL | LOCKED_NO_EXPRESSION
    provenance: Dict[str, str] = field(default_factory=lambda: {
        "thresholds_source": "hgsoc_tcga_gdc (frozen, not refit)",
        "scoring_version": "1.0.0",
        "status": "RUO",
        # Hard gate: M2 exploratory platinum AUROC must never be sold as IO hot/cold
        "PRODUCT_FORBIDDEN_M2_PLATINUM_AS_IO": str(PRODUCT_FORBIDDEN_M2_PLATINUM_AS_IO),
        "m2_product_label": M2_PRODUCT_LABEL,
        "m2_exploratory_platinum_auroc": str(M2_EXPLORATORY_PLATINUM_AUROC),
    })


# ==========================================================================
# Low-level scoring functions
# ==========================================================================
def _signature_mean(expr: Dict[str, float], genes: Sequence[str]) -> float:
    """Mean expression of available genes. Returns 0.0 if none available."""
    vals = [expr[g] for g in genes if g in expr]
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _minmax_normalize(value: float, lo: float, hi: float) -> float:
    """Clip and normalize to [0, 1] using discovery min/max."""
    if hi - lo <= 1e-12:
        return 0.0
    clamped = max(lo, min(hi, value))
    return (clamped - lo) / (hi - lo)


def compute_m2_risk_score(expr: Dict[str, float]) -> float:
    """
    M2 macrophage immunosuppression score.
    Formula: mean(POS genes) - mean(NEG genes)

    PRODUCT_FORBIDDEN: Do not interpret this score as IO/pembro hot-cold.
    Exploratory M2-on-platinum (GSE63885) AUROC≈0.54 is NOT an IO product metric
    (see PRODUCT_FORBIDDEN_M2_PLATINUM_AS_IO / M2_PRODUCT_LABEL).
    """
    pos = _signature_mean(expr, M2_RISK_GENES_POS)
    neg = _signature_mean(expr, M2_RISK_GENES_NEG)
    return pos - neg


def compute_metformin_score(expr: Dict[str, float]) -> float:
    """
    Metformin sensitivity composite score.
    Formula: 0.35*mTOR + 0.25*(-AMPK) + 0.20*IGF + 0.15*transport_pos + 0.05*(-transport_neg)
    """
    w = METFORMIN_WEIGHTS
    mtor = _signature_mean(expr, MTOR_OUTPUT_GENES)
    ampk_inv = -_signature_mean(expr, AMPK_OUTPUT_GENES)
    igf = _signature_mean(expr, IGF1_SIGNAL_GENES)
    transport_pos = _signature_mean(expr, TRANSPORT_POS_GENES)
    transport_neg_inv = -_signature_mean(expr, TRANSPORT_NEG_GENES)

    return (
        w["mtor"] * mtor
        + w["ampk_inv"] * ampk_inv
        + w["igf"] * igf
        + w["transport_pos"] * transport_pos
        + w["transport_neg_inv"] * transport_neg_inv
    )


def compute_spe_composite(
    m2_risk: float,
    metformin: float,
    ccne1_amp: bool = False,
    mbd4_silent: bool = False,
) -> float:
    """
    SPE composite score using discovery-frozen normalization.
    Formula: 0.50*M2_norm + 0.50*MET_norm + 0.20*CCNE1 + 0.10*MBD4
    """
    t = DISCOVERY_THRESHOLDS
    w = SPE_COMPOSITE_WEIGHTS

    m2_norm = _minmax_normalize(m2_risk, t["m2_risk_min"], t["m2_risk_max"])
    met_norm = _minmax_normalize(metformin, t["metformin_min"], t["metformin_max"])

    return (
        w["m2_norm"] * m2_norm
        + w["met_norm"] * met_norm
        + w["ccne1_amp"] * int(ccne1_amp)
        + w["mbd4_silent"] * int(mbd4_silent)
    )


def assign_tier(spe_composite: float) -> str:
    """
    Assign risk tier using discovery-frozen percentile thresholds.
    p75+ → TIER_1_TRIPLE, p50-p75 → TIER_2_DUAL, <p50 → TIER_3_NONE
    """
    t = DISCOVERY_THRESHOLDS
    if spe_composite >= t["spe_composite_p75"]:
        return "TIER_1_TRIPLE"
    elif spe_composite >= t["spe_composite_p50"]:
        return "TIER_2_DUAL"
    return "TIER_3_NONE"


# ==========================================================================
# High-level patient scoring
# ==========================================================================
def score_patient(
    expr: Optional[Dict[str, float]] = None,
    ccne1_amp: bool = False,
    mbd4_silent: bool = False,
) -> SPEResult:
    """
    Score a patient using the SPE pipeline.

    Args:
        expr: Dict mapping gene symbols to expression values.
              If None or empty, the gate returns LOCKED_NO_EXPRESSION
              (MBD4/CCNE1 boosts still contribute a partial signal).
        ccne1_amp: Whether CCNE1 copy number amplification is detected.
        mbd4_silent: Whether MBD4 is silenced (germline or somatic).

    Returns:
        SPEResult with full scoring breakdown.
    """
    # Determine gene coverage
    if expr is None:
        expr = {}

    available = [g for g in ALL_PANEL_GENES if g in expr]
    missing = [g for g in ALL_PANEL_GENES if g not in expr]
    n_available = len(available)

    # Gate logic: no expression data at all
    if n_available == 0:
        # Can still compute partial signal from genomic boosts
        partial_spe = (
            SPE_COMPOSITE_WEIGHTS["ccne1_amp"] * int(ccne1_amp)
            + SPE_COMPOSITE_WEIGHTS["mbd4_silent"] * int(mbd4_silent)
        )
        return SPEResult(
            m2_risk_score=0.0,
            metformin_score=0.0,
            spe_composite=partial_spe,
            tier="UNSCORED",
            genes_available=0,
            genes_missing=missing,
            ccne1_amp=ccne1_amp,
            mbd4_silent=mbd4_silent,
            gate_status="LOCKED_NO_EXPRESSION",
        )

    # Compute sub-scores
    m2 = compute_m2_risk_score(expr)
    met = compute_metformin_score(expr)
    spe = compute_spe_composite(m2, met, ccne1_amp, mbd4_silent)
    tier = assign_tier(spe)

    # Determine gate status
    coverage = n_available / len(ALL_PANEL_GENES)
    gate_status = "SCORED" if coverage >= 0.8 else "PARTIAL"

    return SPEResult(
        m2_risk_score=m2,
        metformin_score=met,
        spe_composite=spe,
        tier=tier,
        genes_available=n_available,
        genes_missing=missing,
        ccne1_amp=ccne1_amp,
        mbd4_silent=mbd4_silent,
        gate_status=gate_status,
    )
