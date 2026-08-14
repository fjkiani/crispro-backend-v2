"""Regenerate the research evidence artifacts from their frozen source receipts.

Every number in the committed artifacts is *derived here* from an upstream receipt and
stamped with that receipt's SHA-256, so no evidence value is hand-typed. Run:

    python -m api.services.resistance_prophet.research.build_artifacts --check
    python -m api.services.resistance_prophet.research.build_artifacts --write

``--check`` recomputes the artifacts and diffs them against what is committed,
which is how CI detects artifact drift or tampering.

Source receipts live outside this repository; their SHA-256 values are embedded in the
artifacts so the artifacts remain independently verifiable when the sources are absent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
from typing import Any, Dict, Optional

from api.services.resistance_prophet.research.evidence import (
    assess_calibration,
    prevalence_baseline_brier,
)
from api.services.resistance_prophet.research.track_b_v3 import (
    FEATURE_ORDER,
    payload_checksum,
)

HERE = pathlib.Path(__file__).parent
ARTIFACTS = HERE / "artifacts"

# Frozen upstream receipts (outside this repo).
MS_RECEIPTS = pathlib.Path(
    "/workspace/crispro_ms/publications/14-hgsoc-biomarker-subsystem/"
    "03-resistance-biomarker-framework/receipts"
)
BRENUS_TRACKA = pathlib.Path("/workspace/Brenus/clinical_validation/trackA")

SRC_V3 = MS_RECEIPTS / "model_53_v3.json"
SRC_V2 = MS_RECEIPTS / "model_53_v2_comparator.json"
SRC_S3_MODEL = BRENUS_TRACKA / "cn_resistance_scorer_frozen_model.json"
SRC_S3_CV = BRENUS_TRACKA / "s3_diag_cv_validation.json"


def sha256_file(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _require(p: pathlib.Path) -> pathlib.Path:
    if not p.exists():
        raise SystemExit("source receipt missing: %s" % (p,))
    return p


def build_track_b() -> Dict[str, Any]:
    v3 = json.loads(_require(SRC_V3).read_text())
    v2 = json.loads(_require(SRC_V2).read_text())
    tb = v3["track_B_parsimonious_resistance_classifier"]
    v2m = v2["model_53_v2_expression_logit"]

    if list(tb["feature_set"]) != list(FEATURE_ORDER):
        raise SystemExit(
            "feature order drift: receipt %r vs contract %r"
            % (tb["feature_set"], list(FEATURE_ORDER))
        )

    # n=518 is NOT in the v3 receipt. It is carried by the v2 comparator, which reports
    # the same n_cohorts (5) and events (52). Recorded explicitly as an inference.
    n_total = v2m["n"]
    if not (tb["n_events"] == v2m["events"] and tb["n_cohorts"] == v2m["n_cohorts"]):
        raise SystemExit("v2/v3 linkage assumption failed; refusing to infer n_total")

    calib = assess_calibration(tb["brier"], tb["n_events"], n_total)

    # Deliberately empty: the receipt carries no deployable parameters, and none are
    # borrowed from the 14-feature v2 model.
    deployable_parameters = {"coefficients": None, "intercept": None, "normalization": None}

    payload = {
        "artifact_version": "track_b_v3.evidence.v1",
        "model_id": "track_b_v3",
        "feature_order": list(FEATURE_ORDER),
        "deployable_parameters": deployable_parameters,
        "published_evidence": {
            "oof_auc": tb["oof_auc"],
            "oof_auc_ci95": tb["oof_auc_ci"],
            "ci_excludes_null": tb["ci_excludes_0.5"],
            "permutation_p": tb["permutation_p"],
            "brier": tb["brier"],
            "n_events": tb["n_events"],
            "n_total_inferred": n_total,
            "n_total_provenance": (
                "INFERRED from model_53_v2_comparator.json (n=%d, events=%d, n_cohorts=%d), "
                "which matches the v3 events/cohort counts. NOT a v3 receipt field."
                % (v2m["n"], v2m["events"], v2m["n_cohorts"])
            ),
            "prevalence": tb["n_events"] / n_total,
            "brier_prevalence_only": prevalence_baseline_brier(tb["n_events"], n_total),
            "brier_ratio_model_over_baseline": calib.ratio_model_over_baseline,
            "n_cohorts": tb["n_cohorts"],
            "raw_epv": tb["raw_epv"],
            "locked_threshold": tb["locked_threshold"],
            "superseded_verdict": tb["verdict"],
            "corrected_evidence_grade": "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED",
            "correction_rationale": (
                "The %s verdict was derived from discrimination evidence only "
                "(bootstrap CI excludes 0.5; permutation p=%.6f). Reported Brier %.5f is "
                "%.4fx WORSE than the prevalence-only Brier %.6f at %d/%d. No calibration "
                "test is present in the receipt."
                % (
                    tb["verdict"],
                    tb["permutation_p"],
                    tb["brier"],
                    calib.ratio_model_over_baseline,
                    calib.baseline_brier,
                    tb["n_events"],
                    n_total,
                )
            ),
        },
        "calibration_assessment": calib.to_dict(),
        "feature_selection_audit": "PENDING_SOURCE_COHORTS",
        "feature_selection_concern": (
            "The 5 v3 features were selected from the 14 v2 features on the SAME %d samples "
            "/ %d events. AUROC %.3f->%.4f with permutation p %.3f->%.6f is consistent with "
            "selection-induced optimism. The receipt contains no select-within-fold check. "
            "Note the 5 are not simply the v2 top-5 coefficients (KRAS ranks 8th at %.4f), "
            "so the selection rule itself must be traced."
            % (
                n_total,
                tb["n_events"],
                v2m["oof_auc"],
                tb["oof_auc"],
                v2m["permutation_p"],
                tb["permutation_p"],
                v2m["final_coefficients_expr"]["KRAS"],
            )
        ),
        "intended_use": "RESEARCH_STRATIFICATION",
        "known_limitations": [
            "No deployable coefficients/intercept/normalization in the frozen receipt.",
            "Calibration FAILED against the prevalence-only baseline.",
            "Feature-selection optimism unaudited (source cohorts unavailable).",
            "No overlap cohort with S3, so no combined-performance claim is supportable.",
            "Never a clinical or default scorer; does not influence routing.",
        ],
        "provenance": {
            "source_receipt": SRC_V3.name,
            "source_receipt_sha256": sha256_file(SRC_V3),
            "comparator_receipt": SRC_V2.name,
            "comparator_receipt_sha256": sha256_file(SRC_V2),
            "generator": "api.services.resistance_prophet.research.build_artifacts",
        },
    }
    return {"payload": payload, "payload_sha256": payload_checksum(payload)}


def build_s3() -> Dict[str, Any]:
    fm = json.loads(_require(SRC_S3_MODEL).read_text())
    cv = json.loads(_require(SRC_S3_CV).read_text())
    model = fm["model"]

    def dig(d: Dict[str, Any], *names: str) -> Optional[Any]:
        """Find the first matching leaf by key name anywhere in a nested dict."""
        for n in names:
            if n in d:
                return d[n]
        for v in d.values():
            if isinstance(v, dict):
                got = dig(v, *names)
                if got is not None:
                    return got
        return None

    n = dig(cv, "n")
    n_res = dig(cv, "n_resistant")
    n_sen = dig(cv, "n_sensitive")
    brier_oof = dig(cv, "brier_oof")
    brier_prev = dig(cv, "brier_prevalence_only")
    auroc_res = dig(cv, "cv_auroc_mean_for_resistance")
    auroc_raw = dig(cv, "raw_univariate_auroc")

    calib = assess_calibration(brier_oof, n_res, n)

    payload = {
        "artifact_version": "s3_resistance.frozen.v1",
        "model_id": "s3_resistance_oriented",
        "form": model["form"],
        "parameters": {
            "mu": model["mu"],
            "sd": model["sd"],
            "beta0": model["beta0"],
            "beta1": model["beta1"],
        },
        "direction": {
            "raw_axis_meaning": "s3 is a BRCA1/2-HRD copy-number signature exposure (Macintyre 2018).",
            "protective": True,
            "protective_statement": "HIGH s3 => HR-deficient => platinum-SENSITIVE.",
            "resistance_orientation": "Resistance ranking is the REVERSED axis (beta1 < 0).",
            "beta1_sign_negative": model["beta1"] < 0,
        },
        "published_evidence": {
            "n": n,
            "n_resistant": n_res,
            "n_sensitive": n_sen,
            "prevalence": (n_res / n) if (n_res and n) else None,
            "raw_axis_auroc": auroc_raw,
            "resistance_oriented_auroc": auroc_res,
            "loo_auroc": dig(cv, "loo_auroc"),
            "permutation_p_two_sided": dig(cv, "empirical_p_two_sided"),
            "brier_oof": brier_oof,
            "brier_prevalence_only": brier_prev,
            "brier_ratio_model_over_baseline": calib.ratio_model_over_baseline,
        },
        "calibration_assessment": calib.to_dict(),
        "calibration_status": "FAILED",
        "intended_use": "RESEARCH_STRATIFICATION",
        "evidence_grade": "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED",
        "honesty_statement": (
            "This RE-DERIVES a known HRD/platinum-sensitivity axis with an independent "
            "implementation: method validation, not a novel biomarker. It is a "
            "CN-exposure -> outcome association, NOT a synthetic-lethal knockout."
        ),
        "known_limitations": [
            "Absolute risk is NOT trustworthy: OOF Brier is worse than the prevalence baseline.",
            "Internal cross-validation only (n=67, 9 events). Discovery-grade, not clinically proven.",
            "s3 CANNOT be computed from a BAM in this repository; a precomputed value is required.",
            "Rank/threshold use only. Never emit absolute risk or a confidence percentage.",
        ],
        "provenance": {
            "frozen_model": SRC_S3_MODEL.name,
            "frozen_model_sha256": sha256_file(SRC_S3_MODEL),
            "validation_receipt": SRC_S3_CV.name,
            "validation_receipt_sha256": sha256_file(SRC_S3_CV),
            "generator": "api.services.resistance_prophet.research.build_artifacts",
        },
    }
    return {"payload": payload, "payload_sha256": payload_checksum(payload)}


BUILDERS = {
    "track_b_v3_evidence.json": build_track_b,
    "s3_resistance_frozen.json": build_s3,
}


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="write artifacts to disk")
    g.add_argument("--check", action="store_true", help="verify committed artifacts match sources")
    args = ap.parse_args(argv)

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    rc = 0
    for name, builder in BUILDERS.items():
        doc = builder()
        target = ARTIFACTS / name
        text = json.dumps(doc, indent=2, sort_keys=True) + "\n"
        if args.write:
            target.write_text(text)
            print("wrote %s  payload_sha256=%s" % (name, doc["payload_sha256"]))
        else:
            if not target.exists():
                print("MISSING %s" % name)
                rc = 1
                continue
            same = json.loads(target.read_text()) == doc
            print("%s %s payload_sha256=%s" % ("OK     " if same else "DRIFT  ", name, doc["payload_sha256"]))
            rc = rc or (0 if same else 1)
    return rc


if __name__ == "__main__":
    sys.exit(main())
