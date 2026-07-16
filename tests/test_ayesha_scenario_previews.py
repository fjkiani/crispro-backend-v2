import os
import random
import pytest

from api.services.ayesha_fit.precompute import (
    compute_mechanism_panel,
    MECHANISM_AXES,
    PIPELINE_VERSION_HASH,
)
from api.services.ayesha_fit.service import _preview_from_efficacy_result


def test_mechanism_axes_are_canonical():
    assert MECHANISM_AXES == ["DDR", "MAPK", "PI3K", "VEGF", "HER2", "IO", "Efflux"]


def test_pipeline_version_hash_is_stable_shape():
    # md5 hex string
    assert isinstance(PIPELINE_VERSION_HASH, str)
    assert len(PIPELINE_VERSION_HASH) == 32


def test_preview_extracts_top_k():
    level_result = {
        "drugs": [
            {"name": "DrugA", "efficacy_score": 0.9, "confidence": 0.8, "evidence_tier": "supported", "badges": ["X"]},
            {"name": "DrugB", "efficacy_score": 0.7, "confidence": 0.6, "evidence_tier": "consider", "badges": []},
            {"name": "DrugC", "efficacy_score": 0.4, "confidence": 0.3, "evidence_tier": "insufficient", "badges": []},
        ]
    }
    p = _preview_from_efficacy_result(level_result)
    assert p["top_drug"] == "DrugA"
    assert isinstance(p.get("top_k"), list)
    assert len(p["top_k"]) == 3
    assert p["top_k"][0]["name"] == "DrugA"


def test_mechanism_panel_targeted_escape_warning():
    baseline = {"ddr": 0.90, "mapk": 0.10, "pi3k": 0.10, "vegf": 0.10, "her2": 0.0, "io": 0.0, "efflux": 0.10}
    current = {"ddr": 0.70, "mapk": 0.10, "pi3k": 0.10, "vegf": 0.10, "her2": 0.0, "io": 0.0, "efflux": 0.10}
    panel = compute_mechanism_panel(baseline, current, drug_hint="parp_inhibitor")
    assert "DDR" in (panel.get("targeted_axes") or [])
    # baseline - current = 0.20 => should trigger targeted escape
    warnings = panel.get("escape_warnings") or []
    assert any(w.get("severity") == "high" and w.get("axis") == "DDR" for w in warnings)


@pytest.mark.asyncio
async def test_preview_bundle_invariant_with_mocks(monkeypatch):
    """
    Always-on invariant (mocked):
    Ensures the preview extraction stays exactly aligned with the underlying analysis
    payload shape that precompute stores.
    """
    import api.services.ayesha_fit.precompute as pre

    fake_analysis = {
        "drugs": [
            {"name": "DrugA", "efficacy_score": 0.91, "confidence": 0.81, "evidence_tier": "supported", "badges": ["PathwayAligned"]},
            {"name": "DrugB", "efficacy_score": 0.72, "confidence": 0.62, "evidence_tier": "consider", "badges": []},
        ],
        "pathway_scores": {"ddr": 0.9, "mapk": 0.1, "pi3k": 0.1, "vegf": 0.2, "her2": 0.0, "io": 0.0, "efflux": 0.1},
        "completeness": {"level": "L2"},
        "provenance": {"run_id": "test"},
        "mutations_used": [],
        "tumor_context_used": {},
    }

    async def fake_run(*args, **kwargs):
        return fake_analysis

    def fake_profile(*args, **kwargs):
        return {"disease": "ovarian_cancer", "germline_status": "unknown", "tumor_context": {}, "somatic_mutations": []}

    monkeypatch.setattr(pre, "run_therapy_fit_analysis", fake_run)
    monkeypatch.setattr(pre, "build_profile_for_level", fake_profile)
    monkeypatch.setattr(pre, "L2_SCENARIOS", {"S1": {"description": "mock"}})
    monkeypatch.setattr(pre, "L3_SCENARIOS", {"X1": {"description": "mock"}})

    await pre._compute_all_previews()
    cache = pre.get_cache_snapshot()

    l2_entry = (cache.get("l2") or {}).get("S1") or {}
    assert (l2_entry.get("preview") or {}).get("top_drug") == "DrugA"
    assert float((l2_entry.get("preview") or {}).get("efficacy_score") or 0.0) == 0.91
    assert (l2_entry.get("mechanism_panel") or {}).get("mechanism_axes") == ["DDR", "MAPK", "PI3K", "VEGF", "HER2", "IO", "Efflux"]

    cell = (((cache.get("l2xl3") or {}).get("S1") or {}).get("X1")) or {}
    assert (cell.get("preview") or {}).get("top_drug") == "DrugA"


@pytest.mark.asyncio
async def test_preview_equals_bundle_topk_when_enabled():
    """
    Optional invariant test.

    This can be flaky if external dependencies (Evo2/Fusion/Literature) are unreachable,
    so it is OFF by default. Enable explicitly when running locally:
      AYESHA_PREVIEW_INVARIANT_LIVE=1 pytest -q tests/test_ayesha_scenario_previews.py -k invariant
    """
    if str(os.getenv("AYESHA_PREVIEW_INVARIANT_LIVE", "0")).lower() not in ("1", "true", "yes", "on"):
        pytest.skip("Live invariant test disabled (set AYESHA_PREVIEW_INVARIANT_LIVE=1)")

    from api.services.ayesha_fit.precompute import compute_all_previews_async
    from api.services.ayesha_fit.scenarios import L2_SCENARIOS, L3_SCENARIOS
    from api.services.ayesha_fit.builder import build_profile_for_level
    from api.services.ayesha_fit.service import run_therapy_fit_analysis

    cache = await compute_all_previews_async(force=True)
    l2_ids = list(L2_SCENARIOS.keys())
    l3_ids = list(L3_SCENARIOS.keys())
    assert l2_ids and l3_ids

    # Sample a couple to keep runtime bounded
    random.seed(42)
    for _ in range(2):
        l2 = random.choice(l2_ids)
        l3 = random.choice(l3_ids)
        entry = (((cache.get("l2xl3") or {}).get(l2) or {}).get(l3)) or {}
        preview = entry.get("preview") or {}

        profile = build_profile_for_level("l3", scenario_id=l2, l3_scenario_id=l3)
        res = await run_therapy_fit_analysis(profile, "L3", is_preview=True)
        top = (res.get("drugs") or [{}])[0]

        assert preview.get("top_drug") == (top.get("name") or top.get("drug") or "unknown")
        assert float(preview.get("efficacy_score") or 0.0) == float(top.get("efficacy_score") or 0.0)

