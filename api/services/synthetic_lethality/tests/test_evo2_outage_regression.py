"""Regression tests for Evo2 outage aftermath: cache poison, health, Gate-1 labels."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

import pytest

from api.routers import evo as evo_mod
from api.services.synthetic_lethality.models import (
    EssentialityLevel,
    GeneEssentialityScore,
    MutationInput,
    SyntheticLethalityRequest,
)
from api.services.synthetic_lethality.v3_contract.merge import (
    ANCHOR_GATE_NOT_ASSESSABLE,
    ANCHOR_GATE_SUPPRESSED,
    evaluate_anchor_gate,
    variant_passes_anchor_gate,
)


def _score(
    gene: str,
    *,
    nats: Optional[float],
    band: Optional[str],
    evo2_called: bool,
    evo2_disabled: bool = False,
) -> GeneEssentialityScore:
    flags: Dict[str, Any] = {
        "evo2_called": evo2_called,
        "evo2_disabled": evo2_disabled,
        "truncation": False,
        "frameshift": False,
        "splice": False,
    }
    if nats is not None:
        flags["evo2_delta_nats"] = nats
    if band is not None:
        flags["evo2_disruption_band"] = band
    return GeneEssentialityScore(
        gene=gene,
        essentiality_score=0.4,
        essentiality_level=EssentialityLevel.LOW,
        sequence_disruption=0.05,
        pathway_impact="",
        functional_consequence="",
        flags=flags,
        evo2_raw_delta=0.0,
        evo2_window_used=4096 if evo2_called else 0,
        confidence=0.8,
    )


@pytest.fixture
def isolated_evo_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(evo_mod, "_cache_dir", tmp_path)
    monkeypatch.setattr(evo_mod, "_cache_disable", False)
    monkeypatch.setattr(evo_mod, "_cache_persist", True)
    evo_mod._evo_cache.clear()
    yield tmp_path
    evo_mod._evo_cache.clear()


def test_failure_result_is_not_cached(isolated_evo_cache: Path):
    fail = {"min_delta": None, "provenance": {"fallback": "no_signal"}}
    indel = {"min_delta": None, "provenance": {"fallback": "indel_unscorable"}}
    key_fail = "failkey"
    key_indel = "indelkey"
    evo_mod._cache_result(key_fail, fail)
    evo_mod._cache_result_persist(key_fail, fail)
    evo_mod._cache_result(key_indel, indel)
    evo_mod._cache_result_persist(key_indel, indel)

    assert evo_mod._get_cached_result(key_fail) is None
    assert evo_mod._get_cached_result_persist(key_fail) is None
    assert evo_mod._get_cached_result(key_indel) is None
    assert evo_mod._get_cached_result_persist(key_indel) is None
    assert key_fail not in evo_mod._evo_cache
    assert key_indel not in evo_mod._evo_cache
    assert list(isolated_evo_cache.glob("*.json")) == []

    ok = {"min_delta": -0.0020366907119750977, "window_used": 4096, "provenance": {"method": "upstream"}}
    evo_mod._cache_result("okkey", ok)
    evo_mod._cache_result_persist("okkey", ok)
    assert evo_mod._get_cached_result("okkey")["min_delta"] == ok["min_delta"]
    persisted = evo_mod._get_cached_result_persist("okkey")
    assert persisted is not None
    assert persisted["min_delta"] == ok["min_delta"]


def test_poisoned_disk_entry_is_a_miss_and_selective_purge_keeps_good_scores(
    isolated_evo_cache: Path,
):
    poison_path = isolated_evo_cache / "poison.json"
    good_path = isolated_evo_cache / "good.json"
    poison_path.write_text(
        json.dumps(
            {
                "ts": 9_999_999_999,
                "value": {
                    "min_delta": None,
                    "provenance": {"fallback": "no_signal", "cache_hit": True, "cache_layer": "disk"},
                },
            }
        )
    )
    good_value = {"min_delta": -0.08, "window_used": 4096, "provenance": {"method": "upstream"}}
    good_path.write_text(json.dumps({"ts": 9_999_999_999, "value": good_value}))
    evo_mod._evo_cache["poison"] = (
        {"min_delta": None, "provenance": {"fallback": "no_signal"}},
        9_999_999_999,
    )

    assert evo_mod._get_cached_result("poison") is None
    assert evo_mod._get_cached_result_persist("poison") is None
    assert not poison_path.exists()

    poison_path.write_text(
        json.dumps({"ts": 9_999_999_999, "value": {"min_delta": None, "provenance": {"fallback": "no_signal"}}})
    )
    report = evo_mod.purge_poisoned_evo_cache()
    assert report["removed_disk"] >= 1
    assert not poison_path.exists()
    assert good_path.exists()
    kept = json.loads(good_path.read_text())["value"]
    assert kept["min_delta"] == good_value["min_delta"]

    report2 = evo_mod.purge_poisoned_evo_cache()
    assert report2["removed_disk"] == 0
    assert good_path.exists()


def test_health_aggregate_unavailable_when_all_models_unhealthy():
    models = {
        "evo2_1b": {"status": "unhealthy"},
        "evo2_7b": {"status": "error"},
        "evo2_40b": {"status": "unhealthy"},
    }
    status = evo_mod._aggregate_evo_health_status(models)
    assert status != "operational"
    assert status == "unavailable"


def test_health_aggregate_degraded_when_one_model_healthy():
    models = {
        "evo2_1b": {"status": "error"},
        "evo2_7b": {"status": "healthy"},
        "evo2_40b": {"status": "unhealthy"},
    }
    assert evo_mod._aggregate_evo_health_status(models) == "degraded"


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any):
        self.status_code = status_code
        self._payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)

    def json(self):
        if isinstance(self._payload, str):
            raise ValueError("not json")
        return self._payload


class _FakeAsyncClient:
    def __init__(self, routes: Dict[str, _FakeResponse], *args, **kwargs):
        self._routes = routes

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str):
        if url in self._routes:
            return self._routes[url]
        return _FakeResponse(404, "missing")

    async def post(self, url: str, json=None, headers=None):
        raise AssertionError(f"healthcheck must not POST a GPU job: {url}")


@pytest.mark.asyncio
async def test_health_endpoint_probes_openapi_and_reports_degraded(monkeypatch: pytest.MonkeyPatch):
    url_1b = "https://example.test/1b"
    url_7b = "https://example.test/7b"
    url_40b = "https://example.test/40b"
    monkeypatch.setattr(evo_mod, "EVO_URL_1B", url_1b)
    monkeypatch.setattr(evo_mod, "EVO_URL_7B", url_7b)
    monkeypatch.setattr(evo_mod, "EVO_URL_40B", url_40b)

    openapi_ok = {
        "paths": {
            "/score_delta": {},
            "/score_variant": {},
            "/score_variant_multi": {},
            "/score_variant_exon": {},
        }
    }
    routes = {
        f"{url_1b}/openapi.json": _FakeResponse(503, "workspace disabled"),
        f"{url_7b}/openapi.json": _FakeResponse(200, openapi_ok),
        f"{url_40b}/openapi.json": _FakeResponse(404, "missing"),
        f"{url_7b}/health": _FakeResponse(404, "no health route"),
    }

    def _client_factory(*args, **kwargs):
        return _FakeAsyncClient(routes, *args, **kwargs)

    monkeypatch.setattr(evo_mod.httpx, "AsyncClient", _client_factory)
    payload = await evo_mod.evo_health()
    assert payload["models"]["evo2_7b"]["status"] == "healthy"
    assert payload["models"]["evo2_1b"]["status"] == "unhealthy"
    assert payload["status"] != "operational"
    assert payload["status"] == "degraded"
    assert payload["probe"] == "/openapi.json"


@pytest.mark.asyncio
async def test_health_endpoint_not_operational_when_all_probes_fail(monkeypatch: pytest.MonkeyPatch):
    url_1b = "https://example.test/1b"
    url_7b = "https://example.test/7b"
    url_40b = "https://example.test/40b"
    monkeypatch.setattr(evo_mod, "EVO_URL_1B", url_1b)
    monkeypatch.setattr(evo_mod, "EVO_URL_7B", url_7b)
    monkeypatch.setattr(evo_mod, "EVO_URL_40B", url_40b)
    routes = {
        f"{url_1b}/openapi.json": _FakeResponse(503, "disabled"),
        f"{url_7b}/openapi.json": _FakeResponse(404, "missing"),
        f"{url_40b}/openapi.json": _FakeResponse(500, "boom"),
    }

    def _client_factory(*args, **kwargs):
        return _FakeAsyncClient(routes, *args, **kwargs)

    monkeypatch.setattr(evo_mod.httpx, "AsyncClient", _client_factory)
    payload = await evo_mod.evo_health()
    assert payload["status"] != "operational"
    assert payload["status"] == "unavailable"
    assert all(row["status"] != "healthy" for row in payload["models"].values())


def test_null_score_suppression_is_not_assessable_not_benign():
    mutation = MutationInput(gene="PDGFRA", hgvs_p="p.?", consequence="missense_variant")
    score = _score("PDGFRA", nats=None, band=None, evo2_called=False)
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is False
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[mutation], disease="gist"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_NOT_ASSESSABLE
    assert gate["details"][0]["suppress_reason"] == ANCHOR_GATE_NOT_ASSESSABLE
    assert gate["anchor_gate"] != ANCHOR_GATE_SUPPRESSED
    assert "PDGFRA" in gate["suppressed_genes"]
    assert gate["passing_genes"] == []


def test_real_subthreshold_score_still_benign_suppressed():
    mutation = MutationInput(gene="BRCA1", hgvs_p="p.E1038G", consequence="missense_variant")
    score = _score("BRCA1", nats=0.61, band="LOW_OR_BENIGN_RANGE", evo2_called=True)
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is False
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[mutation], disease="ovarian"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_SUPPRESSED
    assert gate["details"][0]["suppress_reason"] == ANCHOR_GATE_SUPPRESSED
    assert gate["anchor_gate"] != ANCHOR_GATE_NOT_ASSESSABLE
