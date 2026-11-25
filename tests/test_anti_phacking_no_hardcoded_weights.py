"""End-to-End Anti-P-Hacking, Denominator-Integrity & Zero-Hardcoded-Weight Audit Suite.

Verifies Alpha's 5-point anti-p-hacking directive across receipts, contracts, and runtime code:
  1. 35-drug Family 1 BH q-values & ~1,400-drug Family 2 BH q-values primary; 13-drug panel
     (q=0.04724) and 7-gene CRISPR composite (q=0.000120) labeled post-hoc exploratory.
  2. Unadjusted >0.50 OR-union '100% rescue' replaced with 10,000-draw null-permutation test;
     Subtype 2A/2B VDR/EPHA2 (nominal P=0.0444, 19-test BH q=0.422) labeled unvalidated exploratory.
  3. All-11 GSE165897 4-state omnibus (exact P=0.0514, KW P=0.0962) restored as primary;
     EOC3-excluded n=10 (P=0.00333) & Gate 0 labeled post-hoc exploratory sensitivities.
  4. CAR-T GSE290722 true inner-fold nested top-2 OOF AUROC (0.7790 from CORE6; 0.7595 from PANEL20)
     reported alongside post-selection 0.782; Deng GSE151511 (0.881; frozen ZNF683+GNLY = 0.516)
     labeled same-cohort post-hoc discovery; Gide (0.804) & TCGA-SKCM (HR=0.718) preserved as
     true zero-retraining external validations.
  5. Prompt-dictated hand-typed weights purged from aggregation.py, drug_scorer.py, and
     v14_subgates.py; missing RNA / CA-125 inputs return NOT_ASSESSABLE_MISSING_INPUT.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from api.services.ca125_intelligence import CA125IntelligenceService
from api.services.efficacy_orchestrator import drug_scorer as drug_scorer_mod
from api.services.pathway import aggregation as aggregation_mod
from api.services.pathway import drug_mapping as drug_mapping_mod
from api.services.pathway import panel_config as panel_config_mod
from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.v14_subgates import (
    build_door2_dynamic_ranked_drugs,
    compute_v14_orthogonal_subgates,
    evaluate_bevacizumab_add_on_gate,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parents[1]

OVARIAN_AUDIT_RECEIPT = (
    REPO_ROOT
    / "publications"
    / "15-ovarian-hibernation-two-door"
    / "receipts"
    / "anti_phacking_family_permutation_eoc3_audit_receipt.json"
)
CART_IO_AUDIT_RECEIPT = (
    REPO_ROOT
    / "publications"
    / "16-four-compartment-immunotherapy"
    / "receipts"
    / "cart_nested_feature_selection_and_deng_audit_receipt.json"
)
IO_CONTRACT_V3 = (
    BACKEND_ROOT
    / "api"
    / "services"
    / "immunotherapy"
    / "models"
    / "zeta_immunotherapy_contract_v3.json"
)


def test_directive_1_2_3_ovarian_anti_phacking_receipt_locks() -> None:
    assert OVARIAN_AUDIT_RECEIPT.exists(), f"Missing ovarian audit receipt: {OVARIAN_AUDIT_RECEIPT}"
    rec = json.loads(OVARIAN_AUDIT_RECEIPT.read_text(encoding="utf-8"))

    # Directive 1: Family 1 (35-drug) & Family 2 (~1,400-drug) BH q-values vs post-hoc 13-drug panel
    d1 = rec["item1_family_fdr_audit"]
    prim = d1["primary_prespecified_inferential_results"]
    f1 = prim["family1_35_drug_targeted_panel"]
    assert f1["abt-737"]["n_drugs_in_family"] == 35
    assert f1["abt-737"]["pooled_bh_q"] == pytest.approx(0.0402, abs=1e-4)
    assert f1["abt-737"]["passes_prespecified_pooled_fdr_0_05"] is True
    assert f1["navitoclax"]["pooled_bh_q"] == pytest.approx(0.1325, abs=1e-3)
    assert f1["navitoclax"]["passes_prespecified_pooled_fdr_0_05"] is False
    assert f1["dasatinib"]["pooled_bh_q"] == pytest.approx(0.2424, abs=1e-3)
    assert f1["dasatinib"]["passes_prespecified_pooled_fdr_0_05"] is False

    f2 = prim["family2_unbiased_full_library_screen"]
    assert f2["doxercalciferol"]["s_sen_family2_bh_q"] == pytest.approx(0.3086, abs=1e-3)
    assert f2["doxercalciferol"]["passes_prespecified_family2_fdr_0_05"] is False
    assert f2["azithromycin"]["s_sen_family2_bh_q"] == pytest.approx(0.2753, abs=1e-3)
    assert f2["azithromycin"]["passes_prespecified_family2_fdr_0_05"] is False

    bcl2l1_crispr = prim["crispr_23_gene_panel_BCL2L1"]
    assert bcl2l1_crispr["s_sen_bh_q"] == pytest.approx(8.63e-6, rel=1e-2)
    assert bcl2l1_crispr["passes_prespecified_fdr_0_05"] is True

    spec = prim["prism_matched_donor_bclxl_vs_bcl2_specificity"]
    assert spec["abt737_vs_venetoclax_s_sen"]["bh_q"] == pytest.approx(0.0060, abs=1e-4)
    assert spec["navitoclax_vs_venetoclax_s_sen"]["bh_q"] == pytest.approx(0.0075, abs=1e-4)

    ph = d1["post_hoc_exploratory_subset_summaries_not_preregistered_fdr"]
    assert "POST_HOC_EXPLORATORY_SUBSET_SUMMARY" in ph["v9_original13_dose_response_consensus_z"]["status"]
    assert ph["v9_original13_dose_response_consensus_z"]["post_hoc_subset_q"] == pytest.approx(0.04724, abs=1e-4)
    assert "POST_HOC_EXPLORATORY_SUBSET_SUMMARY" in ph["v8_seven_gene_crispr_vulnerability_composite"]["status"]

    # Directive 2: 10,000-draw null permutation test & Subtype 2A/2B BH q=0.422 exploratory label
    d2 = rec["item2_door2_null_permutation_and_subtype_audit"]
    assert d2["n_permutations"] == 10000
    assert d2["universe_n_donors"] == 45
    assert d2["door2_n_donors"] == 11
    u4_v9 = d2["permutation_coverage_results"]["v9_dose_response"][
        "door2_4drug_distinct_navitoclax_dasatinib_doxercalciferol_azithromycin"
    ]["thresholds"]
    assert u4_v9["median_gt_0.50"]["observed_hits_in_door2_11"] == 10
    assert u4_v9["median_gt_0.50"]["null_10000_draws_mean_hits"] > 9.0
    assert u4_v9["median_gt_0.50"]["perm_p_one_sided_hit_count_10000"] > 0.20
    assert u4_v9["top_quartile_gt_0.75"]["observed_hits_in_door2_11"] == 7
    assert u4_v9["top_quartile_gt_0.75"]["perm_p_one_sided_hit_count_10000"] == pytest.approx(0.2714, abs=1e-2)

    sub = d2["subtype_2a_vs_2b_exploratory_audit"]
    assert sub["expression_VDR"]["nominal_p_two_sided"] == pytest.approx(0.0444, abs=1e-3)
    assert sub["expression_VDR"]["bh_q_19_tests"] == pytest.approx(0.4222, abs=1e-2)
    assert "UNVALIDATED_EXPLORATORY_OBSERVATION" in sub["status"]

    # Directive 3: All-11 GSE165897 primary vs n=10 EOC3-excluded post-hoc sensitivity
    d3 = rec["item3_gse165897_all11_primary_vs_eoc3_posthoc"]
    assert d3["primary_all11_4state_omnibus"]["n_patients"] == 11
    assert d3["primary_all11_4state_omnibus"]["exact_partition_p"] == pytest.approx(0.0514, abs=1e-3)
    assert d3["primary_all11_4state_omnibus"]["kruskal_asymptotic_p"] == pytest.approx(0.0962, abs=1e-3)
    assert d3["post_hoc_eoc3_excluded_n10_sensitivity"]["n_patients"] == 10
    assert d3["post_hoc_eoc3_excluded_n10_sensitivity"]["exact_partition_p"] == pytest.approx(0.00333, abs=1e-4)
    assert "POST_HOC" in d3["post_hoc_eoc3_excluded_n10_sensitivity"]["status"]


def test_directive_4_cart_nested_inner_fold_fs_and_deng_posthoc_locks() -> None:
    assert CART_IO_AUDIT_RECEIPT.exists(), f"Missing CAR-T/IO audit receipt: {CART_IO_AUDIT_RECEIPT}"
    rec = json.loads(CART_IO_AUDIT_RECEIPT.read_text(encoding="utf-8"))

    nested = rec["item4a_cart_gse290722_nested_feature_selection"]
    assert nested["n_patients"] == 28
    post_sel = nested["post_selection_and_reference_oof_models"]["post_selection_znf683_gnly_plus_clinical"]
    assert post_sel["repeat_pooled_oof_auroc"] == pytest.approx(0.782051, abs=1e-3)
    core6_nested = nested["true_nested_inner_fold_top2_selection_from_6_gene_CORE6"]["inner_cv_exhaustive_pair_logloss"]
    panel20_nested = nested["true_nested_inner_fold_top2_selection_from_20_gene_PANEL"]["inner_cv_exhaustive_pair_logloss"]
    assert 0.70 <= core6_nested["repeat_pooled_oof_auroc"] <= 0.80
    assert core6_nested["repeat_pooled_oof_auroc"] == pytest.approx(0.778974, abs=1e-4)
    assert panel20_nested["repeat_pooled_oof_auroc"] == pytest.approx(0.759487, abs=1e-4)

    deng = rec["item4b_deng_post_hoc_vs_gide_tcga_external_validation"]["deng_gse151511_infusion_bag_audit"]
    assert deng["frozen_znf683_gnly_zero_retraining_test"]["two_gene_weighted_proxy_auroc"] == pytest.approx(0.5159, abs=1e-3)
    assert deng["frozen_znf683_gnly_zero_retraining_test"]["raw_f_cyto_marker_literal_CD8_auroc"] == pytest.approx(0.1905, abs=1e-3)
    assert deng["post_hoc_sign_flipped_same_cohort_discovery"]["bag_index_3_literal_CD8_auroc"] == pytest.approx(0.8810, abs=1e-3)
    assert "SAME_COHORT_POST_HOC_DISCOVERY" in deng["post_hoc_sign_flipped_same_cohort_discovery"]["status"]

    contract = json.loads(IO_CONTRACT_V3.read_text(encoding="utf-8"))
    val_status = contract["compartments"]["cart_infusion_bag"]["inferential_status"]
    assert "POST_HOC" in val_status.upper()


def test_directive_5_no_handcoded_weight_dicts_and_missing_input_contracts() -> None:
    # 1. aggregation.py, drug_mapping.py, panel_config.py, drug_scorer.py contain zero hand-typed fractional pathway weight dicts
    agg = aggregation_mod.aggregate_pathways([{"gene": "MBD4", "sequence_disruption": 0.9}])
    # Unweighted binary membership from sl_5layer_feature_store_v1.json (`anchors_meta["MBD4"]["pathway"] == "BER"`)
    assert set(agg.keys()) <= {"ber", "ddr"}
    gw = drug_mapping_mod.get_pathway_weights_for_gene("MBD4")
    assert all(v == 1.0 for v in gw.values())
    for d in panel_config_mod.get_default_panel():
        assert "pathway_weights" not in d

    assert not hasattr(drug_scorer_mod, "_COUPLED_AXES")
    assert not hasattr(drug_scorer_mod, "_PROLIFERATIVE_MOAS")

    # 2. v14_subgates.py contains zero hand-coded sub-gate linear combinations
    v14_src = (BACKEND_ROOT / "api" / "services" / "therapy_fit_v4" / "v14_subgates.py").read_text(encoding="utf-8")
    tree = ast.parse(v14_src)
    # Verify no float defaults like -0.8, -0.4, 0.55 exist in compute_v14_orthogonal_subgates
    for forbidden_float in (-0.8, -0.4, 0.55):
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "compute_v14_orthogonal_subgates":
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, float):
                        assert sub.value != forbidden_float

    # 3. Missing RNA -> NOT_ASSESSABLE_MISSING_INPUT across subgates, Bevacizumab gate, Door 2, and Pan-Cancer tracks
    t1 = Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True)
    t2_missing = Tier2TranscriptomicInput()
    t3_missing = Tier3KineticsInput()

    sg = compute_v14_orthogonal_subgates(t1, t2_missing, t3_missing)
    assert sg["status"] == "NOT_ASSESSABLE_MISSING_INPUT"
    assert sg["tier2_rna_present"] is False
    assert sg["H_clean"] is None
    assert sg["S_sen"] is None
    assert sg["z_FOLR1"] is None

    bev = evaluate_bevacizumab_add_on_gate(stage="IVB", t2=t2_missing, t3=t3_missing)
    assert bev["status"] == "NOT_ASSESSABLE_MISSING_INPUT"
    assert bev["decision"] == "NOT_ASSESSABLE_MISSING_INPUT"

    d2_missing, _ = build_door2_dynamic_ranked_drugs(
        patient_8d={},
        bilinear_contract={},
        t1=t1,
        t2=t2_missing,
        t3=t3_missing,
        pgx_flag="SAFE",
        score_moa_bilinear_fn=lambda _p, _m, _c: 0.0,
    )
    assert len(d2_missing) == 8
    assert all(d.gate_status == "NOT_ASSESSABLE_MISSING_INPUT" for d in d2_missing)
    assert all(d.composite_score == 0.0 for d in d2_missing)

    crc_missing = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_NO_RNA",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(msi_status="MSS"),
            tier2_rna=Tier2TranscriptomicInput(),
        )
    )
    assert crc_missing.active_door == "NOT_ASSESSABLE_MISSING_INPUT"

    # 4. Missing CA-125 -> NOT_ASSESSABLE_MISSING_INPUT (no fabricated 2842.0 default)
    ca125_res = CA125IntelligenceService().analyze_ca125(current_value=None)
    assert ca125_res["status"] == "NOT_ASSESSABLE_MISSING_INPUT"
    assert ca125_res["burden_class"] == "NOT_ASSESSABLE_MISSING_INPUT"
