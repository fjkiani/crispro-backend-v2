"""Evidence-contract regression tests.

These encode the two mandated invariants:

  T1. Discrimination significance ALONE can never produce a CALIBRATED_* verdict.
  T2. A model whose Brier is worse than its prevalence baseline cannot be
      serialized as calibrated.

Both are the specific failure that produced the withdrawn Track B `CALIBRATED_RUO`
label, so they are tested directly rather than implied by higher-level tests.
"""

import math

import pytest

from api.services.resistance_prophet.research.evidence import (
    CalibrationStatus,
    EvidenceContractViolation,
    EvidenceGrade,
    assess_calibration,
    assign_evidence_grade,
    guard_serialization,
    prevalence_baseline_brier,
)

# Measured Track B v3 values (model_53_v3.json, sha256 ae91166438800ce...).
TRACK_B_BRIER = 0.22715163413648767
TRACK_B_N_EVENTS = 52
TRACK_B_N_TOTAL = 518  # inferred from the v2 comparator; see MODEL_CARD.md 1.5
TRACK_B_PERM_P = 0.004975124378109453


# --------------------------------------------------------------------------- T1

def test_discrimination_significance_alone_cannot_yield_calibrated_grade():
    """MANDATED: significant discrimination + failed calibration != calibrated."""
    calib = assess_calibration(TRACK_B_BRIER, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    assert calib.status == CalibrationStatus.FAILED

    grade = assign_evidence_grade(discrimination_significant=True, calibration=calib)
    assert grade == EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    assert EvidenceGrade.claims_calibration(grade) is False


def test_discrimination_significant_but_calibration_never_tested_is_not_calibrated():
    """Untested calibration must degrade to NOT_ASSESSED, never to a pass."""
    calib = assess_calibration(None, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    assert calib.status == CalibrationStatus.NOT_ASSESSED
    grade = assign_evidence_grade(discrimination_significant=True, calibration=calib)
    assert grade == EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_NOT_ASSESSED
    assert EvidenceGrade.claims_calibration(grade) is False


@pytest.mark.parametrize(
    "brier,n_events,n_total",
    [
        (None, None, None),
        (TRACK_B_BRIER, None, TRACK_B_N_TOTAL),
        (TRACK_B_BRIER, TRACK_B_N_EVENTS, None),
        (None, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL),
    ],
)
def test_no_missing_input_combination_can_produce_a_calibration_pass(brier, n_events, n_total):
    calib = assess_calibration(brier, n_events, n_total)
    assert calib.status != CalibrationStatus.PASSED
    grade = assign_evidence_grade(discrimination_significant=True, calibration=calib)
    assert EvidenceGrade.claims_calibration(grade) is False


def test_significant_discrimination_does_not_short_circuit_the_grade_function():
    """Even a p-value of 0 cannot buy a calibration claim."""
    calib = assess_calibration(0.5, 1, 2)  # baseline 0.25, model 0.5 -> FAILED
    assert calib.status == CalibrationStatus.FAILED
    assert assign_evidence_grade(discrimination_significant=True, calibration=calib) == (
        EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    )


# --------------------------------------------------------------------------- T2

def test_brier_worse_than_prevalence_baseline_cannot_serialize_as_calibrated():
    """MANDATED: the serialization guard refuses the unsupported claim."""
    calib = assess_calibration(TRACK_B_BRIER, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    with pytest.raises(EvidenceContractViolation) as exc:
        guard_serialization(EvidenceGrade.CALIBRATED_RUO, calib)
    msg = str(exc.value)
    assert "claims calibration" in msg
    assert "FAILED" in msg


def test_guard_allows_the_corrected_grade():
    calib = assess_calibration(TRACK_B_BRIER, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    out = guard_serialization(
        EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED, calib
    )
    assert out == EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED


def test_guard_rejects_unknown_grade_strings():
    calib = assess_calibration(TRACK_B_BRIER, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    with pytest.raises(EvidenceContractViolation):
        guard_serialization("CALIBRATED_AND_CLINICALLY_READY", calib)


def test_calibration_pass_requires_strictly_better_than_baseline():
    """Ties lose. Equalling the trivial baseline is not calibration."""
    baseline = prevalence_baseline_brier(TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    assert assess_calibration(baseline, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL).status == (
        CalibrationStatus.FAILED
    )
    better = assess_calibration(baseline - 1e-9, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    assert better.status == CalibrationStatus.PASSED
    assert guard_serialization(EvidenceGrade.CALIBRATED_RUO, better) == EvidenceGrade.CALIBRATED_RUO


# ------------------------------------------------------- arithmetic + semantics

def test_prevalence_baseline_brier_is_p_times_one_minus_p():
    b = prevalence_baseline_brier(TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    p = TRACK_B_N_EVENTS / TRACK_B_N_TOTAL
    assert math.isclose(b, p * (1 - p), rel_tol=0, abs_tol=1e-15)
    assert math.isclose(b, 0.09030873123537216, rel_tol=0, abs_tol=1e-15)


def test_track_b_brier_ratio_matches_the_documented_2_52x():
    calib = assess_calibration(TRACK_B_BRIER, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    assert math.isclose(calib.ratio_model_over_baseline, 2.515278766838846, rel_tol=1e-15)


def test_claims_calibration_is_not_a_naive_substring_test():
    """CALIBRATION_FAILED contains 'CALIBRAT' but denies the claim."""
    assert EvidenceGrade.claims_calibration("DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED") is False
    assert EvidenceGrade.claims_calibration("DISCRIMINATION_VALIDATED_RUO__CALIBRATION_NOT_ASSESSED") is False
    assert EvidenceGrade.claims_calibration("CALIBRATED_RUO") is True
    assert EvidenceGrade.claims_calibration("") is False
    assert EvidenceGrade.claims_calibration(None) is False


def test_prevalence_baseline_rejects_impossible_denominators():
    with pytest.raises(ValueError):
        prevalence_baseline_brier(1, 0)
    with pytest.raises(ValueError):
        prevalence_baseline_brier(10, 5)
    with pytest.raises(ValueError):
        prevalence_baseline_brier(-1, 5)


def test_non_finite_brier_is_a_contract_violation_not_a_pass():
    with pytest.raises(EvidenceContractViolation):
        assess_calibration(float("nan"), TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    with pytest.raises(EvidenceContractViolation):
        assess_calibration(float("inf"), TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)


def test_incomplete_artifact_grade_takes_precedence():
    calib = assess_calibration(TRACK_B_BRIER, TRACK_B_N_EVENTS, TRACK_B_N_TOTAL)
    assert assign_evidence_grade(
        discrimination_significant=True, calibration=calib, artifact_complete=False
    ) == EvidenceGrade.NOT_EVALUABLE_ARTIFACT_INCOMPLETE


def test_track_b_discrimination_really_is_significant():
    """The correction withdraws the calibration claim only - not discrimination."""
    assert TRACK_B_PERM_P < 0.05
