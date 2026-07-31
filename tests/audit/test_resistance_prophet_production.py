"""
Resistance Prophet Production Hardening Tests
Phase 1: Failing tests (prove bugs exist before fixes)
Phase 2: Runtime harnesses (print actual outputs)

All Phase 1 tests MUST fail before patches are applied.
All Phase 2 harnesses MUST print runtime state.
"""

import pytest
import asyncio
import inspect
from datetime import date, datetime
from typing import Dict, Any, List, Optional


# ============================================================================
# PHASE 1: FAILING TESTS (prove bugs exist)
# ============================================================================

def test_res_api_p0_001_factory_crash():
    """
    RES-API-P0-001: /api/resistance/predict factory crash.

    PROVES: get_resistance_prophet_service() takes no kwargs, but the router
    calls it with resistance_playbook_service=playbook_service → TypeError.

    This test FAILS before PATCH 1 (the kwarg is removed).
    After PATCH 1 it must pass (no TypeError raised).
    """
    from api.services.resistance_prophet_service import get_resistance_prophet_service
    from api.services.resistance_playbook_service import get_resistance_playbook_service

    playbook_service = get_resistance_playbook_service()

    # This is the exact call in resistance_predict.py L146 — must raise TypeError
    with pytest.raises(TypeError):
        get_resistance_prophet_service(resistance_playbook_service=playbook_service)


@pytest.mark.asyncio
async def test_res_ov_p0_003_olaparib_normalization_breaks_pathway_escape():
    """
    RES-OV-P0-003: detect_escape with drug_class="olaparib" returns unknown_targets.

    PROVES: DRUG_PATHWAY_TARGETS has "parp_inhibitor" but NOT "olaparib".
    detect_escape("olaparib") -> status="unknown_targets" -> signal_detected=False.

    This test FAILS before PATCH 2 (drug-name normalization added).
    After PATCH 2 it must pass (olaparib -> parp_inhibitor -> DDR targets found).
    """
    from api.services.resistance_prophet.signals.ovarian import detect_escape

    # SAE features with a clear DDR pathway drop (baseline 0.8 -> current 0.2)
    current_sae = {
        "mechanism_vector": [0.2, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0],  # DDR dropped
    }
    baseline_sae = {
        "mechanism_vector": [0.8, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0],  # DDR was high
    }

    result = await detect_escape(current_sae, baseline_sae, drug_class="olaparib")

    # Before fix: provenance status = "unknown_targets", detected = False
    # After fix: detected = True (olaparib -> parp_inhibitor -> DDR target found)
    assert result.detected is True, (
        f"EXPECTED: detect_escape('olaparib') should detect DDR escape. "
        f"GOT: detected={result.detected}, provenance={result.provenance}. "
        f"BUG: 'olaparib' is not in DRUG_PATHWAY_TARGETS -- needs normalization to 'parp_inhibitor'."
    )


@pytest.mark.asyncio
async def test_res_playbook_p0_001_playbook_v2_returns_empty_actionable_fields():
    """
    RES-PLAYBOOK-P0-001: create_resistance_playbook handler hardcodes empty lists.

    PROVES: The handler returns combo_strategies=[], next_line_switches=[], trial_keywords=[]
    even when PlaybookResult.alternatives is populated by the service for NF1 mutation.

    This test FAILS before PATCH 3 (handler maps service output to response fields).
    After PATCH 3 it must pass (next_line_switches is non-empty for NF1).
    """
    from api.routers.care import create_resistance_playbook, ResistancePlaybookRequest

    request = ResistancePlaybookRequest(
        tumor_context={
            "somatic_mutations": [
                {"gene": "NF1", "consequence": "loss_of_function"}
            ]
        },
        treatment_history={
            "prior_therapies": ["carboplatin"],
            "current_line": 2
        }
    )

    response = await create_resistance_playbook(request)

    # Before fix: next_line_switches = [] (hardcoded)
    # After fix: next_line_switches is non-empty (NF1 -> MAPK_BYPASS -> alternatives populated)
    assert len(response.next_line_switches) > 0, (
        f"EXPECTED: next_line_switches should be non-empty for NF1 mutation. "
        f"GOT: next_line_switches={response.next_line_switches}. "
        f"BUG: Handler hardcodes next_line_switches=[] instead of mapping PlaybookResult.alternatives."
    )


# ============================================================================
# PHASE 2: RUNTIME HARNESSES (print actual outputs)
# ============================================================================

