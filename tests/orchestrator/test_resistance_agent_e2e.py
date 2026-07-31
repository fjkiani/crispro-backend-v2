"""
E2E contract tests for run_resistance_agent (upload-path resistance analysis).

RES-E2E-B0/B1: these tests would have caught the two stacked production breakages
that left POST /orchestrate/full/upload -> resistance dark on origin/main:
  B0  circular self-import in utils/serialization.py (ImportError)
  B1  calls to nonexistent predict_platinum_resistance / predict_mm_resistance
      (AttributeError) — replaced with the real predict_resistance entry.

Anchored, not PASS/FAIL theater: asserts measured engine behavior (a real
ResistancePrediction legacy dict with risk_level, probability, detected_genes).
"""
import pytest

from api.services.orchestrator import PatientState
from api.services.orchestrator.agents.resistance_agent import run_resistance_agent


def _state(mutations, disease="ovarian", profile=None):
    s = PatientState(patient_id="E2E-TEST")
    s.mutations = mutations
    s.disease = disease
    s.patient_profile = profile or {}
    return s


@pytest.mark.asyncio
async def test_resistance_agent_executes_and_returns_real_prediction():
    """B0+B1 regression: agent must run end-to-end without Import/AttributeError."""
    state = _state(
        mutations=[{"gene": "NF1", "hgvs_p": "p.R1513*", "vaf": 0.38}],
        profile={"prior_therapies": [{"name": "carboplatin"}]},
    )
    result = await run_resistance_agent(state)

    assert isinstance(result, dict), f"expected dict, got {type(result)}"
    # Measured engine output present
    assert "risk_level" in result
    assert "probability" in result
    assert 0.0 <= result["probability"] <= 1.0
    # NF1 is a known platinum-resistance driver (MAPK escape) -> must surface
    genes = [g.get("gene") for g in result.get("detected_genes", [])]
    assert "NF1" in genes, f"NF1 driver not surfaced in detected_genes: {genes}"


@pytest.mark.asyncio
async def test_resistance_agent_treatment_naive_is_not_applicable():
    """stratify_risk forces NOT_APPLICABLE when treatment-naive (honest, not fabricated)."""
    state = _state(
        mutations=[{"gene": "NF1", "hgvs_p": "p.R1513*", "vaf": 0.38}],
        profile={},  # no prior therapy
    )
    result = await run_resistance_agent(state)
    assert result.get("risk_level") == "NOT_APPLICABLE"


@pytest.mark.asyncio
async def test_resistance_agent_no_fabricated_methods():
    """B1: service must expose predict_resistance and NOT the phantom methods."""
    from api.services.resistance_prophet_service import get_resistance_prophet_service
    svc = get_resistance_prophet_service()
    assert hasattr(svc, "predict_resistance")
    assert not hasattr(svc, "predict_platinum_resistance")
    assert not hasattr(svc, "predict_mm_resistance")


@pytest.mark.asyncio
async def test_serialization_util_importable():
    """B0: dataclass_to_dict must import cleanly (no circular self-import)."""
    from api.services.orchestrator.utils.serialization import dataclass_to_dict, convert_value
    assert callable(dataclass_to_dict) and callable(convert_value)
