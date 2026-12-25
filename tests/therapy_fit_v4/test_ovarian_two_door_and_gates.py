"""Therapy Fit v4 contract tests split out of the old monolith."""
from __future__ import annotations

import pytest

from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from tests.therapy_fit_v4.conftest import make_synth_hgsoc_pretx_req


def test_cut1_ceralasertib_monotherapy_before_gemcitabine_mbd4_tp53() -> None:
    """Cut #1: Ceralasertib monotherapy strictly ahead of Gemcitabine; Gem+Carb stays ranked_drugs[0]."""
    resp = score_therapy_fit_v4(make_synth_hgsoc_pretx_req())
    assert "Gemcitabine + Carboplatin" in resp.ranked_drugs[0].drug_name
    assert "platinum_component_weight" not in (resp.ranked_drugs[0].statistical_receipts or {})
    monos = resp.ranked_monotherapies
    cera_idx = next(i for i, d in enumerate(monos) if "Ceralasertib" in d.drug_name)
    gem_idx = next(i for i, d in enumerate(monos) if d.drug_name.lower() == "gemcitabine")
    assert cera_idx < gem_idx


def test_ayesha_day0_door1_ranking_and_parp_falsification() -> None:
    """Unrigged Door-1 rank: Gemcitabine + Carboplatin leads. No platinum h+ scaler."""
    req = TherapyFitV4Request(
        patient_id="SYNTH_HGSOC_PRETX",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mbd4_lof=True,
            mbd4_hgvs_c="c.1293delA",
            tp53_mut=True,
            tp53_variant="p.R273H",
            brca_wt=True,
            hrd_score=22.0,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="pre_treatment",
            z_FAP=-0.6,
            z_CXCL10=0.9,
            mfap4_expr=0.2,
        ),
        tier3_kinetics=Tier3KineticsInput(
            ca125_baseline=2842.0,
            kelim_k=0.87,
            kelim_category="unfavorable",
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_1_DDR_REPLICATION_STRESS"
    assert len(resp.ranked_drugs) >= 2
    assert "Gemcitabine + Carboplatin" in resp.ranked_drugs[0].drug_name
    gem = resp.ranked_drugs[0]
    assert "platinum_component_weight" not in (gem.statistical_receipts or {})
    assert gem.statistical_receipts.get("platinum_combo_gamma_suppressed") is not True
    cera = next(d for d in resp.ranked_drugs if "Ceralasertib" in d.drug_name)
    assert gem.composite_score >= cera.composite_score
    monos = resp.ranked_monotherapies
    assert any("Ceralasertib" in d.drug_name for d in monos)
    assert any(d.drug_name.lower() == "gemcitabine" for d in monos)
    cera_idx = next(i for i, d in enumerate(monos) if "Ceralasertib" in d.drug_name)
    gem_idx = next(i for i, d in enumerate(monos) if d.drug_name.lower() == "gemcitabine")
    assert cera_idx < gem_idx, "Ceralasertib monotherapy must rank ahead of Gemcitabine monotherapy"

    # PARP1 Falsification Gate check
    assert resp.parp_falsification_gate is not None
    assert resp.parp_falsification_gate.falsified is True
    assert resp.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"
    gate = resp.parp_falsification_gate
    assert gate.s3_oof_auroc_n98 == pytest.approx(0.7285)
    assert gate.clinical_plus_s3_oof_auroc_n98 == pytest.approx(0.7442)
    assert gate.gdsc2_mbd4_status == "UNTESTABLE_IN_GDSC2"
    assert gate.parp1_mwu_p == pytest.approx(0.0582)
    raw_gate = gate.model_dump()
    assert "0.887" not in str(raw_gate)
    assert "0.401" not in str(raw_gate)
    assert "0.605" not in str(raw_gate)
    assert any("Olaparib" in b["drug_name"] for b in resp.blacklisted_drugs)


def test_ayesha_parp_rescue_by_s3_and_parp1_rna() -> None:
    """PARP rescue via S3 DNA > 0.075 or (HRD≥42 and PARP1 RNA z≥1.0). HRD 22 + PARP1 RNA alone stays GENOTYPE_FALSIFIED."""
    req_s3 = TherapyFitV4Request(
        patient_id="AK_S3",
        cancer_type="hgsoc",
        tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True, s3_score=0.112),
    )
    resp_s3 = score_therapy_fit_v4(req_s3)
    assert resp_s3.parp_falsification_gate is not None
    assert resp_s3.parp_falsification_gate.falsified is False
    assert resp_s3.parp_falsification_gate.status == "RESCUED_BY_S3_DNA"
    assert any("Olaparib" in d.drug_name for d in resp_s3.ranked_drugs)
    assert resp_s3.ranked_drugs[0].drug_name.startswith("Gemcitabine")
    assert resp_s3.ranked_drugs[1].drug_name.startswith("Ceralasertib")

    req_rna = TherapyFitV4Request(
        patient_id="SYNTH_HGSOC_PARP1_RNA_ONLY",
        cancer_type="hgsoc",
        tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True, hrd_score=22.0),
        tier2_rna=Tier2TranscriptomicInput(parp1_rna_z=1.45),
    )
    resp_rna = score_therapy_fit_v4(req_rna)
    assert resp_rna.parp_falsification_gate is not None
    assert resp_rna.parp_falsification_gate.falsified is True
    assert resp_rna.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"
    assert "genomic HRD" in (resp_rna.parp_falsification_gate.reason or "")

    req_hrd_rna = TherapyFitV4Request(
        patient_id="SYNTH_HGSOC_HRD_PARP1_RNA",
        cancer_type="hgsoc",
        tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True, hrd_score=58.0),
        tier2_rna=Tier2TranscriptomicInput(parp1_rna_z=1.45),
    )
    resp_hrd_rna = score_therapy_fit_v4(req_hrd_rna)
    assert resp_hrd_rna.parp_falsification_gate is not None
    assert resp_hrd_rna.parp_falsification_gate.falsified is False
    assert resp_hrd_rna.parp_falsification_gate.status == "RESCUED_BY_PARP1_RNA"


