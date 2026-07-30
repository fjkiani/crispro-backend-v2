"""
MBD4-LOF targeting wiring tests (v2) — RUO invariant, CANONICAL ManagerEvidenceTier
(Tier 1-5) re-map, PARP-is-never-an-MBD4-SL-target guardrail, falsification/null
honesty (status != tier), archetype classification, therapy_class inference
(CYTIDINE_ANALOG), policy overlay, the SL->manager seam, and registry consistency
with the corrected MBD4 stub.

Anchor: github.com/fjkiani/Synthetic-Lethality :: 00-mbd4-manuscript/mbd4_parp_response
"""
import importlib

import api.services.sl_therapy_bridge.mbd4_lof_targeting as mbd4_mod
from api.services.sl_therapy_bridge.mbd4_lof_targeting import (
    classify_archetype,
    axis_targets_for_archetype,
    load_evidence_pack,
    moa_for_therapy_class,
    MBD4_LOF_BER_DEFECTIVE,
    CANONICAL_TIERS,
    PRECLINICAL_STRENGTH_LADDER,
    EVIDENCE_STATUSES,
    PARP_AXIS,
    PARP_SL_PARTNER,
    PARP_SELECTION_TIER,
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

CANON = set(CANONICAL_TIERS)


# ── Regression guard: the rogue 6-rung ladder must be gone ──────────────────
def test_rogue_ladder_symbols_removed_from_loader():
    importlib.reload(mbd4_mod)
    for sym in ("TIER_LADDER", "MAX_DRUG_EFFICACY_TIER", "GOLD_STANDARD_TIER",
                "_tier_rank", "_guard_tier"):
        assert not hasattr(mbd4_mod, sym), f"rogue loader symbol reintroduced: {sym}"
    # the canonical guardrail replaces _guard_tier
    assert hasattr(mbd4_mod, "_guard_parp")


# ── Evidence pack contract ──────────────────────────────────────────────────
def test_evidence_pack_loads_and_is_ruo():
    pack = load_evidence_pack()
    assert pack["ruo"] is True
    assert pack["framework_version"].startswith("2.")
    assert pack["archetype"]["name"] == MBD4_LOF_BER_DEFECTIVE
    assert len(pack["drug_axes"]) == 4
    # canonical framework provenance is carried, NOT a bespoke max_drug_efficacy_tier
    assert "max_drug_efficacy_tier" not in pack
    assert pack["tier_framework"]["name"] == "ManagerEvidenceTier"


def test_preclinical_strength_ladder_is_ordered():
    assert PRECLINICAL_STRENGTH_LADDER[0] == "NONE"
    assert PRECLINICAL_STRENGTH_LADDER[-1] == "CAUSAL_ISOGENIC"
    assert "SCREEN_SIGNIFICANT_MULTITEST" in PRECLINICAL_STRENGTH_LADDER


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


# ── Canonical re-map: every axis carries a canonical tier + refinement ──────
def test_every_axis_uses_canonical_tier():
    for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE):
        assert t["manager_evidence_tier"] in CANON, t["axis"]
        assert t["preclinical_strength"] in PRECLINICAL_STRENGTH_LADDER, t["axis"]
        assert t["evidence_status"] in EVIDENCE_STATUSES, t["axis"]


def test_drug_axes_are_preclinical_tier5_parp_is_tier4():
    """The honest re-map: all MBD4 *drug* axes are preclinical/cell-line -> TIER_5;
    only the patient-derived PARP1-expression association reaches TIER_4."""
    targets = {t["axis"]: t for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE)}
    assert len(targets) == 4
    assert targets["atr_replication_stress"]["manager_evidence_tier"] == "TIER_5"
    assert targets["atr_replication_stress"]["preclinical_strength"] == "SCREEN_SIGNIFICANT_MULTITEST"
    assert targets["cytidine_analog_sl"]["manager_evidence_tier"] == "TIER_5"
    assert targets["cytidine_analog_sl"]["preclinical_strength"] == "CAUSAL_ISOGENIC"
    assert targets["wee1_g2m_checkpoint"]["manager_evidence_tier"] == "TIER_5"
    assert targets["wee1_g2m_checkpoint"]["preclinical_strength"] == "SCREEN_TREND_NS"
    assert targets["parp_biomarker_selection"]["manager_evidence_tier"] == "TIER_4"
    assert targets["parp_biomarker_selection"]["preclinical_strength"] == "HUMAN_ASSOC_EXPRESSION"


