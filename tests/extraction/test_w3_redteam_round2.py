"""W3 Red Team Round 2 — attack the new MM/MRD/calibration code.
Each test tries to BREAK an invariant; passing = could-not-break."""
import asyncio
import pytest
from api.services.resistance_prophet_service import ClinicalHeuristicEngine


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# ── Attack 1: non-MM disease + MM gene must NOT fire MM detector ──
def test_attack_ovarian_with_mm_gene_no_mm_signal():
    """Ovarian patient with a DIS3 mutation must NOT trigger GENE_LEVEL_RESISTANCE (MM-only)."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="X1", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum",
        mutations=[{"gene": "DIS3"}],
    ))
    # MM detector is gated behind myeloma branch — ovarian must not route there.
    # Ovarian genomic_resistance may or may not fire, but MM-specific rationale must be absent.
    prov = str(pred.provenance)
    assert "MMRF_CoMMpass" not in prov, "MM KB leaked into ovarian prediction"


# ── Attack 2: MM with malformed cytogenetics ──
def test_attack_mm_malformed_cytogenetics():
    """MM with cytogenetics as wrong types must not crash."""
    eng = ClinicalHeuristicEngine()
    for bad_cyto in [{"del17p": "yes"}, {"t(4;14)": 1}, {"1q+": None}, {"unknown_abnorm": True}]:
        pred = _run(eng.run(
            patient_id="X2", disease_type="myeloma",
            current_sae_features={"cytogenetics": bad_cyto}, baseline_sae_features={},
            treatment_history=[], current_drug_class="proteasome_inhibitor", mutations=[],
        ))
        assert pred is not None and 0.0 <= pred.probability <= 1.0


# ── Attack 3: MM with mutations=None ──
def test_attack_mm_mutations_none():
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="X3", disease_type="myeloma",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="proteasome_inhibitor", mutations=None,
    ))
    assert pred is not None


# ── Attack 4: conflicting sWGS-HIGH + panel-low same patient ──
def test_attack_mrd_conflicting_modalities():
    """sWGS TF=HIGH but ctdna_tier=LOW passed — MRD must still add 0.0 (prior wins)."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="X4", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum", mutations=[],
        ctdna_tier="LOW",  # LOW prior
        ctdna_data={"data_modality": "sWGS", "patient_id": "X4", "timepoint": "B1",
                    "tumor_fraction_pct": 25.0},  # but HIGH TF
    ))
    comp = pred.provenance.get("probability_components", {})
    # LOW prior = 0.0 delta; MRD must not inflate it
    assert comp.get("ctdna_prior", 0.0) == 0.0
    assert pred.provenance["mrd_signal"]["probability_contribution"] == 0.0


# ── Attack 5: TF exactly at 15.08 boundary ──
def test_attack_mrd_tf_boundary():
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="X5", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum", mutations=[],
        ctdna_tier="HIGH",
        ctdna_data={"data_modality": "sWGS", "patient_id": "X5", "timepoint": "B1",
                    "tumor_fraction_pct": 15.08},
    ))
    assert "mrd_signal" in pred.provenance  # no crash at boundary


# ── Attack 6: MRD + prior double-count cap ──
def test_attack_mrd_prior_no_double_count():
    """HIGH prior (+0.10) + MRD detected: total ctDNA probability impact must be exactly +0.10."""
    eng = ClinicalHeuristicEngine()
    base = _run(eng.run(
        patient_id="X6", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum", mutations=[],
    ))
    with_mrd = _run(eng.run(
        patient_id="X6", disease_type="ovarian_cancer",
        current_sae_features={}, baseline_sae_features={},
        treatment_history=[], current_drug_class="platinum", mutations=[],
        ctdna_tier="HIGH",
        ctdna_data={"data_modality": "sWGS", "patient_id": "X6", "timepoint": "B1",
                    "tumor_fraction_pct": 30.0},
    ))
    delta = with_mrd.probability - base.probability
    assert abs(delta - 0.10) < 1e-6, f"ctDNA total delta {delta} != +0.10 (double-count?)"


# ── Attack 7: malformed ctdna_data (wrong types) ──
def test_attack_mrd_malformed_ctdna_data():
    eng = ClinicalHeuristicEngine()
    for bad in [{"data_modality": "sWGS"},  # missing TF
                {"data_modality": "sWGS", "tumor_fraction_pct": "high"},  # wrong type
                {"data_modality": "unknown_modality", "patient_id": "X7"},
                {"tumor_fraction_pct": -5}]:  # negative
        pred = _run(eng.run(
            patient_id="X7", disease_type="ovarian_cancer",
            current_sae_features={}, baseline_sae_features={},
            treatment_history=[], current_drug_class="platinum", mutations=[],
            ctdna_tier="LOW", ctdna_data=bad,
        ))
        assert pred is not None  # non-fatal


# ── Attack 8: calibration flag cannot be silenced ──
def test_attack_calibration_flag_always_present():
    """No matter the input, calibration_status must be NOT_CLINICALLY_CALIBRATED."""
    eng = ClinicalHeuristicEngine()
    for dt, mut, ct in [("ovarian_cancer", [], None), ("myeloma", [{"gene": "DIS3"}], None),
                        ("ovarian_cancer", [], "HIGH"), ("unknown_disease", [], None)]:
        pred = _run(eng.run(
            patient_id="X8", disease_type=dt,
            current_sae_features={}, baseline_sae_features={},
            treatment_history=[], current_drug_class="platinum", mutations=mut, ctdna_tier=ct,
        ))
        assert pred.provenance.get("calibration_status") == "NOT_CLINICALLY_CALIBRATED", \
            f"calibration flag missing/wrong for {dt}"
