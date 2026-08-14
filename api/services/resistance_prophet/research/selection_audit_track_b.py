#!/usr/bin/env python3
"""Fold-contained feature-selection audit for the Track B v3 resistance classifier.

WHY THIS EXISTS
---------------
The Track B v3 receipt reports OOF AUROC 0.6438 for a 5-gene set
(MFAP4, KRAS, CCNE1, NF1, PTEN) chosen from a 14-gene candidate pool. The
receipt does not record whether that selection was performed inside the
cross-validation folds or once on the pooled data before cross-validation. If
selection was pooled, the reported AUROC is optimistically biased by an unknown
amount and cannot support any promotion decision.

This script settles that question by measuring both quantities on the same data
and the same folds:

  select_then_cv     - select the 5 genes once on ALL data, then cross-validate.
                       This reproduces the optimistic protocol.
  select_within_fold - re-run selection independently inside each training fold,
                       never touching the held-out cohort.
                       This is the honest protocol.

  optimism = auroc(select_then_cv) - auroc(select_within_fold)

STATUS
------
The five source cohorts are NOT on disk. The script is committed runnable and
exits with a typed BLOCKED status until they are restored. It does not simulate,
impute, or substitute data, and it has no success path that runs without them.

USAGE
-----
    python3 selection_audit_track_b.py --data-root /path/to/cohort/root
    python3 selection_audit_track_b.py --data-root ... --out audit_result.json

EXIT CODES
----------
    0  audit ran and PROMOTION_REFUSED or PROMOTION_SUPPORTED was decided
    3  BLOCKED_SOURCE_COHORTS_UNAVAILABLE (default state today)
    4  BLOCKED_DENOMINATOR_MISMATCH (data present but not the receipt's cohort)
    5  BLOCKED_DEPENDENCY_UNAVAILABLE (numpy/sklearn missing)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(HERE, "manifests", "track_b_cohorts.json")

AUDIT_VERSION = "track_b_selection_audit.v1"

STATUS_BLOCKED_DATA = "BLOCKED_SOURCE_COHORTS_UNAVAILABLE"
STATUS_BLOCKED_DENOM = "BLOCKED_DENOMINATOR_MISMATCH"
STATUS_BLOCKED_DEPS = "BLOCKED_DEPENDENCY_UNAVAILABLE"
STATUS_REFUSED = "PROMOTION_REFUSED"
STATUS_SUPPORTED = "PROMOTION_SUPPORTED"

EXIT_OK = 0
EXIT_BLOCKED_DATA = 3
EXIT_BLOCKED_DENOM = 4
EXIT_BLOCKED_DEPS = 5

# Refusal thresholds. Defined here, not passed in, so a caller cannot loosen them
# from the command line.
MAX_TOLERATED_OPTIMISM = 0.02
MIN_FOLDS_SELECTING_CONTRACT_SET = 4
N_SELECTED_FEATURES = 5


def load_manifest(path: str = MANIFEST_PATH) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def resolve_cohorts(manifest: Dict[str, Any], data_root: Optional[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split manifest cohorts into (resolved, missing) by on-disk presence."""
    resolved: List[Dict[str, Any]] = []
    missing: List[Dict[str, Any]] = []
    for cohort in manifest["cohorts"]:
        if data_root is None:
            missing.append({"cohort_id": cohort["cohort_id"], "reason": "no_data_root_supplied"})
            continue
        expr = os.path.join(data_root, cohort["expected_paths"]["expression_matrix"])
        lab = os.path.join(data_root, cohort["expected_paths"]["labels"])
        gaps = [p for p in (expr, lab) if not os.path.isfile(p)]
        if gaps:
            missing.append({"cohort_id": cohort["cohort_id"], "reason": "file_not_found", "paths": gaps})
        else:
            resolved.append({"cohort_id": cohort["cohort_id"], "expression": expr, "labels": lab})
    return resolved, missing


