"""Verification suite for SHA-locked `adc_and_ras_two_door_empirical_v1.json` (OLS stromal SLFN11, GDSC2 3-Gate ADC, and 485-patient CRC 1L/2L+ partition)."""
from __future__ import annotations

from pathlib import Path

import pytest

from api.ml.crispro_unified_ml import ARTIFACT_LOCKS, get_crispro_unified_ml
from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.engine import compute_v14_orthogonal_subgates
from api.services.trials.moa_609_ranker import (
    SIGNED_AXIS_ORDER,
    clear_trials_cache,
    rank_trials_609_signed8d,
)


def test_adc_and_ras_empirical_artifact_sha_lock_and_485_partition() -> None:
    ml = get_crispro_unified_ml()
    locks = ml.verify_artifact_locks()
    assert (
        locks["adc_and_ras_two_door_empirical_v1"]
        == ARTIFACT_LOCKS["stage2d_adc_and_ras_two_door_empirical_v1"]["sha256"]
    )
    payload = ml.adc_ras_empirical_v1
    assert (
        payload["canonical_payload_sha256"]
        == ARTIFACT_LOCKS["stage2d_adc_and_ras_two_door_empirical_v1"]["canonical_payload_sha256"]
    )

    # Verify OLS Stromal-Residualization Models (N=483 CRC & N=510 LUAD)
    ols_crc = payload["stromal_residualization_ols"]["crc_tcga_n483"]
    assert ols_crc["full_model_fap_tgfb1_imm"]["r_squared"] == pytest.approx(0.4734, abs=1e-4)
    assert ols_crc["two_var_fap_tgfb1_only"]["r_squared"] == pytest.approx(0.4285, abs=1e-4)
    assert ols_crc["chr20q12_top1_cna_dosage_shift"]["cms2_chr20q12_gain_counts"] == "65/65"
    assert ols_crc["chr20q12_top1_cna_dosage_shift"]["cms2_chr20q12_gain_rate"] == pytest.approx(1.0)
    assert ols_crc["g2_epithelial_top1_reclassification"]["residualized_unobstructed_n"] == 62
    assert ols_crc["g2_epithelial_top1_reclassification"]["residualized_stromal_excluded_n"] == 44

    # Verify GDSC2 (N=966) Payload & Co-Mutation Effect Sizes
    gdsc2 = payload["gdsc2_payload_and_allele_matrix"]
    assert gdsc2["top1_payload_correlations_n966"]["Camptothecin"]["spearman_rho"] == pytest.approx(-0.3714, abs=1e-4)
    assert gdsc2["within_kras_comutation_modifiers"]["KRAS_plus_PIK3CA"]["bowel_Selumetinib_delta_ln_ic50"] == pytest.approx(1.355, abs=1e-3)
    assert gdsc2["within_kras_comutation_modifiers"]["KRAS_plus_PIK3CA"]["bowel_AZD6738_ATR_delta_ln_ic50"] == pytest.approx(-0.790, abs=1e-3)

    # Verify 21-row 485-patient 1L/2L+ CRC Partition sums exactly to 485/485
    part = payload["crc_485_1l_2l_partition"]
    s1 = part["partition_1l_summary"]
    assert (
        s1["MSI_H_POLE_IO_1L"]
        + s1["MSS_Gate2_Hot_STC1010_NCT06934538_1L"]
        + s1["MSS_Gate2_Cold_RAS_Daraxonrasib_NCT06445062_1L"]
        + s1["MSS_Gate2_Cold_BRAF_V600E_BEACON_Encorafenib_Cetuximab_1L_2L"]
        + s1["MSS_Gate2_Cold_Other_Chemo_Bev_1L"]
        + s1["MSS_Gate2_Cold_Triple_WT_PRIME_Panitumumab_FOLFOX_1L"]
        == 485
    )
    rows_21 = part["partition_21_rows"]
    assert len(rows_21) == 21
    assert sum(int(r["n_patients"]) for r in rows_21) == 485


