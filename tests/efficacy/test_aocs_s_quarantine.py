"""
AOCS OV-PLATINUM-01 sequence (S) quarantine — RUO integrity tests.

Verifies that the externally-tested-and-not-promoted S candidate (patient-level
max sequence_disruption over HRR SNVs; evo2_1b_base/conditional_ll) cannot contribute
to efficacy/Therapy-Fit scoring in the platinum/ovarian context, that other indications
are unaffected, that no heuristic fake S is substituted, that confidence caps are
unchanged, and that no forbidden overclaim language is emitted.

Scope note: these are unit tests at the drug-scoring-loop + honesty-guard level, which is
exactly where the quarantine and the RUO surface live. They deliberately avoid the full
orchestrator harness (which has a pre-existing stale async monkeypatch unrelated to this
change).
"""
import asyncio
import pytest

from api.services.efficacy_orchestrator.models import EfficacyRequest, DrugScoreResult
from api.services.efficacy_orchestrator.helpers.drug_scoring_loop import (
    score_drugs_in_panel,
    _aocs_s_quarantine_applies,
    _aocs_s_quarantine_provenance,
    AOCS_S_QUARANTINE_STATUS,
)
from api.services.efficacy_orchestrator.ruo_honesty import (
    build_ruo_status,
    find_forbidden_claims,
    assert_no_forbidden_claims,
    RUO_DISCLAIMER,
    FORBIDDEN_CLAIM_SUBSTRINGS,
)


# ── Fakes ────────────────────────────────────────────────────────────────────
class FakeSeqScore:
    """A non-trivial sequence score (would lift S if allowed to contribute)."""
    def __init__(self, gene="BRCA1", disruption=0.85, pct=0.9):
        self.variant = {"gene": gene}
        self.scoring_mode = "evo2"
        self.scoring_strategy = {"source": "test"}
        self.calibrated_seq_percentile = pct
        self.sequence_disruption = disruption


class RecordingDrugScorer:
    """Captures the seq_scores actually passed into score_drug per drug."""
    def __init__(self):
        self.calls = []

    async def score_drug(self, drug, seq_scores, pathway_scores, evidence_result,
                         clinvar_result, insights, confidence_config, disease,
                         include_fda_badges=False, sl_result=None):
        # record the S signal the scorer sees
        s_seq = seq_scores[0].sequence_disruption if seq_scores else 0.0
        self.calls.append({
            "drug": drug["name"],
            "n_seq_scores": len(seq_scores or []),
            "s_seq": s_seq,
            "disease": disease,
        })
        return DrugScoreResult(
            name=drug["name"],
            moa=drug.get("moa", ""),
            efficacy_score=0.3,
            confidence=0.5,
            evidence_tier="moderate",
            badges=[],
            evidence_strength=0.0,
            citations=[],
            citations_count=0,
            clinvar={"classification": None, "review_status": None, "prior": 0.0},
            evidence_manifest={},
            insights={},
            rationale=[],
            meets_evidence_gate=True,
            insufficient_signal=False,
        )


def _panel():
    return [{"name": "Olaparib", "moa": "PARP inhibitor"},
            {"name": "Carboplatin", "moa": "platinum agent"}]


def _run(request, disease):
    scorer = RecordingDrugScorer()
    seq_scores = [FakeSeqScore()]
    drugs_out = asyncio.get_event_loop().run_until_complete(
        score_drugs_in_panel(
            drug_scorer=scorer,
            panel=_panel(),
            seq_scores=seq_scores,
            pathway_scores={"ddr": 0.003},
            evidence_results=[None, None],
            clinvar_result=None,
            insights=None,
            confidence_config={},
            panel_disease=disease,
            request=request,
            sl_result=None,
            cohort_signals=None,
            fast_mode=False,
        )
    )
    return scorer, drugs_out


# ── 1. S quarantined in platinum/ovarian context ─────────────────────────────
def test_s_forced_to_zero_in_ovarian_context():
    req = EfficacyRequest(mutations=[], disease="ovarian_cancer", ablation_mode="SPE")
    scorer, drugs_out = _run(req, "ovarian_cancer")
    # scorer must have seen S masked (weight 0) for every drug
    assert all(c["n_seq_scores"] == 0 for c in scorer.calls), scorer.calls
    assert all(c["s_seq"] == 0.0 for c in scorer.calls), scorer.calls
    # provenance stamped on each drug
    for d in drugs_out:
        assert d.get("s_quarantine", {}).get("status") == AOCS_S_QUARANTINE_STATUS
        assert d["s_quarantine"]["weight"] == 0.0
        assert d["s_quarantine"]["heuristic_substituted"] is False


def test_s_quarantine_triggers_on_hgsoc_panel_and_platinum_flag():
    # panel disease HGSOC
    req1 = EfficacyRequest(mutations=[], disease=None, ablation_mode="SPE")
    s1, _ = _run(req1, "HGSOC")
    assert all(c["n_seq_scores"] == 0 for c in s1.calls)
    # tumor_context platinum flag
    req2 = EfficacyRequest(mutations=[], disease=None, ablation_mode="SPE",
                           tumor_context={"platinum_context": True})
    s2, _ = _run(req2, "")
    assert all(c["n_seq_scores"] == 0 for c in s2.calls)


