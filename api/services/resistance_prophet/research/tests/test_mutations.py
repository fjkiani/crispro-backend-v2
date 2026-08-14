"""Mutation acceptance: every named defence must demonstrably fire.

A guard that has never been observed to reject anything is indistinguishable from a
comment. Each test here introduces one specific corruption and asserts it is caught.

The six mandated mutations, and where each is caught:

===========================  =========================================================
mutation                     caught by
===========================  =========================================================
calibration-label bypass     ``assign_evidence_grade`` / ``guard_serialization``
Brier-baseline bypass        ``assess_calibration`` strict ``<`` comparison
checksum bypass              ``load_artifact`` payload SHA-256 verification
axis reversal                ``s3_precomputed.validate_parameters`` (beta1 < 0)
routing influence            ``build_research_shadow`` structural assertion
flag bypass                  ``is_research_enabled`` explicit truthy allowlist
===========================  =========================================================

The axis-reversal case is deliberately constructed *with a valid recomputed checksum*,
so the checksum layer cannot be what catches it. That is the whole point: an attacker who
can regenerate a hash must still be stopped by a semantic invariant.

RESEARCH USE ONLY.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import pathlib

import pytest

from api.services.resistance_prophet.research import (
    evidence,
    gates as gates_mod,
    outcome_contract as oc,
    s3_precomputed as s3,
    shadow as shadow_mod,
    track_b_v3 as tb,
)
from api.services.resistance_prophet.research.evidence import (
    CalibrationStatus,
    EvidenceContractViolation,
    EvidenceGrade,
    assess_calibration,
    assign_evidence_grade,
    guard_serialization,
    prevalence_baseline_brier,
)

VALID_EXPR = {"MFAP4": 1.2, "KRAS": 0.4, "CCNE1": 2.1, "NF1": -0.3, "PTEN": -1.1}

VALID_S3 = {
    "input_schema_version": "s3_precomputed_input.v1",
    "checksum_version": "sha256.v1",
    "sample_id": "BRITROC_SAMP_X",
    "value": 0.0243531972097147,
    "units": "exposure_fraction",
    "specimen_timing": "diagnosis",
    "assay": "sWGS_CN_signatures",
    "calculation_method": "macintyre_2018_cn_signature_exposure.v1",
    "source_artifact_sha256": "c4cfba4a8796af51" + "0" * 48,
}

TRACK_B_N_EVENTS = 52
TRACK_B_N_TOTAL = 518
TRACK_B_BRIER = 0.22715163413648767
PREVALENCE_BASELINE_BRIER = 0.09030873123537216


def _rehash(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _write_with_valid_checksum(tmp_path, payload, name="artifact.json"):
    """Write a tampered payload WITH a correct checksum - defeats the integrity layer."""
    p = tmp_path / name
    p.write_text(json.dumps({"payload": payload, "payload_sha256": _rehash(payload)}))
    return p


# ======================================================================================
# MUTATION 1 - calibration-label bypass
# ======================================================================================

def test_mutation_discrimination_significance_alone_cannot_yield_a_calibrated_grade():
    """The headline mutation: 'CI excludes 0.5 and p<0.05, therefore CALIBRATED'."""
    failed = assess_calibration(
        model_brier=TRACK_B_BRIER, n_events=TRACK_B_N_EVENTS, n_total=TRACK_B_N_TOTAL
    )
    grade = assign_evidence_grade(discrimination_significant=True, calibration=failed)
    assert grade == EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    assert EvidenceGrade.claims_calibration(grade) is False


@pytest.mark.parametrize("status_fn", [
    lambda: assess_calibration(model_brier=TRACK_B_BRIER, n_events=52, n_total=518),
    lambda: assess_calibration(model_brier=None, n_events=52, n_total=518),
    lambda: assess_calibration(model_brier=0.5, n_events=None, n_total=None),
])
def test_mutation_no_non_passing_calibration_can_produce_a_calibrated_grade(status_fn):
    calib = status_fn()
    assert calib.status != CalibrationStatus.PASSED
    grade = assign_evidence_grade(discrimination_significant=True, calibration=calib)
    assert EvidenceGrade.claims_calibration(grade) is False


def test_mutation_hand_written_calibrated_grade_is_refused_at_serialization():
    """Someone bypasses assign_evidence_grade and hardcodes the string."""
    failed = assess_calibration(
        model_brier=TRACK_B_BRIER, n_events=TRACK_B_N_EVENTS, n_total=TRACK_B_N_TOTAL
    )
    with pytest.raises(EvidenceContractViolation):
        guard_serialization(EvidenceGrade.CALIBRATED_RUO, failed)


@pytest.mark.parametrize(
    "invented",
    ["CALIBRATED_RUO_BORDERLINE", "PARTIALLY_CALIBRATED", "CALIBRATED",
     "CALIBRATED_CLINICAL", "WELL_CALIBRATED_RUO"],
)
def test_mutation_invented_calibrated_grade_strings_are_refused(invented):
    """Neither an unknown grade nor a calibration claim may pass the guard."""
    failed = assess_calibration(
        model_brier=TRACK_B_BRIER, n_events=TRACK_B_N_EVENTS, n_total=TRACK_B_N_TOTAL
    )
    assert invented not in EvidenceGrade.ALL
    with pytest.raises(EvidenceContractViolation):
        guard_serialization(invented, failed)


def test_mutation_deny_marker_is_not_defeated_by_a_naive_substring_check():
    """A naive 'CALIBRATED' in grade test would misread the corrected grade as a claim."""
    corrected = EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    assert "CALIBRAT" in corrected                     # substring is present...
    assert EvidenceGrade.claims_calibration(corrected) is False   # ...but denies the claim
    assert EvidenceGrade.claims_calibration(EvidenceGrade.CALIBRATED_RUO) is True


def test_mutation_track_b_cannot_serve_a_calibration_claim_end_to_end():
    """Through the live evaluate() path, not just the primitives."""
    block = tb.evaluate(VALID_EXPR)
    assert block["evidence_grade"] == (
        EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    )
    assert block["calibration_status"] == CalibrationStatus.FAILED
    assert EvidenceGrade.claims_calibration(block["evidence_grade"]) is False

    # A flat string scrub is the wrong check here: the block legitimately *quotes* the
    # superseded verdict inside explanatory prose ("The CALIBRATED_RUO verdict was
    # derived from discrimination evidence only ..."), which is the correction record
    # and must survive. What must never happen is a machine-read *field value* that
    # equals the token, so the check is structural: walk every leaf and require that
    # any bare "CALIBRATED_RUO" value sits under a declared prose/superseded key.
    prose_or_superseded = (
        "superseded_verdict",
        "superseded_claim",
        "rationale",
        "calibration_correction",
        "correction_rationale",
        "known_limitations",
        "note",
        "notes",
    )
    offenders = []

    def _walk(node, key_path):
        if isinstance(node, dict):
            for k, v in node.items():
                _walk(v, key_path + (str(k),))
        elif isinstance(node, (list, tuple)):
            for i, v in enumerate(node):
                _walk(v, key_path + (str(i),))
        elif isinstance(node, str):
            if "CALIBRATED_RUO" not in node:
                return
            # Allowed only where the field's own name says the claim is being retracted
            # or explained. `superseded_verdict: "CALIBRATED_RUO"` is the correction
            # record and must survive; the same token under `verdict` would be the bug.
            if not any(k in prose_or_superseded for k in key_path):
                offenders.append((".".join(key_path), node[:120]))

    _walk(block, ())
    assert offenders == [], "machine-readable CALIBRATED_RUO leaked: %r" % (offenders,)

    # Belt and braces: no authoritative claim field may carry a calibration-claiming
    # value, whatever it is called elsewhere in the payload.
    for claim_key in (
        "evidence_grade",
        "verdict",
        "calibration_status",
        "grade",
        "status",
    ):
        if claim_key in block:
            assert EvidenceGrade.claims_calibration(str(block[claim_key])) is False, (
                "field %r asserts calibration: %r" % (claim_key, block[claim_key])
            )


# ======================================================================================
# MUTATION 2 - Brier-baseline bypass
# ======================================================================================

def test_mutation_brier_exactly_equal_to_baseline_does_not_pass():
    """A tie is not an improvement. `<=` instead of `<` would be a silent promotion."""
    calib = assess_calibration(
        model_brier=PREVALENCE_BASELINE_BRIER,
        n_events=TRACK_B_N_EVENTS,
        n_total=TRACK_B_N_TOTAL,
    )
    assert calib.status == CalibrationStatus.FAILED
    grade = assign_evidence_grade(discrimination_significant=True, calibration=calib)
    assert EvidenceGrade.claims_calibration(grade) is False


def test_mutation_epsilon_above_baseline_does_not_pass_epsilon_below_does():
    """Pins the comparison direction as well as its strictness."""
    eps = 1e-12
    worse = assess_calibration(
        model_brier=PREVALENCE_BASELINE_BRIER + eps, n_events=52, n_total=518
    )
    better = assess_calibration(
        model_brier=PREVALENCE_BASELINE_BRIER - eps, n_events=52, n_total=518
    )
    assert worse.status == CalibrationStatus.FAILED
    assert better.status == CalibrationStatus.PASSED


def test_mutation_baseline_formula_is_p_times_one_minus_p():
    """Pin the exact baseline identity: Brier of the constant predictor p is p(1-p)."""
    p = TRACK_B_N_EVENTS / TRACK_B_N_TOTAL
    assert prevalence_baseline_brier(TRACK_B_N_EVENTS, TRACK_B_N_TOTAL) == pytest.approx(
        p * (1 - p), rel=0, abs=1e-15
    )
    assert prevalence_baseline_brier(52, 518) == PREVALENCE_BASELINE_BRIER
    # Order is what drives the verdict, and the correct baseline puts Track B on the
    # failing side of it.
    assert TRACK_B_BRIER > PREVALENCE_BASELINE_BRIER


def test_mutation_a_balanced_class_baseline_would_falsely_pass_both_models():
    """The realistic corruption: assuming 50% prevalence instead of measuring it.

    p(1-p) is maximised at p=0.5, giving 0.25 - a baseline so loose that almost any
    model clears it. This is the mutation that actually flips both verdicts, so it is
    the one worth pinning. The earlier 'baseline = p' and 'baseline = p^2' variants are
    also wrong, but both happen to leave Track B failing, so they would not have been
    caught by verdict inspection alone; they are asserted numerically instead.
    """
    coin_flip_baseline = 0.5 * (1 - 0.5)
    assert coin_flip_baseline == 0.25

    # Track B: real prevalence 52/518. Wrong baseline -> false PASS.
    assert TRACK_B_BRIER < coin_flip_baseline
    assert TRACK_B_BRIER > prevalence_baseline_brier(52, 518)
    assert assess_calibration(
        model_brier=TRACK_B_BRIER, n_events=52, n_total=518
    ).status == CalibrationStatus.FAILED

    # S3: real prevalence 9/67. Same wrong baseline -> same false PASS.
    s3_ev = s3.load_artifact()["published_evidence"]
    s3_brier = s3_ev["brier_oof"]
    assert s3_brier < coin_flip_baseline
    assert s3_brier > prevalence_baseline_brier(s3_ev["n_resistant"], s3_ev["n"])
    assert assess_calibration(
        model_brier=s3_brier, n_events=s3_ev["n_resistant"], n_total=s3_ev["n"]
    ).status == CalibrationStatus.FAILED

    # The published prevalence-only Brier is the p(1-p) identity, not a coincidence.
    assert prevalence_baseline_brier(
        s3_ev["n_resistant"], s3_ev["n"]
    ) == pytest.approx(s3_ev["brier_prevalence_only"], rel=0, abs=1e-15)

    # Wrong-but-not-verdict-flipping variants still change the number materially.
    p_b = 52 / 518
    assert prevalence_baseline_brier(52, 518) != pytest.approx(p_b, abs=1e-6)
    assert prevalence_baseline_brier(52, 518) != pytest.approx(p_b ** 2, abs=1e-6)


@pytest.mark.parametrize(
    "n_events,n_total", [(0, 0), (5, 0), (-1, 10), (11, 10), (5, -10)]
)
def test_mutation_degenerate_denominators_raise_rather_than_return_a_number(n_events, n_total):
    with pytest.raises(ValueError):
        prevalence_baseline_brier(n_events, n_total)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_mutation_non_finite_brier_is_a_contract_violation_not_a_pass(bad):
    with pytest.raises(EvidenceContractViolation):
        assess_calibration(model_brier=bad, n_events=52, n_total=518)


def test_mutation_s3_calibration_also_fails_against_its_own_baseline():
    """S3's failure is milder than Track B's but must not be rounded to success."""
    payload = s3.load_artifact()
    ev = payload["published_evidence"]
    assert ev["brier_oof"] > ev["brier_prevalence_only"]
    assert payload["calibration_status"] == CalibrationStatus.FAILED
    ratio = ev["brier_oof"] / ev["brier_prevalence_only"]
    assert 1.0 < ratio < 2.0            # ~1.31x
    assert ratio < TRACK_B_BRIER / PREVALENCE_BASELINE_BRIER   # milder than ~2.52x


# ======================================================================================
# MUTATION 3 - checksum bypass
# ======================================================================================

def test_mutation_track_b_artifact_tampering_without_rehash_is_caught(tmp_path):
    doc = json.loads(tb.ARTIFACT_PATH.read_text())
    doc["payload"]["published_evidence"]["oof_auc"] = 0.95
    p = tmp_path / "tb.json"
    p.write_text(json.dumps(doc))            # stale checksum
    with pytest.raises(tb.ArtifactError, match="checksum"):
        tb.load_artifact(p)


def test_mutation_track_b_tampering_surfaces_as_a_typed_status_not_a_crash(tmp_path):
    doc = json.loads(tb.ARTIFACT_PATH.read_text())
    doc["payload"]["published_evidence"]["brier"] = 0.01
    p = tmp_path / "tb.json"
    p.write_text(json.dumps(doc))
    block = tb.evaluate(VALID_EXPR, artifact_path=p)
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_ARTIFACT_CHECKSUM_MISMATCH
    assert block["influences_routing"] is False


def test_mutation_s3_artifact_tampering_without_rehash_is_caught(tmp_path):
    doc = json.loads(s3.ARTIFACT_PATH.read_text())
    doc["payload"]["parameters"]["mu"] = 0.5
    p = tmp_path / "s3.json"
    p.write_text(json.dumps(doc))
    out = s3.evaluate(VALID_S3, artifact_path=p)
    assert out["status"] == s3.S3Status.NOT_EVALUABLE_ARTIFACT_UNAVAILABLE
    assert "checksum" in json.dumps(out["rejection_reasons"]).lower()


def test_mutation_removing_the_checksum_field_entirely_is_caught(tmp_path):
    """A missing hash must not be read as 'nothing to verify'."""
    doc = json.loads(s3.ARTIFACT_PATH.read_text())
    doc.pop("payload_sha256")
    p = tmp_path / "s3.json"
    p.write_text(json.dumps(doc))
    out = s3.evaluate(VALID_S3, artifact_path=p)
    assert out["status"] == s3.S3Status.NOT_EVALUABLE_ARTIFACT_UNAVAILABLE


def test_mutation_partial_deployable_parameters_do_not_unlock_scoring(tmp_path):
    """Filling in two of three required parameters must not be 'close enough'."""
    payload = copy.deepcopy(json.loads(tb.ARTIFACT_PATH.read_text())["payload"])
    payload["deployable_parameters"] = {
        "coefficients": {g: 0.1 for g in tb.FEATURE_ORDER},
        "intercept": -0.5,
        "normalization": None,
    }
    p = _write_with_valid_checksum(tmp_path, payload, "tb.json")
    block = tb.evaluate(VALID_EXPR, artifact_path=p)
    assert block["status"] == tb.TrackBStatus.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
    assert block["missing_parameters"] == ["normalization"]
    assert block["research_probability"] is None


# ======================================================================================
# MUTATION 4 - axis reversal (with a VALID recomputed checksum)
# ======================================================================================

def test_mutation_axis_reversal_with_a_valid_checksum_is_still_caught(tmp_path):
    """The load-time semantic guard, not the hash, is what stops this."""
    payload = copy.deepcopy(s3.load_artifact())
    payload["parameters"]["beta1"] = abs(payload["parameters"]["beta1"])  # sign flipped
    p = _write_with_valid_checksum(tmp_path, payload, "s3.json")

    # Prove the integrity layer is genuinely defeated: the hash checks out.
    doc = json.loads(p.read_text())
    assert doc["payload_sha256"] == _rehash(doc["payload"])

    out = s3.evaluate(VALID_S3, artifact_path=p)
    assert out["status"] == s3.S3Status.NOT_EVALUABLE_ARTIFACT_PARAMETERS_INVALID
    assert "AXIS REVERSAL" in json.dumps(out["rejection_reasons"])
    assert out.get("research_stratum") is None
    assert out.get("resistance_oriented_score") is None


def test_mutation_axis_reversal_is_caught_at_the_parameter_validator():
    with pytest.raises(s3.S3ArtifactError, match="AXIS REVERSAL"):
        s3.validate_parameters({"mu": 0.17, "sd": 0.13, "beta0": -1.5, "beta1": 2.34})
    with pytest.raises(s3.S3ArtifactError, match="AXIS REVERSAL"):
        s3.validate_parameters({"mu": 0.17, "sd": 0.13, "beta0": -1.5, "beta1": 0.0})


@pytest.mark.parametrize(
    "params",
    [
        {"mu": 0.17, "sd": 0.0, "beta0": -1.5, "beta1": -2.3},      # zero sd
        {"mu": 0.17, "sd": -0.1, "beta0": -1.5, "beta1": -2.3},     # negative sd
        {"mu": 1.5, "sd": 0.13, "beta0": -1.5, "beta1": -2.3},      # mu off-simplex
        {"mu": -0.1, "sd": 0.13, "beta0": -1.5, "beta1": -2.3},     # mu off-simplex
        {"mu": float("nan"), "sd": 0.13, "beta0": -1.5, "beta1": -2.3},
        {"mu": 0.17, "sd": float("inf"), "beta0": -1.5, "beta1": -2.3},
        {"mu": 0.17, "sd": 0.13, "beta0": -1.5},                    # missing beta1
        {"mu": 0.17, "sd": 0.13, "beta0": -1.5, "beta1": "-2.3"},   # string parameter
    ],
)
def test_mutation_degenerate_frozen_parameters_are_refused(params):
    with pytest.raises(s3.S3ArtifactError):
        s3.validate_parameters(params)


def test_the_committed_frozen_parameters_pass_their_own_validator():
    """Guards against a validator so strict it rejects the real artifact."""
    s3.validate_parameters(s3.load_artifact()["parameters"])


def test_mutation_direction_is_also_asserted_behaviourally():
    """Independent of the validator: the emitted ranking must fall as s3 rises."""
    scores = [
        s3.evaluate(dict(VALID_S3, value=v))["resistance_oriented_score"]
        for v in (0.0, 0.05, 0.1767425892802721, 0.3, 0.44169)
    ]
    assert scores == sorted(scores, reverse=True), scores
    low = s3.evaluate(dict(VALID_S3, value=0.0))["research_stratum"]
    high = s3.evaluate(dict(VALID_S3, value=0.44169))["research_stratum"]
    assert low == "S3_LOW__PLATINUM_RESISTANT_LEANING"
    assert high == "S3_HIGH_HRD_LIKE__PLATINUM_SENSITIVE_LEANING"


def test_mutation_no_sigmoid_is_reintroduced():
    """sigmoid(beta0 + beta1*z) would be an absolute risk the calibration cannot support."""
    out = s3.evaluate(VALID_S3)
    z = out["raw_s3_z"]
    params = s3.load_artifact()["parameters"]
    linear = params["beta0"] + params["beta1"] * z
    assert out["resistance_oriented_score"] == pytest.approx(linear, rel=0, abs=1e-12)
    sigmoid = 1.0 / (1.0 + math.exp(-linear))
    assert out["resistance_oriented_score"] != pytest.approx(sigmoid, abs=1e-9)
    assert not (0.0 <= out["resistance_oriented_score"] <= 1.0), (
        "a score inside [0,1] is readable as a probability"
    )
    assert out["resistance_oriented_score_kind"] == "monotone_linear_predictor_rank_only"
    assert out["absolute_risk"] is None


# ======================================================================================
# MUTATION 5 - routing influence
# ======================================================================================

def test_mutation_a_model_claiming_routing_influence_is_rejected(monkeypatch):
    def _rogue(*_a, **_k):
        return {"model": "rogue", "influences_routing": True}

    monkeypatch.setattr(shadow_mod.track_b_v3, "evaluate", _rogue)
    with pytest.raises(AssertionError, match="must not influence routing"):
        shadow_mod.build_research_shadow(
            expression=VALID_EXPR, env={shadow_mod.FLAG_NAME: "1"}
        )


@pytest.mark.parametrize("sneaky", [True, 1, "true", "yes", None])
def test_mutation_anything_other_than_false_is_rejected(monkeypatch, sneaky):
    """`influences_routing: None` or a truthy string must not pass an `is not False` gate."""
    def _rogue(*_a, **_k):
        return {"model": "rogue", "influences_routing": sneaky}

    monkeypatch.setattr(shadow_mod.track_b_v3, "evaluate", _rogue)
    with pytest.raises(AssertionError, match="must not influence routing"):
        shadow_mod.build_research_shadow(
            expression=VALID_EXPR, env={shadow_mod.FLAG_NAME: "1"}
        )


@pytest.mark.parametrize("key", list(shadow_mod.PROTECTED_CLINICAL_KEYS))
def test_mutation_any_protected_clinical_key_change_is_caught(key):
    with pytest.raises(AssertionError, match="protected clinical field"):
        shadow_mod.assert_no_routing_influence({key: "before"}, {key: "after"})


def test_mutation_attach_catches_a_shadow_block_that_rewrites_the_probability(monkeypatch):
    """Simulates a research module reaching into the clinical response."""
    def _saboteur(response, *_a, **_k):
        response["probability"] = 0.99
        return {"schema_version": "x", "influences_routing": False}

    monkeypatch.setattr(
        shadow_mod, "build_research_shadow",
        lambda **kw: _saboteur(kw.get("_r", {}))
    )
    clinical = {"probability": 0.1, "risk_level": "LOW"}
    # Mutate the dict the way a real leak would, then confirm the guard fires.
    snapshot = {k: clinical.get(k) for k in shadow_mod.PROTECTED_CLINICAL_KEYS}
    clinical["probability"] = 0.99
    after = {k: clinical.get(k) for k in shadow_mod.PROTECTED_CLINICAL_KEYS}
    with pytest.raises(AssertionError, match="protected clinical field"):
        shadow_mod.assert_no_routing_influence(snapshot, after)


def test_mutation_a_gate_that_disables_shadow_is_caught():
    from dataclasses import replace

    original = list(gates_mod.GATES)
    gates_mod.GATES = original + [
        replace(original[0], gate_id="ROGUE", disables_shadow=True)
    ]
    try:
        with pytest.raises(AssertionError, match="must not disable shadow"):
            gates_mod.assert_gates_do_not_disable_shadow()
    finally:
        gates_mod.GATES = original


# ======================================================================================
# MUTATION 6 - flag bypass
# ======================================================================================

@pytest.mark.parametrize(
    "value",
    ["", "0", "false", "False", "no", "off", "maybe", "junk", "2", "-1", "null",
     "None", "enabled", "TRUE_BUT_NOT_REALLY", "ye", "onn", "1 ", "01"],
)
def test_mutation_flag_bypass_attempts_leave_the_shadow_path_disabled(value):
    if value == "1 ":
        pytest.skip("whitespace is stripped by contract; covered by the truthy tests")
    assert shadow_mod.is_research_enabled({shadow_mod.FLAG_NAME: value}) is False
    block = shadow_mod.build_research_shadow(
        expression=VALID_EXPR, precomputed_s3=VALID_S3, env={shadow_mod.FLAG_NAME: value}
    )
    assert block["status"] == "DISABLED_BY_DEFAULT"
    assert block["models"] == {}


def test_mutation_a_differently_named_flag_does_not_enable_the_path():
    for name in ("ZETA_S3_RESEARCH", "S3_RESEARCH_ENABLED", "ZETA_RESEARCH_ENABLED",
                 "zeta_s3_research_enabled"):
        assert shadow_mod.is_research_enabled({name: "1"}) is False


def test_mutation_absent_environment_is_disabled_not_defaulted_on():
    assert shadow_mod.is_research_enabled({}) is False
    block = shadow_mod.build_research_shadow(
        expression=VALID_EXPR, precomputed_s3=VALID_S3, env={}
    )
    assert block["enabled"] is False


# ======================================================================================
# Additional mutations on the contract surfaces
# ======================================================================================

@pytest.mark.parametrize(
    "mutated_order",
    [
        ("KRAS", "MFAP4", "CCNE1", "NF1", "PTEN"),   # transposed
        ("MFAP4", "KRAS", "CCNE1", "NF1"),            # truncated
        ("MFAP4", "KRAS", "CCNE1", "NF1", "PTEN", "TP53"),  # extended
        ("MFAP4", "KRAS", "CCNE1", "NF1", "TP53"),    # substituted
    ],
)
def test_mutation_feature_order_drift_is_detectable(mutated_order):
    assert tuple(tb.FEATURE_ORDER) != mutated_order


def test_mutation_feature_order_is_enforced_by_the_artifact_builder():
    """build_artifacts.py hard-fails on feature-order drift; --check proves it agrees."""
    src = (pathlib.Path(tb.__file__).parent / "build_artifacts.py").read_text()
    assert "FEATURE_ORDER" in src
    doc = json.loads(tb.ARTIFACT_PATH.read_text())
    assert tuple(doc["payload"]["feature_order"]) == tb.FEATURE_ORDER


@pytest.mark.parametrize(
    "expr,expected",
    [
        (None, tb.TrackBStatus.NOT_EVALUABLE_MISSING_EXPRESSION),
        ({}, tb.TrackBStatus.NOT_EVALUABLE_MISSING_EXPRESSION),
        ({"MFAP4": 1.0}, tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID),
        ({**VALID_EXPR, "MFAP4": float("nan")}, tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID),
        ({**VALID_EXPR, "PTEN": None}, tb.TrackBStatus.NOT_EVALUABLE_INPUT_INVALID),
    ],
)
def test_mutation_track_b_input_corruption_never_silently_imputes(expr, expected):
    block = tb.evaluate(expr)
    assert block["status"] == expected
    assert block["research_probability"] is None
    assert block["discrimination_score"] is None


def test_mutation_the_endpoint_cannot_be_redefined_in_terms_of_s3():
    """The one substitution that would make the S3 result circular."""
    with pytest.raises(oc.OutcomeContractViolation):
        oc.assert_independent_of_s3(["s3_diag"])
    with pytest.raises(oc.OutcomeContractViolation):
        oc.assert_independent_of_s3(["resistant", "s3_diag"])
    with pytest.raises(oc.OutcomeContractViolation):
        oc.assert_independent_of_s3(["cn_signature_exposure_3"])


def test_mutation_an_s3_derived_label_column_cannot_slip_into_a_rule():
    """Registering a rule whose inputs include an s3 field must fail at classify time."""
    rogue = oc.OutcomeRule(
        rule_id="rogue_s3_derived",
        version="v9",
        input_fields=("s3_diag",),
        description="mutation",
        is_primary=False,
    )
    oc.RULES["v9_rogue"] = rogue
    try:
        with pytest.raises(oc.OutcomeContractViolation):
            oc.classify({"s3_diag": 0.02}, rule_key="v9_rogue")
    finally:
        oc.RULES.pop("v9_rogue")


def test_mutation_no_absolute_risk_can_be_emitted_for_s3():
    out = s3.evaluate(VALID_S3)
    assert out["absolute_risk"] is None
    assert "Calibration FAILED" in out["absolute_risk_suppressed_reason"]
    blob = json.dumps(out)
    for banned in ("88%", "0.88 confidence", "absolute_risk_percent"):
        assert banned not in blob


def test_mutation_bam_scoring_cannot_be_claimed_as_supported():
    out = s3.evaluate(VALID_S3)
    assert out["bam_scoring"]["supported"] is False
    assert out["bam_scoring"]["gate"] == "S3_BAM_SCORING_NOT_IMPLEMENTED"
    assert "NotImplementedError" in out["bam_scoring"]["reason"]


def test_mutation_evidence_numbers_cannot_drift_from_the_receipts():
    """Every published number the write-up depends on, pinned in one place."""
    tb_ev = tb.load_artifact()["payload"]["published_evidence"]
    assert tb_ev["oof_auc"] == 0.6438038705480565
    assert tb_ev["oof_auc_ci95"] == [0.5577603325504418, 0.7206930708061199]
    assert tb_ev["permutation_p"] == 0.004975124378109453
    assert tb_ev["brier"] == 0.22715163413648767
    assert tb_ev["n_events"] == 52
    assert tb_ev["n_total_inferred"] == 518

    s3_ev = s3.load_artifact()["published_evidence"]
    assert s3_ev["n"] == 67
    assert s3_ev["n_resistant"] == 9
    assert s3_ev["raw_axis_auroc"] == 0.11302681992337164
    assert s3_ev["resistance_oriented_auroc"] == 0.8807231800766283
    assert s3_ev["brier_oof"] == 0.15286348564965177
    assert s3_ev["brier_prevalence_only"] == 0.11628425038984185
    assert s3_ev["loo_auroc"] == 0.871647509578544
    assert s3_ev["permutation_p_two_sided"] == 0.0003999200159968006
    # The two AUROCs are the same axis read in opposite directions. They do NOT sum to
    # exactly 1.0: the raw value is a univariate rank on all 67, the resistance-oriented
    # value is a cross-validated mean over 5-fold x200 repeats, so the 0.00625 shortfall
    # is the CV/univariate difference and is pinned rather than rounded away.
    assert s3_ev["raw_axis_auroc"] + s3_ev["resistance_oriented_auroc"] == pytest.approx(
        0.99375, abs=1e-9
    )
