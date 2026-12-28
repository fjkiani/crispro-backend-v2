"""Runtime settings for orchestrators.

Goal: centralize timeouts + base URLs (env overrides) so orchestrators aren't full of magic numbers.
"""

from __future__ import annotations

import os
from typing import Optional


def get_orchestrator_api_base_url() -> str:
    # Used only where internal HTTP calls remain (Task B aims to reduce these).
    return os.getenv("API_BASE_URL", "http://localhost:8000")


def get_self_service_api_base() -> str:
    """Base URL for this FastAPI process to call its own routes (e.g. /api/evo/*).

    On Render, ``PORT`` is often not 8000; defaulting to 127.0.0.1:8000 breaks in-process
    httpx calls.

    **Render:** Prefer same-container loopback first. A stale or wrong ``API_BASE_URL``
    (e.g. old ``*.onrender.com`` hostname, or ``http://localhost:8000`` while the app
    listens on ``$PORT``) produces httpx "All connection attempts failed" and turns off
    Evo receipts for SL / guidance. Public self-URL / hairpin is unnecessary for a
    single web service.

    Override loopback with ``SELF_SERVICE_API_BASE`` (full origin, no path) if you run
    split processes. Otherwise: ``API_BASE_URL`` → ``RENDER_EXTERNAL_URL`` →
    ``127.0.0.1:$PORT``.
    """
    port = os.getenv("PORT", "8000")
    loopback = f"http://127.0.0.1:{port}".rstrip("/")

    # Render: RENDER=true is documented but some stacks only set RENDER_SERVICE_ID / EXTERNAL_URL.
    on_render = (
        os.getenv("RENDER", "").lower() in ("true", "1", "yes")
        or bool(os.getenv("RENDER_SERVICE_ID", "").strip())
    )
    if on_render:
        override = os.getenv("SELF_SERVICE_API_BASE")
        if override:
            return override.rstrip("/")
        return loopback

    explicit = os.getenv("API_BASE_URL")
    if explicit:
        return explicit.rstrip("/")
    render = os.getenv("RENDER_EXTERNAL_URL")
    if render:
        return render.rstrip("/")
    return loopback


def resolve_sl_api_base(explicit: Optional[str] = None) -> str:
    """Base URL for SL EssentialityScorer → Evo from inside this FastAPI process.

    Client payloads often carry ``api_base=http://127.0.0.1:8000`` or a stale public
    Render hostname. On Render the app listens on ``$PORT`` (not 8000); loopback HTTP to
    :8000 produced ``evo_proxy`` ConnectError receipts and ``evo2_used: false`` while the
    v3 matrix still looked "positive". Unset/loopback bases normalize to
    ``get_self_service_api_base()`` so EssentialityScorer takes the in-process Evo path.
    """
    if explicit:
        from api.services.synthetic_lethality.essentiality_scorer import (
            _is_in_process_api_base,
        )

        raw = str(explicit).strip()
        if raw and not _is_in_process_api_base(raw):
            return raw.rstrip("/")
    return get_self_service_api_base()


def get_internal_http_timeout_seconds() -> float:
    # Conservative default for internal calls that may do heavy work.
    try:
        return float(os.getenv("ORCHESTRATOR_HTTP_TIMEOUT_SECONDS", "60.0"))
    except Exception:
        return 60.0


def get_code_version() -> str:
    # Prefer CI-provided values; fall back to "unknown" (deterministic).
    return (
        os.getenv("CODE_VERSION")
        or os.getenv("GIT_SHA")
        or os.getenv("COMMIT_SHA")
        or "unknown"
    )


def get_contract_version() -> str:
    # Bump manually when making breaking contract changes.
    return os.getenv("RESISTANCE_CONTRACT_VERSION", "resistance_contract_v1")

































