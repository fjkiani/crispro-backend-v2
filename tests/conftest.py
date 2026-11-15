"""Pytest: ensure project root is on sys.path when running from this package."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--live-modal",
        action="store_true",
        default=False,
        help="Run tests marked live_modal (hits external Modal SAE network).",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "live_modal: hits external Modal SAE; skipped unless --live-modal or LIVE_MODAL=1",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    live = bool(config.getoption("--live-modal")) or os.environ.get("LIVE_MODAL", "").strip() in {
        "1",
        "true",
        "TRUE",
        "yes",
    }
    if live:
        return
    skip_live = pytest.mark.skip(reason="live Modal opt-in only: pass --live-modal or LIVE_MODAL=1")
    for item in items:
        if "live_modal" in item.keywords:
            item.add_marker(skip_live)
