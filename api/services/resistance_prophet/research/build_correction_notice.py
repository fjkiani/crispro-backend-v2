"""Build the Track B calibration-claim correction notice.

Scans the upstream publication repositories for Track B ``CALIBRATED_RUO`` claim sites,
records each with file, line, enclosing block and file SHA-256, and emits a
machine-readable correction notice.

Why a notice instead of an in-place edit
----------------------------------------
All four claim sites live in *frozen publication receipt/figure* trees in separate
repositories (``crispro_ms``, ``crispro_inspect``). Editing sealed receipts in place
would rewrite published evidence. This notice supersedes the claim without amending
history, and is the artifact to apply when those repositories are opened for revision.

Usage:
    python -m api.services.resistance_prophet.research.build_correction_notice --write
    python -m api.services.resistance_prophet.research.build_correction_notice --check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from typing import Any, Dict, List, Optional

from api.services.resistance_prophet.research.track_b_v3 import payload_checksum

HERE = pathlib.Path(__file__).parent
ARTIFACTS = HERE / "artifacts"
NOTICE_NAME = "track_b_calibration_correction_notice.json"

SUPERSEDED_CLAIM = "CALIBRATED_RUO"
CORRECTED_GRADE = "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED"

#: Upstream trees scanned for Track B claim sites.
SCAN_ROOTS = [
    pathlib.Path("/workspace/crispro_ms/publications/14-hgsoc-biomarker-subsystem/03-resistance-biomarker-framework"),
    pathlib.Path("/workspace/crispro_inspect/publications/14-hgsoc-biomarker-subsystem/03-resistance-biomarker-framework"),
]

#: Files to inspect, relative to each scan root.
SCAN_FILES = [
    "receipts/model_53_v3.json",
    "figures/fig_v3_model53_recalibration.svg",
]


def sha256_file(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _enclosing_track_block(lines: List[str], lineno: int) -> Optional[str]:
    """Nearest preceding top-level ``"track_*": {`` key above ``lineno`` (1-indexed)."""
    key = None
    for line in lines[:lineno]:
        s = line.strip()
        if s.startswith('"track_') and s.endswith("{"):
            key = s.rstrip("{").strip().rstrip(":").strip('"')
    return key


def scan() -> List[Dict[str, Any]]:
    sites: List[Dict[str, Any]] = []
    for root in SCAN_ROOTS:
        for rel in SCAN_FILES:
            p = root / rel
            if not p.exists():
                continue
            text = p.read_text(errors="replace")
            lines = text.split("\n")
            is_json = p.suffix == ".json"
            for i, line in enumerate(lines, start=1):
                if SUPERSEDED_CLAIM not in line:
                    continue
                # Exclude the v2 comparator's distinct BORDERLINE verdict.
                if "CALIBRATED_RUO_BORDERLINE" in line:
                    continue
                block = _enclosing_track_block(lines, i) if is_json else None
                # For the figure, confirm the panel is Track B.
                track_b = (
                    (block or "").startswith("track_B")
                    if is_json
                    else ("Track B" in text)
                )
                if not track_b:
                    continue
                sites.append(
                    {
                        "repo": root.parts[2] if len(root.parts) > 2 else str(root),
                        "path": str(p),
                        "line": i,
                        "kind": "receipt_json" if is_json else "figure_svg",
                        "enclosing_block": block,
                        "excerpt": line.strip()[:200],
                        "file_sha256": sha256_file(p),
                        "editable_in_this_repo": False,
                        "action_required": (
                            "Replace the Track B verdict string with %s when this "
                            "publication tree is opened for revision." % CORRECTED_GRADE
                        ),
                    }
                )
    return sites


def build() -> Dict[str, Any]:
    ev = json.loads((ARTIFACTS / "track_b_v3_evidence.json").read_text())["payload"][
        "published_evidence"
    ]
    sites = scan()
    payload = {
        "notice_version": "track_b_calibration_correction.v1",
        "model_id": "track_b_v3",
        "superseded_claim": SUPERSEDED_CLAIM,
        "corrected_evidence_grade": CORRECTED_GRADE,
        "calibration_status": "FAILED",
        "rationale": ev["correction_rationale"],
        "preserved_measured_evidence": {
            "oof_auc": ev["oof_auc"],
            "oof_auc_ci95": ev["oof_auc_ci95"],
            "permutation_p": ev["permutation_p"],
            "brier": ev["brier"],
            "n_events": ev["n_events"],
            "n_total_inferred": ev["n_total_inferred"],
            "prevalence": ev["prevalence"],
            "brier_prevalence_only": ev["brier_prevalence_only"],
            "brier_ratio_model_over_baseline": ev["brier_ratio_model_over_baseline"],
            "calibration_assessment": "failed",
            "feature_selection_audit": "PENDING_SOURCE_COHORTS",
        },
        "claim_sites": sites,
        "n_claim_sites": len(sites),
        "in_repo_enforcement": [
            "api/services/resistance_prophet/research/evidence.py::assign_evidence_grade "
            "cannot return a CALIBRATED_* grade without an explicit calibration PASS.",
            "api/services/resistance_prophet/research/evidence.py::guard_serialization "
            "refuses to serialize a calibration-claiming grade when calibration failed.",
            "api/services/resistance_prophet/research/track_b_v3.py emits only "
            "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED.",
        ],
        "out_of_scope_note": (
            "All claim sites are in separate frozen publication repositories. This notice "
            "supersedes the claim without amending sealed receipts; no cross-repo write is "
            "performed."
        ),
    }
    return {"payload": payload, "payload_sha256": payload_checksum(payload)}


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    doc = build()
    target = ARTIFACTS / NOTICE_NAME
    text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    if args.write:
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        print("wrote %s  sites=%d  payload_sha256=%s"
              % (NOTICE_NAME, doc["payload"]["n_claim_sites"], doc["payload_sha256"]))
        for s in doc["payload"]["claim_sites"]:
            print("   %s:%d  [%s]  %s" % (s["path"], s["line"], s["kind"], s["enclosing_block"]))
        return 0

    if not target.exists():
        print("MISSING %s" % NOTICE_NAME)
        return 1
    same = json.loads(target.read_text()) == doc
    print("%s %s sites=%d" % ("OK    " if same else "DRIFT ", NOTICE_NAME, doc["payload"]["n_claim_sites"]))
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
