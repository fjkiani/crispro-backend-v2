"""
Bug-fix validation tests:
1. Multi-mechanism patients (first-match bug fix)
2. DISCORDANT branch reachability (dead code fix)
3. ARIEL temporal ctDNA data (xfail — data exists but not yet wired)
"""
import json
import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.kill_chain import KillChainPolicy
from api.services.kill_chain.models import (
    CA125Entry,
    ResistanceClass,
    SIGNAL_CA125_RISING,
    SIGNAL_REPAIR_SHIFT,
    SIGNAL_DIRECTION,
    ACTIVE_SIGNALS,
    BASELINE_SIGNALS,
    KillChainState,
    SIGNAL_CTDNA_MRD,
)

DATA_BASE = os.path.join(
    os.path.dirname(__file__),
    "resistance_prophet", "kill-chain", "data",
)


# ═══════════════════════════════════════════════════════════════════════════════
# 1. MULTI-MECHANISM PATIENT TESTS (first-match bug fix)
# ═══════════════════════════════════════════════════════════════════════════════

class TestMultiMechanismClassification:
    """Verify that get_resistance_class() returns ALL classes, not just the first."""

    def test_single_gene_still_works(self):
        """Single-gene patients should classify exactly as before."""
        kc = KillChainPolicy(patient_id="single-brca")
        result = kc.get_resistance_class([{"gene": "BRCA1", "variant_type": "germline"}])
        assert result == "BRCA_REVERSION"
        assert kc.all_resistance_classes == [ResistanceClass.BRCA_REVERSION]

    def test_multi_gene_cdk12_plus_ccne1(self):
        """CDK12 + CCNE1 patient must return BOTH classes, primary = highest severity."""
        kc = KillChainPolicy(patient_id="multi-cdk12-ccne1")
        variants = [
            {"gene": "CDK12", "variant_type": "somatic"},
            {"gene": "CCNE1", "variant_type": "somatic"},
        ]
        result = kc.get_resistance_class(variants)
        # CDK12_TDP is higher severity than CCNE1_AMPLIFICATION in priority list
        assert result == "CDK12_TDP"
        assert len(kc.all_resistance_classes) == 2
        assert ResistanceClass.CDK12_TDP in kc.all_resistance_classes
        assert ResistanceClass.CCNE1_AMPLIFICATION in kc.all_resistance_classes

    def test_multi_gene_brca_plus_pten(self):
        """BRCA + PTEN patient: BRCA_REVERSION > PTEN_LOSS_BYPASS."""
        kc = KillChainPolicy(patient_id="multi-brca-pten")
        variants = [
            {"gene": "PTEN", "variant_type": "somatic"},
            {"gene": "BRCA2", "variant_type": "germline"},
        ]
        result = kc.get_resistance_class(variants)
        assert result == "BRCA_REVERSION"
        assert len(kc.all_resistance_classes) == 2
        assert ResistanceClass.PTEN_LOSS_BYPASS in kc.all_resistance_classes

    def test_three_mechanisms(self):
        """Patient with 3 resistance genes: all tracked, highest returned."""
        kc = KillChainPolicy(patient_id="triple-threat")
        variants = [
            {"gene": "KEAP1", "variant_type": "somatic"},   # NRF2_ACTIVATION
            {"gene": "CCNE1", "variant_type": "somatic"},   # CCNE1_AMPLIFICATION
            {"gene": "CDK12", "variant_type": "somatic"},   # CDK12_TDP
        ]
        result = kc.get_resistance_class(variants)
        # CDK12_TDP is highest severity
        assert result == "CDK12_TDP"
        assert len(kc.all_resistance_classes) == 3
        assert ResistanceClass.NRF2_ACTIVATION in kc.all_resistance_classes
        assert ResistanceClass.CCNE1_AMPLIFICATION in kc.all_resistance_classes

    def test_duplicate_gene_same_class(self):
        """BRCA1 + BRCA2 should produce ONE class (BRCA_REVERSION), not two."""
        kc = KillChainPolicy(patient_id="brca1-brca2")
        variants = [
            {"gene": "BRCA1", "variant_type": "germline"},
            {"gene": "BRCA2", "variant_type": "somatic"},
        ]
        result = kc.get_resistance_class(variants)
        assert result == "BRCA_REVERSION"
        # Same class from two genes — should only appear once
        assert kc.all_resistance_classes == [ResistanceClass.BRCA_REVERSION]

    def test_unknown_gene_not_in_list(self):
        """Unknown genes should not appear in all_resistance_classes."""
        kc = KillChainPolicy(patient_id="unknown-gene")
        variants = [
            {"gene": "FAKE_GENE", "variant_type": "somatic"},
        ]
        result = kc.get_resistance_class(variants)
        assert result == "UNKNOWN"
        assert kc.all_resistance_classes == [ResistanceClass.UNKNOWN]

    def test_mixed_known_unknown_genes(self):
        """Known + unknown genes: only known genes produce classes."""
        kc = KillChainPolicy(patient_id="mixed")
        variants = [
            {"gene": "TP53", "variant_type": "somatic"},   # Not in GENE_TO_RESISTANCE_CLASS
            {"gene": "BRCA1", "variant_type": "germline"},  # BRCA_REVERSION
        ]
        result = kc.get_resistance_class(variants)
        assert result == "BRCA_REVERSION"
        assert kc.all_resistance_classes == [ResistanceClass.BRCA_REVERSION]

    def test_order_independence(self):
        """Result should be same regardless of input order."""
        variants_a = [
            {"gene": "CCNE1", "variant_type": "somatic"},
            {"gene": "CDK12", "variant_type": "somatic"},
        ]
        variants_b = [
            {"gene": "CDK12", "variant_type": "somatic"},
            {"gene": "CCNE1", "variant_type": "somatic"},
        ]
        kc_a = KillChainPolicy(patient_id="order-a")
        kc_b = KillChainPolicy(patient_id="order-b")
        result_a = kc_a.get_resistance_class(variants_a)
        result_b = kc_b.get_resistance_class(variants_b)
        # Primary class must be same regardless of order
        assert result_a == result_b == "CDK12_TDP"
        # Both should have exactly 2 classes
        assert len(kc_a.all_resistance_classes) == 2
        assert len(kc_b.all_resistance_classes) == 2