def test_gdsc2_significance_does_not_earn_tier3():
    """Guard against re-inflation: a significant cell-line screen (ATR, p=0.021) is
    preclinical TIER_5, NOT clinical-cohort TIER_3."""
    targets = {t["axis"]: t for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE)}
    assert targets["atr_replication_stress"]["manager_evidence_tier"] != "TIER_3"


# ── PARP is NEVER an MBD4-specific SL target (the honest-negative guardrail) ──
def test_parp_is_biomarker_only_never_mbd4_sl():
    targets = {t["axis"]: t for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE)}
    parp = targets[PARP_AXIS]
    assert parp["is_mbd4_sl_target"] is False
    assert parp["sl_partner"] == PARP_SL_PARTNER == "PARP1_EXPRESSION_HIGH"
    assert parp["manager_evidence_tier"] == PARP_SELECTION_TIER == "TIER_4"
    assert parp["label_scope"] == "BIOMARKER_SELECTION_ONLY"


def test_parp_axis_forced_to_tier4_even_if_pack_tampered():
    """Even if the pack were tampered to claim a higher tier for PARP, the loader
    guardrail forces it back to the canonical TIER_4 selection tier."""
    assert mbd4_mod._guard_parp(PARP_AXIS, "TIER_1", "MBD4_LOF") == "TIER_4"
    assert mbd4_mod._guard_parp(PARP_AXIS, "TIER_5", "MBD4_LOF") == "TIER_4"
    # a non-PARP axis passes through unchanged
    assert mbd4_mod._guard_parp("atr_replication_stress", "TIER_5", "MBD4_LOF") == "TIER_5"


# ── FALSIFIED / NULL are statuses, never tiers ──────────────────────────────
def test_falsification_recorded_as_status_not_tier():
    pack = load_evidence_pack()
    items = {e["item"]: e for e in pack["evidence_items"]}
    parp_falsified = items["MBD4_LOF_PARP1_transcriptional_upregulation"]
    assert parp_falsified["evidence_status"] == "FALSIFIED"
    assert parp_falsified["manager_evidence_tier"] in CANON  # a status is not a tier
    assert parp_falsified["stat"]["p_value"] > 0.05  # not significant -> falsified
    crispr = items["MBD4_LOF_CRISPR_dependency_scan"]
    assert crispr["evidence_status"] == "NULL"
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


# ── Policy overlay (behavior unchanged; keyed on canonical tier + status) ────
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


# ── SL -> manager seam (the bug the first version introduced) ────────────────
def test_sl_seam_passes_canonical_tiers_through():
    """The MBD4 pack is authored directly in canonical Tier 1-5; the seam must
    pass those strings through, not silently collapse everything to TIER_5."""
    from api.contracts.resistance_builders import _map_sl_evidence_tier_to_manager_tier
    from api.services.resistance_evidence_tiers import ManagerEvidenceTier
    assert _map_sl_evidence_tier_to_manager_tier("TIER_4") == ManagerEvidenceTier.TIER_4
    assert _map_sl_evidence_tier_to_manager_tier("TIER_5") == ManagerEvidenceTier.TIER_5
    assert _map_sl_evidence_tier_to_manager_tier("tier_4") == ManagerEvidenceTier.TIER_4


def test_sl_seam_maps_mbd4_axes_to_expected_manager_tiers():
    """An MBD4 SL result's axes map to the correct ManagerEvidenceTier."""
    from api.contracts.resistance_builders import _map_sl_evidence_tier_to_manager_tier
    from api.services.resistance_evidence_tiers import ManagerEvidenceTier
    targets = {t["axis"]: t for t in axis_targets_for_archetype(MBD4_LOF_BER_DEFECTIVE)}
    assert _map_sl_evidence_tier_to_manager_tier(
        targets["atr_replication_stress"]["manager_evidence_tier"]
    ) == ManagerEvidenceTier.TIER_5
    assert _map_sl_evidence_tier_to_manager_tier(
        targets["parp_biomarker_selection"]["manager_evidence_tier"]
    ) == ManagerEvidenceTier.TIER_4


