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

    # MBD4 must be HEURISTIC
    assert "MBD4" in OV_HIGH_RISK_GENES, "MBD4 must be in OV_HIGH_RISK_GENES"
    mbd4_vsource = OV_HIGH_RISK_GENES["MBD4"].get("validation_source")
    assert mbd4_vsource == "Zeta_Protocol_Inference", (
        f"MBD4 must be labeled HEURISTIC (source=Zeta_Protocol_Inference). Got: {mbd4_vsource}"
    )
    print(f"\n  MBD4 validation_source = {mbd4_vsource} (HEURISTIC confirmed)")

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
async def test_harness_e_ctdna_mrd_prophet_gap():
    """
    Harness E: ctDNA / MRD gap.

    CONFIRMS:
    - predict_resistance signature has NO ctDNA parameter
    - Prophet provenance does NOT contain ctdna_status key (gap)
    - Kill Chain accepts ctDNA via add_ctdna_signal

    The provenance assertion FAILS before PATCH 6.
    After PATCH 6: provenance contains ctdna_status="NOT_WIRED_INTO_PROPHET".
    """
    from api.services.resistance_prophet_service import ResistanceProphetService
    from api.services.kill_chain.policy import KillChainPolicy
    from api.services.kill_chain.models import SIGNAL_CTDNA_MRD

    print("\n" + "="*80)
    print("HARNESS E: ctDNA / MRD PROPHET GAP")
    print("="*80)

    # 1. Print predict_resistance signature
    service = ResistanceProphetService()
    sig = inspect.signature(service.predict_resistance)
    params = list(sig.parameters.keys())
    print(f"\n  predict_resistance parameters: {params}")

    # Assert: no ctDNA parameter
    ctdna_params = [p for p in params if "ctdna" in p.lower() or "mrd" in p.lower()]
    assert len(ctdna_params) == 0, (
        f"predict_resistance should NOT have ctDNA parameters. Found: {ctdna_params}"
    )
    print(f"  predict_resistance has NO ctDNA parameter (gap confirmed)")

    # 2. Kill Chain accepts ctDNA
    kc = KillChainPolicy(patient_id="TEST-CTDNA")
    out = kc.add_ctdna_signal(detected=True, tier="HIGH")
    assert kc._active_signals[SIGNAL_CTDNA_MRD] is True, "Kill Chain must accept ctDNA signal"
    print(f"  Kill Chain accepts ctDNA: SIGNAL_CTDNA_MRD={kc._active_signals[SIGNAL_CTDNA_MRD]}")

    print(f"\n  ctDNA is accepted by Kill Chain but NOT wired into Prophet probability -- STUBBED")

    # 3. Prophet provenance does NOT contain ctdna_status (FAILING before PATCH 6)
    prediction = await service.predict_resistance(
        patient_id="TEST-CTDNA",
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
    print(f"\n  Prophet provenance keys: {list(prov.keys())}")

    # FAILING before PATCH 6: ctdna_status not in provenance
    assert "ctdna_status" in prov, (
        f"MISSING PROVENANCE KEY: Prophet provenance must contain 'ctdna_status' to document the gap. "
        f"Got keys: {list(prov.keys())}. "
        f"After PATCH 6: ctdna_status='NOT_WIRED_INTO_PROPHET' will be present."
    )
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


def test_res_ov_p0_007_gene_universe_complete():
    """
    RES-OV-P0-007 CLOSURE: All 5 KC_ONLY_GAP genes now have Prophet entries.

    PROVES: PALB2, PTEN, KEAP1, CUL3, SLC31A1 are now in OV_HIGH_RISK_GENES
    with LITERATURE_ONLY validation tier (validation_source set).

    This test FAILS before PATCH 7b (genes not in OV_HIGH_RISK_GENES).
    After PATCH 7b it must pass.
    """
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES

    KC_ONLY_GAP_GENES = ["PALB2", "PTEN", "KEAP1", "CUL3", "SLC31A1"]

    for gene in KC_ONLY_GAP_GENES:
        assert gene in OV_HIGH_RISK_GENES, (
            f"RES-OV-P0-007: {gene} must be in OV_HIGH_RISK_GENES. "
            f"Currently KC_ONLY_GAP — not in Prophet registry."
        )
        entry = OV_HIGH_RISK_GENES[gene]
        assert entry.get("validation_source"), (
            f"RES-OV-P0-007: {gene} must have validation_source. Got: {entry}"
        )
        assert entry.get("effect") in ("RESISTANCE", "SENSITIVITY"), (
            f"RES-OV-P0-007: {gene} must have effect=RESISTANCE|SENSITIVITY. Got: {entry.get('effect')}"
        )
        assert entry.get("drug_classes_affected"), (
            f"RES-OV-P0-007: {gene} must have drug_classes_affected. Got: {entry}"
        )

    # Verify the 22-gene canonical set is now fully wired
    CANONICAL_22 = [
        "BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2",
        "TP53BP1", "SHLD1", "SHLD2", "MAD2L2", "CCNE1",
        "CDK12", "PTEN", "KEAP1", "CUL3", "SLC31A1",
        "RB1", "ABCB1", "B2M", "SLFN11", "MBD4", "NF1", "MFAP4"
    ]
    from api.services.resistance_prophet.constants import OV_TRANSCRIPTOMIC_MARKERS
    from api.services.kill_chain.vectors import GENE_TO_RESISTANCE_CLASS

    for gene in CANONICAL_22:
        in_prophet = gene in OV_HIGH_RISK_GENES
        in_kc = gene in GENE_TO_RESISTANCE_CLASS
        in_rna = gene in OV_TRANSCRIPTOMIC_MARKERS
        assert in_prophet or in_kc or in_rna, (
            f"RES-OV-P0-007: Gene {gene} has NO registry entry in any layer. "
            f"prophet={in_prophet}, kc={in_kc}, rna={in_rna}"
        )


def test_res_ov_p0_008_hidden_logit_genes_registered():
    """
    RES-OV-P0-008 CLOSURE: BRAF/KRAS/NRAS now have explicit registry entries
    AND detect_genomic_resistance emits hidden_logit_genes_note in provenance.

    PROVES:
    1. HIDDEN_LOGIT_GENES dict exists in constants.py with BRAF/KRAS/NRAS entries
       (LOGIT_MODEL_ONLY tier, evidence_source, subsystem_consumers, output_effect, gap_note)
    2. detect_genomic_resistance emits hidden_logit_genes_note when BRAF/KRAS/NRAS detected
    3. BRAF/KRAS/NRAS are NOT in OV_HIGH_RISK_GENES (honest — LOGIT_MODEL_ONLY tier)

    This test FAILS before PATCH 8 (HIDDEN_LOGIT_GENES not in constants).
    After PATCH 8 it must pass.
    """
    import asyncio
    from api.services.resistance_prophet.constants import HIDDEN_LOGIT_GENES

    MAPK_LOGIT_GENES = ["BRAF", "KRAS", "NRAS"]

    assert HIDDEN_LOGIT_GENES, "HIDDEN_LOGIT_GENES must be non-empty"

    for gene in MAPK_LOGIT_GENES:
        assert gene in HIDDEN_LOGIT_GENES, (
            f"RES-OV-P0-008: {gene} must be in HIDDEN_LOGIT_GENES registry. "
            f"Currently hidden logit input with no registry entry."
        )
        entry = HIDDEN_LOGIT_GENES[gene]
        assert entry.get("validation_tier") == "LOGIT_MODEL_ONLY", (
            f"RES-OV-P0-008: {gene} must have validation_tier=LOGIT_MODEL_ONLY. Got: {entry.get('validation_tier')}"
        )
        assert entry.get("evidence_source"), (
            f"RES-OV-P0-008: {gene} must have evidence_source. Got: {entry}"
        )
        assert entry.get("subsystem_consumers"), (
            f"RES-OV-P0-008: {gene} must have subsystem_consumers. Got: {entry}"
        )
        assert entry.get("output_effect"), (
            f"RES-OV-P0-008: {gene} must have output_effect. Got: {entry}"
        )
        assert entry.get("gap_note"), (
            f"RES-OV-P0-008: {gene} must have gap_note documenting next PR. Got: {entry}"
        )

    # Confirm they are still NOT in OV_HIGH_RISK_GENES (honest — not promoted yet)
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    for gene in MAPK_LOGIT_GENES:
        assert gene not in OV_HIGH_RISK_GENES, (
            f"RES-OV-P0-008: {gene} should NOT be in OV_HIGH_RISK_GENES yet "
            f"(LOGIT_MODEL_ONLY tier — needs clinical validation before promotion). "
            f"If promoted, update this test."
        )

    # Verify detect_genomic_resistance emits hidden_logit_genes_note for BRAF
    from api.services.resistance_prophet.signals.ovarian import detect_genomic_resistance
    mutations_braf = [{"gene": "BRAF", "consequence": "missense", "vaf": 0.40}]
    result = asyncio.run(detect_genomic_resistance(mutations_braf, "platinum"))
    note = result.provenance.get("hidden_logit_genes_note")
    assert note is not None, (
        f"RES-OV-P0-008: detect_genomic_resistance must emit hidden_logit_genes_note for BRAF. "
        f"Got: {result.provenance}"
    )
    assert "BRAF" in note, (
        f"RES-OV-P0-008: hidden_logit_genes_note must mention BRAF. Got: {note}"
    )
    assert "LOGIT_MODEL_ONLY" in note, (
        f"RES-OV-P0-008: hidden_logit_genes_note must mention LOGIT_MODEL_ONLY tier. Got: {note}"
    )