def test_patient_ak_folr1_top1_beats_mirvetuximab_in_v14_and_609_ranker() -> None:
    """Patient AK (FOLR1+, taxane-refractory ABCB1/TUBB3 high, TOP1/SLFN11 high) ranks Sofetabart (FOLR1-TOP1) far above Mirvetuximab (FOLR1-DM4)."""
    clear_trials_cache()
    t1 = Tier1GenomicInput(
        brca_wt=True,
        tp53_mut=True,
        mutations=[
            {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "zygosity": "homozygous", "vaf": 0.92},
            {"gene": "TP53", "hgvs_p": "p.R273H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.78},
        ],
    )
    t2 = Tier2TranscriptomicInput(
        z_FOLR1=2.10,
        z_TOP1=1.40,
        z_SLFN11=1.20,
        z_ABCB1=1.85,
        z_TUBB3=1.40,
        z_FAP=-0.30,
    )
    t3 = Tier3KineticsInput(kelim_k=0.87)
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="AK_TAXANE_REFRACTORY_FOLR1",
            cancer_type="hgsoc",
            stage="IVB",
            tier1_dna=t1,
            tier2_rna=t2,
            tier3_kinetics=t3,
        )
    )
    sof = next(d for d in resp.ranked_drugs if "Sofetabart mipitecan" in d.drug_name)
    mirv = next(d for d in resp.ranked_drugs if "Mirvetuximab soravtansine" in d.drug_name)
    assert sof.composite_score > mirv.composite_score + 0.25
    assert sof.rank < mirv.rank
    assert sof.statistical_receipts["adc_3gate_operator"]["gate2_payload_differential"] > 0.30
    assert mirv.statistical_receipts["adc_3gate_operator"]["gate2_payload_differential"] < -0.30

    # Verify in 609-trial ranker that FOLR1-TOP1 ADC trials outrank FOLR1-DM4 (Mirvetuximab) trials
    sg = compute_v14_orthogonal_subgates(t1, t2, t3, ber_active=True)
    ranked_609 = rank_trials_609_signed8d(
        resp.patient_8d_vector,
        top_k=609,
        disease="ovarian",
        v14_subgates=sg,
        parp_falsified=True,
    )["ranked"]
    by_nct = {r["nct_id"]: r for r in ranked_609}
    assert "NCT07213804" in by_nct  # Sofetabart Mipitecan (LY4170156) FOLR1-TOP1
    assert "NCT05579366" in by_nct  # Rinatabart Sesutecan (PRO1184) FOLR1-TOP1
    mirv_trials = [
        r for r in ranked_609 if "ADC_Gate2_DM4_Bomb" in (r.get("matched_targeted_drivers") or [])
    ]
    assert mirv_trials, "Expected at least one FOLR1-DM4 trial in active 609 registry"
    best_mirv_score = max(r["match_score"] for r in mirv_trials)
    assert by_nct["NCT07213804"]["match_score"] > best_mirv_score + 0.35
    assert by_nct["NCT05579366"]["match_score"] > best_mirv_score + 0.35


