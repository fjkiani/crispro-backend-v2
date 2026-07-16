"""
Unit Tests: DDR Resistance Phenotype Classifier
=================================================
9 scenarios matching the approved implementation plan test matrix.

Run with:
    cd oncology-backend-minimal
    python3 -m pytest tests/test_ddr_phenotype.py -v
"""

from api.services.sae.ddr_phenotype import (
    DDRResistancePhenotype,
    classify_ddr_phenotype,
    build_phenotype_annotation,
    DDR_SUPPRESSION_THRESHOLD,
    DDR_ELEVATION_THRESHOLD,
    EVO2_RESISTANT_THRESHOLD,
)

ESCAPE    = DDRResistancePhenotype.ESCAPE
ENHANCED  = DDRResistancePhenotype.ENHANCED
AMBIGUOUS = DDRResistancePhenotype.AMBIGUOUS


# ── Scenario matrix ────────────────────────────────────────────────────────────

class TestClassifyDDRPhenotype:
    """9-scenario matrix from implementation_plan.md § Phase 3."""

    def test_s1_classic_ayesha_escape(self):
        """
        S1 — Classic Ayesha (BRCA1+, escape)
        DDR=0.25 (suppressed), HRD drop=−27, repair drop=−0.24, Evo2=0.05
        → ESCAPE: Kill Chain override activates, PI3K↑ IO↑ DDR↓
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.25, hrd_delta=-27.0, repair_delta=-0.24, evo2_score=0.05
        )
        assert result == ESCAPE, f"Expected ESCAPE, got {result}"

    def test_s2_enhanced_repair_patient(self):
        """
        S2 — Enhanced-repair patient
        DDR=0.75 (elevated), HRD drop=−3 (below threshold), no repair signal, Evo2=0.30
        → ENHANCED: MAPK +0.2 shift, PARP kept on table
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.75, hrd_delta=-3.0, repair_delta=0.01, evo2_score=0.30
        )
        assert result == ENHANCED, f"Expected ENHANCED, got {result}"

    def test_s3_ambiguous_no_serial_data(self):
        """
        S3 — Ambiguous / middle zone, no serial data
        DDR=0.50 (middle), no HRD/repair history, no Evo2
        → AMBIGUOUS: no override, watchlist entry only
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.50, hrd_delta=None, repair_delta=None, evo2_score=None
        )
        assert result == AMBIGUOUS, f"Expected AMBIGUOUS, got {result}"

    def test_s4_high_evo2_no_penalty(self):
        """
        S4 — High Evo2 PARP sensitivity
        DDR=0.60, no serial data, Evo2=0.88 (not resistant)
        → AMBIGUOUS (DDR in middle zone), no Evo2 penalty (score >= threshold)
        Evo2 bias guard: evo2_score >= 0.4 means no bias applied in sae_service
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.60, hrd_delta=None, repair_delta=None, evo2_score=0.88
        )
        assert result == AMBIGUOUS, f"Expected AMBIGUOUS, got {result}"

    def test_s5_conflicting_enhanced_ddr_low_evo2(self):
        """
        S5 — Conflicting: enhanced DDR + low Evo2
        DDR=0.75 (elevated), HRD +2 (no drop), Evo2=0.15 (resistant)
        → ENHANCED: Evo2 score does not override elevated DDR/HRD biology
        In sae_service: signal_conflict dict is logged, no DDR penalty
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.75, hrd_delta=2.0, repair_delta=0.05, evo2_score=0.15
        )
        assert result == ENHANCED, f"Expected ENHANCED, got {result}"

    def test_s6_ddr_elevated_kill_chain_fired_small_hrd(self):
        """
        S6 — DDR elevated, Kill Chain fired with only a small HRD drop
        DDR=0.78 (elevated), HRD drop=−5 (below 10pt threshold), no repair data, no Evo2
        → ENHANCED: small HRD drop does not override high DDR signal
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.78, hrd_delta=-5.0, repair_delta=None, evo2_score=None
        )
        assert result == ENHANCED, f"Expected ENHANCED, got {result}"

    def test_s7_ccne1_amplification(self):
        """
        S7 — CCNE1 amplification resistance class
        DDR=0.30 (suppressed), HRD drop=−12, Evo2=0.40 (at threshold, not < 0.40)
        → ESCAPE (DDR suppressed + HRD drop corroborates)
        Kill Chain: CCNE1 vector → MAPK↑ VEGF↑
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.30, hrd_delta=-12.0, repair_delta=None, evo2_score=0.40
        )
        assert result == ESCAPE, f"Expected ESCAPE got {result}"

    def test_s8_pten_loss_bypass(self):
        """
        S8 — PTEN loss bypass
        DDR=0.30 (suppressed), HRD drop=−15, repair drop=−0.20, Evo2=0.20
        → ESCAPE: all signals align; Kill Chain: PTEN vector → PI3K↑↑
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.30, hrd_delta=-15.0, repair_delta=-0.20, evo2_score=0.20
        )
        assert result == ESCAPE, f"Expected ESCAPE, got {result}"

    def test_s9_single_timepoint_escape(self):
        """
        S9 — Single-timepoint mode (no serial data)
        DDR=0.25 (suppressed), no HRD/repair history, no Evo2
        → ESCAPE: no serial data available, ddr_burden alone is sufficient
        """
        result = classify_ddr_phenotype(
            ddr_burden=0.25, hrd_delta=None, repair_delta=None, evo2_score=None
        )
        assert result == ESCAPE, f"Expected ESCAPE, got {result}"


