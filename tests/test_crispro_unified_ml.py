"""Live inference tests for CrisPROUnifiedMLEngine — all 4 stages (RUO)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture(scope="module")
def engine():
    from api.ml.crispro_unified_ml import get_crispro_unified_ml

    return get_crispro_unified_ml()


def test_stage2a_predict_bilinear_8d(engine):
    out = engine.predict_bilinear_8d([0.1, 0.2, 0.0, 0.3, 0.05, 0.0, 0.15, 0.25])
    assert out["ruo"] is True
    assert len(out["ranked_moa"]) == 24
    assert len(out["scores_15d"]) == 15
    assert out["ranked_moa"][0]["score"] >= out["ranked_moa"][-1]["score"]
    assert out.get("artifact_sha256")


def test_stage2b_predict_ovarian_door2_drugs(engine):
    # Pillar E v12 requires H_clean, S_sen + all 12 expression genes (centers OK).
    molecular = {"H_clean": 0.0, "S_sen": 0.0}
    model = engine.pillar_model
    for i, gene in enumerate(engine._pillar_mod.GENES):
        molecular[gene] = float(model["transforms"]["core4"]["expression_center"][i])
    ranked = engine.predict_ovarian_door2_drugs(molecular, drugs="Door2_panel3")
    assert isinstance(ranked, list) and len(ranked) >= 3
    row0 = ranked[0]
    assert "drug" in row0 and "probability" in row0 and "score" in row0


def test_stage2c_predict_mm_spe(engine):
    muts = [
        {
            "gene": "BRAF",
            "hgvs_p": "V600E",
            "consequence": "missense_variant",
            "chrom": "7",
            "pos": 140753336,
            "ref": "A",
            "alt": "T",
        }
    ]
    seq = [
        {
            "gene": "BRAF",
            "sequence_disruption": 0.085,
            "calibrated_seq_percentile": 0.94,
        }
    ]
    out = engine.predict_mm_spe(
        mutations=muts,
        drug_class="BRAF_Monomer_Inhibitor",
        ablation_mode="SPE",
        pathway_vec={"MAPK": 0.8},
        evidence_strength=0.4,
        seq_scores_dicts=seq,
    )
    assert out["ruo"] is True
    assert out["stage"] == "2C"
    assert out["mm_spe_engine"] == "api.ml.mm_spe_ml_engine"
    assert "probability" in out or "efficacy_score" in out
    assert out.get("artifact_sha256")


def test_stage3_predict_sae_trajectory(engine):
    out = engine.predict_sae_trajectory(
        diamond_features={"27607": 0.5, "26220": 0.4, "16337": 0.3},
        top_k=4,
        ctdna_vaf_floor=0.01,
    )
    assert out["stage"] == "3"
    assert out["ruo"] is True
    assert 0.0 <= float(out["escape_hazard"]) <= 1.0 or out["escape_hazard"] > 0
    assert "ctdna_subclonal_filter" in out
    assert out.get("artifact_sha256_diamond") or out.get("artifact_sha256_trajectory")


def test_sl_s2_supervision_contract_honest_stub(engine):
    c = engine.sl_s2_supervision_contract()
    assert c["runtime_joblib_inference"] == "blocked"
    assert c["production_ranker"] == "M3_monotonic_gbdt_ranker"
    assert "XGBRanker" in c["ranker_family"]
    assert float(c["ensemble_loao_global_auroc"]) > 0.9
    assert c.get("artifact_sha256_joblib")


def test_fastapi_ml_router_wiring():
    """Unified engine must be importable the same way FastAPI routers load it."""
    from api.ml import CrisPROUnifiedMLEngine, get_crispro_unified_ml

    eng = get_crispro_unified_ml()
    assert isinstance(eng, CrisPROUnifiedMLEngine)
    assert hasattr(eng, "predict_bilinear_8d")
    assert hasattr(eng, "predict_ovarian_door2_drugs")
    assert hasattr(eng, "predict_mm_spe")
    assert hasattr(eng, "predict_sae_trajectory")
    assert hasattr(eng, "sl_s2_supervision_contract")


def test_mm_spe_engine_lives_in_api_ml():
    from api.ml import mm_spe_ml_engine as mod

    assert Path(mod.__file__).as_posix().endswith("api/ml/mm_spe_ml_engine.py")
    eng = mod.get_mm_spe_ml_engine()
    assert eng is not None


def test_stage2_s2_portable_json_live_inference_and_quarantine_guard(engine):
    from api.ml.crispro_unified_ml import assert_not_quarantined_unified_artifact

    gem = engine.predict_sl_s2("MBD4", "gemcitabine", eval_mode="loao_heldout")
    ola = engine.predict_sl_s2("MBD4", "olaparib", eval_mode="loao_heldout")
    assert gem is not None and ola is not None
    assert abs(gem["score_ensemble"] - 0.951432) < 1e-4
    assert abs(ola["score_ensemble"] - 0.002218) < 1e-4
    assert gem["score_ensemble"] > ola["score_ensemble"] + 0.90

    lb = engine.predict_sl_s2_leaderboard("MBD4", eval_mode="loao_heldout")
    assert len(lb) == 31
    assert lb[0]["partner_id"] == "Gemcitabine__RRM1"

    with pytest.raises(RuntimeError, match="Quarantined artifact blocked"):
        assert_not_quarantined_unified_artifact(Path("/tmp/prophet_learned_ml_weights_v1.json"))


def test_stage2_v2_portable_json_54feat_live_inference(engine):
    """Verify Pass 2 non-circular 54-feature SL ML v2 portable bundle & Door-1 wiring."""
    assert engine.verified_shas.get("sl_v2_portable") == (
        "e02c30002398ab157d85e0a846d77c0177f2f61ff48e1d0d1e1e33cc4dab9120"
    )
    gem = engine.predict_sl_v2("MBD4", "gemcitabine")
    ola = engine.predict_sl_v2("MBD4", "olaparib")
    cera = engine.predict_sl_v2("MBD4", "ceralasertib")
    ada = engine.predict_sl_v2("TP53", "adavosertib")
    brca_ola = engine.predict_sl_v2("BRCA1", "olaparib")

    assert gem is not None and ola is not None and cera is not None
    assert ada is not None and brca_ola is not None
    assert gem["feature_count"] == 54
    assert gem["score_ensemble"] > 0.70
    assert ola["score_ensemble"] < 0.05
    assert cera["score_ensemble"] > 0.35
    assert ada["score_ensemble"] > 0.80
    assert brca_ola["score_ensemble"] > 0.90
    assert gem["score_ensemble"] > ola["score_ensemble"] + 0.65

