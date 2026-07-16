"""
Kill Chain 2-of-3 policy semantics tests
=========================================
Manager-specified cases:

Case A: ca125_history provided, no second signal
  - resistance_risk_policy_ran       == True
  - resistance_risk_conclusion_is_default == True
  - kill_chain_state                 == "monitoring"

Case B: no ca125_history (kill_chain=None, via _compute_resistance_risk directly)
  - resistance_risk_policy_ran       == False
  - resistance_risk_conclusion_is_default == True
  - kill_chain_state                 == None

Case C: RESISTANCE_DETECTED (CA-125 rising + HRD drop >10pts)
  - resistance_risk_policy_ran       == True
  - resistance_risk_conclusion_is_default == False
  - kill_chain_state                 == "resistance_detected"
"""
import asyncio
import pytest
from api.services.kill_chain_policy import KillChainPolicy, KillChainState
from api.services.kill_chain.models import RESISTANCE_RISK_SEVERE
from api.services.holistic_score_service import HolisticScoreService, compute_resistance_risk



# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_kc_ca125_only() -> KillChainPolicy:
    """3 strictly rising CA-125 → CA125_RISING  →  MONITORING/WATCH, no 2nd signal."""
    kc = KillChainPolicy(patient_id="test")
    kc.add_ca125(value=200.0, date="2025-01-01")
    kc.add_ca125(value=250.0, date="2025-01-15")
    kc.add_ca125(value=320.0, date="2025-02-01")
    return kc


def _make_kc_resistance_detected() -> KillChainPolicy:
    """CA-125 rising + HRD drop >10 pts → 2-of-3 fires → RESISTANCE_DETECTED."""
    kc = _make_kc_ca125_only()
    kc.add_hrd_event(hrd_score=42.0, repair_capacity=0.75, date="2025-01-10")
    kc.add_hrd_event(hrd_score=28.0, repair_capacity=0.70, date="2025-02-01")  # drop=14 > 10
    return kc


def _make_kc_repair_shift_detected() -> KillChainPolicy:
    """CA-125 rising + standalone REPAIR_SHIFT > 0.2 → 2-of-3 fires."""
    kc = _make_kc_ca125_only()
    kc.add_repair_shift(repair_capacity=0.90, date="2025-01-10")
    kc.add_repair_shift(repair_capacity=0.65, date="2025-02-01")  # delta=0.25 > 0.2
    return kc


def _run_compute_resistance_risk(patient_profile: dict) -> dict:
    """
    Invoke compute_resistance_risk synchronously for unit testing.
    Returns the details dict (second element of the tuple).
    """
    _score, details = asyncio.run(compute_resistance_risk(patient_profile, drug=None, trial={}))
    return details


# ---------------------------------------------------------------------------
# Case A: CA-125 only — policy ran, conclusion still default
# ---------------------------------------------------------------------------

class TestCaseA_CA125OnlyWatch:
    """CA-125 history provided, no second signal → MONITORING/WATCH."""

    def test_policy_ran_is_true(self):
        kc = _make_kc_ca125_only()
        details = _run_compute_resistance_risk({"kill_chain": kc})
        assert details["resistance_risk_policy_ran"] is True, details

    def test_conclusion_is_default_is_true(self):
        kc = _make_kc_ca125_only()
        details = _run_compute_resistance_risk({"kill_chain": kc})
        assert details["resistance_risk_conclusion_is_default"] is True, details


    def test_kill_chain_state_is_monitoring(self):
        kc = _make_kc_ca125_only()
        details = _run_compute_resistance_risk({"kill_chain": kc})
        assert details["kill_chain_state"] == KillChainState.MONITORING.value, details

    def test_policy_ran_does_not_equal_not_ran(self):
        """Ensures Case A is distinct from Case B on the field that matters."""
        kc = _make_kc_ca125_only()
        details_a = _run_compute_resistance_risk({"kill_chain": kc})
        details_b = _run_compute_resistance_risk({})
        assert details_a["resistance_risk_policy_ran"] != details_b["resistance_risk_policy_ran"]