def test_parp_benign_brca2_k3326ter_stays_genotype_falsified_despite_parp1_rna() -> None:
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="SYNTH_BRCA2_K3326_PARP1_RNA",
            cancer_type="hgsoc",
            tier1_dna=Tier1GenomicInput(
                mbd4_lof=True,
                tp53_mut=True,
                brca_wt=True,
                hrd_score=22.0,
                mutations=[
                    {
                        "gene": "BRCA2",
                        "hgvs_p": "p.K3326Ter",
                        "classification": "benign",
                        "zygosity": "heterozygous",
                        "loh": False,
                    }
                ],
            ),
            tier2_rna=Tier2TranscriptomicInput(parp1_rna_z=1.45),
        )
    )
    assert resp.parp_falsification_gate is not None
    assert resp.parp_falsification_gate.falsified is True
    assert resp.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"


def test_parp_brca1_heterozygous_no_loh_stays_genotype_falsified() -> None:
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="SYNTH_BRCA1_HET_PARP1_RNA",
            cancer_type="hgsoc",
            tier1_dna=Tier1GenomicInput(
                mbd4_lof=True,
                tp53_mut=True,
                brca_wt=True,
                hrd_score=22.0,
                mutations=[
                    {
                        "gene": "BRCA1",
                        "hgvs_p": "p.C61G",
                        "classification": "pathogenic",
                        "zygosity": "heterozygous",
                        "loh": False,
                        "origin": "germline",
                    }
                ],
            ),
            tier2_rna=Tier2TranscriptomicInput(parp1_rna_z=1.45),
        )
    )
    assert resp.parp_falsification_gate is not None
    assert resp.parp_falsification_gate.falsified is True
    assert resp.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"


def test_parp_palb2_heterozygous_no_loh_stays_genotype_falsified() -> None:
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="SYNTH_PALB2_HET_PARP1_RNA",
            cancer_type="hgsoc",
            tier1_dna=Tier1GenomicInput(
                mbd4_lof=True,
                tp53_mut=True,
                brca_wt=True,
                hrd_score=22.0,
                mutations=[
                    {
                        "gene": "PALB2",
                        "hgvs_p": "p.Q988X",
                        "classification": "pathogenic",
                        "zygosity": "heterozygous",
                        "loh": False,
                        "origin": "germline",
                    }
                ],
            ),
            tier2_rna=Tier2TranscriptomicInput(parp1_rna_z=1.45),
        )
    )
    assert resp.parp_falsification_gate is not None
    assert resp.parp_falsification_gate.falsified is True
    assert resp.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"