def _read_tsv(path: str) -> Tuple[List[str], List[List[str]]]:
    with open(path, "r", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if not rows:
        raise ValueError(f"empty file: {path}")
    return rows[0], rows[1:]


def load_cohort(expr_path: str, label_path: str, candidate_pool: List[str]):
    """Return (sample_ids, X list-of-lists over candidate_pool order, y, drops)."""
    ehdr, erows = _read_tsv(expr_path)
    lhdr, lrows = _read_tsv(label_path)

    if ehdr[0] != "sample_id":
        raise ValueError(f"{expr_path}: first column must be 'sample_id', got {ehdr[0]!r}")
    if "sample_id" not in lhdr or "resistant" not in lhdr:
        raise ValueError(f"{label_path}: requires columns sample_id, resistant")

    gene_index = {g: i for i, g in enumerate(ehdr[1:], start=1)}
    absent = [g for g in candidate_pool if g not in gene_index]
    if absent:
        raise ValueError(f"{expr_path}: candidate genes absent from matrix: {absent}")

    sid_col = lhdr.index("sample_id")
    res_col = lhdr.index("resistant")
    labels: Dict[str, Optional[int]] = {}
    for r in lrows:
        raw = r[res_col].strip()
        labels[r[sid_col].strip()] = None if raw == "" or raw.upper() in {"NA", "NAN", "NULL"} else int(float(raw))

    sample_ids: List[str] = []
    X: List[List[float]] = []
    y: List[int] = []
    drops = {"unlabeled": 0, "no_label_row": 0, "non_finite_expression": 0}

    for r in erows:
        sid = r[0].strip()
        if sid not in labels:
            drops["no_label_row"] += 1
            continue
        lab = labels[sid]
        if lab is None:
            drops["unlabeled"] += 1
            continue
        try:
            vals = [float(r[gene_index[g]]) for g in candidate_pool]
        except (ValueError, IndexError):
            drops["non_finite_expression"] += 1
            continue
        if any(v != v or v in (float("inf"), float("-inf")) for v in vals):
            drops["non_finite_expression"] += 1
            continue
        sample_ids.append(sid)
        X.append(vals)
        y.append(lab)

    return sample_ids, X, y, drops


def run_audit(resolved: List[Dict[str, Any]], manifest: Dict[str, Any]) -> Dict[str, Any]:
    try:
        import numpy as np
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import roc_auc_score
        from sklearn.preprocessing import StandardScaler
    except ImportError as exc:  # pragma: no cover - dependency gate
        return {"status": STATUS_BLOCKED_DEPS, "detail": str(exc), "exit_code": EXIT_BLOCKED_DEPS}

    pool: List[str] = list(manifest["feature_contract"]["candidate_pool_v2_14"])
    contract_set = set(manifest["feature_contract"]["feature_order"])
    expected = manifest["expected_totals"]

    per_cohort: Dict[str, Dict[str, Any]] = {}
    Xs, ys, groups = [], [], []
    for c in resolved:
        sids, X, y, drops = load_cohort(c["expression"], c["labels"], pool)
        per_cohort[c["cohort_id"]] = {"n": len(sids), "n_events": int(sum(y)), "drops": drops}
        Xs.extend(X)
        ys.extend(y)
        groups.extend([c["cohort_id"]] * len(sids))

    X_all = np.asarray(Xs, dtype=float)
    y_all = np.asarray(ys, dtype=int)
    g_all = np.asarray(groups)

    n_total = int(X_all.shape[0])
    n_events = int(y_all.sum())

    # Hard denominator check against the receipt. Refuse to audit a different cohort.
    if n_total != expected["n_total"] or n_events != expected["n_events"]:
        return {
            "status": STATUS_BLOCKED_DENOM,
            "exit_code": EXIT_BLOCKED_DENOM,
            "detail": (
                f"restored data gives n_total={n_total}, n_events={n_events}; receipt expects "
                f"n_total={expected['n_total']}, n_events={expected['n_events']}. "
                "The audit refuses to report on a cohort that is not the one behind the claim."
            ),
            "per_cohort": per_cohort,
        }

    def _select(idx) -> List[int]:
        """Univariate |standardized logistic coefficient| ranking, top-k."""
        Xtr = X_all[idx]
        ytr = y_all[idx]
        scaler = StandardScaler().fit(Xtr)
        Z = scaler.transform(Xtr)
        scores = []
        for j in range(Z.shape[1]):
            lr = LogisticRegression(class_weight="balanced", max_iter=2000)
            lr.fit(Z[:, [j]], ytr)
            scores.append(abs(float(lr.coef_[0][0])))
        order = sorted(range(len(scores)), key=lambda j: -scores[j])
        return sorted(order[:N_SELECTED_FEATURES])

    all_idx = np.arange(n_total)
    pooled_features = _select(all_idx)

    cohorts = list(dict.fromkeys(groups))
    oof_then = np.full(n_total, np.nan)
    oof_within = np.full(n_total, np.nan)
    fold_selections: Dict[str, List[str]] = {}

    for held in cohorts:
        te = np.where(g_all == held)[0]
        tr = np.where(g_all != held)[0]
        if len(set(y_all[tr].tolist())) < 2 or len(set(y_all[te].tolist())) < 2:
            return {
                "status": STATUS_REFUSED,
                "exit_code": EXIT_OK,
                "reasons": [f"fold {held} is single-class; leave-one-cohort-out AUROC undefined"],
                "per_cohort": per_cohort,
            }

        for feats, store in ((pooled_features, oof_then), (None, oof_within)):
            use = feats if feats is not None else _select(tr)
            if feats is None:
                fold_selections[held] = [pool[j] for j in use]
            scaler = StandardScaler().fit(X_all[np.ix_(tr, use)])
            model = LogisticRegression(class_weight="balanced", max_iter=2000)
            model.fit(scaler.transform(X_all[np.ix_(tr, use)]), y_all[tr])
            store[te] = model.predict_proba(scaler.transform(X_all[np.ix_(te, use)]))[:, 1]

    auroc_then = float(roc_auc_score(y_all, oof_then))
    auroc_within = float(roc_auc_score(y_all, oof_within))
    optimism = auroc_then - auroc_within

    n_folds_matching = sum(1 for f in fold_selections.values() if set(f) == contract_set)

    reasons: List[str] = []
    if optimism > MAX_TOLERATED_OPTIMISM:
        reasons.append(
            f"selection optimism {optimism:.4f} exceeds tolerance {MAX_TOLERATED_OPTIMISM}: "
            "the reported AUROC is inflated by pooled feature selection"
        )
    if n_folds_matching < MIN_FOLDS_SELECTING_CONTRACT_SET:
        reasons.append(
            f"contract 5-gene set reselected in only {n_folds_matching}/{len(cohorts)} folds "
            f"(minimum {MIN_FOLDS_SELECTING_CONTRACT_SET}): the feature set is not stable"
        )
    if auroc_within <= 0.5:
        reasons.append(f"fold-contained AUROC {auroc_within:.4f} is at or below chance")

    return {
        "status": STATUS_REFUSED if reasons else STATUS_SUPPORTED,
        "exit_code": EXIT_OK,
        "reasons": reasons,
        "n_total": n_total,
        "n_events": n_events,
        "per_cohort": per_cohort,
        "pooled_selected_features": [pool[j] for j in pooled_features],
        "fold_selected_features": fold_selections,
        "n_folds_matching_contract_set": n_folds_matching,
        "auroc_select_then_cv": auroc_then,
        "auroc_select_within_fold": auroc_within,
        "optimism": optimism,
        "receipt_oof_auc": 0.6438038705480565,
        "interpretation": (
            "auroc_select_within_fold is the only number that may be quoted as Track B "
            "discrimination. auroc_select_then_cv is reported solely to size the bias."
        ),
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-root", default=os.environ.get("TRACK_B_DATA_ROOT"),
                    help="root containing data/track_b/<GSE>/{expression,labels}.tsv")
    ap.add_argument("--manifest", default=MANIFEST_PATH)
    ap.add_argument("--out", default=None, help="write the audit result JSON here")
    args = ap.parse_args(argv)

    manifest = load_manifest(args.manifest)
    resolved, missing = resolve_cohorts(manifest, args.data_root)

    if missing:
        result: Dict[str, Any] = {
            "audit_version": AUDIT_VERSION,
            "status": STATUS_BLOCKED_DATA,
            "exit_code": EXIT_BLOCKED_DATA,
            "gate_id": manifest["gate_id"],
            "resolved_cohorts": [c["cohort_id"] for c in resolved],
            "missing_cohorts": missing,
            "detail": (
                "Track B feature-selection audit cannot run. The audit has no path that "
                "produces a number without all five source cohorts. No value is imputed, "
                "simulated, or carried over from the receipt."
            ),
        }
    else:
        result = {"audit_version": AUDIT_VERSION, **run_audit(resolved, manifest)}

    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    return int(result.get("exit_code", EXIT_BLOCKED_DATA))


if __name__ == "__main__":
    sys.exit(main())
