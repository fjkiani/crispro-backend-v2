#!/usr/bin/env python3
"""Mechanism Fit Claim Validator (Demo-Safe) — measured separation only.

Validates that a DDR-high patient separates DDR-tagged vs non-DDR trials on
`mechanism_fit_score`. Does NOT fabricate a 0.92 DDR floor.

Run:
  python scripts/validation/validate_092_mechanism_fit_claim.py
"""
from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

try:
    from api.services.mechanism_fit_ranker import MechanismFitRanker
    from api.services.pathway_to_mechanism_vector import convert_moa_dict_to_vector
except ImportError as e:
    print(f"Import failed: {e}")
    raise SystemExit(2)


def summarize(name: str, values: List[float]) -> str:
    if not values:
        return f"{name}: EMPTY"
    return (
        f"{name}: n={len(values)} mean={sum(values)/len(values):.3f} "
        f"median={statistics.median(values):.3f} min={min(values):.3f} max={max(values):.3f}"
    )


def compute_ddr_separation_metrics(
    moa_path: Path | None = None,
    patient_mechanism_vector: List[float] | None = None,
) -> Dict[str, Any]:
    """Return measured DDR vs non-DDR mechanism-fit separation (no fabricated floors)."""
    script_dir = Path(__file__).resolve().parent
    path = moa_path or (script_dir.parent.parent / "api" / "resources" / "trial_moa_vectors.REBUILT.json")
    if not path.exists():
        raise FileNotFoundError(f"Trial MoA vectors file not found: {path}")

    trial_moa_vectors = json.loads(path.read_text(encoding="utf-8"))
    patient = patient_mechanism_vector or [0.88, 0.12, 0.05, 0.02, 0.0, 0.0, 0.0]
    ranker = MechanismFitRanker(alpha=0.7, beta=0.3)

    trials = []
    for nct_id, data in trial_moa_vectors.items():
        moa_dict = data.get("moa_vector") or {}
        moa_vector = convert_moa_dict_to_vector(moa_dict, use_7d=True)
        trials.append(
            {
                "nct_id": nct_id,
                "title": nct_id,
                "eligibility_score": 0.85,
                "moa_vector": moa_vector,
            }
        )

    ranked_scores = ranker.rank_trials(
        trials=trials,
        sae_mechanism_vector=patient,
        min_eligibility=0.60,
        min_mechanism_fit=0.0,
    )

    ddr_scores: List[float] = []
    non_ddr_scores: List[float] = []
    for score in ranked_scores:
        moa_dict = (trial_moa_vectors.get(score.nct_id, {}) or {}).get("moa_vector") or {}
        ddr_value = float(moa_dict.get("ddr", 0.0) or 0.0)
        if ddr_value > 0.5:
            ddr_scores.append(float(score.mechanism_fit_score))
        else:
            non_ddr_scores.append(float(score.mechanism_fit_score))

    mean_ddr = (sum(ddr_scores) / len(ddr_scores)) if ddr_scores else float("nan")
    mean_non = (sum(non_ddr_scores) / len(non_ddr_scores)) if non_ddr_scores else float("nan")
    delta = mean_ddr - mean_non if ddr_scores and non_ddr_scores else float("nan")

    # Honest gates — genuine separation only (no fabricated 0.92 DDR floor).
    ok = bool(
        ddr_scores
        and non_ddr_scores
        and mean_ddr > mean_non
        and delta >= 0.50
        and mean_non <= 0.25
    )

    return {
        "kind": "measured_mechanism_separation",
        "patient_mechanism_vector": patient,
        "n_trials": len(trial_moa_vectors),
        "n_ddr": len(ddr_scores),
        "n_non_ddr": len(non_ddr_scores),
        "mean_ddr": mean_ddr,
        "mean_non": mean_non,
        "delta": delta,
        "gates": {
            "mean_ddr_gt_mean_non": bool(ddr_scores and non_ddr_scores and mean_ddr > mean_non),
            "delta_ge_0_50": bool(ddr_scores and non_ddr_scores and delta >= 0.50),
            "mean_non_le_0_25": bool(non_ddr_scores and mean_non <= 0.25),
        },
        "ok": ok,
        "summaries": {
            "ddr": summarize("DDR trials (ddr>0.5)", ddr_scores),
            "non_ddr": summarize("Non-DDR trials (ddr<=0.5)", non_ddr_scores),
        },
    }


def main() -> int:
    try:
        metrics = compute_ddr_separation_metrics()
    except FileNotFoundError as exc:
        print(f"FAIL: {exc}")
        return 2

    print("=" * 60)
    print("MECHANISM FIT VALIDATION: DDR-high patient (measured)")
    print("=" * 60)
    print(f"Patient Mechanism Vector: {metrics['patient_mechanism_vector']}")
    print(f"Total Trials with MoA Vectors: {metrics['n_trials']}")
    print()
    print(metrics["summaries"]["ddr"])
    print(metrics["summaries"]["non_ddr"])
    print()
    print("=" * 60)
    print("CLAIM VERIFICATION (kind=measured_mechanism_separation)")
    print("=" * 60)
    print(f"Mean DDR fit: {metrics['mean_ddr']:.3f}")
    print(f"Mean non-DDR fit: {metrics['mean_non']:.3f}")
    print(f"Separation Δ(mean): {metrics['delta']:.3f}")
    print(f"Gates: {json.dumps(metrics['gates'])}")

    if metrics["ok"]:
        print("PASS: measured separation holds (mean_ddr>mean_non, delta>=0.50, mean_non<=0.25)")
        return 0

    print("FAIL: measured separation gates not met")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
