"""S3 precomputed-input contract: provenance rejection matrix, axis direction, no risk."""

import copy
import csv
import pathlib
import statistics
import hashlib
import json
import math

import pytest

from api.services.resistance_prophet.research import s3_precomputed as s3

GOOD_SHA = "c4cfba4a8796af51" + "0" * 48

VALID = {
    "input_schema_version": "s3_precomputed_input.v1",
    "checksum_version": "sha256.v1",
    "sample_id": "BRITROC_SAMP_X",
    "value": 0.0243531972097147,          # observed resistant median
    "units": "exposure_fraction",
    "specimen_timing": "diagnosis",
    "assay": "sWGS_CN_signatures",
    "calculation_method": "macintyre_2018_cn_signature_exposure.v1",
    "source_artifact_sha256": GOOD_SHA,
}


def _mutate(**kw):
    d = dict(VALID)
    for k, v in kw.items():
        if v is _DROP:
            d.pop(k, None)
        else:
            d[k] = v
    return d


class _Drop:
    pass


_DROP = _Drop()


def _write_artifact(tmp_path, payload):
    p = tmp_path / "s3.json"
    doc = {
        "payload": payload,
        "payload_sha256": hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
    }
    p.write_text(json.dumps(doc, indent=2, sort_keys=True))
    return p


# ----------------------------------------------------------------- happy path

def test_valid_input_evaluates_in_shadow_mode():
    out = s3.evaluate(VALID)
    assert out["status"] == s3.S3Status.EVALUATED_SHADOW_RUO
    assert out["raw_s3"] == VALID["value"]
    assert out["influences_routing"] is False
    assert out["intended_use"] == "RESEARCH_STRATIFICATION"


def test_z_score_uses_the_frozen_mu_and_sd():
    payload = s3.load_artifact()
    mu, sd = payload["parameters"]["mu"], payload["parameters"]["sd"]
    out = s3.evaluate(VALID)
    assert math.isclose(out["raw_s3_z"], (VALID["value"] - mu) / sd, rel_tol=1e-15)


def test_frozen_parameters_match_the_receipt():
    p = s3.load_artifact()["parameters"]
    assert p["mu"] == 0.1767425892802721
    assert p["sd"] == 0.13804070487798628
    assert p["beta0"] == -1.5244530417837185
    assert p["beta1"] == -2.349692574868657


# -------------------------------------------------------- rejection matrix

