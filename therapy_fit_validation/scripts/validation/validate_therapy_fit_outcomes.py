#!/usr/bin/env python3
"""
Outcome-linked validation for Therapy Fit (WIWFM) receipts.

CRITICAL DIRECTIVE: clinical outcome focus
-----------------------------------------
This validator answers:
  "Do Therapy Fit scores/rankings align with known treatment-response patterns?"

It does NOT:
  - tune S/P/E weights
  - run ablations
  - claim clinical utility

Inputs:
  - JSONL receipt emitted by `validate_therapy_fit_tcga_ov_platinum.py`
    (must include per-patient `platinum_response`, `mutations[]`, and a `drugs[]` array)

Outputs:
  - JSON report (machine-readable receipt)
  - Markdown receipt (human-readable)

Phase 1 (P0): Treatment-response concordance
  - Locks outcome definition (resistant <6mo vs sensitive >=6mo) via label mapping
  - Locks prediction scalar (recommended: platinum-class drug efficacy)
  - Computes: means, delta, Welch t-test p-value, RR (resistance | high score vs low score)

Phase 2 (P1): Literature benchmark (only if Phase 1 passes)
  - Checks whether known pathway→drug associations show up in top-3 rankings

Important directionality note:
  - We keep y=1 meaning "non-sensitive" (resistant/refractory), y=0 meaning sensitive.
  - Platinum efficacy score is expected to be HIGHER for sensitive patients.
  - Therefore, any AUROC targeting y=1 MUST use an inverted score (e.g., -score).
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from preflight_therapy_fit_outputs import check_preflight_gates

import numpy as np
import scipy.stats as stats


MAPK_GENES = {
    "NF1",
    "KRAS",
    "NRAS",
    "HRAS",
    "BRAF",
    "MAP2K1",
    "MAP2K2",
    "MAPK1",
    "MAPK3",
}

PI3K_GENES = {
    "PIK3CA",
    "PIK3CB",
    "PIK3CD",
    "PIK3R1",
    "AKT1",
    "AKT2",
    "AKT3",
    "PTEN",
    "MTOR",
}

DDR_GENES = {
    "BRCA1",
    "BRCA2",
    "PALB2",
    "RAD51C",
    "RAD51D",
    "BRIP1",
    "BARD1",
    "ATM",
    "ATR",
    "CHEK1",
    "CHEK2",
    "FANCA",
    "FANCD2",
    "FANCI",
    "FANCL",
    "MBD4",
}

PARP_DRUG_KEYWORDS = ("PARP", "OLAPARIB", "NIRAPARIB", "RUCAPARIB", "TALAZOPARIB")
PLATINUM_DRUGS = ("carboplatin", "cisplatin", "oxaliplatin")
MEK_DRUGS = ("trametinib", "cobimetinib", "selumetinib")
PI3K_DRUGS = ("alpelisib", "everolimus")


def _now() -> str:
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _safe_float(x: Any, default: float = 0.0) -> float:
    try:
        if x is None:
            return default
        return float(x)
    except Exception:
        return default


def _norm_label(label: Any) -> str:
    if label is None:
        return "unknown"
    v = str(label).strip().lower()
    if not v:
        return "unknown"
    return v


def label_to_binary(platinum_response: Any) -> Optional[int]:
    """
    Map platinum response -> y where y=1 means non-sensitive (resistant or refractory),
    y=0 means sensitive. Unknown -> None.
    """
    v = _norm_label(platinum_response)
    if v in {"sensitive", "moderately_sensitive", "highly_sensitive"}:
        return 0
    if v in {"resistant", "refractory"}:
        return 1
    return None


def gene_set_hit(genes: Iterable[str], geneset: set[str]) -> bool:
    return any((g or "").upper() in geneset for g in genes)


def _extract_gene_list(rec: Dict[str, Any]) -> List[str]:
    genes = rec.get("genes")
    if isinstance(genes, list):
        return [str(g).upper() for g in genes if g]
    muts = rec.get("mutations") or rec.get("mutations_used") or rec.get("input_mutations") or []
    if isinstance(muts, list):
        out = []
        for m in muts:
            if isinstance(m, dict):
                g = m.get("gene")
                if g:
                    out.append(str(g).upper())
        return out
    return []


def find_parp_efficacy(drugs: List[Dict[str, Any]]) -> Optional[float]:
    """
    Return max efficacy among PARP-ish drugs if present.
    """
    best: Optional[float] = None
    for d in drugs:
        if not isinstance(d, dict):
            continue
        name = str(d.get("name", "")).upper()
        if any(k in name for k in PARP_DRUG_KEYWORDS):
            s = _safe_float(d.get("efficacy_score"), default=float("nan"))
            if math.isnan(s):
                continue
            if best is None or s > best:
                best = s
    return best


def find_named_drug_efficacy(drugs: List[Dict[str, Any]], names: Tuple[str, ...]) -> Optional[float]:
    for d in drugs:
        if not isinstance(d, dict):
            continue
        name = str(d.get("name", "")).strip().lower()
        if not name:
            continue
        if name in names:
            s = _safe_float(d.get("efficacy_score"), default=float("nan"))
            if not math.isnan(s):
                return float(s)
    return None


def scalar_prediction_from_drugs(rec: Dict[str, Any], mode: str) -> Optional[float]:
    """
    Explicit scalar used for concordance/AUROC.
    Modes:
      - platinum_efficacy: efficacy_score for platinum-class drug (carboplatin/cisplatin/oxaliplatin)
      - ddr_parp_or_top: max PARP efficacy if present else top efficacy
      - top_efficacy: top drug efficacy only
      - top_confidence: top drug confidence only
    """
    drugs = rec.get("drugs") or []
    if not isinstance(drugs, list):
        drugs = []

    top = (drugs or [{}])[0] if drugs else {}

    if mode == "platinum_efficacy":
        plat = find_named_drug_efficacy(drugs, PLATINUM_DRUGS)
        return plat

    if mode == "top_efficacy":
        return _safe_float(top.get("efficacy_score"), 0.0)

    if mode == "top_confidence":
        return _safe_float(top.get("confidence"), 0.0)

    # default
    parp = find_parp_efficacy(drugs)
    if parp is not None:
        return float(parp)
    return _safe_float(top.get("efficacy_score"), 0.0)


def auc_rank(y_true: List[int], y_score: List[float]) -> float:
    """
    AUROC via Mann–Whitney U / rank method (no sklearn dependency).
    """
    pairs = list(zip(y_score, y_true))
    pairs.sort(key=lambda t: t[0])

    # Average ranks for ties
    ranks = [0.0] * len(pairs)
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            ranks[k] = avg_rank
        i = j + 1

    n_pos = sum(1 for _, y in pairs if y == 1)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")

    sum_ranks_pos = sum(r for r, (_, y) in zip(ranks, pairs) if y == 1)
    u_pos = sum_ranks_pos - (n_pos * (n_pos + 1)) / 2.0
    return u_pos / (n_pos * n_neg)


def ece(y_true: List[int], y_score: List[float], bins: int = 10) -> float:
    """
    Expected Calibration Error with equal-width bins on score [0,1].
    Scores outside [0,1] are clipped.
    """
    if not y_true:
        return float("nan")
    clipped = [min(1.0, max(0.0, s)) for s in y_score]
    n = len(y_true)
    ece_sum = 0.0
    for b in range(bins):
        lo = b / bins
        hi = (b + 1) / bins
        idx = [i for i, s in enumerate(clipped) if (s >= lo and (s < hi or (b == bins - 1 and s <= hi)))]
        if not idx:
            continue
        acc = sum(y_true[i] for i in idx) / len(idx)
        conf = sum(clipped[i] for i in idx) / len(idx)
        ece_sum += (len(idx) / n) * abs(acc - conf)
    return ece_sum


def compute_concordance(
    rows: List[Dict[str, Any]],
    scalar_mode: str,
    min_n_per_group: int = 20,
) -> Dict[str, Any]:
    responders: List[float] = []  # sensitive (y=0)
    nonresponders: List[float] = []  # non-sensitive (y=1)
    excluded_missing = 0

    for rec in rows:
        y = label_to_binary(rec.get("platinum_response"))
        if y is None:
            continue
        s = scalar_prediction_from_drugs(rec, scalar_mode)
        if s is None:
            excluded_missing += 1
            continue
        if y == 0:
            responders.append(float(s))
        else:
            nonresponders.append(float(s))

    mean_resp = float(np.mean(responders)) if responders else float("nan")
    mean_non = float(np.mean(nonresponders)) if nonresponders else float("nan")
    delta = mean_resp - mean_non if responders and nonresponders else float("nan")

    # Welch t-test (unequal variances)
    p_value = float("nan")
    if len(responders) >= 2 and len(nonresponders) >= 2:
        _, p = stats.ttest_ind(responders, nonresponders, equal_var=False)
        p_value = float(p)

    # RR of being non-sensitive given HIGH vs LOW score.
    # Use a quantile split to avoid tie pathologies for discrete/rounded scores.
    rr = float("nan")
    rr_ci = {"ci_low": float("nan"), "ci_high": float("nan")}
    threshold = float("nan")
    rr_note = ""
    if responders and nonresponders:
        all_scores = np.array(responders + nonresponders, dtype=float)
        uniq = set(float(x) for x in all_scores.tolist())
        if len(uniq) < 2:
            rr_note = "RR undefined: scalar is constant across cohort"
        else:
            q25 = float(np.quantile(all_scores, 0.25))
            q75 = float(np.quantile(all_scores, 0.75))
            threshold = q75

            high_y: List[int] = []
            low_y: List[int] = []
            for rec in rows:
                y = label_to_binary(rec.get("platinum_response"))
                if y is None:
                    continue
                s = scalar_prediction_from_drugs(rec, scalar_mode)
                if s is None:
                    continue
                ss = float(s)
                if ss >= q75:
                    high_y.append(y)
                elif ss <= q25:
                    low_y.append(y)

            if high_y and low_y:
                # risk = P(y=1)
                risk_high = sum(high_y) / len(high_y)
                risk_low = sum(low_y) / len(low_y)
                rr = (risk_high / risk_low) if risk_low > 0 else float("inf")
                # log CI with H-A correction
                a = sum(high_y) + 0.5
                b = (len(high_y) - sum(high_y)) + 0.5
                c = sum(low_y) + 0.5
                d = (len(low_y) - sum(low_y)) + 0.5
                se = math.sqrt((1 / a) - (1 / (a + b)) + (1 / c) - (1 / (c + d)))
                z = 1.96
                rr_ci = {
                    "ci_low": float(math.exp(math.log(rr) - z * se)),
                    "ci_high": float(math.exp(math.log(rr) + z * se)),
                }
            else:
                rr_note = "RR undefined: quantile split produced empty high or low group (ties/discrete scores)"

    interpretation = (
        "CONCORDANCE: higher platinum scores → more sensitivity (expected)"
        if (isinstance(delta, float) and not math.isnan(delta) and delta > 0)
        else "DISCORDANCE: higher scores → worse outcomes (wrong direction)"
    )

    pass_delta = (not math.isnan(delta)) and (delta > 0.10)
    pass_p = (not math.isnan(p_value)) and (p_value < 0.05)
    # If scores are good, RR(resistance | high) should be < 1.
    pass_rr_dir = (not math.isnan(rr)) and (rr < 1.0)

    # Do not pretend signal exists if tiny samples
    sample_ok = (len(responders) >= min_n_per_group) and (len(nonresponders) >= min_n_per_group)
    pass_all = bool(sample_ok and pass_delta and pass_p and pass_rr_dir)

    return {
        "outcome_definition": "platinum_non_sensitive_vs_sensitive (y=1 resistant/refractory, y=0 sensitive)",
        "prediction_scalar": scalar_mode,
        "n_excluded_missing_scalar": excluded_missing,
        "n_responders_sensitive": len(responders),
        "n_nonresponders_non_sensitive": len(nonresponders),
        "mean_responders": mean_resp,
        "mean_nonresponders": mean_non,
        "delta": delta,
        "p_value": p_value,
        "median_threshold": threshold,
        "rr_non_sensitive_high_vs_low": rr,
        "rr_ci": rr_ci,
        "rr_note": rr_note,
        "interpretation": interpretation,
        "pass": pass_all,
        "pass_components": {"delta_gt_0_10": pass_delta, "p_lt_0_05": pass_p, "rr_lt_1": pass_rr_dir, "min_n_ok": sample_ok},
    }


def validate_literature_benchmark(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Pathway→drug association sanity check.
    IMPORTANT: This is only meaningful if the expected drug exists in the WIWFM panel.
    """
    pathway_associations = {
        "DDR_to_PARP": {"genes": sorted(list(DDR_GENES)), "expected_drugs": list(PLATINUM_DRUGS) + ["olaparib", "niraparib", "rucaparib"]},
        "MAPK_to_MEK": {"genes": sorted(list(MAPK_GENES)), "expected_drugs": list(MEK_DRUGS)},
        "PI3K_to_PI3K": {"genes": sorted(list(PI3K_GENES)), "expected_drugs": list(PI3K_DRUGS)},
    }

    # Determine which drugs are even present in receipts (panel availability proxy)
    present = set()
    for r in rows:
        for d in (r.get("drugs") or []):
            if isinstance(d, dict):
                n = str(d.get("name", "")).strip().lower()
                if n:
                    present.add(n)

    results: Dict[str, Any] = {}
    for name, info in pathway_associations.items():
        expected_present = [d for d in info["expected_drugs"] if d in present]
        if not expected_present:
            results[name] = {"status": "skipped", "reason": "expected drugs not present in receipts/panel", "expected_drugs": info["expected_drugs"]}
            continue

        aligned = 0
        total = 0
        for r in rows:
            genes = _extract_gene_list(r)
            if not any(g in set(info["genes"]) for g in genes):
                continue
            drugs = r.get("drugs") or []
            if not isinstance(drugs, list) or not drugs:
                continue
            total += 1
            top3 = sorted(drugs, key=lambda dd: _safe_float((dd or {}).get("efficacy_score"), 0.0), reverse=True)[:3]
            top3_names = [str((dd or {}).get("name", "")).strip().lower() for dd in top3]
            if any(ed in top3_names for ed in expected_present):
                aligned += 1
        acc = aligned / total if total else 0.0
        results[name] = {
            "status": "ok",
            "accuracy": acc,
            "aligned": aligned,
            "total": total,
            "expected_present": expected_present,
            "pass": acc >= 0.60,
        }
    return results


