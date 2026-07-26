"""
MBD4-LOF targeting wiring tests (v2) — RUO invariant, per-axis EARNED tiers,
PARP-is-never-an-MBD4-SL-target guardrail, falsification honesty, archetype
classification, therapy_class inference (CYTIDINE_ANALOG), policy overlay, and
registry consistency with the corrected MBD4 stub.

Anchor: github.com/fjkiani/Synthetic-Lethality :: 00-mbd4-manuscript/mbd4_parp_response
"""
from api.services.sl_therapy_bridge.mbd4_lof_targeting import (
    classify_archetype,
    axis_targets_for_archetype,
    load_evidence_pack,
    moa_for_therapy_class,
    MBD4_LOF_BER_DEFECTIVE,
    MAX_DRUG_EFFICACY_TIER,
    GOLD_STANDARD_TIER,
    TIER_LADDER,
    PARP_AXIS,
    PARP_SL_PARTNER,
    _tier_rank,
)
from api.services.sl_therapy_bridge.policy_engine import (
    _infer_therapy_class,
    SLPolicyEngine,
)

# Forbidden clinical-efficacy CLAIM phrasings (biology words describing the tumor
# state, e.g. "BER-defective", are intentionally allowed).
EFFICACY_CLAIM_PHRASES = {
    "will work", "response rate", "orr ", "predicted responder",
    "predicted to respond", "efficacy score", "is effective",
    "patient will respond", "guaranteed", "proven to shrink", "cures",
}


# ── Evidence pack contract ──────────────────────────────────────────────────
def test_evidence_pack_loads_and_is_ruo():
    pack = load_evidence_pack()
    assert pack["ruo"] is True
    assert pack["framework_version"]
    assert pack["archetype"]["name"] == MBD4_LOF_BER_DEFECTIVE
    assert len(pack["drug_axes"]) == 4
    assert pack["max_drug_efficacy_tier"] == MAX_DRUG_EFFICACY_TIER


def test_tier_ladder_is_ordered_weak_to_strong():
    assert TIER_LADDER[0] == "FALSIFIED"
    assert TIER_LADDER[-1] == "GOLD_STANDARD_SL_RUO"
    assert _tier_rank("PRECLINICAL_INVITRO_RUO") > _tier_rank("MECHANISTIC_CANDIDATE_RUO")
    assert _tier_rank("GOLD_STANDARD_SL_RUO") > _tier_rank("PRECLINICAL_INVITRO_RUO")


# ── Archetype classification (conservative True-LOF definition) ──────────────
def test_mbd4_lof_flag_classifies_as_ber_defective():
    a = classify_archetype({"mbd4_lof": True})
    assert a["archetype"] == MBD4_LOF_BER_DEFECTIVE
    assert "atr_replication_stress" in a["up_weight_axes"]
    assert "cytidine_analog_sl" in a["up_weight_axes"]
    assert "parp_biomarker_selection" in a["biomarker_only_axes"]
    assert a["ruo"] is True


def test_mbd4_truncating_mutation_classifies_as_ber_defective():
    a = classify_archetype({"somatic_mutations": [{"gene": "MBD4", "effect": "frameshift"}]})
    assert a["archetype"] == MBD4_LOF_BER_DEFECTIVE


def test_mbd4_missense_vus_is_not_lof():
    """A bare MBD4 missense of unknown significance must NOT trigger the LOF state."""
    a = classify_archetype({"somatic_mutations": [{"gene": "MBD4", "effect": "missense"}]})
    assert a["archetype"] == "NOT_MBD4_LOF"
    assert a["up_weight_axes"] == []


def test_non_mbd4_profile_is_not_lof():
    a = classify_archetype({"somatic_mutations": [{"gene": "TP53"}]})
    assert a["archetype"] == "NOT_MBD4_LOF"


