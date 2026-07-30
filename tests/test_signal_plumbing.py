"""
Tests for Phase 6 — Kill Chain Signal Plumbing.

Verifies:
1. VCF parser gene classification (no-dependency path)
2. Manual report field extraction
3. SLFN11 population prior auto-application
4. ctDNA signal wiring
5. NRF2 signal wiring
6. SLC31A1 expression signal wiring
7. Variant genes → resistance classification pipeline
"""
import pytest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.kill_chain.vcf_parser import (
    classify_genes_for_kill_chain,
    extract_report_fields_manual,
)
from api.services.kill_chain import KillChainPolicy
from api.services.kill_chain.models import ResistanceClass, KillChainState


class TestVCFParserGeneClassification:
    """Test the no-dependency gene classification path."""

    def test_brca_genes_classified(self):
        results = classify_genes_for_kill_chain(["BRCA1", "BRCA2"])
        assert len(results) == 2
        assert results[0]["resistance_class"] == "BRCA_REVERSION"
        assert results[1]["resistance_class"] == "BRCA_REVERSION"

    def test_nrf2_pathway_genes(self):
        results = classify_genes_for_kill_chain(["KEAP1", "CUL3", "RBX1"])
        assert len(results) == 3
        for r in results:
            assert r["resistance_class"] == "NRF2_ACTIVATION"

    def test_drug_uptake_gene(self):
        results = classify_genes_for_kill_chain(["SLC31A1"])
        assert len(results) == 1
        assert results[0]["resistance_class"] == "DRUG_UPTAKE_LOSS"

    def test_unknown_gene_excluded(self):
        results = classify_genes_for_kill_chain(["UNKNOWN_GENE_XYZ", "TP53"])
        # TP53 is NOT in GENE_TO_RESISTANCE_CLASS (only TP53BP1 is)
        assert len(results) == 0

    def test_deduplication(self):
        results = classify_genes_for_kill_chain(["BRCA1", "BRCA1", "brca1"])
        assert len(results) == 1

    def test_case_insensitive(self):
        results = classify_genes_for_kill_chain(["keap1", "Brca2"])
        assert len(results) == 2

    def test_empty_input(self):
        results = classify_genes_for_kill_chain([])
        assert results == []

    def test_all_27_mapped_genes(self):
        """Ensure all 27 genes in the map produce valid results."""
        all_genes = [
            "BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2",
            "CCNE1", "CDK2",
            "PTEN", "AKT1", "PIK3CA",
            "CDK12",
            "RBX1", "KEAP1", "CUL3",
            "SLC31A1",
            "TP53BP1", "SHLD1", "SHLD2", "MAD2L2",
            "RB1",
            "ABCB1",
            "B2M", "HLA-A", "HLA-B", "TAP1",
            "SLFN11",
        ]
        results = classify_genes_for_kill_chain(all_genes)
        assert len(results) == 26  # 26 unique genes (HLA-A/HLA-B are separate)


class TestManualReportExtraction:
    """Test the manual clinical report field extraction."""

    def test_foundation_report_simulation(self):
        result = extract_report_fields_manual(
            genes=["BRCA1", "TP53", "KEAP1"],
            hrd_score=42.0,
            tmb=3.2,
            msi_status="MSS",
        )
        assert result["total_genes_reported"] == 3
        assert result["kill_chain_genes_mapped"] == 2  # BRCA1 + KEAP1 (TP53 not mapped)
        assert result["tumor_context_updates"]["hrd_score"] == 42.0
        assert result["tumor_context_updates"]["tmb"] == 3.2

    def test_no_genes_provided(self):
        result = extract_report_fields_manual(hrd_score=55.0)
        assert result["total_genes_reported"] == 0
        assert result["kill_chain_genes_mapped"] == 0
        assert result["tumor_context_updates"]["hrd_score"] == 55.0

    def test_none_values_excluded(self):
        result = extract_report_fields_manual(genes=["PTEN"])
        assert "hrd_score" not in result["tumor_context_updates"]
        assert "tmb" not in result["tumor_context_updates"]