def write_markdown_receipt(report: Dict[str, Any]) -> str:
    c = report["treatment_response_concordance"]
    lines = []
    lines.append("# Therapy Fit — Treatment-Response Validation Receipt (RUO)")
    lines.append("")
    lines.append("## Executive summary")
    lines.append(f"- **Concordance pass**: `{c.get('pass')}` — {c.get('interpretation')}")
    lines.append("")
    lines.append("## Methods (locked definitions)")
    lines.append(f"- **Outcome definition**: {c.get('outcome_definition')}")
    lines.append(f"- **Prediction scalar**: {c.get('prediction_scalar')}")
    lines.append("")
    lines.append("## Results — Treatment-response concordance (P0)")
    lines.append(f"- **n_sensitive**: {c.get('n_responders_sensitive')}")
    lines.append(f"- **n_non_sensitive**: {c.get('n_nonresponders_non_sensitive')}")
    lines.append(f"- **mean_sensitive**: {c.get('mean_responders'):.4f}")
    lines.append(f"- **mean_non_sensitive**: {c.get('mean_nonresponders'):.4f}")
    lines.append(f"- **Δ (mean_sensitive − mean_non_sensitive)**: {c.get('delta'):.4f}")
    lines.append(f"- **Welch t-test p**: {c.get('p_value'):.4g}")
    lines.append(f"- **RR(non-sensitive | high score vs low score)**: {c.get('rr_non_sensitive_high_vs_low'):.4f} (expect <1)")
    rr_ci = c.get("rr_ci") or {}
    if isinstance(rr_ci, dict):
        lines.append(f"- **RR 95% CI**: [{rr_ci.get('ci_low'):.4f}, {rr_ci.get('ci_high'):.4f}]")
    lines.append("")
    lines.append("## Results — Literature benchmark (P1, gated)")
    lb = report.get("literature_benchmark") or {}
    for k, v in lb.items():
        if not isinstance(v, dict):
            continue
        if v.get("status") == "skipped":
            lines.append(f"- **{k}**: skipped ({v.get('reason')})")
        else:
            lines.append(f"- **{k}**: accuracy={v.get('accuracy'):.2%}, pass={v.get('pass')}, n={v.get('total')}")
    lines.append("")
    lines.append("## Honest limitations")
    lines.append(report.get("limitations", ""))
    lines.append("")
    lines.append("## Next steps")
    lines.append(report.get("next_steps", ""))
    lines.append("")
    return "\n".join(lines)


