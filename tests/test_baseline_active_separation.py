"""
Sprint 4 — Baseline vs Active Signal Separation Tests (HARDENED).

Tests the critical architectural fix that prevents false alarms from
intake-only data. No sandbagging — every assertion is deterministic.

Key rule:
    ≥2 signals AND ≥1 ACTIVE → RESISTANCE_DETECTED
    ≥2 signals AND ALL BASELINE → MONITORING + intake_risk_flag (NOT DETECTED)
"""
import pytest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.kill_chain import KillChainPolicy
from api.services.kill_chain.models import (
    KillChainState,
    SIGNAL_CA125_RISING,
    SIGNAL_HRD_SHIFT,
    SIGNAL_REPAIR_SHIFT,
    SIGNAL_CTDNA_MRD,
    SIGNAL_HRD_BASELINE,
    SIGNAL_SLFN11_PRIOR,
    SIGNAL_NRF2_ACTIVATION,
    SIGNAL_SLC31A1_LOSS,
    BASELINE_SIGNALS,
    ACTIVE_SIGNALS,
    CONFIDENCE_HIGH,
    CONFIDENCE_INTAKE_RISK,
    CONFIDENCE_WATCH,
    RESISTANCE_RISK_DEFAULT,
    RESISTANCE_RISK_MODERATE,
    RESISTANCE_RISK_SEVERE,
)


class TestBaselineOnlyDoesNotDetect:
    """The critical false-alarm prevention tests.
    Two baseline signals alone must NOT trigger RESISTANCE_DETECTED."""

    def test_hrd_baseline_plus_slfn11_stays_monitoring(self):
        """HRD_BASELINE + SLFN11_PRIOR = 2 baseline signals.
        Must stay in MONITORING, NOT resistance_detected."""
        kc = KillChainPolicy(patient_id="TEST")
        # Set HRD_BASELINE flag directly (normally set by add_hrd_event with low HRD)
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc.state = KillChainState.MONITORING

        # Set SLFN11_PRIOR via patient methylation (high beta → silenced)
        result = kc.set_slfn11_prior(methylation_beta=0.8)

        # HARD ASSERTION: must NOT be resistance_detected
        assert kc.state != KillChainState.RESISTANCE_DETECTED, (
            "Two BASELINE-only signals must NOT trigger RESISTANCE_DETECTED"
        )
        assert kc.state == KillChainState.MONITORING

    def test_hrd_baseline_plus_slfn11_sets_intake_risk_flag(self):
        """Baseline-only combo should set the intake_risk_flag."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc.state = KillChainState.MONITORING
        kc.set_slfn11_prior(methylation_beta=0.8)

        assert kc._intake_risk_flag is True, (
            "Two baseline signals should set intake_risk_flag"
        )

    def test_hrd_baseline_plus_slfn11_returns_intake_risk_confidence(self):
        """Baseline-only combo should return INTAKE_RISK confidence, not HIGH."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc.state = KillChainState.MONITORING

        # Manually call _check_2of3 after setting SLFN11
        kc._active_signals[SIGNAL_SLFN11_PRIOR] = True
        event, confidence = kc._check_2of3()

        assert confidence == CONFIDENCE_INTAKE_RISK, (
            f"Baseline-only combo must return INTAKE_RISK, got {confidence}"
        )
        assert event is not None
        assert event["intake_risk"] is True
        assert SIGNAL_HRD_BASELINE in event["baseline_signals"]
        assert SIGNAL_SLFN11_PRIOR in event["baseline_signals"]

    def test_baseline_only_risk_score_stays_default(self):
        """Baseline-only signals should NOT change the risk score from default."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc._active_signals[SIGNAL_SLFN11_PRIOR] = True
        kc.state = KillChainState.MONITORING
        kc._check_2of3()

        score, is_default, prov = kc.get_resistance_risk_score()
        assert is_default is True, (
            "Baseline-only signals must NOT change risk score from default"
        )
        assert score == RESISTANCE_RISK_DEFAULT


class TestOneActiveOnlyIsWatch:
    """A single active signal stays in MONITORING (WATCH)."""

    def test_single_ca125_rising_stays_monitoring(self):
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        kc.add_ca125(value=300, date="2024-03-01")
        assert kc._active_signals[SIGNAL_CA125_RISING] is True
        assert kc.state == KillChainState.MONITORING

    def test_single_ctdna_stays_monitoring(self):
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
        assert kc._active_signals[SIGNAL_CTDNA_MRD] is True
        assert kc.state == KillChainState.MONITORING

    def test_single_nrf2_stays_monitoring(self):
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_nrf2_signal(triggered=True)
        assert kc._active_signals[SIGNAL_NRF2_ACTIVATION] is True
        assert kc.state == KillChainState.MONITORING


class TestOneActiveOnlyPlusBaselineDetects:
    """1 ACTIVE + 1 BASELINE = ≥2 total, ≥1 active → RESISTANCE_DETECTED."""

    def test_ca125_rising_plus_hrd_baseline_detects(self):
        """CA-125 rising (ACTIVE) + HRD_BASELINE → RESISTANCE_DETECTED."""
        kc = KillChainPolicy(patient_id="TEST")
        # Set HRD_BASELINE (intake risk factor)
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc.state = KillChainState.MONITORING

        # Now CA-125 rises (ACTIVE signal)
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        kc.add_ca125(value=300, date="2024-03-01")

        assert kc._active_signals[SIGNAL_CA125_RISING] is True
        assert kc.state == KillChainState.RESISTANCE_DETECTED, (
            "1 ACTIVE (CA125_RISING) + 1 BASELINE (HRD_BASELINE) = ≥2 total, "
            "≥1 active → must be RESISTANCE_DETECTED"
        )

    def test_ctdna_plus_slfn11_prior_detects(self):
        """ctDNA rising (ACTIVE) + SLFN11 silenced (BASELINE) → DETECTED."""
        kc = KillChainPolicy(patient_id="TEST")
        kc.set_slfn11_prior(methylation_beta=0.8)  # BASELINE signal
        assert kc._active_signals[SIGNAL_SLFN11_PRIOR] is True

        result = kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
        assert kc.state == KillChainState.RESISTANCE_DETECTED, (
            "1 ACTIVE (CTDNA_MRD) + 1 BASELINE (SLFN11_PRIOR) → must detect"
        )

    def test_active_plus_baseline_sets_non_default_risk_score(self):
        """When detection fires, risk score must be non-default."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc.state = KillChainState.MONITORING
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        kc.add_ca125(value=300, date="2024-03-01")

        score, is_default, prov = kc.get_resistance_risk_score()
        assert is_default is False
        assert score in (RESISTANCE_RISK_MODERATE, RESISTANCE_RISK_SEVERE)
        assert prov["source"] == "kill_chain_v1"


