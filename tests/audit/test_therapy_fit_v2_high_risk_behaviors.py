"""
High-risk Therapy Fit v2 behaviors — contract, passthrough, disease fallback, ovarian tag leakage.

Run from package root:
  cd oncology-backend-minimal && PYTHONPATH=. pytest tests/audit/test_therapy_fit_v2_high_risk_behaviors.py -v
"""
from __future__ import annotations

import pytest

from api.services.therapy_fit.config import validate_disease_type
from api.services.therapy_fit.scoring import scorer
from api.services.spe_engine.scorer import score_patient
from api.routers.ayesha_therapy_fit import _apply_therapy_fit_adjustment, BundleRequest


def test_validate_disease_type_empty_defaults_multiple_myeloma():
    ok, norm = validate_disease_type("")
    assert ok is False
    assert norm == "multiple_myeloma"


def test_validate_disease_type_unmapped_brain_string():
    ok, norm = validate_disease_type("brain_metastasis_only")
    assert ok is False
    assert norm == "brain_metastasis_only"


def test_validate_disease_type_mm_abbreviation_maps():
    ok, norm = validate_disease_type("mm")
    assert ok is True
    assert norm == "multiple_myeloma"


def test_bundle_request_variant_genes_dict_shape():
    body = BundleRequest(
        variant_genes=[{"gene": "TP53", "variant_type": "missense"}],
    )
    assert body.variant_genes is not None
    assert body.variant_genes[0]["gene"] == "TP53"


def test_apply_therapy_fit_not_evaluated_passthrough_final_score():
    drugs = [{"name": "olaparib", "efficacy_score": 0.7, "moa": "PARP inhibitor"}]
    out = _apply_therapy_fit_adjustment(drugs, {"status": "NOT_EVALUATED"})
    assert out[0]["final_score"] == 0.7
    assert "therapy_fit_adjustment" not in out[0]


def test_apply_therapy_fit_evaluated_parp_gets_modifier():
    drugs = [
        {"name": "olaparib", "efficacy_score": 0.8, "moa": "PARP inhibitor"},
    ]
    out = _apply_therapy_fit_adjustment(
        drugs,
        {"status": "EVALUATED", "therapy_fit_modifier": 0.5, "risk_level": "HIGH"},
    )
    assert out[0]["final_score"] == pytest.approx(0.4)
    assert out[0]["therapy_fit_adjustment"]["modifier"] == 0.5


def test_apply_therapy_fit_evaluated_non_parp_unmodified():
    drugs = [{"name": "pembrolizumab", "efficacy_score": 0.6, "moa": "PD-1"}]
    out = _apply_therapy_fit_adjustment(
        drugs,
        {"status": "EVALUATED", "therapy_fit_modifier": 0.5, "risk_level": "HIGH"},
    )
    assert out[0]["final_score"] == 0.6


def test_extract_biomarkers_ovarian_adds_platinum_resistant_tag():
    ctx = {
        "disease": "ovarian_cancer",
        "germline_mutations": [],
        "tumor_context": {},
    }
    tags = scorer._extract_biomarkers(ctx)
    assert "Platinum_Resistant" in tags


def test_extract_biomarkers_breast_no_platinum_resistant_from_disease_branch():
    ctx = {
        "disease": "breast_cancer",
        "germline_mutations": [],
        "tumor_context": {},
    }
    tags = scorer._extract_biomarkers(ctx)
    assert "Platinum_Resistant" not in tags


def test_spe_score_patient_empty_expression_locked_gate():
    r = score_patient(expr=None, ccne1_amp=False, mbd4_silent=False)
    assert r.gate_status == "LOCKED_NO_EXPRESSION"
    assert r.tier == "UNSCORED"