@pytest.mark.parametrize(
    "payload,expected,marker",
    [
        (_mutate(input_schema_version="s3_precomputed_input.v2"),
         s3.S3Status.REJECTED_SCHEMA_DRIFT, "unsupported_input_schema_version"),
        (_mutate(checksum_version="md5.v1"),
         s3.S3Status.REJECTED_SCHEMA_DRIFT, "unsupported_checksum_version"),
        (_mutate(surprise_field=1),
         s3.S3Status.REJECTED_SCHEMA_DRIFT, "unexpected_fields"),
        (_mutate(sample_id=_DROP),
         s3.S3Status.REJECTED_MISSING_PROVENANCE, "missing:sample_id"),
        (_mutate(calculation_method=_DROP),
         s3.S3Status.REJECTED_MISSING_PROVENANCE, "missing:calculation_method"),
        (_mutate(source_artifact_sha256=_DROP),
         s3.S3Status.REJECTED_MISSING_PROVENANCE, "missing:source_artifact_sha256"),
        (_mutate(units=_DROP),
         s3.S3Status.REJECTED_MISSING_PROVENANCE, "missing:units"),
        (_mutate(specimen_timing=_DROP),
         s3.S3Status.REJECTED_MISSING_PROVENANCE, "missing:specimen_timing"),
        (_mutate(source_artifact_sha256="deadbeef"),
         s3.S3Status.REJECTED_CHECKSUM_MISMATCH, "malformed_source_artifact_sha256"),
        (_mutate(source_artifact_sha256="G" * 64),
         s3.S3Status.REJECTED_CHECKSUM_MISMATCH, "malformed_source_artifact_sha256"),
        (_mutate(units="percent"),
         s3.S3Status.REJECTED_INVALID_UNITS, "units_not_allowed"),
        (_mutate(units="z_score"),
         s3.S3Status.REJECTED_INVALID_UNITS, "units_not_allowed"),
        (_mutate(specimen_timing="relapse"),
         s3.S3Status.REJECTED_WRONG_SPECIMEN_TIMING, "requires"),
        (_mutate(specimen_timing="delta"),
         s3.S3Status.REJECTED_WRONG_SPECIMEN_TIMING, "requires"),
        (_mutate(specimen_timing="unknown"),
         s3.S3Status.REJECTED_WRONG_SPECIMEN_TIMING, "requires"),
        (_mutate(calculation_method="my_own_nmf.v9"),
         s3.S3Status.REJECTED_UNKNOWN_CALCULATION_METHOD, "unknown_calculation_method"),
        (_mutate(value=float("nan")),
         s3.S3Status.REJECTED_VALUE_NON_FINITE, "non_finite"),
        (_mutate(value=float("inf")),
         s3.S3Status.REJECTED_VALUE_NON_FINITE, "non_finite"),
        (_mutate(value="0.2"),
         s3.S3Status.REJECTED_VALUE_NON_FINITE, "value_not_numeric_type:str"),
        (_mutate(value=True),
         s3.S3Status.REJECTED_VALUE_NON_FINITE, "value_not_numeric_type:bool"),
        (_mutate(value=-0.001),
         s3.S3Status.REJECTED_VALUE_OUT_OF_RANGE, "outside"),
        (_mutate(value=1.001),
         s3.S3Status.REJECTED_VALUE_OUT_OF_RANGE, "outside"),
        (_mutate(value=42.0),
         s3.S3Status.REJECTED_VALUE_OUT_OF_RANGE, "outside"),
    ],
)
def test_rejection_matrix(payload, expected, marker):
    out = s3.evaluate(payload)
    assert out["status"] == expected, out["rejection_reasons"]
    assert any(marker in r for r in out["rejection_reasons"]), out["rejection_reasons"]
    # Every rejection is silent on the science: no score, no risk, no stratum.
    assert out["raw_s3"] is None
    assert out["resistance_oriented_score"] is None
    assert out["research_stratum"] is None
    assert out["absolute_risk"] is None
    assert out["influences_routing"] is False


def test_unsupported_input_type_is_rejected():
    for bad in (0.24, "0.24", [0.24], None):
        out = s3.evaluate(bad)
        assert out["status"] == s3.S3Status.REJECTED_SCHEMA_DRIFT


def test_missing_artifact_is_not_evaluable(tmp_path):
    out = s3.evaluate(VALID, artifact_path=tmp_path / "absent.json")
    assert out["status"] == s3.S3Status.NOT_EVALUABLE_ARTIFACT_UNAVAILABLE


def test_tampered_artifact_is_not_evaluable(tmp_path):
    payload = copy.deepcopy(s3.load_artifact())
    p = tmp_path / "s3.json"
    p.write_text(json.dumps({"payload": payload, "payload_sha256": "0" * 64}))
    out = s3.evaluate(VALID, artifact_path=p)
    assert out["status"] == s3.S3Status.NOT_EVALUABLE_ARTIFACT_UNAVAILABLE
    assert any("checksum mismatch" in r for r in out["rejection_reasons"])


# ------------------------------------------------------------ axis direction

def test_high_s3_is_the_sensitive_end_and_low_s3_the_resistant_end():
    lo = s3.evaluate(_mutate(value=0.0))
    hi = s3.evaluate(_mutate(value=0.44169))
    assert lo["research_stratum"] == "S3_LOW__PLATINUM_RESISTANT_LEANING"
    assert hi["research_stratum"] == "S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING"
    # Resistance-oriented score must DECREASE as s3 increases (beta1 < 0).
    assert hi["resistance_oriented_score"] < lo["resistance_oriented_score"]


def test_resistance_oriented_score_is_strictly_monotone_decreasing_in_s3():
    vals = [0.0, 0.05, 0.1, 0.1767425892802721, 0.25, 0.35, 0.44169]
    scores = [s3.evaluate(_mutate(value=v))["resistance_oriented_score"] for v in vals]
    assert all(b < a for a, b in zip(scores, scores[1:])), scores


def test_raw_axis_and_resistance_axis_are_separate_fields():
    out = s3.evaluate(VALID)
    assert out["raw_s3"] == VALID["value"]
    assert out["resistance_oriented_score"] != out["raw_s3"]
    assert "PROTECTIVE" in out["raw_axis_direction"]
    assert "REVERSED" in out["resistance_orientation_note"]


