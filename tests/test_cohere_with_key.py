#!/usr/bin/env python3
"""Opt-in Cohere integration harness.

Import and pytest collection are deliberately side-effect free: no network call,
no process exit, no key printing. A live call requires both a syntactically
plausible key and COHERE_LIVE_TEST=1.
"""
from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from typing import Callable, Optional

import pytest

KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,200}$")
PLACEHOLDER_FRAGMENTS = ("your-key", "changeme", "placeholder", "example")


def classify_cohere_key(raw: Optional[str]) -> str:
    if raw is None:
        return "ABSENT"
    value = raw.strip()
    if not value:
        return "EMPTY"
    if not KEY_PATTERN.fullmatch(value) or any(x in value.lower() for x in PLACEHOLDER_FRAGMENTS):
        return "MALFORMED"
    return "VALID_SHAPE"


@dataclass(frozen=True)
class ProbeResult:
    provider_available: bool
    response_has_text: bool


async def run_cohere_probe(key: str, provider_factory: Optional[Callable] = None) -> ProbeResult:
    """Run one minimal probe; injectable factory keeps unit tests offline."""
    assert classify_cohere_key(key) == "VALID_SHAPE", "COHERE_KEY_MALFORMED"
    if provider_factory is None:
        from api.services.llm_provider.llm_abstract import LLMProvider, get_llm_provider
        provider = get_llm_provider(provider=LLMProvider.COHERE)
    else:
        provider = provider_factory()
    available = bool(provider and provider.is_available())
    if not available:
        return ProbeResult(False, False)
    response = await provider.chat(message="Reply with OK.", max_tokens=8, temperature=0.0)
    return ProbeResult(True, bool(getattr(response, "text", "").strip()))


def test_cohere_live_integration():
    raw = os.getenv("COHERE_API_KEY")
    state = classify_cohere_key(raw)
    if state in ("ABSENT", "EMPTY"):
        pytest.skip(f"COHERE_KEY_{state}: optional live integration credential not configured")
    assert state == "VALID_SHAPE", "COHERE_KEY_MALFORMED"
    if os.getenv("COHERE_LIVE_TEST") != "1":
        pytest.skip("COHERE_LIVE_OPT_IN_REQUIRED")
    result = asyncio.run(run_cohere_probe(raw.strip()))
    assert result.provider_available, "COHERE_PROVIDER_UNAVAILABLE"
    assert result.response_has_text, "COHERE_EMPTY_RESPONSE"
