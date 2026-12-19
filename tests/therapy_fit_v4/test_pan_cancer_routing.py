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
from api.services.therapy_fit_v4.schemas import PGxProfile

def test_pan_cancer_crc_3_arm_routing() -> None:
    """Assert CRC 3-arm routing: STC-1010 (Gate-2 Hot), Daraxonrasib (Gate-2 Cold RAS-mut), SGN-CEACAM5C (CEACAM5-Hi + TOP1/SLFN11+)."""
    resp_hot = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_HOT",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(msi_status="MSS"),
            tier2_rna=Tier2TranscriptomicInput(hobit_gnly_score=1.25),
        )
    )
    assert "STC-1010" in resp_hot.ranked_drugs[0].drug_name
    assert resp_hot.ranked_drugs[0].door == "GATE_2_IO"

    resp_kras = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_KRAS",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(kras_mut=True, kras_variant="G12D", msi_status="MSS"),
            tier2_rna=Tier2TranscriptomicInput(hobit_gnly_score=-0.8),
        )
    )
    assert "Daraxonrasib" in resp_kras.ranked_drugs[0].drug_name
    assert resp_kras.ranked_drugs[0].door == "GATE_2_KRAS"

    resp_adc = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_ADC",
            cancer_type="crc",
            tier2_rna=Tier2TranscriptomicInput(ceacam5_expr=1.8, top1_slfn11_score=1.1, ceacam5_top1_high=True),
        )
    )
    assert "SGN-CEACAM5C" in resp_adc.ranked_drugs[0].drug_name
    assert resp_adc.ranked_drugs[0].door == "GATE_2_ADC"


def test_pan_cancer_brm_gbm_and_solid_tumors() -> None:
    """Assert BrM/GBM Two-Door and NSCLC/Breast/Melanoma routing + PGx safety flags."""
    resp_gbm_d1 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="GBM_D1",
            cancer_type="gbm",
            tier1_dna=Tier1GenomicInput(egfr_activating_mut=True),
        )
    )
    assert resp_gbm_d1.active_door == "DOOR_1_PROLIFERATIVE_RTK_DDR"
    assert "Osimertinib" in resp_gbm_d1.ranked_drugs[0].drug_name

    resp_gbm_d2 = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="GBM_D2",
            cancer_type="gbm",
            tier2_rna=Tier2TranscriptomicInput(
                post_H_clean=1.55,
                fak1_ptk2_high=True,
                mtor_pi3k_brain_high=True,
                bace1_tmem119_high=True,
            ),
        )
    )
    assert resp_gbm_d2.active_door == "DOOR_2_BRAIN_HIBERNATION_SENOLYTIC"
    brm_d2_names = [d.drug_name for d in resp_gbm_d2.ranked_drugs]
    assert len(brm_d2_names) == 6
    assert "Verubecestat" in brm_d2_names[0]
    joined_brm_d2 = " | ".join(brm_d2_names)
    for expected_d2 in ("Dasatinib", "GNE-317", "GSK2256098C", "Verubecestat"):
        assert expected_d2 in joined_brm_d2
    assert any("AZD2014" in b.get("drug_name", "") for b in resp_gbm_d2.blacklisted_drugs)

    for ctype in ("nsclc", "breast", "melanoma"):
        r = score_therapy_fit_v4(
            TherapyFitV4Request(
                patient_id=f"PT_{ctype.upper()}",
                cancer_type=ctype,
                tier1_dna=Tier1GenomicInput(
                    egfr_activating_mut=(ctype == "nsclc"),
                    erbb2_amp_or_mut=(ctype == "breast"),
                    braf_mut=(ctype == "melanoma"),
                    pgx=PGxProfile(dpyd="*2A"),
                ),
            )
        )
        assert len(r.ranked_drugs) >= 1
        assert all(d.composite_score > 0.0 for d in r.ranked_drugs)
        assert r.ranked_drugs[0].pgx_status == "DPYD_HIGH_RISK_AVOID_5FU"