# ---------------------------------------------------------------------------
# Case B: No CA-125 history — kill_chain=None, policy never ran
# ---------------------------------------------------------------------------

class TestCaseB_NoPolicyRan:
    """No CA-125 history provided → kill_chain=None → _compute_resistance_risk fallback."""

    def _details(self) -> dict:
        return _run_compute_resistance_risk({})  # no kill_chain key → None

    def test_policy_ran_is_false(self):
        assert self._details()["resistance_risk_policy_ran"] is False

    def test_conclusion_is_default_is_true(self):
        assert self._details()["resistance_risk_conclusion_is_default"] is True


    def test_kill_chain_state_is_none(self):
        assert self._details()["kill_chain_state"] is None

    def test_source_not_kill_chain_policy(self):
        """When policy never ran, source must NOT be kill_chain_policy."""
        details = self._details()
        assert details.get("source") != "kill_chain_policy", details


# ---------------------------------------------------------------------------
# Case C: RESISTANCE_DETECTED — 2-of-3 fires → non-default conclusion
# ---------------------------------------------------------------------------

class TestCaseC_ResistanceDetected:
    """CA-125 rising + HRD drop >10 → RESISTANCE_DETECTED → conclusion_is_default=False."""

    def _details(self) -> dict:
        kc = _make_kc_resistance_detected()
        return _run_compute_resistance_risk({"kill_chain": kc})

    def test_policy_ran_is_true(self):
        assert self._details()["resistance_risk_policy_ran"] is True

    def test_conclusion_is_default_is_false(self):
        assert self._details()["resistance_risk_conclusion_is_default"] is False, (
            "2-of-3 fired: conclusion_is_default must be False"
        )


    def test_kill_chain_state_is_resistance_detected(self):
        assert self._details()["kill_chain_state"] == KillChainState.RESISTANCE_DETECTED.value

    def test_score_is_non_neutral(self):
        kc = _make_kc_resistance_detected()
        score, _ = asyncio.run(compute_resistance_risk({"kill_chain": kc}, drug=None, trial={}))
        assert score == RESISTANCE_RISK_SEVERE
        assert score < 0.5, f"Score should be < 0.5 (HIGH risk), got {score}"

    def test_policy_ran_ne_case_b(self):
        """Case C policy_ran must differ from Case B."""
        details_c = self._details()
        details_b = _run_compute_resistance_risk({})
        assert details_c["resistance_risk_policy_ran"] != details_b["resistance_risk_policy_ran"]

    def test_conclusion_differs_from_case_a(self):
        """Case C conclusion_is_default must differ from Case A."""
        kc_a = _make_kc_ca125_only()
        details_a = _run_compute_resistance_risk({"kill_chain": kc_a})
        details_c = self._details()
        assert details_c["resistance_risk_conclusion_is_default"] != details_a["resistance_risk_conclusion_is_default"]
# ---------------------------------------------------------------------------
# Test standalone REPAIR_SHIFT (P1-7 Gap Fix)
# ---------------------------------------------------------------------------

def test_standalone_repair_shift():
    """
    Test that a standalone repair_shift event (without hrd_score)
    combined with CA-125 rising successfully triggers RESISTANCE_DETECTED.
    """
    kc = _make_kc_repair_shift_detected()
    
    # Verify policy state
    score, is_default, prov = kc.get_resistance_risk_score()
    
    assert kc.state == KillChainState.RESISTANCE_DETECTED
    assert is_default is False
    assert score == RESISTANCE_RISK_SEVERE
    
    # Ensure active signals reflect repair shift and ca-125
    assert kc._active_signals["REPAIR_SHIFT"] is True
    assert kc._active_signals["CA125_RISING"] is True
    assert kc._active_signals["HRD_SHIFT"] is False
