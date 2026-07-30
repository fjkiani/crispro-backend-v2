#!/usr/bin/env python3
"""
Ayesha MVP Evaluation (RUO)

Outputs (two CSVs) for manager-trustable evaluation:
1) Panel catalog: unique drug names + evidence tags + label_status (+ ruo_reason)
2) Offline MSK escape metrics: confusion matrix + Wilson CIs + "not measurable" flag

This script is deliberately deterministic and anti-hallucination:
- It only uses structured fields produced by the API/contracts or ground-truth CSV.
- It does NOT invent on-label/off-label status. label_status defaults to UNKNOWN.

Usage:
  python3 therapy_fit_validation/scripts/ayesha_mvp_evaluation.py

Optional env vars:
  AYESHA_MVP_OUT_DIR=therapy_fit_validation/receipts/latest
  AYESHA_MVP_ESCAPE_GT=data/MSK-Spectrum/ground_truth/msk_spectrum_episode_features.csv
  AYESHA_MVP_MIN_POS_FOR_MEASURABLE=10
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import sys


ROOT = Path(__file__).resolve().parents[2]  # oncology-backend-minimal/
sys.path.insert(0, str(ROOT))


def _wilson_ci(k: int, n: int, z: float = 1.96) -> Tuple[Optional[float], Optional[float]]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return None, None
    phat = k / n
    denom = 1.0 + (z * z) / n
    center = (phat + (z * z) / (2 * n)) / denom
    half = (z / denom) * ((phat * (1 - phat) / n + (z * z) / (4 * n * n)) ** 0.5)
    lo = max(0.0, center - half)
    hi = min(1.0, center + half)
    return lo, hi


def _bool(x: Any) -> bool:
    if isinstance(x, bool):
        return x
    if x is None:
        return False
    s = str(x).strip().lower()
    return s in ("1", "true", "yes", "y", "t")


@dataclass
class Confusion:
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0

    @property
    def n(self) -> int:
        return self.tp + self.fp + self.tn + self.fn

    @property
    def positives(self) -> int:
        return self.tp + self.fn

    @property
    def negatives(self) -> int:
        return self.tn + self.fp

    def add(self, y_true: bool, y_pred: bool) -> None:
        if y_true and y_pred:
            self.tp += 1
        elif y_true and (not y_pred):
            self.fn += 1
        elif (not y_true) and y_pred:
            self.fp += 1
        else:
            self.tn += 1

    def metrics(self) -> Dict[str, Any]:
        sens = self.tp / (self.tp + self.fn) if (self.tp + self.fn) else None
        spec = self.tn / (self.tn + self.fp) if (self.tn + self.fp) else None
        ppv = self.tp / (self.tp + self.fp) if (self.tp + self.fp) else None
        npv = self.tn / (self.tn + self.fn) if (self.tn + self.fn) else None
        return {"sensitivity": sens, "specificity": spec, "ppv": ppv, "npv": npv}


def _write_panel_catalog_csv(out_path: Path) -> Dict[str, Any]:
    """Call panel_catalog endpoint and write to CSV."""
    from fastapi.testclient import TestClient  # local import to keep script import-light
    from api.main import app

    c = TestClient(app)
    resp = c.get("/api/ayesha/therapy-fit/panel_catalog?level=all")
    resp.raise_for_status()
    payload = resp.json()

    rows: List[Dict[str, Any]] = []
    for lvl in ("L1", "L2", "L3"):
        drugs = (payload.get(lvl) or {}).get("drugs") or []
        for d in drugs:
            if not isinstance(d, dict):
                continue
            rows.append(
                {
                    "level": lvl,
                    "name": d.get("name"),
                    "evidence_tier": d.get("evidence_tier"),
                    "badges": json.dumps(d.get("badges") or []),
                    "citations_count": int(d.get("citations_count") or 0),
                    "label_status": d.get("label_status"),
                    "ruo_reason": d.get("ruo_reason"),
                }
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["level", "name"])
        w.writeheader()
        for r in rows:
            w.writerow(r)

    return {"rows": len(rows), "out_path": str(out_path)}


async def _compute_escape_metrics_from_gt_async(gt_path: Path, min_pos_for_measurable: int) -> List[Dict[str, Any]]:
    """
    Compute escape-warning metrics from MSK-Spectrum offline ground truth.

    We report two rule variants:
    - current_rule: uses ovarian.detect_escape() as implemented
    - strict_both_flags: requires BOTH flags true (high-specificity alert)
    """
    from api.services.resistance_prophet.signals import ovarian

    conf_current = Confusion()
    conf_strict = Confusion()

    with gt_path.open("r", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            y_true = _bool(row.get("composite_escape_observed"))
            ctdna = _bool(row.get("ctdna_rise_flag"))
            ca125 = _bool(row.get("ca125_rebound_flag"))

            # current rule: call production signal (offline; no HTTP)
            current_sae = {"ctdna_rise_flag": ctdna, "ca125_rebound_flag": ca125}
            baseline_sae = {"is_population_average": True}
            sig = await ovarian.detect_escape(current_sae=current_sae, baseline_sae=baseline_sae, drug_class=None)
            y_pred_current = bool(getattr(sig, "detected", False))

            # strict rule: both flags true (intentionally high specificity)
            y_pred_strict = bool(ctdna and ca125)

            conf_current.add(y_true, y_pred_current)
            conf_strict.add(y_true, y_pred_strict)

    def pack(name: str, conf: Confusion) -> Dict[str, Any]:
        m = conf.metrics()
        sens = m["sensitivity"]
        spec = m["specificity"]
        ppv = m["ppv"]

        sens_ci = _wilson_ci(conf.tp, conf.tp + conf.fn) if (conf.tp + conf.fn) else (None, None)
        spec_ci = _wilson_ci(conf.tn, conf.tn + conf.fp) if (conf.tn + conf.fp) else (None, None)
        ppv_ci = _wilson_ci(conf.tp, conf.tp + conf.fp) if (conf.tp + conf.fp) else (None, None)

        not_measurable = conf.positives < int(min_pos_for_measurable)
        prevalence = (conf.positives / conf.n) if conf.n else None

        return {
            "rule": name,
            "episodes": conf.n,
            "positives": conf.positives,
            "prevalence": prevalence,
            "tp": conf.tp,
            "fp": conf.fp,
            "tn": conf.tn,
            "fn": conf.fn,
            "sensitivity": sens,
            "sens_ci_low": sens_ci[0],
            "sens_ci_high": sens_ci[1],
            "specificity": spec,
            "spec_ci_low": spec_ci[0],
            "spec_ci_high": spec_ci[1],
            "ppv": ppv,
            "ppv_ci_low": ppv_ci[0],
            "ppv_ci_high": ppv_ci[1],
            "not_measurable": bool(not_measurable),
            "not_measurable_reason": f"positives<{min_pos_for_measurable}" if not_measurable else "",
        }

    return [pack("current_rule", conf_current), pack("strict_both_flags", conf_strict)]


def _compute_escape_metrics_from_gt(gt_path: Path, min_pos_for_measurable: int) -> List[Dict[str, Any]]:
    return asyncio.run(_compute_escape_metrics_from_gt_async(gt_path, min_pos_for_measurable=min_pos_for_measurable))


def _write_escape_metrics_csv(rows: List[Dict[str, Any]], out_path: Path) -> Dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys()) if rows else ["rule", "episodes"]
    with out_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return {"rows": len(rows), "out_path": str(out_path)}


def _write_one_page_report(panel_csv: Path, escape_csv: Path, out_path: Path) -> None:
    """
    One-page, plain-language report: what's validated vs not validated (RUO-only).
    """
    # Read escape summary for inclusion
    esc_rows: List[Dict[str, Any]] = []
    with escape_csv.open("r", newline="") as f:
        esc_rows = list(csv.DictReader(f))

    def fmt(x: Any) -> str:
        if x is None or x == "":
            return "NA"
        try:
            return f"{float(x):.3f}"
        except Exception:
            return str(x)

    lines = []
    lines.append("# Ayesha MVP Evaluation (RUO)\n")
    lines.append(f"**Generated**: {__import__('datetime').datetime.utcnow().isoformat()}Z\n")
    lines.append("## What’s validated (high-trust integrity)\n")
    lines.append("- Endpoints return computed, auditable structured objects (no free-text invention).\n")
    lines.append("- `drug/{name}` query is anti-hallucination: not in panel → `found=false` + refusal messaging.\n")
    lines.append("- Panel catalog is dumpable and versionable from canonical per-level runs.\n")
    lines.append("\n## What is RUO-only / not clinically validated\n")
    lines.append("- **Calibration**: absolute `efficacy_score` is not clinically calibrated; use banding + evidence tags, not raw score thresholds.\n")
    lines.append("- **Escape warnings**: validated only as a research signal; performance depends on prevalence and gating.\n")
    lines.append("- **Regulatory status**: `label_status` defaults to `UNKNOWN` unless curated; off-label hypotheses are allowed but must be framed RUO.\n")
    lines.append("\n## Offline escape replay (MSK-Spectrum ground truth)\n")
    for r in esc_rows:
        lines.append(f"- **{r['rule']}**: episodes={r['episodes']}, positives={r['positives']}, TP={r['tp']} FP={r['fp']} TN={r['tn']} FN={r['fn']}, ")
        lines.append(
            f"sens={fmt(r.get('sensitivity'))} (CI {fmt(r.get('sens_ci_low'))}-{fmt(r.get('sens_ci_high'))}), "
            f"spec={fmt(r.get('specificity'))} (CI {fmt(r.get('spec_ci_low'))}-{fmt(r.get('spec_ci_high'))}), "
            f"ppv={fmt(r.get('ppv'))} (CI {fmt(r.get('ppv_ci_low'))}-{fmt(r.get('ppv_ci_high'))}), "
            f"not_measurable={r.get('not_measurable')}{(' ('+r.get('not_measurable_reason')+')') if r.get('not_measurable_reason') else ''}\n"
        )
    lines.append("\n## Artifacts\n")
    lines.append(f"- Panel catalog CSV: `{panel_csv}`\n")
    lines.append(f"- Escape metrics CSV: `{escape_csv}`\n")
    lines.append("\n## Policy guardrails (hard)\n")
    lines.append("- UI/chat may only restate structured fields from endpoints (scores, evidence_tier, badges, citations_count, label_status, ruo_reason, found).\n")
    lines.append("- If `found=false`, UI must say **“not evaluated / not in panel”** and refuse speculation.\n")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(lines), encoding="utf-8")


def main() -> int:
    out_dir = Path(os.getenv("AYESHA_MVP_OUT_DIR", str(ROOT / "therapy_fit_validation" / "receipts" / "latest")))
    gt_path = Path(os.getenv("AYESHA_MVP_ESCAPE_GT", str(ROOT / "data" / "MSK-Spectrum" / "ground_truth" / "msk_spectrum_episode_features.csv")))
    min_pos = int(os.getenv("AYESHA_MVP_MIN_POS_FOR_MEASURABLE", "10") or "10")

    panel_csv = out_dir / "ayesha_mvp_panel_catalog.csv"
    escape_csv = out_dir / "ayesha_mvp_escape_metrics.csv"
    report_md = ROOT / "therapy_fit_validation" / "reports" / "AYESHA_MVP_EVALUATION.md"

    panel_meta = _write_panel_catalog_csv(panel_csv)
    if not gt_path.exists():
        raise FileNotFoundError(f"Escape ground truth not found: {gt_path}")

    escape_rows = _compute_escape_metrics_from_gt(gt_path, min_pos_for_measurable=min_pos)
    escape_meta = _write_escape_metrics_csv(escape_rows, escape_csv)

    _write_one_page_report(panel_csv=panel_csv, escape_csv=escape_csv, out_path=report_md)

    print("Ayesha MVP Evaluation complete")
    print(f"- panel_catalog_csv: {panel_meta['out_path']} (rows={panel_meta['rows']})")
    print(f"- escape_metrics_csv: {escape_meta['out_path']} (rows={escape_meta['rows']})")
    print(f"- report: {report_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

