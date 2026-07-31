"""W2 RUO Resolution — calibration hardening flags + bounded ARIEL check."""
import asyncio
import json
import math
import pytest
from api.services.resistance_prophet_service import ClinicalHeuristicEngine


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_calibration_status_on_every_prediction():
    """Every prediction carries machine-readable NOT_CLINICALLY_CALIBRATED."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="P1", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum", mutations=[],
    ))
    assert pred.provenance.get("calibration_status") == "NOT_CLINICALLY_CALIBRATED"


def test_ctdna_wired_provenance_has_ariel_verdict():
    """Wired ctDNA prior provenance carries the bounded ARIEL check + UNCALIBRATED verdict."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="P2", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum", mutations=[],
        ctdna_tier="HIGH",
    ))
    prov = pred.provenance
    assert prov.get("calibration_status") == "NOT_CLINICALLY_CALIBRATED"
    abc = prov.get("ariel_bounded_check")
    assert abc is not None, "ariel_bounded_check missing from wired provenance"
    assert abc["verdict"] == "UNCALIBRATED"
    assert abc["n_reversion_labeled"] == 10
    # Honest: prior NOT upgraded (stays SIMULATION_ANCHORED)
    assert prov.get("ctdna_status") == "WIRED_SIMULATION_ANCHORED_PRIOR"


def test_ariel_bounded_check_is_one_sided_uncalibrated():
    """Recompute the bounded ARIEL check from the real cohort file -> UNCALIBRATED."""
    d = json.load(open("tests/resistance_prophet/kill-chain/outputs/ariel_reversion_summary.json"))
    rd = d["reversion_details"]
    n = len(rd)
    sens = sum(1 for r in rd if r.get("response") == "Sensitive")
    # One-sided: no no-reversion controls with labels, no ctDNA burden
    assert d["no_reversion_patients"] > 0  # controls exist but are UNLABELED
    labeled_responses = [r.get("response") for r in rd]
    assert all(labeled_responses)  # only reversion carriers have labels
    # Wilson CI crosses 0.5 -> cannot support the prior
    p = sens / n
    z = 1.96
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo, hi = center - half, center + half
    assert lo < 0.5 < hi, f"CI [{lo:.3f},{hi:.3f}] does not cross 0.5 — recheck verdict"
    # VERDICT: UNCALIBRATED (cannot compute two-sided association)


def test_tf_cutoff_labeled_exploratory_in_orchestrator():
    """Orchestrator labels the derived ctdna_tier TF cutoff as EXPLORATORY_CUTOFF."""
    from api.services.orchestrator.orchestrator import Orchestrator
    from api.services.extraction.models import CtDNAMeasurement
    orch = Orchestrator.__new__(Orchestrator)

    class _Prof:
        patient_id = "P3"
        ctdna = [CtDNAMeasurement(modality="swgs", tumor_fraction_pct=20.0)]
        expression = []
        imaging_history = []
        genomic_events = []
        ctdna_series = []

    profile = _Prof()
    pp_dict = {"patient_id": "P3"}
    state = type("S", (), {"patient_profile": pp_dict, "patient_id": "P3"})()
    orch._enrich_resistance_inputs(state, profile)
    pp = state.patient_profile
    assert pp.get("ctdna_tf_cutoff_label") == "EXPLORATORY_CUTOFF"
    assert pp.get("ctdna_tf_cutoff_value") == pytest.approx(15.08)


def test_kelim_basis_disclosed_as_local_shim():
    """KELIM convergence signal discloses kelim_basis=local_log_linear_shim."""
    import inspect
    from api.services.resistance_prophet.signals import ovarian
    src = inspect.getsource(ovarian.detect_kelim_genotype_convergence)
    assert "local_log_linear_shim" in src
    assert "kelim_basis" in src
