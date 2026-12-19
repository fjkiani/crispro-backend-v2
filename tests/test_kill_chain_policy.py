"""
Kill Chain Regression Tests — v1 (2-of-3 trigger extension)
=============================================================

v0 tests (9 sub-tests, updated for v1 provenance schema):
  Test 1: Stable CA-125 → state stays MONITORING, score stays default 0.5
  Test 2: Rising CA-125 → in v1. 3 consecutive rises set CA125_RISING flag;
          RESISTANCE_DETECTED fires only when a genomic signal (HRD or REPAIR) also active.
          Holistic score changes when kill chain is active.
  Test 3: BRCA_REVERSION vector + re-ranking changes

2-of-3 tests (3 new required):
  2of3-A: HRD drop alone → WATCH (no RESISTANCE_DETECTED, score unchanged)
  2of3-B: HRD drop + CA-125 rising → HIGH RESISTANCE_DETECTED, score computed
  2of3-C: REPAIR_SHIFT + CA-125 rising → HIGH RESISTANCE_DETECTED, provenance includes REPAIR_SHIFT

All tests are fully offline — no network calls to ClinicalTrials.gov.

Run:
    python3 -m pytest tests/test_kill_chain_policy.py -v
"""
import pytest
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.kill_chain_policy import (
    KillChainPolicy,
    KillChainState,
    ResistanceClass,
    RESISTANCE_RISK_DEFAULT,
    RESISTANCE_RISK_MODERATE,
    RESISTANCE_RISK_SEVERE,
    CONFIDENCE_HIGH,
    CONFIDENCE_WATCH,
    SIGNAL_CA125_RISING,
    SIGNAL_HRD_SHIFT,
    SIGNAL_REPAIR_SHIFT,
    compute_resistance_aware_score,
)
from api.services.kill_chain.models import (
    SIGNAL_EVO2_C_PHENOCOPY,
    SIGNAL_EVO2_D_RESISTANT,
)
from api.services.mechanism_fit_ranker import MechanismFitRanker


# ─────────────────────────────────────────────────────────────────────────────
# TEST 1 — Stable CA-125 → stays MONITORING, resistance_risk stays default
# ─────────────────────────────────────────────────────────────────────────────

class TestStableCA125StaysMonitoring:

    def test_stable_values_no_resistance_trigger(self):
        """Stable CA-125 (not strictly rising) must NOT trigger resistance."""
        kc = KillChainPolicy(patient_id="TEST-STABLE")
        kc.add_ca125(2800, "2026-01-01")
        kc.add_ca125(2750, "2026-01-15")   # drop
        result = kc.add_ca125(2800, "2026-02-01")  # rise from 2750 but not from first

        assert result["state"] in (
            KillChainState.MONITORING.value,
            KillChainState.BASELINE.value,
        ), f"Expected MONITORING/BASELINE, got {result['state']}"
        assert result["resistance_event"] is None, (
            f"Expected no resistance event, got {result['resistance_event']}"
        )

    def test_stable_resistance_risk_stays_default(self):
        """resistance_risk_score must remain 0.5 (default/RUO) when no trigger."""
        kc = KillChainPolicy(patient_id="TEST-STABLE-SCORE")
        kc.add_ca125(1000, "2026-01-01")
        kc.add_ca125(1050, "2026-01-15")   # one rise only
        result = kc.add_ca125(900,  "2026-02-01")   # drop — breaks the run

        score, is_default, prov = kc.get_resistance_risk_score()
        assert score == RESISTANCE_RISK_DEFAULT, (
            f"resistance_risk_score should be {RESISTANCE_RISK_DEFAULT}, got {score}"
        )
        assert is_default is True, (
            "resistance_risk_is_default should be True when no trigger fired"
        )
        assert prov.get("ruo") is True, "Provenance must mark score as RUO"

    def test_two_rises_not_enough(self):
        """2 consecutive rises must NOT trigger resistance (need 3)."""
        kc = KillChainPolicy(patient_id="TEST-TWO-RISES")
        kc.add_ca125(100, "2026-01-01")
        kc.add_ca125(200, "2026-01-15")
        result = kc.add_ca125(300, "2026-02-01")   # only 3 values but must check strictly
        # With exactly 3 values all rising, this SHOULD trigger.
        # But if first added as 2 values, last add = 3 total → trigger IS expected here.
        # This test verifies what happens with only 2 values before the trigger check:
        kc2 = KillChainPolicy(patient_id="TEST-TWO-RISES-2")
        kc2.add_ca125(500, "2026-01-01")
        result2 = kc2.add_ca125(600, "2026-01-15")
        # Only 2 CA-125 values → trigger requires 3 → no trigger
        assert result2["resistance_event"] is None, (
            "2 CA-125 values should not trigger resistance (need 3)"
        )


