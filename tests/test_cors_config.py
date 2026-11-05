"""CORS merge + regex allowlist (no app boot required)."""

import importlib
import os


def _reload_cors_module():
    import api.constants.cors as cors_mod

    return importlib.reload(cors_mod)


def test_builtin_origins_always_present(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("CORS_EXTRA_ORIGINS", raising=False)
    cors = _reload_cors_module()
    assert "https://crispro-front-end-lubq.onrender.com" in cors.CORS_ALLOW_ORIGINS


def test_env_origins_merge_not_replace(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://custom.example.com")
    cors = _reload_cors_module()
    assert "https://custom.example.com" in cors.CORS_ALLOW_ORIGINS
    assert "https://crispro-front-end-lubq.onrender.com" in cors.CORS_ALLOW_ORIGINS


def test_render_regex_matches_preview_slug(monkeypatch):
    monkeypatch.delenv("CORS_DISABLE_RENDER_REGEX", raising=False)
    cors = _reload_cors_module()
    assert cors.is_origin_allowed("https://crispro-front-end-lubq.onrender.com")
    assert cors.is_origin_allowed("https://crispro-front-end-abc123.onrender.com")
    assert not cors.is_origin_allowed("https://evil.onrender.com")


async def test_strike2_diamond_sae_modal_top_features_adapter():
    from api.services.resistance_prophet.signals.ovarian import detect_diamond_features

    raw_modal_payload = {
        "top_features": [
            {"index": 27607, "value": 0.45},
            {"index": 26220, "value": 0.31},
        ],
        "layer": "blocks.26",
    }
    sig = await detect_diamond_features(raw_modal_payload)
    assert sig.detected is True
    assert sig.confidence == 0.90
    assert sig.probability > 0.70
    active_indices = {d["index"] for d in sig.provenance["active_features"]}
    assert "27607" in active_indices
    assert "26220" in active_indices


async def test_strike2_metastasis_assess_and_fusion_and_care():
    from api.routers.metastasis import assess_metastasis_cascade, metastasis_health
    from api.schemas.metastasis import MetastasisAssessRequest
    from api.routers.fusion import score_variant
    from api.routers.care import create_monitoring_plan, detect_pharmacogenes, health_check

    mh = await metastasis_health()
    assert mh["status"] == "healthy"
    assert mh["steps_configured"] == 8

    ma = await assess_metastasis_cascade(
        MetastasisAssessRequest(
            mutations=[{"gene": "BRAF", "hgvs_p": "V600E"}, {"gene": "SNAI1", "hgvs_p": "S24R"}],
            disease="Ovarian",
            patient_id="AK",
        )
    )
    assert ma.overall_risk > 0.0
    assert len(ma.steps) == 8

    # AOCS 2-of-N backbone fusion path
    fus = await score_variant({"core_hrd_score": 0.65, "mfap4_score": 0.72, "kelim_k": 0.75})
    assert fus["fusion_type"] == "aocs_2_of_n_backbone"
    assert fus["verdict"]["fired"] is True
    assert fus["verdict"]["n_active"] == 3

    # Care endpoints operational (no longer not_implemented)
    ch = await health_check()
    assert ch["endpoints"]["monitoring_plan"] == "operational"
    assert ch["endpoints"]["pharmacogene_detect"] == "operational"

    mp = await create_monitoring_plan({"ca125_value": 2842.0, "treatment_ongoing": False})
    assert mp["status"] == "operational"
    assert mp["ca125_monitoring"]["burden_class"] == "EXTENSIVE"

    pgx = await detect_pharmacogenes(
        {"germline_variants": [{"gene": "DPYD", "variant": "*2A"}], "drugs": ["5-fluorouracil"]}
    )
    assert pgx["status"] == "operational"
    assert "5-fluorouracil" in pgx["drugs_screened"]

