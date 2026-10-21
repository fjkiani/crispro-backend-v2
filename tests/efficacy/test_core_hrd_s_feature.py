"""
AOCS Strike 1 — Core-HRD weighted aggregation.

Proves passenger Fanconi / ATM VUSs cannot hijack patient-level max() when
``core_hrd_weighted_max`` is applied (0.5× peripheral discount).
"""
from __future__ import annotations

import asyncio

import pytest

from api.services.efficacy_orchestrator.s_feature_core_hrd import (
    aggregate_core_hrd_patient_score,
    apply_core_hrd_weights_to_seq_scores,
    gene_weight,
    is_core_hrd_s_feature,
    weighted_disruption,
)
from api.services.sae.constants import (
    CORE_HRD_GENES,
    NON_CORE_HRR_WEIGHT,
    S_FEATURE_CORE_HRD_WEIGHTED,
)
from api.services.sae.scoring import compute_essentiality_hrr
from api.services.efficacy_orchestrator.models import EfficacyRequest
from api.services.efficacy_orchestrator.helpers.drug_scoring_loop import (
    score_drugs_in_panel,
    _aocs_failed_feature_hard_mask,
)


class _FakeSeq:
    def __init__(self, gene: str, disruption: float):
        self.variant = {"gene": gene}
        self.sequence_disruption = disruption
        self.scoring_mode = "evo2"
        self.best_model = "evo2_1b"
        self.scoring_strategy = {"source": "test"}


def test_core_genes_weight_one():
    for g in CORE_HRD_GENES:
        assert gene_weight(g) == 1.0
        assert gene_weight(g.lower()) == 1.0


def test_peripheral_genes_half_weight():
    assert gene_weight("FANCA") == NON_CORE_HRR_WEIGHT
    assert gene_weight("ATM") == NON_CORE_HRR_WEIGHT
    assert gene_weight("CHEK2") == NON_CORE_HRR_WEIGHT


def test_passenger_fanca_cannot_hijack_over_brca1():
    """
    Classic AOCS failure mode: high-disruption Fanconi VUS + modest BRCA1 hit.
    Blunt max → FANCA wins. Core-HRD weighted max → BRCA1 wins.
    """
    variants = [
        {"gene": "FANCA", "sequence_disruption": 0.95},
        {"gene": "BRCA1", "sequence_disruption": 0.60},
    ]
    blunt = max(v["sequence_disruption"] for v in variants)
    assert blunt == 0.95  # passenger would have hijacked

    agg = aggregate_core_hrd_patient_score(variants)
    assert agg["feature"] == S_FEATURE_CORE_HRD_WEIGHTED
    assert agg["score_blunt_max"] == pytest.approx(0.95)
    # FANCA weighted = 0.95 * 0.5 = 0.475 < BRCA1 0.60
    assert agg["score"] == pytest.approx(0.60)
    assert agg["dominating_gene"] == "BRCA1"
    assert agg["dominating_weight"] == 1.0
    assert weighted_disruption("FANCA", 0.95) == pytest.approx(0.475)


def test_core_only_beats_peripheral_even_when_raw_higher():
    variants = [
        {"gene": "ATM", "sequence_disruption": 1.0},
        {"gene": "RAD51C", "sequence_disruption": 0.55},
    ]
    agg = aggregate_core_hrd_patient_score(variants)
    assert agg["dominating_gene"] == "RAD51C"
    assert agg["score"] == pytest.approx(0.55)


def test_apply_weights_mutates_seq_scores():
    scores = [_FakeSeq("FANCA", 0.90), _FakeSeq("BRCA2", 0.40)]
    out = apply_core_hrd_weights_to_seq_scores(scores)
    assert out[0].sequence_disruption == pytest.approx(0.45)
    assert out[1].sequence_disruption == pytest.approx(0.40)
    assert out[0].scoring_strategy["s_feature"] == S_FEATURE_CORE_HRD_WEIGHTED
    assert out[0].scoring_strategy["raw_sequence_disruption"] == pytest.approx(0.90)


def test_is_core_hrd_s_feature_aliases():
    assert is_core_hrd_s_feature("core_hrd_weighted_max")
    assert is_core_hrd_s_feature("core_hrd")
    assert not is_core_hrd_s_feature("aocs_max_hrr")


def test_core_hrd_not_hard_masked_as_failed_recipe():
    """Strike-1 candidate must NOT be treated as the failed max-HRR recipe."""
    req = EfficacyRequest(
        mutations=[{"gene": "BRCA1", "hgvs_p": "p.R71G"}],
        disease="ovarian_cancer_hgs",
        options={"s_feature": S_FEATURE_CORE_HRD_WEIGHTED},
    )
    assert _aocs_failed_feature_hard_mask(req, [_FakeSeq("BRCA1", 0.5)]) is False


def test_essentiality_hrr_core_and_peripheral_membership():
    """Core-only and mixed profiles still return a finite essentiality score."""
    core_only = compute_essentiality_hrr({"essentiality": 0.8}, genes=["BRCA1"])
    periph_only = compute_essentiality_hrr({"essentiality": 0.8}, genes=["ATM"])
    none = compute_essentiality_hrr({"essentiality": 0.8}, genes=["TP53"])
    assert core_only == pytest.approx(0.8)
    assert periph_only == pytest.approx(0.8)  # single-gene weight cancels in mean
    assert none == 0.0
    mixed = compute_essentiality_hrr({"essentiality": 0.8}, genes=["BRCA1", "ATM", "FANCA"])
    assert mixed == pytest.approx(0.8)


def test_live_path_applies_core_hrd_when_option_set():
    """score_drugs_in_panel must scale Fanconi disruption when s_feature opted in."""
    from tests.efficacy.test_aocs_s_quarantine import RecordingDrugScorer, _panel

    scorer = RecordingDrugScorer()
    req = EfficacyRequest(
        mutations=[{"gene": "FANCA"}],
        disease="ovarian_cancer_hgs",
        options={"s_feature": S_FEATURE_CORE_HRD_WEIGHTED},
        ablation_mode="SPE",
    )
    seq = [_FakeSeq("FANCA", 0.90)]
    asyncio.get_event_loop().run_until_complete(
        score_drugs_in_panel(
            drug_scorer=scorer,
            panel=_panel(),
            seq_scores=seq,
            pathway_scores={"ddr": 0.003},
            evidence_results=[None, None],
            clinvar_result=None,
            insights=None,
            confidence_config={},
            panel_disease="ovarian_cancer_hgs",
            request=req,
            sl_result=None,
            cohort_signals=None,
            fast_mode=True,
        )
    )
    assert scorer.calls, "expected drug scorer calls"
    assert scorer.calls[0]["s_seq"] == pytest.approx(0.45)