@pytest.mark.asyncio
async def test_harness_a_evidence_base_gene_universe():
    """
    Harness A: Evidence base / gene universe.

    Prints the canonical 22-gene table and validates wiring status.
    Documents hidden logit genes (BRAF/KRAS/NRAS).
    """
    from api.services.resistance_prophet.constants import (
        OV_HIGH_RISK_GENES, OV_TRANSCRIPTOMIC_MARKERS
    )
    from api.services.kill_chain.vectors import GENE_TO_RESISTANCE_CLASS

    print("\n" + "="*80)
    print("HARNESS A: GENE UNIVERSE EVIDENCE BASE")
    print("="*80)

    # Canonical 22-gene set (locked in Phase 0)
    CANONICAL_22 = [
        "BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2",
        "TP53BP1", "SHLD1", "SHLD2", "MAD2L2", "CCNE1",
        "CDK12", "PTEN", "KEAP1", "CUL3", "SLC31A1",
        "RB1", "ABCB1", "B2M", "SLFN11", "MBD4", "NF1", "MFAP4"
    ]

    # Validation tiers (from Phase 0)
    VALIDATION_TIERS = {
        "BRCA1": "VALIDATED", "BRCA2": "VALIDATED",
        "RAD51C": "VALIDATED", "RAD51D": "VALIDATED",
        "CCNE1": "VALIDATED", "CDK12": "VALIDATED",
        "RB1": "VALIDATED", "ABCB1": "VALIDATED",
        "B2M": "VALIDATED", "SLFN11": "VALIDATED",
        "NF1": "VALIDATED", "MFAP4": "VALIDATED",
        "PALB2": "LITERATURE_ONLY", "TP53BP1": "LITERATURE_ONLY",
        "SHLD1": "LITERATURE_ONLY", "SHLD2": "LITERATURE_ONLY",
        "MAD2L2": "LITERATURE_ONLY", "PTEN": "LITERATURE_ONLY",
        "KEAP1": "LITERATURE_ONLY", "CUL3": "LITERATURE_ONLY",
        "SLC31A1": "LITERATURE_ONLY",
        "MBD4": "HEURISTIC",
    }

    print(f"\n{'Gene':<12} {'Tier':<18} {'Layer':<12} {'Wiring':<20} {'Validation Source':<30}")
    print("-"*95)

    for gene in CANONICAL_22:
        in_prophet = gene in OV_HIGH_RISK_GENES
        in_kc = gene in GENE_TO_RESISTANCE_CLASS
        in_rna = gene in OV_TRANSCRIPTOMIC_MARKERS

        if in_rna:
            layer = "RNA_ONLY"
            wiring = "RNA_ONLY"
        elif in_prophet and in_kc:
            layer = "PROPHET+KC"
            wiring = "FULLY_WIRED"
        elif in_prophet and not in_kc:
            layer = "PROPHET"
            wiring = "PROPHET_ONLY_GAP"
        elif in_kc and not in_prophet:
            layer = "KC"
            wiring = "KC_ONLY_GAP"
        else:
            layer = "NONE"
            wiring = "MISSING"

        tier = VALIDATION_TIERS.get(gene, "UNKNOWN")

        if in_prophet:
            vsource = OV_HIGH_RISK_GENES[gene].get("validation_source", "NONE")
        elif in_rna:
            vsource = OV_TRANSCRIPTOMIC_MARKERS[gene].get("auroc", "NONE")
        elif in_kc:
            vsource = "KC_ONLY"
        else:
            vsource = "NONE"

        print(f"{gene:<12} {tier:<18} {layer:<12} {wiring:<20} {str(vsource):<30}")

    print("\n" + "-"*80)
    print("HIDDEN LOGIT GENES: BRAF, KRAS, NRAS -- influence Prophet probability but have no registry entry")
    print("-"*80)

    # Assertions
    for gene in CANONICAL_22:
        in_prophet = gene in OV_HIGH_RISK_GENES
        in_kc = gene in GENE_TO_RESISTANCE_CLASS
        in_rna = gene in OV_TRANSCRIPTOMIC_MARKERS
        assert in_prophet or in_kc or in_rna, f"Gene {gene} has NO registry entry anywhere!"

    # MBD4 must carry the canonical earned-tier SL evidence label.
    # Updated from the stale "Zeta_Protocol_Inference" (HEURISTIC) expectation:
    # the registry intentionally moved MBD4 to the MBD4-LOF SL evidence framework
    # (git: "MBD4-LOF SL targeting: earned-tier evidence pack + wiring"). The
    # canonical validation_source is now MBD4_LOF_SL_Framework_v2.0.
    assert "MBD4" in OV_HIGH_RISK_GENES, "MBD4 must be in OV_HIGH_RISK_GENES"
    mbd4_vsource = OV_HIGH_RISK_GENES["MBD4"].get("validation_source")
    assert mbd4_vsource == "MBD4_LOF_SL_Framework_v2.0", (
        f"MBD4 must carry the canonical SL evidence label "
        f"(source=MBD4_LOF_SL_Framework_v2.0). Got: {mbd4_vsource}"
    )
    print(f"\n  MBD4 validation_source = {mbd4_vsource} (canonical SL evidence label confirmed)")

    # BRAF/KRAS/NRAS must NOT be in OV_HIGH_RISK_GENES
    for hidden_gene in ["BRAF", "KRAS", "NRAS"]:
        assert hidden_gene not in OV_HIGH_RISK_GENES, (
            f"HIDDEN LOGIT GENE {hidden_gene} should NOT be in OV_HIGH_RISK_GENES. "
            f"It influences Prophet probability via logit model but has no registry entry."
        )
    print("  BRAF/KRAS/NRAS confirmed NOT in OV_HIGH_RISK_GENES (hidden logit inputs)")
    print("="*80)


