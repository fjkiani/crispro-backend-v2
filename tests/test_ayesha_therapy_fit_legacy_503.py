"""Legacy ayesha_fit soft-import must raise HTTP 503 — never TypeError on None callables."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

import api.routers.ayesha_therapy_fit as router_mod


def test_require_ayesha_fit_legacy_returns_503_when_unavailable(monkeypatch):
    monkeypatch.setattr(router_mod, "_AYESHA_FIT_LEGACY_AVAILABLE", False)
    monkeypatch.setattr(router_mod, "_AYESHA_FIT_IMPORT_ERROR", "unit-test forced unavailable")
    monkeypatch.setattr(router_mod, "build_profile_for_level", None)
    monkeypatch.setattr(router_mod, "run_therapy_fit_analysis", None)
    monkeypatch.setattr(router_mod, "compute_all_previews_async", None)

    with pytest.raises(HTTPException) as exc_info:
        router_mod._require_ayesha_fit_legacy()

    assert exc_info.value.status_code == 503
    assert "Legacy ayesha_fit stack unavailable" in str(exc_info.value.detail)
    assert "unit-test forced unavailable" in str(exc_info.value.detail)


def test_require_ayesha_fit_legacy_returns_503_when_callable_is_none(monkeypatch):
    """Even if the availability flag is True, None callables must 503 (no TypeError)."""
    monkeypatch.setattr(router_mod, "_AYESHA_FIT_LEGACY_AVAILABLE", True)
    monkeypatch.setattr(router_mod, "_AYESHA_FIT_IMPORT_ERROR", "callable None")
    monkeypatch.setattr(router_mod, "build_profile_for_level", None)
    monkeypatch.setattr(router_mod, "run_therapy_fit_analysis", lambda *a, **k: {})
    monkeypatch.setattr(router_mod, "compute_all_previews_async", lambda *a, **k: None)

    with pytest.raises(HTTPException) as exc_info:
        router_mod._require_ayesha_fit_legacy()

    assert exc_info.value.status_code == 503
