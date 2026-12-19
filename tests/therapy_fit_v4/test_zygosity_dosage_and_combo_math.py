"""VAF/purity zygosity, combo gamma, SLFN11 lineage OLS, EPV quarantine (Seams 3–5)."""
from __future__ import annotations

import pytest

from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.empirical_admissibility import get_statistical_admissibility_operator
from api.services.therapy_fit_v4.v14_orthogonal_subgates import compute_v14_orthogonal_subgates, residualize_slfn11_stromal


def test_vaf_purity_somatic_cn_loh_weight_is_biallelic() -> None:
    mat = get_empirical_gene_drug_matrix()
    w, status, _ = mat.compute_clinical_zygosity_weight(
        {"gene": "BRCA1", "vaf": 0.85, "tumor_purity": 0.60, "loh": None, "origin": "somatic"},
        primary_mode="LOF",
    )
    assert w == pytest.approx(1.0)
    assert status == "SOMATIC_VAF_CONSISTENT_LOH"


def test_vaf_purity_germline_carrier_mbd4_haplosufficient_zero() -> None:
    mat = get_empirical_gene_drug_matrix()
    w, status, _ = mat.compute_clinical_zygosity_weight(
        {
            "gene": "MBD4",
            "vaf": 0.50,
            "tumor_purity": 0.40,
            "loh": None,
            "origin": "germline",
            "classification": "pathogenic",
        },
        primary_mode="LOF",
    )
    assert w == pytest.approx(0.0)
    assert "HAPLOSUFFICIENT" in status


def test_vaf_purity_germline_mbd4_consistent_loh_biallelic() -> None:
    mat = get_empirical_gene_drug_matrix()
    w, status, _ = mat.compute_clinical_zygosity_weight(
        {"gene": "MBD4", "vaf": 0.78, "tumor_purity": 0.60, "loh": None, "origin": "germline"},
        primary_mode="LOF",
    )
    assert w == pytest.approx(1.0)
    assert status == "GERMLINE_VAF_CONSISTENT_LOH"


def test_low_vaf_tp53_subclonal_monoallelic_weight_not_biallelic() -> None:
    mat = get_empirical_gene_drug_matrix()
    w, status, _ = mat.compute_clinical_zygosity_weight(
        {"gene": "TP53", "vaf": 0.15, "loh": None, "origin": "somatic"},
        primary_mode="LOF",
    )
    assert w == pytest.approx(0.25)
    assert w != pytest.approx(1.0)
    assert "MONOALLELIC" in status or "SUBCLONAL" in status


def test_slfn11_stromal_ols_lineage_scoping() -> None:
    ov_sg = compute_v14_orthogonal_subgates(
        Tier1GenomicInput(mutations=[{"gene": "TP53"}], cna={"TOP1": 4}),
        Tier2TranscriptomicInput(timepoint="pre_treatment", z_SLFN11=1.2),
        Tier3KineticsInput(),
    )
    assert ov_sg["slfn11_ols_model"] == "lineage_ols_unavailable"
    assert ov_sg["z_TOP1_20q12_cna_expected"] is None

    crc_resid_z, crc_ols_meta = residualize_slfn11_stromal(
        lineage="crc", z_slfn11=1.2, z_fap=0.5, z_tgfb1=0.2, z_imm=0.1
    )
    assert crc_resid_z is not None
    assert str(crc_ols_meta["ols_model_used"]).startswith("crc_tcga_n483")

    crc_res = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_TOP1_CNA",
            cancer_type="crc",
            stage="IV",
            tier1_dna=Tier1GenomicInput(mutations=[{"gene": "APC"}], cna={"TOP1": 4}),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact",
                z_SLFN11=1.2,
                z_FAP=0.5,
                z_TGFB1=0.2,
                ceacam5_top1_high=True,
                z_CEACAM5=1.5,
            ),
        )
    )
    assert str(crc_res.two_door_arbiter_receipt["slfn11_stromal_deconvolution"]["ols_model_used"]).startswith(
        "crc_tcga_n483"
    )