def test_stromal_residualization_unmasks_epithelial_slfn11_and_1l_2l_crc_routing() -> None:
    """Verify stromal-residualized SLFN11 math and 1L/2L+ MSS CRC routing across STC-1010, Daraxonrasib, PRIME, BEACON, APR-1051, and AZD6738."""
    # High stromal FAP (+2.0) inflates bulk z_SLFN11 (+0.50); CRC OLS residualization applies on CRC lineage (non-CRC stays unadjusted)
    sg_unadjusted = compute_v14_orthogonal_subgates(
        Tier1GenomicInput(),
        Tier2TranscriptomicInput(z_SLFN11=0.50, z_FAP=2.00, z_TOP1=-0.20),
        Tier3KineticsInput(),
    )
    assert sg_unadjusted["z_SLFN11_resid"] == pytest.approx(0.50, abs=1e-3)
    assert sg_unadjusted["slfn11_ols_model"] == "lineage_ols_unavailable"

    sg_stromal = compute_v14_orthogonal_subgates(
        Tier1GenomicInput(),
        Tier2TranscriptomicInput(
            z_SLFN11=0.50,
            z_FAP=2.00,
            z_TOP1=-0.20,
            pillar_e_molecular={"CRC_LINEAGE": 1.0},
        ),
        Tier3KineticsInput(),
        cancer_type="crc",
    )
    assert sg_stromal["z_SLFN11_resid"] == pytest.approx(0.50 - (-0.0307 + 0.3698 * 2.00), abs=1e-3)
    assert sg_stromal["z_SLFN11_resid"] < 0.0

    # 1L Gate-2 Cold RAS + TP53 + PIK3CA -> 1L Daraxonrasib #1, 2L+ APR-1051 & AZD6738 surfaced, Anti-EGFR blacklisted
    resp_ras_comut = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_COLD_KRAS_TP53_PIK3CA",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(
                kras_mut=True,
                kras_variant="G12D",
                tp53_mut=True,
                pik3ca_mut=True,
                msi_status="MSS",
            ),
            tier2_rna=Tier2TranscriptomicInput(hobit_gnly_score=-0.85),
        )
    )
    assert "Daraxonrasib" in resp_ras_comut.ranked_drugs[0].drug_name
    part_info = resp_ras_comut.pan_cancer_routing["crc_485_1l_2l_partition"]
    assert part_info["kras_pik3ca_atr_rescue_eligible"] is True
    assert part_info["kras_tp53_wee1_apr1051_eligible"] is True
    assert any("APR-1051" in opt for opt in part_info["line_2l_plus_options"])
    assert any("Ceralasertib" in opt for opt in part_info["line_2l_plus_options"])
    assert any("Anti-EGFR" in b["drug_name"] and b.get("gate_multiplier") == 0.0 for b in resp_ras_comut.blacklisted_drugs)

    # 1L Gate-2 Cold Triple-WT -> PRIME (FOLFOX + Panitumumab / Cetuximab) #1
    resp_prime = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_COLD_TRIPLE_WT",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(kras_mut=False, nras_mut=False, braf_mut=False, msi_status="MSS"),
            tier2_rna=Tier2TranscriptomicInput(hobit_gnly_score=-0.65),
        )
    )
    assert "PRIME" in resp_prime.ranked_drugs[0].drug_name
    assert resp_prime.ranked_drugs[0].statistical_receipts["crc_gate_lane"] == "GATE_2_TRIPLE_WT_PRIME"

    # 1L Gate-2 Cold BRAF V600E -> BEACON / BREAKWATER #1
    resp_beacon = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_COLD_BRAF_V600E",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(
                braf_mut=True,
                mutations=[{"gene": "BRAF", "hgvs_p": "p.V600E"}],
                msi_status="MSS",
            ),
            tier2_rna=Tier2TranscriptomicInput(hobit_gnly_score=-0.75),
        )
    )
    assert "BEACON" in resp_beacon.ranked_drugs[0].drug_name
    assert resp_beacon.ranked_drugs[0].statistical_receipts["crc_gate_lane"] == "GATE_2_BRAF_BEACON"