# ─────────────────────────────────────────────────────────────────────────────
# TEST 2 — Rising CA-125 × 3 → RESISTANCE_DETECTED + score changes
# ─────────────────────────────────────────────────────────────────────────────

class TestRisingCA125TriggersResistance:

    def test_three_consecutive_rises_set_flag(self):
        """In v1, 3 consecutive CA-125 rises set CA125_RISING flag (not immediately RESISTANCE_DETECTED)."""
        kc = KillChainPolicy(patient_id="TEST-RISING")
        kc.add_ca125(2000, "2026-01-01")
        kc.add_ca125(2400, "2026-01-15")
        result = kc.add_ca125(2842, "2026-02-01")

        # v1: CA125_RISING flag set; state stays MONITORING until genomic confirmation
        assert result["active_signals"][SIGNAL_CA125_RISING] is True, (
            "CA125_RISING flag must be set after 3 consecutive rises"
        )
        # Without genomic signal, stays MONITORING with WATCH confidence
        assert result["state"] == KillChainState.MONITORING.value, (
            f"v1 requires 2-of-3 confirmation; expected MONITORING, got {result['state']}"
        )
        assert result["confidence"] == CONFIDENCE_WATCH, (
            f"Expected WATCH confidence with only CA-125 signal, got {result['confidence']}"
        )
        assert result["resistance_event"] is None, (
            "v1: resistance_event should be None without genomic confirmation"
        )

    def test_resistance_risk_score_stays_default_without_genomic(self):
        """v1: CA-125 rising alone must NOT change resistance_risk_score."""
        kc = KillChainPolicy(patient_id="TEST-SCORE-CHANGE")
        kc.add_ca125(1500, "2026-01-01")
        kc.add_ca125(2000, "2026-01-15")
        kc.add_ca125(2800, "2026-02-01")

        score, is_default, prov = kc.get_resistance_risk_score()

        # v1: CA-125 only → WATCH → score stays default
        assert score == RESISTANCE_RISK_DEFAULT, (
            f"v1: score must stay default 0.5 without genomic confirmation, got {score}"
        )
        assert is_default is True, (
            "resistance_risk_is_default must stay True with only CA-125 signal"
        )
        assert prov["ruo"] is True

    def test_holistic_score_changes_after_2of3_trigger(self):
        """Holistic score must change when scored with post-trigger (HIGH) resistance_risk_score."""
        trial = {
            "nct_id": "NCT_TEST",
            "mechanism_fit_score": 0.85,
            "eligibility_score": 0.74,
            "pgx_safety_score": 1.0,
            "resistance_risk_score": RESISTANCE_RISK_DEFAULT,
            "holistic_score": None,
            "combined_score": None,
            "match_score": None,
        }

        # Score before trigger (no kill chain)
        trial_before = compute_resistance_aware_score(dict(trial), kill_chain=None)
        before_holistic = trial_before["holistic_score"]

        # Score after 2-of-3 HIGH trigger (CA-125 + HRD)
        kc = KillChainPolicy(patient_id="TEST-HOLISTIC")
        kc.add_ca125(1000, "2026-01-01")
        kc.add_ca125(1500, "2026-01-15")
        kc.add_ca125(2200, "2026-02-01")  # CA125_RISING set
        kc.add_hrd_event(55, 0.8, "2026-01-10")   # baseline
        kc.add_hrd_event(40, 0.8, "2026-02-05")   # HRD drop 15pts → HRD_SHIFT → HIGH fires

        trial_after = compute_resistance_aware_score(dict(trial), kill_chain=kc)
        after_holistic = trial_after["holistic_score"]

        assert after_holistic != before_holistic, (
            f"Holistic score must change after HIGH trigger: before={before_holistic}, after={after_holistic}"
        )
        assert after_holistic < before_holistic, (
            f"Post-trigger score must be lower (high resistance risk): {after_holistic} vs {before_holistic}"
        )


