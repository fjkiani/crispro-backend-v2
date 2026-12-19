"""Therapy Fit v4 AK profile + HTTP bundle contract tests."""
from __future__ import annotations

import pytest

from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE
from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.schemas import PGxProfile
from fastapi.testclient import TestClient

_EOC153_POST_NACT_BASE = {
    "post_H_clean": 3.3602410192058887,
    "post_S_sen": 4.1663709675362295,
    "post_DDR": 0.035789058341352986,
    "post_BCL2A1_z": -0.18181484127915193,
    "delta_MCL1_z": 1.7373046656403557,
    "post_EMT_z": 0.44326565209960356,
}

_EOC153_DOOR2_Z = {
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


def test_fastapi_endpoints_v4_score(therapy_fit_test_client: TestClient) -> None:
    """Assert /api/ayesha/therapy-fit/v4/score and /api/v1/therapy-fit/score return valid v4 contracts."""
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
    r1 = therapy_fit_test_client.post("/api/ayesha/therapy-fit/v4/score", json=payload)
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["contract_version"] == "therapy_fit_v4.0"
    assert data1["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"
    assert "Gemcitabine + Carboplatin" in data1["ranked_drugs"][0]["drug_name"]
    gem_row = data1["ranked_drugs"][0]
    assert "platinum_component_weight" not in (gem_row.get("statistical_receipts") or {})

    r2 = therapy_fit_test_client.post("/api/v1/therapy-fit/score", json=payload)
    assert r2.status_code == 200
    assert r2.json()["parp_falsification_gate"]["status"] == "GENOTYPE_FALSIFIED"


def test_patient_ak_l1_e2e_contract() -> None:
    """Patient AK L1 engine contract: hammer/anvil, combo rank, PGx holds, monotherapy order, trial exclusions."""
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
    assert "Gemcitabine + Carboplatin" in ak_res.ranked_drugs[0].drug_name
    assert "Proteinuria Clinical Hold" in ak_res.ranked_drugs[0].drug_name
    assert ak_res.patient_8d_vector["d2_hibernation_sen"] == pytest.approx(0.0)

    monos = ak_res.ranked_monotherapies
    cera_idx = next(i for i, d in enumerate(monos) if "Ceralasertib" in d.drug_name)
    gem_idx = next(i for i, d in enumerate(monos) if d.drug_name.lower() == "gemcitabine")
    assert cera_idx < gem_idx

    by_name = {d.drug_name: d for d in ak_res.ranked_drugs}
    assert not any("Pembrolizumab" in name for name in by_name)
    pembro_row = next(d for d in ak_res.not_assessable_drugs if "Pembrolizumab" in d.drug_name)
    assert pembro_row.gate_status == "NOT_ASSESSABLE_NEEDS_SOMATIC_TMB"
    assert pembro_row.composite_score == 0.0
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
    assert "NCT04516447" not in top_ids
    blob = " ".join(
        f"{t.get('nct_id')} {t.get('title') or ''} "
        f"{' '.join(t.get('matched_targeted_drivers') or [])} "
        f"{' '.join(k for k, v in (t.get('moa_24d_weights') or {}).items() if float(v or 0) > 0)}"
        for t in trials_609
    ).lower()
    assert "olaparib" not in blob and "niraparib" not in blob and "parp" not in blob
    assert "bevacizumab" not in blob and "avastin" not in blob
    for t in trials_609:
        w24 = t.get("moa_24d_weights") or {}
        assert float(w24.get("Anti_VEGF_Bev", 0)) == 0.0
        assert float(w24.get("Anti_VEGF_Bevacizumab", 0)) == 0.0
    assert trials_609[0].get("has_patient_country_site") is True or "United States" in (trials_609[0].get("countries") or [])


def test_bundle_day0_door1(bundle_test_client: TestClient) -> None:
    r_day0 = bundle_test_client.post("/api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false", json={})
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
    assert "Gemcitabine + Carboplatin" in b_day0["ranked_drugs"][0]["drug_name"]
    assert "Gemcitabine + Carboplatin" in l1_names[0]
    assert len(b_day0["ranked_trials_8d"]) >= 1
    assert any("Olaparib" in item["drug_name"] for item in b_day0["contraindicated_blacklist"])


def test_bundle_post_nact_door2_missing_z(bundle_test_client: TestClient) -> None:
    r_d2_missing = bundle_test_client.post(
        "/api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false",
        json=dict(_EOC153_POST_NACT_BASE),
    )
    assert r_d2_missing.status_code == 200
    b_d2_missing = r_d2_missing.json()
    assert b_d2_missing["door_state"] == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert len(b_d2_missing["ranked_drugs"]) == 0
    assert len(b_d2_missing["not_assessable_drugs"]) == 8
    for d in b_d2_missing["not_assessable_drugs"]:
        assert d["gate_status"] == "NOT_ASSESSABLE_MISSING_INPUT"
        assert d["composite_score"] == 0.0


def test_bundle_post_nact_door2_full_z(bundle_test_client: TestClient) -> None:
    r_d2 = bundle_test_client.post(
        "/api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false",
        json={**_EOC153_POST_NACT_BASE, **_EOC153_DOOR2_Z},
    )
    assert r_d2.status_code == 200
    b_d2 = r_d2.json()
    assert b_d2["door_state"] == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert len(b_d2["ranked_drugs"]) == 9
    l1_d2 = b_d2["levels"]["L1"]["efficacy"]["drugs"]
    bedside_d2 = b_d2["bedside_clinical_drugs"]
    assert len(l1_d2) >= 1, (
        f"L1 bedside efficacy.drugs empty (ranked_n={len(b_d2['ranked_drugs'])}, "
        f"bedside_n={len(bedside_d2)})"
    )
    assert any("DT2216" in d["drug_name"] for d in l1_d2), (
        f"DT2216 missing from L1 bedside menu: {[d['drug_name'] for d in l1_d2]}"
    )
    assert [d["drug_name"] for d in l1_d2] == [d["drug_name"] for d in bedside_d2]
    l1_blob = " ".join(d["drug_name"] for d in l1_d2)
    for banned in ("WEHI-539", "ABT-737", "WYE-125132", "Paricalcitol", "Everolimus", "Dasatinib"):
        assert banned not in l1_blob

    l1_names = [d["drug_name"] for d in l1_d2]
    if "DT2216" not in l1_names[0]:
        pytest.fail(f"DT2216 not first in L1 bedside ordering (actual L1 order): {l1_names}")

    dt_bed = next(d for d in bedside_d2 if "DT2216" in d["drug_name"])
    assert dt_bed["statistical_receipts"]["clinical_utility_score"] > 0.50
    dt_l1 = next(d for d in l1_d2 if "DT2216" in d["drug_name"])
    assert dt_l1["statistical_receipts"]["clinical_utility_score"] > 0.50

    phase0 = [d["drug_name"] for d in b_d2["preclinical_mechanistic_probes"]]
    assert any("WEHI-539" in n for n in phase0)
    assert any("ABT-737" in n for n in phase0)
    assert any("WYE-125132" in n for n in phase0)

    clinical = [
        d for d in b_d2["ranked_drugs"]
        if int((d.get("statistical_receipts") or {}).get("max_clinical_phase") or 0) >= 1
    ]
    clinical.sort(
        key=lambda d: -float((d.get("statistical_receipts") or {}).get("clinical_utility_score") or 0.0)
    )
    assert "DT2216" in clinical[0]["drug_name"]
    assert clinical[0]["statistical_receipts"]["clinical_utility_score"] > 0.50
    pari = next(d for d in clinical if "Paricalcitol" in d["drug_name"])
    ever = next(d for d in clinical if "Everolimus" in d["drug_name"])
    assert (
        clinical[0]["statistical_receipts"]["clinical_utility_score"]
        > pari["statistical_receipts"]["clinical_utility_score"]
    )
    assert (
        clinical[0]["statistical_receipts"]["clinical_utility_score"]
        > ever["statistical_receipts"]["clinical_utility_score"]
    )

    assert all(
        d["gate_status"] == "DOOR_2_TARGET_PERSONALIZED" and d["composite_score"] > 0.0
        for d in b_d2["ranked_drugs"]
    )
    d2_names = [d["drug_name"] for d in b_d2["ranked_drugs"]]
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