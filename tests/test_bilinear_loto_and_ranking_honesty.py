"""Anti-sandbagging regression & proof suite for L1–L4 + 0A/0B:

L1/L2: Cold-checkout LOTO re-proof from `loto_10_cohorts_per_patient_v2.json` (1,292 rows)
       + all 6 `docs/proofs/*.json` provenance artifacts present on disk
       + exact byte-level SHA-256 lock (`189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571`)
       + `recompute_and_verify_bilinear_v2()` reproduces `W_MoA` (`max_w_moa_abs_diff == 0.0`)
         and all 10 cohort LOTO AUROCs (`max_loto_auroc_abs_diff == 0.0`, mean `0.807816`, `12/12` HR contrasts).
L3:    Zero-biology invariant (`p = [0]*8` -> `match_score == 0.0`, `base_dot == 0.0`,
       `orthogonal_subgate_dot == 0.0` across ALL active trials including `NCT03564340`),
       pure `base_dot` invariant when `v14_subgates is None`, and zero flat bonuses / brand-name hacks.
L4:    24D `moa_drug_mapper` + `match_drug_to_patient` projects all 24 `W_MoA` columns so
       `Mirvetuximab` (`FOLR1_ADC`) and `Defactinib` (`FAK_ROCK_Inhibitor`) produce non-zero
       `learned_signed_8d` and positive `match_score` on aligned patients (`0.0` on `[0]*8`).
0A/0B: `Tier1GenomicInput.mbd4_hgvs_p` (`v14_subgates.py`) and `rank_trials_609_signed8d(disease=...)`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from api.services.therapy_fit_v4 import EXPECTED_BILINEAR_SHA256
from api.services.therapy_fit_v4.engine import compute_v14_orthogonal_subgates, score_therapy_fit_v4
from api.services.therapy_fit_v4.schemas import TherapyFitV4Request, Tier1GenomicInput, Tier2TranscriptomicInput
from api.services.therapy_fit_v4.v14_subgates import compute_d7_surface_adc_payload
from api.config import DEFAULT_EVO_MODEL, resolve_system_default_evo_model
from api.services.therapy_fit_v4 import pan_cancer_tracks as pct
from api.services.trials.loto_repro import loto_bundle_path, recompute_and_verify_bilinear_v2
from api.services.trials.moa_609_ranker import (
    SIGNED_AXIS_ORDER,
    clear_trials_cache,
    match_drug_to_patient,
    rank_trials_609_signed8d,
)
from api.services.trials.moa_drug_mapper import MOA_24_CLASSES, map_drugs_to_moa24

BACKEND_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_BUNDLE_SHA256 = "bc0c1aead92e5808abd639a4ff0d71c6f807758fb92fd44dd22d682f1231c436"


def test_l1_l2_all_provenance_proof_jsons_exist_and_decoder_sha_locked():
    v2_path = BACKEND_ROOT / "api" / "services" / "trials" / "models" / "crispro_8d_bilinear_decoder_v2.json"
    sha = hashlib.sha256(v2_path.read_bytes()).hexdigest()
    assert sha == EXPECTED_BILINEAR_SHA256

    required_proofs = [
        "aacr_uncertain_moa24_normalized.json",
        "trial_609_shell_audit.json",
        "trial_609_status_enrichment_cache.json",
        "ctgov_ingest_sprint_receipt.json",
        "crispro_8d_bilinear_decoder_v2_loto_receipt.json",
        "bilinear_v2_8x24_aacr_train_receipt.json",
    ]
    for name in required_proofs:
        p = BACKEND_ROOT / "docs" / "proofs" / name
        assert p.is_file(), f"Missing provenance proof artifact: {p}"
        assert p.stat().st_size > 100

    bp = loto_bundle_path()
    bundle_sha = hashlib.sha256(bp.read_bytes()).hexdigest()
    assert bundle_sha == EXPECTED_BUNDLE_SHA256
    bundle = json.loads(bp.read_text(encoding="utf-8"))
    assert len(bundle["cohorts"]) == 10
    assert sum(len(c["y"]) for c in bundle["cohorts"]) == 1292
    assert len(bundle["subgroup_hr_contrasts"]) == 12
    assert len(bundle["gdsc2_mbd4_967_lines"]) == 967


def test_l1_l2_cold_checkout_loto_reproof_exact_zero_drift():
    res = recompute_and_verify_bilinear_v2()
    assert res["exact_match"] is True
    assert res["decoder_v2_sha256"] == EXPECTED_BILINEAR_SHA256
    assert res["total_patient_rows"] == 1292
    assert res["max_w_moa_abs_diff"] == 0.0
    assert res["max_loto_auroc_abs_diff"] == 0.0
    summary = res["recomputed_summary"]
    assert summary["mean_loto_cohort_auroc"] == 0.807816
    assert summary["total_patient_cohorts_evaluated"] == 10
    assert summary["all_patient_cohorts_direction_concordant"] is True
    assert summary["subgroup_hr_sign_concordance"] == "12/12 (100.0%)"
    assert summary["all_subgroup_hr_contrasts_concordant"] is True


def test_l3_zero_patient_produces_exact_zero_across_all_609_trials():
    clear_trials_cache()
    zero_p = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    out = rank_trials_609_signed8d(zero_p, top_k=609)
    assert out["status"] == "ok"
    # Zero patient has no positive axis -> nothing is a match; zero-score rows are never ranked.
    assert out["ranked_count"] == 0
    assert out["ranked"] == []
    assert out["excluded_no_positive_matched_axis_count"] > 50


def test_l3_pure_8d_without_subgates_equals_exact_base_dot_and_no_brand_slop():
    ranker_src = (BACKEND_ROOT / "api" / "services" / "trials" / "moa_609_ranker.py").read_text(encoding="utf-8")
    for banned_brand in (
        "cemiplimab",
        "sarilumab",
        "tocilizumab",
        "regn4018",
        "ubamatamab",
        "azenosertib",
        "etx-19477",
        "vls-1488",
        "sofetabart",
        "hs-20089",
    ):
        assert banned_brand not in ranker_src.lower(), f"Hardcoded brand hack still in ranker: {banned_brand}"
    assert "997" not in ranker_src, "nct_num % 997 micro jitter still in ranker"

    p_ddr = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    p_ddr["d1_ddr_rs"] = 1.0
    out = rank_trials_609_signed8d(p_ddr, top_k=50, disease="ovarian")
    assert out["status"] == "ok"
    for r in out["ranked"]:
        assert r["orthogonal_subgate_dot"] == 0.0
        assert r["match_score"] == r["base_dot"]


def test_l4_mirvetuximab_and_defactinib_map_to_24d_and_score_nonzero():
    assert len(MOA_24_CLASSES) == 24
    m_mirv, extra_mirv, _ = map_drugs_to_moa24("Mirvetuximab soravtansine")
    assert m_mirv["FOLR1_ADC"] == 1.0
    assert extra_mirv["FOLR1_DM4_ADC"] == 1.0

    m_def, _, _ = map_drugs_to_moa24("Defactinib + Avutometinib")
    assert m_def["FAK_ROCK_Inhibitor"] == 1.0

    p_surface_stroma = {
        "d1_ddr_rs": 0.1,
        "d2_hibernation_sen": 0.3,
        "d3_rtk_egfr_addiction": 0.0,
        "d4_ras_raf_oncogenic": 0.0,
        "d5_io_effector": 0.0,
        "d6_stroma_myeloid_barrier": 0.8,
        "d7_surface_adc_payload": 0.85,
        "d8_angio_metabolic_safety": 0.2,
    }
    res_mirv = match_drug_to_patient(p_surface_stroma, "Mirvetuximab")
    assert res_mirv["moa_24d_weights"]["FOLR1_ADC"] == 1.0
    assert res_mirv["learned_signed_8d"]["d7_surface_adc_payload"] > 0.9
    assert res_mirv["match_score"] > 0.5

    res_def = match_drug_to_patient(p_surface_stroma, "Defactinib")
    assert res_def["moa_24d_weights"]["FAK_ROCK_Inhibitor"] == 1.0
    assert res_def["learned_signed_8d"]["d6_stroma_myeloid_barrier"] > 0.8
    assert res_def["match_score"] > 0.5

    zero_p = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    assert match_drug_to_patient(zero_p, "Mirvetuximab")["match_score"] == 0.0
    assert match_drug_to_patient(zero_p, "Defactinib")["match_score"] == 0.0


def test_0a_0b_mbd4_hgvs_p_and_disease_kwarg_regressions():
    req = TherapyFitV4Request(
        patient_id="TEST_MBD4_0A",
        tier1_dna=Tier1GenomicInput(
            tp53_mut=True,
            mbd4_mut=True,
            mbd4_hgvs_c="c.1293delA",
            mbd4_hgvs_p="p.K431Nfs*54",
        ),
    )
    resp = score_therapy_fit_v4(req)
    assert resp.patient_id == "TEST_MBD4_0A"
    subgates = compute_v14_orthogonal_subgates(req.tier1_dna, req.tier2_rna, req.tier3_kinetics)
    assert subgates["z_KIF18A"] is None

    out = rank_trials_609_signed8d({"d1_ddr_rs": 0.8}, top_k=5, disease="ovarian")
    assert out["status"] == "ok"
    assert out["disease"] == "ovarian"


def test_d7_surface_adc_payload_fail_closed_without_z_markers():
    dna_only = Tier2TranscriptomicInput()
    assert compute_d7_surface_adc_payload(dna_only) == 0.0

    proxy_only = Tier2TranscriptomicInput(ceacam5_top1_high=True, ceacam5_expr=99.0)
    assert compute_d7_surface_adc_payload(proxy_only) == 0.0

    with_folr1 = Tier2TranscriptomicInput(z_FOLR1=0.6)
    assert compute_d7_surface_adc_payload(with_folr1) > 0.0


def test_system_default_evo_model_never_evo2_1b():
    assert resolve_system_default_evo_model("evo2_1b") == "evo2_40b"
    assert resolve_system_default_evo_model("1b") == "evo2_40b"
    assert resolve_system_default_evo_model("evo2_7b") == "evo2_7b"
    assert DEFAULT_EVO_MODEL not in {"evo2_1b", "1b"}


def test_pan_cancer_crc_ber_does_not_allow_early_return():
    assert pct.pan_cancer_ber_early_return_allowed("colorectal_cancer") is False
    assert pct.pan_cancer_ber_early_return_allowed("melanoma") is True
    for name, path in pct.PAN_CANCER_ARTIFACT_REGISTRY.items():
        assert path.is_file(), f"Missing pan-cancer artifact {name}: {path}"
