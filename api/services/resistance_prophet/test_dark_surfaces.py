"""
LEVEL-7 Production Hardening — dark-surface wiring tests.

Anchors the two previously-dormant Resistance Prophet surfaces that are now lit
in the production `ClinicalHeuristicEngine.run` asyncio.gather:

  * MM (multiple myeloma) detectors  -- signals/mm.py
        detect_mm_high_risk_genes, detect_mm_cytogenetics
  * MRD / ctDNA detector             -- signals/ovarian.py::detect_mrd_signal

These tests pin BEHAVIOR, not implementation: the MM branch must fire for
myeloma disease labels, the MRD surface must contribute a signal only when real
ctDNA data is present, and the ovarian path must stay byte-for-byte compatible
when no new data is supplied (no regression on the existing 8-signal gather).

Anchors (deterministic, from constants.py knowledge bases):
  * TP53 in MM_HIGH_RISK_GENES -> high-risk gene signal detected.
  * del_17p in MM_CYTOGENETICS -> cytogenetic signal detected.
  * sWGS tumor_fraction_pct above TF_CUTOFF_EXPLORATORY -> MRD detected.
"""

import asyncio

import pytest

from api.services.resistance_prophet_service import ClinicalHeuristicEngine
from api.services.resistance_prophet.schemas import ResistanceSignal
from api.services.resistance_prophet.constants import (
    MM_HIGH_RISK_GENES,
    MM_CYTOGENETICS,
)
from api.services.resistance_prophet.mrd_contracts import TF_CUTOFF_EXPLORATORY


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


# --------------------------------------------------------------------------- MM
def test_myeloma_branch_fires_and_detects_high_risk_gene():
    """MM disease label must route to the MM detectors and surface a TP53 hit."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="MM_PT_001",
        disease_type="multiple myeloma",
        current_sae_features={},
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="proteasome_inhibitor",
        mutations=[{"gene": "TP53", "variant": "R273H"}],
    ))
    types = {s.signal_type for s in pred.signals_detected}
    assert ResistanceSignal.GENE_LEVEL_RESISTANCE in types, (
        f"MM branch did not emit a GENE_LEVEL_RESISTANCE signal; got {types}"
    )
    gene_sig = next(s for s in pred.signals_detected
                    if s.signal_type == ResistanceSignal.GENE_LEVEL_RESISTANCE)
    assert gene_sig.detected is True
    assert "TP53" in gene_sig.rationale


def test_myeloma_branch_detects_cytogenetics():
    """del(17p) must produce a detected CYTOGENETIC_ABNORMALITY signal."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="MM_PT_002",
        disease_type="MM",
        current_sae_features={},
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="imid",
        mutations=[],
        cytogenetics={"del_17p": True, "t_4_14": False},
    ))
    cyto = [s for s in pred.signals_detected
            if s.signal_type == ResistanceSignal.CYTOGENETIC_ABNORMALITY]
    assert cyto, "MM branch emitted no cytogenetic signal"
    assert cyto[0].detected is True
    assert "del_17p" in cyto[0].rationale


def test_myeloma_branch_no_data_is_quiet():
    """MM label with empty mutations/cytogenetics -> detectors run but detect nothing."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="MM_PT_003",
        disease_type="myeloma",
        current_sae_features={},
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="anti_cd38",
        mutations=[],
        cytogenetics={},
    ))
    # Both MM detectors return detected=False on empty input; engine still runs.
    assert pred is not None
    assert all((s.detected is False) for s in pred.signals_detected)


def test_is_myeloma_label_matching():
    assert ClinicalHeuristicEngine._is_myeloma("multiple myeloma") is True
    assert ClinicalHeuristicEngine._is_myeloma("MM") is True
    assert ClinicalHeuristicEngine._is_myeloma("ovarian") is False
    assert ClinicalHeuristicEngine._is_myeloma("") is False


# -------------------------------------------------------------------------- MRD
def test_mrd_surface_dark_when_no_ctdna():
    """Ovarian path with ctdna_data=None must NOT add an MRD signal (no regression)."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="OV_PT_001",
        disease_type="ovarian",
        current_sae_features={},
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="platinum",
        mutations=[],
        ctdna_data=None,
    ))
    assert all(s.signal_type != ResistanceSignal.MRD_CTDNA for s in pred.signals_detected), (
        "MRD signal appeared despite ctdna_data=None"
    )


def test_mrd_surface_lights_with_swgs_ctdna():
    """sWGS tumor fraction above the exploratory cutoff must surface an MRD_CTDNA signal."""
    eng = ClinicalHeuristicEngine()
    pred = _run(eng.run(
        patient_id="OV_PT_002",
        disease_type="ovarian",
        current_sae_features={},
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="platinum",
        mutations=[],
        ctdna_data={
            "data_modality": "sWGS",
            "patient_id": "OV_PT_002",
            "timepoint": "B1",
            "tumor_fraction_pct": TF_CUTOFF_EXPLORATORY + 5.0,  # clearly above cutoff
            "proportion_fragments": None,
            "CNV_events": [],
        },
    ))
    mrd = [s for s in pred.signals_detected if s.signal_type == ResistanceSignal.MRD_CTDNA]
    assert mrd, "MRD/ctDNA surface did not light despite positive sWGS tumor fraction"
    assert mrd[0].detected is True
    assert 0.0 < mrd[0].probability <= 1.0
    assert mrd[0].provenance.get("wired_by") == "LEVEL-7_dark_surface"


def test_mrd_dict_to_signal_none_when_not_detected():
    assert ClinicalHeuristicEngine._mrd_dict_to_signal({"detected": False}) is None
    assert ClinicalHeuristicEngine._mrd_dict_to_signal(None) is None
    assert ClinicalHeuristicEngine._mrd_dict_to_signal({}) is None


def test_mrd_dict_to_signal_maps_tier_to_probability():
    sig = ClinicalHeuristicEngine._mrd_dict_to_signal({
        "detected": True, "tier": "HIGH", "confidence": 0.7,
        "rationale": "test", "provenance": {"modality": "sWGS"},
    })
    assert sig is not None
    assert sig.signal_type == ResistanceSignal.MRD_CTDNA
    assert sig.probability == pytest.approx(0.70)
    assert sig.provenance["wired_by"] == "LEVEL-7_dark_surface"