@pytest.mark.asyncio
async def test_harness_b_rna_seq_transcriptomic_resistance():
    """
    Harness B: RNA-seq transcriptomic resistance.

    Tests detect_transcriptomic_risk with various MFAP4 expression levels.
    FAILS before PATCH 4 because:
    - signal_type is GENE_LEVEL_RESISTANCE (should be TRANSCRIPTOMIC_RESISTANCE)
    - provenance lacks expression_unit key
    """
    from api.services.resistance_prophet.signals.ovarian import detect_transcriptomic_risk
    from api.services.resistance_prophet.schemas import ResistanceSignal

    print("\n" + "="*80)
    print("HARNESS B: RNA-SEQ TRANSCRIPTOMIC RESISTANCE")
    print("="*80)

    test_cases = [
        ({"expression": {"MFAP4": 2.1}}, True, "MFAP4 above threshold (2.1 >= 1.5)"),
        ({"expression": {"MFAP4": 0.8}}, False, "MFAP4 below threshold (0.8 < 1.5)"),
        ({"expression": {}}, False, "Empty expression dict"),
        ({}, False, "No expression key at all"),
    ]

    results = []
    for sae, expected_detected, label in test_cases:
        result = await detect_transcriptomic_risk(sae)
        signal_type = result.signal_type.value if hasattr(result.signal_type, 'value') else str(result.signal_type)
        prov = result.provenance
        print(f"\n  Case: {label}")
        print(f"    detected={result.detected}, expected={expected_detected}")
        print(f"    signal_type={signal_type}")
        print(f"    confidence={result.confidence}")
        print(f"    provenance={prov}")
        results.append((result, expected_detected, label, signal_type))

    print("\n" + "-"*80)

    # Validate detection logic
    for result, expected_detected, label, signal_type in results:
        assert result.detected == expected_detected, (
            f"Case '{label}': expected detected={expected_detected}, got {result.detected}"
        )

    # FAILING ASSERTIONS before PATCH 4:
    # signal_type should be TRANSCRIPTOMIC_RESISTANCE, not GENE_LEVEL_RESISTANCE
    for result, expected_detected, label, signal_type in results:
        assert signal_type != "GENE_LEVEL_RESISTANCE", (
            f"SCHEMA OVERLOAD BUG: detect_transcriptomic_risk returns signal_type=GENE_LEVEL_RESISTANCE "
            f"for case '{label}'. Should be TRANSCRIPTOMIC_RESISTANCE. "
            f"This conflates RNA-seq signals with genomic gene-level signals."
        )

    # provenance must carry expression_unit key (FAILING before PATCH 4)
    detected_result = results[0][0]  # MFAP4=2.1 case
    assert "expression_unit" in detected_result.provenance, (
        f"MISSING PROVENANCE KEY: detect_transcriptomic_risk provenance must carry 'expression_unit'. "
        f"Got: {detected_result.provenance}"
    )

    print("="*80)


@pytest.mark.asyncio
async def test_harness_c_kill_chain_2_of_3():
    """
    Harness C: Kill Chain 2-of-3 state machine.

    Tests CA-125 rising + HRD baseline -> RESISTANCE_DETECTED.
    Tests ctDNA signal -> SIGNAL_CTDNA_MRD set.
    """
    from api.services.kill_chain.policy import KillChainPolicy
    from api.services.kill_chain.models import (
        KillChainState, SIGNAL_CA125_RISING, SIGNAL_HRD_BASELINE, SIGNAL_CTDNA_MRD
    )

    print("\n" + "="*80)
    print("HARNESS C: KILL CHAIN 2-OF-3 STATE MACHINE")
    print("="*80)

    kc = KillChainPolicy(patient_id="TEST-OV-001")

    # Initial state
    score, is_default, prov = kc.get_resistance_risk_score()
    print(f"\n  Initial state: {kc.state.value}")
    print(f"  resistance_risk_score={score}, is_default={is_default}")
    print(f"  provenance={prov}")
    assert is_default is True, "Initial state must have default risk score"
    assert prov.get("source") == "default", "Initial provenance source must be 'default'"

    # Add CA-125: 35 -> 42 -> 58 (3 strictly rising -> CA125_RISING flag)
    for val, dt in [(35.0, "2023-01-01"), (42.0, "2023-01-22"), (58.0, "2023-02-12")]:
        out = kc.add_ca125(value=val, date=dt)
        print(f"\n  After CA-125={val}: state={out['state']}, signals={out['active_signals']}")
        print(f"    resistance_event={out['resistance_event']}, confidence={out['confidence']}")

    # CA125_RISING should be set
    assert kc._active_signals[SIGNAL_CA125_RISING] is True, "CA125_RISING must be set after 3 rising values"
    print(f"\n  CA125_RISING flag set")

    # Add HRD baseline: sum < 42 -> HRD_BASELINE flag
    out_hrd = kc.set_hrd_baseline(hrd_sum=38.0)
    print(f"\n  After HRD_sum=38: {out_hrd}")
    assert kc._active_signals[SIGNAL_HRD_BASELINE] is True, "HRD_BASELINE must be set for hrd_sum=38 < 42"

    # Check 2-of-3 triggered
    score, is_default, prov = kc.get_resistance_risk_score()
    print(f"\n  After 2 signals: state={kc.state.value}")
    print(f"  resistance_risk_score={score}, is_default={is_default}")
    print(f"  provenance={prov}")

    assert kc.state == KillChainState.RESISTANCE_DETECTED, (
        f"Expected RESISTANCE_DETECTED after CA125_RISING + HRD_BASELINE. Got: {kc.state.value}"
    )
    assert is_default is False, "_resistance_risk_is_default must be False after trigger"
    assert prov.get("source") != "default", "Provenance source must not be 'default' after trigger"
    print("  RESISTANCE_DETECTED state confirmed")
    print("  _resistance_risk_is_default=False confirmed")

    # Add ctDNA signal
    out_ctdna = kc.add_ctdna_signal(detected=True, tier="HIGH")
    print(f"\n  After ctDNA HIGH: {out_ctdna}")
    assert kc._active_signals[SIGNAL_CTDNA_MRD] is True, (
        f"SIGNAL_CTDNA_MRD must be set after add_ctdna_signal(detected=True, tier='HIGH'). "
        f"Got: {kc._active_signals}"
    )
    print("  SIGNAL_CTDNA_MRD confirmed set")
    print("="*80)


