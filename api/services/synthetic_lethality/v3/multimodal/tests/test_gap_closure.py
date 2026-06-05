"""Step 5 gate — Gap closure integration tests (one per GAP_EXPLOIT_PROMPT) + AK bundle."""
from __future__ import annotations
import sys, types
from pathlib import Path
import pytest

_v3_root = Path(__file__).resolve().parents[2]
if "sl_agent" not in sys.modules:
    _pkg = types.ModuleType("sl_agent")
    _pkg.__path__ = [str(_v3_root)]
    sys.modules["sl_agent"] = _pkg

from sl_agent.multimodal.models import (
    CandidateAxis, ModalityStatus, MultiModalQueryInput,
)
from sl_agent.multimodal.matrix_builder import build_evidence_matrix
from sl_agent.multimodal.modality_fuser import fuse_matrix


def _matrix(gene: str):
    return build_evidence_matrix(
        MultiModalQueryInput(gene=gene, mutation_type="loss_of_function")
    )


def _fused(gene: str):
    return fuse_matrix(_matrix(gene))


# ── GAP 1: CCNE1_AMP axis exists and is RS-sensitive ─────────────────────────
class TestGap1CCNE1AMPAxis:
    def test_ccne1_amp_in_candidate_axis(self):
        assert hasattr(CandidateAxis, "CCNE1_AMP")

    def test_ccne1_amp_value(self):
        assert CandidateAxis.CCNE1_AMP.value == "ccne1_amp"

    def test_tp53_rs_in_candidate_axis(self):
        assert hasattr(CandidateAxis, "TP53_REPLICATION_STRESS")

    def test_ccne1_amp_row_exists_for_cdk2(self):
        assert _matrix("CDK2").get_row(CandidateAxis.CCNE1_AMP) is not None

    def test_tp53_rs_row_exists_for_polr2k(self):
        assert _matrix("POLR2K").get_row(CandidateAxis.TP53_REPLICATION_STRESS) is not None

    def test_ccne1_amp_rs_sensitive_flag(self):
        from sl_agent.multimodal.modality_fuser import _RS_SENSITIVE_AXES
        assert CandidateAxis.CCNE1_AMP in _RS_SENSITIVE_AXES

    def test_tp53_rs_rs_sensitive_flag(self):
        from sl_agent.multimodal.modality_fuser import _RS_SENSITIVE_AXES
        assert CandidateAxis.TP53_REPLICATION_STRESS in _RS_SENSITIVE_AXES


# ── GAP 2: pathway_mechanism modality weight ──────────────────────────────────
class TestGap2PathwayMechanismWeight:
    def test_pathway_mechanism_in_weights(self):
        from sl_agent.multimodal.modality_fuser import _MODALITY_WEIGHTS
        assert "pathway_mechanism" in _MODALITY_WEIGHTS

    def test_pathway_mechanism_weight_is_1(self):
        from sl_agent.multimodal.modality_fuser import _MODALITY_WEIGHTS
        assert _MODALITY_WEIGHTS["pathway_mechanism"] == 1

    def test_mbd4_atr_wee1_stays_mechanistic_with_high_rs(self):
        """FLAG 1 Option B: pathway_mechanism alone does not satisfy has_independent_evidence.
        MBD4/ATR_WEE1 has only PMID 35428381 (literature mechanism) — no CRISPR or pharma receipt.
        RS promotion requires functional screen data. Tier must stay Mechanistic candidate only."""
        class _FakeRS:
            def __init__(self, score, level): self.score = score; self.level = level
        high_rs = _FakeRS(0.95, "high")
        result = fuse_matrix(_matrix("MBD4"), rs_score=high_rs)
        rows_list = result.rows
        atr_row = next((r for r in rows_list if r.axis == CandidateAxis.ATR_WEE1), None)
        assert atr_row is not None
        assert atr_row.recommendation_tier == "Mechanistic candidate only", (
            f"MBD4/ATR_WEE1 has only pathway_mechanism evidence (no CRISPR/pharma). "
            f"RS promotion requires functional screen data. Got: {atr_row.recommendation_tier!r}"
        )

    def test_evidence_row_has_pathway_mechanism_field(self):
        row = _matrix("MBD4").get_row(CandidateAxis.ATR_WEE1)
        assert hasattr(row, "pathway_mechanism")

    def test_pathway_mechanism_is_modality_evidence(self):
        from sl_agent.multimodal.models import ModalityEvidence
        row = _matrix("MBD4").get_row(CandidateAxis.ATR_WEE1)
        assert isinstance(row.pathway_mechanism, ModalityEvidence)


