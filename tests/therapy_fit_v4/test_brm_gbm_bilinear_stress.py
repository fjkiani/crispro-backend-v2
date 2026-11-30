"""Stress-test suite for BrM/GBM Track C on the 8x24 Signed Bilinear Decoder v2 + 609-Trial Ranker."""

from __future__ import annotations

import hashlib
from pathlib import Path

from api.services.therapy_fit_v4.engine import score_therapy_fit_v4
from api.services.therapy_fit_v4.schemas import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
)
from api.services.trials.moa_609_ranker import rank_trials_609_signed8d
from api.services.trials.moa_drug_mapper import map_drugs_to_moa24


def test_bilinear_decoder_v2_sha256_lock():
    res_path = (
        Path(__file__).resolve().parents[2]
        / "api"
        / "services"
        / "therapy_fit_v4"
        / "resources"
        / "crispro_8d_bilinear_decoder_v2.json"
    )
    sha = hashlib.sha256(res_path.read_bytes()).hexdigest()
    assert sha == "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"


def test_brm_gbm_28_drugs_mapped_to_moa24():
    drugs = [
        "Verubecestat (MK-8931)",
        "Atabecestat (JNJ-54861911)",
        "Osimertinib (AZD9291)",
        "Zorifertinib (AZD3759)",
        "Erlotinib",
        "Gefitinib",
        "Lapatinib",
        "Tucatinib",
        "Cilengitide",
        "GSK2256098C",
        "Foretinib",
        "GNE-317",
        "Paxalisib (GDC-0084)",
        "Buparlisib (BKM120)",
        "Everolimus",
        "Vistusertib (AZD2014)",
        "AZD8055",
        "Dasatinib",
        "Navitoclax (ABT-263)",
        "ABT-737",
        "WEHI-539",
        "Ceralasertib (AZD6738)",
        "Temozolomide",
        "Rindopepimut (CDX-110)",
        "Bevacizumab",
        "Nivolumab",
        "Venetoclax",
        "AZD5991",
    ]
    for drug in drugs:
        w24, extra, _ = map_drugs_to_moa24(drug)
        nz = {k: v for k, v in w24.items() if v > 0}
        assert nz or extra, f"Expected {drug} to map to >=1 MoA column"


def test_brm_gbm_6_archetypes_routing_and_contraindications():
    # 1. Door 1 EGFR-addicted BrM -> Osimertinib/Zorifertinib #1, Venetoclax/AZD5991 blacklisted
    r1 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="BRM_01",
            cancer_type="brm",
            tier1_dna=Tier1GenomicInput(egfr_activating_mut=True),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert r1.active_door == "DOOR_1_PROLIFERATIVE_RTK_DDR"
    assert "Osimertinib" in r1.ranked_drugs[0].drug_name
    assert len(r1.blacklisted_drugs) >= 2

    # 2. Door 1 KRAS-mut + PTEN-loss BrM -> Erlotinib/Gefitinib contraindicated, Ceralasertib #1
    r2 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="BRM_02",
            cancer_type="brm",
            tier1_dna=Tier1GenomicInput(kras_mut=True, pten_loss=True),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment", post_DDR=0.85, post_H_clean=0.20),
        )
    )
    assert r2.active_door == "DOOR_1_PROLIFERATIVE_RTK_DDR"
    assert "Ceralasertib" in r2.ranked_drugs[0].drug_name
    assert any("Erlotinib" in b["drug_name"] for b in r2.blacklisted_drugs)

    # 3. Door 2 Mesenchymal SRC/FAK Hibernation GBM -> Dasatinib #1
    r3 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="GBM_03",
            cancer_type="gbm",
            tier1_dna=Tier1GenomicInput(tp53_mut=True),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact", post_H_clean=1.65, post_DDR=-0.40, z_SRC=1.45, z_YES1=1.15
            ),
        )
    )
    assert r3.active_door == "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
    assert r3.ranked_drugs[0].drug_name == "Dasatinib"

    # 4. Door 2 PTEN/mTOR Brain-Adapted GBM -> GNE-317 #1 (honest CNS-penetrant PI3K/mTOR;
    # AZD2014/Vistusertib falsified promotion retired in SEAM 2)
    r4 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="GBM_04",
            cancer_type="gbm",
            tier1_dna=Tier1GenomicInput(pten_loss=True, pik3ca_mut=True),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact", post_H_clean=1.40, post_DDR=-0.30, mtor_pi3k_brain_high=True, z_RICTOR=1.50
            ),
        )
    )
    assert r4.active_door == "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
    assert r4.ranked_drugs[0].drug_name == "GNE-317"
    assert not any(d.drug_name.startswith("AZD2014") for d in r4.ranked_drugs[:3])

    # 5. Door 2 BACE1 + TMEM119 Myeloid Lock BrM -> Verubecestat #1 + Immunotherapy v12 LRP1 gate
    r5 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="BRM_05",
            cancer_type="brm",
            tier1_dna=Tier1GenomicInput(egfr_activating_mut=True),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact", post_H_clean=1.55, post_DDR=-0.20, bace1_tmem119_high=True
            ),
        )
    )
    assert r5.active_door == "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
    assert r5.ranked_drugs[0].drug_name == "Verubecestat (MK-8931)"
    assert (
        r5.pan_cancer_routing["immunotherapy_v12_lrp1_myeloid_sink"]["nanocarrier_gate"]
        == "MMP2_BACE1_PROTEASE_CLEAVABLE_AND_GATE_REQUIRED"
    )
    assert r5.pan_cancer_routing["u6_zeb1_itgav_resolution"]["nsclc_n95"]["fdr"] == 0.013


def test_moa_609_ranker_gbm_blocks_non_oncology_noise():
    res = rank_trials_609_signed8d(
        patient_8d={
            "d1_ddr_replication_stress": -0.2,
            "d2_mapk_erk_bypass": 0.1,
            "d3_pi3k_akt_mtor": 0.8,
            "d4_vegf_angiogenesis": 0.4,
            "d5_io_T_cell_inflamed": -0.6,
            "d6_stroma_myeloid_barrier": 1.2,
            "d7_efflux_abcb1_pump": 0.7,
            "d8_hibernation_autophagy_bclxl": 1.4,
        },
        disease="gbm",
        top_k=10,
        active_door="DOOR_2_BRAIN_HIBERNATION_SENOLYTIC",
        v14_subgates={"Door2E_BACE1_Myeloid_Specific": 1.0, "Door2B_SRC_FAK_EPHA2_Specific": 0.8},
    )
    blocked = {"NCT02896452", "NCT03408379", "NCT04032379", "NCT05500391", "NCT06595979"}
    returned = {t["nct_id"] for t in res["active_recruiting_trials"]}
    assert not (returned & blocked)
    assert len(res["active_recruiting_trials"]) >= 5