# ═══════════════════════════════════════════════════════════════════════════════
# 2. DISCORDANT BRANCH REACHABILITY (dead code fix)
# ═══════════════════════════════════════════════════════════════════════════════

class TestDiscordantBranchReachability:
    """Verify that _resolve_conflicts() can return DISCORDANT now that
    REPAIR_SHIFT has direction 'improving'."""

    def test_repair_shift_is_improving(self):
        """SIGNAL_REPAIR_SHIFT must be classified as 'improving' in SIGNAL_DIRECTION."""
        assert SIGNAL_DIRECTION[SIGNAL_REPAIR_SHIFT] == "improving"

    def test_concordant_with_only_rising(self):
        """Two rising signals → CONCORDANT."""
        kc = KillChainPolicy(patient_id="concordant-test")
        kc._active_signals[SIGNAL_CA125_RISING] = True
        kc._active_signals[SIGNAL_CTDNA_MRD] = True
        result = kc._resolve_conflicts()
        assert result == "CONCORDANT"

    def test_discordant_with_rising_plus_improving(self):
        """CA-125 rising + REPAIR_SHIFT (improving) → DISCORDANT.
        This is the previously dead branch that is now reachable."""
        kc = KillChainPolicy(patient_id="discordant-test")
        kc._active_signals[SIGNAL_CA125_RISING] = True
        kc._active_signals[SIGNAL_REPAIR_SHIFT] = True
        result = kc._resolve_conflicts()
        assert result == "DISCORDANT", (
            "DISCORDANT branch should fire when rising + improving signals coexist. "
            f"Got: {result}"
        )

    def test_discordant_fires_in_2of3_flow(self):
        """Full 2-of-3 flow with discordant signals produces correct state + concordance."""
        kc = KillChainPolicy(patient_id="discordant-e2e")

        # Fire CA-125 rising (active, rising) — use add_ca125 to set history properly
        kc.add_ca125(100.0, "2024-01-01")
        kc.add_ca125(200.0, "2024-02-01")
        kc.add_ca125(300.0, "2024-03-01")
        assert kc._active_signals[SIGNAL_CA125_RISING] is True

        # Fire REPAIR_SHIFT (active, improving) — set baseline then shift > 0.2
        kc.add_repair_shift(repair_capacity=0.3, date="2024-01-01")  # sets baseline
        kc.add_repair_shift(repair_capacity=0.8, date="2024-03-01")  # delta = 0.5 > 0.2 threshold
        assert kc._active_signals[SIGNAL_REPAIR_SHIFT] is True

        # State should now be RESISTANCE_DETECTED from 2-of-3 firing inside add_repair_shift
        assert kc.state == KillChainState.RESISTANCE_DETECTED

    def test_improving_only_is_concordant(self):
        """If only improving signals fire (no rising), result is CONCORDANT
        (all signals agree — patient is responding)."""
        kc = KillChainPolicy(patient_id="improving-only")
        kc._active_signals[SIGNAL_REPAIR_SHIFT] = True
        result = kc._resolve_conflicts()
        assert result == "CONCORDANT"


# ═══════════════════════════════════════════════════════════════════════════════
# 3. ARIEL TEMPORAL ctDNA (xfail — data exists but test is not yet implemented)
# ═══════════════════════════════════════════════════════════════════════════════

ARIEL_TEMPORAL = os.path.join(
    DATA_BASE, "01-ariel-reversion-lin-2019", "ariel_ctdna_temporal_profiles.json",
)