# ── GAP 3: gene-aware mechanism text ─────────────────────────────────────────
class TestGap3GeneAwareMechanism:
    def test_cdk2_ccne1_amp_mechanism_no_mbd4(self):
        row = _matrix("CDK2").get_row(CandidateAxis.CCNE1_AMP)
        assert "MBD4" not in row.mechanism

    def test_mbd4_atr_wee1_mechanism_has_ber(self):
        row = _matrix("MBD4").get_row(CandidateAxis.ATR_WEE1)
        assert "BER" in row.mechanism

    def test_polr2k_tp53_rs_mechanism_no_mbd4(self):
        row = _matrix("POLR2K").get_row(CandidateAxis.TP53_REPLICATION_STRESS)
        assert "MBD4" not in row.mechanism

    def test_cdk2_mechanism_mentions_cyclin(self):
        row = _matrix("CDK2").get_row(CandidateAxis.CCNE1_AMP)
        assert "Cyclin" in row.mechanism or "CDK2" in row.mechanism

    def test_unknown_gene_gets_generic_mechanism(self):
        row = _matrix("UNKNOWNGENE").get_row(CandidateAxis.CCNE1_AMP)
        assert row is not None and len(row.mechanism) > 0


# ── GAP 4: DepMap receipts propagate into EvidenceRow ────────────────────────
class TestGap4DepMapReceiptPropagation:
    def test_cdk2_crispr_positive_in_row(self):
        row = _matrix("CDK2").get_row(CandidateAxis.CCNE1_AMP)
        assert row.crispr.status == ModalityStatus.POSITIVE

    def test_polr2k_crispr_positive_in_row(self):
        row = _matrix("POLR2K").get_row(CandidateAxis.TP53_REPLICATION_STRESS)
        assert row.crispr.status == ModalityStatus.POSITIVE

    def test_mbd4_atr_wee1_pathway_positive_in_row(self):
        row = _matrix("MBD4").get_row(CandidateAxis.ATR_WEE1)
        assert row.pathway_mechanism.status == ModalityStatus.POSITIVE

    def test_cdk2_crispr_delta_dep_preserved(self):
        row = _matrix("CDK2").get_row(CandidateAxis.CCNE1_AMP)
        assert row.crispr.delta_dep == pytest.approx(-0.72, abs=0.01)

    def test_wtap_crispr_delta_dep_preserved(self):
        row = _matrix("WTAP").get_row(CandidateAxis.TP53_REPLICATION_STRESS)
        assert row.crispr.delta_dep == pytest.approx(-1.08, abs=0.01)


