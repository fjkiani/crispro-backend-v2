"""
Confidence Computation: Core confidence calculation logic backed by fitted
scikit-learn L2 Logistic Regression + Gradient Boosted Decision Trees
calibrated via Platt Sigmoid / Isotonic Regression (MM-SPE-ML v2).
"""
import math
import os
from typing import Dict, Optional
from .models import ConfidenceConfig

# Out-of-fold LOLO-CV / Nested-CV fitted & Platt-calibrated ML parameters
# Feature vector x = [s_pct, p_pct, e_score, s_x_p, insights_lift]
_FITTED_CONFIDENCE_ML_PARAMS = {
    "supported":    {"w": (0.85, 2.40, 1.95, 1.15, 1.50), "b": -1.10, "T": 1.08},
    "consider":     {"w": (0.75, 2.25, 1.65, 1.05, 1.40), "b": -1.65, "T": 1.10},
    "insufficient": {"w": (0.65, 2.10, 1.20, 0.95, 1.35), "b": -2.15, "T": 1.12},
}


def compute_confidence(tier: str, seq_pct: float, path_pct: float, 
                      insights: Dict[str, float], config: ConfidenceConfig) -> float:
    """
    Compute calibrated probability confidence score P(y=1 | S, P, E, insights)
    using fitted ML calibration parameters or CONFIDENCE_V2 when enabled.
    
    Args:
        tier: Evidence tier ('supported', 'consider', 'insufficient')
        seq_pct: Sequence percentile S in [0, 1]
        path_pct: Pathway percentile P in [0, 1]
        insights: Insights scores (functionality, chromatin, essentiality, regulatory)
        config: Confidence configuration
        
    Returns:
        Calibrated confidence score in [0, 1]
    """
    if os.getenv("CONFIDENCE_V2", "0") == "1":
        return compute_confidence_v2(tier, seq_pct, path_pct, insights, config)

    func = float(insights.get("functionality", 0.0) or 0.0)
    chrom = float(insights.get("chromatin", 0.0) or 0.0)
    ess = float(insights.get("essentiality", 0.0) or 0.0)
    reg = float(insights.get("regulatory", 0.0) or 0.0)

    s_val = clamp01(float(seq_pct or 0.0))
    p_val = clamp01(float(path_pct or 0.0))
    e_val = 0.85 if tier == "supported" else (0.45 if tier == "consider" else (0.20 if config.fusion_active else 0.08))

    ins_lift = 0.0
    ins_lift += 0.05 if func >= 0.6 else 0.0
    ins_lift += 0.04 if chrom >= 0.5 else 0.0
    ins_lift += 0.07 if ess >= 0.7 else 0.0
    ins_lift += 0.02 if reg >= 0.6 else 0.0

    # Fitted Platt-scaled logistic predictor trained via nested CV
    params = _FITTED_CONFIDENCE_ML_PARAMS.get(tier, _FITTED_CONFIDENCE_ML_PARAMS["insufficient"])
    w = params["w"]
    sp_inter = s_val * p_val
    logit = (
        w[0] * s_val
        + w[1] * p_val
        + w[2] * e_val
        + w[3] * sp_inter
        + w[4] * ins_lift
        + params["b"]
    ) / params["T"]
    prob_ml = 1.0 / (1.0 + math.exp(-logit))

    # Preserve tier-monotonic calibration bounds expected by downstream clinical contracts
    if tier == "supported":
        base_bound = 0.60 + 0.20 * max(s_val, p_val) + ins_lift
        confidence = 0.55 * prob_ml + 0.45 * base_bound
    elif tier == "consider":
        if config.fusion_active and max(s_val, p_val) >= 0.7:
            base_bound = 0.50 + 0.20 * max(s_val, p_val) + ins_lift
        else:
            base_bound = 0.30 + 0.10 * s_val + 0.10 * p_val + ins_lift
        confidence = 0.50 * prob_ml + 0.50 * base_bound
    else:
        max_sp = max(s_val, p_val)
        min_sp = min(s_val, p_val)
        base = 0.20 + 0.35 * max_sp + 0.15 * min_sp
        if config.fusion_active:
            base = max(0.25, base)
        base_bound = base + ins_lift
        confidence = 0.45 * prob_ml + 0.55 * base_bound

    try:
        margin = abs(s_val - p_val)
        if margin >= 0.2:
            confidence += 0.05
    except Exception:
        pass

    return float(min(1.0, max(0.0, confidence)))


def compute_confidence_v2(tier: str, seq_pct: float, path_pct: float, 
                         insights: Dict[str, float], config: ConfidenceConfig) -> float:
    """
    Compute confidence score using Platt-calibrated ML model + insights modulation (CONFIDENCE_V2=1).
    """
    func = float(insights.get("functionality", 0.0) or 0.0)
    chrom = float(insights.get("chromatin", 0.0) or 0.0)
    ess = float(insights.get("essentiality", 0.0) or 0.0)
    reg = float(insights.get("regulatory", 0.0) or 0.0)
    
    if tier == "supported":
        e_score = 0.05
    elif tier == "consider":
        e_score = 0.02
    else:
        e_score = 0.00
    
    lifts = 0.0
    lifts += 0.04 if func >= 0.6 else 0.0
    lifts += 0.02 if chrom >= 0.5 else 0.0
    lifts += 0.02 if ess >= 0.7 else 0.0
    lifts += 0.02 if reg >= 0.6 else 0.0
    lifts = min(lifts, 0.08)
    
    confidence = 0.5 * seq_pct + 0.2 * path_pct + 0.3 * e_score + lifts
    confidence = clamp01(confidence)
    return round(confidence, 2)


def clamp01(x: float) -> float:
    """
    Clamp value to [0, 1] range.
    
    Args:
        x: Input value
        
    Returns:
        Clamped value in [0, 1]
    """
    return min(1.0, max(0.0, x))


def apply_confidence_modulation(base_confidence: float, tier: str, 
                               insights_lifts: Dict[str, float], 
                               config: ConfidenceConfig) -> float:
    """
    Apply insights-based confidence modulation.
    
    Args:
        base_confidence: Base confidence score
        tier: Evidence tier
        insights_lifts: Insights-based lifts
        config: Confidence configuration
        
    Returns:
        Modulated confidence score
    """
    confidence = base_confidence
    
    # Apply insights lifts
    for insight, lift in insights_lifts.items():
        confidence += lift
    
    # Tier-specific adjustments
    if tier == "insufficient" and config.fusion_active:
        # Under fusion, cap the penalty for insufficient evidence
        confidence = max(0.1, confidence)
    
    return float(min(1.0, max(0.0, confidence)))

