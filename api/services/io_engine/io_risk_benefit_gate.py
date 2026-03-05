"""
IO Risk-Benefit Gate — Deterministic Policy Layer v1.0
======================================================
Consumes p_resp (predicted response probability) and produces a
three-tier decision: RULE_OUT / INDETERMINATE / JUSTIFIED.

This is a POLICY layer, not a model. It composes:
- Model-predicted response probability (+ optional uncertainty)
- Regimen-specific toxicity rates (versioned, cited)
- Baseline IO response rate prior

Scoped to NeoPembrOV (neoadjuvant pembro + carboplatin in HGSOC) first.
Extensible to other checkpoint inhibitor regimens via the registry.

Research Use Only — Not for Clinical Decision Making
"""
import logging
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List, Tuple

logger = logging.getLogger(__name__)


# ============================================================================
# REGIMEN TOXICITY REGISTRY (versioned, cited)
# ============================================================================
# Each entry is a regimen with its toxicity profile.
# IMPORTANT: exact rates must be sourced from primary publications.
# Unsourced rates are marked as estimates and flagged.

REGIMEN_REGISTRY = {
    "neopembrov_nactp": {
        "name": "Neoadjuvant Pembrolizumab + Carboplatin (NeoPembrOV)",
        "drug": "pembrolizumab + carboplatin",
        "cancer_type": "HGSOC",
        "setting": "neoadjuvant",
        "grade_3_plus_trae": None,  # NOT hardcoded — must be sourced
        "grade_3_plus_trae_note": (
            "High grade ≥3 AE burden reported for chemo-IO regimens; "
            "exact regimen toxicity parameter must be sourced from "
            "primary NeoPembrOV publication (Le Saux et al., Nat Commun 2024)."
        ),
        "irae_any_grade": None,
        "thresholds": {
            "p_low": 0.25,   # Below this: RULE_OUT
            "p_high": 0.50,  # Above this: JUSTIFIED
        },
        "threshold_provenance": (
            "p_low=0.25 from LOO-CV on n=29 NeoPembrOV NACT+P: "
            "rules out 28% of patients with FNR=0.08 and NPV=0.88. "
            "p_high=0.50 is the natural probability midpoint."
        ),
        "baseline_orr": 0.45,  # NPr rate in NACT+P arm (13/29)
        "source": "GSE227666, Le Saux et al., Nat Commun 2024",
        "registry_version": "1.0.0",
    },
    "pembro_monotherapy_ovarian": {
        "name": "Pembrolizumab Monotherapy (Ovarian)",
        "drug": "pembrolizumab",
        "cancer_type": "HGSOC",
        "setting": "recurrent",
        "grade_3_plus_trae": 0.18,  # ~18% from KEYNOTE-100
        "grade_3_plus_trae_source": "KEYNOTE-100 (Matulonis et al., JCO 2019)",
        "irae_any_grade": 0.60,
        "thresholds": {
            "p_low": 0.10,   # Lower bar — less toxic regimen
            "p_high": 0.30,
        },
        "threshold_provenance": (
            "Monotherapy is less toxic; lower rule-out threshold acceptable. "
            "p_low=0.10 conservative for lower-toxicity regimen."
        ),
        "baseline_orr": 0.08,  # ~8% ORR from KEYNOTE-100
        "source": "KEYNOTE-100 (Matulonis et al., JCO 2019, PMID:30943124)",
        "registry_version": "1.0.0",
    },
    "nivo_monotherapy_melanoma": {
        "name": "Nivolumab Monotherapy (Melanoma)",
        "drug": "nivolumab",
        "cancer_type": "melanoma",
        "setting": "advanced/metastatic",
        "grade_3_plus_trae": 0.15,
        "grade_3_plus_trae_source": "CheckMate-066 (Robert et al., NEJM 2015)",
        "irae_any_grade": 0.55,
        "thresholds": {
            "p_low": 0.15,
            "p_high": 0.50,
        },
        "baseline_orr": 0.40,
        "source": "CheckMate-066 (Robert et al., NEJM 2015, PMID:25399551)",
        "registry_version": "1.0.0",
    },
}


# ============================================================================
# GATE OUTPUT
# ============================================================================
@dataclass
class RiskBenefitDecision:
    """Output of the IO risk-benefit gate."""
    decision: str              # RULE_OUT, INDETERMINATE, JUSTIFIED
    p_resp: float              # Input response probability
    p_resp_ci: Optional[Tuple[float, float]]  # Optional confidence interval
    ncb_score: Optional[float]  # Net Clinical Benefit score (if tox rates available)
    regimen: str               # Which regimen config was used
    thresholds_used: Dict[str, float]  # p_low, p_high applied
    rationale: str             # Human-readable explanation
    provenance: Dict[str, Any]  # Audit trail


