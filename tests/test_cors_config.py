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