class TestTwoActiveSignalsDetects:
    """Two ACTIVE signals → RESISTANCE_DETECTED (same as before, regression check)."""

    def test_ca125_plus_ctdna_detects(self):
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        kc.add_ca125(value=300, date="2024-03-01")
        kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
        assert kc.state == KillChainState.RESISTANCE_DETECTED

    def test_nrf2_plus_slc31a1_detects(self):
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_nrf2_signal(triggered=True)
        kc.add_slc31a1_signal(log2fc=-2.5)
        assert kc.state == KillChainState.RESISTANCE_DETECTED


class TestConflictResolution:
    """Test the _resolve_conflicts() concordance checker."""

    def test_two_rising_signals_concordant(self):
        """CA-125 rising + ctDNA rising = both 'rising' = CONCORDANT."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_CA125_RISING] = True
        kc._active_signals[SIGNAL_CTDNA_MRD] = True
        assert kc._resolve_conflicts() == "CONCORDANT"

    def test_rising_plus_ambiguous_concordant(self):
        """CA-125 rising + HRD_SHIFT = rising + ambiguous = CONCORDANT
        (not discordant because 'ambiguous' is not 'improving')."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_CA125_RISING] = True
        kc._active_signals[SIGNAL_HRD_SHIFT] = True
        assert kc._resolve_conflicts() == "CONCORDANT"

    def test_only_baseline_signals_concordant(self):
        """Baseline-only signals = both 'static' = CONCORDANT."""
        kc = KillChainPolicy(patient_id="TEST")
        kc._active_signals[SIGNAL_HRD_BASELINE] = True
        kc._active_signals[SIGNAL_SLFN11_PRIOR] = True
        assert kc._resolve_conflicts() == "CONCORDANT"

    def test_concordance_appears_in_event(self):
        """When detection fires, concordance field must be in the event dict."""
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        result = kc.add_ca125(value=300, date="2024-03-01")
        # 1 signal, add another
        result = kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
        # Check event has concordance
        assert result["resistance_event"]["concordance"] == "CONCORDANT"

    def test_concordance_in_provenance(self):
        """Concordance must appear in risk score provenance after detection."""
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        kc.add_ca125(value=300, date="2024-03-01")
        kc.add_nrf2_signal(triggered=True)

        _, _, prov = kc.get_resistance_risk_score()
        assert "concordance" in prov
        assert prov["concordance"] == "CONCORDANT"


class TestSignalClassificationSanity:
    """Verify the signal classification sets are complete and non-overlapping."""

    def test_all_signals_classified(self):
        """Every signal constant must be in either BASELINE or ACTIVE."""
        all_signals = {
            SIGNAL_CA125_RISING, SIGNAL_HRD_SHIFT, SIGNAL_REPAIR_SHIFT,
            SIGNAL_CTDNA_MRD, SIGNAL_HRD_BASELINE, SIGNAL_SLFN11_PRIOR,
            SIGNAL_NRF2_ACTIVATION, SIGNAL_SLC31A1_LOSS,
        }
        classified = BASELINE_SIGNALS | ACTIVE_SIGNALS
        assert all_signals == classified, (
            f"Unclassified signals: {all_signals - classified}"
        )

    def test_no_overlap(self):
        """Baseline and active sets must not overlap."""
        overlap = BASELINE_SIGNALS & ACTIVE_SIGNALS
        assert len(overlap) == 0, (
            f"Signals in both BASELINE and ACTIVE: {overlap}"
        )

    def test_baseline_count(self):
        assert len(BASELINE_SIGNALS) == 2  # HRD_BASELINE, SLFN11_PRIOR

    def test_active_count(self):
        assert len(ACTIVE_SIGNALS) == 6
