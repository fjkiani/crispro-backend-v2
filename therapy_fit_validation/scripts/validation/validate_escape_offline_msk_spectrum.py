#!/usr/bin/env python3
"""
Offline MSK-Spectrum escape replay (no HTTP).

Purpose:
- Validate phenotype-level escape warnings against MSK-Spectrum ground-truth episodes
  without relying on API availability.

Ground truth source:
- data/MSK-Spectrum/ground_truth/msk_spectrum_episode_features.csv

Output:
- Prints sensitivity/specificity + counts to stdout

RUO:
- This validates warning directionality, not clinical utility.
"""

from __future__ import annotations

import asyncio
import csv
from dataclasses import asdict
from pathlib import Path
from typing import Dict, Any, Tuple
import sys

ROOT = Path(__file__).resolve().parents[3]  # oncology-backend-minimal/
sys.path.insert(0, str(ROOT))

from api.services.resistance_prophet.signals import ovarian  # noqa: E402
GT = ROOT / "data" / "MSK-Spectrum" / "ground_truth" / "msk_spectrum_episode_features.csv"


THERAPY_CLASS_TO_DRUG_CLASS = {
    # MSK ground-truth therapy classes → our minimal mapping keys (used only for metadata)
    "PARPi": "parp_inhibitor",
    "Anti Angiogenic": "bevacizumab",
    "Chemotherapy": "platinum",
    "Immunotherapy": "checkpoint_inhibitor",
}


def _bool(x: Any) -> bool:
    if isinstance(x, bool):
        return x
    if x is None:
        return False
    s = str(x).strip().lower()
    return s in ("1", "true", "yes", "y", "t")


async def _predict_episode(row: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """
    Use ovarian.detect_escape() with longitudinal flags.
    We intentionally do NOT require mechanism vectors here.
    """
    therapy_class = (row.get("therapy_class") or "").strip()
    drug_class = THERAPY_CLASS_TO_DRUG_CLASS.get(therapy_class)

    current_sae = {
        "ctdna_rise_flag": _bool(row.get("ctdna_rise_flag")),
        "ca125_rebound_flag": _bool(row.get("ca125_rebound_flag")),
    }
    # Make baseline truthy + mark as population average (penalized reliability)
    baseline_sae = {"is_population_average": True}

    sig = await ovarian.detect_escape(current_sae=current_sae, baseline_sae=baseline_sae, drug_class=drug_class)
    out = asdict(sig)
    predicted = bool(out.get("detected"))
    return predicted, out


async def main() -> int:
    if not GT.exists():
        raise FileNotFoundError(f"Ground truth not found: {GT}")

    tp = fp = tn = fn = 0
    n = 0

    with GT.open("r", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            n += 1
            y_true = _bool(row.get("composite_escape_observed"))
            y_pred, _ = await _predict_episode(row)
            if y_true and y_pred:
                tp += 1
            elif y_true and (not y_pred):
                fn += 1
            elif (not y_true) and y_pred:
                fp += 1
            else:
                tn += 1

    sens = tp / (tp + fn) if (tp + fn) else None
    spec = tn / (tn + fp) if (tn + fp) else None

    print("MSK-Spectrum offline escape replay")
    print(f"- episodes: {n}")
    print(f"- TP: {tp}  FP: {fp}  TN: {tn}  FN: {fn}")
    print(f"- sensitivity: {sens if sens is not None else 'NA'}")
    print(f"- specificity: {spec if spec is not None else 'NA'}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

