"""Expose ``v3`` as the ``sl_agent`` package for tests that import ``sl_agent.*``."""

from __future__ import annotations

import sys
import types
from pathlib import Path

_v3_root = Path(__file__).resolve().parents[2]

if "sl_agent" not in sys.modules:
    _pkg = types.ModuleType("sl_agent")
    _pkg.__path__ = [str(_v3_root)]  # type: ignore[attr-defined]
    sys.modules["sl_agent"] = _pkg
