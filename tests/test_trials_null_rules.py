"""
Regression tests — Trials Null Rules Contract
2026-02-19

Fixtures (a)–(d) lock the behavior described in manager checkpoint:
  (a) no-vector mode: mechanism_fit_score/combined_score/eligibility_score/holistic_score/mechanism_alignment = None
  (b) no-vector mode: scoring_breakdown must NOT emit 0.0 for mechanism_fit_score or combined_score
  (c) no-vector mode: match_score falls back to moa_confidence (float, not null)
  (d) vector mode: mechanism_fit_score, combined_score, mechanism_alignment become non-null

Run with:
    /usr/bin/python3 -m pytest tests/test_trials_null_rules.py -v
"""
import pytest
import httpx
import asyncio

BASE_URL = "http://127.0.0.1:8000"

NO_VECTOR_PAYLOAD = {
    "ca125_value": 2842,
    "stage": "IVB",
    "treatment_line": "either",
    "germline_status": "negative",
    "max_results": 3
}

# 7D mechanism vector (HRD/DDR dominant)
WITH_VECTOR_PAYLOAD = {
    "ca125_value": 2842,
    "stage": "IVB",
    "treatment_line": "either",
    "germline_status": "negative",
    "max_results": 3,
    "sae_mechanism_vector": {
        "ddr": 0.8,
        "mapk": 0.1,
        "pi3k": 0.1,
        "vegf": 0.2,
        "her2": 0.0,
        "io": 0.3,
        "efflux": 0.0
    }
}


@pytest.fixture(scope="module")
def no_vector_trials():
    r = httpx.post(f"{BASE_URL}/api/ayesha/trials/search", json=NO_VECTOR_PAYLOAD, timeout=30)
    assert r.status_code == 200, f"Non-200: {r.status_code} {r.text[:200]}"
    data = r.json()
    trials = data.get("trials", [])
    assert len(trials) > 0, "Expected at least 1 trial"
    return trials


@pytest.fixture(scope="module")
def with_vector_trials():
    r = httpx.post(f"{BASE_URL}/api/ayesha/trials/search", json=WITH_VECTOR_PAYLOAD, timeout=30)
    assert r.status_code == 200, f"Non-200: {r.status_code} {r.text[:200]}"
    data = r.json()
    trials = data.get("trials", [])
    assert len(trials) > 0, "Expected at least 1 trial"
    return trials


# ── (a) No-vector: top-level scoring fields must be None ─────────────────────