def test_sl_seam_falsified_axis_produces_no_action_card():
    """A FALSIFIED/NULL SL axis must NOT be surfaced as a treatment action card."""
    from api.contracts.resistance_builders import action_cards_from_synthetic_lethality_result

    class _Rec:
        def __init__(self, drug, status, tier="TIER_5"):
            self.drug_name = drug
            self.drug_class = "PARP_INHIBITOR"
            self.target_pathway = "BER"
            self.evidence_tier = tier
            self.evidence_status = status
            self.mechanism = "test"
            self.rationale = []

    class _Result:
        recommended_drugs = [
            _Rec("ceralasertib", "VALID", "TIER_5"),
            _Rec("olaparib", "FALSIFIED", "TIER_5"),   # falsified -> excluded
            _Rec("depmap_scan", "NULL", "TIER_5"),     # null -> excluded
        ]

    cards = action_cards_from_synthetic_lethality_result(sl_result=_Result())
    drugs = {c.payload["drug"] for c in cards}
    assert "ceralasertib" in drugs
    assert "olaparib" not in drugs
    assert "depmap_scan" not in drugs


# ── Registry consistency (resistance_prophet <-> MBD4 contract) ─────────────
def test_mbd4_registry_corrected_and_consistent():
    """The corrected MBD4 stub must carry the ATR/cytidine axes at their canonical
    tiers, the falsification record (as a status), and PARP as a TIER_4 biomarker."""
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    m = OV_HIGH_RISK_GENES["MBD4"]
    assert m["mbd4_lof_archetype"] == MBD4_LOF_BER_DEFECTIVE
    axes = m["mbd4_lof_axis_targets"]
    assert axes["atr_replication_stress"]["manager_evidence_tier"] == "TIER_5"
    assert axes["atr_replication_stress"]["preclinical_strength"] == "SCREEN_SIGNIFICANT_MULTITEST"
    assert axes["cytidine_analog_sl"]["manager_evidence_tier"] == "TIER_5"
    assert axes["cytidine_analog_sl"]["preclinical_strength"] == "CAUSAL_ISOGENIC"
    # PARP must be a TIER_4 biomarker-selection axis, partnered on expression.
    parp = m["parp_biomarker_selection"]
    assert parp["manager_evidence_tier"] == "TIER_4"
    assert parp["partner"] == "PARP1_EXPRESSION_HIGH"
    # The falsified/null mechanisms must be recorded as STATUSES, not dropped.
    assert m["mbd4_lof_falsified"]["parp1_transcriptional_upregulation"]["evidence_status"] == "FALSIFIED"
    assert m["mbd4_lof_falsified"]["genome_wide_crispr_dependency"]["evidence_status"] == "NULL"


def test_mbd4_registry_no_longer_claims_parp_sensitivity_mechanism():
    """Regression against the prior falsified stub: the MBD4 mechanism string must
    no longer assert a BER->PARP-trapping sensitivity mechanism as the driver."""
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    mech = OV_HIGH_RISK_GENES["MBD4"]["mechanism"].lower()
    assert "atr" in mech  # the corrected, receipt-backed driver
    # the old claim "BER deficiency -> PARP trapping" must not be the mechanism
    assert "parp trapping" not in mech


def test_mbd4_registry_no_rogue_tokens():
    """No rogue tier token may survive anywhere in the MBD4 registry stub."""
    import json as _json
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    blob = _json.dumps(OV_HIGH_RISK_GENES["MBD4"])
    for tok in ("GOLD_STANDARD_SL_RUO", "MECHANISTIC_CANDIDATE_RUO",
                "BIOMARKER_SELECTION_RUO", "PRECLINICAL_INVITRO_RUO", "FALSIFIED_NULL"):
        assert tok not in blob, f"rogue token {tok} still in registry"
