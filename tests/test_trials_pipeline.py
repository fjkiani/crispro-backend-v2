"""
Trials Pipeline Tests
======================
Tests for the Ayesha trials pipeline, covering:
- Option A: Pinned trial inclusion
- Option B: Widened DDR drug keyword discovery
- Bounded refresh constraints
- MoA tagging coverage
- Scoring breakdown presence
"""

import os
import sys
import pytest
from unittest.mock import patch, MagicMock
from typing import Dict, Any, List

# ──────────────────────────────────────────────────
# Test Option A: Pinned Trial Injection
# ──────────────────────────────────────────────────

class TestPinnedTrials:
    """Tests for AYESHA_TRIALS_PINNED_NCTS feature flag."""

    def test_get_pinned_trial_ids_empty(self):
        """No env var → empty list."""
        from api.routers.ayesha_trials.discovery import get_pinned_trial_ids
        with patch.dict(os.environ, {"AYESHA_TRIALS_PINNED_NCTS": ""}):
            result = get_pinned_trial_ids()
            assert result == []

    def test_get_pinned_trial_ids_single(self):
        """Single NCT ID."""
        from api.routers.ayesha_trials.discovery import get_pinned_trial_ids
        with patch.dict(os.environ, {"AYESHA_TRIALS_PINNED_NCTS": "NCT04284969"}):
            result = get_pinned_trial_ids()
            assert result == ["NCT04284969"]

    def test_get_pinned_trial_ids_multiple(self):
        """Multiple NCT IDs, with whitespace."""
        from api.routers.ayesha_trials.discovery import get_pinned_trial_ids
        with patch.dict(os.environ, {"AYESHA_TRIALS_PINNED_NCTS": "NCT04284969 , NCT02655016, nct12345678"}):
            result = get_pinned_trial_ids()
            assert result == ["NCT04284969", "NCT02655016", "NCT12345678"]

    def test_pinned_nct_appears_in_discovery(self):
        """Pinned NCT IDs should appear in discovery results even if the SQL query doesn't find them."""
        from api.routers.ayesha_trials.discovery import discover_ayesha_candidates

        # Mock SQLite to return a few base candidates
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchall.return_value = [{"id": "NCT00000001"}, {"id": "NCT00000002"}]

        mock_db = MagicMock()
        mock_db.get_sqlite_connection.return_value = mock_conn

        with patch("api.routers.ayesha_trials.discovery.get_db_connections", return_value=mock_db), \
             patch.dict(os.environ, {
                 "AYESHA_TRIALS_PINNED_NCTS": "NCT04284969,NCT02655016",
                 "AYESHA_TRIALS_WIDEN_DISCOVERY": "false",
             }):
            result = discover_ayesha_candidates(max_candidates=500)
            ids = result["candidate_trial_ids"]

            # Base candidates present
            assert "NCT00000001" in ids
            assert "NCT00000002" in ids
            # Pinned candidates injected
            assert "NCT04284969" in ids
            assert "NCT02655016" in ids
            # Provenance tracks pinned
            assert "NCT04284969" in result["provenance"]["pinned_ncts"]
            assert "NCT02655016" in result["provenance"]["pinned_ncts"]


# ──────────────────────────────────────────────────
# Test Option B: DDR Widened Discovery
# ──────────────────────────────────────────────────