def test_door0_remission_proxy_and_full_post_ddr() -> None:
    """Seam 2: proxy post_DDR cut vs full-scale EOC136/EOC372 remission; post_DDR=0.30 routes to Door 1."""
    from api.services.therapy_fit_v4.two_door_arbiter import DDR_CUT
    from api.services.therapy_fit_v4.vector_and_parp_gates import FULL_POST_DDR_CUT

    assert DDR_CUT == pytest.approx(0.05212375)
    assert FULL_POST_DDR_CUT == pytest.approx(0.22866)

    door0_proxy = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="DOOR0_REMISSION",
            cancer_type="ovarian",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mutations=[{"gene": "TP53", "hgvs_p": "p.R175H"}]),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact",
                post_H_clean=0.05,
                post_S_sen=0.05,
                post_DDR_proxy_4=0.01,
                post_BCL2A1_z=0.0,
                delta_MCL1_z=0.0,
                post_EMT_z=0.0,
            ),
            tier3_kinetics=Tier3KineticsInput(post_ca125_nadir=12.0),
        )
    )
    assert door0_proxy.active_door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE"
    assert door0_proxy.two_door_arbiter_receipt["cutpoints"]["post_DDR"] == pytest.approx(0.05212375)
    assert door0_proxy.two_door_arbiter_receipt["cutpoints"]["post_DDR_scale"] == "proxy_4"

    for patient_id, post_ddr in (("EOC136", 0.1791), ("EOC372", 0.1647)):
        door0 = score_therapy_fit_v4(
            TherapyFitV4Request(
                patient_id=patient_id,
                cancer_type="ovarian",
                stage="IVB",
                tier1_dna=Tier1GenomicInput(mutations=[{"gene": "TP53", "hgvs_p": "p.R175H"}]),
                tier2_rna=Tier2TranscriptomicInput(
                    timepoint="post_nact",
                    post_H_clean=0.05,
                    post_S_sen=0.05,
                    post_DDR=post_ddr,
                    post_BCL2A1_z=0.0,
                    delta_MCL1_z=0.0,
                    post_EMT_z=0.0,
                ),
                tier3_kinetics=Tier3KineticsInput(post_ca125_nadir=12.0),
            )
        )
        assert door0.active_door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE"
        assert post_ddr < FULL_POST_DDR_CUT
        assert door0.two_door_arbiter_receipt["cutpoints"]["post_DDR"] == pytest.approx(FULL_POST_DDR_CUT)
        assert door0.two_door_arbiter_receipt["cutpoints"]["post_DDR_scale"] == "full_panel"

    door1 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="DOOR1_POST_DDR_ABOVE_CUT",
            cancer_type="ovarian",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mutations=[{"gene": "TP53", "hgvs_p": "p.R175H"}]),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact",
                post_H_clean=0.05,
                post_S_sen=0.05,
                post_DDR=0.30,
                post_BCL2A1_z=0.0,
                delta_MCL1_z=0.0,
                post_EMT_z=0.0,
            ),
            tier3_kinetics=Tier3KineticsInput(post_ca125_nadir=12.0),
        )
    )
    assert door1.active_door == "DOOR_1_DDR_REPLICATION_STRESS"