def test_real_depmap_gdsc2_689_lines_and_ovarian_3gate_adc_vs_wetlab_ic50() -> None:
    """Run compute_v14_orthogonal_subgates and score_therapy_fit_v4 on real DepMap+GDSC2 cell lines (N=690) and verify exact correlations and ovarian ADC inversions against wet-lab LN_IC50."""
    import numpy as np
    import pandas as pd
    from scipy import stats

    omics_path = Path("/Users/fahadkiani/Desktop/development/crispr-assistant-main/OmicsExpression.parquet")
    models_path = Path("/Users/fahadkiani/Desktop/development/crispr-assistant-main/data/depmap/Model.csv")
    gdsc2_path = Path("/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/.cache/gdsc/gdsc2.parquet")
    if not (omics_path.exists() and models_path.exists() and gdsc2_path.exists()):
        pytest.skip("Real DepMap/GDSC2 parquet files not present in this checkout")

    gene_cols = {
        "ABCB1": "ABCB1 (5243)", "CCNE1": "CCNE1 (898)", "TGFB1": "TGFB1 (7040)",
        "CEACAM5": "CEACAM5 (1048)", "FOLR1": "FOLR1 (2348)", "CDH6": "CDH6 (1004)",
        "FAP": "FAP (2191)", "SLFN11": "SLFN11 (91607)", "TACSTD2": "TACSTD2 (4070)",
        "TOP1": "TOP1 (7150)", "TUBB3": "TUBB3 (10381)",
    }
    expr_raw = pd.read_parquet(omics_path, columns=list(gene_cols.values()))
    expr_raw.columns = list(gene_cols.keys())
    expr_z = (expr_raw - expr_raw.mean(axis=0)) / expr_raw.std(axis=0, ddof=0)

    models_df = pd.read_csv(models_path)[["ModelID", "CellLineName", "COSMICID", "OncotreeLineage"]].dropna(subset=["ModelID"]).copy()
    models_df["COSMIC_INT"] = pd.to_numeric(models_df["COSMICID"], errors="coerce")
    merged_expr = expr_z.merge(models_df, left_index=True, right_on="ModelID")

    target_drugs = ["Camptothecin", "Topotecan", "SN-38", "Irinotecan", "Paclitaxel", "Docetaxel", "Vinorelbine"]
    gdsc2_df = pd.read_parquet(gdsc2_path)
    gdsc_sub = gdsc2_df[gdsc2_df["DRUG_NAME"].isin(target_drugs)].groupby(["COSMIC_ID", "DRUG_NAME"])["LN_IC50"].mean().unstack()
    full_cell_df = merged_expr.merge(gdsc_sub, left_on="COSMIC_INT", right_index=True, how="inner")
    assert len(full_cell_df) == 690

    rows = []
    for _, row in full_cell_df.iterrows():
        t1 = Tier1GenomicInput(tp53_mut=True, brca_wt=True)
        t2 = Tier2TranscriptomicInput(
            z_TOP1=float(row["TOP1"]), z_SLFN11=float(row["SLFN11"]),
            z_ABCB1=float(row["ABCB1"]), z_TUBB3=float(row["TUBB3"]),
            z_FAP=float(row["FAP"]), z_TGFB1=float(row["TGFB1"]),
            z_FOLR1=float(row["FOLR1"]), z_CDH6=float(row["CDH6"]),
            z_TACSTD2=float(row["TACSTD2"]), z_CEACAM5=float(row["CEACAM5"]),
        )
        sg = compute_v14_orthogonal_subgates(t1, t2, Tier3KineticsInput())
        rows.append({
            "CellLineName": str(row["CellLineName"]),
            "TOP1_Payload_Index": sg["TOP1_Payload_Index"],
            "z_SLFN11_resid": sg["z_SLFN11_resid"],
            "DM4_Taxane_Index": sg["DM4_Taxane_Index"],
            "Camptothecin": row.get("Camptothecin", np.nan),
            "Topotecan": row.get("Topotecan", np.nan),
            "SN-38": row.get("SN-38", np.nan),
            "Irinotecan": row.get("Irinotecan", np.nan),
            "Paclitaxel": row.get("Paclitaxel", np.nan),
        })
    sg_df = pd.DataFrame(rows)

    r_slfn, p_slfn = stats.spearmanr(sg_df.dropna(subset=["Camptothecin"])["z_SLFN11_resid"], sg_df.dropna(subset=["Camptothecin"])["Camptothecin"])
    r_topo, p_topo = stats.spearmanr(sg_df.dropna(subset=["Topotecan"])["TOP1_Payload_Index"], sg_df.dropna(subset=["Topotecan"])["Topotecan"])
    r_camp, p_camp = stats.spearmanr(sg_df.dropna(subset=["Camptothecin"])["TOP1_Payload_Index"], sg_df.dropna(subset=["Camptothecin"])["Camptothecin"])
    r_pac, p_pac = stats.spearmanr(sg_df.dropna(subset=["Paclitaxel"])["DM4_Taxane_Index"], sg_df.dropna(subset=["Paclitaxel"])["Paclitaxel"])

    assert r_slfn == pytest.approx(-0.4851, abs=1e-3) and p_slfn < 1e-38
    assert r_topo == pytest.approx(-0.4411, abs=1e-3) and p_topo < 1e-25
    assert r_camp == pytest.approx(-0.3902, abs=1e-3) and p_camp < 1e-25
    assert r_pac == pytest.approx(-0.2953, abs=1e-3) and p_pac < 1e-14

    # Real ovarian cell line inversion: PA-1 & SK-OV-3 & IGROV1 (TOP1-sensitive) vs RMG-I (SLFN11-silenced, Camptothecin-resistant)
    ovary_by_name = {str(r["CellLineName"]): r for _, r in full_cell_df[full_cell_df["OncotreeLineage"] == "Ovary/Fallopian Tube"].iterrows()}
    # Sofetabart (FOLR1) and Raludotatug (CDH6) are distinct molecules scored on their own antigen.
    for cname, exp_sofe, exp_mirv, exp_ralu, sofe_beats_mirv, exp_camp_ic50 in [
        ("PA-1 [PA1]", 0.7854, 0.7475, 0.8794, True, -3.3184),
        ("SK-OV-3", 0.7988, 0.7716, 0.7653, True, -1.4261),
        ("IGROV1", 0.8640, 0.8376, 0.3338, True, -2.1705),
        ("RMG-I", 0.5725, 0.8139, 0.2769, False, 1.3188),
    ]:
        row = ovary_by_name[cname]
        res = score_therapy_fit_v4(
            TherapyFitV4Request(
                patient_id=cname,
                cancer_type="hgsoc",
                tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True, ccne1_amp=bool(row["CCNE1"] > 1.0)),
                tier2_rna=Tier2TranscriptomicInput(
                    z_TOP1=float(row["TOP1"]), z_SLFN11=float(row["SLFN11"]),
                    z_ABCB1=float(row["ABCB1"]), z_TUBB3=float(row["TUBB3"]),
                    z_FAP=float(row["FAP"]), z_TGFB1=float(row["TGFB1"]),
                    z_FOLR1=float(row["FOLR1"]), z_CDH6=float(row["CDH6"]),
                    z_TACSTD2=float(row["TACSTD2"]), z_CEACAM5=float(row["CEACAM5"]),
                ),
            )
        )
        sofe = next(d for d in res.ranked_drugs if "Sofetabart mipitecan" in d.drug_name)
        mirv = next(d for d in res.ranked_drugs if "Mirvetuximab soravtansine" in d.drug_name)
        ralu = next(d for d in res.ranked_drugs if "Raludotatug deruxtecan" in d.drug_name)
        assert "Raludotatug" not in sofe.drug_name
        assert ralu.composite_score == pytest.approx(exp_ralu, abs=1e-3)
        # Moderate CDH6 RNA with no IHC is damped below verified DNA SL (Strike 2).
        assert bool(ralu.statistical_receipts.get("rna_only_unconfirmed_damped")) is (cname in ("IGROV1", "RMG-I"))
        assert sofe.composite_score == pytest.approx(exp_sofe, abs=1e-3)
        assert mirv.composite_score == pytest.approx(exp_mirv, abs=1e-3)
        assert (sofe.composite_score > mirv.composite_score) is sofe_beats_mirv
        assert float(row["Camptothecin"]) == pytest.approx(exp_camp_ic50, abs=1e-2)