# ─────────────────────────────────────────────────────────────────────────────
# TEST 3 — BRCA_REVERSION → vector changes → reranking changes
# ─────────────────────────────────────────────────────────────────────────────

class TestBRCAReversionChangesRanking:

    _TRIALS = [
        # DDR-dominant trial (best for baseline BRCA/HRD)
        {"nct_id": "NCT_DDR_HIGH", "title": "PARP + DDR Inhibitor",
         "moa_vector": {"ddr": 0.9, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.1, "efflux": 0.0},
         "eligibility_score": 0.75},
        # PI3K-dominant trial (better for BRCA reversion / PI3K bypass)
        {"nct_id": "NCT_PI3K_HIGH", "title": "PI3K + IO Combo",
         "moa_vector": {"ddr": 0.1, "mapk": 0.0, "pi3k": 0.8, "vegf": 0.0, "her2": 0.0, "io": 0.5, "efflux": 0.0},
         "eligibility_score": 0.72},
        # Balanced trial
        {"nct_id": "NCT_BALANCED", "title": "Broad Spectrum",
         "moa_vector": {"ddr": 0.3, "mapk": 0.2, "pi3k": 0.3, "vegf": 0.1, "her2": 0.0, "io": 0.3, "efflux": 0.0},
         "eligibility_score": 0.68},
    ]

    def _rank_with_vector(self, vector: dict) -> list:
        """Rank the 3 mock trials with a given patient vector."""
        ranker = MechanismFitRanker(alpha=0.7, beta=0.3)
        vector_list = [
            vector["ddr"], vector["mapk"], vector["pi3k"],
            vector["vegf"], vector["her2"], vector["io"], vector["efflux"]
        ]
        trials_for_rank = []
        for t in self._TRIALS:
            moa = t["moa_vector"]
            trials_for_rank.append({
                "nct_id": t["nct_id"],
                "title": t["title"],
                "eligibility_score": t["eligibility_score"],
                "moa_vector": [
                    moa["ddr"], moa["mapk"], moa["pi3k"],
                    moa["vegf"], moa["her2"], moa["io"], moa["efflux"]
                ]
            })

        scored = ranker.rank_trials(trials_for_rank, vector_list)
        # Return nct_ids in rank order
        return [t.nct_id for t in scored]

    def test_brca_reversion_vector_differs_from_baseline(self):
        """get_next_strike_vector('BRCA_REVERSION') must differ from baseline vector."""
        kc = KillChainPolicy(patient_id="TEST-BRCA")
        result = kc.get_next_strike_vector("BRCA_REVERSION")
        strike_vec = result["sae_mechanism_vector"]

        baseline_vec = {"ddr": 0.8, "mapk": 0.1, "pi3k": 0.1,
                        "vegf": 0.0, "her2": 0.0, "io": 0.3, "efflux": 0.0}

        assert strike_vec != baseline_vec, (
            "BRCA_REVERSION vector must differ from baseline"
        )
        assert strike_vec["pi3k"] > baseline_vec["pi3k"], (
            f"BRCA reversion must upweight PI3K: {strike_vec['pi3k']} > {baseline_vec['pi3k']}"
        )
        assert strike_vec["ddr"] < baseline_vec["ddr"], (
            f"BRCA reversion must downweight DDR: {strike_vec['ddr']} < {baseline_vec['ddr']}"
        )

    def test_get_resistance_class_from_variants(self):
        """get_resistance_class must identify BRCA_REVERSION from BRCA1 variant."""
        kc = KillChainPolicy(patient_id="TEST-BRCA-CLASS")
        rc = kc.get_resistance_class([{"gene": "BRCA1", "variant": "reversion"}])
        assert rc == ResistanceClass.BRCA_REVERSION.value, (
            f"Expected BRCA_REVERSION, got {rc}"
        )

    def test_brca_reversion_changes_trial_ranking(self):
        """BRCA_REVERSION vector must change trial ranking order vs baseline."""
        baseline_vector = {"ddr": 0.8, "mapk": 0.1, "pi3k": 0.1,
                           "vegf": 0.0, "her2": 0.0, "io": 0.3, "efflux": 0.0}

        kc = KillChainPolicy(patient_id="TEST-BRCA-RANK")
        strike_result = kc.get_next_strike_vector("BRCA_REVERSION")
        brca_vector = strike_result["sae_mechanism_vector"]

        # Rank trials with each vector
        baseline_order = self._rank_with_vector(baseline_vector)
        brca_order     = self._rank_with_vector(brca_vector)

        assert baseline_order != brca_order, (
            f"Trial order must change after BRCA reversion vector update.\n"
            f"Baseline: {baseline_order}\n"
            f"BRCA:     {brca_order}"
        )
        # DDR-heavy trial should rank #1 on baseline, PI3K-heavy should rise after reversion
        if len(baseline_order) >= 1:
            assert baseline_order[0] == "NCT_DDR_HIGH", (
                f"Baseline should rank DDR trial first, got {baseline_order[0]}"
            )
        if len(brca_order) >= 1:
            assert brca_order[0] != "NCT_DDR_HIGH", (
                f"Post-BRCA-reversion, DDR trial should NOT be #1. Got {brca_order[0]}"
            )