class TestSLFN11AutoPrior:
    """Test SLFN11 population prior auto-application."""

    def test_population_prior_sets_monitoring(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.set_slfn11_prior(use_population_prior=True)
        assert result["signal_source"] == "population_prior"
        assert result["state"] == "monitoring"
        # Population prior alone should NOT flag (it's probabilistic)
        assert result["slfn11_silenced"] is False

    def test_patient_methylation_over_threshold(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.set_slfn11_prior(methylation_beta=0.75)
        assert result["slfn11_silenced"] is True
        assert result["signal_source"] == "patient_methylation"

    def test_patient_methylation_under_threshold(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.set_slfn11_prior(methylation_beta=0.3)
        assert result["slfn11_silenced"] is False


class TestCtDNASignalWiring:
    """Test ctDNA signal integration."""

    def test_rising_ctdna_flags(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
        assert result["ctdna_flagged"] is True
        assert result["state"] == "monitoring"

    def test_low_stable_ctdna_no_flag(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_ctdna_signal(detected=True, tier="LOW", trend="stable")
        assert result["ctdna_flagged"] is False

    def test_not_detected_no_flag(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_ctdna_signal(detected=False, tier="HIGH", trend="rising")
        assert result["ctdna_flagged"] is False


class TestVariantGenesPipeline:
    """Test variant genes → resistance classification end-to-end."""

    def test_brca1_variant_classifies(self):
        kc = KillChainPolicy(patient_id="TEST")
        rc = kc.get_resistance_class([{"gene": "BRCA1", "variant_type": "somatic"}])
        assert rc == "BRCA_REVERSION"
        assert kc.current_resistance_class == ResistanceClass.BRCA_REVERSION

    def test_keap1_variant_classifies(self):
        kc = KillChainPolicy(patient_id="TEST")
        rc = kc.get_resistance_class([{"gene": "KEAP1", "variant_type": "somatic"}])
        assert rc == "NRF2_ACTIVATION"

    def test_unknown_gene_returns_unknown(self):
        kc = KillChainPolicy(patient_id="TEST")
        rc = kc.get_resistance_class([{"gene": "TP53", "variant_type": "somatic"}])
        assert rc == "UNKNOWN"


class TestNRF2SignalWiring:
    """Test NRF2 activation signal."""

    def test_nrf2_triggered_sets_flag(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_nrf2_signal(triggered=True)
        assert result["active_signals"].get("NRF2_ACTIVATION") is True

    def test_nrf2_not_triggered(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_nrf2_signal(triggered=False)
        assert result["active_signals"].get("NRF2_ACTIVATION") is not True


class TestSLC31A1ExpressionWiring:
    """Test SLC31A1 drug uptake loss signal."""

    def test_below_threshold_flags(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_slc31a1_signal(log2fc=-2.0)
        assert result["slc31a1_flagged"] is True

    def test_above_threshold_no_flag(self):
        kc = KillChainPolicy(patient_id="TEST")
        result = kc.add_slc31a1_signal(log2fc=0.5)
        assert result["slc31a1_flagged"] is False


class TestMultiSignalIntegration:
    """Test 2-of-N trigger with the new signals."""

    def test_ca125_plus_ctdna_triggers_resistance_detected(self):
        """Two active signals MUST trigger RESISTANCE_DETECTED — not monitoring."""
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_ca125(value=100, date="2024-01-01")
        kc.add_ca125(value=200, date="2024-02-01")
        kc.add_ca125(value=350, date="2024-03-01")  # Rising pattern
        # Verify CA-125 flag is set before adding ctDNA
        assert kc._active_signals.get("CA125_RISING") is True, (
            "CA-125 100 < 200 < 350 must set CA125_RISING flag"
        )
        result = kc.add_ctdna_signal(detected=True, tier="HIGH", trend="rising")
        # HARD: 2 signals → resistance_detected, not monitoring
        assert result["state"] == "resistance_detected", (
            f"CA125_RISING + CTDNA_MRD = 2 signals → must be resistance_detected, got {result['state']}"
        )
        assert result["ctdna_flagged"] is True

    def test_nrf2_plus_slc31a1_triggers_detected(self):
        """NRF2 activation + SLC31A1 loss = two signals → resistance_detected."""
        kc = KillChainPolicy(patient_id="TEST")
        kc.add_nrf2_signal(triggered=True)
        assert kc._active_signals.get("NRF2_ACTIVATION") is True
        result = kc.add_slc31a1_signal(log2fc=-2.5)
        assert result["active_signals"].get("SLC31A1_LOSS") is True
        # HARD: must be detected
        assert kc.state == KillChainState.RESISTANCE_DETECTED, (
            f"NRF2 + SLC31A1 = 2 signals → must be detected, got {kc.state}"
        )