def test_real_bowel_cell_lines_and_485_tcga_coadread_patients_exact_concordance() -> None:
    """Verify real Bowel GDSC2 cell lines (SK-CO-1 vs SNU-81) and 485/485 (100.0%) exact Mode iii-C concordance on real TCGA-COADREAD patients."""
    import pandas as pd

    crc_485_path = Path("/Users/fahadkiani/Desktop/development/crispr-assistant-main/publications/18-stc1010-mss-crc-two-door/tables/tcga_coadread_485_backbone_routing.csv")
    crc_v2_path = Path("/Users/fahadkiani/Desktop/development/caspro/caspro/src/data/pharma/crc-ranker-v1/crc_ranker_results_v2_gated.csv")
    if not (crc_485_path.exists() and crc_v2_path.exists()):
        pytest.skip("Real TCGA-COADREAD 485-patient CSVs not present in this checkout")

    crc_485 = pd.read_csv(crc_485_path)
    crc_v2 = pd.read_csv(crc_v2_path)
    crc_merged = crc_485.merge(
        crc_v2[["patient_id", "msi_status", "tmb", "kras_mut", "nras_mut", "braf_mut", "immune_score_rna", "p_ddr"]],
        on="patient_id",
    )
    assert len(crc_merged) == 485

    # Verify all 485 real TCGA-COADREAD patients through pan_cancer_tracks.score_non_ovarian_pan_cancer_track
    from api.services.therapy_fit_v4.engine import _load_locked_artifacts, build_patient_8d_vector, score_moa_bilinear
    from api.services.therapy_fit_v4.pan_cancer_tracks import score_non_ovarian_pan_cancer_track

    bilinear_contract, brm_contract, _ = _load_locked_artifacts()
    counts = {}
    concordant = 0
    sample_scores = {}
    for _, r in crc_merged.iterrows():
        t1 = Tier1GenomicInput(
            tp53_mut=True,
            kras_mut=bool(r["kras_mut"] == 1),
            nras_mut=bool(r["nras_mut"] == 1),
            braf_mut=bool(r["braf_mut"] == 1),
            msi_status=str(r["msi_status"]) if str(r["msi_status"]) in {"MSS", "MSI-H", "MSI-L"} else "MSS",
            tmb_score=float(r["tmb"]) if pd.notna(r["tmb"]) else 3.3,
        )
        t2 = Tier2TranscriptomicInput(
            hobit_gnly_score=round(float(r["immune_score_rna"]) + 0.5257, 4),
            z_TOP1=float(r["FOLFIRI_Irinotecan_TOP1_Index"]),
            z_SLFN11=float(r["FOLFIRI_Irinotecan_TOP1_Index"]),
        )
        t3 = Tier3KineticsInput()
        req = TherapyFitV4Request(patient_id=str(r["patient_id"]), cancer_type="crc", tier1_dna=t1, tier2_rna=t2, tier3_kinetics=t3)
        p8d = build_patient_8d_vector(req)
        _, _, ranked_drugs, _, _, _ = score_non_ovarian_pan_cancer_track(
            cancer="crc",
            t1=t1,
            t2=t2,
            t3=t3,
            patient_8d=p8d,
            bilinear_contract=bilinear_contract,
            brm_contract={},
            is_door2_rna=False,
            ber_status={"active": False},
            immuno_status={"flagged": False},
            pgx_flag="SAFE",
            score_moa_bilinear_fn=score_moa_bilinear,
        )
        top1 = ranked_drugs[0]
        counts[top1.drug_name] = counts.get(top1.drug_name, 0) + 1
        sample_scores[str(r["patient_id"])] = (top1.drug_name, top1.composite_score)
        exp = str(r["top_1_trial_iiic"])
        if exp == "STC_1010" and "STC-1010" in top1.drug_name:
            concordant += 1
        elif exp in {"VELOUR", "MOSAIC"} and "PRIME" in top1.drug_name:
            concordant += 1
        elif exp == "N0147" and ("Daraxonrasib" in top1.drug_name or "BEACON" in top1.drug_name):
            concordant += 1

    assert concordant == 485
    assert counts["FOLFOX + Panitumumab / Cetuximab (PRIME)"] == 169
    assert counts["STC-1010 (Allogeneic ICD Cancer Vaccine + Low-Dose Cyclophosphamide)"] == 156
    assert counts["Daraxonrasib (RMC-6236)"] == 153
    assert counts["Encorafenib + Cetuximab + FOLFOX (BEACON / BREAKWATER)"] == 7
    assert sample_scores["TCGA-A6-2675"][1] == pytest.approx(0.9082, abs=1e-3)
    assert sample_scores["TCGA-A6-2685"][1] == pytest.approx(0.8996, abs=1e-3)
    assert sample_scores["TCGA-4N-A93T"][1] == pytest.approx(0.738, abs=1e-3)
    assert sample_scores["TCGA-A6-5660"][1] == pytest.approx(0.7762, abs=1e-3)