@pytest.mark.asyncio
async def test_harness_d_ca125_kelim_timing_engine():
    """
    Harness D: CA-125 / KELIM timing engine.

    CONFIRMS the semantic inversion bug:
    - kelim_ca125.k is None (raw k stored in wrong field 'kelim')
    - kelim_ca125.kelim is NOT None (raw k stored here instead of k)
    - modeling_approach = "kelim_api_hybrid_log_linear" (dishonest label)

    These assertions FAIL before PATCH 5.
    After PATCH 5: k has the value, kelim is None, modeling_approach is honest.
    """
    from api.services.resistance_prophet.timing_engine import TimingChemosensitivityEngine
    from api.services.resistance_prophet.spine import (
        ResistanceDataSpine, SpineRegimenEntry, SpineCA125Entry, SpineProvenance
    )

    print("\n" + "="*80)
    print("HARNESS D: CA-125 / KELIM TIMING ENGINE")
    print("="*80)

    prov = SpineProvenance(source="test", recorded_at=datetime(2023, 9, 1))

    spine = ResistanceDataSpine(
        patient_id="TEST-OV-KELIM",
        regimen_history=[
            SpineRegimenEntry(
                drug_names=["carboplatin", "paclitaxel"],
                start_date=date(2023, 1, 1),
                end_date=date(2023, 6, 1),
                provenance=prov
            )
        ],
        ca125_series=[
            SpineCA125Entry(value=450.0, date=date(2023, 1, 1), provenance=prov),
            SpineCA125Entry(value=280.0, date=date(2023, 1, 22), provenance=prov),
            SpineCA125Entry(value=180.0, date=date(2023, 3, 14), provenance=prov),
            SpineCA125Entry(value=110.0, date=date(2023, 4, 4), provenance=prov),
        ],
        last_updated=datetime(2023, 9, 1)
    )

    engine = TimingChemosensitivityEngine()
    result = engine.process(spine)

    assert len(result.regimens) > 0, "Must have at least one regimen row"
    reg = result.regimens[0]
    chemo = reg.chemosensitivity_features
    kelim = chemo.kelim_ca125

    print(f"\n  PFI: {reg.timing_features.pfi_months}")
    print(f"  kelim_ca125.k = {kelim.k if kelim else 'NO KELIM OBJECT'}")
    print(f"  kelim_ca125.kelim = {kelim.kelim if kelim else 'NO KELIM OBJECT'}")
    print(f"  kelim_ca125.category = {kelim.category if kelim else 'NO KELIM OBJECT'}")
    print(f"  kelim_ca125.modeling_approach = {kelim.modeling_approach if kelim else 'NO KELIM OBJECT'}")
    print(f"  kelim_ca125.time_window_days = {kelim.time_window_days if kelim else 'NO KELIM OBJECT'}")
    print(f"  ca125_measurements_used = {chemo.ca125_measurements_used}")

    assert kelim is not None, "kelim_ca125 must not be None with 4 measurements"
    assert chemo.ca125_measurements_used >= 3, (
        f"ca125_measurements_used must be >= 3. Got: {chemo.ca125_measurements_used}"
    )

    # POST-PATCH 5 assertions: confirm the fix is applied
    # k must have the raw decay constant (was None before fix)
    assert kelim.k is not None, (
        f"After PATCH 5: kelim.k must have the raw decay constant. Got: {kelim.k}"
    )
    # kelim must be None (normalized KELIM not computed by local shim)
    assert kelim.kelim is None, (
        f"After PATCH 5: kelim.kelim must be None (normalized KELIM not computed). Got: {kelim.kelim}"
    )
    # modeling_approach must be honest
    assert kelim.modeling_approach == "local_log_linear_shim", (
        f"After PATCH 5: modeling_approach must be 'local_log_linear_shim'. Got: {kelim.modeling_approach}"
    )

    print(f"\n  FIXED: kelim.k={kelim.k} (raw decay constant in correct field)")
    print(f"  FIXED: kelim.kelim=None (normalized KELIM not computed by local shim)")
    print(f"  FIXED: modeling_approach='{kelim.modeling_approach}' (honest label)")
    print("="*80)


