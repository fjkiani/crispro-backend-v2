"""Meter M4: Strict Evo2 Model URL Resolution & SHA-256 Cache Isolation Tests (RUO).

Verifies:
  1. `get_strict_model_url("evo2_7b")` fails closed (`ok=False`) when `EVO_URL_7B` is unset
     OR points to the `evo2_1b` Modal endpoint while `EVO_ALLOW_MODEL_FALLBACK=0`.
  2. `/api/evo/score_variant_multi` and `/api/evo/score_variant_exon` return HTTP 503
     (never silently substituting 1B deltas under `model="evo2_7b"`).
  3. When `EVO_ALLOW_MODEL_FALLBACK=1`, `_resolve_model_context("evo2_7b")` explicitly
     resolves `actual_model="evo2_1b"`, `degraded_from_requested_model=True`, and hashes
     under `evo2_1b` so cache keys can never poison `evo2_7b`.
  4. `_get_cache_key` produces orthogonal 64-hex SHA-256 digests across `(model_id, endpoint, window, url)`.
  5. `~/.cache/oncology_evo/` contains zero poisoned `evo2_7b`-labeled `1b`-endpoint entries.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from api.config import get_strict_model_url
from api.routers.evo import (
    _get_cache_key,
    _resolve_model_context,
    score_variant_exon,
    score_variant_multi,
)


def test_strict_url_fails_closed_when_7b_missing_or_aliased_to_1b(monkeypatch: pytest.MonkeyPatch) -> None:
    url_1b = "https://crispro--evo-service-evoservice1b-api-1b.modal.run"
    monkeypatch.setenv("EVO_URL_1B", url_1b)
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.setenv("EVO_ALLOW_MODEL_FALLBACK", "0")

    res_missing = get_strict_model_url("evo2_7b")
    assert res_missing["ok"] is False
    assert res_missing["resolved_model"] is None
    assert res_missing["url"] is None

    # Even if someone misconfigures EVO_URL_7B == EVO_URL_1B, strict guard rejects it
    monkeypatch.setenv("EVO_URL_7B", url_1b)
    res_aliased = get_strict_model_url("evo2_7b")
    assert res_aliased["ok"] is False
    assert "evo2_1b endpoint" in str(res_aliased["error"])


@pytest.mark.asyncio
async def test_evo_endpoints_raise_503_on_unconfigured_7b(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVO_URL_1B", "https://crispro--evo-service-evoservice1b-api-1b.modal.run")
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.setenv("EVO_ALLOW_MODEL_FALLBACK", "0")

    payload = {
        "assembly": "GRCh38",
        "chrom": "17",
        "pos": 7675088,
        "ref": "C",
        "alt": "T",
        "model_id": "evo2_7b",
    }
    with pytest.raises(HTTPException) as exc_multi:
        await score_variant_multi(payload)
    assert exc_multi.value.status_code == 503

    with pytest.raises(HTTPException) as exc_exon:
        await score_variant_exon({**payload, "flank": 600})
    assert exc_exon.value.status_code == 503


def test_explicit_fallback_never_labels_1b_as_7b(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVO_URL_1B", "https://crispro--evo-service-evoservice1b-api-1b.modal.run")
    monkeypatch.setenv("EVO_URL_7B", "")
    monkeypatch.setenv("EVO_ALLOW_MODEL_FALLBACK", "1")

    ctx = _resolve_model_context("evo2_7b")
    assert ctx["requested_model"] == "evo2_7b"
    assert ctx["actual_model"] == "evo2_1b"
    assert ctx["degraded_from_requested_model"] is True
    assert "evoservice1b" in ctx["base_url"]


def test_sha256_cache_key_orthogonality() -> None:
    url_1b = "https://crispro--evo-service-evoservice1b-api-1b.modal.run"
    url_7b = "https://crispro--evo-service-evoservice7b-api-7b.modal.run"

    k_base = _get_cache_key("17", 7675088, "C", "T", "evo2_1b", "score_variant_multi", assembly="GRCh38", base_url=url_1b, window="1024,2048")
    k_model = _get_cache_key("17", 7675088, "C", "T", "evo2_7b", "score_variant_multi", assembly="GRCh38", base_url=url_7b, window="1024,2048")
    k_method = _get_cache_key("17", 7675088, "C", "T", "evo2_1b", "score_variant_exon", assembly="GRCh38", base_url=url_1b, window="1024,2048")
    k_win = _get_cache_key("17", 7675088, "C", "T", "evo2_1b", "score_variant_multi", assembly="GRCh38", base_url=url_1b, window="128,256,512,1024,2048")
    k_url = _get_cache_key("17", 7675088, "C", "T", "evo2_1b", "score_variant_multi", assembly="GRCh38", base_url=url_7b, window="1024,2048")

    keys = {k_base, k_model, k_method, k_win, k_url}
    assert len(keys) == 5
    for k in keys:
        assert len(k) == 64


def test_local_evo_cache_has_zero_poisoned_7b_entries() -> None:
    cache_dir = Path.home() / ".cache" / "oncology_evo"
    if not cache_dir.exists():
        return
    poisoned = []
    for f in sorted(cache_dir.glob("*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        prov = doc.get("provenance") or {}
        model_lbl = str(prov.get("model") or doc.get("model_used") or "")
        url_lbl = str(prov.get("url") or doc.get("upstream_service") or "").lower()
        if model_lbl == "evo2_7b" and ("1b" in url_lbl or "evoservice1b" in url_lbl):
            poisoned.append(f.name)
    assert poisoned == [], f"Poisoned 7b-on-1b cache files found: {poisoned}"