# ── Per-axis EARNED tiers (the key design difference vs the armor pack) ──────
def test_each_axis_carries_its_earned_tier():
    targets = {t["axis"]: t for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE)}
    assert len(targets) == 4
    assert targets["atr_replication_stress"]["actionability_tier"] == "PRECLINICAL_INVITRO_RUO"
    assert targets["cytidine_analog_sl"]["actionability_tier"] == "GOLD_STANDARD_SL_RUO"
    assert targets["wee1_g2m_checkpoint"]["actionability_tier"] == "MECHANISTIC_CANDIDATE_RUO"
    assert targets["parp_biomarker_selection"]["actionability_tier"] == "BIOMARKER_SELECTION_RUO"


def test_no_drug_efficacy_axis_exceeds_cap_except_gold_standard():
    """Every SL drug axis is capped at MAX_DRUG_EFFICACY_TIER unless it earns the
    causal isogenic GOLD_STANDARD_SL_RUO."""
    for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE):
        if t["axis"] == PARP_AXIS:
            continue  # PARP is a biomarker axis, handled separately
        tier = t["actionability_tier"]
        assert (
            _tier_rank(tier) <= _tier_rank(MAX_DRUG_EFFICACY_TIER)
            or tier == GOLD_STANDARD_TIER
        ), f"{t['axis']} tier {tier} exceeds the drug-efficacy cap"


# ── PARP is NEVER an MBD4-specific SL target (the honest-negative guardrail) ──
def test_parp_is_biomarker_only_never_mbd4_sl():
    targets = {t["axis"]: t for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE)}
    parp = targets[PARP_AXIS]
    assert parp["is_mbd4_sl_target"] is False
    assert parp["sl_partner"] == PARP_SL_PARTNER == "PARP1_EXPRESSION_HIGH"
    assert parp["actionability_tier"] == "BIOMARKER_SELECTION_RUO"
    assert parp["label_scope"] == "BIOMARKER_SELECTION_ONLY"


def test_parp_axis_can_never_be_upgraded_past_biomarker():
    """Even if the pack were tampered to claim GOLD_STANDARD for PARP, the loader
    guardrail forces it back to BIOMARKER_SELECTION_RUO."""
    import api.services.sl_therapy_bridge.mbd4_lof_targeting as m
    assert m._guard_tier(PARP_AXIS, "GOLD_STANDARD_SL_RUO", "MBD4_LOF") == "BIOMARKER_SELECTION_RUO"
    assert m._guard_tier(PARP_AXIS, "PRECLINICAL_INVITRO_RUO", "MBD4_LOF") == "BIOMARKER_SELECTION_RUO"


def test_falsification_recorded_in_pack():
    pack = load_evidence_pack()
    items = {e["item"]: e for e in pack["evidence_items"]}
    parp_falsified = items["MBD4_LOF_PARP1_transcriptional_upregulation"]
    assert parp_falsified["tier"] == "FALSIFIED"
    assert parp_falsified["stat"]["p_value"] > 0.05  # not significant -> falsified
    crispr = items["MBD4_LOF_CRISPR_dependency_scan"]
    assert crispr["tier"] == "FALSIFIED"
    assert crispr["stat"]["n_passing_fdr025"] == 0


# ── No efficacy leak ────────────────────────────────────────────────────────
def test_no_clinical_efficacy_claim_language():
    for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE):
        blob = " ".join(str(t.get(k, "")) for k in ("moa", "rationale", "label_scope")).lower()
        for phrase in EFFICACY_CLAIM_PHRASES:
            assert phrase not in blob, f"'{phrase}' leaked into {t['therapy_class']}"
        assert t["efficacy_claim"] is False
        assert t["ruo"] is True


# ── W-fix: MoA populated including cytidine ──────────────────────────────────
def test_moa_populated_for_all_axis_classes():
    for tc in ("ATR_INHIBITOR", "WEE1_INHIBITOR", "CYTIDINE_ANALOG", "PARP_INHIBITOR"):
        assert moa_for_therapy_class(tc), f"MoA missing for {tc}"


# ── therapy_class inference: cytidine analogs newly covered ──────────────────
def test_infer_therapy_class_covers_cytidine_analogs():
    assert _infer_therapy_class("gemcitabine") == "CYTIDINE_ANALOG"
    assert _infer_therapy_class("cytarabine") == "CYTIDINE_ANALOG"


