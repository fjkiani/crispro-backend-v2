"""SL v3 Evo2 Gate-1 anchor tests (RUO).

Covers:
  - C1 BRCA1 C61G vs C2 BRCA1 E1038G same-gene separation
  - C4 AK MBD4 frameshift vs C5 MBD4 E346K benign missense
  - DISABLE_EVO2=true skips Modal / _score_variant_multi_core
  - AK MBD4 keeps parp_inhibitors negative after Gate 1 pass
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import pytest

from api.services.synthetic_lethality import (
    MutationInput,
    SLOptions,
    SyntheticLethalityAgent,
    SyntheticLethalityRequest,
)
from api.services.synthetic_lethality.models import EssentialityLevel, GeneEssentialityScore
from api.services.synthetic_lethality.v3_contract.merge import (
    ANCHOR_GATE_SUPPRESSED,
    ANCHOR_GATE_UNAVAILABLE,
    evaluate_anchor_gate,
    variant_passes_anchor_gate,
)


def _score(
    gene: str,
    *,
    nats: Optional[float],
    band: Optional[str],
    evo2_called: bool,
    truncation: bool = False,
    frameshift: bool = False,
    splice: bool = False,
    evo2_disabled: bool = False,
    essentiality: float = 0.4,
) -> GeneEssentialityScore:
    flags: Dict[str, Any] = {
        "evo2_called": evo2_called,
        "truncation": truncation,
        "frameshift": frameshift,
        "splice": splice,
        "evo2_disabled": evo2_disabled,
    }
    if nats is not None:
        flags["evo2_delta_nats"] = nats
    if band is not None:
        flags["evo2_disruption_band"] = band
    return GeneEssentialityScore(
        gene=gene,
        essentiality_score=essentiality,
        essentiality_level=EssentialityLevel.HIGH if essentiality >= 0.7 else EssentialityLevel.LOW,
        sequence_disruption=0.9 if (nats or 0) >= 12 else 0.05,
        pathway_impact="",
        functional_consequence="",
        flags=flags,
        evo2_raw_delta=0.0,
        evo2_window_used=4096 if evo2_called else 0,
        confidence=0.8,
    )


def test_gate1_c1_passes_c2_fails():
    c1 = MutationInput(gene="BRCA1", hgvs_p="p.C61G", consequence="missense_variant")
    c2 = MutationInput(gene="BRCA1", hgvs_p="p.E1038G", consequence="missense_variant")
    s1 = _score("BRCA1", nats=71.1, band="HIGH_CONFIDENCE", evo2_called=True, essentiality=0.989)
    s2 = _score("BRCA1", nats=0.61, band="LOW_OR_BENIGN_RANGE", evo2_called=True, essentiality=0.375)
    assert variant_passes_anchor_gate(c1, s1, evo2_disabled=False) is True
    assert variant_passes_anchor_gate(c2, s2, evo2_disabled=False) is False


def test_gate1_c4_lof_passes_c5_benign_fails():
    c4 = MutationInput(gene="MBD4", hgvs_c="c.1293delA", consequence="frameshift_variant")
    c5 = MutationInput(gene="MBD4", hgvs_p="p.E346K", consequence="missense_variant")
    s4 = _score("MBD4", nats=62.7, band="HIGH_CONFIDENCE", evo2_called=True, frameshift=True, truncation=True)
    s5 = _score("MBD4", nats=0.0, band="LOW_OR_BENIGN_RANGE", evo2_called=True)
    assert variant_passes_anchor_gate(c4, s4, evo2_disabled=False) is True
    assert variant_passes_anchor_gate(c5, s5, evo2_disabled=False) is False
    req = SyntheticLethalityRequest(mutations=[c5], disease="ovarian")
    gate = evaluate_anchor_gate(req, [s5], evo2_disabled=False)
    assert gate["anchor_gate"] == ANCHOR_GATE_SUPPRESSED
    assert "MBD4" in gate["suppressed_genes"]


def test_gate1_evo2_receipt_not_ok_not_in_suppressed_genes():
    mut = MutationInput(gene="TP53", hgvs_p="p.R273H", consequence="missense_variant")
    s = GeneEssentialityScore(
        gene="TP53",
        essentiality_score=0.35,
        essentiality_level=EssentialityLevel.LOW,
        sequence_disruption=0.0,
        pathway_impact="",
        functional_consequence="",
        flags={
            "evo2_called": False,
            "evo2_receipt": {"ok": False, "engine": "evo_in_process"},
        },
        evo2_raw_delta=0.0,
        evo2_window_used=0,
        confidence=0.5,
    )
    req = SyntheticLethalityRequest(mutations=[mut], disease="ovarian")
    gate = evaluate_anchor_gate(req, [s], evo2_disabled=False)
    suppressed = list(gate.get("suppressed_genes") or [])
    not_assessable = list(gate.get("not_assessable_genes") or [])
    assert len(not_assessable) >= 1
    assert "TP53" in not_assessable
    assert "TP53" not in suppressed
    assert gate["anchor_gate"] == ANCHOR_GATE_UNAVAILABLE
    assert gate["anchor_gate"] != ANCHOR_GATE_SUPPRESSED


@pytest.mark.asyncio
async def test_agent_evo2_unreachable_not_benign_suppressed_label():
    agent = SyntheticLethalityAgent()
    mut = MutationInput(
        gene="TP53",
        hgvs_p="p.R273H",
        consequence="missense_variant",
        chrom="17",
        pos=7675088,
        ref="C",
        alt="T",
    )
    fake = GeneEssentialityScore(
        gene="TP53",
        essentiality_score=0.35,
        essentiality_level=EssentialityLevel.LOW,
        sequence_disruption=0.0,
        pathway_impact="",
        functional_consequence="",
        flags={
            "evo2_called": False,
            "evo2_receipt": {"ok": False, "engine": "evo_in_process"},
        },
        evo2_raw_delta=0.0,
        evo2_window_used=0,
        confidence=0.5,
    )

    async def _fake_score(self, mutation, disease, model_id=None):
        return fake

    with patch(
        "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
        new=_fake_score,
    ):
        result = await agent.analyze(_req([mut]))
    gating = result.gating or {}
    suppressed = list(gating.get("suppressed_genes") or [])
    not_assessable = list(gating.get("not_assessable_genes") or [])
    assert len(not_assessable) >= 1
    assert "TP53" in not_assessable
    assert "TP53" not in suppressed
    assert gating.get("anchor_gate") == ANCHOR_GATE_UNAVAILABLE
    assert gating.get("anchor_gate") != ANCHOR_GATE_SUPPRESSED
    assert result.synthetic_lethality_detected is False
    assert result.evo2_used is False


def test_gate1_evo2_off_missense_fails_lof_passes():
    missense = MutationInput(gene="BRCA1", hgvs_p="p.C61G", consequence="missense_variant")
    lof = MutationInput(gene="MBD4", consequence="frameshift_variant")
    s_m = _score("BRCA1", nats=None, band=None, evo2_called=False, evo2_disabled=True)
    s_l = _score("MBD4", nats=None, band=None, evo2_called=False, frameshift=True, truncation=True, evo2_disabled=True)
    assert variant_passes_anchor_gate(missense, s_m, evo2_disabled=True) is False
    assert variant_passes_anchor_gate(lof, s_l, evo2_disabled=True) is True


@pytest.mark.asyncio
async def test_disable_evo2_skips_core_and_sets_flags(monkeypatch):
    monkeypatch.setenv("DISABLE_EVO2", "true")
    from api.services.synthetic_lethality.essentiality_scorer import EssentialityScorer

    called = {"n": 0}

    async def _boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("Modal/_score_variant_multi_core must not run when DISABLE_EVO2=true")

    scorer = EssentialityScorer(api_base="http://127.0.0.1:8000")
    mut = MutationInput(
        gene="BRCA1",
        hgvs_p="p.C61G",
        consequence="missense_variant",
        chrom="17",
        pos=43106487,
        ref="A",
        alt="C",
    )
    with patch("api.routers.evo._score_variant_multi_core", new=_boom):
        out = await scorer.score(mut, "ovarian", model_id="evo2_7b")
    assert called["n"] == 0
    assert out.flags.get("evo2_called") is False
    assert out.flags.get("evo2_disabled") is True
    rec = out.flags.get("evo2_receipt") or {}
    assert rec.get("reason") == "evo2_disabled"
    assert rec.get("engine") == "evo_disabled"


def _req(mutations, disease="ovarian"):
    return SyntheticLethalityRequest(
        mutations=mutations,
        disease=disease,
        options=SLOptions(model_id="evo2_7b", include_explanations=False, resolve_hgvs_to_grch38=False),
    )


@pytest.fixture(autouse=True)
def _enable_evo2_unless_test_disables_it(monkeypatch, request):
    if request.node.name == "test_disable_evo2_skips_core_and_sets_flags":
        return
    monkeypatch.delenv("DISABLE_EVO2", raising=False)
    monkeypatch.setenv("DISABLE_EVO2", "false")


@pytest.mark.asyncio
async def test_agent_c2_benign_brca1_suppresses_drugs():
    agent = SyntheticLethalityAgent()
    mut = MutationInput(
        gene="BRCA1",
        hgvs_p="p.E1038G",
        consequence="missense_variant",
        chrom="17",
        pos=43092418,
        ref="T",
        alt="C",
    )
    fake = _score("BRCA1", nats=0.6055, band="LOW_OR_BENIGN_RANGE", evo2_called=True, essentiality=0.375)

    async def _fake_score(self, mutation, disease, model_id=None):
        return fake

    with patch(
        "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
        new=_fake_score,
    ):
        result = await agent.analyze(_req([mut]))
    assert result.synthetic_lethality_detected is False
    assert result.recommended_drugs == []
    assert (result.provenance or {}).get("anchor_gate") == ANCHOR_GATE_SUPPRESSED
    assert "BRCA1" in ((result.provenance or {}).get("suppressed_genes") or [])


@pytest.mark.asyncio
async def test_agent_c5_benign_mbd4_does_not_emit_cytidine():
    agent = SyntheticLethalityAgent()
    mut = MutationInput(
        gene="MBD4",
        hgvs_p="p.E346K",
        consequence="missense_variant",
        chrom="3",
        pos=129436608,
        ref="C",
        alt="T",
    )
    fake = _score("MBD4", nats=0.0, band="LOW_OR_BENIGN_RANGE", evo2_called=True, essentiality=0.35)

    async def _fake_score(self, mutation, disease, model_id=None):
        return fake

    with patch(
        "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
        new=_fake_score,
    ):
        result = await agent.analyze(_req([mut]))
    assert result.synthetic_lethality_detected is False
    assert result.recommended_drugs == []
    names = " ".join(d.drug_name.lower() for d in (result.recommended_drugs or []))
    assert "cytidine" not in names
    assert (result.provenance or {}).get("anchor_gate") == ANCHOR_GATE_SUPPRESSED


@pytest.mark.asyncio
async def test_agent_c1_pathogenic_brca1_surfaces_parp_behind_gate1():
    os.environ["DEPMAP_ALLOW_RUNTIME_DOWNLOAD"] = "false"
    agent = SyntheticLethalityAgent()
    mut = MutationInput(
        gene="BRCA1",
        hgvs_p="p.C61G",
        consequence="missense_variant",
        chrom="17",
        pos=43106487,
        ref="A",
        alt="C",
    )
    fake = _score("BRCA1", nats=71.096, band="HIGH_CONFIDENCE", evo2_called=True, essentiality=0.989)

    async def _fake_score(self, mutation, disease, model_id=None):
        fake.flags["evo2_receipt"] = {"ok": True, "response": {"min_delta": -0.01, "total_delta_nats": 71.096}}
        return fake

    with patch(
        "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
        new=_fake_score,
    ):
        result = await agent.analyze(_req([mut]))
    assert (result.provenance or {}).get("anchor_gate") != ANCHOR_GATE_SUPPRESSED
    assert result.synthetic_lethality_detected is True
    assert len(result.recommended_drugs or []) >= 1
    blob = " ".join(
        f"{d.drug_name} {d.drug_class} {d.matrix_axis}".lower() for d in result.recommended_drugs
    )
    assert "parp" in blob
    em = ((result.provenance or {}).get("evidence_matrix") or {})
    parp = [r for r in (em.get("rows") or []) if "parp" in str(r.get("axis") or r.get("axis_key") or "").lower()]
    assert parp, "PARP row missing from evidence matrix"
    assert parp[0].get("recommendation_tier") != "Not supported / negative"


@pytest.mark.asyncio
async def test_agent_c4_ak_keeps_parp_negative_and_cytidine():
    os.environ["DEPMAP_ALLOW_RUNTIME_DOWNLOAD"] = "false"
    agent = SyntheticLethalityAgent()
    muts = [
        MutationInput(gene="MBD4", hgvs_c="c.1293delA", consequence="frameshift_variant", chrom="3", pos=129433949, ref="AT", alt="A"),
        MutationInput(gene="TP53", hgvs_p="p.R175H", consequence="missense_variant", chrom="17", pos=7675088, ref="C", alt="T"),
        MutationInput(gene="PDGFRA", hgvs_p="p.S755P", consequence="missense_variant", chrom="4", pos=54280422, ref="T", alt="C"),
    ]
    scores = {
        "MBD4": _score("MBD4", nats=62.709, band="HIGH_CONFIDENCE", evo2_called=True, frameshift=True, truncation=True, essentiality=0.988),
        "TP53": _score("TP53", nats=12.193, band="HIGH_CONFIDENCE", evo2_called=True, essentiality=0.806),
        "PDGFRA": _score("PDGFRA", nats=8.342, band="MODERATE_PROVISIONAL", evo2_called=True, essentiality=0.686),
    }

    async def _fake_score(self, mutation, disease, model_id=None):
        s = scores[mutation.gene]
        s.flags["evo2_receipt"] = {"ok": True, "response": {"min_delta": -0.01}}
        return s

    with patch(
        "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
        new=_fake_score,
    ):
        result = await agent.analyze(_req(muts))
    assert result.synthetic_lethality_detected is True
    names = [d.drug_name for d in (result.recommended_drugs or [])]
    assert any("cytidine" in n.lower() or "gemcitabine" in n.lower() for n in names)
    assert not any("parp" in n.lower() or "olaparib" in n.lower() for n in names)
    em = ((result.provenance or {}).get("evidence_matrix") or {})
    parp = [r for r in (em.get("rows") or []) if "parp" in str(r.get("axis") or r.get("axis_key") or "").lower()]
    assert parp
    assert parp[0].get("recommendation_tier") == "Not supported / negative"


@pytest.fixture
def _cold_empty_depmap_dir(tmp_path, monkeypatch):
    """Redirect DepMap cache to an empty dir and drop any in-memory DataStore load."""
    from api.services.synthetic_lethality.v3.core import config as sl_config
    from api.services.synthetic_lethality.v3.core.orchestrator import DataStore

    empty = tmp_path / "empty_depmap"
    empty.mkdir()
    monkeypatch.setenv("DEPMAP_ALLOW_RUNTIME_DOWNLOAD", "false")
    monkeypatch.setenv("DEPMAP_CACHE_DIR", str(empty))
    sl_config.get_settings.cache_clear()
    DataStore._reset_memory()
    httpx_calls = {"n": 0}

    def _no_httpx(*_a, **_k):
        httpx_calls["n"] += 1
        raise AssertionError("httpx.get must not run on cold empty DepMap cache")

    monkeypatch.setattr("httpx.get", _no_httpx)
    monkeypatch.setattr(
        "api.services.synthetic_lethality.v3.data.depmap_loader.httpx.get",
        _no_httpx,
    )
    yield httpx_calls
    DataStore._reset_memory()
    sl_config.get_settings.cache_clear()


def _assert_evo2_7b_scores(result, genes):
    scores = list(result.essentiality_scores or [])
    assert scores, "expected evo2_7b patient scores on the wire"
    by_gene = {str(s.gene).upper(): s for s in scores}
    for gene in genes:
        s = by_gene.get(gene.upper())
        assert s is not None, f"missing evo2 score for {gene}"
        flags = s.flags or {}
        assert flags.get("evo2_called") is True
        assert flags.get("evo2_delta_nats") is not None


@pytest.mark.asyncio
async def test_cold_empty_depmap_ak_keeps_evo2_and_cytidine(_cold_empty_depmap_dir):
    agent = SyntheticLethalityAgent()
    muts = [
        MutationInput(gene="MBD4", hgvs_c="c.1293delA", consequence="frameshift_variant", chrom="3", pos=129433949, ref="AT", alt="A"),
        MutationInput(gene="TP53", hgvs_p="p.R175H", consequence="missense_variant", chrom="17", pos=7675088, ref="C", alt="T"),
        MutationInput(gene="PDGFRA", hgvs_p="p.S755P", consequence="missense_variant", chrom="4", pos=54280422, ref="T", alt="C"),
    ]
    scores = {
        "MBD4": _score("MBD4", nats=62.709, band="HIGH_CONFIDENCE", evo2_called=True, frameshift=True, truncation=True, essentiality=0.988),
        "TP53": _score("TP53", nats=12.193, band="HIGH_CONFIDENCE", evo2_called=True, essentiality=0.806),
        "PDGFRA": _score("PDGFRA", nats=8.342, band="MODERATE_PROVISIONAL", evo2_called=True, essentiality=0.686),
    }

    async def _fake_score(self, mutation, disease, model_id=None):
        s = scores[mutation.gene]
        s.flags["evo2_receipt"] = {"ok": True, "response": {"min_delta": -0.01}}
        s.flags["model_id"] = "evo2_7b"
        return s

    with patch(
        "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
        new=_fake_score,
    ):
        result = await agent.analyze(_req(muts))
    assert _cold_empty_depmap_dir["n"] == 0
    assert result.synthetic_lethality_detected is True
    _assert_evo2_7b_scores(result, ["MBD4", "TP53", "PDGFRA"])
    names = [d.drug_name for d in (result.recommended_drugs or [])]
    assert any("cytidine" in n.lower() or "gemcitabine" in n.lower() for n in names)
    assert not any("parp" in n.lower() or "olaparib" in n.lower() for n in names)
    em = ((result.provenance or {}).get("evidence_matrix") or {})
    parp = [r for r in (em.get("rows") or []) if "parp" in str(r.get("axis") or r.get("axis_key") or "").lower()]
    assert parp
    assert parp[0].get("recommendation_tier") == "Not supported / negative"
    assert (result.provenance or {}).get("depmap_status") == (
        "cache_missing_evo2_and_curated_receipts_active"
    )


@pytest.mark.asyncio
async def test_cold_empty_depmap_benign_brca1_and_mbd4_still_suppressed(_cold_empty_depmap_dir):
    agent = SyntheticLethalityAgent()
    cases = [
        (
            MutationInput(
                gene="BRCA1",
                hgvs_p="p.E1038G",
                consequence="missense_variant",
                chrom="17",
                pos=43092418,
                ref="T",
                alt="C",
            ),
            _score("BRCA1", nats=0.6055, band="LOW_OR_BENIGN_RANGE", evo2_called=True, essentiality=0.375),
        ),
        (
            MutationInput(
                gene="MBD4",
                hgvs_p="p.E346K",
                consequence="missense_variant",
                chrom="3",
                pos=129436608,
                ref="C",
                alt="T",
            ),
            _score("MBD4", nats=0.0, band="LOW_OR_BENIGN_RANGE", evo2_called=True, essentiality=0.35),
        ),
    ]

    for mut, fake in cases:
        async def _fake_score(self, mutation, disease, model_id=None, _fake=fake):
            return _fake

        with patch(
            "api.services.synthetic_lethality.essentiality_scorer.EssentialityScorer.score",
            new=_fake_score,
        ):
            result = await agent.analyze(_req([mut]))
        assert result.synthetic_lethality_detected is False
        assert result.recommended_drugs == []
        assert (result.provenance or {}).get("anchor_gate") == ANCHOR_GATE_SUPPRESSED
    assert _cold_empty_depmap_dir["n"] == 0
