"""Explicit product-safety hard-block policy for treatment ranking.

These rules are PRODUCT POLICY applied by the projection. They are not a claim
that the current efficacy /treatment path already enforces them.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from api.services.therapy_fit.feasibility_gate import compute_feasibility

# Product-policy reason codes (not display-card contracts).
REASON_FAIL_EXPOSURE = "product_policy_fail_exposure_mismatch"
REASON_SCORE_FLOOR = "product_policy_score_floor_zero"
REASON_QUARANTINE = "product_policy_quarantine"
REASON_WATCH_HISTORICAL = "product_policy_watch_historical_warning"
REASON_STATIC_PANEL_NO_RECEIPT = "static_panel_no_qualifying_receipt"
REASON_REGISTRY_LABEL_ONLY = "registry_label_not_rank_policy"


def evaluate_product_hard_block(
    candidate: Optional[Dict[str, Any]],
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """
    Return (reason_code, audit) if product policy excludes from ranked lanes.

    Order (approved):
      1. FAIL_EXPOSURE_MISMATCH
      2. score_floor == 0
      3. QUARANTINE

    WATCH_HISTORICAL is intentionally not a hard-block (see watch_historical_warning).
    """
    if not candidate:
        return None

    feas = compute_feasibility(candidate)
    if feas.get("verdict") == "FAIL_EXPOSURE_MISMATCH":
        return (
            REASON_FAIL_EXPOSURE,
            {
                "classification": "PRODUCT_POLICY",
                "feasibility_verdict": feas.get("verdict"),
                "gap_ratio": feas.get("gap_ratio"),
                "kill_chain_action": candidate.get("kill_chain_action"),
                "score_floor": candidate.get("score_floor"),
            },
        )

    floor = candidate.get("score_floor")
    if floor == 0 or floor == 0.0:
        return (
            REASON_SCORE_FLOOR,
            {
                "classification": "PRODUCT_POLICY",
                "score_floor": floor,
                "kill_chain_action": candidate.get("kill_chain_action"),
                "feasibility_verdict": feas.get("verdict"),
            },
        )

    if candidate.get("kill_chain_action") == "QUARANTINE":
        return (
            REASON_QUARANTINE,
            {
                "classification": "PRODUCT_POLICY",
                "kill_chain_action": "QUARANTINE",
                "score_floor": candidate.get("score_floor"),
                "feasibility_verdict": feas.get("verdict"),
            },
        )

    return None


def is_watch_historical(candidate: Optional[Dict[str, Any]]) -> bool:
    if not candidate:
        return False
    return candidate.get("kill_chain_action") == "WATCH_HISTORICAL"