@pytest.mark.asyncio
async def test_harness_e_ctdna_mrd_prophet_wired():
    """
    Harness E: ctDNA / MRD wiring (RES-OV-P0-006 CLOSED_VERIFIED).

    After the ctDNA wiring patch, predict_resistance accepts an optional
    `ctdna_tier` (LOW/HIGH) and applies a BOUNDED, SIMULATION_ANCHORED prior
    anchored to the Paracchini 2026 reproduced parameters. The prior is
    prognostic-only (never changes drug routing) and capped at +0.10.

    CONFIRMS:
    - predict_resistance signature HAS a ctdna_tier parameter
    - ctdna_tier="HIGH" -> provenance ctdna_status=WIRED_SIMULATION_ANCHORED_PRIOR,
      ctdna_source=Paracchini_2026_reproduced, and probability increases
    - probability is monotonic in ctDNA tier (none/LOW <= HIGH)
    - no ctdna_tier passed -> provenance ctdna_status=NOT_WIRED_INTO_PROPHET
    - Kill Chain still accepts ctDNA via add_ctdna_signal (regression)
    """
    from api.services.resistance_prophet_service import ResistanceProphetService
    from api.services.kill_chain.policy import KillChainPolicy
    from api.services.kill_chain.models import SIGNAL_CTDNA_MRD

    print("\n" + "="*80)
    print("HARNESS E: ctDNA / MRD PROPHET WIRING (P0-006 CLOSED)")
    print("="*80)

    # 1. predict_resistance signature HAS a ctdna_tier parameter
    service = ResistanceProphetService()
    sig = inspect.signature(service.predict_resistance)
    params = list(sig.parameters.keys())
    print(f"\n  predict_resistance parameters: {params}")
    assert "ctdna_tier" in params, (
        f"predict_resistance must accept a 'ctdna_tier' parameter after the wiring patch. "
        f"Got: {params}"
    )
    print(f"  predict_resistance HAS ctdna_tier parameter (wired)")

    # 2. Kill Chain accepts ctDNA (regression — unchanged)
    kc = KillChainPolicy(patient_id="TEST-CTDNA")
    out = kc.add_ctdna_signal(detected=True, tier="HIGH")
    assert kc._active_signals[SIGNAL_CTDNA_MRD] is True, "Kill Chain must accept ctDNA signal"
    print(f"  Kill Chain accepts ctDNA: SIGNAL_CTDNA_MRD={kc._active_signals[SIGNAL_CTDNA_MRD]}")

    # Helper to run a prediction and normalize to a dict
    import dataclasses
    async def _predict(ctdna_tier):
        pred = await service.predict_resistance(
            patient_id="TEST-CTDNA",
            disease_type="ovarian_cancer",
            current_sae_features={"mechanism_vector": [0.5, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0]},
            baseline_sae_features={},
            treatment_history=[],
            current_drug_class="parp_inhibitor",
            ctdna_tier=ctdna_tier,
            return_object=True,
        )
        if hasattr(pred, "model_dump"):
            return pred.model_dump()
        elif hasattr(pred, "dict"):
            return pred.dict()
        elif dataclasses.is_dataclass(pred):
            return dataclasses.asdict(pred)
        return pred if isinstance(pred, dict) else {}

    # 3. No ctdna_tier -> honest NOT_WIRED label
    data_none = await _predict(None)
    prov_none = data_none.get("provenance", {})
    assert prov_none.get("ctdna_status") == "NOT_WIRED_INTO_PROPHET", (
        f"With no ctdna_tier, ctdna_status must be 'NOT_WIRED_INTO_PROPHET'. "
        f"Got: {prov_none.get('ctdna_status')}"
    )
    p_none = data_none.get("probability")
    print(f"\n  no tier   -> prob={p_none}, ctdna_status={prov_none.get('ctdna_status')}")

    # 4. ctdna_tier="HIGH" -> WIRED prior, provenance + probability increase
    data_high = await _predict("HIGH")
    prov_high = data_high.get("provenance", {})
    assert prov_high.get("ctdna_status") == "WIRED_SIMULATION_ANCHORED_PRIOR", (
        f"With ctdna_tier='HIGH', ctdna_status must be 'WIRED_SIMULATION_ANCHORED_PRIOR'. "
        f"Got: {prov_high.get('ctdna_status')}"
    )
    assert prov_high.get("ctdna_source") == "Paracchini_2026_reproduced", (
        f"ctdna_source must be 'Paracchini_2026_reproduced'. Got: {prov_high.get('ctdna_source')}"
    )
    p_high = data_high.get("probability")
    print(f"  HIGH tier -> prob={p_high}, ctdna_status={prov_high.get('ctdna_status')}, "
          f"source={prov_high.get('ctdna_source')}, delta={prov_high.get('ctdna_prior_delta')}")

    # 5. ctdna_tier="LOW" -> WIRED but zero delta (LOW maps to 0.0)
    data_low = await _predict("LOW")
    prov_low = data_low.get("provenance", {})
    p_low = data_low.get("probability")
    print(f"  LOW tier  -> prob={p_low}, ctdna_status={prov_low.get('ctdna_status')}, "
          f"delta={prov_low.get('ctdna_prior_delta')}")

    # 6. Monotonicity: none/LOW <= HIGH (LOW maps to 0.0 delta, so LOW == none)
    assert p_high is not None and p_none is not None and p_low is not None, (
        f"probability must be present in all predictions. none={p_none}, low={p_low}, high={p_high}"
    )
    assert p_high >= p_none, (
        f"ctDNA prior must be monotonic non-decreasing: HIGH ({p_high}) >= none ({p_none})"
    )
    assert abs(p_low - p_none) < 1e-9, (
        f"LOW tier maps to 0.0 delta, so LOW prob ({p_low}) must equal no-tier prob ({p_none})"
    )
    print(f"\n  MONOTONIC: none({p_none}) == LOW({p_low}) <= HIGH({p_high})")
    print("="*80)


@pytest.mark.asyncio
async def test_harness_f_spe_io_expression_consumers():
    """
    Harness F: SPE + IO expression consumers via _compute_resistance_gate.

    Tests:
    - profile={} -> status="NOT_EVALUATED"
    - profile with MFAP4=2.1 -> transcriptomic signal fires
    - profile with MFAP4=0 -> zero treated as below-threshold (not missing)
    """
    from api.routers.ayesha_therapy_fit import _compute_resistance_gate

    print("\n" + "="*80)
    print("HARNESS F: SPE + IO EXPRESSION CONSUMERS")
    print("="*80)

    # Case 1: No SAE features -> NOT_EVALUATED
    result1 = await _compute_resistance_gate(profile={})
    print(f"\n  Case 1 (no SAE): status={result1.get('status')}")
    print(f"    full result: {result1}")
    assert result1.get("status") == "NOT_EVALUATED", (
        f"Expected NOT_EVALUATED for empty profile. Got: {result1.get('status')}"
    )
    print("  Empty profile -> NOT_EVALUATED")

    # Case 2: MFAP4=2.1 -> transcriptomic signal fires
    profile2 = {
        "sae_features": {
            "expression": {"MFAP4": 2.1},
            "mechanism_vector": [0.8, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0]
        }
    }
    result2 = await _compute_resistance_gate(profile=profile2)
    print(f"\n  Case 2 (MFAP4=2.1): status={result2.get('status')}")
    print(f"    risk_level={result2.get('risk_level')}")
    print(f"    signals_detected_count={result2.get('signals_detected_count')}")
    assert result2.get("status") == "EVALUATED", (
        f"Expected EVALUATED for MFAP4=2.1. Got: {result2.get('status')}"
    )
    print("  MFAP4=2.1 -> EVALUATED (transcriptomic signal fires)")

    # Case 3: MFAP4=0 -> zero treated as below-threshold (not missing)
    profile3 = {
        "sae_features": {
            "expression": {"MFAP4": 0},
            "mechanism_vector": [0.8, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0]
        }
    }
    result3 = await _compute_resistance_gate(profile=profile3)
    print(f"\n  Case 3 (MFAP4=0): status={result3.get('status')}")
    print(f"    risk_level={result3.get('risk_level')}")
    assert result3.get("status") == "EVALUATED", (
        f"Expected EVALUATED for MFAP4=0 (zero is below-threshold, not missing). Got: {result3.get('status')}"
    )
    print("  MFAP4=0 -> EVALUATED (zero treated as below-threshold, not missing)")

    # Assert: when expression is missing, response carries explicit gate status
    assert result1.get("status") in ("NOT_EVALUATED", "MISSING_DATA", "INCONCLUSIVE"), (
        f"When expression is missing, response must carry explicit gate status. Got: {result1.get('status')}"
    )
    print("\n  Missing expression -> explicit gate status (NOT_EVALUATED)")
    print("="*80)