# ── 2. S still active in a non-quarantined context ───────────────────────────
def test_s_active_in_non_ovarian_context():
    req = EfficacyRequest(mutations=[], disease="melanoma", ablation_mode="SPE")
    scorer, drugs_out = _run(req, "melanoma")
    # S must NOT be masked for melanoma (contributes as normal)
    assert all(c["n_seq_scores"] == 1 for c in scorer.calls), scorer.calls
    assert all(c["s_seq"] == 0.85 for c in scorer.calls), scorer.calls
    # no quarantine provenance stamped
    for d in drugs_out:
        assert "s_quarantine" not in d


# ── 3. PE / S-masked SPE still returns product ───────────────────────────────
def test_pe_ablation_still_returns_drugs_ovarian():
    # Explicit PE ablation in ovarian context: still returns scored drugs
    req = EfficacyRequest(mutations=[], disease="ovarian_cancer", ablation_mode="PE")
    scorer, drugs_out = _run(req, "ovarian_cancer")
    assert len(drugs_out) == 2
    for d in drugs_out:
        assert d["evidence_tier"] == "moderate"
        assert "confidence" in d


# ── 4. Quarantine decision helper is context-tight ───────────────────────────
def test_quarantine_predicate_scope():
    assert _aocs_s_quarantine_applies(EfficacyRequest(mutations=[], disease="ovarian_cancer"), "") is True
    assert _aocs_s_quarantine_applies(EfficacyRequest(mutations=[], disease=None), "HGSOC") is True
    assert _aocs_s_quarantine_applies(EfficacyRequest(mutations=[], disease="melanoma"), "") is False
    assert _aocs_s_quarantine_applies(EfficacyRequest(mutations=[], disease=None), "") is False


# ── 5. No fabricated scorer-B metrics in provenance ──────────────────────────
def test_provenance_has_no_scorer_b_auroc():
    prov = _aocs_s_quarantine_provenance()
    # only scorer A metric present; scorer identity is 1b conditional
    assert prov["scorer"] == "evo2_1b_base/conditional_ll"
    assert prov["auroc"] == 0.595
    # no key implies a 7B verdict
    flat = str(prov).lower()
    assert "7b" not in flat
    assert "evo2_7b" not in flat


# ── 6. No forbidden language; required RUO elements present ───────────────────
def test_ruo_status_quarantined_is_honest_and_clean():
    status = build_ruo_status(True)
    # required elements
    assert status["ruo"] is True
    assert status["ruo_disclaimer"] == RUO_DISCLAIMER
    assert status["sequence_status"] == "EXTERNALLY_TESTED_NOT_PROMOTED"
    assert status["clinically_validated"] is False
    assert status["predictive_biomarker"] is False
    assert "aocs_null_summary" in status
    # forbidden language absent from the whole block
    assert find_forbidden_claims(status) == []


def test_forbidden_language_is_detected():
    dirty = {
        "a": "Evo2 validated for platinum",
        "b": "This is a predictive biomarker",
        "c": "clinically validated assay",
        "d": "predicted OS 84.1 months",
    }
    hits = find_forbidden_claims(dirty)
    assert len(hits) >= 4
    with pytest.raises(AssertionError):
        assert_no_forbidden_claims(dirty)


def test_full_quarantined_drug_output_has_no_forbidden_language():
    req = EfficacyRequest(mutations=[], disease="ovarian_cancer", ablation_mode="SPE")
    _, drugs_out = _run(req, "ovarian_cancer")
    # the quarantine provenance + a simulated top-level ruo_status must be clean
    payload = {"drugs": drugs_out, "provenance": {"ruo_status": build_ruo_status(True)}}
    assert_no_forbidden_claims(payload)


# ── 7. Confidence capping unchanged (quarantine must not perturb caps) ────────
def test_confidence_capping_levels_unchanged():
    from api.services.efficacy_orchestrator.confidence_capping import apply_confidence_capping
    # L0: completeness < 0.3 -> cap 0.4
    capped, r = apply_confidence_capping(0.95, {"completeness_score": 0.1})
    assert capped == 0.4 and r["level"] == "L0" and r["cap"] == 0.4
    # L1: 0.3 <= completeness < 0.7 -> cap 0.6
    capped, r = apply_confidence_capping(0.95, {"completeness_score": 0.5})
    assert capped == 0.6 and r["level"] == "L1" and r["cap"] == 0.6
    # L2: completeness >= 0.7 -> no cap
    capped, r = apply_confidence_capping(0.95, {"completeness_score": 0.9})
    assert capped == 0.95 and r["level"] == "L2" and r["verdict"] == "NO_CAP"
    # below-cap confidence is never raised
    capped, r = apply_confidence_capping(0.2, {"completeness_score": 0.1})
    assert capped == 0.2


def test_quarantine_does_not_raise_confidence():
    # In the quarantined ovarian context S contributes 0; confidence cannot exceed the
    # non-S baseline the scorer returns (0.5 here). The quarantine adds no positive signal.
    req = EfficacyRequest(mutations=[], disease="ovarian_cancer", ablation_mode="SPE")
    _, drugs_out = _run(req, "ovarian_cancer")
    assert all(d["confidence"] <= 0.5 + 1e-9 for d in drugs_out)