# ── Boundary / edge cases ──────────────────────────────────────────────────────

class TestClassifyDDRPhenotypeEdgeCases:

    def test_none_ddr_burden(self):
        """No DDR score available → always AMBIGUOUS."""
        assert classify_ddr_phenotype(None, -20, -0.3, 0.05) == AMBIGUOUS

    def test_ddr_exactly_at_suppression_threshold(self):
        """DDR exactly at 0.40 is not suppressed (< 0.40 required)."""
        result = classify_ddr_phenotype(0.40, -15, -0.25, 0.10)
        # 0.40 is NOT < 0.40 so suppressed branch is skipped
        # 0.40 is NOT > 0.70 so enhanced branch is skipped
        assert result == AMBIGUOUS

    def test_ddr_just_below_suppression(self):
        """DDR=0.39 with corroborating HRD drop → ESCAPE."""
        result = classify_ddr_phenotype(0.39, -11, -0.18, None)
        assert result == ESCAPE

    def test_ddr_exactly_at_elevation_threshold(self):
        """DDR=0.70 is not elevated (requires > 0.70)."""
        result = classify_ddr_phenotype(0.70, -2, 0.01, None)
        # Not > 0.70, not < 0.40 → AMBIGUOUS
        assert result == AMBIGUOUS

    def test_suppressed_ddr_no_corroboration_with_serial_data(self):
        """
        DDR=0.25 (suppressed) but HRD barely changed (+1pt) and repair stable.
        Serial data present but doesn't corroborate → AMBIGUOUS.
        Could be a baseline-low DDR patient, not escape phenotype.
        """
        result = classify_ddr_phenotype(0.25, 1.0, 0.01, None)
        assert result == AMBIGUOUS

    def test_evo2_exactly_at_resistant_threshold(self):
        """evo2_score=0.40 is not resistant (requires < 0.40 for corroboration)."""
        # With only Evo2 as corroboration and DDR suppressed, Evo2=0.40 doesn't fire
        result = classify_ddr_phenotype(0.25, None, None, 0.40)
        # No serial data → single-timepoint mode → ESCAPE regardless of Evo2
        assert result == ESCAPE

    def test_evo2_corroborates_suppressed_ddr_without_serial(self):
        """
        DDR=0.25 but serial data present and silent (no drop).
        Evo2=0.15 corroborates → ESCAPE (not AMBIGUOUS).
        """
        result = classify_ddr_phenotype(0.25, -1.0, 0.01, 0.15)
        # hrd_delta=-1 < 10 threshold, repair_delta=0.01 >=0, evo2=0.15 < 0.40 → corrob=1
        assert result == ESCAPE


# ── Annotation dict ────────────────────────────────────────────────────────────

class TestBuildPhenotypeAnnotation:

    def test_escape_annotation_has_required_keys(self):
        ann = build_phenotype_annotation(ESCAPE, 0.25, -27.0, -0.24, 0.05)
        assert ann["phenotype"] == "ESCAPE"
        assert "PARP" in ann["clinical_interpretation"]
        assert ann["ruo"] is True
        assert "data_scope" in ann

    def test_enhanced_annotation_warns_parp_review(self):
        ann = build_phenotype_annotation(ENHANCED, 0.75, -3.0, 0.01, 0.30)
        assert ann["phenotype"] == "ENHANCED"
        assert "CDK2" in ann["recommended_direction"] or "CDK2" in ann["clinical_interpretation"]
        assert "PARP" in ann["clinical_interpretation"]

    def test_ambiguous_annotation_recommends_watchlist(self):
        ann = build_phenotype_annotation(AMBIGUOUS, 0.50, None, None, None)
        assert ann["phenotype"] == "AMBIGUOUS"
        assert "biomarker" in ann["recommended_direction"].lower() or \
               "watchlist" in ann["recommended_direction"].lower()


    def test_annotation_always_includes_data_scope(self):
        """Every annotation must carry the GSE160626 scope disclaimer."""
        for phenotype in [ESCAPE, ENHANCED, AMBIGUOUS]:
            ann = build_phenotype_annotation(phenotype, 0.5, None, None, None)
            assert "GSE160626" in ann["data_scope"]
            assert "not a universal" in ann["data_scope"]
