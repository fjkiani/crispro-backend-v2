"""
Unit tests for the MBD4-LOF SL evidence framework (canonical ManagerEvidenceTier).

Proves the framework re-maps MBD4 evidence onto the platform's canonical
Tier 1-5 vocabulary (NOT a bespoke parallel ladder), that the pack is faithful to
the pinned receipts, and that refuted / null claims carry a *status* rather than a
tier. Run: python3 -m pytest test_mbd4_sl_framework.py -q
"""
import importlib
from pathlib import Path

import pytest

import build_mbd4_sl_framework as bld
from build_mbd4_sl_framework import (
    MBD4Framework,
    FRAMEWORK_VERSION,
    TIER_DEFINITIONS,
    PRECLINICAL_STRENGTH_LADDER,
    PRECLINICAL_RANK,
    EVIDENCE_STATUSES,
)

MODULE_ROOT = Path("/workspace/sl_repo/00-mbd4-manuscript/mbd4_parp_response")

CANONICAL_TIERS = {"TIER_1", "TIER_2", "TIER_3", "TIER_4", "TIER_5"}


@pytest.fixture(scope="module")
def pack():
    return MBD4Framework(MODULE_ROOT).build()


def _item(pack, name):
    return next(i for i in pack["evidence_items"] if i["item"] == name)


def _axis(pack, name):
    return next(a for a in pack["drug_axes"] if a["axis"] == name)


# --- regression guard: the rogue 6-rung ladder must be gone ---------------- #
def test_rogue_ladder_symbols_removed():
    """The bespoke parallel ladder (TIER_LADDER / MAX_DRUG_EFFICACY_TIER /
    GOLD_STANDARD_TIER / TIER_RANK) must not be reintroduced."""
    importlib.reload(bld)
    for sym in ("TIER_LADDER", "MAX_DRUG_EFFICACY_TIER", "GOLD_STANDARD_TIER", "TIER_RANK"):
        assert not hasattr(bld, sym), f"rogue ladder symbol reintroduced: {sym}"


def test_no_rogue_tier_tokens_in_pack(pack):
    """No rogue tier token may appear as a tier/strength/status value anywhere."""
    rogue = {
        "GOLD_STANDARD_SL_RUO", "MECHANISTIC_CANDIDATE_RUO", "HYPOTHESIS",
        "BIOMARKER_SELECTION_RUO", "PRECLINICAL_INVITRO_RUO",
    }
    for coll in (pack["drug_axes"], pack["evidence_items"]):
        for row in coll:
            assert row["manager_evidence_tier"] not in rogue
            assert row.get("preclinical_strength") not in rogue
            assert row.get("evidence_status") not in rogue


# --- canonical framework provenance ---------------------------------------- #
def test_pack_is_ruo(pack):
    assert pack["ruo"] is True
    assert "Research Use Only" in pack["ruo_disclaimer"]


def test_version(pack):
    assert pack["framework_version"] == FRAMEWORK_VERSION
    assert FRAMEWORK_VERSION.startswith("2.")


def test_tier_framework_is_manager_evidence_tier(pack):
    tf = pack["tier_framework"]
    assert tf["name"] == "ManagerEvidenceTier"
    assert set(tf["tiers"].keys()) == CANONICAL_TIERS
    # verbatim canonical definitions are carried for provenance
    assert TIER_DEFINITIONS["TIER_3"] == tf["tiers"]["TIER_3"]
    assert "clinical cohort" in tf["tiers"]["TIER_3"]
    assert tf["companion_preclinical_strength_ladder"] == PRECLINICAL_STRENGTH_LADDER
    assert tf["companion_evidence_statuses"] == EVIDENCE_STATUSES


def test_preclinical_ladder_is_ordered_weak_to_strong():
    assert PRECLINICAL_STRENGTH_LADDER == [
        "NONE", "SCREEN_TREND_NS", "SCREEN_SIGNIFICANT_MULTITEST",
        "HUMAN_ASSOC_EXPRESSION", "CAUSAL_ISOGENIC",
    ]
    assert PRECLINICAL_RANK["CAUSAL_ISOGENIC"] > PRECLINICAL_RANK["SCREEN_TREND_NS"]
    assert PRECLINICAL_RANK["SCREEN_SIGNIFICANT_MULTITEST"] > PRECLINICAL_RANK["NONE"]