def test_pan_cancer_crc_upstream_ber_door1_5fu_atr() -> None:
    """CRC + MBD4-LOF → 5-FU/FOLFOX + Ceralasertib; PARPi blacklisted (upstream BER null)."""
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_MBD4",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(mbd4_lof=True, tp53_mut=True, brca_wt=True),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert resp.active_door == "DOOR_1_UPSTREAM_BER_GI"
    assert "5-FU" in resp.ranked_drugs[0].drug_name
    assert "Ceralasertib" in resp.ranked_drugs[0].drug_name
    assert any("PARP" in b["drug_name"] or "Olaparib" in b["drug_name"] for b in resp.blacklisted_drugs)


def test_pan_cancer_b2m_immunoediting_demotes_pd1() -> None:
    """TMB-high + B2M co-mut → B2M_CGAS_IMMUNOEDITING_ESCAPE demotes Anti-PD-1."""
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_B2M",
            cancer_type="crc",
            tier1_dna=Tier1GenomicInput(
                mbd4_lof=True,
                tp53_mut=True,
                tmb_score=25.0,
                b2m_mut=True,
            ),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert any(
        b.get("status") == "B2M_CGAS_IMMUNOEDITING_ESCAPE"
        or "Pembrolizumab" in b.get("drug_name", "")
        for b in resp.blacklisted_drugs
    )
    assert not any("Pembrolizumab" in d.drug_name for d in resp.ranked_drugs)


def test_pan_cancer_mbd4_sae_missense_rescue_gate() -> None:
    """Catalytic glycosylase aa425–580 + peak>=1.20 → Door1; peak<0.50 never domain-overridden."""
    path = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="NSCLC_SAE_PATH",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(
                mutations=[{"gene": "MBD4", "hgvs_p": "p.K512E"}],
                mbd4_peak_sae=1.4782,
                mbd4_nature_sae_sum=2.811,
                mbd4_aa_pos=512,
                tp53_mut=True,
            ),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert path.active_door == "DOOR_1_UPSTREAM_BER"
    assert "Gemcitabine" in path.ranked_drugs[0].drug_name

    benign = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="NSCLC_SAE_BENIGN",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(
                mutations=[{"gene": "MBD4", "hgvs_p": "p.I333V"}],
                mbd4_peak_sae=0.2324,
                egfr_activating_mut=True,
            ),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert benign.active_door != "DOOR_1_UPSTREAM_BER"

    # Kill F143C MBD-gate override: peak 0.134 stays passenger despite MBD domain
    f143c = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="NSCLC_F143C",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(
                mutations=[{"gene": "MBD4", "hgvs_p": "p.F143C"}],
                mbd4_peak_sae=0.134,
                mbd4_nature_sae_sum=1.577,
                mbd4_aa_pos=143,
                egfr_activating_mut=True,
            ),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert f143c.active_door != "DOOR_1_UPSTREAM_BER"

    # High-peak MBD missense is CpG/IO only — NOT catalytic BER Door 1
    mbd = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="NSCLC_MBD_S85P",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(
                mutations=[{"gene": "MBD4", "hgvs_p": "p.S85P"}],
                mbd4_peak_sae=2.149,
                mbd4_nature_sae_sum=2.297,
                mbd4_aa_pos=85,
                egfr_activating_mut=True,
            ),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    assert mbd.active_door != "DOOR_1_UPSTREAM_BER"


def test_aacr_crebbp_lof_injects_ep300_degrader() -> None:
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CREBBP_SL",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(crebbp_lof=True, mutations=[{"gene": "CREBBP"}]),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    names = [d.drug_name for d in resp.ranked_drugs]
    assert any("JZY3032" in n for n in names)
    jzy = next(d for d in resp.ranked_drugs if "JZY3032" in d.drug_name)
    assert jzy.statistical_receipts.get("p_value") == pytest.approx(0.0005359147299646613, rel=1e-6)
    assert jzy.gate_status == "AACR_CREBBP_EP300_SL"