def test_real_depmap_somatic_mutations_live_evo2_dosage_extension_in_ml() -> None:
    """Verify that real DepMap somatic missense mutations scored by live Modal Evo2 separate benign passengers (dosage=0.0) from rescued catalytic drivers (dosage in [0.80, 1.0]) inside the ML engine."""
    from api.ml.crispro_unified_ml import get_crispro_unified_ml
    from api.services.therapy_fit_v4.v14_evo2_tier1_dosage import _extract_tier1_alterations_with_dosage

    ml = get_crispro_unified_ml()

    # 1. Real DepMap benign passenger missense SNVs from OmicsSomaticMutations.parquet (IGROV1 / SK-OV-3 / SW1463)
    # scored live on https://fjkiani--evo-service-evoservicewrapper-api.modal.run/score_variant_multi:
    #   BRCA1 p.M1014I (chr17:43092489 C>T): min_delta=-0.000185, evo2_delta_nats=0.1890
    #   BRCA1 p.N810T  (chr17:43093102 T>G): min_delta=-0.002243, evo2_delta_nats=1.1484
    #   BRCA2 p.E359Q  (chr13:32332553 G>C): min_delta=-0.001598, evo2_delta_nats=0.8184
    #   ATM   p.K1101E (chr11:108279507 A>G): min_delta=+0.000700, evo2_delta_nats=0.7168
    #   SMARCA4 p.Y507H (chr19:10994927 T>C): min_delta=-0.002376, evo2_delta_nats=2.4326
    t1_passengers = Tier1GenomicInput(
        brca_wt=True,
        mutations=[
            {"gene": "BRCA1", "hgvs_p": "p.M1014I", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 0.1890},
            {"gene": "BRCA1", "hgvs_p": "p.N810T", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 1.1484},
            {"gene": "BRCA2", "hgvs_p": "p.E359Q", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 0.8184},
            {"gene": "ATM", "hgvs_p": "p.K1101E", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 0.7168},
            {"gene": "SMARCA4", "hgvs_p": "p.Y507H", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 2.4326},
        ],
    )
    anchors_pass, vars_pass, weights_pass = _extract_tier1_alterations_with_dosage(t1_passengers)
    assert anchors_pass == []
    for g_sym in ("BRCA1", "BRCA2", "ATM", "SMARCA4"):
        assert weights_pass.get(g_sym, 0.0) == 0.0
    kill_pass = ml.score_multigene_kill_v2(variants=vars_pass, candidate_drugs=["olaparib", "prt3789"])
    assert kill_pass["h_plus"] == 0.0
    assert kill_pass["p_kill"] == 0.0

    # 2. Real DepMap catalytic missense drivers rescued by live Modal Evo2 (evo2_delta_nats >= 12.0):
    #   SMARCA4 p.R466C (chr19:10991300 C>T, QLQ_HSA_actin_BAF_binding 171..531 — same domain as benign p.Y507H!): min_delta=-0.031458, evo2_delta_nats=16.1064
    #   PTEN    p.F241S (chr10:87957940 T>C, C2 domain): min_delta=-0.052588, evo2_delta_nats=26.9252
    #   TP53    p.R248L (chr17:7674220 C>A, DNA-binding): min_delta=-0.083347, evo2_delta_nats=42.6739
    t1_rescued = Tier1GenomicInput(
        brca_wt=True,
        mutations=[
            {"gene": "SMARCA4", "hgvs_p": "p.R466C", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 16.1064, "zygosity": "homozygous", "loh": True},
            {"gene": "PTEN", "hgvs_p": "p.F241S", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 26.9252, "zygosity": "homozygous", "loh": True},
            {"gene": "TP53", "hgvs_p": "p.R248L", "consequence": "missense_variant", "classification": "VUS", "evo2_delta_nats": 42.6739, "zygosity": "homozygous", "loh": True},
        ],
    )
    anchors_resc, vars_resc, weights_resc = _extract_tier1_alterations_with_dosage(t1_rescued)
    assert "SMARCA4" in anchors_resc
    assert "PTEN" in anchors_resc
    assert "TP53" in anchors_resc
    assert weights_resc["SMARCA4"] == pytest.approx(0.8513, abs=1e-3)
    assert weights_resc["PTEN"] == pytest.approx(0.9866, abs=1e-3)
    assert weights_resc["TP53"] == pytest.approx(1.0000, abs=1e-3)

    kill_smarca4 = ml.score_multigene_kill_v2(variants=vars_resc, candidate_drugs=["prt3789"])
    kill_pten = ml.score_multigene_kill_v2(variants=vars_resc, candidate_drugs=["azd5363"])
    assert kill_smarca4["h_plus"] > 1.0 and kill_smarca4["p_kill"] > 0.60
    assert kill_pten["h_plus"] > 0.70 and kill_pten["p_kill"] > 0.45