def test_intermediate_stratum_exists_around_the_mean():
    at_mean = s3.evaluate(_mutate(value=0.1767425892802721))
    assert at_mean["research_stratum"] == "S3_INTERMEDIATE"
    assert abs(at_mean["raw_s3_z"]) < 1e-12


def test_evidence_reports_both_auroc_directions_without_conflating_them():
    ev = s3.evaluate(VALID)["evidence"]
    assert ev["raw_axis_auroc"] == 0.11302681992337164
    assert ev["resistance_oriented_auroc"] == 0.8807231800766283
    assert math.isclose(ev["raw_axis_auroc"] + ev["resistance_oriented_auroc"], 0.9937500000000, abs_tol=1e-6)
    assert ev["n"] == 67
    assert ev["n_resistant_events"] == 9


# -------------------------------------------------- no absolute risk, ever

def test_absolute_risk_is_always_suppressed():
    out = s3.evaluate(VALID)
    assert out["absolute_risk"] is None
    assert "Calibration FAILED" in out["absolute_risk_suppressed_reason"]


def test_no_field_in_the_output_is_a_probability():
    """The sigmoid is deliberately not applied: the score is a linear predictor."""
    out = s3.evaluate(VALID)
    assert out["resistance_oriented_score_kind"] == "monotone_linear_predictor_rank_only"
    payload = s3.load_artifact()
    mu, sd = payload["parameters"]["mu"], payload["parameters"]["sd"]
    b0, b1 = payload["parameters"]["beta0"], payload["parameters"]["beta1"]
    z = (VALID["value"] - mu) / sd
    assert math.isclose(out["resistance_oriented_score"], b0 + b1 * z, rel_tol=1e-15)
    sigmoid = 1.0 / (1.0 + math.exp(-(b0 + b1 * z)))
    assert not math.isclose(out["resistance_oriented_score"], sigmoid, rel_tol=1e-6)


def test_no_confidence_percentage_anywhere_in_the_output():
    blob = json.dumps(s3.evaluate(VALID))
    for forbidden in ("88%", "0.88 confidence", "88 percent", "confidence_percent"):
        assert forbidden not in blob
    assert "confidence" not in json.loads(blob)


def test_calibration_status_is_failed_and_reported():
    ev = s3.evaluate(VALID)["evidence"]
    assert ev["calibration_status"] == "FAILED"
    assert ev["brier_oof"] == 0.15286348564965177
    assert ev["brier_prevalence_only"] == 0.11628425038984185
    assert ev["brier_oof"] > ev["brier_prevalence_only"]


# ------------------------------------------------- out-of-distribution flagging

def test_values_beyond_the_fitting_support_are_flagged_not_rejected():
    out = s3.evaluate(_mutate(value=0.9))
    assert out["status"] == s3.S3Status.EVALUATED_SHADOW_RUO
    assert out["out_of_distribution"] is True
    assert "observed fitting support" in out["out_of_distribution_note"]


def test_values_inside_the_support_are_not_flagged():
    out = s3.evaluate(_mutate(value=0.2))
    assert out["out_of_distribution"] is False
    assert out["out_of_distribution_note"] is None


def test_simplex_domain_boundaries():
    assert s3.S3_MIN == 0.0 and s3.S3_MAX == 1.0
    assert s3.S3_OBSERVED_MIN == 0.0
    assert s3.S3_OBSERVED_MAX == 0.441690
    assert s3.evaluate(_mutate(value=0.0))["status"] == s3.S3Status.EVALUATED_SHADOW_RUO
    assert s3.evaluate(_mutate(value=1.0))["status"] == s3.S3Status.EVALUATED_SHADOW_RUO


# ----------------------------------------------------------------- BAM scoring

def test_bam_scoring_is_declared_unsupported():
    bam = s3.evaluate(VALID)["bam_scoring"]
    assert bam["supported"] is False
    assert bam["gate"] == "S3_BAM_SCORING_NOT_IMPLEMENTED"
    assert "NotImplementedError" in bam["reason"]