def test_ayesha_post_nact_door2_senolytic_switch() -> None:
    """Assert Post-NACT Door 2 enforces NOT_ASSESSABLE_MISSING_INPUT without target RNA z-scores and ranks all 8 AUTHORIZED_DOOR2 drugs when Tier-2 z-scores are supplied."""
    # 1. Missing Door-2 target gene z-scores -> strict NOT_ASSESSABLE_MISSING_INPUT
    req_missing = TherapyFitV4Request(
        patient_id="AK_POST_NACT_MISSING_Z",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mbd4_lof=True,
            mbd4_hgvs_c="c.1293delA",
            tp53_mut=True,
            brca_wt=True,
            hrd_score=22.0,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=3.3602410192058887,
            post_S_sen=4.1663709675362295,
            post_DDR=0.035789058341352986,
        ),
    )
    resp_missing = score_therapy_fit_v4(req_missing)
    assert resp_missing.active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert len(resp_missing.ranked_drugs) == 0
    assert not resp_missing.bedside_clinical_drugs
    assert len(resp_missing.not_assessable_drugs) == 8
    assert not any("NOT_ASSESSABLE" in str(b.get("status")) for b in resp_missing.blacklisted_drugs)
    for d in resp_missing.not_assessable_drugs:
        assert d.gate_status == "NOT_ASSESSABLE_MISSING_INPUT"
        assert d.composite_score == 0.0
        assert "NOT_ASSESSABLE_MISSING_INPUT" in (d.statistical_receipts.get("warnings") or [])

    # 2. Explicit Tier-2 gene z-scores supplied -> full Pillar E v14/v12 molecular ranking
    req = TherapyFitV4Request(
        patient_id="AK_POST_NACT",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mbd4_lof=True,
            mbd4_hgvs_c="c.1293delA",
            tp53_mut=True,
            brca_wt=True,
            hrd_score=22.0,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=3.3602410192058887,
            post_S_sen=4.1663709675362295,
            post_DDR=0.035789058341352986,
            post_BCL2A1_z=-0.18181484127915193,
            delta_MCL1_z=1.7373046656403557,
            post_EMT_z=0.44326565209960356,
            z_BCL2L1=1.80,
            z_PMAIP1=1.40,
            z_MCL1=-0.80,
            z_VDR=0.80,
            z_RXRA=0.60,
            z_EPHA2=0.50,
            z_SRC=0.50,
            z_FERMT2=0.50,
            z_PTK2=0.50,
            z_RICTOR=0.40,
            z_TUBB3=0.40,
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert len(resp.ranked_drugs) == 9
    assert all(d.gate_status == "DOOR_2_TARGET_PERSONALIZED" and d.composite_score > 0.0 for d in resp.ranked_drugs)

    names = [d.drug_name for d in resp.ranked_drugs]
    assert any("ABT-737" in n for n in names)
    assert any("Navitoclax" in n for n in names)
    assert any("WEHI-539" in n for n in names)
    assert any("Dasatinib" in n for n in names)
    assert any("Paricalcitol" in n for n in names)
    assert any("WYE-125132" in n for n in names)
    assert any("Everolimus" in n for n in names)
    assert not any("TW-37" in n for n in names)
    assert not any("Vismodegib" in n for n in names)

    abt = next(d for d in resp.ranked_drugs if d.drug_name == "ABT-737")
    assert abt.statistical_receipts["family1_35drug_bh_q"] == pytest.approx(0.0402)
    assert abt.statistical_receipts["fdr_pass_prespecified"] is True
    das = next(d for d in resp.ranked_drugs if d.drug_name == "Dasatinib")
    assert das.statistical_receipts["family1_35drug_bh_q"] == pytest.approx(0.242)
    assert das.statistical_receipts["fdr_pass_prespecified"] is False

    for i in range(len(resp.ranked_drugs) - 1):
        assert resp.ranked_drugs[i].composite_score >= resp.ranked_drugs[i + 1].composite_score

    tw37 = next(b for b in resp.blacklisted_drugs if "TW-37" in b.get("drug_name", ""))
    assert tw37["admissible"] is False
    assert tw37["pooled_consensus_n42_door2b_rho"] == pytest.approx(-0.37185, abs=1e-4)
    blacklisted_names = {b["drug_name"] for b in resp.blacklisted_drugs}
    assert {"Vismodegib", "Venetoclax", "Vorinostat", "Atorvastatin", "Olaparib"} <= blacklisted_names


def test_icon7_bevacizumab_gate_kills_plus_minus_hedge() -> None:
    """Clean ICON7 (N=380) multivariable PFS rule: missing S_sen/H_clean returns NOT_ASSESSABLE_MISSING_INPUT; measured low S_sen/H_clean returns ADD_BEVACIZUMAB."""
    ak_missing = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="AK_NO_HS",
            cancer_type="hgsoc",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True, hrd_score=22.0),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment", z_FAP=-0.6, z_CXCL10=0.9),
            tier3_kinetics=Tier3KineticsInput(ca125_baseline=2842.0, kelim_k=0.87, kelim_category="unfavorable"),
        )
    )
    assert all("± Bevacizumab" not in d.drug_name for d in ak_missing.ranked_drugs)
    assert ak_missing.pan_cancer_routing["bevacizumab_add_on_gate"]["decision"] == "NOT_ASSESSABLE_MISSING_INPUT"
    assert ak_missing.pan_cancer_routing["bevacizumab_add_on_gate"]["status"] == "NOT_ASSESSABLE_MISSING_INPUT"

    ak = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="SYNTH_HGSOC_PRETX",
            cancer_type="hgsoc",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, tp53_variant="p.R273H", brca_wt=True, hrd_score=22.0),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                post_S_sen=-0.35,
                post_H_clean=-0.45,
                z_FAP=-0.6,
                z_CXCL10=0.9,
            ),
            tier3_kinetics=Tier3KineticsInput(ca125_baseline=2842.0, kelim_k=0.87, kelim_category="unfavorable"),
        )
    )
    assert all("± Bevacizumab" not in d.drug_name for d in ak.ranked_drugs)
    assert ak.ranked_drugs[0].drug_name == "Gemcitabine + Carboplatin + Bevacizumab"
    gem_bev = ak.ranked_drugs[0]
    assert gem_bev.statistical_receipts.get("platinum_combo_gamma_suppressed") is not True
    ak_gate = ak.pan_cancer_routing["bevacizumab_add_on_gate"]
    assert ak_gate["decision"] == "ADD_BEVACIZUMAB"
    assert ak_gate["molecular_threshold_policy"]["or_high_risk_clinical_in_molecular_rule"] is False
    assert ak_gate["molecular_threshold_policy"]["external_gse165897_cutpoint"] == pytest.approx(1.0165, abs=1e-4)
    assert gem_bev.statistical_receipts["icon7_s_sen_x_bev_pfs_hr_adj"] == pytest.approx(1.5813, rel=1e-4)
    assert gem_bev.statistical_receipts["icon7_s_sen_x_bev_pfs_p_adj"] == pytest.approx(0.00108, rel=1e-4)
    assert gem_bev.statistical_receipts["icon7_h_clean_x_bev_pfs_hr_adj"] == pytest.approx(1.4132, rel=1e-4)
    assert gem_bev.statistical_receipts["icon7_std_risk_s_sen_low_pfs_hr"] == pytest.approx(0.5365, rel=1e-4)
    assert gem_bev.statistical_receipts["icon7_high_risk_s_sen_low_pfs_hr"] == pytest.approx(0.4124, rel=1e-4)
    assert gem_bev.statistical_receipts["icon7_high_risk_h_clean_low_os_hr"] == pytest.approx(0.3818, rel=1e-4)
    assert "icon7_add_bev_os_hr" not in gem_bev.statistical_receipts

    low_risk = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="OV_LOW_RISK_IMMUNO",
            cancer_type="ovarian_hgsoc",
            stage="IIIA",
            tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, mutations=[{"gene": "MBD4"}, {"gene": "TP53"}]),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                z_proliferation_106=-0.40,
                z_CXCL10=1.25,
                z_FAP=-0.65,
            ),
            tier3_kinetics=Tier3KineticsInput(kelim_k=1.25, kelim_category="favorable", ca125_baseline=220.0),
        )
    )
    assert low_risk.pan_cancer_routing["bevacizumab_add_on_gate"]["decision"] == "WITHHOLD_BEVACIZUMAB"
    gem_drug = next(d for d in low_risk.ranked_drugs if "Gemcitabine + Carboplatin" in d.drug_name)
    assert "Bevacizumab Withheld" in gem_drug.drug_name

    # Immunoreactive TCGA/Tothill subtype overrides even high-risk Stage IVB, foregrounds multivariable PFS interactions,
    # and explicitly records that overall-cohort OS interaction is NULL after controlling for high_risk_clinical.
    immuno_cluster = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="OV_ICON7_IMMUNOREACTIVE_HIGH_RISK",
            cancer_type="hgsoc",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True, hrd_score=22.0),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                tcga_subtype="immunoreactive",
                z_proliferation_106=0.80,
                angio_vegf_index=0.60,
            ),
            tier3_kinetics=Tier3KineticsInput(ca125_baseline=1800.0, kelim_k=0.85, kelim_category="unfavorable"),
        )
    )
    bev_gate = immuno_cluster.pan_cancer_routing["bevacizumab_add_on_gate"]
    assert bev_gate["decision"] == "WITHHOLD_BEVACIZUMAB"
    assert bev_gate["is_immunoreactive"] is True
    assert bev_gate["immunoreactive_branch_source"] == "tcga_tothill_cluster"
    assert bev_gate["derivation_status"] == "ICON7_MULTIVARIABLE_PFS_UNTUNED_MEDIAN_AND_EXTERNAL_GSE165897"
    assert bev_gate["angio_vegf_index_interaction_status"] == "EMPIRICALLY_NULL_REMOVED_FROM_RULE"
    assert "angio_vegf_index" not in bev_gate
    cont = bev_gate["prespecified_continuous_interactions"]
    assert cont["s_sen_x_bevacizumab_pfs"]["hr_interaction_adj_high_risk_clinical"] == pytest.approx(1.5813, abs=1e-4)
    assert cont["s_sen_x_bevacizumab_pfs"]["p_interaction_adj_high_risk_clinical"] == pytest.approx(0.00108, abs=1e-5)
    assert cont["h_clean_x_bevacizumab_pfs"]["hr_interaction_adj_high_risk_clinical"] == pytest.approx(1.4132, abs=1e-4)
    assert cont["h_clean_x_bevacizumab_pfs"]["p_interaction_adj_high_risk_clinical"] == pytest.approx(0.00822, abs=1e-5)
    strat = bev_gate["stratified_clinical_risk_pfs_os"]
    assert strat["standard_risk_n253"]["s_sen_le_median_pfs_hr"] == pytest.approx(0.5365, abs=1e-4)
    assert strat["standard_risk_n253"]["s_sen_pfs_p_interaction"] == pytest.approx(0.0358, abs=1e-4)
    assert strat["high_risk_n127"]["s_sen_le_median_pfs_hr"] == pytest.approx(0.4124, abs=1e-4)
    assert strat["high_risk_n127"]["h_clean_le_median_pfs_hr"] == pytest.approx(0.4086, abs=1e-4)
    assert strat["high_risk_n127"]["h_clean_le_median_os_hr"] == pytest.approx(0.3818, abs=1e-4)
    assert bev_gate["multivariable_confounder_audit"]["s_sen_x_bev_os_adj_high_risk"]["status"] == "NULL"
    assert bev_gate["multivariable_confounder_audit"]["h_clean_x_bev_os_adj_high_risk"]["status"] == "NULL"

    # Falsification lock: Stage IV high-risk + high Angio_VEGF_Index CANNOT override Door-2 high S_sen (>0.00 median).
    angio_high_ssen = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="OV_STAGE4_HIGH_SSEN_HIGH_ANGIO",
            cancer_type="hgsoc",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                post_S_sen=0.35,
                post_H_clean=0.25,
                angio_vegf_index=1.50,
            ),
            tier3_kinetics=Tier3KineticsInput(kelim_k=0.80, kelim_category="unfavorable", ca125_baseline=2200.0),
        )
    )
    assert angio_high_ssen.pan_cancer_routing["bevacizumab_add_on_gate"]["decision"] == "WITHHOLD_BEVACIZUMAB"
    assert angio_high_ssen.pan_cancer_routing["bevacizumab_add_on_gate"]["high_risk_clinical"] is True
    assert angio_high_ssen.pan_cancer_routing["bevacizumab_add_on_gate"]["door2_hibernation_high"] is True