def test_self_validation_passes():
    fw = MBD4Framework(MODULE_ROOT)
    items = fw.build_evidence_items()
    axes = fw.build_axes()
    assert fw.validate(items, axes) == []


# --- every axis / item uses a canonical tier + valid status ---------------- #
def test_every_axis_uses_canonical_tier(pack):
    for ax in pack["drug_axes"]:
        assert ax["manager_evidence_tier"] in CANONICAL_TIERS, ax["axis"]
        assert ax["preclinical_strength"] in PRECLINICAL_STRENGTH_LADDER, ax["axis"]
        assert ax["evidence_status"] in EVIDENCE_STATUSES, ax["axis"]


def test_every_item_uses_canonical_tier(pack):
    for it in pack["evidence_items"]:
        assert it["manager_evidence_tier"] in CANONICAL_TIERS, it["item"]
        assert it["evidence_status"] in EVIDENCE_STATUSES, it["item"]


# --- the honest re-map (this is what the canonical framework generates) ----- #
def test_all_drug_axes_are_preclinical_tier5(pack):
    """Every MBD4 *drug* axis is cell-line/preclinical -> canonical TIER_5.
    GDSC2 is not a clinical cohort, so p<0.05 does NOT earn TIER_3."""
    for ax in pack["drug_axes"]:
        if ax["axis"] == "parp_biomarker_selection":
            continue  # patient-derived expression association -> TIER_4
        assert ax["manager_evidence_tier"] == "TIER_5", ax["axis"]


def test_cytidine_is_tier5_causal_isogenic(pack):
    ax = _axis(pack, "cytidine_analog_sl")
    assert ax["manager_evidence_tier"] == "TIER_5"
    assert ax["preclinical_strength"] == "CAUSAL_ISOGENIC"
    assert ax["evidence_status"] == "VALID"


def test_atr_is_tier5_screen_significant(pack):
    ax = _axis(pack, "atr_replication_stress")
    assert ax["manager_evidence_tier"] == "TIER_5"
    assert ax["preclinical_strength"] == "SCREEN_SIGNIFICANT_MULTITEST"
    assert ax["evidence_status"] == "VALID"


def test_wee1_is_tier5_screen_trend_ns(pack):
    ax = _axis(pack, "wee1_g2m_checkpoint")
    assert ax["manager_evidence_tier"] == "TIER_5"
    assert ax["preclinical_strength"] == "SCREEN_TREND_NS"
    assert ax["evidence_status"] == "VALID"


def test_parp_biomarker_is_tier4_human_assoc(pack):
    ax = _axis(pack, "parp_biomarker_selection")
    assert ax["manager_evidence_tier"] == "TIER_4"
    assert ax["preclinical_strength"] == "HUMAN_ASSOC_EXPRESSION"
    assert ax["evidence_status"] == "VALID"
    # PARP is a SELECTION biomarker on PARP1 expression, never an MBD4 SL target
    assert ax["sl_partner"] == "PARP1_EXPRESSION_HIGH"
    assert ax["sl_partner"] != "MBD4_LOF"


def test_parp_never_mbd4_sl_target(pack):
    for ax in pack["drug_axes"]:
        if ax["therapy_class"] == "PARP_INHIBITOR":
            assert ax["sl_partner"] != "MBD4_LOF"


# --- FALSIFIED / NULL are statuses, never tiers ---------------------------- #
def test_parp1_transcriptional_model_falsified(pack):
    it = _item(pack, "MBD4_LOF_PARP1_transcriptional_upregulation")
    assert it["evidence_status"] == "FALSIFIED"
    assert it["manager_evidence_tier"] in CANONICAL_TIERS  # status != tier
    assert it["preclinical_strength"] == "NONE"
    assert it["stat"]["p_value"] > 0.05  # not significant -> falsified