def test_input_provenance_is_echoed_for_audit():
    prov = s3.evaluate(VALID)["provenance"]["input"]
    assert prov["sample_id"] == VALID["sample_id"]
    assert prov["source_artifact_sha256"] == GOOD_SHA
    assert prov["calculation_method"] == VALID["calculation_method"]
    assert prov["specimen_timing"] == "diagnosis"


# ------------------------------------------------- stratum asymmetry (measured)

BRITROC_CSV = pathlib.Path(
    "/workspace/Brenus/clinical_validation/trackA/britroc_master_published.csv"
)

requires_britroc = pytest.mark.skipif(
    not BRITROC_CSV.exists(),
    reason="BriTROC master CSV not on disk; patient-level data is not vendored here",
)


def _labelled_rows():
    """The exact labelled subset used by score_cn_resistance.py:142 (dropna both cols)."""
    with BRITROC_CSV.open() as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        if r.get("s3_diag", "") in ("", "NA") or r.get("resistant", "") in ("", "NA"):
            continue
        out.append((float(r["s3_diag"]), int(float(r["resistant"]))))
    return out


@requires_britroc
def test_frozen_mu_sits_on_the_sensitive_median_so_strata_are_asymmetric():
    """MODEL_CARD 2.5.1 is a measured fact, not an opinion: pin the cause.

    The +/-0.5 z cuts are unbalanced because the frozen centring constant is
    within 0.002 z of the platinum-SENSITIVE median. If someone silently
    re-centres mu on the same cohort, this test must fail loudly.
    """
    params = s3.load_artifact()["parameters"]
    mu, sd = float(params["mu"]), float(params["sd"])
    rows = _labelled_rows()
    assert len(rows) == 67 and sum(t for _, t in rows) == 9

    sens_median = statistics.median([v for v, t in rows if t == 0])
    res_median = statistics.median([v for v, t in rows if t == 1])
    assert sens_median == pytest.approx(0.1765128612447275, abs=1e-12)
    assert res_median == pytest.approx(0.0243531972097147, abs=1e-12)

    # mu is indistinguishable from the sensitive median on the z scale.
    assert abs((mu - sens_median) / sd) < 0.01
    # ...so the sensitive median itself cannot reach the sensitive-leaning cut.
    assert (sens_median - mu) / sd < 0.5
    # The resistant median is a full standard deviation below centre.
    assert (res_median - mu) / sd == pytest.approx(-1.103945334133536, abs=1e-9)


@requires_britroc
def test_stratum_composition_is_pinned_and_is_enrichment_not_a_call():
    """Pin the measured 28/16/23 split so a cut change cannot pass silently."""
    params = s3.load_artifact()["parameters"]
    mu, sd = float(params["mu"]), float(params["sd"])

    counts = {}
    for v, t in _labelled_rows():
        z = (v - mu) / sd
        if z >= 0.5:
            k = "S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING"
        elif z <= -0.5:
            k = "S3_LOW__PLATINUM_RESISTANT_LEANING"
        else:
            k = "S3_INTERMEDIATE"
        d = counts.setdefault(k, {"n": 0, "res": 0})
        d["n"] += 1
        d["res"] += t

    assert counts["S3_LOW__PLATINUM_RESISTANT_LEANING"] == {"n": 28, "res": 9}
    assert counts["S3_INTERMEDIATE"] == {"n": 16, "res": 0}
    assert counts["S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING"] == {"n": 23, "res": 0}

    low = counts["S3_LOW__PLATINUM_RESISTANT_LEANING"]
    # 100% recall of resistant cases...
    assert low["res"] == 9
    # ...but only 32.1% of that stratum is resistant: enrichment, not a call.
    assert low["res"] / low["n"] == pytest.approx(0.32142857142857145, abs=1e-12)
    # Sensitive-leaning stratum captures well under half of sensitive cases.
    assert counts["S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING"]["n"] / 58 < 0.5


@requires_britroc
def test_zero_resistant_strata_are_never_described_as_zero_risk():
    """The model card must not turn 0/16 and 0/23 into a safety claim."""
    card = (pathlib.Path(__file__).resolve().parents[1] / "MODEL_CARD.md").read_text()
    assert "2.5.1" in card
    assert "never be reported as \"no resistance risk\"" in card
    assert "deliberately not retuned" in card
    assert "S3_EXTERNAL_VALIDATION_PENDING" in card