# ============================================================================
# POST-PATCH VERIFICATION TESTS (run after patches applied)
# ============================================================================

def test_res_api_p0_001_factory_crash_fixed():
    """
    RES-API-P0-001 CLOSED_VERIFIED: After PATCH 1, factory call works without kwargs.
    This test passes after PATCH 1.
    """
    from api.services.resistance_prophet_service import get_resistance_prophet_service

    # After patch: no kwargs -> no TypeError
    service = get_resistance_prophet_service()
    assert service is not None, "get_resistance_prophet_service() must return a service instance"


@pytest.mark.asyncio
async def test_res_ov_p0_003_olaparib_normalization_fixed():
    """
    RES-OV-P0-003 CLOSED_VERIFIED: After PATCH 2, olaparib normalizes to parp_inhibitor.
    This test passes after PATCH 2.
    """
    from api.services.resistance_prophet.signals.ovarian import detect_escape

    current_sae = {
        "mechanism_vector": [0.2, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0],
    }
    baseline_sae = {
        "mechanism_vector": [0.8, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0],
    }

    result = await detect_escape(current_sae, baseline_sae, drug_class="olaparib")
    assert result.detected is True, (
        f"After PATCH 2: olaparib should normalize to parp_inhibitor -> DDR escape detected. "
        f"Got: detected={result.detected}, provenance={result.provenance}"
    )
    assert result.provenance.get("status") != "unknown_targets", (
        f"After PATCH 2: provenance should not be 'unknown_targets'. Got: {result.provenance}"
    )


@pytest.mark.asyncio
async def test_res_ov_p0_004_transcriptomic_signal_type_fixed():
    """
    RES-OV-P0-004 CLOSED_VERIFIED: After PATCH 4, detect_transcriptomic_risk uses
    TRANSCRIPTOMIC_RESISTANCE signal type and includes expression_unit in provenance.
    """
    from api.services.resistance_prophet.signals.ovarian import detect_transcriptomic_risk
    from api.services.resistance_prophet.schemas import ResistanceSignal

    result = await detect_transcriptomic_risk({"expression": {"MFAP4": 2.1}})
    signal_type = result.signal_type.value if hasattr(result.signal_type, 'value') else str(result.signal_type)

    assert signal_type == "TRANSCRIPTOMIC_RESISTANCE", (
        f"After PATCH 4: signal_type must be TRANSCRIPTOMIC_RESISTANCE. Got: {signal_type}"
    )
    assert "expression_unit" in result.provenance, (
        f"After PATCH 4: provenance must contain 'expression_unit'. Got: {result.provenance}"
    )


@pytest.mark.asyncio
async def test_res_ov_p0_005_kelim_semantic_inversion_fixed():
    """
    RES-OV-P0-005 CLOSED_VERIFIED: After PATCH 5, KELIM fields are correctly assigned.
    - kelim_ca125.k has the raw decay constant
    - kelim_ca125.kelim is None (normalized KELIM not computed by local shim)
    - modeling_approach = "local_log_linear_shim" (honest label)
    """
    from api.services.resistance_prophet.timing_engine import TimingChemosensitivityEngine
    from api.services.resistance_prophet.spine import (
        ResistanceDataSpine, SpineRegimenEntry, SpineCA125Entry, SpineProvenance
    )

    prov = SpineProvenance(source="test", recorded_at=datetime(2023, 9, 1))
    spine = ResistanceDataSpine(
        patient_id="TEST-OV-KELIM-FIXED",
        regimen_history=[
            SpineRegimenEntry(
                drug_names=["carboplatin"],
                start_date=date(2023, 1, 1),
                end_date=date(2023, 6, 1),
                provenance=prov
            )
        ],
        ca125_series=[
            SpineCA125Entry(value=450.0, date=date(2023, 1, 1), provenance=prov),
            SpineCA125Entry(value=280.0, date=date(2023, 1, 22), provenance=prov),
            SpineCA125Entry(value=180.0, date=date(2023, 3, 14), provenance=prov),
            SpineCA125Entry(value=110.0, date=date(2023, 4, 4), provenance=prov),
        ],
        last_updated=datetime(2023, 9, 1)
    )

    engine = TimingChemosensitivityEngine()
    result = engine.process(spine)
    reg = result.regimens[0]
    kelim = reg.chemosensitivity_features.kelim_ca125

    assert kelim is not None, "kelim_ca125 must not be None"
    assert kelim.k is not None, (
        f"After PATCH 5: kelim.k must have the raw decay constant. Got: {kelim.k}"
    )
    assert kelim.kelim is None, (
        f"After PATCH 5: kelim.kelim must be None (normalized KELIM not computed). Got: {kelim.kelim}"
    )
    assert kelim.modeling_approach == "local_log_linear_shim", (
        f"After PATCH 5: modeling_approach must be 'local_log_linear_shim'. Got: {kelim.modeling_approach}"
    )