def test_aacr_mtap_9p21_codel_injects_prmt5_mat2a() -> None:
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="MTAP_CODEL",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(
                mtap_9p21_codel=True,
                mutations=[{"gene": "MTAP"}, {"gene": "CDKN2A"}],
            ),
            tier2_rna=Tier2TranscriptomicInput(timepoint="pre_treatment"),
        )
    )
    names = [d.drug_name for d in resp.ranked_drugs]
    assert any("PRMT5" in n or "AZD3470" in n for n in names)
    assert any("IDE397" in n or "MAT2A" in n for n in names)
    prmt5 = next(d for d in resp.ranked_drugs if "PRMT5" in d.drug_name or "AZD3470" in d.drug_name)
    assert prmt5.statistical_receipts.get("p_value") == pytest.approx(1.8868294277934805e-13, rel=1e-3)


def test_pan_cancer_door2_five_lineage_senolytic_blacklist() -> None:
    """NSCLC Door 2 hibernation → Dasatinib + Navitoclax; Vismodegib/Venetoclax/Vorinostat/Olaparib blacklisted."""
    resp = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="NSCLC_DOOR2",
            cancer_type="nsclc",
            tier1_dna=Tier1GenomicInput(egfr_activating_mut=True),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact",
                post_H_clean=2.5,
                post_S_sen=3.0,
                post_DDR=0.1,
            ),
        )
    )
    assert resp.active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    names = [d.drug_name for d in resp.ranked_drugs]
    assert any("Dasatinib" in n for n in names)
    das = next(d for d in resp.ranked_drugs if d.drug_name == "Dasatinib")
    # Ovarian v14 Door-2 ledger attaches BH-FDR receipts; pan-cancer shared door uses Pillar-E only.
    assert das.gate_status == "PAN_CANCER_DOOR_2_ADMISSIBLE"
    bh_q = das.statistical_receipts.get("family1_35drug_bh_q")
    if bh_q is not None:
        assert bh_q == pytest.approx(0.242)
        assert das.statistical_receipts.get("fdr_pass_prespecified") is False
    bl = {b["drug_name"] for b in resp.blacklisted_drugs}
    assert "Vismodegib" in bl
    assert "Venetoclax" in bl
    assert "Vorinostat" in bl
    assert "Olaparib" in bl


def test_crc_unvalidated_backbone_router_stripped_and_pgx_retained() -> None:
    """Falsification Test 2c lock: unvalidated FOLFOX vs FOLFIRI RNA heuristic router is stripped; PGx guardrails remain."""
    import api.services.therapy_fit_v4.pan_cancer_tracks as pct
    from api.services.therapy_fit_v4.schemas import PGxProfile

    assert not hasattr(pct, "evaluate_crc_standard_backbone_router")

    crc_pt = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="CRC_PGX_CHECK",
            cancer_type="crc",
            stage="IV",
            tier1_dna=Tier1GenomicInput(
                kras_mut=True,
                msi_status="MSS",
                mutations=[{"gene": "KRAS", "hgvs_p": "p.G12D"}],
                pgx=PGxProfile(dpyd="*2A", ugt1a1="*28/*28"),
            ),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                hobit_gnly_score=0.85,
            ),
        )
    )
    assert "standard_backbone_router" not in crc_pt.pan_cancer_routing
    assert crc_pt.pan_cancer_routing["standard_backbone_router_status"] == "STRIPPED_UNVALIDATED_HEURISTIC"
    assert crc_pt.pan_cancer_routing["pgx_backbone_flags"]["dpyd_5fu_dose_reduction_required"] is True
    assert crc_pt.pan_cancer_routing["pgx_backbone_flags"]["ugt1a1_irinotecan_dose_reduction_required"] is True