def test_post_platinum_unmeasured_rna_keeps_both_doors_visible() -> None:
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="AK_POST_PLAT_NO_RNA",
            cancer_type="hgsoc",
            tier1_dna=Tier1GenomicInput(
                brca_wt=True,
                tp53_mut=True,
                mbd4_lof=True,
                mutations=[
                    {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "zygosity": "homozygous"},
                    {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic"},
                ],
            ),
            tier3_kinetics=Tier3KineticsInput(prior_platinum_cycles=4),
        )
    )
    assert resp.active_door == "DOOR_1_DDR_REPLICATION_STRESS"
    assert "Default / pre-treatment" not in (resp.door_rationale or "")
    receipt = resp.two_door_arbiter_receipt or {}
    assert receipt.get("door2_persister_status") == "UNMEASURED_POST_PLATINUM_90PCT_PRIOR"
    hammer = resp.hammer_and_anvil_protocol or {}
    assert hammer.get("door2_persister_status") == "UNMEASURED_POST_PLATINUM_90PCT_PRIOR"
    phase_b = hammer.get("phase_b_anvil_persister_sweep") or {}
    assert phase_b.get("nct") == "NCT06964009"
    assert phase_b.get("status") == "AWAITING_POST_CYCLE4_RNA"
    assert "post_cycle4_rna_H_clean_S_sen" in (phase_b.get("execution_gates") or [])
    assert phase_b.get("require_platelet_recovery_post_nadir") is True
    assert resp.ranked_drugs
    assert resp.patient_8d_vector["d2_hibernation_sen"] == pytest.approx(0.0, abs=1e-6)

