"""Regression: Evo2/Fusion/Insights fallbacks must never poison the primary cache.

Mirrors the class of bug already fixed in api/routers/evo.py (commit c22d75d5):
when the scoring service is unavailable a fallback produces a plausible-looking
placeholder. If that placeholder is written under the same cache key used for
genuine results, it keeps being served after the service recovers.
"""
from __future__ import annotations

import pytest


@pytest.fixture
def isolated_cache(tmp_path, monkeypatch):
    """Point the cache at a throwaway SQLite file with no Redis, and clear memory."""
    import api.services.cache_service as cs

    monkeypatch.setenv("CACHE_DB_PATH", str(tmp_path / "cache_test.db"))
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(cs, "_redis_client", None)
    monkeypatch.setattr(cs, "_sqlite_cache_conn", None)
    cs._mem_cache.clear()
    cs._mem_cache_exp.clear()
    yield cs
    cs._sqlite_cache_conn = None
    cs._mem_cache.clear()
    cs._mem_cache_exp.clear()


@pytest.mark.asyncio
async def test_evo2_outage_placeholder_not_cached_and_recovers(isolated_cache, monkeypatch):
    import api.services.sequence_scorers.evo2_scorer as mod
    from api.services.sequence_scorers.evo2_scorer import Evo2Scorer
    from api.services.cache_service import get_cache

    monkeypatch.setattr(mod, "get_feature_flags", lambda: {"disable_evo2": False})

    scorer = Evo2Scorer(api_base="http://127.0.0.1:8000")
    window_flanks = [4096, 8192, 16384, 25000]
    # CRBN is a canonical MM driver -> hits the hardcoded -0.032 / "evo2_mm_driver_prior"
    # fallback. Allele-complete SNV so we reach the live-scoring path, not the
    # missing-alleles branch.
    mutation = {
        "gene": "CRBN",
        "chrom": "3",
        "pos": 3190000,
        "ref": "A",
        "alt": "G",
        "consequence": "missense_variant",
        "hgvs_p": "p.R100W",
        "build": "GRCh38",
    }
    cache_key = scorer._get_cache_key(mutation, "evo2_1b", window_flanks, False)

    # Phase 1 — Evo2 unavailable: the per-variant scorer returns no deltas.
    async def _outage(*args, **kwargs):
        return {"min_delta": None, "exon_delta": None}

    monkeypatch.setattr(scorer, "_score_variant_with_symmetry", _outage)

    r1 = await scorer.score(
        [mutation], model_id="evo2_1b", window_flanks=window_flanks, ensemble=False
    )
    assert len(r1) == 1
    # The caller must get an explicit not-assessable status, not a plausible number
    # dressed up as a real Evo2 result.
    assert r1[0].impact_level == "not_assessable", (
        f"outage result must be not-assessable, got "
        f"impact={r1[0].impact_level!r} mode={r1[0].scoring_mode!r} "
        f"min_delta={r1[0].min_delta!r}"
    )
    assert not str(r1[0].scoring_mode).startswith("evo2_mm_driver_prior"), (
        "placeholder must not carry a label implying it came from the real scorer"
    )
    # The placeholder must NOT be persisted under the genuine-result cache key.
    assert await get_cache(cache_key) is None, (
        "placeholder/degraded result was written to the primary cache key"
    )

    # Phase 2 — service recovers: a real delta is available.
    async def _recovered(*args, **kwargs):
        return {
            "min_delta": -0.45,
            "exon_delta": -0.40,
            "total_delta_nats": 1.2,
            "focal_delta": -0.40,
            "best_window_bp": 1024,
            "windows_tested": [],
            "forward_reverse_meta": None,
        }

    monkeypatch.setattr(scorer, "_score_variant_with_symmetry", _recovered)

    r2 = await scorer.score(
        [mutation], model_id="evo2_1b", window_flanks=window_flanks, ensemble=False
    )
    assert r2[0].min_delta == pytest.approx(-0.45), (
        f"stale placeholder served after recovery: min_delta={r2[0].min_delta!r} "
        f"mode={r2[0].scoring_mode!r}"
    )
    assert r2[0].scoring_mode == "evo2_adaptive"


@pytest.mark.asyncio
async def test_fusion_placeholder_not_cached_and_honest(isolated_cache, monkeypatch):
    import api.services.sequence_scorers.fusion_scorer as fmod
    from api.services.sequence_scorers.fusion_scorer import FusionAMScorer
    from api.services.cache_service import get_cache

    monkeypatch.setattr(fmod, "get_feature_flags", lambda: {"disable_fusion": False})

    # No external URL, and a local api_base that refuses instantly -> fallback path.
    scorer = FusionAMScorer(fusion_url=None, api_base="http://127.0.0.1:1")
    mutation = {"gene": "TP53", "chrom": "17", "pos": 7577121, "ref": "G", "alt": "A", "hgvs_p": "p.R273H"}
    cache_key = scorer._get_cache_key([mutation])

    results = await scorer.score([mutation])
    assert len(results) == 1
    assert results[0].impact_level == "not_assessable", (
        f"fusion fallback must be not-assessable, got impact={results[0].impact_level!r} "
        f"mode={results[0].scoring_mode!r} disruption={results[0].sequence_disruption!r}"
    )
    assert await get_cache(cache_key) is None, (
        "fusion 0.0 placeholder was written to the primary cache key"
    )


@pytest.mark.asyncio
async def test_insights_degraded_essentiality_not_cached(isolated_cache):
    from api.routers.insights import _essentiality_should_store
    from api.services.cache_service import with_singleflight, get_cache

    degraded = {
        "gene": "BRCA1",
        "essentiality_score": 0.5,
        "provenance": {"engine_receipts": {"evo2_called": False, "engine_used": "none"}},
    }
    genuine = {
        "gene": "BRCA1",
        "essentiality_score": 0.9,
        "provenance": {"engine_receipts": {"evo2_called": True, "engine_used": "evo2"}},
    }

    assert _essentiality_should_store(degraded) is False
    assert _essentiality_should_store(genuine) is True

    async def _fn():
        return degraded

    out = await with_singleflight(
        "insights:essentiality:degraded_test",
        ttl_lock=5,
        fn=_fn,
        should_store=_essentiality_should_store,
    )
    assert out == degraded
    assert await get_cache("cache:insights:essentiality:degraded_test") is None, (
        "degraded essentiality (Evo2 never ran) was persisted to cache"
    )
