"""End-to-end runtime & statistical verification for CrisPRO Multi-Gene Selective Kill v2 across 6 clinical genotypes."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.ml.crispro_unified_ml import ARTIFACT_LOCKS, get_crispro_unified_ml
from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.therapy_fit_v4.engine import score_therapy_fit_v4
from api.services.therapy_fit_v4.schemas import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)

_MODELS_DIR = Path(__file__).resolve().parents[2] / "api" / "resources" / "models"


def test_v2_side_by_side_sha256_locks_and_untouched_v1() -> None:
    ml = get_crispro_unified_ml()
    locks = ml.verified_shas
    emp = get_empirical_gene_drug_matrix()
    assert emp.raw_sha256 == "93ac4d8382ba9afeb56fd5a945973efaffdb7ee03830c2b8666fb1486b4b7b49"
    assert locks["bilinear"] == "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"
    assert locks["evo2_sae_dosage_v1"] == ARTIFACT_LOCKS["stage1_evo2_sae_variant_dosage_v1"]["sha256"]
    assert locks["multigene_kill_v2"] == ARTIFACT_LOCKS["stage2_multigene_kill_v2"]["sha256"]
    assert locks["empirical_matrix_v2"] == ARTIFACT_LOCKS["stage2_empirical_gene_drug_matrix_v2"]["sha256"]


def test_5fold_held_out_cell_line_cv_generalization_receipt() -> None:
    payload = json.loads((_MODELS_DIR / "crispro_multigene_kill_v2.json").read_text(encoding="utf-8"))
    cv = payload["held_out_5fold_cell_line_cv"]
    assert cv["n_evaluated_solid_mss_lines"] == 692
    assert cv["n_evaluated_gdsc2_drugs"] == 272
    assert cv["n_splits"] == 5
    assert cv["out_of_fold_lift_vs_null_sd"] > 0.55
    assert cv["out_of_fold_lift_vs_ungated_sd"] > 0.10
    assert cv["paired_p_value_v2_vs_ungated"] < 0.02
    assert cv["v2_noisy_or_top1_mean_kill_sd"] > cv["ungated_unshrunk_top1_mean_kill_sd"]


def test_2mb_genomic_bin_max_pooling_ccne1_uri1_coamplicon_invariance() -> None:
    emp = get_empirical_gene_drug_matrix()
    single_amp = emp.compute_noisy_or_regimen_hazard(
        variants=[
            {"gene": "CCNE1", "consequence": "copy_number_gain", "copy_number": 8.5},
            {"gene": "TP53", "hgvs_p": "p.Y220C", "consequence": "missense_variant", "classification": "pathogenic"},
        ],
        seq_scores=[],
        drug_names=["lunresertib"],
        regimen_mode="monotherapy",
    )
    co_amp = emp.compute_noisy_or_regimen_hazard(
        variants=[
            {"gene": "CCNE1", "consequence": "copy_number_gain", "copy_number": 8.5},
            {"gene": "URI1", "consequence": "copy_number_gain", "copy_number": 8.2},
            {"gene": "POP4", "consequence": "copy_number_gain", "copy_number": 8.0},
            {"gene": "TP53", "hgvs_p": "p.Y220C", "consequence": "missense_variant", "classification": "pathogenic"},
        ],
        seq_scores=[],
        drug_names=["lunresertib"],
        regimen_mode="monotherapy",
    )
    assert single_amp["h_plus"] == pytest.approx(co_amp["h_plus"], abs=1e-6)
    assert single_amp["p_kill"] == pytest.approx(co_amp["p_kill"], abs=1e-6)


def test_six_clinical_archetypes_end_to_end_routing_and_trial_ranking() -> None:
    # 1a: Biallelic MBD4 + TP53 + PDGFRA VUS (Patient AK)
    res_1a = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "zygosity": "homozygous", "vaf": 0.92},
                    {"gene": "TP53", "hgvs_p": "p.R273H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.78},
                    {"gene": "PDGFRA", "hgvs_p": "p.S755P", "consequence": "missense_variant", "classification": "VUS", "vaf": 0.48},
                ],
            ),
            tier2_rna=Tier2TranscriptomicInput(z_FOLR1=2.1, z_TOP1=1.4, z_SLFN11=1.2, z_FAP=-0.3),
            tier3_kinetics=Tier3KineticsInput(kelim_k=0.87),
        )
    )
    assert res_1a.parp_falsification_gate.falsified is True
    assert "Gemcitabine + Carboplatin" in res_1a.ranked_drugs[0].drug_name
    assert "PDGFRA" not in (res_1a.ranked_drugs[0].statistical_receipts.get("sl_dosage_weights") or {})

    # 1b: Monoallelic heterozygous MBD4 carrier (no LOH) + TP53
    res_1b = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "zygosity": "heterozygous", "loh": False, "vaf": 0.47},
                    {"gene": "TP53", "hgvs_p": "p.R273H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.75},
                ],
            ),
        )
    )
    gem_1a = next(d for d in res_1a.ranked_drugs if "Gemcitabine + Carboplatin" in d.drug_name)
    gem_1b = next(d for d in res_1b.ranked_drugs if "Gemcitabine + Carboplatin" in d.drug_name)
    assert gem_1a.statistical_receipts["h_plus_v2"] > 2.5 * gem_1b.statistical_receipts["h_plus_v2"]
    assert gem_1b.statistical_receipts["sl_dosage_weights"]["MBD4"] == pytest.approx(0.25)

    # 2a: True biallelic BRCA1 frameshift + TP53
    res_2a = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=False,
                brca1_mut=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17", "consequence": "frameshift_variant", "zygosity": "homozygous", "loh": True, "vaf": 0.86},
                    {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.80},
                ],
            ),
        )
    )
    assert res_2a.parp_falsification_gate.falsified is False
    assert "Olaparib" in res_2a.ranked_drugs[0].drug_name

    # 2b: Polymorphic C-terminal BRCA2 p.K3326* + TP53 -> PARP falsified
    res_2b = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=False,
                brca2_mut=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "BRCA2", "hgvs_p": "p.K3326*", "consequence": "stop_gained", "zygosity": "heterozygous", "loh": False, "vaf": 0.49},
                    {"gene": "TP53", "hgvs_p": "p.R248Q", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.72},
                ],
            ),
        )
    )
    assert res_2b.parp_falsification_gate.falsified is True
    assert all("Olaparib" not in d.drug_name for d in res_2b.ranked_drugs[:5])

    # 3: CCNE1 + URI1 19q12 co-amplified + TP53 -> CDK2/PKMYT1 #1
    res_3 = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=True,
                ccne1_amp=True,
                ccne1_cn=8.5,
                tp53_mut=True,
                mutations=[
                    {"gene": "CCNE1", "consequence": "copy_number_gain", "copy_number": 8.5},
                    {"gene": "URI1", "consequence": "copy_number_gain", "copy_number": 8.2},
                    {"gene": "TP53", "hgvs_p": "p.Y220C", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.81},
                ],
            ),
            tier2_rna=Tier2TranscriptomicInput(z_CCNE1=2.4, z_E2F1=1.8, z_CHEK1=1.5),
        )
    )
    assert res_3.parp_falsification_gate.falsified is True
    assert "Lunresertib" in res_3.ranked_drugs[0].drug_name

    # 4: Post-PARP BRCA1 reading-frame reversion + TP53 -> PARP & Platinum blacklisted, ADC/ATR/WEE1 salvage
    res_4 = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=False,
                brca1_mut=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17", "hgvs_c": "c.68_69delAG", "consequence": "frameshift_variant", "vaf": 0.84},
                    {"gene": "BRCA1", "hgvs_p": "p.E23_V24delinsV", "hgvs_c": "c.70delC", "consequence": "inframe_deletion", "reversion": True, "restores_reading_frame": True, "vaf": 0.34},
                    {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.80},
                ],
            ),
            tier2_rna=Tier2TranscriptomicInput(z_CHEK1=1.6, z_CDH6=2.2, z_TOP1=1.3),
        )
    )
    assert res_4.parp_falsification_gate.status == "EVO2_READING_FRAME_REVERSION_DETECTED"
    assert res_4.parp_falsification_gate.falsified is True
    bl_names_4 = " | ".join(b["drug_name"] for b in res_4.blacklisted_drugs)
    assert "Olaparib" in bl_names_4
    assert "Gemcitabine + Carboplatin" in bl_names_4
    assert "Zenosertib" in res_4.ranked_drugs[0].drug_name
    assert any("Raludotatug deruxtecan" in d.drug_name for d in res_4.ranked_drugs[:5])
    emp = get_empirical_gene_drug_matrix()
    olap_rev = emp.compute_noisy_or_regimen_hazard(
        variants=[
            {"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17", "hgvs_c": "c.68_69delAG", "consequence": "frameshift_variant", "vaf": 0.84},
            {"gene": "BRCA1", "hgvs_p": "p.E23_V24delinsV", "hgvs_c": "c.70delC", "consequence": "inframe_deletion", "reversion": True, "restores_reading_frame": True, "vaf": 0.34},
            {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.80},
        ],
        seq_scores=[],
        drug_names=["olaparib"],
        regimen_mode="monotherapy",
    )
    assert olap_rev["h_plus"] == pytest.approx(0.0, abs=1e-6)
    assert olap_rev["p_kill"] == pytest.approx(0.0, abs=1e-6)
    assert isinstance(olap_rev["classified_alterations"], list)
    brca1_alts = [a for a in olap_rev["classified_alterations"] if a["gene"] == "BRCA1"]
    assert len(brca1_alts) >= 1
    assert all(a["verdict"] == "CIS_READING_FRAME_REVERSION_RESTORES_ORF" for a in brca1_alts)
    assert all(a["dosage_weight"] == 0.0 for a in brca1_alts)

    # Verify TherapyFitV4Response directly emits sae_next_hit_trajectory.v2_therapy_switch_hazards
    assert res_4.sae_next_hit_trajectory is not None
    v2_sw = res_4.sae_next_hit_trajectory["v2_therapy_switch_hazards"]
    assert v2_sw["artifact_sha256"] == ARTIFACT_LOCKS["stage2_multigene_kill_v2"]["canonical_payload_sha256"]
    assert v2_sw["ber_gem_carbo_combo"]["h_plus"] == pytest.approx(1.86867, abs=1e-4)
    assert v2_sw["reversion_wee1_adavosertib"]["h_plus"] == pytest.approx(0.45495, abs=1e-4)
    assert v2_sw["reversion_wee1_adavosertib"]["p_kill"] == pytest.approx(0.3508, abs=1e-4)


def test_defect2_small_n_and_offtarget_tool_probe_quarantine_v2() -> None:
    """Verify small-N un-replicated GDSC tool probes and unexpressed-target off-target probes are quarantined to 0.000."""
    payload = json.loads((_MODELS_DIR / "crispro_multigene_kill_v2.json").read_text(encoding="utf-8"))
    hazards = payload["bilateral_hazards"]
    audit = payload["orthogonal_tool_probe_quarantine_audit"]
    assert audit["quarantined_small_n_unreplicated_pairs"] >= 50000
    assert audit["quarantined_unexpressed_target_pairs"] >= 7000

    for alt_key, bad_drugs in [
        ("MBD4:LOF", ["telomeraseinhibitorix", "luminespib"]),
        ("RAD51D:LOF", ["bix02189", "belinostat", "bay613606", "ponatinib", "pazopanib"]),
        ("ATM:LOF", ["su11274"]),
        ("ERBB2:AMP", ["ibrutinib"]),
    ]:
        hm = hazards.get(alt_key, {})
        for bd in bad_drugs:
            dp = float(hm.get(bd, {}).get("delta_plus", 0.0))
            assert dp == 0.0, f"Off-target tool probe {bd} leaked on {alt_key} with delta_plus={dp}"

    # Validated biological anchors remain intact
    assert hazards["MBD4:LOF"]["azd6738"]["delta_plus"] > 1.10
    assert hazards["MBD4:LOF"]["gemcitabine"]["delta_plus"] > 1.05
    assert hazards["BRCA1:LOF"]["olaparib"]["delta_plus"] > 0.90
    assert hazards["ERBB2:AMP"]["afatinib"]["delta_plus"] > 1.10


def test_defect1_decircularized_door1_monotonic_pkill_and_dual_arid1a_pik3ca() -> None:
    """Verify composite_score is strictly monotonic with v2 P_kill on DNA-only profiles; ARID1A+PIK3CA no longer inflates Ceralasertib via circular v1 blend; BRCA1+TP53 leads with Olaparib on H+ and P_kill."""
    # Row 4: ARID1A p.Q1334* + PIK3CA p.E545K -> honest v2 Noisy-OR ranks Berzosertib #1;
    # Ceralasertib P_kill≈0.0482 and composite≈0.0488 (NOT circular 0.763 from v1 portable blend).
    res_arid_pik = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=True,
                arid1a_lof=True,
                pik3ca_mut=True,
                mutations=[
                    {"gene": "ARID1A", "hgvs_p": "p.Q1334*", "consequence": "stop_gained", "zygosity": "homozygous", "vaf": 0.82},
                    {"gene": "PIK3CA", "hgvs_p": "p.E545K", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.44},
                ],
            )
        )
    )
    top_4 = res_arid_pik.ranked_drugs[0]
    assert "Berzosertib" in top_4.drug_name
    assert top_4.statistical_receipts["h_plus_v2"] == pytest.approx(0.2058, abs=1e-2)
    assert top_4.statistical_receipts["p_kill_v2"] == pytest.approx(0.1769, abs=1e-2)
    assert top_4.composite_score == pytest.approx(float(top_4.statistical_receipts["p_kill_v2"]), abs=5e-3)
    cera_4 = next(d for d in res_arid_pik.ranked_drugs if d.drug_name.startswith("Ceralasertib"))
    assert cera_4.statistical_receipts["p_kill_v2"] == pytest.approx(0.0482, abs=1e-3)
    assert cera_4.composite_score == pytest.approx(0.0488, abs=1e-3)
    assert cera_4.composite_score < 0.10
    # DNA-only Door1: composite tracks P_kill (tiny bilinear residue allowed) and both rank descending
    pks = [float(d.statistical_receipts.get("p_kill_v2") or 0.0) for d in res_arid_pik.ranked_drugs[:5]]
    comps = [float(d.composite_score) for d in res_arid_pik.ranked_drugs[:5]]
    for pk, comp in zip(pks, comps):
        assert abs(comp - pk) < 5e-3
    assert comps == sorted(comps, reverse=True)
    assert pks == sorted(pks, reverse=True)

    # Row 2a: Biallelic BRCA1 p.E23Vfs*17 + TP53 p.R175H -> Olaparib / Niraparib leads on H+, P_kill, and composite_score
    res_2a = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=False,
                brca1_mut=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17", "consequence": "frameshift_variant", "zygosity": "homozygous", "loh": True, "vaf": 0.86},
                    {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.80},
                ],
            )
        )
    )
    top_2a = res_2a.ranked_drugs[0]
    assert "Olaparib / Niraparib" in top_2a.drug_name
    assert top_2a.statistical_receipts["h_plus_v2"] > 0.90
    assert top_2a.statistical_receipts["p_kill_v2"] > 0.58
    for other in res_2a.ranked_drugs[1:]:
        assert top_2a.statistical_receipts["h_plus_v2"] >= float(other.statistical_receipts.get("h_plus_v2") or 0.0)
        assert top_2a.statistical_receipts["p_kill_v2"] >= float(other.statistical_receipts.get("p_kill_v2") or 0.0)

    # Row 2b: Benign BRCA2 p.K3326* + TP53 -> APR-1051 composite_score matches ~0.276 P_kill (no 0.939 inflation)
    res_2b = score_therapy_fit_v4(
        TherapyFitV4Request(
            tier1_dna=Tier1GenomicInput(
                brca_wt=False,
                brca2_mut=True,
                tp53_mut=True,
                mutations=[
                    {"gene": "BRCA2", "hgvs_p": "p.K3326*", "consequence": "stop_gained", "zygosity": "heterozygous", "loh": False, "vaf": 0.49},
                    {"gene": "TP53", "hgvs_p": "p.R248Q", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.72},
                ],
            )
        )
    )
    apr_2b = next(d for d in res_2b.ranked_drugs if "APR-1051" in d.drug_name)
    assert apr_2b.composite_score < 0.35

    # Strict monotonicity between composite_score and p_kill_v2 across DNA-only profiles
    for label, resp in [("Row4_ARID1A_PIK3CA", res_arid_pik), ("Row2a_BRCA1", res_2a), ("Row2b_BRCA2_K3326X", res_2b)]:
        assessable = [d for d in resp.ranked_drugs if d.gate_status != "NOT_ASSESSABLE_MISSING_INPUT"]
        for i in range(len(assessable) - 1):
            pk_i = float(assessable[i].statistical_receipts.get("p_kill_v2") or 0.0)
            pk_j = float(assessable[i + 1].statistical_receipts.get("p_kill_v2") or 0.0)
            assert assessable[i].composite_score >= assessable[i + 1].composite_score, label
            assert pk_i >= pk_j - 1e-6, f"{label}: non-monotonic p_kill {assessable[i].drug_name}={pk_i} vs {assessable[i+1].drug_name}={pk_j}"