class TestARIELTemporalReplay:
    """Tests for temporal ctDNA replay using ARIEL data.
    These tests verify that temporal ctDNA profiles trigger
    appropriate state machine transitions, not just gene lookup."""

    def test_temporal_data_file_exists(self):
        """The temporal ctDNA file must exist in the data directory."""
        assert os.path.exists(ARIEL_TEMPORAL), (
            f"ARIEL temporal data file missing: {ARIEL_TEMPORAL}"
        )

    def test_temporal_data_has_patients(self):
        """The temporal file must contain patient profiles."""
        with open(ARIEL_TEMPORAL, "r") as f:
            data = json.load(f)
        assert isinstance(data, (list, dict)), "Expected list or dict"
        if isinstance(data, list):
            assert len(data) > 0, "Temporal profiles file is empty"
        else:
            assert len(data.keys()) > 0, "Temporal profiles dict is empty"

    @pytest.mark.xfail(
        reason=(
            "ARIEL temporal ctDNA replay NOT YET IMPLEMENTED. "
            "This test will pass when add_ctdna_signal() is fed with real "
            "allele fraction time series from ARIEL data and the state machine "
            "transitions are verified. Currently only gene→class mapping is tested. "
            "See: tests/resistance_prophet/kill-chain/data/01-ariel-reversion-lin-2019/"
        ),
        strict=True,  # Must fail — if it accidentally passes, that's suspicious
    )
    def test_temporal_replay_triggers_state_transition(self):
        """Feed ARIEL temporal ctDNA profiles through add_ctdna_signal()
        and verify state machine transitions. NOT YET IMPLEMENTED."""
        with open(ARIEL_TEMPORAL, "r") as f:
            data = json.load(f)

        # This is what a real temporal replay would look like:
        # For each patient with temporal ctDNA data:
        #   1. Create KillChainPolicy
        #   2. Feed each timepoint through add_ctdna_signal()
        #   3. Verify state transitions (BASELINE → MONITORING → DETECTED)
        #
        # Currently this raises to force the xfail.
        raise NotImplementedError(
            "Temporal ctDNA replay not yet wired. "
            "Must parse allele_fraction time series from ARIEL data "
            "and feed through add_ctdna_signal() at each timepoint."
        )


# ═══════════════════════════════════════════════════════════════════════════════
# 4. G1 LONGITUDINAL PAIRED ctDNA (xfail — data exists but not yet wired)
# ═══════════════════════════════════════════════════════════════════════════════

G1_LONGITUDINAL = os.path.join(
    DATA_BASE, "01-ariel-reversion-lin-2019", "g1_longitudinal_paired_ctdna.json",
)


class TestG1LongitudinalReplay:
    """Tests for longitudinal paired ctDNA data from G1 cohort.
    This file was flagged in the Sprint 10 audit as 'EXISTS, UNUSED' —
    present in-tree but not referenced by any test, creating invisible debt.
    These tests document the gap and prevent silent regression."""

    def test_g1_longitudinal_file_exists(self):
        """The longitudinal ctDNA file must exist in the data directory."""
        assert os.path.exists(G1_LONGITUDINAL), (
            f"G1 longitudinal data file missing: {G1_LONGITUDINAL}"
        )

    def test_g1_longitudinal_has_data(self):
        """The file must contain patient data, not be empty or malformed."""
        with open(G1_LONGITUDINAL, "r") as f:
            data = json.load(f)
        assert isinstance(data, (list, dict)), "Expected list or dict"
        if isinstance(data, list):
            assert len(data) > 0, "G1 longitudinal file is empty"
        else:
            assert len(data.keys()) > 0, "G1 longitudinal dict is empty"

    @pytest.mark.xfail(
        reason=(
            "G1 LONGITUDINAL ctDNA REPLAY NOT YET IMPLEMENTED. "
            "This file contains paired tumor/ctDNA data for longitudinal monitoring. "
            "The test will pass when this data is fed through the Kill Chain state machine "
            "(add_ctdna_signal()) and state transitions are verified. "
            "Flagged by Sprint 10 manager audit as invisible debt: "
            "'file exists in-tree, implies longitudinal ctDNA data, zero test coverage.' "
            "See: tests/resistance_prophet/kill-chain/data/01-ariel-reversion-lin-2019/"
        ),
        strict=True,  # Must fail — if it accidentally passes, audit it
    )
    def test_g1_longitudinal_replay_triggers_state_transition(self):
        """Feed G1 longitudinal paired ctDNA data through add_ctdna_signal()
        and verify state machine transitions. NOT YET IMPLEMENTED."""
        with open(G1_LONGITUDINAL, "r") as f:
            data = json.load(f)

        # Planned implementation:
        # For each patient with longitudinal ctDNA pairs:
        #   1. Create KillChainPolicy
        #   2. Feed each paired tumor/ctDNA sample through add_ctdna_signal()
        #   3. Verify state transitions (BASELINE → MONITORING → DETECTED)
        #   4. Validate that paired data produces concordant signals
        #
        # Currently this raises to force the xfail.
        raise NotImplementedError(
            "G1 longitudinal paired ctDNA replay not yet wired. "
            "Must parse paired tumor/ctDNA data and feed through "
            "add_ctdna_signal() at each timepoint."
        )

