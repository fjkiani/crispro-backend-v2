"""Verification suite for SHA-locked `adc_and_ras_two_door_empirical_v1.json` (OLS stromal SLFN11, GDSC2 3-Gate ADC, and 485-patient CRC 1L/2L+ partition)."""
from __future__ import annotations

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
    # High stromal FAP (+2.0) inflates bulk z_SLFN11 (+0.50), so residualized epithelial SLFN11 is negative (-0.2089)
    sg_stromal = compute_v14_orthogonal_subgates(
        Tier1GenomicInput(),
        Tier2TranscriptomicInput(z_SLFN11=0.50, z_FAP=2.00, z_TOP1=-0.20),
        Tier3KineticsInput(),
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
