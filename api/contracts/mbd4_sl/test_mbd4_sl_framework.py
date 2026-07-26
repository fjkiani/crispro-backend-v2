"""
Unit tests for the MBD4-LOF SL evidence framework.

Proves the framework's scientific invariants hold and that the pack is faithful to
the receipts. Run: python3 -m pytest test_mbd4_sl_framework.py -q
"""
from pathlib import Path

import pytest

from build_mbd4_sl_framework import (
    MBD4Framework,
    TIER_RANK,
    MAX_DRUG_EFFICACY_TIER,
    FRAMEWORK_VERSION,
)

MODULE_ROOT = Path("/workspace/sl_repo/00-mbd4-manuscript/mbd4_parp_response")


@pytest.fixture(scope="module")
def pack():
    return MBD4Framework(MODULE_ROOT).build()


# --- structural / RUO invariants ------------------------------------------- #
def test_pack_is_ruo(pack):
    assert pack["ruo"] is True
    assert "Research Use Only" in pack["ruo_disclaimer"]


def test_version(pack):
    assert pack["framework_version"] == FRAMEWORK_VERSION


def test_self_validation_passes():
    # build() raises AssertionError if any invariant fails
    fw = MBD4Framework(MODULE_ROOT)
    items = fw.build_evidence_items()
    axes = fw.build_axes()
    assert fw.validate(items, axes) == []


# --- no efficacy leak ------------------------------------------------------- #
def test_no_drug_axis_exceeds_efficacy_ceiling(pack):
    ceiling = TIER_RANK[MAX_DRUG_EFFICACY_TIER]
    for ax in pack["drug_axes"]:
        if ax["therapy_class"] == "CYTIDINE_ANALOG" and ax["tier"] == "GOLD_STANDARD_SL_RUO":
            continue  # causal isogenic gold standard is allowed
        assert TIER_RANK[ax["tier"]] <= ceiling, ax["axis"]


def test_parp_never_mbd4_sl_target(pack):
    for ax in pack["drug_axes"]:
        if ax["therapy_class"] == "PARP_INHIBITOR":
            assert ax["sl_partner"] != "MBD4_LOF"
            assert ax["tier"] == "BIOMARKER_SELECTION_RUO"


def test_parp1_transcriptional_model_falsified(pack):
    item = next(i for i in pack["evidence_items"]
               if i["item"] == "MBD4_LOF_PARP1_transcriptional_upregulation")
    assert item["tier"] == "FALSIFIED"
    assert item["stat"]["p_value"] > 0.05  # not significant -> falsified


# --- receipt fidelity (numbers match source) ------------------------------- #
def test_atr_effect_matches_receipt(pack):
    item = next(i for i in pack["evidence_items"]
               if i["item"] == "MBD4_LOF_ceralasertib_ATR_sensitivity")
    assert item["tier"] == "PRECLINICAL_INVITRO_RUO"
    assert item["stat"]["delta"] == pytest.approx(-0.7324529879649893, abs=1e-9)
    assert item["stat"]["p_value"] == pytest.approx(0.021484496737088882, abs=1e-9)
    assert item["stat"]["n_lof"] == 14 and item["stat"]["n_wt"] == 914


def test_atr_survives_four_stress_tests(pack):
    item = next(i for i in pack["evidence_items"]
               if i["item"] == "MBD4_LOF_ceralasertib_ATR_sensitivity")
    st = item["stat"]["stress_tests"]
    assert st["msi_purge"]["p"] < 0.05
    assert st["tp53_stratified"]["p"] < 0.05
    assert st["lineage_non_bowel"]["p"] < 0.05
    assert st["leave_one_out_max_p"] < 0.05  # all 14 iterations significant


def test_biomarker_spearman_matches_receipt(pack):
    item = next(i for i in pack["evidence_items"]
               if i["item"] == "PARP1_expression_pan_cancer_PARPi_biomarker")
    assert item["stat"]["spearman_rho"] == pytest.approx(-0.4163667519753189, abs=1e-9)
    assert item["stat"]["p_value"] == pytest.approx(1.3645432568789883e-21, rel=1e-6)
    assert item["stat"]["n"] == 481


def test_crispr_dependency_null(pack):
    item = next(i for i in pack["evidence_items"]
               if i["item"] == "MBD4_LOF_CRISPR_dependency_scan")
    assert item["tier"] == "FALSIFIED"
    assert item["stat"]["n_passing_fdr025"] == 0


# --- archetype ------------------------------------------------------------- #
def test_archetype_up_weights_atr_and_cytidine(pack):
    arch = pack["archetype"]
    assert arch["name"] == "MBD4_LOF_BER_DEFECTIVE"
    assert "atr_replication_stress" in arch["up_weight_axes"]
    assert "cytidine_analog_sl" in arch["up_weight_axes"]
    assert "parp_biomarker_selection" in arch["biomarker_only_axes"]


# --- provenance ------------------------------------------------------------ #
def test_all_receipts_hashed(pack):
    for label, md5 in pack["provenance_receipts"].items():
        assert md5 != "MISSING", label
        assert len(md5) == 32, label  # valid md5 hex


def test_every_axis_has_backing_evidence(pack):
    item_names = {i["item"] for i in pack["evidence_items"]}
    for ax in pack["drug_axes"]:
        assert ax["evidence_ref"] in item_names