# ─────────────────────────────────────────────────────────────────────────────
# 2-OF-3 TESTS (v1) — 3 required by manager
# ─────────────────────────────────────────────────────────────────────────────

class TestTwoOfThreeTriggers:
    """
    Manager-required 2-of-3 tests:
    A) HRD drop alone → WATCH, no state change, score unchanged
    B) HRD drop + CA-125 rising → HIGH RESISTANCE_DETECTED, score computed
    C) REPAIR_SHIFT + CA-125 rising → HIGH RESISTANCE_DETECTED, REPAIR_SHIFT in provenance
    """

    # ── 2of3-A: HRD drop alone → WATCH ──────────────────────────────────────────

    def test_hrd_drop_alone_is_watch_not_resistance(self):
        """HRD drop >10 with no CA-125 rising → WATCH, NOT RESISTANCE_DETECTED."""
        kc = KillChainPolicy(patient_id="TEST-HRD-ALONE")
        # Set baseline
        kc.add_hrd_event(60, 0.9, "2026-01-01")
        # Drop 15 pts → HRD_SHIFT flagged
        result = kc.add_hrd_event(45, 0.9, "2026-02-01")

        assert result["state"] == KillChainState.MONITORING.value, (
            f"HRD drop alone must stay MONITORING, got {result['state']}"
        )
        assert result["confidence"] == CONFIDENCE_WATCH, (
            f"Expected WATCH confidence, got {result['confidence']}"
        )
        assert result["resistance_event"] is None, (
            "HRD drop alone must NOT fire resistance_event"
        )
        assert result["hrd_flag"] is True, "HRD_SHIFT flag must be set"
        assert result["watch_only"] is True, "watch_only must be True for single-signal"

    def test_hrd_drop_alone_score_stays_default(self):
        """WATCH signal must NOT change resistance_risk_score from default 0.5."""
        kc = KillChainPolicy(patient_id="TEST-HRD-SCORE")
        kc.add_hrd_event(60, 0.9, "2026-01-01")   # baseline
        kc.add_hrd_event(45, 0.9, "2026-02-01")   # HRD_SHIFT flagged

        score, is_default, prov = kc.get_resistance_risk_score()
        assert score == RESISTANCE_RISK_DEFAULT, (
            f"WATCH must NOT change resistance_risk_score from 0.5, got {score}"
        )
        assert is_default is True, (
            "resistance_risk_is_default must stay True on WATCH"
        )
        assert prov["ruo"] is True, "Provenance must mark score as RUO in WATCH state"

    # ── 2of3-B: HRD drop + CA-125 rising → HIGH ───────────────────────────────

    def test_hrd_drop_plus_ca125_rising_fires_resistance(self):
        """CA-125 rising + HRD drop >10 → RESISTANCE_DETECTED with HIGH confidence."""
        kc = KillChainPolicy(patient_id="TEST-HRD-PLUS-CA125")
        # Set CA-125 rising flag
        kc.add_ca125(2000, "2026-01-01")
        kc.add_ca125(2400, "2026-01-15")
        kc.add_ca125(2842, "2026-02-01")   # CA125_RISING flagged
        # Set HRD baseline then drop
        kc.add_hrd_event(60, 0.9, "2026-01-10")   # baseline
        result = kc.add_hrd_event(45, 0.9, "2026-02-10")  # drop 15pts → 2-of-3 fires

        assert result["state"] == KillChainState.RESISTANCE_DETECTED.value, (
            f"Expected RESISTANCE_DETECTED, got {result['state']}"
        )
        assert result["confidence"] == CONFIDENCE_HIGH, (
            f"Expected HIGH confidence, got {result['confidence']}"
        )
        assert result["resistance_event"] is not None, "resistance_event must be populated"
        assert result["resistance_event"]["action"] == "rerank_trials"
        assert SIGNAL_HRD_SHIFT in result["resistance_event"]["triggers"], (
            f"HRD_SHIFT must be in triggers: {result['resistance_event']['triggers']}"
        )
        assert SIGNAL_CA125_RISING in result["resistance_event"]["triggers"], (
            f"CA125_RISING must be in triggers: {result['resistance_event']['triggers']}"
        )

    def test_hrd_plus_ca125_score_computed_non_default(self):
        """After 2-of-3 HIGH trigger, resistance_risk_score must be computed (non-default)."""
        kc = KillChainPolicy(patient_id="TEST-HRD-PLUS-SCORE")
        kc.add_ca125(2000, "2026-01-01")
        kc.add_ca125(2400, "2026-01-15")
        kc.add_ca125(2842, "2026-02-01")
        kc.add_hrd_event(60, 0.9, "2026-01-10")
        kc.add_hrd_event(45, 0.9, "2026-02-10")

        score, is_default, prov = kc.get_resistance_risk_score()
        assert score != RESISTANCE_RISK_DEFAULT, (
            f"Score must change from 0.5 after HIGH trigger, got {score}"
        )
        assert is_default is False, (
            "resistance_risk_is_default must be False after HIGH confirmation"
        )
        assert score < RESISTANCE_RISK_DEFAULT, (
            f"Safety score < 0.5 means high resistance risk: {score}"
        )
        assert prov["source"] == "kill_chain_v1"
        assert prov["confidence"] == CONFIDENCE_HIGH
        assert SIGNAL_HRD_SHIFT in prov["triggers"], "HRD_SHIFT must appear in provenance triggers"
        assert prov["ruo"] is True

    # ── 2of3-C: REPAIR_SHIFT + CA-125 rising → HIGH ────────────────────────────

    def test_repair_shift_plus_ca125_fires_resistance(self):
        """CA-125 rising + repair_capacity change >0.2 → RESISTANCE_DETECTED HIGH."""
        kc = KillChainPolicy(patient_id="TEST-REPAIR-PLUS-CA125")
        # CA-125 rising
        kc.add_ca125(1800, "2026-01-01")
        kc.add_ca125(2100, "2026-01-15")
        kc.add_ca125(2500, "2026-02-01")   # CA125_RISING
        # REPAIR: baseline 0.8, drop to 0.55 = delta -0.25 > threshold 0.2
        kc.add_hrd_event(55, 0.8, "2026-01-10")   # baseline
        result = kc.add_hrd_event(53, 0.55, "2026-02-10")  # repair drops 0.25 → REPAIR_SHIFT

        assert result["state"] == KillChainState.RESISTANCE_DETECTED.value, (
            f"Expected RESISTANCE_DETECTED, got {result['state']}"
        )
        assert result["confidence"] == CONFIDENCE_HIGH
        assert result["repair_flag"] is True, "REPAIR_SHIFT flag must be set"
        assert SIGNAL_REPAIR_SHIFT in result["active_signals"] and \
               result["active_signals"][SIGNAL_REPAIR_SHIFT] is True

    def test_repair_shift_provenance_includes_repair_signal(self):
        """Provenance after REPAIR_SHIFT + CA-125 trigger must list REPAIR_SHIFT."""
        kc = KillChainPolicy(patient_id="TEST-REPAIR-PROV")
        kc.add_ca125(1800, "2026-01-01")
        kc.add_ca125(2100, "2026-01-15")
        kc.add_ca125(2500, "2026-02-01")
        kc.add_hrd_event(55, 0.8, "2026-01-10")
        kc.add_hrd_event(53, 0.55, "2026-02-10")

        score, is_default, prov = kc.get_resistance_risk_score()
        assert is_default is False
        assert score < RESISTANCE_RISK_DEFAULT
        assert SIGNAL_REPAIR_SHIFT in prov["triggers"], (
            f"REPAIR_SHIFT must be in provenance triggers: {prov['triggers']}"
        )
        assert SIGNAL_CA125_RISING in prov["triggers"], (
            f"CA125_RISING must be in provenance triggers: {prov['triggers']}"
        )
        assert prov["ruo"] is True
        # repair_delta should be negative (drop in capacity)
        assert prov["repair_delta"] is not None
        assert abs(prov["repair_delta"]) > 0.2, (
            f"repair_delta should exceed threshold 0.2: {prov['repair_delta']}"
        )

    def test_add_repair_shift_without_hrd_and_therapy_fit_bridge(self):
        """Seam 7: add_repair_shift works with hrd_score=None and bridges into score_therapy_fit_v4."""
        from api.services.therapy_fit_v4.engine import score_therapy_fit_v4
        from api.services.therapy_fit_v4.schemas import TherapyFitV4Request, Tier1GenomicInput

        kc = KillChainPolicy(patient_id="AK-REPAIR-NO-HRD")
        r1 = kc.add_repair_shift(repair_capacity=0.80, date="2026-01-10")
        assert r1["baseline_set"] is True
        r2 = kc.add_repair_shift(repair_capacity=0.50, date="2026-02-10")
        assert r2["repair_flag"] is True
        assert kc._active_signals[SIGNAL_REPAIR_SHIFT] is True
        assert kc.hrd_history[0].hrd_score is None

        bridge = kc.export_therapy_fit_bridge()
        assert bridge["active_signals"][SIGNAL_REPAIR_SHIFT] is True

        res = score_therapy_fit_v4(
            TherapyFitV4Request(
                patient_id="AK-REPAIR-NO-HRD",
                cancer_type="ovarian",
                stage="IVB",
                tier1_dna=Tier1GenomicInput(mutations=[{"gene": "TP53", "hgvs_p": "p.R175H"}]),
            ),
            kill_chain=kc,
        )
        assert res.kill_chain_bridge is not None
        assert res.kill_chain_bridge["active_signals"][SIGNAL_REPAIR_SHIFT] is True


