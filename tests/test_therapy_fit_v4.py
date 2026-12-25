"""Strike 4 Verification Suite: Therapy Fit v4 (Two-Door + Signed 8D Bilinear Decoder).

Legacy monolith — tests live under tests/therapy_fit_v4/. Do not delete this file;
pytest skips collection here to avoid double-running the same contracts.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.skip(
    reason="Modularized into tests/therapy_fit_v4/ — run that package instead.",
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.ayesha_therapy_fit import router as ayesha_router, v1_therapy_fit_router
from api.services.therapy_fit_v4 import (
    EXPECTED_BILINEAR_SHA256,
    EXPECTED_BRM_GBM_SHA256,
    EXPECTED_PILLAR_E_V12_MODEL_SHA256,
    EXPECTED_PILLAR_E_V12_STANDALONE_SHA256,
    EXPECTED_V9_SHA256,
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.schemas import PGxProfile


def test_cryptographic_artifact_locks() -> None:
    """Assert SHA-256 locks for all Therapy Fit v4 locked artifacts (incl. Pillar E v12)."""
    resp = score_therapy_fit_v4(TherapyFitV4Request())
    locks = resp.artifact_locks
    assert locks["crispro_8d_bilinear_decoder_v2.json"] == EXPECTED_BILINEAR_SHA256
    assert locks["ovarian_two_door_standalone_v9.py"] == EXPECTED_V9_SHA256
    assert locks["brm_gbm_two_door_contract_v1.json"] == EXPECTED_BRM_GBM_SHA256
    assert locks["pillar_e_v12_model.json"] == EXPECTED_PILLAR_E_V12_MODEL_SHA256
    assert locks["pillar_e_v12_standalone.py"] == EXPECTED_PILLAR_E_V12_STANDALONE_SHA256


def test_pillar_e_v12_enabled_with_h_s() -> None:
    """Ovarian post-NACT RNA enables Pillar E v12 core4/core8 heads + GSE165897 shifts."""
    req = TherapyFitV4Request(
        patient_id="AK_PILLAR_E",
        cancer_type="hgsoc",
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=3.3602410192058887,
            post_S_sen=4.1663709675362295,
        ),
    )
    resp = score_therapy_fit_v4(req)
    pe = resp.pillar_e_v12
    assert pe is not None
    assert pe.enabled is True
    assert pe.skip_reason is None
    aliases = {h.head_alias for h in pe.heads}
    assert aliases == {"v12_sparse_core4_q75", "v12_sparse_core8_q75"}
    assert len(pe.gse165897_compartment_shifts) == 2
    assert {s.gene for s in pe.gse165897_compartment_shifts} == {"LEPR", "PI16"}
    assert all(h.menu == "Door2_panel3" for h in pe.heads)
    assert all(len(h.predictions) >= 1 for h in pe.heads)


def test_ayesha_day0_door1_ranking_and_parp_falsification() -> None:
    """Unfavorable KELIM must not let the +10% platinum doublet gamma outrank single-agent Ceralasertib."""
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
    assert "Ceralasertib" in resp.ranked_drugs[0].drug_name
    gem = next(d for d in resp.ranked_drugs if "Gemcitabine + Carboplatin" in d.drug_name)
    assert gem.composite_score < resp.ranked_drugs[0].composite_score
    assert gem.statistical_receipts.get("platinum_component_weight") == pytest.approx(0.87)
    assert gem.statistical_receipts.get("platinum_combo_gamma_suppressed") is True
    monos = resp.ranked_monotherapies
    assert "Ceralasertib" in monos[0].drug_name
    gem_mono = next(d for d in monos if d.drug_name.lower() == "gemcitabine")
    assert monos[0].composite_score > gem_mono.composite_score

    # PARP1 Falsification Gate check
    assert resp.parp_falsification_gate is not None
    assert resp.parp_falsification_gate.falsified is True
    assert resp.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"
    gate = resp.parp_falsification_gate
    assert gate.s3_oof_auroc_n98 == pytest.approx(0.7285)
    assert gate.gdsc2_mbd4_status == "UNTESTABLE_IN_GDSC2"
    raw_gate = gate.model_dump()
    assert "0.887" not in str(raw_gate)
    assert "0.401" not in str(raw_gate)
    assert "0.605" not in str(raw_gate)
    assert any("Olaparib" in b["drug_name"] for b in resp.blacklisted_drugs)


def test_ayesha_parp_rescue_by_s3_and_parp1_rna() -> None:
    """Assert PARP1 is rescued only when DNA S3 > 0.075 or PARP1 RNA z >= 1.0."""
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


def test_fastapi_endpoints_v4_score() -> None:
    """Assert FastAPI endpoints /api/ayesha/therapy-fit/v4/score and /api/v1/therapy-fit/score return 200 and valid v4 contracts."""
    app = FastAPI()
    app.include_router(ayesha_router)
    app.include_router(v1_therapy_fit_router)
    client = TestClient(app)

    payload = {
        "patient_id": "SYNTH_HGSOC_PRETX",
        "cancer_type": "hgsoc",
        "stage": "IVB",
        "tier1_dna": {
            "mbd4_lof": True,
            "mbd4_hgvs_c": "c.1293delA",
            "tp53_mut": True,
            "brca_wt": True,
            "hrd_score": 22.0,
        },
        "tier3_kinetics": {"ca125_baseline": 2842.0, "kelim_k": 0.87},
    }
    r1 = client.post("/api/ayesha/therapy-fit/v4/score", json=payload)
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["contract_version"] == "therapy_fit_v4.0"
    assert data1["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"
    assert "Ceralasertib" in data1["ranked_drugs"][0]["drug_name"]
    gem_row = next(d for d in data1["ranked_drugs"] if "Gemcitabine + Carboplatin" in d["drug_name"])
    assert gem_row["statistical_receipts"]["platinum_component_weight"] == pytest.approx(0.87)

    r2 = client.post("/api/v1/therapy-fit/score", json=payload)
    assert r2.status_code == 200
    assert r2.json()["parp_falsification_gate"]["status"] == "GENOTYPE_FALSIFIED"


def test_bundle_top_level_v4_fields() -> None:
    """Assert /api/ayesha/therapy-fit/bundle returns door_state, ranked_drugs, ranked_trials_8d, and contraindicated_blacklist."""
    app = FastAPI()
    app.include_router(ayesha_router)
    client = TestClient(app)

    # Day-0 Door 1 bundle
    r_day0 = client.post("/api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false", json={})
    assert r_day0.status_code == 200
    b_day0 = r_day0.json()
    assert b_day0["door_state"] == "DOOR_1_DDR_REPLICATION_STRESS"
    assert len(b_day0["ranked_drugs"]) >= 1
    assert all(d["composite_score"] > 0.15 for d in b_day0["ranked_drugs"])
    assert not any("Pembrolizumab" in d["drug_name"] for d in b_day0["ranked_drugs"])
    assert b_day0["hammer_and_anvil_protocol"]["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"
    assert b_day0["bevacizumab_add_on_gate"]["decision"] == "WITHHOLD_BEVACIZUMAB_CLINICAL_HOLD_PROTEINURIA"
    locked = {d["drug_name"]: d["gate_status"] for d in b_day0["not_assessable_drugs"]}
    assert any("DT2216" in n and s == "NOT_ASSESSABLE_NEEDS_POST_CYCLE4_RNA" for n, s in locked.items())
    assert any("Pembrolizumab" in n and s == "NOT_ASSESSABLE_NEEDS_SOMATIC_TMB" for n, s in locked.items())
    assert any("Raludotatug" in n and s == "NOT_ASSESSABLE_NEEDS_CDH6_IHC" for n, s in locked.items())
    bedside_names = [d["drug_name"] for d in b_day0["bedside_clinical_drugs"]]
    l1_names = [d["drug_name"] for d in b_day0["levels"]["L1"]["efficacy"]["drugs"]]
    assert l1_names == bedside_names
    assert "Ceralasertib" in b_day0["ranked_drugs"][0]["drug_name"]
    assert "Ceralasertib" in l1_names[0]
    assert len(b_day0["ranked_trials_8d"]) >= 1
    assert any("Olaparib" in item["drug_name"] for item in b_day0["contraindicated_blacklist"])

    # Post-NACT Door 2 bundle:
    # (a) Missing Tier-2 gene z-scores -> strict NOT_ASSESSABLE_MISSING_INPUT on all Door-2 candidates
    eoc153_missing_z = {
        "post_H_clean": 3.3602410192058887,
        "post_S_sen": 4.1663709675362295,
        "post_DDR": 0.035789058341352986,
        "post_BCL2A1_z": -0.18181484127915193,
        "delta_MCL1_z": 1.7373046656403557,
        "post_EMT_z": 0.44326565209960356,
    }
    r_d2_missing = client.post(
        "/api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false",
        json=eoc153_missing_z,
    )
    assert r_d2_missing.status_code == 200
    b_d2_missing = r_d2_missing.json()
    assert b_d2_missing["door_state"] == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert len(b_d2_missing["ranked_drugs"]) == 0
    assert len(b_d2_missing["not_assessable_drugs"]) == 8
    for d in b_d2_missing["not_assessable_drugs"]:
        assert d["gate_status"] == "NOT_ASSESSABLE_MISSING_INPUT"
        assert d["composite_score"] == 0.0

    # (b) Explicit Tier-2 gene z-scores supplied -> full Pillar E v14/v12 Door-2 molecular ranking
    eoc153_post_nact = {
        **eoc153_missing_z,
        "z_BCL2L1": 1.80,
        "z_PMAIP1": 1.40,
        "z_MCL1": -0.80,
        "z_VDR": 0.80,
        "z_RXRA": 0.60,
        "z_EPHA2": 0.50,
        "z_SRC": 0.50,
        "z_FERMT2": 0.50,
        "z_PTK2": 0.50,
        "z_RICTOR": 0.40,
        "z_TUBB3": 0.40,
    }
    r_d2 = client.post(
        "/api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false",
        json=eoc153_post_nact,
    )
    assert r_d2.status_code == 200
    b_d2 = r_d2.json()
    # Receipt: hunter Gate5 verbatim TestClient top-level fields
    def _gate5_receipt(bundle: dict) -> dict:
        return {
            "door_state": bundle["door_state"],
            "ranked_drugs": [d["drug_name"] for d in bundle["ranked_drugs"]],
            "ranked_trials_8d_n": len(bundle["ranked_trials_8d"]),
            "ranked_trials_8d_ids": [t["cohort_id"] for t in bundle["ranked_trials_8d"]],
            "contraindicated_blacklist": [d["drug_name"] for d in bundle["contraindicated_blacklist"]],
        }

    print("GATE5_BUNDLE_DAY0", _gate5_receipt(b_day0))
    print("GATE5_BUNDLE_CASEB", _gate5_receipt(b_d2))
    assert b_d2["door_state"] == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert len(b_d2["ranked_drugs"]) == 9  # admissible Door-2 menu, Pillar E v14 ridge
    l1_d2 = b_d2["levels"]["L1"]["efficacy"]["drugs"]
    assert [d["drug_name"] for d in l1_d2] == [d["drug_name"] for d in b_d2["bedside_clinical_drugs"]]
    l1_blob = " ".join(d["drug_name"] for d in l1_d2)
    for banned in ("WEHI-539", "ABT-737", "WYE-125132", "Paricalcitol", "Everolimus", "Dasatinib"):
        assert banned not in l1_blob
    phase0 = [d["drug_name"] for d in b_d2["preclinical_mechanistic_probes"]]
    assert any("WEHI-539" in n for n in phase0)
    assert any("ABT-737" in n for n in phase0)
    assert any("WYE-125132" in n for n in phase0)
    clinical = [
        d for d in b_d2["ranked_drugs"]
        if int((d.get("statistical_receipts") or {}).get("max_clinical_phase") or 0) >= 1
    ]
    clinical.sort(key=lambda d: -float((d.get("statistical_receipts") or {}).get("clinical_utility_score") or 0.0))
    assert "DT2216" in clinical[0]["drug_name"]
    assert clinical[0]["statistical_receipts"]["clinical_utility_score"] > 0.50
    pari = next(d for d in clinical if "Paricalcitol" in d["drug_name"])
    ever = next(d for d in clinical if "Everolimus" in d["drug_name"])
    assert clinical[0]["statistical_receipts"]["clinical_utility_score"] > pari["statistical_receipts"]["clinical_utility_score"]
    assert clinical[0]["statistical_receipts"]["clinical_utility_score"] > ever["statistical_receipts"]["clinical_utility_score"]
    assert all(
        d["gate_status"] == "DOOR_2_TARGET_PERSONALIZED" and d["composite_score"] > 0.0
        for d in b_d2["ranked_drugs"]
    )
    d2_names = [d["drug_name"] for d in b_d2["ranked_drugs"]]
    # Navitoclax (oral BH3 mimetic) is scored on its own trained head; DT2216 (BCL-XL PROTAC) has no
    # Pillar E head and must not inherit Navitoclax's score under a stapled name.
    assert any(n.startswith("Navitoclax (ABT-263") for n in d2_names)
    assert not any("Navitoclax / DT2216" in n for n in d2_names)
    dt_rows = [d for d in b_d2["ranked_drugs"] if "DT2216" in d["drug_name"]]
    nav_rows = [d for d in b_d2["ranked_drugs"] if d["drug_name"].startswith("Navitoclax (ABT-263")]
    assert len(dt_rows) == 1 and len(nav_rows) == 1
    assert dt_rows[0]["composite_score"] != nav_rows[0]["composite_score"]
    assert any("Paricalcitol" in n for n in d2_names)
    assert not any("TW-37" in n for n in d2_names)
    assert not any("Vismodegib" in n for n in d2_names)
    assert len(b_d2["ranked_trials_8d"]) >= 1
    tw37_bl = next(item for item in b_d2["contraindicated_blacklist"] if "TW-37" in item["drug_name"])
    assert tw37_bl["admissible"] is False
    assert tw37_bl["pooled_consensus_n42_door2b_rho"] == pytest.approx(-0.37185, abs=1e-4)
    assert {"Vismodegib", "Venetoclax", "Vorinostat", "Atorvastatin", "Olaparib"} <= {
        item["drug_name"] for item in b_d2["contraindicated_blacklist"]
    }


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
    assert "Dasatinib" in resp.ranked_drugs[0].drug_name
    bl = {b["drug_name"] for b in resp.blacklisted_drugs}
    assert "Vismodegib" in bl
    assert "Venetoclax" in bl
    assert "Vorinostat" in bl
    assert "Olaparib" in bl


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
    assert "Ceralasertib" in ak.ranked_drugs[0].drug_name
    gem_bev = next(d for d in ak.ranked_drugs if d.drug_name == "Gemcitabine + Carboplatin + Bevacizumab")
    assert gem_bev.composite_score < ak.ranked_drugs[0].composite_score
    assert gem_bev.statistical_receipts.get("platinum_combo_gamma_suppressed") is True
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


def test_pass1_seams_1_to_7_and_ak_profile_end_to_end():
    """Verify Seams 1-7 fixes and Patient AK L1 score_therapy_fit_v4 contract."""
    from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE
    from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix
    from api.services.therapy_fit_v4.empirical_admissibility import get_statistical_admissibility_operator
    from api.services.therapy_fit_v4.v14_orthogonal_subgates import compute_v14_orthogonal_subgates
    from api.services.therapy_fit_v4.schemas import PGxProfile

    # Seam 1: DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE + post_DDR_proxy_4 coalescing
    from api.services.therapy_fit_v4.two_door_arbiter import DDR_CUT

    assert DDR_CUT == pytest.approx(0.05212375)
    door0 = score_therapy_fit_v4(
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
    assert door0.active_door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE"
    assert door0.two_door_arbiter_receipt["cutpoints"]["post_DDR"] == pytest.approx(0.05212375)

    # Seam 2: CRC vs non-CRC/LUAD lineage OLS + chr20q12 TOP1 CNA dosage shift
    from api.services.therapy_fit_v4.v14_orthogonal_subgates import residualize_slfn11_stromal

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
    assert str(crc_res.two_door_arbiter_receipt["slfn11_stromal_deconvolution"]["ols_model_used"]).startswith("crc_tcga_n483")

    # Seam 3: EPV < 5.0 statistical quarantine + imputed_missing_genes tracking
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

    # Seam 4 & 5: ClinVar pathogenic vs somatic VUS unscored + MBD4 zygosity + combo diminishing gamma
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

    ov_combo = mat.compute_noisy_or_regimen_hazard(
        variants=[{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "classification": "pathogenic", "zygosity": "homozygous"}],
        drug_names=["gemcitabine", "carboplatin"],
        regimen_mode="combination",
    )
    non_ov_combo = mat.compute_noisy_or_regimen_hazard(
        variants=[{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "classification": "pathogenic", "zygosity": "homozygous"}],
        drug_names=["gemcitabine", "pembrolizumab"],
        regimen_mode="combination",
    )
    assert ov_combo["ranked_combinations"][0]["combo_diminishing_gamma"] == pytest.approx(0.10)
    assert non_ov_combo["ranked_combinations"][0]["combo_diminishing_gamma"] == pytest.approx(0.35)
    assert len(ov_combo["ranked_monotherapies"]) == 2

    # Seam 6 & Patient AK L1 E2E: hammer_and_anvil + FOLR1 gate + TMB assay-lock + Proteinuria hold + MANS
    ak_tc = AYESHA_BASE_PROFILE["tumor_context"]
    ak_res = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="AK",
            cancer_type="ovarian",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(
                germline_homozygous_mans=True,
                mutations=list(AYESHA_BASE_PROFILE["germline_mutations"]) + list(AYESHA_BASE_PROFILE["somatic_mutations"]),
                msi_status=ak_tc["msi_status"],
                pdl1_status=ak_tc["pd_l1_status"],
                pdl1_cps=ak_tc["pd_l1_cps"],
                folr1_ihc_status=ak_tc["folr1_ihc_status"],
                folr1_ihc_pct=ak_tc["folr1_ihc_pct"],
                pgx=PGxProfile(),
            ),
            patient_country=AYESHA_BASE_PROFILE.get("country"),
            patient_location=AYESHA_BASE_PROFILE.get("location"),
            tier3_kinetics=Tier3KineticsInput(
                bevacizumab_contraindicated_reason="PROTEINURIA",
                prior_platinum_cycles=4,
            ),
            sae_features=dict(AYESHA_BASE_PROFILE["sae_features"]["features"]),
        )
    )
    assert ak_res.hammer_and_anvil_protocol is not None
    assert ak_res.hammer_and_anvil_protocol["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"
    assert len(ak_res.ranked_monotherapies) > 0
    assert len(ak_res.ranked_combinations) > 0

    by_name = {d.drug_name: d for d in ak_res.ranked_drugs}
    assert "Ceralasertib" in ak_res.ranked_drugs[0].drug_name
    assert any("Bevacizumab Withheld — Proteinuria Clinical Hold" in name for name in by_name)
    gem_hold = next(d for name, d in by_name.items() if "Proteinuria Clinical Hold" in name)
    assert gem_hold.composite_score < ak_res.ranked_drugs[0].composite_score
    assert not any("Pembrolizumab" in name for name in by_name)
    pembro_row = next(d for d in ak_res.not_assessable_drugs if "Pembrolizumab" in d.drug_name)
    assert pembro_row.gate_status == "NOT_ASSESSABLE_NEEDS_SOMATIC_TMB"
    assert pembro_row.composite_score == 0.0
    assert ak_res.patient_8d_vector["d2_hibernation_sen"] == pytest.approx(0.0)
    dt_row = next(d for d in ak_res.not_assessable_drugs if "DT2216" in d.drug_name)
    assert dt_row.gate_status == "NOT_ASSESSABLE_NEEDS_POST_CYCLE4_RNA"
    assert dt_row.statistical_receipts.get("assay_locked_score") is None
    assert all(d.composite_score > 0.0 for d in ak_res.ranked_drugs)
    for adc_key in ("Mirvetuximab", "Sofetabart"):
        assert not any(adc_key in name for name in by_name)
        assert not any(adc_key in d.drug_name for d in ak_res.bedside_clinical_drugs)
        adc_row = next(b for b in ak_res.blacklisted_drugs if adc_key in str(b.get("drug_name")))
        assert adc_row["status"] == "FOLR1_NEGATIVE_INELIGIBLE"
        assert adc_row["composite_score"] == 0.0
    # CDH6 ADC is not a FOLR1 drug: missing CDH6 IHC is not-assessable, not contraindicated.
    assert not any("Raludotatug" in str(b.get("drug_name")) for b in ak_res.blacklisted_drugs)
    ralu_row = next(d for d in ak_res.not_assessable_drugs if "Raludotatug" in d.drug_name)
    assert ralu_row.gate_status == "NOT_ASSESSABLE_NEEDS_CDH6_IHC"

    gem_row = next(d for name, d in by_name.items() if "Gemcitabine + Carboplatin" in name)
    mans_caution = gem_row.statistical_receipts.get("mans_homozygous_myelosuppression_caution") or {}
    assert mans_caution.get("flag") == "MANS_HOMOZYGOUS_MYELOSUPPRESSION_MONITORING"
    trials_609 = (ak_res.pan_cancer_routing or {}).get("ranked_trials_609_top10") or []
    assert len(trials_609) > 0
    top_ids = [t.get("nct_id") for t in trials_609]
    assert "NCT06666270" not in top_ids
    assert "NCT07213804" not in top_ids
    assert "NCT07059845" not in top_ids
    blob = " ".join(
        f"{t.get('nct_id')} {t.get('title')} {' '.join(t.get('matched_targeted_drivers') or [])}"
        for t in trials_609
    ).lower()
    assert "olaparib" not in blob and "niraparib" not in blob and "parp" not in blob
    assert "bevacizumab" not in blob and "avastin" not in blob
    assert trials_609[0].get("has_patient_country_site") is True or "United States" in (trials_609[0].get("countries") or [])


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
    assert resp.ranked_drugs
    assert resp.patient_8d_vector["d2_hibernation_sen"] == pytest.approx(0.0, abs=1e-6)




