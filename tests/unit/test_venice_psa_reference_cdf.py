"""Integrity of the frozen VENICE PSA ``k_day`` reference distribution.

The relative prognostic index is only meaningful if the reference distribution a
prospective patient is ranked against is *exactly* the one the locked Cox
coefficient was fitted on. That makes the artifact, not the code, the primary
object under test here:

* byte-level identity (file SHA-256, sidecar, canonical single-line form);
* content identity (``content_sha256`` recomputed from the payload itself);
* population identity (``n_reference == 446``, ``n_events_reference == 296``);
* the midrank plotting-position convention ``F(k) = (L + E/2)/n``, which is what
  the fitted ``z_rank`` term actually means — the naive ``i/n`` ECDF is wrong
  here and would return 1.0 at the reference maximum;
* de-identification (no identifier keys, no dates, no source rows);
* every artifact fault fails closed with a typed reason instead of degrading to
  a default percentile.

**No skips.** Patient-level data must not enter this repository, so the two-run
byte-identity check against the real n=446 source is executed out-of-band and
recorded in the implementation receipt. What is provable *in-repo* is proven
here instead: the committed artifact's ``content_sha256`` recomputes from its own
payload, canonical re-serialization of the parsed artifact is byte-identical
across two runs, and the shared plotting-position builder is deterministic on a
committed input vector. The distinction is stated rather than implied.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re

import pytest

from api.services.tumor_marker_kinetics import reference_cdf as rc
from api.services.tumor_marker_kinetics.models import (
    IDENTIFIER_KEYS,
    PrognosticIneligibilityReason,
)

# ── Pinned expectations (recorded in the implementation receipt) ──────────────
EXPECTED_FILE_SHA256 = "2302bfaba3acdb48dbcc731406cded140ce68169fb922ae516215bc8e80e62da"
EXPECTED_CONTENT_SHA256 = (
    "a1acb23232c13a4089f6eb78a426292816864b2345e4651ccf01eaa7abd9d51f"
)
EXPECTED_BYTES = 25209
EXPECTED_TOP_LEVEL_KEYS = 54
N_REFERENCE = 446
N_EVENTS_REFERENCE = 296
EXPECTED_RATE_MIN = 8.691943994773028e-05
EXPECTED_RATE_MAX = 0.08947089486936483

#: ``YYYY-MM-DD`` / ``DD-MMM-YYYY`` / ``MM/DD/YYYY`` shaped strings. ``generated_utc``
#: is the artifact's own build timestamp and is the single authorized exception.
_DATE_PATTERNS = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{2}[-/][A-Za-z]{3}[-/]\d{2,4}\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
)


def _raw() -> bytes:
    with open(rc.artifact_path(), "rb") as handle:
        return handle.read()


def _payload() -> dict:
    return json.loads(_raw().decode("utf-8"))


def _resealed(**changes) -> dict:
    """Mutate the payload and refresh ``content_sha256`` so a later check fires."""
    payload = _payload()
    payload.update(changes)
    payload["content_sha256"] = rc.content_digest(payload)
    return payload


def _from_payload(payload, **kwargs):
    kwargs.setdefault("expected_content_sha256", None)
    kwargs.setdefault("expected_n_reference", None)
    return rc.ReferenceCDF.from_payload(payload, **kwargs)


def _walk(node, path=""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield f"{path}/{key}", key, value
            yield from _walk(value, f"{path}/{key}")
    elif isinstance(node, (list, tuple)):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


@pytest.fixture(scope="module")
def payload():
    return _payload()


@pytest.fixture(scope="module")
def cdf():
    return rc.load_reference_cdf()


# ── Artifact identity ────────────────────────────────────────────────────────
def test_artifact_lives_at_the_pinned_path_inside_the_package():
    path = rc.artifact_path()
    assert os.path.isfile(path), f"frozen reference artifact missing at {path}"
    assert os.path.basename(path) == rc.ARTIFACT_FILENAME
    assert os.path.basename(os.path.dirname(path)) == rc.DATA_DIRNAME


def test_artifact_file_sha256_matches_the_pin():
    assert rc.file_digest(_raw()) == EXPECTED_FILE_SHA256
    assert rc.VENICE_PSA_REFERENCE_CDF_FILE_SHA256 == EXPECTED_FILE_SHA256


def test_sha256_sidecar_agrees_with_the_artifact():
    sidecar = rc.artifact_path() + ".sha256"
    assert os.path.isfile(sidecar), "the .sha256 sidecar was not committed"
    with open(sidecar, "r", encoding="utf-8") as handle:
        recorded, name = handle.read().split()
    assert recorded == EXPECTED_FILE_SHA256
    assert name == rc.ARTIFACT_FILENAME


def test_content_sha256_recomputes_from_the_payload_itself(payload):
    assert rc.content_digest(payload) == EXPECTED_CONTENT_SHA256
    assert payload["content_sha256"] == EXPECTED_CONTENT_SHA256
    assert rc.VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256 == EXPECTED_CONTENT_SHA256


def test_content_digest_is_invariant_to_the_build_timestamp(payload):
    retimed = dict(payload)
    retimed["generated_utc"] = "1999-01-01T12:34:56Z"
    assert rc.content_digest(retimed) == EXPECTED_CONTENT_SHA256
    assert rc.UNHASHED_FIELDS == ("content_sha256", "generated_utc")


def test_content_digest_changes_when_a_single_knot_moves(payload):
    tampered = copy.deepcopy(payload)
    tampered["knots"][0] = tampered["knots"][0] * 1.000000001
    assert rc.content_digest(tampered) != EXPECTED_CONTENT_SHA256


def test_artifact_type_and_version_are_pinned(payload):
    assert payload["artifact_type"] == rc.ARTIFACT_TYPE == "FROZEN_EMPIRICAL_REFERENCE_CDF"
    assert payload["artifact_version"] == rc.ARTIFACT_VERSION == "v1"
    assert rc.SUPPORTED_ARTIFACT_VERSIONS == frozenset({"v1"})
    assert payload["artifact_filename"] == rc.ARTIFACT_FILENAME


def test_reference_population_is_the_locked_n446_venice_cohort(payload):
    assert payload["n_reference"] == N_REFERENCE == rc.EXPECTED_N_REFERENCE
    assert payload["n_events_reference"] == N_EVENTS_REFERENCE == rc.EXPECTED_N_EVENTS_REFERENCE
    assert payload["n_knots"] == N_REFERENCE
    assert payload["n_tied_reference_values"] == 0
    assert payload["trial"] == "VENICE"
    assert payload["marker_id"] == "PSA"
    assert payload["axis_id"] == "PROSTATE_PSA_KINETICS"
    assert payload["rate_unit"] == "day^-1"


def test_eligibility_cascade_is_recorded_and_lands_on_446(payload):
    cascade = payload["eligibility_cascade"]
    assert cascade["source_rows_total"] >= cascade["trial_rows"]
    assert cascade["trial_rows"] >= cascade["complete_model_covariates"]
    assert cascade["complete_model_covariates"] >= cascade["positive_finite_rate"]
    assert cascade["positive_finite_rate"] >= cascade["week15_landmark_survivors"]
    assert cascade["week15_landmark_survivors"] == N_REFERENCE


def test_percentile_bounds_are_the_midrank_extremes(payload):
    lower, upper = payload["percentile_bounds"]
    assert lower == 0.5 / N_REFERENCE
    assert upper == (N_REFERENCE - 0.5) / N_REFERENCE
    assert 0.0 < lower < upper < 1.0


def test_recorded_rate_range_matches_the_knot_grid(payload):
    assert payload["reference_rate_min"] == EXPECTED_RATE_MIN == payload["knots"][0]
    assert payload["reference_rate_max"] == EXPECTED_RATE_MAX == payload["knots"][-1]


def test_artifact_is_canonical_single_line_lf_terminated_bytes(payload):
    raw = _raw()
    assert len(raw) == EXPECTED_BYTES
    assert raw.count(b"\n") == 1 and raw.endswith(b"\n")
    assert b"\r" not in raw
    assert len(payload) == EXPECTED_TOP_LEVEL_KEYS
    assert raw == rc.canonical_json_bytes(payload)


def test_artifact_declares_relative_prognostic_capability_only(payload):
    assert payload["capability"] == "RELATIVE_PROGNOSTIC_INDEX_ONLY"
    assert payload["absolute_risk_calibrated"] is False
    assert payload["treatment_predictive"] is False
    assert payload["evidence_status"] == "EXTERNALLY_OS_ASSOCIATED"


def test_artifact_records_the_strict_week15_landmark_rule(payload):
    assert payload["landmark_weeks"] == 15.0
    assert payload["landmark_rule"] == "os_weeks > 15.0 (strict; week-15 landmark survivors)"
    assert payload["early_window_end_day"] == 105.0
    assert payload["early_window_start_day"] == 0.0


# ── De-identification ────────────────────────────────────────────────────────
def test_artifact_carries_no_identifier_keys(payload):
    offenders = [
        path
        for path, key, _ in _walk(payload)
        if str(key).strip().lower().replace("-", "_") in IDENTIFIER_KEYS
    ]
    assert offenders == []


def test_artifact_carries_no_identifier_like_string_values(payload):
    pattern = re.compile(
        r"\b(" + "|".join(sorted(re.escape(k) for k in IDENTIFIER_KEYS)) + r")\b"
    )
    offenders = [
        path
        for path, _, value in _walk(payload)
        if isinstance(value, str) and pattern.search(value.lower())
    ]
    assert offenders == []


def test_artifact_carries_no_date_shaped_values_except_the_build_timestamp(payload):
    offenders = []
    for path, _, value in _walk(payload):
        if path == "/generated_utc" or not isinstance(value, str):
            continue
        if any(p.search(value) for p in _DATE_PATTERNS):
            offenders.append(path)
    assert offenders == []


@pytest.mark.parametrize(
    "attestation", ["contains_patient_identifiers", "contains_source_rows", "contains_dates"]
)
def test_deidentification_attestations_are_all_false(payload, attestation):
    assert payload[attestation] is False


def test_the_knot_vector_is_the_only_patient_derived_array(payload):
    """Only two arrays carry per-patient numbers; the rest are prose."""
    numeric_arrays = {
        key
        for key, value in payload.items()
        if isinstance(value, list)
        and len(value) > 2
        and any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
    }
    assert numeric_arrays == {"knots", "knot_plotting_positions"}
    prose_arrays = {
        key
        for key, value in payload.items()
        if isinstance(value, list) and len(value) > 2 and key not in numeric_arrays
    }
    assert prose_arrays == {"limitations", "validated_population_criteria"}
    for key in prose_arrays:
        assert all(isinstance(v, str) for v in payload[key])


# ── The loaded object ────────────────────────────────────────────────────────
def test_loader_returns_the_verified_frozen_grid(cdf):
    assert cdf.n_reference == N_REFERENCE
    assert cdf.n_events_reference == N_EVENTS_REFERENCE
    assert len(cdf.knots) == len(cdf.plotting_positions) == N_REFERENCE
    assert cdf.content_sha256 == EXPECTED_CONTENT_SHA256
    assert cdf.artifact_version == "v1"
    assert cdf.rate_unit == "day^-1"
    assert "week-15" in cdf.validated_population_scope


def test_plotting_positions_are_exact_midranks_at_every_knot(cdf):
    deviations = [
        i for i in range(N_REFERENCE) if cdf.plotting_positions[i] != (i + 0.5) / N_REFERENCE
    ]
    assert deviations == []


def test_knots_and_positions_are_both_strictly_increasing(cdf):
    assert all(cdf.knots[i - 1] < cdf.knots[i] for i in range(1, N_REFERENCE))
    assert all(
        cdf.plotting_positions[i - 1] < cdf.plotting_positions[i] for i in range(1, N_REFERENCE)
    )


def test_evaluating_at_a_knot_returns_that_knot_frozen_position(cdf):
    mismatches = [
        i
        for i in range(N_REFERENCE)
        if cdf.evaluate(cdf.knots[i]) != rc.PercentileResult(cdf.plotting_positions[i], rc.AT_KNOT)
    ]
    assert mismatches == []


def test_reference_median_interpolates_to_one_half(cdf):
    result = cdf.evaluate(cdf.reference_median)
    # Even n with no ties: the midpoint of knots 223/224 lands on 0.5 up to one
    # ulp (0.4999999999999999), so this is asserted with tolerance by design.
    assert result.percentile == pytest.approx(0.5, abs=1e-15)
    assert result.mode == rc.INTERPOLATED
    assert cdf.reference_median == 0.5 * (cdf.knots[222] + cdf.knots[223])


@pytest.mark.parametrize("factor", [1e-6, 0.01, 0.5, 0.999999])
def test_rates_below_the_grid_clamp_to_the_lowest_position(cdf, factor):
    result = cdf.evaluate(cdf.knots[0] * factor)
    assert result.mode == rc.EXTRAPOLATED_BELOW
    assert result.percentile == cdf.percentile_bounds[0] == 0.5 / N_REFERENCE
    assert result.percentile > 0.0


@pytest.mark.parametrize("factor", [1.000001, 2.0, 100.0, 1e6])
def test_rates_above_the_grid_clamp_to_the_highest_position(cdf, factor):
    result = cdf.evaluate(cdf.knots[-1] * factor)
    assert result.mode == rc.EXTRAPOLATED_ABOVE
    assert result.percentile == cdf.percentile_bounds[1] == (N_REFERENCE - 0.5) / N_REFERENCE
    assert result.percentile < 1.0


def test_percentile_stays_strictly_inside_the_unit_interval_over_a_wide_sweep(cdf):
    lo, hi = cdf.percentile_bounds
    rates = [1e-9 * 10 ** (i / 40.0) for i in range(400)]
    values = [cdf.percentile(rate) for rate in rates]
    assert all(0.0 < v < 1.0 for v in values)
    assert all(lo <= v <= hi for v in values)
    assert all(values[i - 1] <= values[i] for i in range(1, len(values)))


def test_epsilon_is_strictly_below_half_over_n_so_it_can_never_bind(cdf):
    assert 0.0 < cdf.epsilon < 0.5 / cdf.n_reference
    assert cdf.epsilon == rc.DEFAULT_EPSILON == 1e-12
    assert cdf.percentile_bounds[0] >= cdf.epsilon


@pytest.mark.parametrize(
    "bad,reason",
    [
        (0.0, PrognosticIneligibilityReason.NONPOSITIVE_DECLINE_RATE),
        (-1e-6, PrognosticIneligibilityReason.NONPOSITIVE_DECLINE_RATE),
        (float("nan"), PrognosticIneligibilityReason.INVALID_MARKER_VALUE),
        (float("inf"), PrognosticIneligibilityReason.INVALID_MARKER_VALUE),
        (float("-inf"), PrognosticIneligibilityReason.INVALID_MARKER_VALUE),
        ("not-a-rate", PrognosticIneligibilityReason.INVALID_MARKER_VALUE),
        (None, PrognosticIneligibilityReason.INVALID_MARKER_VALUE),
    ],
)
def test_unusable_rates_fail_closed_with_a_typed_reason(cdf, bad, reason):
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        cdf.evaluate(bad)
    assert excinfo.value.reason is reason


def test_knot_at_percentile_returns_an_actual_knot(cdf):
    for target in (0.25, 0.5, 0.75):
        knot = cdf.knot_at_percentile(target)
        assert knot in cdf.knots
        assert abs(cdf.percentile(knot) - target) < 1.0 / N_REFERENCE


# ── Canonical serialization determinism (provable in-repo) ────────────────────
def test_canonical_reserialization_is_byte_identical_across_two_runs():
    first = rc.canonical_json_bytes(_payload())
    second = rc.canonical_json_bytes(_payload())
    assert first == second == _raw()
    assert hashlib.sha256(first).hexdigest() == EXPECTED_FILE_SHA256


def test_canonical_bytes_are_sorted_compact_and_lf_terminated():
    encoded = rc.canonical_json_bytes({"b": 1, "a": [2.5, 3], "c": "x"})
    assert encoded == b'{"a":[2.5,3],"b":1,"c":"x"}\n'


# ── Fault injection: every artifact defect fails closed ──────────────────────
def test_a_mutated_payload_fails_the_recomputed_checksum():
    tampered = _payload()
    tampered["knots"] = list(tampered["knots"])
    tampered["knots"][100] = tampered["knots"][100] * 1.01
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        rc.ReferenceCDF.from_payload(tampered)
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH


def test_a_resealed_payload_still_fails_the_pinned_content_checksum():
    resealed = _resealed(trial="NOT_VENICE")
    assert rc.content_digest(resealed) == resealed["content_sha256"]
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        rc.ReferenceCDF.from_payload(resealed)
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH


@pytest.mark.parametrize("version", ["v2", "v0", "", None, 1])
def test_an_unsupported_artifact_version_fails_closed(version):
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(artifact_version=version))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_VERSION_UNSUPPORTED


def test_an_unexpected_artifact_type_fails_closed():
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(artifact_type="CALIBRATED_RISK_MODEL"))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_VERSION_UNSUPPORTED


def test_a_missing_artifact_file_fails_closed(tmp_path):
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        rc.load_reference_cdf(str(tmp_path / "absent.json"), use_cache=False)
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_non_json_artifact_file_fails_closed(tmp_path):
    path = tmp_path / "broken.json"
    path.write_bytes(b"{not json")
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        rc.load_reference_cdf(str(path), use_cache=False, expected_file_sha256=None)
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_file_that_fails_the_byte_pin_fails_closed(tmp_path):
    path = tmp_path / "retimed.json"
    payload = _payload()
    payload["generated_utc"] = "1999-01-01T12:34:56Z"
    path.write_bytes(rc.canonical_json_bytes(payload))
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        rc.load_reference_cdf(str(path), use_cache=False)
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH


def test_a_different_reference_denominator_fails_closed():
    payload = _payload()
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        rc.ReferenceCDF.from_payload(
            payload, expected_content_sha256=None, expected_n_reference=445
        )
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH


@pytest.mark.parametrize("epsilon", [0.01, 0.5 / N_REFERENCE, 0.0, -1e-12])
def test_an_epsilon_that_could_bind_fails_closed(epsilon):
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(epsilon=epsilon))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_percentile_bounds_that_disagree_with_the_grid_fail_closed():
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(percentile_bounds=[0.0, 1.0]))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_non_monotone_knot_grid_fails_closed():
    payload = _payload()
    knots = list(payload["knots"])
    knots[10], knots[11] = knots[11], knots[10]
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(knots=knots))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_nonpositive_knot_fails_closed():
    payload = _payload()
    knots = list(payload["knots"])
    knots[0] = 0.0
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(knots=knots))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_plotting_position_at_the_unit_boundary_fails_closed():
    payload = _payload()
    positions = list(payload["knot_plotting_positions"])
    positions[-1] = 1.0
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(
            _resealed(
                knot_plotting_positions=positions,
                percentile_bounds=[positions[0], positions[-1]],
            )
        )
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_truncated_grid_fails_closed():
    payload = _payload()
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(
            _resealed(
                knots=payload["knots"][:1],
                knot_plotting_positions=payload["knot_plotting_positions"][:1],
            )
        )
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_a_mismatched_grid_length_fails_closed():
    payload = _payload()
    with pytest.raises(rc.ReferenceCDFError) as excinfo:
        _from_payload(_resealed(knot_plotting_positions=payload["knot_plotting_positions"][:-1]))
    assert excinfo.value.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING


def test_reference_cdf_error_carries_the_typed_reason_and_detail():
    error = rc.ReferenceCDFError(
        PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING, "detail text"
    )
    assert error.reason is PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING
    assert error.detail == "detail text"
    assert "REFERENCE_ARTIFACT_MISSING: detail text" == str(error)


# ── The shared plotting-position builder ─────────────────────────────────────
def test_build_plotting_positions_reproduces_the_midrank_convention():
    knots, positions = rc.build_plotting_positions([0.1, 0.2, 0.3, 0.4])
    assert knots == [0.1, 0.2, 0.3, 0.4]
    assert positions == [0.125, 0.375, 0.625, 0.875]
    assert positions == [(i + 0.5) / 4 for i in range(4)]


def test_build_plotting_positions_collapses_ties_onto_one_shared_midrank():
    knots, positions = rc.build_plotting_positions([0.1, 0.2, 0.2, 0.3])
    assert knots == [0.1, 0.2, 0.3]
    assert positions == [0.125, 0.5, 0.875]


def test_build_plotting_positions_is_deterministic_across_two_calls():
    vector = [0.001, 0.002, 0.002, 0.003, 0.005, 0.008, 0.013, 0.021]
    first = rc.build_plotting_positions(list(vector))
    second = rc.build_plotting_positions(list(vector))
    assert first == second
    assert json.dumps(first) == json.dumps(second)


def test_build_plotting_positions_reproduces_the_committed_grid_exactly(payload):
    knots, positions = rc.build_plotting_positions(list(payload["knots"]))
    assert knots == list(payload["knots"])
    assert positions == list(payload["knot_plotting_positions"])


def test_build_plotting_positions_never_returns_zero_or_one():
    _, positions = rc.build_plotting_positions([0.1, 0.2, 0.3])
    assert all(0.0 < p < 1.0 for p in positions)


@pytest.mark.parametrize("bad", [[], [0.1], [0.2, 0.1], [0.1, 0.3, 0.2]])
def test_build_plotting_positions_rejects_unusable_input(bad):
    with pytest.raises(ValueError):
        rc.build_plotting_positions(bad)


def test_the_naive_ecdf_convention_is_not_used(payload):
    """``i/n`` would emit 1.0 at the reference maximum and contradict the fit."""
    naive = [(i + 1) / N_REFERENCE for i in range(N_REFERENCE)]
    assert payload["knot_plotting_positions"] != naive
    assert payload["knot_plotting_positions"][-1] < 1.0
    assert "naive i/n ECDF is deliberately NOT used" in payload["cdf_convention"]
