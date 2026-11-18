"""Load Table 4 door-matched LOTO lift CSV (receipt artifact for Gate 4)."""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from typing import Any

_TABLE = (
    Path(__file__).resolve().parents[2] / "resources" / "table4_door_matched_lift.csv"
)


@lru_cache(maxsize=1)
def load_door_matched_lift_table() -> list[dict[str, Any]]:
    if not _TABLE.is_file():
        raise FileNotFoundError(f"Missing door lift table: {_TABLE}")
    with _TABLE.open(newline="") as f:
        return list(csv.DictReader(f))


def door_matched_cohorts() -> list[dict[str, Any]]:
    return [r for r in load_door_matched_lift_table() if str(r.get("door_matched")).lower() == "true"]


def _cohort_matches_active_door(cohort_id: str, active_door: str) -> bool:
    """Map active_door to Table 4 door_matched cohort rows (not bilinear JSON LOTO prose)."""
    door2 = "DOOR_2" in active_door or "HIBERNATION" in active_door
    if "_Door1_" in cohort_id or cohort_id.endswith("_Door1_n11"):
        return not door2
    if "_Door2_" in cohort_id or "GDSC2_PRISM_Door2" in cohort_id:
        return door2
    if cohort_id == "BriTROC1_s3_n98_diagnosis":
        return not door2
    if cohort_id == "BriTROC1_s3_n98_n67":
        return door2
    return False


def _row_to_ranked_trial_8d(row: dict[str, Any]) -> dict[str, Any]:
    regimen = row.get("trial_or_regimen") or row.get("cohort_id")
    return {
        "cohort_id": row.get("cohort_id"),
        "drug_name": regimen,
        "trial_or_regimen": regimen,
        "door_matched": True,
        "n_total": row.get("n_total"),
        "loto_heldout_auroc": row.get("loto_heldout_auroc"),
        "delta_score_lift": row.get("delta_score_lift"),
        "metric_type": row.get("metric_type"),
    }


def ranked_trials_8d_for_active_door(active_door: str) -> list[dict[str, Any]]:
    """Door-aligned Table 4 lift cohorts for bundle `ranked_trials_8d` (Gate 4 consumer)."""
    return [
        _row_to_ranked_trial_8d(r)
        for r in door_matched_cohorts()
        if _cohort_matches_active_door(str(r.get("cohort_id", "")), active_door)
    ]


def door_lift_table4_receipt(active_door: str) -> dict[str, Any]:
    """Receipt blob for bilinear_decoder_receipt — explicit Table 4 door lift, not decoder LOTO summary."""
    matched = ranked_trials_8d_for_active_door(active_door)
    by_id = {str(r.get("cohort_id")): r for r in door_matched_cohorts()}

    def _britroc_slice(key: str) -> dict[str, Any] | None:
        row = by_id.get(key)
        if not row:
            return None
        return {
            "cohort_id": key,
            "n_total": int(float(row["n_total"])) if row.get("n_total") not in (None, "") else None,
            "loto_heldout_auroc": float(row["loto_heldout_auroc"]) if row.get("loto_heldout_auroc") not in (None, "") else None,
            "delta_score_lift": row.get("delta_score_lift"),
            "door_matched": True,
        }

    return {
        "artifact": "table4_door_matched_lift.csv",
        "publications_path": "publications/02-trial-matching/tables/table4_door_matched_lift.csv",
        "active_door": active_door,
        "door_matched_cohorts_for_door": matched,
        "britroc_n98_diagnosis": _britroc_slice("BriTROC1_s3_n98_diagnosis"),
        "britroc_n67_complete": _britroc_slice("BriTROC1_s3_n98_n67"),
    }
