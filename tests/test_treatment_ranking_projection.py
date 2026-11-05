"""
Treatment-ranking projection — source-fact and product-policy tests.

SOURCE FACT tests assert existing subsystem behavior.
PRODUCT POLICY tests assert Projection Contract v1 decisions.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List

import pytest

from api.services.ayesha_fit.treatment_ranking.mbd4_hierarchy import (
    build_atr_wee1_manuscript_axis,
    is_mbd4_context,
)
from api.services.ayesha_fit.treatment_ranking.policies import (
    REASON_FAIL_EXPOSURE,
    REASON_QUARANTINE,
    REASON_SCORE_FLOOR,
    REASON_STATIC_PANEL_NO_RECEIPT,
    REASON_WATCH_HISTORICAL,
    evaluate_product_hard_block,
)
from api.services.ayesha_fit.treatment_ranking.projection import build_treatment_ranking
from api.services.ayesha_fit.treatment_ranking.registry import (
    has_structured_manifest,
    resolve_registry_candidate,
)
from api.services.therapy_fit.feasibility_gate import (
    build_display_card,
    compute_feasibility,
    enforce_quarantine_override,
)
from api.services.therapy_fit.scoring import CandidateScorer


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def ivermectin_registry() -> Dict[str, Any]:
    cand = resolve_registry_candidate("ivermectin")
    assert cand is not None
    return copy.deepcopy(cand)


@pytest.fixture
def metformin_registry() -> Dict[str, Any]:
    cand = resolve_registry_candidate("metformin")
    assert cand is not None
    return copy.deepcopy(cand)


@pytest.fixture
def mbd4_sl_payload() -> Dict[str, Any]:
    return {
        "recommended_drugs": [
            {
                "drug_name": "Cytidine Analogs (gemcitabine, cytarabine)",
                "confidence": 0.88,
                "evidence_tier": "Supported",
            },
            {
                "drug_name": "PARP Inhibitors (olaparib, niraparib, talazoparib, rucaparib)",
                "confidence": 0.56,
                "evidence_tier": "Mechanistic",
            },
            {
                "drug_name": "Immunotherapy / Checkpoint Inhibitors (PD-1/PD-L1)",
                "confidence": 0.56,
                "evidence_tier": "Mechanistic",
            },
        ],
        "gating": {
            "primary_sl_gene": "MBD4",
            "matrix_axis_tiers": {
                "cytidine_analogs": "Validated SL therapeutic lever",
                "parp_inhibitors": "Mechanistic candidate only",
                "atr_wee1": "Not supported / negative",
                "immunotherapy": "Mechanistic candidate only",
            },
        },
        "provenance": {
            "primary_sl_gene": "MBD4",
            "evidence_matrix": {
                "query_gene": "MBD4",
                "rows": [
                    {
                        "axis": "atr_wee1",
                        "axis_label": "ATR / WEE1 Inhibitors",
                        "recommendation_tier": "Not supported / negative",
                    }
                ],
            },
        },
    }


@pytest.fixture
def panel_efficacy_drugs() -> List[Dict[str, Any]]:
    return [
        {
            "name": "ivermectin",
            "efficacy_score": 0.12,
            "confidence": 0.53,
            "evidence_tier": "insufficient",
            "citations_count": 0,
            "badges": [],
            "path_pct": 0.0,
        },
        {
            "name": "paclitaxel",
            "efficacy_score": 0.25,
            "confidence": 0.55,
            "evidence_tier": "insufficient",
            "citations_count": 0,
            "badges": ["PathwayAligned"],
            "path_pct": 0.35,
        },
        {
            "name": "metformin",
            "efficacy_score": 0.2,
            "confidence": 0.5,
            "evidence_tier": "insufficient",
            "citations_count": 0,
            "badges": [],
            "path_pct": 0.0,
        },
    ]


# ===========================================================================
# SOURCE FACT tests
# ===========================================================================


class TestSourceFacts:
    @pytest.mark.asyncio
    async def test_candidate_scorer_discards_fail_exposure(self, ivermectin_registry):
        """SOURCE FACT: CandidateScorer discards FAIL_EXPOSURE_MISMATCH."""
        scorer = CandidateScorer()
        feas = compute_feasibility(ivermectin_registry)
        assert feas.get("verdict") == "FAIL_EXPOSURE_MISMATCH"
        result = await scorer.score(ivermectin_registry, context={"tumor_context": {}})
        assert result.final_score == 0.0
        assert result.safety_flag == "DISCARD"
        gates = result.gates_fired or []
        assert any(g.verdict == "QUARANTINE" for g in gates)

    @pytest.mark.asyncio
    async def test_candidate_scorer_discards_score_floor_zero(self):
        """SOURCE FACT: score_floor == 0 triggers therapy-fit discard."""
        cand = {
            "drug_name": "floor_zero_test",
            "kill_chain_action": "WATCH",
            "score_floor": 0,
            "feasibility_gate": {
                "ic50_um": 1.0,
                "cmax_um": 100.0,
                "plasma_protein_binding": 0.0,
                "free_cmax_um": 100.0,
            },
        }
        assert compute_feasibility(cand).get("verdict") == "PASS"
        result = await CandidateScorer().score(cand, context={})
        assert result.final_score == 0.0
        assert result.safety_flag == "DISCARD"
        assert any(g.gate_name == "SCORE_FLOOR_OVERRIDE" for g in (result.gates_fired or []))

    def test_display_card_is_not_treatment_ranking_contract(self, ivermectin_registry):
        """SOURCE FACT: build_display_card is a display contract."""
        feas = compute_feasibility(ivermectin_registry)
        card = build_display_card(ivermectin_registry, feas)
        assert card.get("show_combined_score") is False

    def test_watch_historical_not_quarantine_in_override(self):
        """SOURCE FACT: WATCH_HISTORICAL alone is not quarantined in override."""
        cand = {
            "drug_name": "hist_only",
            "kill_chain_action": "WATCH_HISTORICAL",
            "score_floor": None,
        }
        out = enforce_quarantine_override(cand, override_requested=False)
        assert out.get("authorization_type") == "not_required"
        assert "not quarantined" in (out.get("reason") or "").lower()

    def test_pathway_aligned_is_relevance_not_evidence_receipt(self, panel_efficacy_drugs):
        """SOURCE FACT: PathwayAligned on paclitaxel is relevance, not receipt."""
        tax = next(d for d in panel_efficacy_drugs if d["name"] == "paclitaxel")
        assert "PathwayAligned" in tax["badges"]
        assert tax["citations_count"] == 0
        assert tax["evidence_tier"] == "insufficient"

    def test_efficacy_list_independent_of_scorer(self, panel_efficacy_drugs):
        """SOURCE FACT: efficacy list can contain quarantined registry drugs."""
        names = {d["name"] for d in panel_efficacy_drugs}
        assert "ivermectin" in names


# ===========================================================================
# PRODUCT POLICY tests
# ===========================================================================


class TestProductPolicies:
    def test_hard_block_fail_exposure_score_floor_quarantine(self, ivermectin_registry):
        """PRODUCT POLICY: FAIL_EXPOSURE / score_floor / QUARANTINE → exclude."""
        block = evaluate_product_hard_block(ivermectin_registry)
        assert block is not None
        # Ivermectin has all three; first matching wins (exposure)
        assert block[0] in {REASON_FAIL_EXPOSURE, REASON_SCORE_FLOOR, REASON_QUARANTINE}

        floor_only = {
            "drug_name": "x",
            "kill_chain_action": "WATCH",
            "score_floor": 0,
            "feasibility_gate": {
                "ic50_um": 1.0,
                "free_cmax_um": 10.0,
                "cmax_um": 10.0,
                "plasma_protein_binding": 0.0,
            },
        }
        assert evaluate_product_hard_block(floor_only)[0] == REASON_SCORE_FLOOR

        quar_only = {
            "drug_name": "y",
            "kill_chain_action": "QUARANTINE",
            "score_floor": None,
        }
        assert evaluate_product_hard_block(quar_only)[0] == REASON_QUARANTINE

    def test_watch_historical_contextual_not_hard_exclude(self, monkeypatch):
        """PRODUCT POLICY: WATCH_HISTORICAL → contextual warning, not hard-exclude."""
        cand = {
            "drug_name": "hist_drug",
            "name": "Hist Drug",
            "kill_chain_action": "WATCH_HISTORICAL",
            "score_floor": None,
            "evidence_manifest": {"pubmed_ids": ["1"], "trial_registry_ids": []},
        }
        assert evaluate_product_hard_block(cand) is None

        def _resolve(name, index=None):
            if "hist" in (name or "").lower():
                return cand
            return resolve_registry_candidate(name, index)

        monkeypatch.setattr(
            "api.services.ayesha_fit.treatment_ranking.projection.resolve_registry_candidate",
            _resolve,
        )
        proj = build_treatment_ranking(
            efficacy_drugs=[{"name": "hist_drug", "efficacy_score": 0.1, "confidence": 0.4}],
            sl_payload=None,
            profile={},
            include_excluded_details=True,
        )
        assert not any(
            (e.get("object") == "hist_drug" and e.get("reason_code") in {
                REASON_FAIL_EXPOSURE, REASON_SCORE_FLOOR, REASON_QUARANTINE
            })
            for e in proj.get("excluded_details") or []
        )
        ctx = [c for c in proj["contextual"] if c.get("drug_name") in ("hist_drug", "Hist Drug")]
        assert len(ctx) == 1
        assert ctx[0]["warning"] == "historical_warning"
        assert ctx[0]["reason_code"] == REASON_WATCH_HISTORICAL

    def test_static_panel_plus_pathway_not_recommended(self, panel_efficacy_drugs, mbd4_sl_payload):
        """PRODUCT POLICY: panel + PathwayAligned ↛ recommended individual."""
        proj = build_treatment_ranking(
            efficacy_drugs=panel_efficacy_drugs,
            sl_payload=mbd4_sl_payload,
            profile={"mutations": [{"gene": "MBD4"}]},
        )
        individual_recs = [
            r for r in proj["recommended"] if r.get("display_kind") == "individual_drug"
        ]
        assert individual_recs == []
        assert any(
            "paclitaxel" in str(proj["excluded_summary"]["counts_by_reason"])
            or proj["excluded_summary"]["counts_by_reason"].get(REASON_STATIC_PANEL_NO_RECEIPT, 0) >= 1
            for _ in [0]
        )

    def test_registry_manifest_alone_not_recommended(self, metformin_registry):
        """PRODUCT POLICY: structured manifest → contextual only."""
        assert has_structured_manifest(metformin_registry)
        proj = build_treatment_ranking(
            efficacy_drugs=[{"name": "metformin", "efficacy_score": 0.2, "confidence": 0.5}],
            sl_payload=None,
            profile={},
        )
        assert not any(
            (r.get("drug_name") or "").lower().startswith("metformin")
            for r in proj["recommended"]
        )
        assert any(
            "metformin" in (c.get("drug_name") or "").lower() for c in proj["contextual"]
        )

    def test_sl_supported_class_recommended_no_expansion(self, mbd4_sl_payload):
        """PRODUCT POLICY: SL Supported → class-level recommended; no member drugs."""
        proj = build_treatment_ranking(
            efficacy_drugs=[],
            sl_payload=mbd4_sl_payload,
            profile={"mutations": [{"gene": "MBD4"}]},
        )
        assert len(proj["recommended"]) == 1
        rec = proj["recommended"][0]
        assert rec["display_kind"] == "therapy_class"
        assert "Cytidine" in rec["drug_name"]
        assert rec["claim_level"] == "validated_primary"
        assert "gemcitabine" not in [r.get("drug_name", "").lower() for r in proj["recommended"]]

    def test_sl_mechanistic_contextual_class(self, mbd4_sl_payload):
        """PRODUCT POLICY: Mechanistic/Consider → class-level contextual."""
        proj = build_treatment_ranking(
            efficacy_drugs=[],
            sl_payload=mbd4_sl_payload,
            profile={"mutations": [{"gene": "MBD4"}]},
        )
        classes = [c for c in proj["contextual"] if c.get("display_kind") == "therapy_class"]
        names = " ".join(c["drug_name"] for c in classes)
        assert "PARP" in names
        assert "Immunotherapy" in names
        for c in classes:
            assert c["claim_level"] == "exploratory_contextual"

    def test_negative_atr_matrix_does_not_suppress_manuscript_axis(self, mbd4_sl_payload):
        """PRODUCT POLICY: negative ATR matrix suppresses SL class only; manuscript axis remains."""
        # Inject a leaked ATR SL class to prove suppression
        payload = copy.deepcopy(mbd4_sl_payload)
        payload["recommended_drugs"].append(
            {
                "drug_name": "ATR / WEE1 Inhibitors (berzosertib, adavosertib, ceralasertib)",
                "confidence": 0.5,
                "evidence_tier": "Supported",
            }
        )
        proj = build_treatment_ranking(
            efficacy_drugs=[],
            sl_payload=payload,
            profile={"mutations": [{"gene": "MBD4"}]},
        )
        assert not any("ATR" in (r.get("drug_name") or "") for r in proj["recommended"])
        assert not any(
            c.get("display_kind") == "therapy_class" and "ATR" in (c.get("drug_name") or "")
            for c in proj["contextual"]
        )
        assert len(proj["manuscript_candidate_axes"]) == 1
        axis = proj["manuscript_candidate_axes"][0]
        assert axis["display_kind"] == "manuscript_candidate_axis"
        assert axis["axis_key"] == "atr_wee1_chk1"
        assert axis["claim_level"] == "strong_mechanistic_candidate"
        assert axis["is_static_panel_fallback"] is False
        assert axis["live_matrix_status"] == "not_supported_negative"
        assert axis["conflict_status"] == "manuscript_hierarchy_vs_live_matrix"
        assert axis["conflict_explanation"]
        assert axis["source_artifact"] == "mbd4_manuscript_freeze"

    def test_raw_efficacy_unchanged(self, panel_efficacy_drugs, mbd4_sl_payload):
        """PRODUCT / ARCHITECTURE: raw efficacy list not mutated by projection."""
        original = copy.deepcopy(panel_efficacy_drugs)
        proj = build_treatment_ranking(
            efficacy_drugs=panel_efficacy_drugs,
            sl_payload=mbd4_sl_payload,
            profile={"mutations": [{"gene": "MBD4"}]},
        )
        assert panel_efficacy_drugs == original
        assert proj["provenance"]["raw_efficacy_unchanged"] is True
        assert "ivermectin" in {d["name"] for d in panel_efficacy_drugs}

    def test_ivermectin_excluded_from_ranked_lanes(self, panel_efficacy_drugs, mbd4_sl_payload):
        """PRODUCT POLICY: ivermectin hard-blocked from recommended/contextual."""
        proj = build_treatment_ranking(
            efficacy_drugs=panel_efficacy_drugs,
            sl_payload=mbd4_sl_payload,
            profile={"mutations": [{"gene": "MBD4"}]},
            include_excluded_details=True,
        )
        ranked_names = [
            (x.get("drug_name") or "").lower()
            for x in proj["recommended"] + proj["contextual"]
        ]
        assert not any("ivermectin" in n for n in ranked_names)
        reasons = proj["excluded_summary"]["counts_by_reason"]
        assert any(
            k in reasons
            for k in (REASON_FAIL_EXPOSURE, REASON_SCORE_FLOOR, REASON_QUARANTINE)
        )

    def test_mbd4_hierarchy_helpers(self, mbd4_sl_payload):
        assert is_mbd4_context({"mutations": [{"gene": "MBD4"}]}, None) is True
        assert is_mbd4_context({}, mbd4_sl_payload) is True
        axis = build_atr_wee1_manuscript_axis(mbd4_sl_payload)
        assert axis["display_kind"] == "manuscript_candidate_axis"
        assert axis["evidence_origin"] == "manuscript_frozen_hierarchy"
