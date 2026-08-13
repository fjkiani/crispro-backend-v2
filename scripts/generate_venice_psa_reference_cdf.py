#!/usr/bin/env python3
"""Freeze the VENICE PSA ``k_day`` reference CDF used by the prostate axis.

Run this BEFORE touching the serializer or the router. It reconstructs the exact
eligible VENICE analysis population behind the locked external Cox model and
emits a de-identified, deterministically serialized artifact.

    python3 scripts/generate_venice_psa_reference_cdf.py \
        --source /path/to/kelim_multicohort_standardized.parquet \
        --generated-utc 2026-08-13T00:00:00Z

ELIGIBLE POPULATION (hard invariants; the script exits non-zero rather than
emitting a substituted artifact):

* trial == VENICE
* complete ``k``, ``os_weeks``, ``event``, ``age_ge65``, ``ecog`` (the covariates
  the locked model uses)
* finite, strictly positive ``k`` (positive estimable early PSA decline; the
  source table is the positive-rate set, which already implies at least three
  distinct PSA observations in the locked 0-105 day early window)
* week-15 landmark survivor under the locked rule ``os_weeks > 15.0``
* resulting ``n == 446`` with ``296`` events

The patient-level source table is passed in by path and is never embedded,
copied or committed. Only its SHA-256 digest and the sorted derived decline-rate
knots reach the artifact. No patient id, sample id, date, visit, covariate,
outcome or join key is written.

DETERMINISM. ``generated_utc`` is an explicit argument so two runs can be proven
byte-identical, and it is excluded from the hashed region so ``content_sha256``
is additionally invariant to generation time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from typing import Any, Dict, List

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from api.services.tumor_marker_kinetics.models import (  # noqa: E402
    IDENTIFIER_KEYS,
    NORMAL_QUANTILE_97_5,
    PROGNOSTIC_INDEX_DISCLOSURE,
    PROSTATE_PSA_COX_BETA,
    PROSTATE_PSA_COX_SE,
    RELATIVE_PROGNOSTIC_BAND_LOWER,
    RELATIVE_PROGNOSTIC_BAND_SEMANTICS,
    RELATIVE_PROGNOSTIC_BAND_UPPER,
)
from api.services.tumor_marker_kinetics.reference_cdf import (  # noqa: E402
    ARTIFACT_FILENAME,
    ARTIFACT_TYPE,
    ARTIFACT_VERSION,
    DEFAULT_EPSILON,
    EXPECTED_N_EVENTS_REFERENCE,
    EXPECTED_N_REFERENCE,
    artifact_path,
    build_plotting_positions,
    canonical_json_bytes,
    content_digest,
    file_digest,
)

GENERATOR_VERSION = "1.0.0"
GENERATOR_NAME = "scripts/generate_venice_psa_reference_cdf.py"

TRIAL = "VENICE"
MODEL_COVARIATES = ("k", "os_weeks", "event", "age_ge65", "ecog")
LANDMARK_WEEKS = 15.0
EARLY_WINDOW_END_DAY = 105.0
RATE_FEATURE = "V1_mono2_plateau0_OLS__k"

SOURCE_EVIDENCE_RECEIPT = {
    "repository": "fjkiani/Brenus",
    "path": "clinical_validation/kelim/kelim_multicohort_rank_cox.json",
    "sha256": "21f3a2674368b4d95e3d1e283466fb511fa87bcb4be12354383f6b23d248e9c2",
    "json_path_of_locked_coefficient": ".external_only.terms.z_rank",
    "json_path_identical_alias": ".trial_specific.VENICE.terms.z_rank",
}

VALIDATED_POPULATION_SCOPE = (
    "VENICE comparator-arm patients who survived through the week-15 landmark "
    "with a positive, estimable early PSA decline rate and complete age/ECOG "
    "covariates. The index is defined only for this population."
)

VALIDATED_POPULATION_CRITERIA = [
    "trial VENICE (independent external cohort; placebo + docetaxel + prednisone comparator arm)",
    "at least three distinct PSA observations in the locked 0-105 day early window",
    "positive, estimable first-order PSA decline rate (k_day > 0, finite)",
    "survived through the week-15 landmark (os_weeks strictly greater than 15.0)",
    "complete age_ge65 and ECOG covariates used by the locked Cox model",
]

LIMITATIONS = [
    "Relative prognostic index only. Not an absolute survival probability.",
    "Not a treatment-benefit estimate and not a therapy recommendation.",
    "No absolute-risk calibration exists; no baseline hazard is transported.",
    "Derived from comparator/control arms only, so no treatment x kinetics "
    "interaction is estimable and treatment prediction is out of scope.",
    "A1-RSE precision gate failed: 66.5% versus 80% with RSE<0.5.",
    "Defined only among week-15 survivors with positive estimable early PSA "
    "decline; patients outside that scope fail closed with a typed reason.",
    "Quartile bands are deterministic UI display categories, not clinically "
    "validated decision thresholds.",
    "The reference distribution is a single external trial (VENICE); "
    "portability of a within-trial rank transform to other populations is "
    "untested.",
]


def _fail(message: str) -> "NoReturn":  # type: ignore[valid-type]
    sys.stderr.write(f"FAILED INVARIANT: {message}\n")
    raise SystemExit(2)


def load_eligible_rates(source: str) -> Dict[str, Any]:
    """Reconstruct the eligible VENICE analysis set and return derived rates only."""
    import pandas as pd  # imported here so the service package stays stdlib-only

    if source.endswith(".parquet"):
        frame = pd.read_parquet(source)
    elif source.endswith(".csv"):
        frame = pd.read_csv(source)
    else:
        _fail(f"unsupported source extension for {source!r}; expected .parquet or .csv")

    for column in ("trial",) + MODEL_COVARIATES:
        if column not in frame.columns:
            _fail(f"source table is missing required column {column!r}")

    rows_total = int(len(frame))
    trial_rows = frame[frame["trial"].astype(str) == TRIAL].copy()
    n_released_rows = int(len(trial_rows))

    for column in MODEL_COVARIATES:
        trial_rows[column] = pd.to_numeric(trial_rows[column], errors="coerce")

    complete = trial_rows.dropna(subset=list(MODEL_COVARIATES))
    n_complete = int(len(complete))

    positive = complete[
        complete["k"].map(lambda v: bool(math.isfinite(float(v)) and float(v) > 0.0))
    ]
    n_positive = int(len(positive))

    eligible = positive[positive["os_weeks"].astype(float) > LANDMARK_WEEKS]
    n_eligible = int(len(eligible))
    n_events = int(eligible["event"].astype(float).sum())

    rates = sorted(float(v) for v in eligible["k"].to_numpy())
    # Defensive: the identifier column must not survive into anything returned.
    del trial_rows, complete, positive, eligible, frame

    return {
        "rates": rates,
        "cascade": {
            "source_rows_total": rows_total,
            "trial_rows": n_released_rows,
            "complete_model_covariates": n_complete,
            "positive_finite_rate": n_positive,
            "week15_landmark_survivors": n_eligible,
        },
        "n_reference": n_eligible,
        "n_events_reference": n_events,
    }


def build_artifact(
    *,
    rates: List[float],
    cascade: Dict[str, int],
    n_reference: int,
    n_events_reference: int,
    source_digest: str,
    source_basename: str,
    generated_utc: str,
    generator_sha256: str,
) -> Dict[str, Any]:
    knots, positions = build_plotting_positions(rates)
    beta_low = PROSTATE_PSA_COX_BETA - NORMAL_QUANTILE_97_5 * PROSTATE_PSA_COX_SE
    beta_high = PROSTATE_PSA_COX_BETA + NORMAL_QUANTILE_97_5 * PROSTATE_PSA_COX_SE

    payload: Dict[str, Any] = {
        "artifact_type": ARTIFACT_TYPE,
        "artifact_version": ARTIFACT_VERSION,
        "artifact_filename": ARTIFACT_FILENAME,
        "marker_id": "PSA",
        "axis_id": "PROSTATE_PSA_KINETICS",
        "trial": TRIAL,
        "evidence_status": "EXTERNALLY_OS_ASSOCIATED",
        "capability": "RELATIVE_PROGNOSTIC_INDEX_ONLY",
        "absolute_risk_calibrated": False,
        "treatment_predictive": False,
        "disclosure": PROGNOSTIC_INDEX_DISCLOSURE,
        "validated_population_scope": VALIDATED_POPULATION_SCOPE,
        "validated_population_criteria": list(VALIDATED_POPULATION_CRITERIA),
        "source_evidence_receipt": dict(SOURCE_EVIDENCE_RECEIPT),
        "source_cohort_digest": source_digest,
        "source_cohort_table": {
            "basename": source_basename,
            "sha256": source_digest,
            "note": (
                "Patient-level table used only at generation time. It is not "
                "embedded, copied or committed; only this digest and the sorted "
                "derived rate knots reach the artifact."
            ),
        },
        "eligibility_cascade": dict(cascade),
        "n_reference": n_reference,
        "n_events_reference": n_events_reference,
        "rate_feature": RATE_FEATURE,
        "rate_unit": "day^-1",
        "rate_unit_aliases": ["days^-1"],
        "early_window_start_day": 0.0,
        "early_window_end_day": EARLY_WINDOW_END_DAY,
        "minimum_distinct_early_observations": 3,
        "landmark_weeks": LANDMARK_WEEKS,
        "landmark_rule": "os_weeks > 15.0 (strict; week-15 landmark survivors)",
        "landmark_rule_note": (
            "The locked evidence pipeline uses a strict inequality and its unit "
            "test drops a patient at exactly 15.0 weeks. No patient in the "
            "reference cohort sits exactly at 15.0 weeks, so the reference data "
            "alone cannot discriminate '>' from '>='; the strict rule is "
            "declared here explicitly rather than left implicit."
        ),
        "cdf_convention": (
            "Frozen empirical midrank plotting position F(k) = (L + E/2)/n with "
            "L = #{k_i < k} and E = #{k_i == k}. For a distinct value at "
            "1-indexed rank r this equals (r - 0.5)/n, which is exactly the "
            "transformation the locked Cox model was fitted on. The naive i/n "
            "ECDF is deliberately NOT used: it would return 1.0 at the "
            "reference maximum and be inconsistent with the fitted coefficient."
        ),
        "tie_convention": (
            "Tied reference values are collapsed into a single knot carrying the "
            "shared midrank plotting position. A prospective value exactly equal "
            "to a knot receives that knot's frozen position. A prospective value "
            "is never added to the reference distribution."
        ),
        "interpolation_convention": (
            "Monotone linear interpolation in (k, F) between adjacent knots. "
            "Exact at knots; continuous in between."
        ),
        "lower_extrapolation_policy": (
            "k below the lowest knot returns the lowest knot's plotting position "
            "0.5/n. Never 0."
        ),
        "upper_extrapolation_policy": (
            "k above the highest knot returns the highest knot's plotting "
            "position (n - 0.5)/n. Never 1."
        ),
        "epsilon": DEFAULT_EPSILON,
        "epsilon_policy": (
            "Defensive clamp only. The CDF is already bounded strictly inside "
            "(0, 1) by the extrapolation policy, so epsilon cannot bind on a "
            "real CDF output; it exists so a corrupted grid still cannot produce "
            "an infinite z_rank."
        ),
        "percentile_bounds": [positions[0], positions[-1]],
        "n_knots": len(knots),
        "n_tied_reference_values": n_reference - len(knots),
        "knots": knots,
        "knot_plotting_positions": positions,
        "reference_rate_min": knots[0],
        "reference_rate_max": knots[-1],
        "cox_model": {
            "formula": "OS_landmark ~ z_rank(k) + age_ge65 + ECOG",
            "rank_transform": "within-trial inverse-normal midrank: Phi^-1((rank-0.5)/n)",
            "term": "z_rank",
            "beta": PROSTATE_PSA_COX_BETA,
            "beta_standard_error": PROSTATE_PSA_COX_SE,
            "normal_quantile_97_5": NORMAL_QUANTILE_97_5,
            "beta_ci_low": beta_low,
            "beta_ci_high": beta_high,
            "hazard_ratio_per_z_rank_unit": math.exp(PROSTATE_PSA_COX_BETA),
            "hazard_ratio_ci_low": math.exp(beta_low),
            "hazard_ratio_ci_high": math.exp(beta_high),
            "p_value": 0.0023430274966805002,
            "c_index": 0.5851214122704276,
            "proportional_hazards_test_p_z_rank": 0.40391104036123127,
            "events_per_variable": 98.66666666666667,
            "direction": (
                "beta is negative: higher k_day (faster PSA elimination) maps to "
                "a higher reference percentile, a higher z_rank, a LOWER log "
                "hazard index and therefore a LOWER relative hazard multiplier."
            ),
            "precision_gate": {
                "gate": "A1-RSE",
                "requirement_pct": 80.0,
                "observed_pct": 66.5,
                "passed": False,
            },
        },
        "band_definitions": {
            "semantics": RELATIVE_PROGNOSTIC_BAND_SEMANTICS,
            "upper_threshold": RELATIVE_PROGNOSTIC_BAND_UPPER,
            "lower_threshold": RELATIVE_PROGNOSTIC_BAND_LOWER,
            "rules": [
                "percentile > 0.75 -> LOWER_RELATIVE_HAZARD",
                "0.25 <= percentile <= 0.75 -> REFERENCE_RANGE_RELATIVE_HAZARD",
                "percentile < 0.25 -> HIGHER_RELATIVE_HAZARD",
            ],
        },
        "limitations": list(LIMITATIONS),
        "contains_patient_identifiers": False,
        "contains_source_rows": False,
        "contains_dates": False,
        "deidentification_note": (
            "The knot vector is one derived regression slope per reference "
            "patient, sorted ascending and stripped of every join key. It "
            "carries no patient id, sample id, date, visit, covariate or "
            "outcome, and no row order relative to the source table. Full "
            "fidelity is retained deliberately: coarsening the grid would change "
            "prospective percentiles and would amount to reconstructing the "
            "reference from summary statistics."
        ),
        "generator": GENERATOR_NAME,
        "generator_version": GENERATOR_VERSION,
        "generator_sha256": generator_sha256,
        "generated_utc": generated_utc,
    }
    payload["content_sha256"] = content_digest(payload)
    return payload


_IDENTIFIER_VALUE_PATTERN = re.compile(
    r"(?<![a-z0-9_])(" + "|".join(re.escape(k) for k in sorted(IDENTIFIER_KEYS)) + r")(?![a-z0-9_])"
)

# Keys that legitimately *mention* an identifier concept while asserting its absence.
_DEIDENTIFICATION_ATTESTATION_KEYS = frozenset(
    {"contains_patient_identifiers", "contains_source_rows", "contains_dates"}
)


def scan_for_identifiers(node: Any, path: str = "$") -> List[str]:
    """Return human-readable violations if any identifier key or value leaked.

    Keys are matched EXACTLY against ``IDENTIFIER_KEYS`` so that a
    de-identification attestation such as ``contains_patient_identifiers`` -- a
    key that merely contains the substring ``patient_id`` while asserting the
    absence of identifiers -- is not a false positive. String values are matched
    on word boundaries, so a value that actually carried ``USUBJID`` still fails.
    """
    violations: List[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            key_text = str(key)
            if key_text.lower() in IDENTIFIER_KEYS:
                violations.append(f"identifier key {key_text!r} at {path}")
            if key_text in _DEIDENTIFICATION_ATTESTATION_KEYS:
                if value is not False:
                    violations.append(
                        f"attestation {key_text!r} at {path} must be false, got {value!r}"
                    )
                continue
            violations.extend(scan_for_identifiers(value, f"{path}.{key_text}"))
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            violations.extend(scan_for_identifiers(value, f"{path}[{index}]"))
    elif isinstance(node, str):
        for match in _IDENTIFIER_VALUE_PATTERN.finditer(node.lower()):
            violations.append(f"identifier token {match.group(1)!r} in value at {path}")
    return violations


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="patient-level standardized cohort table")
    parser.add_argument("--out", default=artifact_path(), help="artifact output path")
    parser.add_argument(
        "--generated-utc",
        default=None,
        help="ISO-8601 UTC stamp; pin it to prove two runs are byte-identical",
    )
    parser.add_argument("--expect-n", type=int, default=EXPECTED_N_REFERENCE)
    parser.add_argument("--expect-events", type=int, default=EXPECTED_N_EVENTS_REFERENCE)
    args = parser.parse_args(argv)

    if not os.path.exists(args.source):
        _fail(f"source table {args.source!r} does not exist")

    with open(args.source, "rb") as handle:
        source_digest = file_digest(handle.read())
    with open(os.path.abspath(__file__), "rb") as handle:
        generator_sha256 = file_digest(handle.read())

    extracted = load_eligible_rates(args.source)
    n_reference = extracted["n_reference"]
    n_events = extracted["n_events_reference"]

    if n_reference != args.expect_n:
        _fail(
            f"eligible VENICE denominator is {n_reference}, expected {args.expect_n}. "
            "The exact patient-level eligible VENICE rates could not be "
            "reproduced; STOPPING before any API wiring."
        )
    if n_events != args.expect_events:
        _fail(
            f"eligible VENICE event count is {n_events}, expected {args.expect_events}."
        )
    if len(extracted["rates"]) != n_reference:
        _fail("rate vector length disagrees with the eligible denominator")

    generated_utc = args.generated_utc
    if generated_utc is None:
        import datetime

        generated_utc = (
            datetime.datetime.now(datetime.timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )

    payload = build_artifact(
        rates=extracted["rates"],
        cascade=extracted["cascade"],
        n_reference=n_reference,
        n_events_reference=n_events,
        source_digest=source_digest,
        source_basename=os.path.basename(args.source),
        generated_utc=generated_utc,
        generator_sha256=generator_sha256,
    )

    raw = canonical_json_bytes(payload)
    violations = scan_for_identifiers(payload)
    if violations:
        _fail("artifact would leak identifiers: " + "; ".join(violations))

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as handle:
        handle.write(raw)

    print(f"artifact           : {args.out}")
    print(f"n_reference        : {n_reference}")
    print(f"n_events_reference : {n_events}")
    print(f"n_knots            : {payload['n_knots']} (ties collapsed: {payload['n_tied_reference_values']})")
    print(f"percentile_bounds  : {payload['percentile_bounds']}")
    print(f"rate range         : {payload['reference_rate_min']!r} .. {payload['reference_rate_max']!r}")
    print(f"content_sha256     : {payload['content_sha256']}")
    print(f"file_sha256        : {hashlib.sha256(raw).hexdigest()}")
    print(f"file_bytes         : {len(raw)}")
    print(f"generated_utc      : {generated_utc}")
    print(f"source_sha256      : {source_digest}")
    print(f"cascade            : {json.dumps(payload['eligibility_cascade'], sort_keys=True)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
