"""
Canonical AK/ovarian bundle trace harness (no server).

Purpose:
  - Execute the canonical bundle L1 assembly steps via direct function calls
  - Capture what is computed vs defaulted vs policy-overlay
  - Provide receipts for docs/audits/ayesha_bundle_overread_risk_case.md

Run:
  cd oncology-backend-minimal && PYTHONPATH=. pytest tests/audit/test_ayesha_bundle_overread_trace.py -v -s
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from dataclasses import asdict, is_dataclass
from typing import Any, Dict

import pytest

from api.routers.ayesha_therapy_fit import (
    _apply_therapy_fit_adjustment,
    _compute_io_harm_prevention,
    _compute_resistance_gate,
)
from api.services.ayesha_fit.builder import build_profile_for_level, determine_required_tests
from api.services.ayesha_fit.service import run_therapy_fit_analysis


def _to_jsonable(x: Any) -> Any:
    if is_dataclass(x):
        return asdict(x)
    if hasattr(x, "model_dump"):
        return x.model_dump()
    if hasattr(x, "dict"):
        return x.dict()
    if isinstance(x, (list, dict, str, int, float, bool)) or x is None:
        return x
    if hasattr(x, "__dict__"):
        return dict(x.__dict__)
    return str(x)


@pytest.mark.asyncio
async def test_trace_bundle_l1_overread_case_smoke(tmp_path):
    """
    This is not a correctness test of biology.
    It is a harness to produce a reproducible trace artifact.
    """
    profile = build_profile_for_level("l1")

    efficacy = await run_therapy_fit_analysis(
        profile=profile,
        level="L1",
        is_preview=False,
        efficacy_options_override=None,  # L1 uses internal defaults
    )

    resistance_gate = await _compute_resistance_gate(profile)
    drugs_with_fit = _apply_therapy_fit_adjustment(efficacy.get("drugs", []), resistance_gate)

    io_harm = None
    try:
        io_harm = _compute_io_harm_prevention(profile, efficacy)
    except Exception as e:
        io_harm = {"error": str(e)}

    tests_needed = determine_required_tests(build_profile_for_level("l1"))

    artifact = {
        "request": {
            "endpoint": "/api/ayesha/therapy-fit/bundle?level=l1",
            "body": {},
            "notes": [
                "This harness calls underlying functions directly (no FastAPI server).",
                "Efficacy uses L1 defaults from run_therapy_fit_analysis (may enable heuristic sequence scoring).",
            ],
        },
        "profile_l1": _to_jsonable(profile),
        "efficacy_l1": _to_jsonable(efficacy),
        "resistance_gate_l1": _to_jsonable(resistance_gate),
        "io_harm_prevention_l1": _to_jsonable(io_harm),
        "drugs_with_final_score_l1": _to_jsonable(drugs_with_fit[:10]),
        "tests_needed": _to_jsonable(tests_needed),
    }

    out_path = tmp_path / "ayesha_bundle_trace_l1.json"
    out_path.write_text(json.dumps(artifact, indent=2, sort_keys=True))

    # Optional: persist audit artifact into repo for docs.
    # Disabled by default to keep tests side-effect free in CI.
    if str(os.getenv("WRITE_AUDIT_ARTIFACTS", "0")).strip().lower() in ("1", "true", "yes", "on"):
        repo_root = Path(__file__).resolve().parents[2]  # oncology-backend-minimal/
        artifacts_dir = repo_root / "docs" / "audits" / "artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        stable_path = artifacts_dir / "ayesha_bundle_overread_trace_l1.json"
        stable_path.write_text(json.dumps(artifact, indent=2, sort_keys=True))

    # Minimal assertions: harness ran and produced expected top-level keys.
    assert isinstance(artifact["profile_l1"], dict)
    assert isinstance(artifact["efficacy_l1"], dict)
    assert isinstance(artifact["resistance_gate_l1"], dict)
    assert isinstance(artifact["tests_needed"], list)