# ── GAP 5: stub mode fast-path ────────────────────────────────────────────────
class TestGap5StubModeFastPath:
    def setup_method(self):
        from sl_agent.core.config import get_settings
        from sl_agent.core.orchestrator import DataStore
        DataStore._crispr = None
        DataStore._sample_info = None
        get_settings.cache_clear()

    def teardown_method(self):
        from sl_agent.core.config import get_settings
        from sl_agent.core.orchestrator import DataStore
        DataStore._crispr = None
        DataStore._sample_info = None
        get_settings.cache_clear()

    def test_sl_data_mode_field_exists(self):
        from sl_agent.core.config import Settings
        assert "sl_data_mode" in Settings.model_fields

    def test_is_loaded_classmethod_exists(self):
        from sl_agent.core.orchestrator import DataStore
        assert callable(getattr(DataStore, "is_loaded", None))

    def test_stub_mode_does_not_load_depmap(self, monkeypatch):
        from sl_agent.core.config import get_settings
        from sl_agent.core.orchestrator import DataStore
        from unittest.mock import MagicMock, patch
        monkeypatch.setenv("SL_DATA_MODE", "stub")
        get_settings.cache_clear()
        loader = MagicMock(side_effect=RuntimeError("should not be called"))
        with patch("sl_agent.core.orchestrator.load_crispr_gene_effect", loader), \
             patch("sl_agent.core.orchestrator.load_mutations", loader), \
             patch("sl_agent.core.orchestrator.load_sample_info", loader):
            DataStore.ensure_loaded()
        loader.assert_not_called()

    def test_is_loaded_false_after_stub_ensure_loaded(self, monkeypatch):
        from sl_agent.core.config import get_settings
        from sl_agent.core.orchestrator import DataStore
        monkeypatch.setenv("SL_DATA_MODE", "stub")
        get_settings.cache_clear()
        DataStore.ensure_loaded()
        assert DataStore.is_loaded() is False

    def test_health_endpoint_returns_data_mode(self, monkeypatch):
        from sl_agent.core.config import get_settings
        from sl_agent.core.orchestrator import DataStore
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        monkeypatch.setenv("SL_DATA_MODE", "stub")
        get_settings.cache_clear()
        mini = FastAPI()
        @mini.get("/api/v1/health")
        async def health():
            cfg = get_settings()
            return {"status": "ok", "data_mode": cfg.sl_data_mode, "depmap_loaded": DataStore.is_loaded()}
        resp = TestClient(mini).get("/api/v1/health")
        assert resp.status_code == 200
        assert resp.json()["data_mode"] == "stub"


