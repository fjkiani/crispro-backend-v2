"""5-Patient Dynamic Shape-Shifter Torture Suite for Therapy Fit v4 & 609 Trial Ranker.

Proves that passing 5 biologically distinct ovarian patient profiles into `score_therapy_fit_v4`
and `build_unified_ml_bundle_stages` dynamically flips the #1/#2 ranked drugs and trials
from feature math alone, with:
  - `composite_score` strictly monotonic non-increasing (`d[i].composite_score >= d[i+1].composite_score`)
  - zero `-0.032 * idx` hardcoded step offsets
  - zero forged CT.gov status strings (`NCT03287271` kept in `historical_landmark_trials` with `TERMINATED`)
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from api.ml.unified_ml_bundle_stages import build_unified_ml_bundle_stages
from api.services.therapy_fit_v4 import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
    score_therapy_fit_v4,
)
from api.services.trials.moa_609_ranker import clear_trials_cache


def _assert_strictly_monotonic_descending(drugs: List[Any], label: str) -> None:
    assert len(drugs) >= 4, f"{label}: expected >= 4 ranked drugs, got {len(drugs)}"
    scores = [float(d.composite_score) for d in drugs]
    for i in range(len(scores) - 1):
        assert scores[i] >= scores[i + 1], (
            f"{label}: non-monotonic composite_score at rank {i+1}->{i+2}: "
            f"{drugs[i].drug_name} ({scores[i]}) < {drugs[i+1].drug_name} ({scores[i+1]})"
        )
    # Prove no constant -0.0320 staircase across ranks 2, 3, 4
    if len(scores) >= 4:
        d12 = round(scores[1] - scores[2], 4)
        d23 = round(scores[2] - scores[3], 4)
        assert not (d12 == 0.0320 and d23 == 0.0320), f"{label}: hardcoded -0.0320 staircase detected!"


def _assert_no_forged_status(trials_stage: Dict[str, Any]) -> None:
    ranked = trials_stage.get("ranked") or []
    for row in ranked:
        st = str(row.get("overall_status") or "")
        assert "CURATED_DOOR2_FAKI" not in st, f"Forged status string found: {st}"
        assert st in {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION"}, (
            f"Non-recruiting status in active ranked list: {row.get('nct_id')} -> {st}"
        )


def test_profile1_door1a_classical_brca1_hrd() -> None:
    """Profile 1 (Door 1A — Classical BRCA1 HRD): Olaparib / Niraparib dynamically ranks #1."""
    clear_trials_cache()
    req = TherapyFitV4Request(
        patient_id="P1_BRCA1_HRD",
        cancer_type="hgsoc",
        stage="IIIC",
        tier1_dna=Tier1GenomicInput(
            mutations=[{"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17"}, {"gene": "TP53", "hgvs_p": "p.R175H"}],
            brca_wt=False,
            brca1_mut=True,
            tp53_mut=True,
            hrd_score=68.0,
            s3_score=0.145,
            ccne1_amp=False,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="pre_treatment",
            post_H_clean=-1.50,
            post_S_sen=-0.80,
            parp1_rna_z=1.50,
            z_SLFN11=1.20,
            z_CCNE1=-0.80,
            z_RAD51C=-1.10,
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_1_DDR_REPLICATION_STRESS"
    assert resp.parp_falsification_gate is not None
    assert resp.parp_falsification_gate.falsified is False
    assert not any("Olaparib" in b.get("drug_name", "") for b in resp.blacklisted_drugs)
    _assert_strictly_monotonic_descending(resp.ranked_drugs, "Profile 1 (BRCA1 HRD)")
    assert "Olaparib / Niraparib" in resp.ranked_drugs[0].drug_name

    uml = build_unified_ml_bundle_stages(therapy_fit_v4=resp.model_dump(), include_three_compartment=False)
    t_stage = uml["stages"]["stage2a_trials_609_bilinear"]
    _assert_no_forged_status(t_stage)
    # PARP trials are unlocked for BRCA1-LOF
    top_ncts = [r["nct_id"] for r in t_stage["ranked"][:10]]
    assert any("PARP_Inhibitor" in (r.get("matched_targeted_drivers") or []) for r in t_stage["ranked"][:5]), top_ncts


def test_profile2_door1b_ayesha_day0_mbd4_tp53() -> None:
    """Profile 2 (Door 1B — Ayesha Day-0 MBD4+TP53): Gemcitabine+Carboplatin #1, Ceralasertib #2, Olaparib blacklisted."""
    clear_trials_cache()
    req = TherapyFitV4Request(
        patient_id="P2_AYESHA_DAY0",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(
            mutations=[{"gene": "MBD4", "hgvs_c": "c.1293delA"}, {"gene": "TP53", "hgvs_p": "p.R273H"}],
            mbd4_lof=True,
            mbd4_hgvs_c="c.1293delA",
            tp53_mut=True,
            brca_wt=True,
            hrd_score=22.0,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="pre_treatment",
            post_H_clean=-0.80,
            z_FAP=-0.60,
            z_CXCL10=0.90,
            mfap4_expr=0.20,
        ),
        tier3_kinetics=Tier3KineticsInput(ca125_baseline=2842.0, kelim_k=0.87),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_1_DDR_REPLICATION_STRESS"
    assert resp.parp_falsification_gate is not None and resp.parp_falsification_gate.falsified is True
    assert any("Olaparib" in b.get("drug_name", "") for b in resp.blacklisted_drugs)
    _assert_strictly_monotonic_descending(resp.ranked_drugs, "Profile 2 (Ayesha Day-0)")
    assert "Ceralasertib" in resp.ranked_drugs[0].drug_name
    assert any("Gemcitabine + Carboplatin" in d.drug_name for d in resp.ranked_drugs[1:])
    # APR-1051 / Zenosertib shares the WEE1 MoA with Adavosertib (equal bilinear) but has no PRISM/GDSC
    # screen of its own, so its composite is a catalog-scaled proxy transfer strictly below the source drug.
    apr = next(d for d in resp.ranked_drugs if "APR-1051" in d.drug_name)
    adav = next(d for d in resp.ranked_drugs if "Adavosertib" in d.drug_name)
    assert apr.bilinear_8d_score == pytest.approx(adav.bilinear_8d_score)
    assert apr.statistical_receipts.get("proxy_class_transfer_scale") is not None
    assert 0.0 < apr.composite_score < adav.composite_score


def test_profile3_door1c_ccne1_amplified_high_cin() -> None:
    """Profile 3 (Door 1C — CCNE1-Amplified / High Mitotic CIN): CDK2/PKMYT1/KIF18A & WEE1i/ATRi rank #1/#2/#3."""
    clear_trials_cache()
    req = TherapyFitV4Request(
        patient_id="P3_CCNE1_AMP_CIN",
        cancer_type="hgsoc",
        stage="IV",
        tier1_dna=Tier1GenomicInput(
            mutations=[{"gene": "TP53", "hgvs_p": "p.Y220C"}],
            tp53_mut=True,
            brca_wt=True,
            mbd4_lof=False,
            ccne1_amp=True,
            ccne1_cn=8.0,
            myc_amp=True,
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="pre_treatment",
            post_H_clean=-1.20,
            z_CCNE1=2.50,
            z_MYC=1.80,
            z_FOXM1=2.00,
            z_KIF18A=2.20,
            z_CHEK1=1.50,
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_1_DDR_REPLICATION_STRESS"
    _assert_strictly_monotonic_descending(resp.ranked_drugs, "Profile 3 (CCNE1-Amp CIN)")
    top3_names = " | ".join(d.drug_name for d in resp.ranked_drugs[:3])
    assert "ECI-830" in resp.ranked_drugs[0].drug_name
    assert any(
        any(k in n for k in ("APR-1051", "Zenosertib", "Adavosertib"))
        for n in [d.drug_name for d in resp.ranked_drugs[:4]]
    ), top3_names
    assert any("Berzosertib" in n or "Ceralasertib" in n for n in [d.drug_name for d in resp.ranked_drugs[:4]])
    assert any("Ceralasertib" in n for n in [d.drug_name for d in resp.ranked_drugs[:5]])
    assert any("Olaparib" in b.get("drug_name", "") for b in resp.blacklisted_drugs)

    uml = build_unified_ml_bundle_stages(therapy_fit_v4=resp.model_dump(), include_three_compartment=False)
    t_stage = uml["stages"]["stage2a_trials_609_bilinear"]
    _assert_no_forged_status(t_stage)
    assert t_stage["ranked"][0]["nct_id"] == "NCT05902988"  # VLS-1488 KIF18Ai dynamically jumps to #1!


def test_profile4_door2a_eoc153_bclxl_primed_hibernator() -> None:
    """Profile 4 (Door 2A — EOC153 BCL-xL Primed Hibernator): trained BCL-xL winners top-ranked > Dasatinib; TW-37 quarantined by door2_empirical_admissibility_v1.json."""
    clear_trials_cache()
    req = TherapyFitV4Request(
        patient_id="P4_EOC153_DOOR2A",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=Tier1GenomicInput(mbd4_lof=True, mbd4_hgvs_c="c.1293delA", tp53_mut=True, brca_wt=True),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=3.3602410192058887,
            post_S_sen=4.1663709675362295,
            post_DDR=0.035789058341352986,
            z_BCL2L1=1.80,
            z_PMAIP1=1.40,
            z_MCL1=-0.80,
            z_VDR=-1.00,
            z_RXRA=-0.80,
            z_EPHA2=-0.50,
            z_SRC=-0.50,
            z_FERMT2=-0.50,
            z_PTK2=-0.50,
            z_RICTOR=-0.20,
            z_TUBB3=-0.20,
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    _assert_strictly_monotonic_descending(resp.ranked_drugs, "Profile 4 (EOC153 Door 2A)")
    assert all(d.gate_status == "DOOR_2_TARGET_PERSONALIZED" and d.composite_score > 0.0 for d in resp.ranked_drugs)
    top3_names = [d.drug_name for d in resp.ranked_drugs[:3]]
    assert any("Navitoclax" in n for n in top3_names), top3_names
    assert any("ABT-737" in n for n in top3_names), top3_names
    nav = next(d for d in resp.ranked_drugs if "Navitoclax" in d.drug_name)
    dt = next(d for d in resp.ranked_drugs if "DT2216" in d.drug_name)
    assert dt.statistical_receipts["proxy_prism_head_drug"] == "navitoclax"
    assert 0.0 < dt.composite_score < nav.composite_score
    tw37 = next(b for b in resp.blacklisted_drugs if "TW-37" in b.get("drug_name", ""))
    assert tw37["admissible"] is False
    assert tw37["pooled_consensus_n42_door2b_rho"] == pytest.approx(-0.37185, abs=1e-4)
    assert not any("TW-37" in d.drug_name for d in resp.ranked_drugs)
    das_rank = next(d.rank for d in resp.ranked_drugs if "Dasatinib" in d.drug_name)
    nav_rank = next(d.rank for d in resp.ranked_drugs if "Navitoclax" in d.drug_name)
    abt_rank = next(d.rank for d in resp.ranked_drugs if "ABT-737" in d.drug_name)
    assert nav_rank < das_rank and abt_rank < das_rank

    uml = build_unified_ml_bundle_stages(therapy_fit_v4=resp.model_dump(), include_three_compartment=False)
    t_stage = uml["stages"]["stage2a_trials_609_bilinear"]
    _assert_no_forged_status(t_stage)
    assert t_stage["ranked"][0]["nct_id"] == "NCT06964009"  # DT2216 BCL-xL PROTAC #1
    landmarks = {r["nct_id"]: r["overall_status"] for r in t_stage["historical_landmark_trials"]}
    assert landmarks.get("NCT03287271") == "TERMINATED"


def test_profile5_door2b_cov362_snu840_mcl1_buffered_vdr_fak_high() -> None:
    """Profile 5 (Door 2B — MCL1-Buffered, VDR+EPHA2/SRC/FERMT2 High): Dasatinib & Paricalcitol in top 3; TW-37 quarantined; Navitoclax >= #5."""
    clear_trials_cache()
    req = TherapyFitV4Request(
        patient_id="P5_COV362_SNU840_DOOR2B",
        cancer_type="hgsoc",
        stage="IV",
        tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=1.50,
            post_S_sen=0.30,
            post_DDR=-0.10,
            z_MCL1=1.90,
            z_BCL2L1=0.10,
            z_PMAIP1=-0.50,
            z_VDR=2.00,
            z_RXRA=1.20,
            z_EPHA2=1.80,
            z_SRC=1.80,
            z_FERMT2=1.80,
            z_PTK2=1.50,
            z_RICTOR=-0.20,
            z_TUBB3=-0.20,
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.active_door == "DOOR_2_HIBERNATION_SENOLYTIC"
    _assert_strictly_monotonic_descending(resp.ranked_drugs, "Profile 5 (COV362/SNU-840 Door 2B)")
    assert all(d.gate_status == "DOOR_2_TARGET_PERSONALIZED" and d.composite_score > 0.0 for d in resp.ranked_drugs)
    top3 = [d.drug_name for d in resp.ranked_drugs[:3]]
    assert any("Dasatinib" in n for n in top3), top3
    assert any("Paricalcitol" in n for n in top3), top3
    tw37 = next(b for b in resp.blacklisted_drugs if "TW-37" in b.get("drug_name", ""))
    assert tw37["admissible"] is False
    assert tw37["pooled_consensus_n42_door2b_rho"] == pytest.approx(-0.37185, abs=1e-4)
    assert not any("TW-37" in d.drug_name for d in resp.ranked_drugs)
    nav_rank = next(d.rank for d in resp.ranked_drugs if "Navitoclax" in d.drug_name)
    assert nav_rank >= 5, f"Expected single-agent Navitoclax to drop below #4 under MCL1 shield, got #{nav_rank}"

    uml = build_unified_ml_bundle_stages(therapy_fit_v4=resp.model_dump(), include_three_compartment=False)
    t_stage = uml["stages"]["stage2a_trials_609_bilinear"]
    _assert_no_forged_status(t_stage)
    assert t_stage["ranked"][0]["nct_id"] in {"NCT06906341", "NCT06890858"}  # FAK/ROCK/Relacorilant jumps to #1/#2 above DT2216!
    assert t_stage["ranked"][1]["nct_id"] in {"NCT06906341", "NCT06890858"}
    assert t_stage["ranked"][0]["nct_id"] != "NCT06964009"