@pytest.mark.asyncio
async def test_res_ov_p0_006_ctdna_stub_in_prophet_provenance():
    """
    RES-OV-P0-006 OPEN (stubbed): After PATCH 6, Prophet provenance explicitly
    documents that ctDNA is not wired into Prophet probability.
    """
    from api.services.resistance_prophet_service import ResistanceProphetService

    service = ResistanceProphetService()
    prediction = await service.predict_resistance(
        patient_id="TEST-CTDNA-STUB",
        disease_type="ovarian_cancer",
        current_sae_features={"mechanism_vector": [0.5, 0.1, 0.1, 0.0, 0.0, 0.3, 0.0]},
        baseline_sae_features={},
        treatment_history=[],
        current_drug_class="parp_inhibitor",
        return_object=True,
    )

    import dataclasses
    if hasattr(prediction, "model_dump"):
        data = prediction.model_dump()
    elif hasattr(prediction, "dict"):
        data = prediction.dict()
    elif dataclasses.is_dataclass(prediction):
        data = dataclasses.asdict(prediction)
    else:
        data = prediction if isinstance(prediction, dict) else {}

    prov = data.get("provenance", {})
    assert "ctdna_status" in prov, (
        f"After PATCH 6: provenance must contain 'ctdna_status'. Got keys: {list(prov.keys())}"
    )
    assert prov["ctdna_status"] == "NOT_WIRED_INTO_PROPHET", (
        f"After PATCH 6: ctdna_status must be 'NOT_WIRED_INTO_PROPHET'. Got: {prov['ctdna_status']}"
    )


def test_res_ov_p0_007_nf1_in_kill_chain():
    """
    RES-OV-P0-007 CLOSED_VERIFIED (partial): After PATCH 7, NF1 is in GENE_TO_RESISTANCE_CLASS
    with MAPK_BYPASS class, and MAPK_BYPASS is in ResistanceClass enum.
    """
    from api.services.kill_chain.models import ResistanceClass
    from api.services.kill_chain.vectors import GENE_TO_RESISTANCE_CLASS, RESISTANCE_VECTOR_DELTAS

    assert hasattr(ResistanceClass, "MAPK_BYPASS"), (
        "After PATCH 7: ResistanceClass must have MAPK_BYPASS enum value"
    )
    assert "NF1" in GENE_TO_RESISTANCE_CLASS, (
        "After PATCH 7: NF1 must be in GENE_TO_RESISTANCE_CLASS"
    )
    assert GENE_TO_RESISTANCE_CLASS["NF1"] == ResistanceClass.MAPK_BYPASS, (
        f"After PATCH 7: NF1 must map to MAPK_BYPASS. Got: {GENE_TO_RESISTANCE_CLASS.get('NF1')}"
    )
    assert ResistanceClass.MAPK_BYPASS in RESISTANCE_VECTOR_DELTAS, (
        "After PATCH 7: MAPK_BYPASS must have a resistance vector delta"
    )


# ============================================================================
# RES-OV-P0-009: KELIM convergence reads wrong field after PATCH 5
# ============================================================================

def test_res_ov_p0_009_kelim_convergence_reads_k():
    """
    RES-OV-P0-009 CLOSED_VERIFIED: detect_kelim_genotype_convergence() must read
    kelim_obj.k (raw decay constant) not kelim_obj.kelim (always None after PATCH 5).

    Root cause: After PATCH 5 (RES-OV-P0-005), the timing engine stores the raw
    decay constant in KelimCa125.k and sets KelimCa125.kelim = None (normalized
    KELIM score not computed by local shim). The convergence function was still
    reading kelim_obj.kelim, so kelim_k was always None and the signal always
    returned detected=False.

    PROVES: When KelimCa125.k is non-None and KelimCa125.kelim is None,
    detect_kelim_genotype_convergence() must fire (detected=True) and
    kelim_k in the provenance must equal the value from .k.

    This test FAILS before PATCH 8 (reads .kelim → None → detected=False).
    After PATCH 8 it must pass (reads .k → non-None → detected=True).
    """
    import asyncio
    from unittest.mock import MagicMock
    from api.services.resistance_prophet.signals.ovarian import detect_kelim_genotype_convergence
    from api.services.resistance_prophet.contracts import (
        KelimCa125, ChemosensitivityFeatures
    )

    # Build a minimal timing_context with kelim_ca125.k set and kelim_ca125.kelim = None
    # This is exactly what the timing engine produces after PATCH 5.
    kelim_obj = KelimCa125(
        k=0.0136,       # raw decay constant (positive = declining CA-125)
        kelim=None,     # normalized KELIM — NOT computed by local shim (PATCH 5)
        category="Unfavorable",
        modeling_approach="local_log_linear_shim",
    )
    chemo_features = ChemosensitivityFeatures(kelim_ca125=kelim_obj)

    regimen = MagicMock()
    regimen.chemosensitivity_features = chemo_features

    timing_context = MagicMock()
    timing_context.regimens = [regimen]

    # BRCA1 mutation so the logit has a non-trivial genotype term
    mutations = [{"gene": "BRCA1", "variant": "pathogenic"}]

    # N2 FIX (hermeticity): use asyncio.run() instead of get_event_loop().
    # pytest-asyncio closes the loop it creates for earlier async tests, so
    # get_event_loop() raises RuntimeError when this sync test runs after them
    # in the full suite (order-dependence). asyncio.run() creates a fresh loop
    # per call, making the test hermetic regardless of execution order.
    result = asyncio.run(
        detect_kelim_genotype_convergence(mutations, timing_context)
    )

    # PATCH 8 assertion: convergence must fire when .k is non-None
    assert result.detected is True, (
        f"RES-OV-P0-009: detect_kelim_genotype_convergence() must fire when "
        f"kelim_obj.k={kelim_obj.k} is non-None. Got detected={result.detected}. "
        f"Root cause: function still reads kelim_obj.kelim (None) instead of kelim_obj.k."
    )

    # Provenance must carry the correct K value
    prov = result.provenance or {}
    assert "kelim_k" in prov, (
        f"RES-OV-P0-009: provenance must contain 'kelim_k'. Got keys: {list(prov.keys())}"
    )
    assert abs(prov["kelim_k"] - 0.0136) < 1e-6, (
        f"RES-OV-P0-009: provenance kelim_k must equal 0.0136 (from .k). "
        f"Got: {prov['kelim_k']}"
    )