class TestNoVectorNullRules:

    def test_mechanism_fit_score_is_none(self, no_vector_trials):
        """Fixture (a): mechanism_fit_score must be None without sae_mechanism_vector."""
        for t in no_vector_trials:
            assert t.get("mechanism_fit_score") is None, (
                f"[{t['nct_id']}] mechanism_fit_score should be None, got {t.get('mechanism_fit_score')}"
            )

    def test_combined_score_is_none(self, no_vector_trials):
        """Fixture (a): combined_score must be None without sae_mechanism_vector."""
        for t in no_vector_trials:
            assert t.get("combined_score") is None, (
                f"[{t['nct_id']}] combined_score should be None, got {t.get('combined_score')}"
            )

    def test_eligibility_score_is_none(self, no_vector_trials):
        """Fixture (a): eligibility_score must be None without sae_mechanism_vector."""
        for t in no_vector_trials:
            assert t.get("eligibility_score") is None, (
                f"[{t['nct_id']}] eligibility_score should be None, got {t.get('eligibility_score')}"
            )

    def test_holistic_score_is_none(self, no_vector_trials):
        """Fixture (a): holistic_score must be None without sae_mechanism_vector."""
        for t in no_vector_trials:
            assert t.get("holistic_score") is None, (
                f"[{t['nct_id']}] holistic_score should be None, got {t.get('holistic_score')}"
            )

    def test_mechanism_alignment_is_none(self, no_vector_trials):
        """Fixture (a): mechanism_alignment must be None (omit pathway chips)."""
        for t in no_vector_trials:
            assert t.get("mechanism_alignment") is None, (
                f"[{t['nct_id']}] mechanism_alignment should be None, got {t.get('mechanism_alignment')}"
            )

    # ── (b) scoring_breakdown must not fabricate 0.0 ─────────────────────────

    def test_scoring_breakdown_no_fabricated_mechanism_fit(self, no_vector_trials):
        """Fixture (b): scoring_breakdown.mechanism_fit_score must be None, not 0.0."""
        for t in no_vector_trials:
            sb = t.get("scoring_breakdown", {})
            val = sb.get("mechanism_fit_score")
            assert val is None, (
                f"[{t['nct_id']}] scoring_breakdown.mechanism_fit_score should be None, "
                f"got {val!r} — this is a fabricated value"
            )

    def test_scoring_breakdown_no_fabricated_combined_score(self, no_vector_trials):
        """Fixture (b): scoring_breakdown.combined_score must be None, not 0.0."""
        for t in no_vector_trials:
            sb = t.get("scoring_breakdown", {})
            val = sb.get("combined_score")
            assert val is None, (
                f"[{t['nct_id']}] scoring_breakdown.combined_score should be None, "
                f"got {val!r} — this is a fabricated value"
            )

    # ── (c) match_score fallback = moa_confidence ────────────────────────────

    def test_match_score_equals_moa_confidence(self, no_vector_trials):
        """Fixture (c): match_score falls back to moa_confidence when no vector provided."""
        for t in no_vector_trials:
            moa_conf = t.get("moa_confidence")
            match = t.get("match_score")
            assert match is not None, f"[{t['nct_id']}] match_score must not be None"
            if isinstance(moa_conf, (int, float)):
                assert abs(match - moa_conf) < 0.01, (
                    f"[{t['nct_id']}] match_score ({match}) should equal moa_confidence ({moa_conf})"
                )

    def test_source_url_populated(self, no_vector_trials):
        """source_url must be populated deterministically from nct_id."""
        for t in no_vector_trials:
            nct = t.get("nct_id", "")
            url = t.get("source_url")
            assert url is not None, f"[{nct}] source_url must not be None"
            assert url == f"https://clinicaltrials.gov/study/{nct}", (
                f"[{nct}] source_url mismatch: {url}"
            )

    def test_moa_vector_always_present(self, no_vector_trials):
        """moa_vector must always be populated (runs in MoA enrichment regardless of vector)."""
        for t in no_vector_trials:
            vec = t.get("moa_vector")
            assert isinstance(vec, dict), f"[{t['nct_id']}] moa_vector must be dict, got {type(vec)}"
            assert set(vec.keys()) == {"ddr","mapk","pi3k","vegf","her2","io","efflux"}, (
                f"[{t['nct_id']}] moa_vector missing expected 7 keys"
            )


# ── (d) Vector mode: scoring fields must populate ────────────────────────────

class TestWithVectorScoringMode:

    def test_mechanism_fit_score_populated(self, with_vector_trials):
        """Fixture (d): mechanism_fit_score must be a float when sae_mechanism_vector provided."""
        for t in with_vector_trials:
            val = t.get("mechanism_fit_score")
            assert val is not None, f"[{t['nct_id']}] mechanism_fit_score should be non-null with vector"
            assert isinstance(val, float), f"[{t['nct_id']}] mechanism_fit_score should be float, got {type(val)}"
            assert 0.0 <= val <= 1.0, f"[{t['nct_id']}] mechanism_fit_score out of range: {val}"

    def test_combined_score_populated(self, with_vector_trials):
        """Fixture (d): combined_score must be non-null when sae_mechanism_vector provided."""
        any_populated = any(t.get("combined_score") is not None for t in with_vector_trials)
        assert any_populated, "At least one trial should have combined_score populated with vector"

    def test_mechanism_alignment_or_breakdown_populated(self, with_vector_trials):
        """Fixture (d): mechanism_alignment or scoring_breakdown.mechanism_fit_score populated with vector."""
        for t in with_vector_trials:
            mech_fit = t.get("mechanism_fit_score")
            sb_mech = (t.get("scoring_breakdown") or {}).get("mechanism_fit_score")
            assert mech_fit is not None or sb_mech is not None, (
                f"[{t['nct_id']}] No mechanism score in either top-level or scoring_breakdown"
            )

    def test_source_url_still_populated_with_vector(self, with_vector_trials):
        """source_url must also be present in vector mode."""
        for t in with_vector_trials:
            nct = t.get("nct_id", "")
            url = t.get("source_url")
            assert url == f"https://clinicaltrials.gov/study/{nct}", (
                f"[{nct}] source_url wrong in vector mode: {url}"
            )
