"""
Audit test: N0147 adjuvant stratum is surfaced as a LABELED reference stratum and
is NEVER pooled into the metastatic efficacy prediction.

Context
-------
N0147 / Alliance-161 (NCT00079274) is an ADJUVANT stage III resected colon trial.
Adjuvant anti-EGFR effect (cetuximab DFS HR ~1.21, numerically harmful even in
KRAS-WT) reverses sign relative to the metastatic setting (RAS-WT 1L PFS HR ~0.73).
Pooling adjuvant into metastatic would corrupt the metastatic estimate, so the
engine treats non-metastatic settings as out-of-scope (Gate-1 fail) for the
metastatic predictor. The correct integration (not a refusal): surface it as a
labeled adjuvant reference stratum, structurally decoupled from ``predict()``.

These tests assert both halves of the contract:
  1. The stratum is surfaced, correctly labeled ADJUVANT + pooled_into_metastatic=False.
  2. The metastatic ``predict()`` output contains NO adjuvant/N0147 marker (non-pooling),
     including a structural guarantee that ``predict``'s code path never touches it.
"""
import inspect
from dataclasses import asdict

import pytest

from api.services.efficacy_orchestrator import create_efficacy_orchestrator, EfficacyRequest
from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
from api.services.efficacy_orchestrator.models import EfficacyResponse
from api.services.efficacy_orchestrator.adjuvant_strata import (
    load_adjuvant_reference_strata,
    assert_not_pooled,
    scan_for_adjuvant_leakage,
    ADJUVANT_MARKERS,
    SETTING_ADJUVANT,
)


# ---------------------------------------------------------------------------
# 1. Stratum is surfaced and correctly labeled
# ---------------------------------------------------------------------------
def test_adjuvant_stratum_surfaced_and_labeled():
    orch = create_efficacy_orchestrator()
    payload = orch.get_adjuvant_reference_strata()

    # Explicit non-pooling labels
    assert payload["setting"] == SETTING_ADJUVANT == "ADJUVANT"
    assert payload["pooled_into_metastatic"] is False
    assert "out-of-scope" in payload["out_of_scope_reason"].lower()

    # The N0147 source stratum is present and identifiable
    assert len(payload["strata"]) == 1
    n0147 = payload["strata"][0]
    assert "N0147" in n0147["trial"]
    assert "NCT00079274" in n0147["trial"]
    assert "ADJUVANT" in n0147["STRATUM_LABEL"]
    assert "NEVER pooled" in n0147["STRATUM_LABEL"]

    # Published anchor + replication concordance preserved (evidence integrity)
    anchor = n0147["published_anchor"]
    assert "10.1001/jama.2012.385" in anchor["ref"]
    assert "1.21" in anchor["KRAS_WT_DFS_HR"]
    assert "CONCORDANT" in n0147["replication_concordance"]


# ---------------------------------------------------------------------------
# 2. Guard rejects anything that would pool adjuvant into metastatic
# ---------------------------------------------------------------------------
def test_guard_rejects_pooling():
    good = load_adjuvant_reference_strata()
    assert_not_pooled(good)  # does not raise

    # Flipping the invariant must be rejected
    pooled = dict(good)
    pooled["pooled_into_metastatic"] = True
    with pytest.raises(ValueError):
        assert_not_pooled(pooled)

    # Truthy-but-not-False (e.g. accidental string) must also be rejected
    pooled2 = dict(good)
    pooled2["pooled_into_metastatic"] = "no"
    with pytest.raises(ValueError):
        assert_not_pooled(pooled2)

    # Mislabeled setting must be rejected
    mislabeled = dict(good)
    mislabeled["setting"] = "METASTATIC"
    with pytest.raises(ValueError):
        assert_not_pooled(mislabeled)


# ---------------------------------------------------------------------------
# 3a. The leakage scanner actually works (guards against a vacuous negative test)
# ---------------------------------------------------------------------------
def test_leakage_scanner_detects_adjuvant_markers_in_stratum():
    payload = load_adjuvant_reference_strata()
    found = scan_for_adjuvant_leakage(payload)
    # The adjuvant payload itself MUST trip the scanner — otherwise a clean
    # predict() scan below would be meaningless.
    assert "N0147" in found
    assert "NCT00079274" in found
    assert len(found) >= 3


# ---------------------------------------------------------------------------
# 3b. Structural guarantee: predict()'s code path never references adjuvant logic
# ---------------------------------------------------------------------------
def test_predict_source_does_not_touch_adjuvant():
    src = inspect.getsource(EfficacyOrchestrator.predict).lower()
    assert "adjuvant" not in src
    assert "n0147" not in src
    assert "get_adjuvant_reference_strata" not in src


# ---------------------------------------------------------------------------
# 3c. Structural guarantee: no EfficacyResponse field can carry adjuvant strata
# ---------------------------------------------------------------------------
def test_efficacy_response_has_no_adjuvant_field():
    field_names = set(EfficacyResponse.__dataclass_fields__.keys())
    for name in field_names:
        low = name.lower()
        assert "adjuvant" not in low
        assert "n0147" not in low
        assert "stratum" not in low and "strata" not in low


# ---------------------------------------------------------------------------
# 3d. Runtime guarantee: a metastatic predict() output carries NO adjuvant marker
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_predict_output_never_contains_adjuvant_data(monkeypatch):
    orch = create_efficacy_orchestrator()

    # Hermetic: no network / evo2. Empty seq_scores makes predict() return early
    # with an empty-drugs response (mirrors tests/efficacy/test_efficacy_ablations.py).
    async def fake_score_sequences(request, feature_flags):
        return [], {"engine_used": "test-hermetic"}

    monkeypatch.setattr(orch.sequence_processor, "score_sequences", fake_score_sequences)

    req = EfficacyRequest(
        mutations=[{"gene": "KRAS", "hgvs_p": "p.G12D"}],
        disease="colorectal_cancer",  # metastatic-context request
        options={"adaptive": False, "ensemble": False},
        include_calibration_snapshot=False,
    )

    resp = await orch.predict(req)
    assert isinstance(resp, EfficacyResponse)

    # Serialize the ENTIRE response and scan every string for adjuvant markers.
    leaked = scan_for_adjuvant_leakage(asdict(resp))
    assert leaked == [], (
        f"Metastatic predict() output leaked adjuvant markers {leaked} — "
        "N0147/adjuvant data must never be pooled into a metastatic prediction."
    )