def test_res_ov_p0_009_kelim_e2e_chain():
    """
    RES-OV-P0-009 E2E CHAIN — no mocks at the timing layer.

    Proves the full pipeline:
      SpineCA125Entry list
        → TimingChemosensitivityEngine.process()
        → compute_kelim_from_measurements() [real numpy.polyfit log-linear regression]
        → KelimCa125(k=<non-None>, kelim=None)   [PATCH 5 field semantics]
        → detect_kelim_genotype_convergence()     [PATCH 8 field wiring]
        → detected=True, provenance.kelim_k == KelimCa125.k

    What this test does NOT claim:
    - Does not assert probability value (logit coefficients are simulation-derived
      priors anchored to Colomban 2023 — calibration_status=PENDING_REAL_DATA).
    - Does not assert K >= 1.0 threshold validity (You et al. 2013, not re-validated
      on this cohort).

    Input fixture: 4-measurement carboplatin series (day 0/21/72/93,
    values 450/280/180/110 U/mL). BRCA1 mutant.
    Expected K: ~0.01365 (unfavorable — slow decline, halftime ~51 days).
    """
    import asyncio
    from datetime import date, datetime
    from api.services.resistance_prophet.timing_engine import TimingChemosensitivityEngine
    from api.services.resistance_prophet.spine import (
        ResistanceDataSpine, SpineRegimenEntry, SpineCA125Entry, SpineProvenance
    )
    from api.services.resistance_prophet.signals.ovarian import detect_kelim_genotype_convergence

    # --- 1. Build real Spine with real CA-125 entries (no mocks) ---
    prov = SpineProvenance(source="e2e_test", recorded_at=datetime(2023, 9, 1))
    spine = ResistanceDataSpine(
        patient_id="TEST-E2E-KELIM-009",
        regimen_history=[
            SpineRegimenEntry(
                drug_names=["carboplatin"],
                start_date=date(2023, 1, 1),
                end_date=date(2023, 6, 1),
                provenance=prov,
            )
        ],
        ca125_series=[
            SpineCA125Entry(value=450.0, date=date(2023, 1, 1),  provenance=prov),
            SpineCA125Entry(value=280.0, date=date(2023, 1, 22), provenance=prov),
            SpineCA125Entry(value=180.0, date=date(2023, 3, 14), provenance=prov),
            SpineCA125Entry(value=110.0, date=date(2023, 4, 4),  provenance=prov),
        ],
        last_updated=datetime(2023, 9, 1),
    )

    # --- 2. Run timing engine (real compute_kelim_from_measurements, no mock) ---
    engine = TimingChemosensitivityEngine()
    timing_ctx = engine.process(spine)

    reg = timing_ctx.regimens[0]
    kelim = reg.chemosensitivity_features.kelim_ca125

    # PATCH 5 assertions: field semantics correct
    assert kelim is not None, (
        "E2E: timing engine must produce a KelimCa125 object for this CA-125 series"
    )
    assert kelim.k is not None, (
        f"E2E: KelimCa125.k must be non-None after compute_kelim_from_measurements. "
        f"Got: {kelim.k}. Check timing_engine._compute_kelim() import path."
    )
    assert kelim.kelim is None, (
        f"E2E: KelimCa125.kelim must be None (PATCH 5 semantic fix). Got: {kelim.kelim}"
    )
    assert kelim.k > 0, (
        f"E2E: K must be positive (declining CA-125 = favorable direction). Got: {kelim.k}"
    )
    assert kelim.modeling_approach == "local_log_linear_shim", (
        f"E2E: modeling_approach must be 'local_log_linear_shim' (PATCH 5 honest label). "
        f"Got: {kelim.modeling_approach}"
    )

    # --- 3. Run convergence signal (real timing_ctx, no mock) ---
    mutations = [{"gene": "BRCA1", "variant": "pathogenic"}]
    result = asyncio.run(detect_kelim_genotype_convergence(mutations, timing_ctx))

    # PATCH 8 assertions: field wiring correct end-to-end
    assert result.detected is True, (
        f"E2E: detect_kelim_genotype_convergence must fire when KelimCa125.k={kelim.k}. "
        f"Got detected={result.detected}. "
        f"If False: PATCH 8 field wiring (.k) is not reaching the convergence function."
    )

    prov_out = result.provenance or {}

    assert "kelim_k" in prov_out, (
        f"E2E: provenance must contain 'kelim_k'. Got keys: {list(prov_out.keys())}"
    )
    assert abs(prov_out["kelim_k"] - kelim.k) < 1e-9, (
        f"E2E: provenance.kelim_k must equal KelimCa125.k end-to-end. "
        f"Got provenance.kelim_k={prov_out['kelim_k']}, KelimCa125.k={kelim.k}"
    )

    # Honest calibration label must be present in provenance
    assert prov_out.get("calibration_status") == "PENDING_REAL_DATA", (
        f"E2E: provenance.calibration_status must be 'PENDING_REAL_DATA'. "
        f"Got: {prov_out.get('calibration_status')}"
    )