def _monorepo_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in (here.parents[4], here.parents[3], here.parents[2]):
        if (candidate / "scripts" / "build_adc_ras_honesty_table.py").is_file():
            return candidate
    raise RuntimeError("Could not locate monorepo root (build_adc_ras_honesty_table.py)")


def _load_recompute_allele_drug_stats():
    """Load repo build script without colliding with backend-minimal `scripts` package."""
    import importlib.util

    mod_path = _monorepo_root() / "scripts" / "build_adc_ras_honesty_table.py"
    spec = importlib.util.spec_from_file_location("_build_adc_ras_honesty_table_gate", mod_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.recompute_allele_drug_stats


def test_gdsc2_allele_matrix_recomputes_match_locked_json_from_caches() -> None:
    """Class D: recompute allele×drug Mann–Whitney stats from DepMap+GDSC caches vs locked JSON."""
    repo_root = _monorepo_root()
    cache = repo_root / "oncology-coPilot/oncology-backend-minimal/.cache"
    needed = [
        cache / "gdsc/gdsc2.parquet",
        cache / "depmap/mutations.parquet",
        cache / "depmap/sample_info.parquet",
    ]
    if not all(p.is_file() for p in needed):
        pytest.skip("GDSC2/DepMap cache parquets missing for Class-D recompute")

    recompute_allele_drug_stats = _load_recompute_allele_drug_stats()
    rows = recompute_allele_drug_stats(repo_root)
    assert len(rows) >= 10, f"Expected allele×drug recomputes, got {len(rows)}"
    for row in rows:
        assert abs(row["delta_ln_ic50"] - row["locked_delta"]) < 0.05
        assert abs(row["p_value"] - row["locked_p"]) < 0.08
        assert row["n_pos"] >= 2 and row["n_neg"] >= 5


