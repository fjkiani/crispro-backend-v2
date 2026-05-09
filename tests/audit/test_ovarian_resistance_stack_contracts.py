import pytest


def test_kill_chain_default_risk_is_ruo_neutral_placeholder():
    from api.services.kill_chain_policy import KillChainPolicy

    kc = KillChainPolicy(patient_id="PT-TEST")
    score, is_default, prov = kc.get_resistance_risk_score()

    assert score == 0.5
    assert is_default is True
    assert isinstance(prov, dict)
    assert prov.get("source") == "default"
    assert prov.get("ruo") is True


def test_kill_chain_baseline_only_signals_do_not_trigger_resistance_detected():
    from api.services.kill_chain_policy import KillChainPolicy
    from api.services.kill_chain.models import CONFIDENCE_INTAKE_RISK

    kc = KillChainPolicy(patient_id="PT-TEST")

    # Baseline signal #1: HRD_sum < 42 (HR-proficient)
    out1 = kc.set_hrd_baseline(hrd_sum=20.0)
    assert out1["hr_proficient"] is True

    # Baseline signal #2: SLFN11 methylation silencing (static intake)
    out2 = kc.set_slfn11_prior(methylation_beta=0.60)
    assert out2["slfn11_flag"] is True

    # Should yield intake_risk flag (NOT resistance_detected)
    assert out2["resistance_event"] is not None
    assert out2["confidence"] == CONFIDENCE_INTAKE_RISK
    assert out2["resistance_event"].get("intake_risk") is True
    assert kc.state.value != "resistance_detected"


def test_kill_chain_two_of_n_with_active_signal_triggers_high_resistance_and_sets_non_default_risk():
    from api.services.kill_chain_policy import KillChainPolicy
    from api.services.kill_chain_policy import CONFIDENCE_HIGH

    kc = KillChainPolicy(patient_id="PT-TEST")

    # Baseline intake risk
    kc.set_hrd_baseline(hrd_sum=20.0)
    kc.set_slfn11_prior(methylation_beta=0.60)

    # Active signal: CA-125 strictly rising last 3 points
    kc.add_ca125(value=100.0, date="2026-01-01")
    kc.add_ca125(value=120.0, date="2026-01-08")
    out = kc.add_ca125(value=140.0, date="2026-01-15")

    assert out["resistance_event"] is not None
    assert out["confidence"] == CONFIDENCE_HIGH
    assert kc.state.value == "resistance_detected"

    score, is_default, prov = kc.get_resistance_risk_score()
    assert is_default is False
    assert isinstance(prov, dict)
    assert prov.get("source") == "kill_chain_v1"
    assert prov.get("confidence") == CONFIDENCE_HIGH


def test_resistance_detection_service_contract_is_honest_on_missing_inputs():
    from api.services.resistance_detection_service import ResistanceDetectionService

    svc = ResistanceDetectionService()
    alert = svc.detect_resistance(
        current_hrd=45.0,
        previous_hrd=None,
        current_dna_repair_capacity=0.30,
        previous_dna_repair_capacity=None,
        ca125_intelligence=None,
        treatment_on_parp=True,
    )

    assert alert.status in ("awaiting_baseline", "clear", "active")
    assert alert.rule in ("2_of_3", "hr_restoration_pattern")
    assert isinstance(alert.signals, list)

    # Must include explicit unknown signals rather than silently defaulting
    hrd = next(s for s in alert.signals if s.name == "hrd_drop")
    dna = next(s for s in alert.signals if s.name == "dna_repair_drop")
    ca125 = next(s for s in alert.signals if s.name == "ca125_inadequate")

    assert hrd.met is None
    assert "previous_hrd" in hrd.missing_inputs
    assert dna.met is None
    assert "previous_dna_repair" in dna.missing_inputs
    assert ca125.met is None
    assert "ca125_series" in ca125.missing_inputs


# ---------------------------------------------------------------------
# P0 closures (xfail until fixes are implemented)
# ---------------------------------------------------------------------

def _xfail(issue_id: str, reason: str):
    return pytest.mark.xfail(strict=True, reason=f"{issue_id}: {reason}")


@_xfail("RNASEQ-P0-001", "Expression contract markers not yet present; units/transform mismatch not explicit in response")
def test_closure_rnaseq_p0_001_expression_contract_markers_present_and_mismatch_is_explicit():
    # Closure target: bundle/analyze must emit explicit expression contract markers and refuse mismatched units.
    raise AssertionError("Implement RNASEQ-P0-001 closure test once markers + refusal paths exist.")


@_xfail("RES-OV-P0-001", "Resistance gate hardcodes drug_class and Prophet drops CA-125 series; wiring fix pending")
def test_closure_res_ov_p0_001_prophet_receives_ca125_or_timing_context_when_provided():
    raise AssertionError("Implement RES-OV-P0-001 closure test once Prophet/route plumbing is fixed.")


def test_closure_res_ov_p0_002_kill_chain_score_has_semantics_marker():
    from api.routers.ayesha_therapy_fit import _attach_kill_chain_fields

    rg = {"status": "EVALUATED"}
    out = _attach_kill_chain_fields(
        rg,
        kc_state="resistance_detected",
        kc_score=0.123456,
        kc_is_default=False,
        ca125_points=[{"value": 100.0, "date": "2026-01-01"}],
    )

    assert out["kill_chain_score"] == 0.1235
    assert out["kill_chain_score_semantics"] == "safety_score_1_is_safe"
    assert out["kill_chain_state"] == "resistance_detected"


