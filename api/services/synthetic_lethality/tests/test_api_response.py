"""
Hermetic contract tests for build_synthetic_lethality_api_dict.

No DepMap, ChEMBL, Evo2, or network I/O — pure dataclass → JSON shape.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from ..api_response import build_synthetic_lethality_api_dict
from ..models import (
    AIExplanation,
    DrugRecommendation,
    EssentialityLevel,
    GeneEssentialityScore,
    PathwayAnalysis,
    PathwayStatus,
    SyntheticLethalityResult,
)

SL_ENGINE = "sl_v3_five_layer_matrix_bridge:v4.3.1"


def _minimal_explanation() -> AIExplanation:
    return AIExplanation(
        audience="clinician",
        summary="s",
        full_explanation="full",
        key_points=["a"],
        generated_at=datetime(2026, 1, 15, 12, 0, 0),
        provider="template",
    )


def test_builder_emits_v3_wire_shape_and_engine():
    """Root keys, provenance.engine, evidence_matrix mirror, honest evo2_used."""
    em = {
        "rows": [
            {
                "axis": {"value": "parp_inhibitors"},
                "axis_label": "PARP inhibitors",
                "recommendation_tier": "Strong candidate dependency axis",
            }
        ],
        "combination_vulnerabilities": [],
    }
    drugs = [
        DrugRecommendation(
            drug_name="Olaparib",
            drug_class="PARP_inhibitor",
            target_pathway="HR",
            confidence=0.88,
            mechanism="PARP trap",
            fda_approved=True,
            evidence_tier="Mechanistic",
            rationale=["tier ok"],
            matrix_axis="parp_inhibitors",
        )
    ]
    scores = [
        GeneEssentialityScore(
            gene="PARTNER1",
            essentiality_score=0.9,
            essentiality_level=EssentialityLevel.HIGH,
            sequence_disruption=0.0,
            pathway_impact="DDR",
            functional_consequence="v3 partner",
            flags={"v3_engine": True, "evo2_used": False},
        )
    ]
    ep = [
        PathwayAnalysis(
            pathway_name="DDR backup",
            pathway_id="DDR",
            status=PathwayStatus.FUNCTIONAL,
            genes_affected=["PARTNER1"],
            disruption_score=0.5,
            description="SL partner context",
        )
    ]
    result = SyntheticLethalityResult(
        patient_id="PT-HERMETIC",
        disease="ovarian_cancer",
        synthetic_lethality_detected=True,
        double_hit_description="BRCA1 + context",
        essentiality_scores=scores,
        broken_pathways=[],
        essential_pathways=ep,
        recommended_drugs=drugs,
        suggested_therapy="Olaparib (PARP_inhibitor)",
        explanation=_minimal_explanation(),
        calculation_time_ms=42,
        evo2_used=False,
        provenance={
            "engine": SL_ENGINE,
            "ruo": True,
            "evidence_matrix": em,
            "evo2": {
                "evo2_used": False,
                "reason": "v3_synthetic_lethality_engine_does_not_call_Evo2_variant_scoring",
            },
        },
        gating={
            "primary_sl_gene": "BRCA1",
            "request_genes": ["BRCA1"],
            "matrix_axis_tiers": {"parp_inhibitors": "Strong candidate dependency axis"},
        },
    )

    d = build_synthetic_lethality_api_dict(result)

    assert d["patient_id"] == "PT-HERMETIC"
    assert d["disease"] == "ovarian_cancer"
    assert d["gating"]["primary_sl_gene"] == "BRCA1"
    assert "BRCA1" in d["gating"]["request_genes"]
    assert d["provenance"]["engine"] == SL_ENGINE
    assert d["provenance"]["evo2"]["evo2_used"] is False
    assert d["evidence_matrix"] is em
    assert d["provenance"]["evidence_matrix"] is em
    assert len(d["essentiality_scores"]) >= 1
    assert d["essentiality_scores"][0]["gene"] == "PARTNER1"
    assert d["essentiality_scores"][0]["flags"]["evo2_used"] is False
    assert len(d["essential_pathways"]) == 1
    assert len(d["recommended_drugs"]) == 1
    assert d["recommended_drugs"][0]["drug_name"] == "Olaparib"
    assert d["recommended_drugs"][0]["matrix_axis"] == "parp_inhibitors"
    assert d["synthetic_lethality_detected"] is True
    assert d["synthetic_lethality_detected"] == (len(d["recommended_drugs"]) > 0)
    assert d["evo2_used"] is False
    assert d["explanation"] is not None
    assert d["explanation"]["audience"] == "clinician"
    assert d["explanation"]["generated_at"] is not None


def test_builder_detection_false_when_no_gated_drugs():
    """synthetic_lethality_detected false + empty drugs is coherent on wire."""
    em = {"rows": [], "combination_vulnerabilities": []}
    result = SyntheticLethalityResult(
        patient_id=None,
        disease="ovarian_cancer",
        synthetic_lethality_detected=False,
        essentiality_scores=[
            GeneEssentialityScore(
                gene="X1",
                essentiality_score=0.7,
                essentiality_level=EssentialityLevel.MODERATE,
                sequence_disruption=0.0,
                pathway_impact="",
                functional_consequence="partner",
                flags={"v3_engine": True},
            )
        ],
        broken_pathways=[],
        essential_pathways=[],
        recommended_drugs=[],
        suggested_therapy=None,
        explanation=None,
        evo2_used=False,
        provenance={"engine": SL_ENGINE, "evidence_matrix": em},
        gating={"request_genes": ["BRCA2"], "primary_sl_gene": "BRCA2"},
    )
    d = build_synthetic_lethality_api_dict(result)
    assert d["synthetic_lethality_detected"] is False
    assert d["recommended_drugs"] == []
    assert d["synthetic_lethality_detected"] == (len(d["recommended_drugs"]) > 0)
    assert d["explanation"] is None
    assert "BRCA2" in d["gating"]["request_genes"]


def test_recommended_drugs_include_matrix_and_override_fields():
    drec = DrugRecommendation(
        drug_name="ComboDrug",
        drug_class="ATR",
        target_pathway="DDR",
        confidence=0.5,
        mechanism="m",
        matrix_axis="atr_wee1",
        override_reason="Combinatorial matrix override (test stub)",
    )
    result = SyntheticLethalityResult(
        recommended_drugs=[drec],
        synthetic_lethality_detected=True,
        provenance={"engine": SL_ENGINE, "evidence_matrix": {"rows": []}},
        gating={"request_genes": ["ATM"]},
    )
    d = build_synthetic_lethality_api_dict(result)
    row = d["recommended_drugs"][0]
    assert row["matrix_axis"] == "atr_wee1"
    assert row["override_reason"] is not None
    assert "approval_status" in row
    assert "clinical_context" in row