def test_epv_quarantine_and_sparse_door2_imputation() -> None:
    stat_op = get_statistical_admissibility_operator()
    assert stat_op.evaluate_compound("NAVITOCLAX").verdict == "STATISTICAL_ADMISSIBLE"
    assert stat_op.evaluate_compound("VENETOCLAX").verdict == "STATISTICAL_QUARANTINED"

    sparse_door2 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="SPARSE_DOOR2",
            cancer_type="ovarian",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mutations=[{"gene": "TP53", "hgvs_p": "p.R175H"}]),
            tier2_rna=Tier2TranscriptomicInput(timepoint="post_nact", post_H_clean=1.40, post_S_sen=0.10),
        )
    )
    assert sparse_door2.pillar_e_v14 is not None
    assert len(sparse_door2.pillar_e_v14.imputed_missing_genes) > 0


def test_unscored_vus_zygosity_and_combo_gamma() -> None:
    mat = get_empirical_gene_drug_matrix()
    vus_records, vus_disrupted = mat.classify_patient_alterations(
        [{"gene": "MBD4", "hgvs_p": "p.L468V", "classification": "VUS"}],
        [],
        use_sequence_signal=True,
    )
    assert vus_records[0]["domain_verdict"] == "IN_CATALYTIC_DOMAIN_UNSCORED"
    assert vus_disrupted is False

    path_records, path_disrupted = mat.classify_patient_alterations(
        [{"gene": "BRCA1", "hgvs_p": "p.C61G", "classification": "pathogenic", "zygosity": "homozygous"}],
        [],
        use_sequence_signal=True,
    )
    assert path_disrupted is True
    assert path_records[0]["is_disrupted"] is True

    z_hom, z_hom_status, _ = mat.compute_clinical_zygosity_weight(
        {"gene": "MBD4", "zygosity": "homozygous", "classification": "pathogenic"},
        primary_mode="LOF",
    )
    z_het, z_het_status, _ = mat.compute_clinical_zygosity_weight(
        {"gene": "MBD4", "zygosity": "heterozygous", "classification": "pathogenic", "loh": False},
        primary_mode="LOF",
    )
    assert z_hom == pytest.approx(1.0)
    assert z_het == pytest.approx(0.0)
    assert "BIALLELIC" in z_hom_status or "HOMOZYGOUS" in z_hom_status
    assert "HAPLOSUFFICIENT" in z_het_status or "MONOALLELIC" in z_het_status

    variant = {
        "gene": "MBD4",
        "hgvs_p": "p.K431Nfs*54",
        "classification": "pathogenic",
        "zygosity": "homozygous",
    }
    ov_combo = mat.compute_noisy_or_regimen_hazard(
        variants=[variant],
        drug_names=["gemcitabine", "carboplatin"],
        regimen_mode="combination",
    )
    non_ov_combo = mat.compute_noisy_or_regimen_hazard(
        variants=[variant],
        drug_names=["gemcitabine", "pembrolizumab"],
        regimen_mode="combination",
    )
    assert ov_combo["ranked_combinations"][0]["combo_diminishing_gamma"] == pytest.approx(0.10)
    assert non_ov_combo["ranked_combinations"][0]["combo_diminishing_gamma"] == pytest.approx(0.35)
    assert len(ov_combo["ranked_monotherapies"]) == 2


def test_unscored_and_moderate_shock_vus_dosage_zero() -> None:
    """RING-domain aa44 VUS with no Evo2/SAE telemetry (p.G44R; C44Y has ClinVar biophysical fallback)."""
    mat = get_empirical_gene_drug_matrix()
    variants = [
        {"gene": "BRCA1", "hgvs_p": "p.G44R", "classification": "VUS"},
        {"gene": "BRCA1", "hgvs_p": "p.V183M", "classification": "VUS", "evo2_delta_nats": 7.0},
    ]
    records, _ = mat.classify_patient_alterations(variants, [], use_sequence_signal=True)
    by_hgvs = {str(r.get("hgvs_p") or ""): r for r in records}
    assert by_hgvs["p.G44R"]["dosage_weight"] == pytest.approx(0.0)
    assert by_hgvs["p.G44R"].get("domain_verdict") == "IN_CATALYTIC_DOMAIN_UNSCORED"
    assert by_hgvs["p.V183M"]["dosage_weight"] == pytest.approx(0.0)