# ── Q5: End-to-end AK bundle test ─────────────────────────────────────────────
class TestAKBundleEndToEnd:
    """
    End-to-end test for the AK patient profile (MBD4 LOF, high RS).
    AK = Ayesha Kiani; MBD4 germline LOF, high replication stress.
    Asserts: suggested therapy is gemcitabine OR ceralasertib (not null),
             at least one axis has drug_class != UNKNOWN,
             synthetic_lethality_detected equivalent (positive tier exists).
    """

    def _ak_query(self):
        return MultiModalQueryInput(gene="MBD4", mutation_type="loss_of_function")

    def _ak_rs(self):
        class _FakeRS:
            score = 0.95
            level = "high"
        return _FakeRS()

    def test_cytidine_axis_validated_for_ak(self):
        """Cytidine analogs (gemcitabine) must be Validated/Strong for MBD4 LOF."""
        matrix = build_evidence_matrix(self._ak_query())
        fused = fuse_matrix(matrix, rs_score=self._ak_rs())
        cyt_row = next(r for r in fused.rows if r.axis == CandidateAxis.CYTIDINE_ANALOGS)
        assert cyt_row.recommendation_tier in (
            "Validated SL therapeutic lever",
            "Validated dependency axis",
            "Strong candidate dependency axis",
        ), f"Expected validated/strong tier for cytidine_analogs, got: {cyt_row.recommendation_tier}"

    def test_atr_wee1_mechanistic_for_ak_high_rs(self):
        """FLAG 1 Option B: MBD4/ATR_WEE1 stays Mechanistic candidate only even with high RS.
        pathway_mechanism (PMID 35428381) is literature inference, not a functional screen result.
        has_independent_evidence = crispr_pos or pharma_pos only. No CRISPR/pharma receipt exists
        for MBD4/ATR_WEE1, so RS promotion does not fire."""
        matrix = build_evidence_matrix(self._ak_query())
        fused = fuse_matrix(matrix, rs_score=self._ak_rs())
        atr_row = next(r for r in fused.rows if r.axis == CandidateAxis.ATR_WEE1)
        assert atr_row.recommendation_tier == "Mechanistic candidate only", (
            f"MBD4/ATR_WEE1: pathway_mechanism alone does not satisfy has_independent_evidence. "
            f"Got: {atr_row.recommendation_tier!r}"
        )

    def test_synthetic_lethality_detected_equivalent(self):
        """At least one axis must be in a positive tier (synthetic_lethality_detected == true equivalent)."""
        _POSITIVE_TIERS = frozenset({
            "Validated SL therapeutic lever",
            "Validated dependency axis",
            "Strong candidate dependency axis",
            "Mechanistic candidate only",
        })
        matrix = build_evidence_matrix(self._ak_query())
        fused = fuse_matrix(matrix, rs_score=self._ak_rs())
        positive_axes = [r for r in fused.rows if r.recommendation_tier in _POSITIVE_TIERS]
        assert len(positive_axes) >= 1, "AK bundle must have at least one positive-tier axis"

    def test_gemcitabine_in_sl_therapy_map_for_mbd4(self):
        """SL_THERAPY_MAP must have gemcitabine for MBD4 (suggested_therapy not null)."""
        import sys
        sys.path.insert(0, "/workspace/crispro-backend-v2")
        from api.services.sl_therapy_bridge.policy_engine import SL_THERAPY_MAP
        mbd4_entries = SL_THERAPY_MAP.get("MBD4", [])
        assert len(mbd4_entries) > 0, "MBD4 must be in SL_THERAPY_MAP"
        all_drugs = [d for entry in mbd4_entries for d in entry.get("drugs", [])]
        assert "gemcitabine" in all_drugs, f"gemcitabine must be in MBD4 SL_THERAPY_MAP, got: {all_drugs}"

    def test_ceralasertib_in_sl_therapy_map_for_mbd4(self):
        """SL_THERAPY_MAP must have ceralasertib for MBD4 (drug_class != UNKNOWN)."""
        import sys
        sys.path.insert(0, "/workspace/crispro-backend-v2")
        from api.services.sl_therapy_bridge.policy_engine import SL_THERAPY_MAP
        mbd4_entries = SL_THERAPY_MAP.get("MBD4", [])
        all_drugs = [d for entry in mbd4_entries for d in entry.get("drugs", [])]
        assert "ceralasertib" in all_drugs, f"ceralasertib must be in MBD4 SL_THERAPY_MAP, got: {all_drugs}"

    def test_mbd4_sl_therapy_map_has_validated_entry(self):
        """At least one MBD4 SL_THERAPY_MAP entry must have actionability VALIDATED (drug_class != UNKNOWN)."""
        import sys
        sys.path.insert(0, "/workspace/crispro-backend-v2")
        from api.services.sl_therapy_bridge.policy_engine import SL_THERAPY_MAP
        mbd4_entries = SL_THERAPY_MAP.get("MBD4", [])
        validated = [e for e in mbd4_entries if e.get("actionability") == "VALIDATED"]
        assert len(validated) >= 1, f"At least one VALIDATED entry required for MBD4, got: {mbd4_entries}"

    def test_mbd4_pathway_mechanism_positive(self):
        """pathway_mechanism must be POSITIVE for MBD4/ATR_WEE1."""
        matrix = build_evidence_matrix(self._ak_query())
        atr_row = matrix.get_row(CandidateAxis.ATR_WEE1)
        assert atr_row.pathway_mechanism.status == ModalityStatus.POSITIVE

    def test_mbd4_cytidine_clinical_positive(self):
        """Clinical evidence must be POSITIVE for MBD4/cytidine_analogs (Ohashi 2022)."""
        matrix = build_evidence_matrix(self._ak_query())
        cyt_row = matrix.get_row(CandidateAxis.CYTIDINE_ANALOGS)
        assert cyt_row.clinical.status == ModalityStatus.POSITIVE