# ─────────────────────────────────────────────────────────────────────────────
# PASS 2B regression — falsy 0.0, Evo2 fail-closed, C/D semantics, escalation
# ─────────────────────────────────────────────────────────────────────────────

class TestPass2BKillChainRegressions:

    def test_pgx_zero_preserved_without_kill_chain(self):
        trial = {
            "eligibility_score": 0.8,
            "mechanism_fit_score": 0.7,
            "pgx_safety_score": 0.0,
            "resistance_risk_score": 0.0,
        }
        out = compute_resistance_aware_score(dict(trial), kill_chain=None)
        assert out["pgx_safety_score"] == 0.0
        assert out["resistance_risk_score"] == 0.0
        assert out["holistic_score"] == pytest.approx(0.52)
        assert out["combined_score"] == pytest.approx(0.52)

    def test_pgx_zero_preserved_with_kill_chain(self):
        kc = KillChainPolicy(patient_id="TEST-PGX-ZERO")
        trial = {"eligibility_score": 0.8, "mechanism_fit_score": 0.7, "pgx_safety_score": 0.0}
        out = compute_resistance_aware_score(trial, kill_chain=kc)
        assert out["pgx_safety_score"] == 0.0
        assert out["holistic_score"] == pytest.approx(0.595)

    def test_apply_evo2_gate_missing_hrd_fail_closed(self):
        kc = KillChainPolicy(patient_id="TEST-MISSING-HRD")
        result = kc.apply_evo2_gate(ddr_mutations=[], hrd_sum=None)
        assert result["evo2_gate"]["scenario_code"] == "NOT_ASSESSABLE_MISSING_HRD"
        assert result["active_signals"][SIGNAL_EVO2_C_PHENOCOPY] is False
        assert result["active_signals"][SIGNAL_EVO2_D_RESISTANT] is False
        assert result["resistance_event"] is None
        assert kc.state == KillChainState.BASELINE
        assert kc.state != KillChainState.RESISTANCE_DETECTED

    def test_c_phenocopy_plus_ca125_does_not_trigger_resistance(self):
        kc = KillChainPolicy(patient_id="TEST-C-PHENOCOPY")
        kc.add_ca125(2000, "2026-01-01")
        kc.add_ca125(2400, "2026-01-15")
        kc.add_ca125(2842, "2026-02-01")
        result = kc.apply_evo2_gate(scenario_code="C_PHENOCOPY")
        assert result["active_signals"][SIGNAL_EVO2_C_PHENOCOPY] is False
        assert result["state"] == KillChainState.MONITORING.value
        assert kc.state != KillChainState.RESISTANCE_DETECTED

    def test_d_resistant_plus_ca125_triggers_single_event_and_bridge(self):
        kc = KillChainPolicy(patient_id="TEST-D-RESISTANT")
        kc.add_ca125(2000, "2026-01-01")
        kc.add_ca125(2400, "2026-01-15")
        kc.add_ca125(2842, "2026-02-01")
        result = kc.apply_evo2_gate(scenario_code="D_RESISTANT")
        assert result["state"] == KillChainState.RESISTANCE_DETECTED.value
        assert len(kc.resistance_events) == 1
        bridge = kc.export_therapy_fit_bridge()
        assert bridge["parp_resistance_flag"] is True
        assert bridge["g_contra"]["PARP_Inhibitor"] == pytest.approx(0.55)
        assert bridge["calibration_status"] == "UNVERIFIED_HEURISTIC_POLICY_V1"
        assert result["active_signals"][SIGNAL_EVO2_D_RESISTANT] is True

    def test_moderate_escalates_to_severe_on_third_signal(self):
        kc = KillChainPolicy(patient_id="TEST-ESCALATE")
        kc.add_ca125(2000, "2026-01-01")
        kc.add_ca125(2400, "2026-01-15")
        kc.add_ca125(2842, "2026-02-01")
        kc.add_hrd_event(55, 0.8, "2026-01-10")
        kc.add_hrd_event(40, 0.7, "2026-02-10")
        assert kc.state == KillChainState.RESISTANCE_DETECTED
        assert kc._resistance_risk_score == RESISTANCE_RISK_MODERATE
        assert len(kc.resistance_events) == 1

        kc.add_nrf2_signal(True)
        assert kc._resistance_risk_score == RESISTANCE_RISK_SEVERE
        assert len(kc.resistance_events) == 2
        escalate_events = [
            e for e in kc.resistance_events if e.get("action") == "escalate_to_severe"
        ]
        assert len(escalate_events) == 1
        assert kc._resistance_risk_provenance.get("escalated") is True

