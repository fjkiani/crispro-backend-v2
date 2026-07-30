"""
IO Profile Card Generator v0.2
===============================
Computes IO pathway scores and places them within real population distributions.
Uses scipy interpolation for honest percentiles, not bucket rounding.
"""
from typing import Dict, Any, Optional
import numpy as np
import pandas as pd
from scipy.interpolate import interp1d

from api.services.efficacy_orchestrator.io_pathway_model import compute_io_pathway_scores
from api.services.io_engine.model_receipt import MODEL_RECEIPT
from api.services.io_engine.domain_registry import get_domain_config, DomainStatus


# The 3 pathways we have real data for
SCORED_PATHWAYS = ["TIL_INFILTRATION", "T_EFFECTOR", "EXHAUSTION"]


def _interpolate_percentile(score: float, bands: dict) -> float:
    """
    Estimate percentile using linear interpolation across known quantile anchors.
    This is NOT the 6-bucket garbage the last agent wrote.
    """
    anchors_pct = [0, 10, 25, 50, 75, 90, 100]
    # Estimate min/max from Q10/Q90 spread
    q10, q25, med = bands["q10"], bands["q25"], bands["median"]
    q75, q90 = bands["q75"], bands["q90"]
    est_min = q10 - (q25 - q10)  # extrapolate below
    est_max = q90 + (q90 - q75)  # extrapolate above
    anchors_val = [est_min, q10, q25, med, q75, q90, est_max]

    fn = interp1d(anchors_val, anchors_pct, kind="linear",
                  fill_value=(0, 100), bounds_error=False)
    return float(np.clip(fn(score), 0, 100))


def _classify(percentile: float) -> str:
    """Hot / Intermediate / Cold — actionable, not academic."""
    if percentile >= 75:
        return "HOT"
    if percentile <= 25:
        return "COLD"
    return "INTERMEDIATE"


def generate_io_profile_card(
    expr_data: Dict[str, float],
    cancer_type: str,
) -> Dict[str, Any]:
    """
    Build an IO profile card grounded in real population data.

    Args:
        expr_data: {gene_symbol: expression_value}
        cancer_type: e.g. "High-Grade Serous Ovarian Carcinoma"

    Returns:
        Fully-structured profile card dict.
    """
    # 1. Compute raw pathway scores using the existing validated utility
    df_expr = pd.DataFrame([expr_data]).T
    raw_scores = compute_io_pathway_scores(df_expr)  # returns dict

    # 2. Resolve domain
    domain_cfg = get_domain_config(cancer_type)
    status: DomainStatus = domain_cfg["status"]

    # Pick the right reference population
    if status == DomainStatus.DIRECTIONAL:
        domain_key = "melanoma"
    elif status == DomainStatus.PROFILED:
        domain_key = "ovarian"
    else:
        domain_key = None

    receipt = MODEL_RECEIPT["domains"].get(domain_key, {}) if domain_key else {}
    ref_bands = receipt.get("bands", {})

    # 3. Score each pathway
    pathway_profiles = []
    for pw in SCORED_PATHWAYS:
        score_val = raw_scores.get(pw)
        if score_val is None or (isinstance(score_val, float) and np.isnan(score_val)):
            pathway_profiles.append({
                "pathway": pw,
                "score": None,
                "percentile": None,
                "classification": "NO_DATA",
            })
            continue

        pw_bands = ref_bands.get(pw)
        if pw_bands:
            pct = round(_interpolate_percentile(score_val, pw_bands), 1)
            cls = _classify(pct)
        else:
            pct = None
            cls = "NO_REF"

        pathway_profiles.append({
            "pathway": pw,
            "score": round(float(score_val), 4),
            "percentile": pct,
            "classification": cls,
        })

    # 4. Overall IO classification
    classified = [p for p in pathway_profiles if p["classification"] in ("HOT", "COLD", "INTERMEDIATE")]
    hot_count = sum(1 for p in classified if p["classification"] == "HOT")
    cold_count = sum(1 for p in classified if p["classification"] == "COLD")

    if hot_count >= 2:
        overall = "IO_HOT"
    elif cold_count >= 2:
        overall = "IO_COLD"
    elif hot_count == 1 and cold_count == 0:
        overall = "IO_WARM"
    else:
        overall = "IO_MIXED"

    # 5. Build card
    card = {
        "engine_version": MODEL_RECEIPT["version"],
        "cancer_type": cancer_type,
        "domain_status": status.value,
        "domain_message": domain_cfg["message"],
        "can_boost": domain_cfg["can_boost"],
        "overall_classification": overall,
        "pathway_profiles": pathway_profiles,
        "reference_population": {
            "source": receipt.get("source_dataset", "None"),
            "n": receipt.get("n_baseline") or receipt.get("n_total"),
        },
        "ruo": "RESEARCH USE ONLY. Not for clinical decisions.",
    }

    # 6. Attach pharmacodynamic context for Ovarian
    if domain_key == "ovarian" and "pharmacodynamic_signal" in receipt:
        card["pd_signal"] = receipt["pharmacodynamic_signal"]

    # 7. Attach response-separation context for Melanoma
    if domain_key == "melanoma" and "response_separation" in receipt:
        card["response_context"] = receipt["response_separation"]

    return card