@dataclass
class Contingency:
    tp: int = 0  # exposed + non-sensitive
    fp: int = 0  # exposed + sensitive
    fn: int = 0  # unexposed + non-sensitive
    tn: int = 0  # unexposed + sensitive

    def as_dict(self) -> Dict[str, int]:
        return {"tp": self.tp, "fp": self.fp, "fn": self.fn, "tn": self.tn}


def contingency_by_exposure(exposed: List[bool], y: List[int]) -> Contingency:
    ct = Contingency()
    for e, yy in zip(exposed, y):
        if e and yy == 1:
            ct.tp += 1
        elif e and yy == 0:
            ct.fp += 1
        elif (not e) and yy == 1:
            ct.fn += 1
        else:
            ct.tn += 1
    return ct


def rr_and_ci(ct: Contingency) -> Dict[str, float]:
    """
    Relative risk with log CI (Wald). Adds Haldane-Anscombe correction when needed.
    """
    a, b, c, d = ct.tp, ct.fp, ct.fn, ct.tn
    if min(a, b, c, d) == 0:
        a += 0.5
        b += 0.5
        c += 0.5
        d += 0.5
    risk_exp = a / (a + b)
    risk_un = c / (c + d)
    rr = risk_exp / risk_un if risk_un > 0 else float("inf")

    se = math.sqrt((1 / a) - (1 / (a + b)) + (1 / c) - (1 / (c + d)))
    z = 1.96
    lo = math.exp(math.log(rr) - z * se)
    hi = math.exp(math.log(rr) + z * se)
    return {"rr": rr, "ci_low": lo, "ci_high": hi, "risk_exposed": risk_exp, "risk_unexposed": risk_un}


