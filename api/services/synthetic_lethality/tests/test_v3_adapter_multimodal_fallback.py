"""
Unit tests for v3_adapter multimodal fallback translation (no live core/mm engines).

Asserts: empty core → multimodal provenance; no fabricated drugs on all-negative matrix;
fixed tier→confidence mapping; rs_features parse resilience.
"""
from __future__ import annotations

import pytest

from api.services.synthetic_lethality.models import MutationInput, SyntheticLethalityRequest
from api.services.synthetic_lethality.v3_adapter import (
    NEGATIVE_TIER,
    _parse_rs_features_for_multimodal,
    _translate_to_v2_single,
)


def _minimal_request(gene: str = "TP53") -> SyntheticLethalityRequest:
    return SyntheticLethalityRequest(
        mutations=[MutationInput(gene=gene, hgvs_p="R248Q")],
        disease="ovarian_cancer",
    )


def test_empty_core_positive_matrix_row_emits_drugs_multimodal_provenance():
    r_dict = {
        "sl_partners": [],
        "gene_drug_pairs": [],
        "core_sl_empty": True,
        "multimodal_fallback_reason": "empty_core_no_sl_partners_no_gene_drug_pairs",
        "multimodal_entrypoint": "run_multimodal_analysis",
        "evidence_matrix": {
            "rows": [
                {
                    "axis": "parp_inhibitors",
                    "axis_label": "PARP Inhibitors",
                    "mechanism": "Synthetic lethality context",
                    "recommendation_tier": "Strong candidate dependency axis",
                }
            ],
            "combination_vulnerabilities": [],
        },
    }
    req = _minimal_request()
    res = _translate_to_v2_single(r_dict, req, "TP53", "ovary", 1)

    assert res.provenance["source"] == "multimodal"
    assert res.provenance.get("fallback_reason") == "empty_core_no_sl_partners_no_gene_drug_pairs"
    assert res.provenance.get("multimodal_entrypoint") == "run_multimodal_analysis"
    assert res.provenance.get("ruo") is True
    assert len(res.recommended_drugs) == 1
    assert res.recommended_drugs[0].evidence_tier == "Consider"
    assert res.recommended_drugs[0].confidence == pytest.approx(0.74)
    assert res.recommended_drugs[0].matrix_axis == "parp_inhibitors"
    assert res.synthetic_lethality_detected is True


def test_negative_matrix_only_no_fabricated_rescue():
    r_dict = {
        "sl_partners": [],
        "gene_drug_pairs": [],
        "core_sl_empty": True,
        "multimodal_fallback_reason": "empty_core_no_sl_partners_no_gene_drug_pairs",
        "evidence_matrix": {
            "rows": [
                {
                    "axis": "parp_inhibitors",
                    "axis_label": "PARP",
                    "mechanism": "x",
                    "recommendation_tier": NEGATIVE_TIER,
                }
            ],
            "combination_vulnerabilities": [],
        },
    }
    req = _minimal_request()
    res = _translate_to_v2_single(r_dict, req, "TP53", "ovary", 1)
    assert res.recommended_drugs == []
    assert res.synthetic_lethality_detected is False


def test_core_nonempty_provenance_source_core_matrix_supplement_flag():
    r_dict = {
        "sl_partners": [{"gene": "BRCA2", "delta_dependency": 0.2, "pathway": ["HR"]}],
        "gene_drug_pairs": [],
        "core_sl_empty": False,
        "multimodal_fallback_reason": None,
        "evidence_matrix": {
            "rows": [
                {
                    "axis": "parp_inhibitors",
                    "axis_label": "PARP Inhibitors",
                    "mechanism": "HR",
                    "recommendation_tier": "Validated SL therapeutic lever",
                }
            ],
            "combination_vulnerabilities": [],
        },
    }
    req = _minimal_request()
    res = _translate_to_v2_single(r_dict, req, "TP53", "ovary", 1)
    assert res.provenance["source"] == "core"
    assert len(res.recommended_drugs) == 1
    assert res.provenance.get("multimodal_axis_supplement") is True


def test_parse_rs_features_invalid_type_returns_none():
    assert _parse_rs_features_for_multimodal({"ccne1_amplified": "not-a-bool"}) is None


def test_parse_rs_features_partial_valid():
    obj = _parse_rs_features_for_multimodal({"mbd4_lof": True})
    assert obj is not None
    assert getattr(obj, "mbd4_lof", None) is True


def _parp_pair() -> dict:
    return {
        "drug_name": "Olaparib",
        "drug_class": "parp_inhibitor",
        "external_evidence": {"primary_targets": ["PARP1"], "max_phase": 4},
    }


@pytest.mark.parametrize(
    "negative_tier",
    [
        "Negative",
        "Not supported negative",
        "not supported / negative",
        NEGATIVE_TIER,
    ],
)
def test_negative_matrix_tier_alias_blocks_parp_pair(negative_tier: str):
    """Hard-fail contract: negative axis (any canonical alias) must not emit mapped PARP drugs."""
    r_dict = {
        "sl_partners": [],
        "gene_drug_pairs": [_parp_pair()],
        "core_sl_empty": False,
        "multimodal_fallback_reason": None,
        "evidence_matrix": {
            "rows": [
                {
                    "axis": "parp_inhibitors",
                    "axis_label": "PARP",
                    "mechanism": "PARP trap",
                    "interpretation": "Not indicated for this context (matrix).",
                    "recommendation_tier": negative_tier,
                }
            ],
            "combination_vulnerabilities": [],
        },
    }
    req = _minimal_request()
    res = _translate_to_v2_single(r_dict, req, "TP53", "ovary", 1)
    assert res.recommended_drugs == [], (
        f"expected no drugs for tier={negative_tier!r}, got {[d.drug_name for d in res.recommended_drugs]}"
    )
    assert res.synthetic_lethality_detected is False


def test_negative_parp_axis_combinatorial_override_emits_drug():
    """Matrix-documented combinatorial positive tier overrides negative single-axis tier."""
    r_dict = {
        "sl_partners": [],
        "gene_drug_pairs": [_parp_pair()],
        "core_sl_empty": False,
        "evidence_matrix": {
            "rows": [
                {
                    "axis": "parp_inhibitors",
                    "axis_label": "PARP",
                    "mechanism": "PARP",
                    "interpretation": "Negative alone.",
                    "recommendation_tier": "Negative",
                }
            ],
            "combination_vulnerabilities": [
                {
                    "combined_tier": "Strong candidate dependency axis",
                    "pathway_b_targets": ["PARP"],
                    "rationale": "Matrix combo row allows PARP when B-target present.",
                }
            ],
        },
    }
    req = _minimal_request()
    res = _translate_to_v2_single(r_dict, req, "TP53", "ovary", 1)
    assert len(res.recommended_drugs) == 1
    assert res.recommended_drugs[0].drug_name == "Olaparib"
    assert res.recommended_drugs[0].override_reason is not None