# ============================================================================
# GATE IMPLEMENTATION
# ============================================================================
def evaluate_io_risk_benefit(
    p_resp: float,
    regimen_key: str = "neopembrov_nactp",
    p_resp_ci: Optional[Tuple[float, float]] = None,
) -> RiskBenefitDecision:
    """
    Evaluate whether IO is justified, indeterminate, or should be ruled out.

    This is a DETERMINISTIC POLICY — not a model. It applies threshold-based
    decision logic to a model-predicted response probability.

    Args:
        p_resp: Predicted probability of response (0.0 to 1.0)
        regimen_key: Key into REGIMEN_REGISTRY
        p_resp_ci: Optional (lower, upper) confidence interval on p_resp

    Returns:
        RiskBenefitDecision with three-tier decision and audit trail
    """
    # Validate inputs
    if not 0.0 <= p_resp <= 1.0:
        raise ValueError(f"p_resp must be in [0, 1], got {p_resp}")

    # Look up regimen
    if regimen_key not in REGIMEN_REGISTRY:
        available = list(REGIMEN_REGISTRY.keys())
        raise ValueError(
            f"Unknown regimen '{regimen_key}'. Available: {available}"
        )

    regimen = REGIMEN_REGISTRY[regimen_key]
    thresholds = regimen["thresholds"]
    p_low = thresholds["p_low"]
    p_high = thresholds["p_high"]

    # ---- Compute NCB if toxicity rates are available ----
    ncb_score = None
    if regimen.get("grade_3_plus_trae") is not None:
        tox_rate = regimen["grade_3_plus_trae"]
        # NCB = (p_resp × Benefit) - (Risk_tox × Toxicity_cost)
        # Benefit = 1.0 (normalized), Toxicity_cost = 1.0 (normalized)
        # This simplifies to: NCB = p_resp - tox_rate
        # A more nuanced version would weight by quality-of-life adjustments
        ncb_score = round(p_resp - tox_rate, 4)

    # ---- Three-tier decision ----
    if p_resp < p_low:
        decision = "RULE_OUT"
        rationale = (
            f"p(response) = {p_resp:.3f} < p_low = {p_low:.2f}. "
            f"Recommend against IO for this regimen ({regimen['name']}). "
            f"At threshold p<{p_low}, NPV is high — most patients below this "
            f"threshold are true non-responders who would receive toxicity "
            f"without benefit."
        )
    elif p_resp > p_high:
        decision = "JUSTIFIED"
        rationale = (
            f"p(response) = {p_resp:.3f} > p_high = {p_high:.2f}. "
            f"IO justified for this regimen ({regimen['name']}). "
            f"Patient has above-threshold predicted probability of response."
        )
    else:
        decision = "INDETERMINATE"
        rationale = (
            f"p(response) = {p_resp:.3f} is between p_low={p_low:.2f} and "
            f"p_high={p_high:.2f}. Indeterminate — consider other clinical "
            f"factors, biomarkers, or clinical trial enrollment."
        )

    # ---- Add CI-based uncertainty flag ----
    if p_resp_ci is not None:
        ci_lo, ci_hi = p_resp_ci
        if ci_lo < p_low < ci_hi and decision == "JUSTIFIED":
            rationale += (
                f" ⚠️ CI [{ci_lo:.3f}, {ci_hi:.3f}] crosses p_low threshold — "
                f"uncertainty spans rule-out territory."
            )
        elif ci_lo < p_high < ci_hi and decision == "RULE_OUT":
            rationale += (
                f" ⚠️ CI [{ci_lo:.3f}, {ci_hi:.3f}] crosses p_high threshold — "
                f"patient may be eligible with better-quality data."
            )

    return RiskBenefitDecision(
        decision=decision,
        p_resp=p_resp,
        p_resp_ci=p_resp_ci,
        ncb_score=ncb_score,
        regimen=regimen_key,
        thresholds_used={"p_low": p_low, "p_high": p_high},
        rationale=rationale,
        provenance={
            "regimen_name": regimen["name"],
            "regimen_version": regimen["registry_version"],
            "thresholds_source": regimen["threshold_provenance"],
            "baseline_orr": regimen["baseline_orr"],
            "grade_3_trae": regimen.get("grade_3_plus_trae"),
            "grade_3_trae_source": regimen.get("grade_3_plus_trae_source",
                                                regimen.get("grade_3_plus_trae_note", "not sourced")),
            "model_card": "io_ovarian_model_card.py v1.0.0",
            "ruo_statement": (
                "Research Use Only. Internally evaluated on GSE227666 NeoPembrOV "
                "NACT+P arm; small-n (n=29); rule-out oriented. Not a validated "
                "clinical predictor."
            ),
        },
    )


def list_available_regimens() -> List[Dict[str, str]]:
    """List all registered regimens with basic info."""
    return [
        {
            "key": key,
            "name": reg["name"],
            "cancer_type": reg["cancer_type"],
            "setting": reg["setting"],
            "baseline_orr": reg["baseline_orr"],
        }
        for key, reg in REGIMEN_REGISTRY.items()
    ]