def test_crispr_dependency_null(pack):
    it = _item(pack, "MBD4_LOF_CRISPR_dependency_scan")
    assert it["evidence_status"] == "NULL"
    assert it["manager_evidence_tier"] in CANONICAL_TIERS
    assert it["stat"]["n_passing_fdr025"] == 0


def test_falsified_and_null_never_surface_positive_drug_axis(pack):
    """No positive (VALID) drug axis may be backed by a FALSIFIED/NULL item."""
    bad_items = {
        i["item"] for i in pack["evidence_items"]
        if i["evidence_status"] in ("FALSIFIED", "NULL")
    }
    for ax in pack["drug_axes"]:
        if ax["evidence_status"] == "VALID" and ax["sl_partner"] == "MBD4_LOF":
            assert ax["evidence_ref"] not in bad_items, ax["axis"]


# --- receipt fidelity (numbers match the pinned source) -------------------- #
def test_atr_effect_matches_receipt(pack):
    st = _item(pack, "MBD4_LOF_ceralasertib_ATR_sensitivity")["stat"]
    assert st["delta"] == pytest.approx(-0.7324529879649893, abs=1e-9)
    assert st["p_value"] == pytest.approx(0.021484496737088882, abs=1e-9)
    assert st["cohens_d"] == pytest.approx(-0.5032867186922607, abs=1e-9)
    assert st["n_lof"] == 14 and st["n_wt"] == 914


def test_atr_survives_four_stress_tests(pack):
    st = _item(pack, "MBD4_LOF_ceralasertib_ATR_sensitivity")["stat"]["stress_tests"]
    assert st["msi_purge"]["p"] < 0.05
    assert st["tp53_stratified"]["p"] < 0.05
    assert st["lineage_non_bowel"]["p"] < 0.05
    assert st["leave_one_out_max_p"] < 0.05  # all 14 iterations significant


def test_wee1_effect_matches_receipt(pack):
    st = _item(pack, "MBD4_LOF_adavosertib_WEE1_sensitivity")["stat"]
    assert st["delta"] == pytest.approx(-0.5080370851449276, abs=1e-9)
    assert st["p_value"] == pytest.approx(0.07445705343975263, abs=1e-9)
    assert st["p_value"] > 0.05  # n.s. -> SCREEN_TREND_NS


def test_biomarker_spearman_matches_receipt(pack):
    st = _item(pack, "PARP1_expression_pan_cancer_PARPi_biomarker")["stat"]
    assert st["spearman_rho"] == pytest.approx(-0.4163667519753189, abs=1e-9)
    assert st["p_value"] == pytest.approx(1.3645432568789883e-21, rel=1e-6)
    assert st["n"] == 481


def test_parp1_falsification_matches_receipt(pack):
    st = _item(pack, "MBD4_LOF_PARP1_transcriptional_upregulation")["stat"]
    assert st["p_value"] == pytest.approx(0.6047878879741422, abs=1e-9)


# --- archetype ------------------------------------------------------------- #
def test_archetype_up_weights_atr_and_cytidine(pack):
    arch = pack["archetype"]
    assert arch["name"] == "MBD4_LOF_BER_DEFECTIVE"
    assert "atr_replication_stress" in arch["up_weight_axes"]
    assert "cytidine_analog_sl" in arch["up_weight_axes"]
    assert "parp_biomarker_selection" in arch["biomarker_only_axes"]
    assert arch["down_weight_axes"] == []


# --- provenance ------------------------------------------------------------ #
def test_all_receipts_hashed(pack):
    for label, md5 in pack["provenance_receipts"].items():
        assert md5 != "MISSING", label
        assert len(md5) == 32, label  # valid md5 hex


def test_every_axis_has_backing_evidence(pack):
    item_names = {i["item"] for i in pack["evidence_items"]}
    for ax in pack["drug_axes"]:
        assert ax["evidence_ref"] in item_names, ax["axis"]
