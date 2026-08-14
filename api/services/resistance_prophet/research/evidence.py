"""Evidence grading with an enforced calibration/discrimination separation.

Motivation
----------
The Track B v3 ovarian resistance classifier was labelled ``CALIBRATED_RUO`` on the
strength of two *discrimination* tests only:

    * bootstrap 95% CI of OOF AUROC excludes 0.5
    * permutation p = 0.004975

Neither is a calibration test. Its reported Brier score (0.22715) is 2.5153x WORSE
than the Brier of the trivial constant predictor p = prevalence (52/518 = 0.1004 ->
0.090309). A model that loses to the prevalence baseline on Brier cannot be described
as calibrated.

This module makes that category error unrepresentable: a ``CALIBRATED_*`` grade can
only be produced by an explicit calibration PASS, and the serialization guard refuses
to emit a calibrated grade for a model whose Brier is not better than its own
prevalence baseline.

RESEARCH USE ONLY. Nothing here is a clinical scorer.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Optional
import math

SCHEMA_VERSION = "resistance_prophet.research.evidence.v1"


class CalibrationStatus:
    """Outcome of an absolute-risk (calibration) assessment."""

    PASSED = "PASSED"
    FAILED = "FAILED"
    NOT_ASSESSED = "NOT_ASSESSED"


class EvidenceGrade:
    """Permitted evidence grades.

    The only grades containing the token ``CALIBRATED`` (and not ``CALIBRATION_FAILED``)
    require a calibration PASS. See :func:`assign_evidence_grade`.
    """

    # Discrimination established, absolute risk demonstrably not trustworthy.
    DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED = (
        "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED"
    )
    # Discrimination established, calibration never tested.
    DISCRIMINATION_VALIDATED_RUO__CALIBRATION_NOT_ASSESSED = (
        "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_NOT_ASSESSED"
    )
    # Discrimination not established.
    DISCRIMINATION_NOT_ESTABLISHED = "DISCRIMINATION_NOT_ESTABLISHED"
    # Both established. Reachable ONLY with an explicit calibration PASS.
    CALIBRATED_RUO = "CALIBRATED_RUO"
    # Artifact cannot be scored at all.
    NOT_EVALUABLE_ARTIFACT_INCOMPLETE = "NOT_EVALUABLE_ARTIFACT_INCOMPLETE"

    ALL = (
        DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED,
        DISCRIMINATION_VALIDATED_RUO__CALIBRATION_NOT_ASSESSED,
        DISCRIMINATION_NOT_ESTABLISHED,
        CALIBRATED_RUO,
        NOT_EVALUABLE_ARTIFACT_INCOMPLETE,
    )

    @staticmethod
    def claims_calibration(grade: str) -> bool:
        """True iff ``grade`` asserts that absolute risk is trustworthy.

        ``DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED`` contains the substring
        ``CALIBRAT`` but explicitly *denies* calibration, so a naive substring test
        would be wrong. Deny-markers are checked first.
        """
        g = (grade or "").upper()
        if "CALIBRATION_FAILED" in g or "CALIBRATION_NOT_ASSESSED" in g:
            return False
        return "CALIBRATED" in g


class EvidenceContractViolation(Exception):
    """Raised when an unsupported evidence claim is attempted."""


def prevalence_baseline_brier(n_events: int, n_total: int) -> float:
    """Brier score of the constant predictor ``p = prevalence``.

    For a constant forecast p against a Bernoulli outcome with true rate p, the
    Brier score is p(1-p). This is the floor any probabilistic model must beat
    before its absolute risk output means anything.
    """
    if n_total <= 0:
        raise ValueError("n_total must be positive")
    if n_events < 0 or n_events > n_total:
        raise ValueError("n_events must lie in [0, n_total]")
    p = n_events / n_total
    return p * (1.0 - p)


@dataclass(frozen=True)
class CalibrationAssessment:
    """Result of comparing a model Brier score against its prevalence baseline."""

    status: str
    model_brier: Optional[float]
    baseline_brier: Optional[float]
    ratio_model_over_baseline: Optional[float]
    n_events: Optional[int]
    n_total: Optional[int]
    prevalence: Optional[float]
    method: str = "brier_vs_prevalence_baseline"
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict:
        return asdict(self)


def assess_calibration(
    model_brier: Optional[float],
    n_events: Optional[int],
    n_total: Optional[int],
) -> CalibrationAssessment:
    """Assess calibration by comparing model Brier to the prevalence-only Brier.

    A model PASSES only if its Brier is strictly better (lower) than the baseline.
    Missing inputs yield NOT_ASSESSED - never a pass.
    """
    if model_brier is None or n_events is None or n_total is None:
        return CalibrationAssessment(
            status=CalibrationStatus.NOT_ASSESSED,
            model_brier=model_brier,
            baseline_brier=None,
            ratio_model_over_baseline=None,
            n_events=n_events,
            n_total=n_total,
            prevalence=None,
        )
    if not math.isfinite(model_brier):
        raise EvidenceContractViolation("model_brier must be finite")

    baseline = prevalence_baseline_brier(n_events, n_total)
    ratio = (model_brier / baseline) if baseline > 0 else float("inf")
    status = (
        CalibrationStatus.PASSED
        if model_brier < baseline
        else CalibrationStatus.FAILED
    )
    return CalibrationAssessment(
        status=status,
        model_brier=float(model_brier),
        baseline_brier=float(baseline),
        ratio_model_over_baseline=float(ratio),
        n_events=int(n_events),
        n_total=int(n_total),
        prevalence=n_events / n_total,
    )


def assign_evidence_grade(
    *,
    discrimination_significant: bool,
    calibration: CalibrationAssessment,
    artifact_complete: bool = True,
) -> str:
    """Derive an evidence grade from discrimination AND calibration evidence.

    Hard invariant: ``discrimination_significant`` alone can NEVER yield a
    ``CALIBRATED_*`` grade. Calibration must independently PASS.
    """
    if not artifact_complete:
        return EvidenceGrade.NOT_EVALUABLE_ARTIFACT_INCOMPLETE
    if not discrimination_significant:
        return EvidenceGrade.DISCRIMINATION_NOT_ESTABLISHED
    if calibration.status == CalibrationStatus.PASSED:
        return EvidenceGrade.CALIBRATED_RUO
    if calibration.status == CalibrationStatus.FAILED:
        return EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED
    return EvidenceGrade.DISCRIMINATION_VALIDATED_RUO__CALIBRATION_NOT_ASSESSED


def guard_serialization(grade: str, calibration: CalibrationAssessment) -> str:
    """Final gate before a grade leaves the process.

    Refuses to emit a calibration-claiming grade unless calibration PASSED. This is
    deliberately redundant with :func:`assign_evidence_grade` so that a hand-written
    or tampered grade string cannot bypass the contract.
    """
    if grade not in EvidenceGrade.ALL:
        raise EvidenceContractViolation("unknown evidence grade: %r" % (grade,))
    if EvidenceGrade.claims_calibration(grade):
        if calibration.status != CalibrationStatus.PASSED:
            raise EvidenceContractViolation(
                "grade %r claims calibration but calibration status is %r "
                "(model_brier=%r baseline_brier=%r); refusing to serialize"
                % (
                    grade,
                    calibration.status,
                    calibration.model_brier,
                    calibration.baseline_brier,
                )
            )
    return grade
