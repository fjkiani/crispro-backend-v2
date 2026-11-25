"""
Integration tests for Synthetic Lethality Agent (v3 bridge contract).

Validates live v3-shaped payloads: multi-gene essentiality_scores, gating,
evidence_matrix in provenance, and detection aligned with post-gating drugs.
"""
import pytest

from .. import SyntheticLethalityAgent
from ..models import SyntheticLethalityRequest, MutationInput, SLOptions

SL_ENGINE = "sl_v3_five_layer_matrix_bridge:v4.3.1"


def _assert_v3_core(result, *, primary_gene: str):
    assert result is not None
    prov = result.provenance or {}
    assert prov.get("engine") == SL_ENGINE
    assert "evidence_matrix" in prov
    em = prov["evidence_matrix"]
    assert isinstance(em, dict)
    assert "rows" in em
    gating = result.gating or {}
    assert primary_gene in (gating.get("request_genes") or [])
    assert len(result.essentiality_scores) >= 1
    assert result.synthetic_lethality_detected == (len(result.recommended_drugs) > 0)
    assert isinstance(result.evo2_used, bool)
    # v3 merge may call Evo2 when patient mutations have GRCh38 coords; provenance must stay honest.
    if result.evo2_used:
        evo2 = (prov.get("evo2") or {})
        assert isinstance(evo2, dict)
        assert evo2.get("evo2_used") is True
    else:
        evo2 = prov.get("evo2")
        if isinstance(evo2, dict):
            assert evo2.get("evo2_used") is False


@pytest.mark.asyncio
async def test_agent_basic_functionality():
    """BRCA1 ovarian: v3 multi-partner essentiality, gating, matrix, detection ↔ drugs."""
    agent = SyntheticLethalityAgent()

    request = SyntheticLethalityRequest(
        disease="ovarian_cancer",
        mutations=[
            MutationInput(
                gene="BRCA1",
                hgvs_p="p.C61G",
                consequence="stop_gained",
                chrom="17",
                pos=43044295,
                ref="T",
                alt="G",
            )
        ],
        options=SLOptions(
            model_id="evo2_7b",
            include_explanations=False,
            explanation_audience="clinician",
        ),
    )

    result = await agent.analyze(request)

    assert result.disease == "ovarian_cancer"
    _assert_v3_core(result, primary_gene="BRCA1")
    assert result.calculation_time_ms > 0
    for s in result.essentiality_scores:
        assert 0.0 <= s.essentiality_score <= 1.0
    if len(result.recommended_drugs) >= 2:
        confs = [d.confidence for d in result.recommended_drugs]
        assert confs == sorted(confs, reverse=True)


@pytest.mark.asyncio
async def test_agent_multi_mutation():
    """MBD4 + TP53: primary_sl_gene resolves via DDR priority (MBD4); request_genes lists both."""
    agent = SyntheticLethalityAgent()

    request = SyntheticLethalityRequest(
        disease="ovarian_cancer",
        mutations=[
            MutationInput(
                gene="MBD4",
                hgvs_p="p.K403fs",
                consequence="frameshift_variant",
                chrom="3",
                pos=129247696,
                ref="A",
                alt="AA",
            ),
            MutationInput(
                gene="TP53",
                hgvs_p="p.R175H",
                consequence="missense_variant",
                chrom="17",
                pos=7673802,
                ref="G",
                alt="A",
            ),
        ],
        options=SLOptions(include_explanations=False),
    )

    result = await agent.analyze(request)

    gating = result.gating or {}
    req_genes = {g.upper() for g in (gating.get("request_genes") or [])}
    assert "MBD4" in req_genes
    assert "TP53" in req_genes
    assert (gating.get("primary_sl_gene") or "").upper() == "MBD4"
    assert len(result.essentiality_scores) >= 1
    _assert_v3_core(result, primary_gene="MBD4")


@pytest.mark.asyncio
async def test_pathway_mapping():
    """v3: essential_pathways + evidence_matrix carry mechanism context; broken_pathways may be empty."""
    agent = SyntheticLethalityAgent()

    request = SyntheticLethalityRequest(
        disease="ovarian_cancer",
        mutations=[
            MutationInput(
                gene="BRCA1",
                hgvs_p="p.C61G",
                consequence="stop_gained",
            )
        ],
        options=SLOptions(include_explanations=False),
    )

    result = await agent.analyze(request)

    _assert_v3_core(result, primary_gene="BRCA1")
    assert isinstance(result.essential_pathways, list)
    prov = result.provenance or {}
    rows = (prov.get("evidence_matrix") or {}).get("rows") or []
    assert isinstance(rows, list)


@pytest.mark.asyncio
async def test_drug_recommendations():
    """Post-gating: detection matches recommended_drugs; ordering by confidence when multiple."""
    agent = SyntheticLethalityAgent()

    request = SyntheticLethalityRequest(
        disease="ovarian_cancer",
        mutations=[
            MutationInput(
                gene="BRCA1",
                hgvs_p="p.C61G",
                consequence="stop_gained",
            )
        ],
        options=SLOptions(include_explanations=False),
    )

    result = await agent.analyze(request)

    assert result.synthetic_lethality_detected == (len(result.recommended_drugs) > 0)
    if result.synthetic_lethality_detected:
        assert len(result.recommended_drugs) > 0
        confs = [d.confidence for d in result.recommended_drugs]
        assert confs == sorted(confs, reverse=True)
    else:
        assert len(result.recommended_drugs) == 0


@pytest.mark.asyncio
async def test_error_handling():
    """Empty gene symbol should yield a structured error-style result, not crash."""
    agent = SyntheticLethalityAgent()

    request = SyntheticLethalityRequest(
        disease="ovarian_cancer",
        mutations=[
            MutationInput(
                gene="",
                hgvs_p="p.C61G",
            )
        ],
        options=SLOptions(include_explanations=False),
    )

    result = await agent.analyze(request)
    assert result is not None
