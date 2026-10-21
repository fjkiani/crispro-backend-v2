"""
AOCS Strike 3 companion — pruned S + MFAP4 + KELIM (2-of-N research backbone).

Does NOT replace KillChainPolicy. Provides a transparent fusion helper so AOCS /
Therapy Fit research paths stop relying on raw Evo2 log-likelihoods alone.

Signals (boolean):
  - CORE_HRD_HIGH: core_hrd_weighted_max score >= threshold
  - MFAP4_MESENCHYMAL: MFAP4 stromal score >= 0.684 (frozen clean AUROC receipt)
  - KELIM_UNFAVORABLE: KELIM clearance < 1.0 (Colomban unfavorable)

Fire when >= 2 of 3 are active. RUO. Not a clinical claim.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# Frozen clean MFAP4 AUROC from validated stromal prior (receipt-backed).
MFAP4_CLEAN_AUROC = 0.684
MFAP4_DEFAULT_THRESHOLD = 0.50  # score threshold, not AUROC
KELIM_UNFAVORABLE_THRESHOLD = 1.0
CORE_HRD_HIGH_THRESHOLD = 0.40


def fuse_core_hrd_mfap4_kelim(
    *,
    core_hrd_score: Optional[float] = None,
    mfap4_score: Optional[float] = None,
    kelim_k: Optional[float] = None,
    core_hrd_threshold: float = CORE_HRD_HIGH_THRESHOLD,
    mfap4_threshold: float = MFAP4_DEFAULT_THRESHOLD,
    kelim_threshold: float = KELIM_UNFAVORABLE_THRESHOLD,
) -> Dict[str, Any]:
    """Return 2-of-N fusion verdict with provenance."""
    signals = {
        "CORE_HRD_HIGH": bool(
            core_hrd_score is not None and float(core_hrd_score) >= core_hrd_threshold
        ),
        "MFAP4_MESENCHYMAL": bool(
            mfap4_score is not None and float(mfap4_score) >= mfap4_threshold
        ),
        "KELIM_UNFAVORABLE": bool(
            kelim_k is not None and float(kelim_k) < kelim_threshold
        ),
    }
    n_active = sum(1 for v in signals.values() if v)
    fired = n_active >= 2
    return {
        "fired": fired,
        "n_active": n_active,
        "rule": "2-of-N",
        "signals": signals,
        "inputs": {
            "core_hrd_score": core_hrd_score,
            "mfap4_score": mfap4_score,
            "kelim_k": kelim_k,
        },
        "thresholds": {
            "core_hrd": core_hrd_threshold,
            "mfap4": mfap4_threshold,
            "kelim_unfavorable_lt": kelim_threshold,
        },
        "mfap4_clean_auroc_receipt": MFAP4_CLEAN_AUROC,
        "ruo": True,
        "note": (
            "Research fusion only. Requires pruned Core-HRD S + MFAP4 stromal "
            "prior + KELIM kinetics. Not auto-promoted for platinum claims."
        ),
    }
