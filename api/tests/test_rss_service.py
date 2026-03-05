"""
Tests for RSSService — Replication Stress Score (8th axis).

Covers:
  - Each of 9 RS alteration types individually triggers RS-High
  - No triggers → RS-Low (0.20)
  - No inputs at all → rss=None (no fabrication)
  - CCNE1 threshold boundary: cn=4.0 → RS-Low, cn=4.01 → RS-High
  - Multiple simultaneous triggers → single RS-High (not double-counted)
"""
import pytest
from api.services.rss_service import RSSService, RSSResult


@pytest.fixture
def svc():
    return RSSService()


# ── No data → None (anti-hallucination) ──────────────────────────────────────

class TestNoData:
    def test_no_inputs_returns_none(self, svc):
        result = svc.compute_rss()
        assert result.rss is None
        assert result.rs_high is None
        assert result.confidence == "NONE"
        assert result.triggers == []
        assert result.inputs_used == []


# ── RS-Low: inputs provided, no triggers ─────────────────────────────────────

class TestRSLow:
    def test_all_negative_returns_rs_low(self, svc):
        result = svc.compute_rss(
            ccne1_copy_number=2.0,
            rb1_loss=False,
            cdkn2a_deleted=False,
            cdkn2b_deleted=False,
            myc_amplified=False,
            mycl1_amplified=False,
            kras_amplified=False,
            erbb2_amplified=False,
            nf1_loss=False,
        )
        assert result.rss == 0.20
        assert result.rs_high is False
        assert result.confidence == "HIGH"
        assert result.triggers == []
        assert len(result.inputs_used) == 9

    def test_single_negative_input_rs_low(self, svc):
        result = svc.compute_rss(rb1_loss=False)
        assert result.rss == 0.20
        assert result.rs_high is False
        assert result.confidence == "LOW"


# ── CCNE1 threshold boundary ─────────────────────────────────────────────────

class TestCCNE1Threshold:
    def test_ccne1_at_threshold_is_rs_low(self, svc):
        """cn=4.0 exactly is NOT amplified (threshold is strictly >)."""
        result = svc.compute_rss(ccne1_copy_number=4.0)
        assert result.rss == 0.20
        assert result.rs_high is False
        assert "CCNE1_AMP" not in str(result.triggers)

    def test_ccne1_above_threshold_is_rs_high(self, svc):
        """cn=4.01 triggers RS-High."""
        result = svc.compute_rss(ccne1_copy_number=4.01)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert any("CCNE1_AMP" in t for t in result.triggers)

    def test_ccne1_well_above_threshold(self, svc):
        result = svc.compute_rss(ccne1_copy_number=12.0)
        assert result.rss == 0.80
        assert result.rs_high is True


# ── Individual RS-High triggers ──────────────────────────────────────────────

class TestIndividualTriggers:
    """Each of the 9 alteration types individually triggers RS-High."""

    def test_ccne1_amplified(self, svc):
        result = svc.compute_rss(ccne1_copy_number=6.0)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert any("CCNE1_AMP" in t for t in result.triggers)

    def test_rb1_loss(self, svc):
        result = svc.compute_rss(rb1_loss=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "RB1_LOSS" in result.triggers

    def test_cdkn2a_deleted(self, svc):
        result = svc.compute_rss(cdkn2a_deleted=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "CDKN2A_DEL" in result.triggers

    def test_cdkn2b_deleted(self, svc):
        result = svc.compute_rss(cdkn2b_deleted=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "CDKN2B_DEL" in result.triggers

    def test_myc_amplified(self, svc):
        result = svc.compute_rss(myc_amplified=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "MYC_AMP" in result.triggers

    def test_mycl1_amplified(self, svc):
        result = svc.compute_rss(mycl1_amplified=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "MYCL1_AMP" in result.triggers

    def test_kras_amplified(self, svc):
        result = svc.compute_rss(kras_amplified=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "KRAS_AMP" in result.triggers

    def test_erbb2_amplified(self, svc):
        result = svc.compute_rss(erbb2_amplified=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "ERBB2_AMP" in result.triggers

    def test_nf1_loss(self, svc):
        result = svc.compute_rss(nf1_loss=True)
        assert result.rss == 0.80
        assert result.rs_high is True
        assert "NF1_LOSS" in result.triggers


# ── Multiple triggers ────────────────────────────────────────────────────────

class TestMultipleTriggers:
    def test_multiple_triggers_still_rs_high(self, svc):
        """Multiple positive alterations → single RS-High value (0.80), not accumulated."""
        result = svc.compute_rss(
            ccne1_copy_number=8.0,
            rb1_loss=True,
            myc_amplified=True,
        )
        assert result.rss == 0.80
        assert result.rs_high is True
        assert len(result.triggers) == 3

    def test_mixed_positive_and_negative(self, svc):
        """One trigger among many negatives → RS-High."""
        result = svc.compute_rss(
            ccne1_copy_number=2.0,
            rb1_loss=False,
            cdkn2a_deleted=False,
            myc_amplified=True,
            nf1_loss=False,
        )
        assert result.rss == 0.80
        assert result.rs_high is True
        assert result.triggers == ["MYC_AMP"]
        assert result.confidence == "HIGH"  # 5 inputs ≥ 4


# ── Confidence levels ────────────────────────────────────────────────────────

class TestConfidence:
    def test_few_inputs_low_confidence(self, svc):
        result = svc.compute_rss(rb1_loss=True)
        assert result.confidence == "LOW"  # 1 input < 4

    def test_three_inputs_low_confidence(self, svc):
        result = svc.compute_rss(rb1_loss=False, cdkn2a_deleted=False, myc_amplified=False)
        assert result.confidence == "LOW"  # 3 inputs < 4

    def test_four_inputs_high_confidence(self, svc):
        result = svc.compute_rss(
            rb1_loss=False, cdkn2a_deleted=False,
            myc_amplified=False, nf1_loss=False,
        )
        assert result.confidence == "HIGH"  # 4 inputs ≥ 4


# ── Output shape ─────────────────────────────────────────────────────────────

class TestOutputShape:
    def test_result_is_rss_result(self, svc):
        result = svc.compute_rss(rb1_loss=True)
        assert isinstance(result, RSSResult)
        assert hasattr(result, 'rss')
        assert hasattr(result, 'rs_high')
        assert hasattr(result, 'confidence')
        assert hasattr(result, 'triggers')
        assert hasattr(result, 'inputs_used')

    def test_rss_value_range(self, svc):
        """rss is either None, 0.20, or 0.80."""
        for val in [
            svc.compute_rss().rss,
            svc.compute_rss(rb1_loss=False).rss,
            svc.compute_rss(rb1_loss=True).rss,
        ]:
            assert val is None or val in (0.20, 0.80)
