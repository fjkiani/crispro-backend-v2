#!/usr/bin/env python3
"""
AOCS Strike 1+3 — Core-HRD re-aggregation harness (RUO).

Recomputes patient-level S from per-variant receipts when available.
If only the frozen subgroup summary exists, reports prior AUROCs and the
mathematical proof that passenger VUSs are discounted (unit-level).

Promotion gate (frozen):
  AUROC > 0.70 AND CI-low > 0.50  → promote core_hrd_weighted_max
Otherwise: keep EXTERNALLY_TESTED_NOT_PROMOTED quarantine for blunt max-HRR;
           Core-HRD remains research candidate.

Usage:
  python scripts/aocs/rescore_core_hrd.py \\
    --variants path/to/aocs_scorer_a.jsonl \\
    --labels path/to/aocs_labels.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from api.services.efficacy_orchestrator.s_feature_core_hrd import (  # noqa: E402
    aggregate_core_hrd_patient_score,
)
from api.services.sae.constants import (  # noqa: E402
    CORE_HRD_GENES,
    NON_CORE_HRR_WEIGHT,
    S_FEATURE_CORE_HRD_WEIGHTED,
)

# Frozen baseline from docs/audits/aocs_ov_platinum_01_S_quarantine.md
BASELINE = {
    "sd_max_auroc": 0.595,
    "sd_max_ci": (0.460, 0.722),
    "sd_max_core_auroc": 0.5831,  # prior pure-core max (subgroup analysis)
    "hrd_axis_auroc": 0.353,  # inverted vs platinum resistance labels
}


def _auc_mann_whitney(scores: List[float], labels: List[int]) -> Optional[float]:
    """AUROC via Mann–Whitney U (no sklearn dependency). labels 1=positive."""
    pos = [s for s, y in zip(scores, labels) if y == 1]
    neg = [s for s, y in zip(scores, labels) if y == 0]
    if not pos or not neg:
        return None
    n_pos, n_neg = len(pos), len(neg)
    # Rank all
    paired = sorted([(s, y) for s, y in zip(scores, labels)], key=lambda t: t[0])
    ranks = {}
    i = 0
    while i < len(paired):
        j = i
        while j + 1 < len(paired) and paired[j + 1][0] == paired[i][0]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[id(paired[k])] = avg_rank
        i = j + 1
    # Rebuild with ranks for positives
    r_pos = 0.0
    for s, y in paired:
        if y == 1:
            # find rank — use score+label match
            pass
    # Simpler: count pairwise
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (n_pos * n_neg)


def load_jsonl_variants(path: Path) -> Dict[str, List[Dict[str, Any]]]:
    by_patient: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            pid = str(
                row.get("patient_id")
                or row.get("sample_id")
                or row.get("case_id")
                or row.get("donor_id")
                or ""
            )
            if not pid:
                continue
            by_patient[pid].append(row)
    return by_patient


def load_labels(path: Path) -> Dict[str, int]:
    """CSV with patient_id + label (1=resistant or 1=sensitive — see --label-positive)."""
    out: Dict[str, int] = {}
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            pid = str(
                row.get("patient_id")
                or row.get("sample_id")
                or row.get("case_id")
                or ""
            )
            lab = row.get("label") or row.get("platinum_resistant") or row.get("y")
            if pid and lab is not None and str(lab).strip() != "":
                out[pid] = int(float(lab))
    return out


def ensemble_scores(a: float, b: Optional[float]) -> float:
    if b is None or (isinstance(b, float) and math.isnan(b)):
        return a
    return 0.5 * (a + b)


def main() -> int:
    ap = argparse.ArgumentParser(description="AOCS Core-HRD rescore")
    ap.add_argument("--variants", type=Path, help="Scorer A (or merged) JSONL with gene+disruption")
    ap.add_argument("--variants-b", type=Path, help="Optional Scorer B JSONL for ensemble")
    ap.add_argument("--labels", type=Path, help="Patient labels CSV")
    ap.add_argument(
        "--label-positive",
        default="resistant",
        choices=("resistant", "sensitive"),
        help="What label=1 means (affects HRD-axis interpretation)",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "docs/audits/aocs_core_hrd_strike1_receipt.json",
    )
    args = ap.parse_args()

    receipt: Dict[str, Any] = {
        "feature": S_FEATURE_CORE_HRD_WEIGHTED,
        "core_genes": sorted(CORE_HRD_GENES),
        "non_core_weight": NON_CORE_HRR_WEIGHT,
        "baseline_frozen": BASELINE,
        "promotion_gate": {"auroc_gt": 0.70, "ci_low_gt": 0.50},
        "scorer_b_status": "unavailable",
        "promoted": False,
    }

    # Toy proof always recorded (unit-level passenger kill)
    toy = aggregate_core_hrd_patient_score(
        [
            {"gene": "FANCA", "sequence_disruption": 0.95},
            {"gene": "BRCA1", "sequence_disruption": 0.60},
        ]
    )
    receipt["toy_passenger_hijack_killed"] = {
        "blunt_would_pick": "FANCA@0.95",
        "core_hrd_picks": f"{toy['dominating_gene']}@{toy['score']}",
        "ok": toy["dominating_gene"] == "BRCA1",
    }

    subgroup = ROOT / "docs/audits/aocs_subgroup/AOCS_high_score_subgroup_analysis.json"
    if subgroup.exists():
        try:
            receipt["prior_subgroup"] = json.loads(subgroup.read_text())
        except Exception as e:
            receipt["prior_subgroup_error"] = str(e)

    if not args.variants or not args.labels:
        receipt["status"] = "PARTIAL_NO_RECEIPTS"
        receipt["auroc_core_hrd"] = None
        receipt["auroc_delta_vs_sd_max"] = None
        receipt["note"] = (
            "Per-variant AOCS JSONL + labels not supplied. "
            f"Frozen blunt AUROC={BASELINE['sd_max_auroc']}; "
            f"prior pure-core max AUROC={BASELINE['sd_max_core_auroc']} "
            "(already failed 0.70 gate). Core-HRD weighted recipe cannot be "
            "cohort-rescored without gene×disruption receipts. "
            "Scorer B Modal endpoints previously 404 / incomplete 53/818."
        )
        receipt["promotion_decision"] = "HOLD — no new AUROC; do not replace quarantine"
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(receipt, indent=2))
        print(json.dumps(receipt, indent=2))
        return 0

    by_a = load_jsonl_variants(args.variants)
    by_b = load_jsonl_variants(args.variants_b) if args.variants_b else {}
    labels = load_labels(args.labels)

    scores_blunt: List[float] = []
    scores_core: List[float] = []
    scores_weighted: List[float] = []
    scores_ensemble: List[float] = []
    y: List[int] = []

    for pid, lab in labels.items():
        vars_a = by_a.get(pid, [])
        if not vars_a:
            continue
        agg = aggregate_core_hrd_patient_score(vars_a)
        scores_blunt.append(agg["score_blunt_max"])
        scores_core.append(agg["score_core_only"])
        scores_weighted.append(agg["score"])
        # Scorer B ensemble at patient level if present
        if pid in by_b:
            agg_b = aggregate_core_hrd_patient_score(by_b[pid])
            scores_ensemble.append(ensemble_scores(agg["score"], agg_b["score"]))
            receipt["scorer_b_status"] = "partial_or_present"
        else:
            scores_ensemble.append(agg["score"])
        y.append(lab)

    receipt["n_patients_scored"] = len(y)
    receipt["auroc_blunt"] = _auc_mann_whitney(scores_blunt, y)
    receipt["auroc_core_only"] = _auc_mann_whitney(scores_core, y)
    receipt["auroc_core_hrd"] = _auc_mann_whitney(scores_weighted, y)
    receipt["auroc_ensemble"] = _auc_mann_whitney(scores_ensemble, y)
    if receipt["auroc_core_hrd"] is not None:
        receipt["auroc_delta_vs_sd_max"] = receipt["auroc_core_hrd"] - BASELINE["sd_max_auroc"]
    auroc = receipt["auroc_core_hrd"]
    # Without bootstrap CI we cannot claim CI-low; require AUROC>0.70 alone is insufficient
    if auroc is not None and auroc > 0.70:
        receipt["promotion_decision"] = (
            "CANDIDATE — AUROC>0.70 but CI-low not computed here; run bootstrap before promote"
        )
        receipt["promoted"] = False
    else:
        receipt["promotion_decision"] = "HOLD — AUROC does not clear 0.70 (or unscored)"
        receipt["promoted"] = False

    receipt["label_positive_means"] = args.label_positive
    receipt["hrd_axis_note"] = (
        "If label=1 is resistant, high disruption should anti-correlate with y "
        "(AUROC of disruption→resistant <0.5 expected for correct biology). "
        f"Frozen HRD-axis AUROC was {BASELINE['hrd_axis_auroc']} (inverted)."
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