def load_receipt(receipt_path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in receipt_path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            if isinstance(rec, dict) and "error" not in rec:
                rows.append(rec)
        except Exception:
            continue
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("receipt_jsonl", help="Per-patient receipt JSONL")
    ap.add_argument(
        "--min-patients",
        type=int,
        default=50,
        help="Minimum patients required for preflight Gate 0 (default: 50).",
    )
    ap.add_argument(
        "--scalar-mode",
        default="platinum_efficacy",
        choices=["platinum_efficacy", "ddr_parp_or_top", "top_efficacy", "top_confidence"],
        help="Scalar used for concordance/AUROC/calibration, derived from `drugs[]`.",
    )
    ap.add_argument("--out-json", dest="out_json", default="", help="Optional JSON report output path")
    ap.add_argument("--out-md", dest="out_md", default="", help="Optional Markdown receipt output path")
    ap.add_argument(
        "--allow-preflight-gate3-fail",
        action="store_true",
        help="Allow validation to proceed if ONLY Gate 3 (insights working) fails. Still records preflight results.",
    )
    ap.add_argument(
        "--allow-preflight-gate2-gate3-fail",
        action="store_true",
        help=(
            "Allow validation to proceed if the ONLY failed gates are Gate 2 (tier diversity) and/or "
            "Gate 3 (insights working). This is useful for fast/SP runs where tiers/insights may be "
            "uniform, but outcome-linked scalars (e.g., platinum efficacy) are still defined."
        ),
    )
    args = ap.parse_args()

    receipt_path = Path(args.receipt_jsonl)
    gates = check_preflight_gates(receipt_path, min_patients=int(args.min_patients), raise_on_fail=False)
    if not gates.get("all_gates_pass", False):
        failed = [k for k, v in gates.items() if k.startswith("gate") and isinstance(v, dict) and not v.get("pass", False)]
        only_gate3 = (failed == ["gate3_insights_working"]) or (set(failed) == {"gate3_insights_working"})
        allow_gate2_gate3 = set(failed).issubset({"gate2_tier_diversity", "gate3_insights_working"})
        if not ((args.allow_preflight_gate3_fail and only_gate3) or (args.allow_preflight_gate2_gate3_fail and allow_gate2_gate3)):
            raise SystemExit(
                "PREFLIGHT FAILED (blocking). Failed gates: "
                + str(failed)
                + ". Re-run with --allow-preflight-gate3-fail (only Gate 3) or "
                + "--allow-preflight-gate2-gate3-fail (only Gates 2/3) to proceed."
            )

    rows = load_receipt(receipt_path)
    y_true: List[int] = []
    y_score: List[float] = []
    exposed_mapk: List[bool] = []
    exposed_pi3k: List[bool] = []
    exposed_ddr: List[bool] = []

    dropped_unknown = 0
    dropped_missing_scalar = 0
    for rec in rows:
        y = label_to_binary(rec.get("platinum_response"))
        if y is None:
            dropped_unknown += 1
            continue
        genes = _extract_gene_list(rec)
        y_true.append(y)
        s = scalar_prediction_from_drugs(rec, args.scalar_mode)
        if s is None:
            dropped_missing_scalar += 1
            continue
        y_score.append(float(s))
        exposed_mapk.append(gene_set_hit(genes, MAPK_GENES))
        exposed_pi3k.append(gene_set_hit(genes, PI3K_GENES))
        exposed_ddr.append(gene_set_hit(genes, DDR_GENES))

    # Secondary metrics: because y=1 indicates non-sensitive, but our scalar is interpreted as
    # "higher = better sensitivity", we compute AUROC on -score to keep direction consistent.
    auc_non_sensitive = auc_rank(y_true, [-s for s in y_score])
    # Also report AUROC for sensitivity (y_sensitive=1) on +score (optional sanity check).
    y_sensitive = [1 - y for y in y_true]
    auc_sensitive = auc_rank(y_sensitive, y_score)
    cal_ece = ece(y_true, y_score, bins=10)

    ct_mapk = contingency_by_exposure(exposed_mapk, y_true)
    ct_pi3k = contingency_by_exposure(exposed_pi3k, y_true)
    ct_ddr = contingency_by_exposure(exposed_ddr, y_true)

    concordance = compute_concordance(rows, scalar_mode=args.scalar_mode)
    literature_benchmark = (
        validate_literature_benchmark(rows) if concordance.get("pass") else {"status": "skipped", "reason": "Phase 1 concordance did not pass"}
    )

    report = {
        "generated_at": _now(),
        "inputs": {"receipt_jsonl": str(receipt_path), "scalar_mode": args.scalar_mode},
        "preflight": gates,
        "cohort": {
            "n_receipt_rows": len(rows),
            "n_used_for_metrics": len(y_true),
            "n_dropped_unknown_label": dropped_unknown,
            "n_dropped_missing_scalar": dropped_missing_scalar,
            "n_pos_non_sensitive": sum(y_true),
            "n_neg_sensitive": len(y_true) - sum(y_true),
        },
        "treatment_response_concordance": concordance,
        "literature_benchmark": literature_benchmark,
        "secondary_metrics": {"auroc_non_sensitive_on_negscore": auc_non_sensitive, "auroc_sensitive_on_score": auc_sensitive, "ece_10bin": cal_ece},
        "pathway_stratification": {
            "mapk": {"contingency": ct_mapk.as_dict(), **rr_and_ci(ct_mapk)},
            "pi3k": {"contingency": ct_pi3k.as_dict(), **rr_and_ci(ct_pi3k)},
            "ddr": {"contingency": ct_ddr.as_dict(), **rr_and_ci(ct_ddr)},
        },
        "limitations": (
            "VALIDATION SCOPE:\n"
            "✅ Validates that Therapy Fit predicted scores correlate with platinum response.\n"
            "✅ Validates that rankings encode known pathway-drug associations (when drugs exist in panel).\n"
            "❌ Does NOT validate clinical utility or improved patient outcomes.\n"
            "❌ Does NOT prove treatment selection benefit vs SOC.\n"
        ),
        "next_steps": (
            "Prospective pilot required for clinical utility:\n"
            "1) Decision concordance study (n=20–50).\n"
            "2) Track outcomes (PFS/response) for followed vs not-followed recommendations.\n"
            "3) Oncologist feedback + integration barriers.\n"
        ),
    }

    print(json.dumps(report, indent=2))
    if args.out_json:
        out_path = Path(args.out_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2))
    if args.out_md:
        out_path = Path(args.out_md)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(write_markdown_receipt(report))


if __name__ == "__main__":
    main()