def test_infer_therapy_class_still_covers_atr_and_parp():
    assert _infer_therapy_class("ceralasertib") == "ATR_INHIBITOR"
    assert _infer_therapy_class("olaparib") == "PARP_INHIBITOR"


# ── Policy overlay ──────────────────────────────────────────────────────────
def test_parp_in_mbd4_lof_is_flagged_biomarker_only():
    eng = SLPolicyEngine()
    ov = eng.evaluate(drug_name="olaparib", profile={"mbd4_lof": True})
    assert ov.therapy_class == "PARP_INHIBITOR"
    assert ov.policy_decision == "WARN"
    assert "MBD4_LOF_PARP_NOT_SL_BIOMARKER_ONLY" in ov.policy_flags


def test_atr_in_mbd4_lof_is_prioritized_and_allowed():
    eng = SLPolicyEngine()
    ov = eng.evaluate(drug_name="ceralasertib", profile={"mbd4_lof": True})
    assert ov.therapy_class == "ATR_INHIBITOR"
    assert ov.policy_decision == "ALLOW"
    assert "MBD4_LOF_AXIS_PRIORITIZE" in ov.policy_flags


def test_cytidine_in_mbd4_lof_is_prioritized():
    eng = SLPolicyEngine()
    ov = eng.evaluate(drug_name="gemcitabine", profile={"mbd4_lof": True})
    assert ov.therapy_class == "CYTIDINE_ANALOG"
    assert "MBD4_LOF_AXIS_PRIORITIZE" in ov.policy_flags


def test_parp_without_mbd4_lof_is_unchanged_regression():
    """A PARP inhibitor in a non-MBD4 profile must not trigger the MBD4 overlay."""
    eng = SLPolicyEngine()
    ov = eng.evaluate(drug_name="olaparib", profile={"somatic_mutations": [{"gene": "TP53"}]})
    assert "MBD4_LOF_PARP_NOT_SL_BIOMARKER_ONLY" not in ov.policy_flags


def test_non_mbd4_atr_unchanged_regression():
    eng = SLPolicyEngine()
    ov = eng.evaluate(drug_name="ceralasertib", profile={"somatic_mutations": [{"gene": "TP53"}]})
    assert "MBD4_LOF_AXIS_PRIORITIZE" not in ov.policy_flags


# ── Registry consistency (resistance_prophet <-> MBD4 contract) ─────────────
def test_mbd4_registry_corrected_and_consistent():
    """The corrected MBD4 stub must carry the ATR/cytidine axes at their earned
    tiers, the falsification record, and PARP as a biomarker-selection axis."""
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    m = OV_HIGH_RISK_GENES["MBD4"]
    assert m["mbd4_lof_archetype"] == MBD4_LOF_BER_DEFECTIVE
    axes = m["mbd4_lof_axis_targets"]
    assert axes["atr_replication_stress"] == "PRECLINICAL_INVITRO_RUO"
    assert axes["cytidine_analog_sl"] == "GOLD_STANDARD_SL_RUO"
    # PARP must be biomarker-selection, partnered on expression, not MBD4.
    parp = m["parp_biomarker_selection"]
    assert parp["tier"] == "BIOMARKER_SELECTION_RUO"
    assert parp["partner"] == "PARP1_EXPRESSION_HIGH"
    # The falsified mechanism must be recorded, not silently dropped.
    assert m["mbd4_lof_falsified"]["parp1_transcriptional_upregulation"]["verdict"] == "FALSIFIED"


def test_mbd4_registry_no_longer_claims_parp_sensitivity_mechanism():
    """Regression against the prior falsified stub: the MBD4 mechanism string must
    no longer assert a BER->PARP-trapping sensitivity mechanism as the driver."""
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    mech = OV_HIGH_RISK_GENES["MBD4"]["mechanism"].lower()
    assert "atr" in mech  # the corrected, receipt-backed driver
    # the old claim "BER deficiency -> PARP trapping" must not be the mechanism
    assert "parp trapping" not in mech