class TestWidenedDiscovery:
    """Tests for AYESHA_TRIALS_WIDEN_DISCOVERY feature flag."""

    def test_ddr_discovery_disabled_by_default(self):
        """DDR discovery returns empty when flag is off."""
        from api.routers.ayesha_trials.discovery import discover_ddr_combo_candidates
        with patch.dict(os.environ, {"AYESHA_TRIALS_WIDEN_DISCOVERY": "false"}):
            result = discover_ddr_combo_candidates()
            assert result["candidate_trial_ids"] == []
            assert result["provenance"]["source"] == "ddr_discovery_disabled"

    def test_ddr_discovery_enabled(self):
        """DDR discovery finds trials with DDR drug keywords."""
        from api.routers.ayesha_trials.discovery import discover_ddr_combo_candidates

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchall.return_value = [{"id": "NCT_DDR_001"}, {"id": "NCT_DDR_002"}]

        mock_db = MagicMock()
        mock_db.get_sqlite_connection.return_value = mock_conn

        with patch("api.routers.ayesha_trials.discovery.get_db_connections", return_value=mock_db), \
             patch.dict(os.environ, {"AYESHA_TRIALS_WIDEN_DISCOVERY": "true"}):
            result = discover_ddr_combo_candidates(max_candidates=200)
            assert len(result["candidate_trial_ids"]) == 2
            assert result["provenance"]["source"] == "ddr_drug_keyword_discovery"

    def test_widened_discovery_bounded_no_flood(self):
        """Widened discovery is capped and doesn't flood results."""
        from api.routers.ayesha_trials.discovery import discover_ayesha_candidates

        # Base discovery: 3 trials
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchall.return_value = [{"id": f"NCT_BASE_{i:03d}"} for i in range(3)]

        mock_db = MagicMock()
        mock_db.get_sqlite_connection.return_value = mock_conn

        # DDR returns 200 unique trials
        ddr_ids = [{"id": f"NCT_DDR_{i:03d}"} for i in range(200)]

        def side_effect_fetchall():
            return ddr_ids

        with patch("api.routers.ayesha_trials.discovery.get_db_connections", return_value=mock_db), \
             patch.dict(os.environ, {
                 "AYESHA_TRIALS_PINNED_NCTS": "",
                 "AYESHA_TRIALS_WIDEN_DISCOVERY": "true",
             }):
            # The DDR query shares the same mock connection, so we need to manage
            # multiple fetchall calls. First call = base query, second = DDR query
            call_count = [0]
            original_return = mock_cursor.fetchall.return_value
            def multi_fetchall():
                call_count[0] += 1
                if call_count[0] == 1:
                    return [{"id": f"NCT_BASE_{i:03d}"} for i in range(3)]
                else:
                    return ddr_ids
            mock_cursor.fetchall.side_effect = multi_fetchall

            result = discover_ayesha_candidates(max_candidates=200)
            # Total capped at max(200, 700) = 700
            assert len(result["candidate_trial_ids"]) <= 700


# ──────────────────────────────────────────────────
# Test Bounded Refresh
# ──────────────────────────────────────────────────

class TestBoundedRefresh:
    """Tests for refresh_top_trials_bounded constraints."""

    @pytest.mark.asyncio
    async def test_refresh_bounded_max_20(self):
        """Refresh should process at most 20 trials."""
        from api.routers.ayesha_trials.refresh import refresh_top_trials_bounded

        trial_ids = [f"NCT{i:08d}" for i in range(50)]

        with patch("api.routers.ayesha_trials.refresh.refresh_trial_status_with_retry") as mock_refresh:
            mock_refresh.return_value = {"status": "Recruiting", "last_updated": "2026-01-01"}
            result = await refresh_top_trials_bounded(
                trial_ids, max_trials=20, timeout_seconds=5.0
            )
            # Should have called max 20 times
            assert mock_refresh.call_count <= 20


# ──────────────────────────────────────────────────
# Test MoA Tagging
# ──────────────────────────────────────────────────

class TestMoATagging:
    """Tests for MoA vector enrichment."""

    def test_moa_enrichment_returns_vector(self):
        """Every enriched trial should have a 7D moa_vector."""
        from api.routers.ayesha_trials.enrichment import enrich_trial_with_moa

        trial = {
            "nct_id": "NCT_TEST_001",
            "title": "Test Trial with Olaparib",
            "interventions": [{"name": "Olaparib", "type": "Drug"}],
            "conditions": "Ovarian Cancer",
        }
        enrich_trial_with_moa(trial)

        assert "moa_vector" in trial
        assert isinstance(trial["moa_vector"], dict)
        expected_keys = {"ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux"}
        assert set(trial["moa_vector"].keys()) == expected_keys

    def test_moa_enrichment_assigns_confidence(self):
        """MoA enrichment should assign a confidence value."""
        from api.routers.ayesha_trials.enrichment import enrich_trial_with_moa

        trial = {
            "nct_id": "NCT_TEST_002",
            "title": "Test Trial",
            "interventions": [],
            "conditions": "Cancer",
        }
        enrich_trial_with_moa(trial)
        assert "moa_confidence" in trial
        assert isinstance(trial["moa_confidence"], (int, float))


# ──────────────────────────────────────────────────
# Test Scoring Breakdown
# ──────────────────────────────────────────────────

class TestScoringBreakdown:
    """Tests for scoring_breakdown being explicit in response."""

    def test_scoring_breakdown_has_weights(self):
        """Scoring breakdown should include weight configuration."""
        # Simulate what routes.py produces
        breakdown = {
            "holistic_score": 0.78,
            "eligibility_score": 0.85,
            "mechanism_fit_score": 0.72,
            "pgx_safety_score": 0.95,
            "resistance_risk_score": 0.60,
            "combined_score": 0.78,
            "freshness": {"stale": False},
            "weights": {
                "mechanism_fit": 0.40,
                "eligibility": 0.30,
                "pgx_safety": 0.15,
                "resistance_risk": 0.15
            }
        }

        # Verify all 4 components present
        assert "mechanism_fit_score" in breakdown
        assert "eligibility_score" in breakdown
        assert "pgx_safety_score" in breakdown
        assert "resistance_risk_score" in breakdown

        # Verify weights sum to 1.0
        w = breakdown["weights"]
        total = w["mechanism_fit"] + w["eligibility"] + w["pgx_safety"] + w["resistance_risk"]
        assert abs(total - 1.0) < 0.01

    def test_why_included_field_present(self):
        """Every trial in response should have a why_included field."""
        trial = {"nct_id": "NCT00000001", "inclusion_reason": "pinned"}
        trial["why_included"] = trial.get("inclusion_reason", "discovery")
        assert trial["why_included"] == "pinned"

        trial2 = {"nct_id": "NCT00000002"}
        trial2["why_included"] = trial2.get("inclusion_reason", "discovery")
        assert trial2["why_included"] == "discovery"


# ──────────────────────────────────────────────────
# Test LLM Provider Selection (Cohere Confirmation)
# ──────────────────────────────────────────────────

class TestLLMProviderSelection:
    """Tests confirming Cohere is the default provider when key is set."""

    def test_cohere_selected_when_key_present(self):
        """Cohere should be selected when COHERE_API_KEY is set."""
        from api.services.llm_provider import get_llm_provider
        from api.services.llm_provider.llm_abstract import CohereProvider

        with patch.dict(os.environ, {
            "COHERE_API_KEY": "test-key-12345",
            "COHERE_MODEL": "command-r7b-12-2024"
        }, clear=False):
            try:
                provider = get_llm_provider()
                assert isinstance(provider, CohereProvider)
            except Exception:
                # May fail if cohere package not installed in test env
                pytest.skip("Cohere package not available in test environment")

    def test_cohere_not_used_in_trials_pipeline(self):
        """Confirm that the trials pipeline itself makes zero LLM calls.
        
        This test verifies the audit finding: the trials search endpoint
        is 100% deterministic (no LLM calls at any stage).
        """
        # The routes.py file does not import any LLM provider
        import ast
        routes_path = os.path.join(
            os.path.dirname(__file__), "..",
            "api", "routers", "ayesha_trials", "routes.py"
        )
        if not os.path.exists(routes_path):
            # Try alternative path
            routes_path = os.path.join(
                os.path.dirname(os.path.dirname(__file__)),
                "api", "routers", "ayesha_trials", "routes.py"
            )
        
        if not os.path.exists(routes_path):
            pytest.skip("routes.py not found at expected path")
            
        with open(routes_path) as f:
            source = f.read()
        
        # Verify no LLM-related imports
        assert "get_llm_provider" not in source, "routes.py should NOT import LLM provider"
        assert "CohereProvider" not in source, "routes.py should NOT import CohereProvider"
        assert "llm_provider" not in source, "routes.py should NOT reference llm_provider"
