"""609-trial signed-8D matching (W_MoA bilinear v2 8×24) — RUO.

Pure Bilinear + Homogeneous Orthogonal Subgate Inner Product (Zero Flat Bonuses):
  - When `v14_subgates is None` or `||p||_2 == 0`:
      score = base_dot = p · t_synergy
    so a zero patient `p = [0]*8` yields `match_score == 0.0`, `base_dot == 0.0`,
    `orthogonal_subgate_dot == 0.0` across all 609 trials, and pure 8D calls sort
    strictly by `(base_dot, nct_id)` with zero constant offsets or `micro` jitter.
  - When measured Pillar E v14 orthogonal subgates are supplied (`||p||_2 > 0`):
      score = (p · t_synergy) + (s_orth · m_24)
    where `s_orth · m_24` is strictly homogeneous in measured patient subgates
    (zero constant intercepts, zero drug-brand string lists).

Enforces verbatim CT.gov recruiting status (`RECRUITING` / `NOT_YET_RECRUITING`),
HGSOC disease gates, non-therapeutic gates, and patient `contraindicated_blacklist` gates.
Completed/inactive landmark trials are partitioned into `historical_landmark_trials` (not
`ranked` / not `international_only`) with verbatim CT.gov status.

Zero-patient / ``||p||_2 ≈ 0``: recruiting trials require ≥1 positive matched axis and
``match_score > 0``; pure 8D sorts by ``(-base_dot, -has_patient_metro_site,
-has_patient_country_site, nct_id)`` with no phase-rank tie-break.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from api.services.trials.moa_drug_mapper import (
    infer_cancer_types,
    map_drugs_to_moa15,
    map_drugs_to_moa24,
    narrative_patient_8d_priors,
    normalize_disease_query,
    project_signed_8d,
    trial_eligible_for_disease,
)
from api.services.trials.trial_status_enrichment import (
    ACTIVE_STATUSES,
    HISTORICAL_FAILURE_BENCHMARK_NCTS,
    enriched_status_with_source,
)

SIGNED_AXIS_ORDER = [
    "d1_ddr_rs",
    "d2_hibernation_sen",
    "d3_rtk_egfr_addiction",
    "d4_ras_raf_oncogenic",
    "d5_io_effector",
    "d6_stroma_myeloid_barrier",
    "d7_surface_adc_payload",
    "d8_angio_metabolic_safety",
]

_BACKEND_ROOT = Path(__file__).resolve().parents[3]
_REPO_ROOT = _BACKEND_ROOT.parents[1]
_ADC_RAS_EMPIRICAL_PATH = _BACKEND_ROOT / "api" / "resources" / "models" / "adc_and_ras_two_door_empirical_v1.json"
_EXPECTED_ADC_RAS_EMPIRICAL_SHA256 = (
    "1d1ccd8368fd03bbd8526df4d35d8e3bab8f6cb115767f4257be57e7b8ff1d6a"
)


@lru_cache(maxsize=1)
def _load_adc_ras_empirical_model() -> Dict[str, Any]:
    payload = json.loads(_ADC_RAS_EMPIRICAL_PATH.read_text(encoding="utf-8"))
    core = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    recorded = str(payload.get("canonical_payload_sha256") or "")
    if computed != _EXPECTED_ADC_RAS_EMPIRICAL_SHA256 or recorded != _EXPECTED_ADC_RAS_EMPIRICAL_SHA256:
        raise RuntimeError(
            f"SHA-256 mismatch on adc_and_ras_two_door_empirical_v1.json: "
            f"computed={computed}, recorded={recorded}, expected={_EXPECTED_ADC_RAS_EMPIRICAL_SHA256}"
        )
    return payload

HARD_BLOCK_NCTS: Set[str] = {
    "NCT01970579",  # PAD balloon
    "NCT06836128",  # PCOS
    "NCT04065009",  # Lidocaine IPLA
    "NCT04180579",  # Scalp cooling cap
    "NCT01965379",  # Phosphorus diet
    "NCT03067181",  # Germ cell
    "NCT02896452",  # Astronaut Vision Issues (non-oncology)
    "NCT03408379",  # Intracranial Aneurysm (non-oncology)
    "NCT04032379",  # Idiopathic Intracranial Hypertension (non-oncology)
    "NCT05500391",  # Continuous Glucose Monitoring (non-oncology)
    "NCT06595979",  # Intracranial Infections (non-oncology)
}

HISTORICAL_LANDMARK_NCTS: Set[str] = set(HISTORICAL_FAILURE_BENCHMARK_NCTS) | {
    "NCT03287271",  # ROCKIF VS-6063 FAKi (TERMINATED)
    "NCT05691504",  # Pelcitoclax APG-1252 + Cobimetinib (ACTIVE_NOT_RECRUITING)
    "NCT04616534",  # Elimusertib ATRi (ACTIVE_NOT_RECRUITING)
    "NCT02101775",  # Gemcitabine + Adavosertib (ACTIVE_NOT_RECRUITING)
}

BREAST_ONLY_PATTERNS = re.compile(
    r"\bbreast\b(?!\s*cancer.*ovarian)|\bbreast\s+cancer\b|\bher2\+?\s+breast|\btnbc\b",
    re.I,
)

HGSOC_EPITHELIAL_ALLOW = re.compile(
    r"high.?grade serous|hgsoc|platinum.?resistant ovarian|epithelial ovarian|"
    r"ovarian carcinoma|ovarian cancer(?!.*teratoma)",
    re.I,
)

NON_THERAPEUTIC_INTERVENTION_PATTERNS = [
    r"\blocal anaesth",
    r"\bintra-?peritoneal local",
    r"\bipla-?ovca\b",
    r"\bropivacaine\b",
    r"\bbupivacaine\b",
    r"\blidocaine\b",
    r"\bmarcaine\b",
    r"\bscalp cooling\b",
    r"\bketogenic\b",
]

UNIVERSAL_CONTRAINDICATED_INTERVENTION_PATTERNS = [
    r"\bivermectin\b",
]

_BREAST_ENDOCRINE_CDK_INTERVENTION = re.compile(
    r"\bribociclib\b|\bpalbociclib\b|\babemaciclib\b|\bletrozole\b|\banastrozole\b|"
    r"\bfulvestrant\b|\bexemestane\b|\btamoxifen\b",
    re.I,
)

OVARIAN_HGSOC_CONTRAINDICATED_PATTERNS = [
    r"\bvismodegib\b",
    r"\bvenetoclax\b",
    r"\bvorinostat\b",
    r"\babemaciclib\b",
    r"\bpalbociclib\b",
    r"\bribociclib\b",
    r"\bletrozole\b",
    r"\banastrozole\b",
    r"\btamoxifen\b",
    r"\bfulvestrant\b",
]

PARP_DRUG_PATTERNS = [
    r"\bolaparib\b",
    r"\bniraparib\b",
    r"\brucaparib\b",
    r"\btalazoparib\b",
    r"\bveliparib\b",
    r"\bfluzoparib\b",
    r"\bfuzuloparib\b",
    r"\bpamiparib\b",
    r"\bsenaparib\b",
    r"\b2x-121\b",
    r"\bstenoparib\b",
]

DOOR1_TARGETED_DRIVER_COLS = (
    "ATR_WEE1_Inhibitor",
    "CDK2_PKMYT1",
    "PRMT5_MAT2A_MTAP",
    "EP300_CREBBP",
    "FOLR1_ADC",
    "CDH6_ADC",
    "CEACAM5_TOP1_ADC",
    "Anti_EGFR",
)

DOOR2_TARGETED_DRIVER_COLS = (
    "BCLxL_Dasatinib_Senolytic",
    "MCL1_BCLxL_TW37",
    "VDR_Paricalcitol",
    "FAK_ROCK_Inhibitor",
    "mTORC2_Inhibitor",
    "FOLR1_ADC",
    "CDH6_ADC",
    "BACE1_GBM_Targeted",
)

_CACHE_BUST = 0


def clear_trials_cache() -> None:
    global _CACHE_BUST
    _CACHE_BUST += 1
    _load_compiled_trials_cached.cache_clear()
    _load_ctgov_cache.cache_clear()


def _compiled_json_paths() -> List[Path]:
    return [
        _BACKEND_ROOT / "api" / "resources" / "compiled_609_trials_bilinear_8d_v2.json",
        _REPO_ROOT / "data" / "trials" / "compiled_609_trials_bilinear_8d_v2.json",
        _REPO_ROOT / "publications" / "02-trial-matching" / "artifacts" / "compiled_609_trials_bilinear_8d_v2.json",
    ]


@lru_cache(maxsize=4)
def _load_compiled_trials_cached(cache_key: int) -> Optional[Dict[str, Any]]:
    del cache_key
    for path in _compiled_json_paths():
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            ctgov = _load_ctgov_cache()
            trials_map = raw.get("trials") or {}
            enriched_trials: Dict[str, Any] = {}
            for nct_id, trial in trials_map.items():
                enriched = _enrich_trial_from_ctgov(trial, ctgov)
                ctgov_row = ctgov.get(nct_id) if isinstance(ctgov, dict) else None
                enriched["_cached_non_therapeutic"] = _is_non_therapeutic_trial(
                    enriched, ctgov_row if isinstance(ctgov_row, dict) else None
                )
                enriched_trials[nct_id] = enriched
            raw["trials"] = enriched_trials
            return raw
    return None


@lru_cache(maxsize=2)
def _load_ctgov_cache() -> Dict[str, Any]:
    paths = [
        _BACKEND_ROOT / "api" / "resources" / "ctgov_609_metadata_locked.json",
        _REPO_ROOT / "data" / "trials" / "ctgov_609_complete_metadata_cache.json",
        _BACKEND_ROOT / "data" / "trials" / "ctgov_609_complete_metadata_cache.json",
    ]
    for p in paths:
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            return data.get("by_nct") or data.get("trials") or data
    return {}


def _patient_vec(patient_8d: Dict[str, float]) -> List[float]:
    return [float(patient_8d.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]


def patient_dict_to_signed_list(patient_8d: Dict[str, float]) -> List[float]:
    return _patient_vec(patient_8d)


def _trial_vec(trial: Dict[str, Any]) -> List[float]:
    ls = trial.get("learned_signed_8d") or {}
    if isinstance(ls, dict) and ls:
        return [float(ls.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
    return [0.0] * 8


def _infer_active_door(
    patient_8d: Dict[str, float],
    active_door: Optional[str],
    *,
    resolved_disease: Optional[str] = None,
) -> str:
    if active_door:
        return active_door
    d1 = float(patient_8d.get("d1_ddr_rs", 0.0))
    d2 = float(patient_8d.get("d2_hibernation_sen", 0.0))
    # Breast endocrine/CDK4-6 biology lives on d2, but a DDR-dominant breast patient
    # (BRCA1/2 TNBC, d1 > d2) must stay in Door 1 — ties only break toward Door 2.
    if resolved_disease == "breast" and d2 >= 0.30 and d2 >= d1:
        return "DOOR_2_HIBERNATION_SENOLYTIC"
    if d2 >= 0.30 and d2 > d1:
        return "DOOR_2_HIBERNATION_SENOLYTIC"
    return "DOOR_1_DDR_REPLICATION_STRESS"


def _apply_breast_endocrine_trial_vector_rescue(out: Dict[str, Any]) -> None:
    """Re-align compiled trial 8D vectors for breast CDK4/6 + endocrine interventions.

    Root cause fix: stale compile projected negative d2/d3/d4 opposition under uniform
    high-signal patients, excluding RECRUITING breast trials despite corpus membership.
    """
    interv_str = " ".join(
        str(x.get("name") if isinstance(x, dict) else x) for x in (out.get("interventions_list") or [])
    )
    blob = f"{out.get('title') or ''} {interv_str}".lower()
    if not _BREAST_ENDOCRINE_CDK_INTERVENTION.search(blob):
        return
    ls = dict(out.get("learned_signed_8d") or {})
    ls["d2_hibernation_sen"] = max(float(ls.get("d2_hibernation_sen", 0.0)), 0.35)
    if "her2-negative" in blob or "her2 negative" in blob:
        w24 = dict(out.get("moa_24d_weights") or {})
        if float(w24.get("Anti_EGFR", 0.0)) > 0.5:
            w24["Anti_EGFR"] = 0.0
            out["moa_24d_weights"] = w24
        for ax in ("d3_rtk_egfr_addiction", "d4_ras_raf_oncogenic", "d6_stroma_myeloid_barrier"):
            if float(ls.get(ax, 0.0)) < 0.0:
                ls[ax] = 0.0
    out["learned_signed_8d"] = ls
    out.setdefault("provenance", {})["breast_endocrine_vector_rescue"] = (
        "PROVISIONAL_RUNTIME_HOTFIX_UPSTREAM_HER2_NEG_EGFR_TAG"
    )


def _trial_text_blob(trial: Dict[str, Any], ctgov_row: Optional[Dict[str, Any]]) -> str:
    parts = [str(trial.get("title") or ""), str(trial.get("brief_title") or "")]
    for inv in trial.get("interventions_list") or []:
        if isinstance(inv, dict):
            parts.append(f"{inv.get('name') or ''} {inv.get('description') or ''}")
    if ctgov_row:
        for inv in ctgov_row.get("interventions") or []:
            if isinstance(inv, dict):
                parts.append(f"{inv.get('name') or ''} {inv.get('description') or ''}")
    return " ".join(parts).lower()


def _signed_bilinear_terms(p: Sequence[float], t: Sequence[float]) -> Tuple[float, float, List[int]]:
    """Return `(attraction, opposition, positive_axes)`.

    attraction = sum(max(0,p_i) * max(0,t_i)); opposition = sum(p_i*t_i) over opposite-sign
    axes (always <= 0). Same-sign negative axes (patient-suppressed x trial-suppressed)
    contribute 0: a shared absence is not evidence of a match.
    """
    attraction = 0.0
    opposition = 0.0
    positive_axes: List[int] = []
    for i, (a, b) in enumerate(zip(p, t)):
        if a > 0.0 and b > 0.0:
            attraction += a * b
            positive_axes.append(i)
        elif (a > 0.0 > b) or (b > 0.0 > a):
            opposition += a * b
    return float(attraction), float(opposition), positive_axes


def _bilinear_with_orthogonal_subgates(
    p: List[float],
    t: List[float],
    trial: Dict[str, Any],
    ctgov_row: Optional[Dict[str, Any]],
    door: str,
    *,
    v14_subgates: Optional[Dict[str, Any]] = None,
    parp_falsified: bool = False,
) -> Tuple[float, float, float, List[str]]:
    """Compute `(score, base_dot, orthogonal_subgate_dot, matched_drivers)`.

    Strict zero-biology & pure-8D contract:
      - Zero constant offsets, zero brand-name lists, zero `micro` perturbation.
      - When `||p||_2 < 1e-9` or `v14_subgates is None`, `orthogonal_subgate_dot == 0.0`
        and `score == base_dot`.
    """
    attraction, opposition, _ = _signed_bilinear_terms(p, t)
    base_dot = attraction + opposition
    p_norm = math.sqrt(sum(x * x for x in p))
    w24 = trial.get("moa_24d_weights") or trial.get("moa_15d_weights") or {}
    is_door2 = "DOOR_2" in door or "HIBERNATION" in door

    matched_drivers: List[str] = []
    if is_door2:
        for col in DOOR2_TARGETED_DRIVER_COLS:
            if float(w24.get(col, 0.0)) > 0.0:
                matched_drivers.append(col)
    else:
        for col in DOOR1_TARGETED_DRIVER_COLS:
            if float(w24.get(col, 0.0)) > 0.0:
                matched_drivers.append(col)
        if not parp_falsified and float(w24.get("PARP_Inhibitor", 0.0)) > 0.0:
            matched_drivers.append("PARP_Inhibitor")

    if p_norm < 1e-9 or v14_subgates is None:
        return base_dot, base_dot, 0.0, matched_drivers

    sg = v14_subgates
    subgate_dot = 0.0
    if is_door2:
        d2a = float(sg.get("Door2A_BCLXL_BH3_Specific") or 0.0)
        d2b = float(sg.get("Door2B_SRC_FAK_EPHA2_Specific") or 0.0)
        d2c = float(sg.get("Door2C_VDR_Differentiation_Specific") or 0.0)
        d2d = float(sg.get("Door2D_PI3K_AKT_mTOR_Specific") or 0.0)
        d2e = float(sg.get("Door2E_BACE1_Myeloid_Specific") or 0.0)
        subgate_dot += 0.15 * d2a * float(w24.get("BCLxL_Dasatinib_Senolytic", 0.0))
        subgate_dot += 0.15 * d2b * float(w24.get("FAK_ROCK_Inhibitor", 0.0))
        subgate_dot += 0.15 * d2c * float(w24.get("VDR_Paricalcitol", 0.0))
        subgate_dot += 0.15 * d2d * float(w24.get("mTORC2_Inhibitor", 0.0))
        subgate_dot += 0.15 * d2e * float(w24.get("BACE1_GBM_Targeted", 0.0))
        if d2a != 0.0 and float(w24.get("BCLxL_Dasatinib_Senolytic", 0.0)) > 0.0:
            matched_drivers.append("BH3_buffer_coupled")
        if d2e != 0.0 and float(w24.get("BACE1_GBM_Targeted", 0.0)) > 0.0:
            matched_drivers.append("BACE1_myeloid_coupled")
    else:
        d1a_parp = max(0.0, float(sg.get("Door1A_PARP_Specific") or 0.0))
        d1b_cin = max(0.0, float(sg.get("Door1B_CDK2_PKMYT1_CIN_Specific") or 0.0))
        z_kif18a = max(0.0, float(sg.get("z_KIF18A") or 0.0))
        brca12_alt = float(sg.get("brca12_alt") or 0.0) > 0.0

        w_cdk2 = float(w24.get("CDK2_PKMYT1", 0.0))
        if w_cdk2 > 0.0 and d1b_cin > 0.0:
            subgate_dot += 0.35 * d1b_cin * w_cdk2
            if z_kif18a > 0.0:
                blob = _trial_text_blob(trial, ctgov_row)
                _m24, extra24, _ = map_drugs_to_moa24(blob)
                w_kif = float(extra24.get("KIF18A_Mitotic_Kinesin", 0.0))
                if w_kif > 0.0:
                    subgate_dot += 0.10 * z_kif18a * w_kif
        if not parp_falsified and brca12_alt and float(w24.get("PARP_Inhibitor", 0.0)) > 0.0:
            subgate_dot += 0.15 * d1a_parp * float(w24["PARP_Inhibitor"])

    # Pre-check 3-Gate "Mailbox x Bomb x Wall" ADC status before applying v2 payload hazards
    blob_adc = _trial_text_blob(trial, ctgov_row)
    _m24_adc, extra_adc, _ = map_drugs_to_moa24(blob_adc)
    w_folr1 = float(w24.get("FOLR1_ADC", 0.0))
    w_cdh6 = float(w24.get("CDH6_ADC", 0.0))
    w_ceacam5 = max(
        float(w24.get("CEACAM5_TOP1_ADC", 0.0)),
        float(extra_adc.get("CEACAM5_DM4_ADC", 0.0)),
        float(extra_adc.get("CEACAM5_TOP1_ADC", 0.0)),
    )
    w_trop2 = float(extra_adc.get("TACSTD2_TOP1_ADC", 0.0))
    adc_total_w = max(w_folr1, w_cdh6, w_ceacam5, w_trop2)
    mailbox_z: Optional[float] = None
    if adc_total_w > 0.0:
        z_folr1 = sg.get("z_FOLR1")
        z_cdh6 = sg.get("z_CDH6")
        z_tacstd2 = sg.get("z_TACSTD2")
        z_ceacam5 = sg.get("z_CEACAM5")
        # Exclusive Gate-1 mailbox: do not fall through to a secondary antigen when primary is unmeasured.
        if w_folr1 > 0.0:
            mailbox_z = float(z_folr1) if z_folr1 is not None else None
        elif w_cdh6 > 0.0:
            mailbox_z = float(z_cdh6) if z_cdh6 is not None else None
        elif w_trop2 > 0.0:
            mailbox_z = float(z_tacstd2) if z_tacstd2 is not None else None
        elif w_ceacam5 > 0.0:
            mailbox_z = float(z_ceacam5) if z_ceacam5 is not None else None

    adc_emp = _load_adc_ras_empirical_model()
    adc_op_w = adc_emp["gdsc2_payload_and_allele_matrix"]["adc_3gate_operator_weights"]
    comut_mod = adc_emp["gdsc2_payload_and_allele_matrix"]["within_kras_comutation_modifiers"]
    w_g1_609 = float(adc_op_w["trial_609_gate1_mailbox_weight"])
    w_g2_top1_609 = float(adc_op_w["trial_609_gate2_top1_bomb_weight"])
    w_g2_dm4_609 = float(adc_op_w["trial_609_gate2_dm4_bomb_weight"])
    w_contrast_609 = float(adc_op_w["trial_609_top1_vs_dm4_contrast_weight"])
    w_g3_609 = float(adc_op_w["trial_609_gate3_stromal_wall_weight"])
    w_unmeas_609 = float(adc_op_w["trial_609_unmeasured_mailbox_dampen"])
    v2_contra_gain = float(adc_op_w["trial_609_v2_contra_gain"])
    v2_chrom_gain = float(adc_op_w["trial_609_v2_chromatin_prmt5_gain"])
    v2_std_gain = float(adc_op_w["trial_609_v2_default_kill_gain"])
    v2_atr_rescue_gain = float(adc_op_w["trial_609_v2_non_parp_atr_boost"])
    v2_chemo_rescue_gain = float(adc_op_w["trial_609_v2_non_parp_chemo_boost"])

    # Couple Stage-2 v2 Bilateral Noisy-OR Multi-Gene Selective Hazards (`v2_moa24_hazards`)
    # Under the Two-Door Theorem, proliferative S-phase genomic hazards apply outside Door-2 hibernation.
    v2_hazards = sg.get("v2_moa24_hazards") if not is_door2 else None
    if isinstance(v2_hazards, dict) and v2_hazards:
        for moa_cls, h_val_raw in v2_hazards.items():
            w_cls = float(w24.get(moa_cls, 0.0))
            if w_cls <= 0.0:
                continue
            # Do not credit conjugated ADC TOP1/chemo payload when Gate 1 surface antigen mailbox is unmeasured
            if adc_total_w >= 0.70 and mailbox_z is None and moa_cls in ("FOLFIRI_Irinotecan_TOP1", "FOLFOX_Oxaliplatin"):
                continue
            h_val = float(h_val_raw or 0.0)
            if h_val <= -0.30:
                subgate_dot += v2_contra_gain * h_val * w_cls
            elif h_val > 0.0:
                gain = v2_chrom_gain if moa_cls in ("EP300_CREBBP", "PRMT5_MAT2A_MTAP") else v2_std_gain
                subgate_dot += gain * h_val * w_cls
                if f"v2_kill:{moa_cls}" not in matched_drivers:
                    matched_drivers.append(f"v2_kill:{moa_cls}")

        # When v2 selective kill strongly favors nucleoside/platinum + ATR/WEE1 while PARP is contradicted/falsified,
        # boost non-PARP replication-stress / nucleoside-platinum trials (excluding unmeasured-mailbox ADCs)
        folfox_h = float(v2_hazards.get("FOLFOX_Oxaliplatin") or 0.0)
        atr_h = float(v2_hazards.get("ATR_WEE1_Inhibitor") or 0.0)
        parp_h = float(v2_hazards.get("PARP_Inhibitor") or 0.0)
        if (parp_falsified or parp_h <= -0.35) and float(w24.get("PARP_Inhibitor", 0.0)) == 0.0:
            w_atr = float(w24.get("ATR_WEE1_Inhibitor", 0.0))
            w_chemo = float(w24.get("FOLFOX_Oxaliplatin", 0.0))
            if w_atr > 0.0 and atr_h > 0.40:
                subgate_dot += v2_atr_rescue_gain * atr_h * w_atr
            if w_chemo > 0.0 and folfox_h > 0.60 and (adc_total_w == 0.0 or mailbox_z is not None):
                subgate_dot += v2_chemo_rescue_gain * folfox_h * w_chemo

    # NCCN / PRIME RAS/BRAF -> Anti-EGFR monotherapy contraindication (preserves BRAF + Anti-EGFR BEACON combinations)
    if bool(sg.get("ras_anti_egfr_contraindicated")):
        w_anti_egfr = float(w24.get("Anti_EGFR", 0.0))
        w_braf_enc = float(w24.get("BRAF_Encorafenib", 0.0))
        if w_anti_egfr > 0.0 and w_braf_enc == 0.0:
            anti_egfr_pen = float(comut_mod["ras_braf_anti_egfr_contraindication"]["trial_609_anti_egfr_penalty"])
            subgate_dot += anti_egfr_pen * w_anti_egfr
            matched_drivers.append("NCCN_PRIME_RAS_AntiEGFR_Contraindicated")

    # Couple 3-Gate "Mailbox x Bomb x Wall" ADC Payload Operator
    if adc_total_w > 0.0:
        if mailbox_z is not None:
            # Gate 1: Mailbox (Surface Antigen expression z-score)
            subgate_dot += w_g1_609 * mailbox_z * adc_total_w
            matched_drivers.append("ADC_Gate1_Mailbox_Measured")

            # Gate 2: Bomb (TOP1 exatecan/deruxtecan vs DM4/microtubule efflux resistance)
            top1_idx = sg.get("TOP1_Payload_Index")
            dm4_idx = sg.get("DM4_Taxane_Index")
            is_top1_adc = bool(
                float(extra_adc.get("FOLR1_TOP1_ADC", 0.0)) > 0.0
                or float(extra_adc.get("CEACAM5_TOP1_ADC", 0.0)) > 0.0
                or float(extra_adc.get("TACSTD2_TOP1_ADC", 0.0)) > 0.0
                or float(extra_adc.get("CDH6_TOP1_ADC", 0.0)) > 0.0
                or float(extra_adc.get("SURFACE_TOP1_ADC", 0.0)) > 0.0
                or w_cdh6 > 0.0
            )
            is_dm4_adc = bool(
                float(extra_adc.get("FOLR1_DM4_ADC", 0.0)) > 0.0
                or float(extra_adc.get("CEACAM5_DM4_ADC", 0.0)) > 0.0
            )
            if is_top1_adc and top1_idx is not None:
                contrast_term = (
                    w_contrast_609 * (float(top1_idx) - float(dm4_idx))
                    if dm4_idx is not None
                    else 0.0
                )
                subgate_dot += (w_g2_top1_609 * float(top1_idx) + contrast_term) * adc_total_w
                matched_drivers.append("ADC_Gate2_TOP1_Bomb")
            elif is_dm4_adc and dm4_idx is not None:
                contrast_term = (
                    w_contrast_609 * (float(dm4_idx) - float(top1_idx))
                    if top1_idx is not None
                    else 0.0
                )
                subgate_dot += (w_g2_dm4_609 * float(dm4_idx) + contrast_term) * adc_total_w
                matched_drivers.append("ADC_Gate2_DM4_Bomb")

            # Gate 3: Stromal Wall (FAP / TGF-beta penetration barrier)
            wall_pen = float(sg.get("Stromal_Wall_Penalty") or 0.0)
            if wall_pen > 0.0:
                subgate_dot -= w_g3_609 * wall_pen * adc_total_w
                matched_drivers.append("ADC_Gate3_Stromal_Wall")
        elif isinstance(v2_hazards, dict) and v2_hazards:
            # Gate 1 unmeasured when patient has active v2 genomic drivers -> dampen unverified ADC
            subgate_dot -= w_unmeas_609 * adc_total_w
            matched_drivers.append("ADC_Gate1_NOT_ASSESSABLE_MISSING_INPUT")

    total_score = base_dot + subgate_dot
    return total_score, base_dot, subgate_dot, matched_drivers


def _hard_disease_block(trial: Dict[str, Any], disease: Optional[str]) -> bool:
    nct = str(trial.get("nct_id") or "")
    if nct in HARD_BLOCK_NCTS:
        return True
    title = (trial.get("title") or "").lower()
    cond_blob = " ".join(str(c) for c in (trial.get("conditions") or [])).lower()
    blob = f"{title} {cond_blob}"

    if disease in {None, "ovarian", "unknown"}:
        if trial.get("hgsoc_eligible") is False:
            return True
        if BREAST_ONLY_PATTERNS.search(blob) and "ovarian" not in blob:
            if not any(k in blob for k in ("fallopian", "peritoneal", "solid tumor", "solid malignan", "gynecolog")):
                return True
        if re.search(r"\baml\b|\bacute myeloid\b|\bleukemia\b", blob) and "ovarian" not in blob:
            return True
        if "balloon" in blob and "ovarian" not in blob:
            return True
        if re.search(r"\bpcos\b|polycystic ovary", blob):
            return True
        if re.search(
            r"\bfertility\b|fertility preservation|ovulation\b|egg retrieval|in vitro fertil|"
            r"prevention of ovarian damage|ovarian damage in adolescent",
            blob,
        ):
            return True
        if re.search(r"\btriptorelin\b", blob) and "prevention" in blob:
            return True
        if re.search(
            r"\bgerm\s+cell\b|\bgermcell\b|testicular cancer|non-seminomat|\bseminoma\b",
            blob,
            re.I,
        ):
            if not HGSOC_EPITHELIAL_ALLOW.search(blob):
                return True
        if re.search(r"non-small cell lung|head and neck", blob) and not any(
            k in blob for k in ("ovar", "fallopian", "peritoneal", "gynecolog", "solid tumor", "solid malignan", "advanced cancer")
        ):
            return True
    if disease and not trial_eligible_for_disease(trial, disease):
        return True
    return False


def _is_non_therapeutic_trial(trial: Dict[str, Any], ctgov_row: Optional[Dict]) -> bool:
    if trial.get("non_therapeutic_intervention"):
        return True
    blob = _trial_text_blob(trial, ctgov_row)
    return any(re.search(p, blob) for p in NON_THERAPEUTIC_INTERVENTION_PATTERNS)


def _has_contraindicated_intervention(
    trial: Dict[str, Any],
    ctgov_row: Optional[Dict],
    contraindicated_blacklist: Optional[Sequence[Any]] = None,
    parp_falsified: bool = False,
    reading_frame_reversion: bool = False,
    resolved_disease: Optional[str] = None,
) -> bool:
    blob = _trial_text_blob(trial, ctgov_row)
    patterns = list(UNIVERSAL_CONTRAINDICATED_INTERVENTION_PATTERNS)
    if resolved_disease in {None, "ovarian", "unknown"}:
        patterns.extend(OVARIAN_HGSOC_CONTRAINDICATED_PATTERNS)
    if any(re.search(p, blob) for p in patterns):
        return True

    w24 = trial.get("moa_24d_weights") or {}
    bl_names: List[str] = []
    for item in contraindicated_blacklist or []:
        if isinstance(item, dict):
            bl_names.append(str(item.get("drug_name") or item.get("name") or "").lower())
        elif isinstance(item, str):
            bl_names.append(item.lower())
    bl_blob = " ".join(bl_names)

    if parp_falsified or reading_frame_reversion or any(k in bl_blob for k in ("olaparib", "niraparib", "talazoparib", "parp")):
        if float(w24.get("PARP_Inhibitor", 0.0)) > 0.0 or any(re.search(p, blob) for p in PARP_DRUG_PATTERNS):
            return True

    if reading_frame_reversion:
        has_salvage = any(
            float(w24.get(c, 0.0)) > 0.0
            for c in ("ATR_WEE1_Inhibitor", "CDK2_PKMYT1", "FOLR1_ADC", "CDH6_ADC", "CEACAM5_TOP1_ADC", "EP300_CREBBP")
        )
        if not has_salvage and float(w24.get("FOLFOX_Oxaliplatin", 0.0)) > 0.0:
            return True

    if any(k in bl_blob for k in ("dabrafenib", "encorafenib", "vemurafenib")):
        if float(w24.get("BRAF_Encorafenib", 0.0)) > 0.0 or re.search(r"\bdabrafenib\b|\bencorafenib\b|\bvemurafenib\b", blob):
            return True

    if any(k in bl_blob for k in ("panitumumab", "cetuximab")) and float(w24.get("BRAF_Encorafenib", 0.0)) == 0.0:
        if float(w24.get("Anti_EGFR", 0.0)) > 0.0 and re.search(r"\bcetuximab\b|\bpanitumumab\b", blob):
            return True

    if "osimertinib" in bl_blob and re.search(r"\bosimertinib\b|\bgefitinib\b|\berlotinib\b|\bzorifertinib\b", blob):
        return True

    for token in ("vismodegib", "venetoclax", "vorinostat", "atorvastatin", "azd2014", "vistusertib"):
        if token in bl_blob and re.search(rf"\b{token}\b", blob):
            return True

    return False


def _enrich_trial_from_ctgov(trial: Dict[str, Any], ctgov: Dict[str, Any]) -> Dict[str, Any]:
    nct = str(trial.get("nct_id") or "")
    row = ctgov.get(nct) if isinstance(ctgov, dict) else None
    out = dict(trial)
    if isinstance(row, dict):
        out["conditions"] = out.get("conditions") or row.get("conditions") or []
        st = row.get("overall_status") or out.get("overall_status")
        if st:
            out.setdefault("provenance", {})["overall_status"] = st
            out["overall_status"] = st
    existing_ctypes = [str(c) for c in (out.get("cancer_types") or []) if str(c).lower() != "unknown"]
    interv_list = out.get("interventions_list") or []
    interv_str = " ".join(
        str(x.get("name") if isinstance(x, dict) else x)
        for x in interv_list
    )
    cond_str = " ".join(str(c) for c in (out.get("conditions") or []))
    title_str = str(out.get("title") or "")
    out["cancer_types"] = existing_ctypes or infer_cancer_types(
        title_str,
        f"{interv_str} {cond_str}",
    )
    _apply_breast_endocrine_trial_vector_rescue(out)
    # Dynamically rescue zero-vector targeted trials in memory using updated 24D drug mapper
    t_vec = _trial_vec(out)
    if all(abs(x) < 1e-12 for x in t_vec):
        moa24, extra24, matched24 = map_drugs_to_moa24(f"{title_str} {interv_str}")
        if matched24:
            from api.services.trials.bilinear_ml_loto import load_bilinear_contract_prefer_v2
            contract = load_bilinear_contract_prefer_v2()
            w_moa = contract.get("W_MoA_matrix") or []
            if w_moa and any(v > 0.0 for v in moa24.values()):
                out["moa_24d_weights"] = moa24
                out["moa_extra_weights"] = extra24
                out["learned_signed_8d"] = project_signed_8d(moa24, w_moa)
    return out


def match_drug_to_patient(patient_8d: Dict[str, float], drug_name: str) -> Dict[str, Any]:
    from api.services.trials.bilinear_ml_loto import load_bilinear_contract_prefer_v2

    contract = load_bilinear_contract_prefer_v2()
    w_moa = contract.get("W_MoA_matrix") or []
    moa15, _extra15, _ = map_drugs_to_moa15(drug_name)
    moa24, extra, matched = map_drugs_to_moa24(drug_name)
    ncol = len(w_moa[0]) if (w_moa and w_moa[0]) else 15
    drug_vec = project_signed_8d(moa24 if ncol >= 24 else moa15, w_moa)
    p = _patient_vec(patient_8d)
    t = [float(drug_vec.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
    attraction, opposition, _ = _signed_bilinear_terms(p, t)
    score = attraction + opposition
    return {
        "status": "ok",
        "drug": drug_name,
        "match_score": round(score, 4),
        "moa_24d_weights": moa24,
        "moa_15d_weights": moa15,
        "moa_extra_weights": extra,
        "learned_signed_8d": drug_vec,
        "matched_rules": matched,
    }


def _evaluate_trial_eligibility_mask(
    trial: Dict[str, Any],
    *,
    resolved_disease: Optional[str],
    v14_subgates: Optional[Dict[str, Any]],
    hrr_gene_set: Optional[Sequence[str]] = None,
    hrd_threshold: Optional[float] = None,
) -> Tuple[float, Optional[str]]:
    """Schema-driven multiplicative eligibility mask m_elig in {0.0, 1.0}.

    Enforces structured `allowed_cancer_lineages`, `required_exact_alleles`,
    `required_driver_genes`, `excluded_mutations`, `required_target_antigens`,
    and `organ_toxicity_classes` compiled directly into the 609-trial JSON
    (ZERO hardcoded NCT IDs or drug/gene literals).
    """
    # 1. Organ / lineage mask
    allowed = [str(x).strip().lower() for x in (trial.get("allowed_cancer_lineages") or []) if str(x).strip()]
    if resolved_disease and resolved_disease not in {"unknown", "solid_tumor"} and allowed:
        if "solid_tumor" not in allowed and resolved_disease not in allowed:
            return 0.0, f"ORGAN_LINEAGE_MISMATCH:{resolved_disease}"

    if not isinstance(v14_subgates, dict):
        return 1.0, None

    # 2. Surface-antigen negative mask (e.g. FOLR1 IHC < 1% -> drop all FOLR1-targeted ADC trials)
    neg_antigens = {
        str(k).strip().upper(): str(v)
        for k, v in (v14_subgates.get("negative_surface_antigens") or {}).items()
    }
    if bool(v14_subgates.get("folr1_antigen_ineligible")) and "FOLR1" not in neg_antigens:
        neg_antigens["FOLR1"] = "FOLR1_NEGATIVE_INELIGIBLE"
    req_antigens = [str(x).strip().upper() for x in (trial.get("required_target_antigens") or []) if str(x).strip()]
    if req_antigens and neg_antigens:
        unblocked = [ag for ag in req_antigens if ag not in neg_antigens]
        if not unblocked:
            return 0.0, neg_antigens[req_antigens[0]]

    # 3. Organ-toxicity clinical hold mask (e.g. Cycle-4 Bevacizumab proteinuria hold)
    organ_holds = {
        str(k).strip(): str(v)
        for k, v in (v14_subgates.get("organ_toxicity_holds") or {}).items()
    }
    trial_tox = [str(x).strip() for x in (trial.get("organ_toxicity_classes") or []) if str(x).strip()]
    for cls in trial_tox:
        if cls in organ_holds:
            return 0.0, organ_holds[cls]

    # 4. Exact allele, driver gene, and excluded mutation masks (when patient molecular context is present)
    has_patient_mol = (
        "patient_exact_alleles" in v14_subgates
        or "patient_altered_genes" in v14_subgates
    )
    if has_patient_mol:
        p_alleles = {str(x).strip().upper() for x in (v14_subgates.get("patient_exact_alleles") or []) if str(x).strip()}
        p_genes = {str(x).strip().upper() for x in (v14_subgates.get("patient_altered_genes") or []) if str(x).strip()}

        excl_muts = {str(x).strip().upper() for x in (trial.get("excluded_mutations") or []) if str(x).strip()}
        if excl_muts and (excl_muts & p_genes):
            return 0.0, f"EXCLUDED_MUTATION_PRESENT:{sorted(excl_muts & p_genes)[0]}"

        req_alleles = {str(x).strip().upper() for x in (trial.get("required_exact_alleles") or []) if str(x).strip()}
        if req_alleles:
            if not (req_alleles & p_alleles):
                return 0.0, f"REQUIRED_EXACT_ALLELE_MISMATCH:{sorted(req_alleles)[0]}"
        else:
            req_genes = {str(x).strip().upper() for x in (trial.get("required_driver_genes") or []) if str(x).strip()}
            if req_genes and not (req_genes & p_genes):
                return 0.0, f"REQUIRED_DRIVER_GENE_MISSING:{sorted(req_genes)[0]}"

        # 5. HRR-deficiency inclusion/exclusion (compiled from CT.gov inclusion text)
        hrr_set = {str(g).strip().upper() for g in (hrr_gene_set or []) if str(g).strip()}
        hrd_score = v14_subgates.get("patient_hrd_score")
        try:
            hrd_score = float(hrd_score) if hrd_score is not None else None
        except (TypeError, ValueError):
            hrd_score = None
        patient_hrr_gene = bool(hrr_set & p_genes)
        patient_hrd_pos = (
            hrd_score is not None and hrd_threshold is not None and hrd_score >= float(hrd_threshold)
        )
        if trial.get("required_hrr_deficiency") and not (patient_hrr_gene or patient_hrd_pos):
            if hrd_score is None:
                return 0.0, "REQUIRED_HRR_DEFICIENCY_UNCONFIRMED"
            return 0.0, "REQUIRED_HRR_DEFICIENCY_ABSENT"
        if trial.get("excludes_hrr_deficiency") and (patient_hrr_gene or patient_hrd_pos):
            return 0.0, "HRR_DEFICIENCY_EXCLUDED"

    # 6. Breast subtype restriction (only when patient subtype is known)
    subtype_restr = {str(x).strip().upper() for x in (trial.get("breast_subtype_restriction") or []) if str(x).strip()}
    p_subtype = str(v14_subgates.get("patient_breast_subtype") or "").strip().upper()
    if subtype_restr and p_subtype and resolved_disease == "breast" and p_subtype not in subtype_restr:
        return 0.0, f"BREAST_SUBTYPE_MISMATCH:{p_subtype}"

    return 1.0, None


_GEO_VOCAB_PATH = Path(__file__).resolve().parents[2] / "resources" / "trial_eligibility_geography_vocab_v1.json"


@lru_cache(maxsize=1)
def _load_geography_vocab() -> Dict[str, Any]:
    try:
        return json.loads(_GEO_VOCAB_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _resolve_patient_geography(
    patient_country: Optional[str], patient_location: Optional[str]
) -> Tuple[Optional[str], Optional[str]]:
    """Return `(country, region_key)`; region_key matches compiled `has_<key>_site`."""
    regions = (_load_geography_vocab().get("regions") or {})
    loc = (patient_location or "").strip().lower()
    country = (patient_country or "").strip() or None
    region_key: Optional[str] = None
    if loc:
        for name, spec in regions.items():
            aliases = [str(a).strip().lower() for a in (spec.get("aliases") or [])]
            if loc == name.lower() or loc in aliases:
                region_key = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
                country = country or spec.get("country")
                break
    return country, region_key


def rank_trials_609_signed8d(
    patient_8d: Dict[str, float],
    top_k: int = 10,
    *,
    disease: Optional[str] = None,
    disease_query: Optional[str] = None,
    active_door: Optional[str] = None,
    contraindicated_blacklist: Optional[Sequence[Any]] = None,
    parp_falsified: bool = False,
    v14_subgates: Optional[Dict[str, Any]] = None,
    patient_country: Optional[str] = None,
    patient_location: Optional[str] = None,
) -> Dict[str, Any]:
    data = _load_compiled_trials_cached(_CACHE_BUST)
    if not data:
        return {"status": "error", "error": "compiled_609_trials_bilinear_8d_v2.json not found"}
    trials_map = data.get("trials") or {}
    ctgov = _load_ctgov_cache()
    resolved_disease = normalize_disease_query(disease) or normalize_disease_query(disease_query)

    if disease_query and not patient_8d:
        patient_8d = narrative_patient_8d_priors(disease_query)

    door = _infer_active_door(patient_8d, active_door, resolved_disease=resolved_disease)
    p = _patient_vec(patient_8d)
    active_rows: List[Dict[str, Any]] = []
    landmark_rows: List[Dict[str, Any]] = []
    excluded_by_mask = 0
    excluded_mask_reasons: Dict[str, int] = {}
    excluded_no_positive_axis = 0
    excluded_nonpositive_score = 0
    international_rows: List[Dict[str, Any]] = []
    hrr_gene_set = data.get("hrr_deficiency_gene_set") or []
    hrd_threshold = data.get("hrd_score_positive_threshold")
    geo_country, geo_region = _resolve_patient_geography(patient_country, patient_location)

    # Lazy import: module-level import of v14_artifact_loaders loads therapy_fit_v4.__init__
    # → engine → orchestrator_finalize → this module (circular partial init).
    from api.services.therapy_fit_v4.v14_artifact_loaders import (
        enrich_trial_rank_row_from_catalog,
        trial_moa_blocked_by_organ_hold,
    )

    for nct_id, trial in trials_map.items():
        ctgov_row = ctgov.get(nct_id) if isinstance(ctgov, dict) else None
        if trial.get("_cached_non_therapeutic"):
            continue
        if _hard_disease_block(trial, resolved_disease):
            continue
        m_elig, mask_reason = _evaluate_trial_eligibility_mask(
            trial,
            resolved_disease=resolved_disease,
            v14_subgates=v14_subgates,
            hrr_gene_set=hrr_gene_set,
            hrd_threshold=hrd_threshold,
        )
        if m_elig <= 0.0:
            excluded_by_mask += 1
            if mask_reason:
                key_r = mask_reason.split(":")[0]
                excluded_mask_reasons[key_r] = excluded_mask_reasons.get(key_r, 0) + 1
            continue
        if _has_contraindicated_intervention(
            trial,
            ctgov_row if isinstance(ctgov_row, dict) else None,
            contraindicated_blacklist=contraindicated_blacklist,
            parp_falsified=parp_falsified,
            reading_frame_reversion=bool((v14_subgates or {}).get("reading_frame_reversion")),
            resolved_disease=resolved_disease,
        ):
            continue
        status, status_src = enriched_status_with_source(trial)
        is_recruiting = status in ACTIVE_STATUSES
        is_landmark = nct_id in HISTORICAL_LANDMARK_NCTS or status == "ACTIVE_NOT_RECRUITING"
        if not is_recruiting and not is_landmark:
            continue
        t = _trial_vec(trial)
        t_norm = math.sqrt(sum(x * x for x in t))
        if t_norm < 1e-9:
            continue
        _attr, _opp, positive_axes = _signed_bilinear_terms(p, t)
        # Recommendation gates (>=1 positive axis, score > 0) apply only to recruiting trials;
        # non-recruiting landmarks are failure-decoder benchmarks and are never placed in `ranked`.
        decoder_only = not is_recruiting
        if not positive_axes and not decoder_only:
            excluded_no_positive_axis += 1
            continue
        score, raw_dot, subgate_dot, matched_drivers = _bilinear_with_orthogonal_subgates(
            p,
            t,
            trial,
            ctgov_row if isinstance(ctgov_row, dict) else None,
            door,
            v14_subgates=v14_subgates,
            parp_falsified=parp_falsified,
        )
        score = float(score) * m_elig
        w24 = trial.get("moa_24d_weights") or trial.get("moa_15d_weights") or {}
        folr1_antigen_ineligible = bool((v14_subgates or {}).get("folr1_antigen_ineligible"))
        if folr1_antigen_ineligible and float(w24.get("FOLR1_ADC", 0.0)) > 0.0:
            score = 0.0
            excluded_by_mask += 1
            excluded_mask_reasons["FOLR1_NEGATIVE_INELIGIBLE"] = (
                excluded_mask_reasons.get("FOLR1_NEGATIVE_INELIGIBLE", 0) + 1
            )
            continue
        organ_hold_flag = trial_moa_blocked_by_organ_hold(
            w24, (v14_subgates or {}).get("organ_toxicity_holds") or {}
        )
        if organ_hold_flag:
            excluded_by_mask += 1
            excluded_mask_reasons[organ_hold_flag] = excluded_mask_reasons.get(organ_hold_flag, 0) + 1
            continue
        if score <= 0.0 and not decoder_only:
            excluded_nonpositive_score += 1
            continue
        calibrated = 1.0 - math.exp(-max(0.0, score))
        countries = [str(c) for c in (trial.get("countries") or [])]
        geography_known = bool(trial.get("geography_known"))
        has_country_site = bool(geo_country) and geo_country in countries
        has_metro_site = bool(geo_region) and bool(trial.get(f"has_{geo_region}_site"))
        positive_axis_names = [SIGNED_AXIS_ORDER[i] for i in positive_axes]
        row_obj = {
            "nct_id": nct_id,
            "title": trial.get("title"),
            "match_score": round(score, 4),
            "raw_bilinear_score": round(raw_dot, 4),
            "calibrated_match_score": round(calibrated, 4),
            "base_dot": round(raw_dot, 4),
            "orthogonal_subgate_dot": round(subgate_dot, 4),
            "positive_matched_axes": positive_axis_names,
            "eligibility_mask": m_elig,
            "countries": countries,
            "us_states": trial.get("us_states") or [],
            "geography_known": geography_known,
            "has_patient_country_site": has_country_site,
            "has_patient_metro_site": has_metro_site,
            "phases": trial.get("phases") or [],
            "_sort_key": (-round(score, 6), -int(has_metro_site), -int(has_country_site), nct_id),
            "matched_targeted_drivers": matched_drivers,
            "learned_signed_8d": trial.get("learned_signed_8d"),
            "moa_vector": trial.get("moa_vector"),
            "overall_status": status,
            "status_source": status_src,
            "recommendable": is_recruiting and (nct_id not in HISTORICAL_LANDMARK_NCTS),
            "partition": (
                "active_recruiting"
                if (is_recruiting and nct_id not in HISTORICAL_LANDMARK_NCTS)
                else "historical_failure_decoder_benchmark"
            ),
            "cancer_types": trial.get("allowed_cancer_lineages") or trial.get("cancer_types") or infer_cancer_types(str(trial.get("title") or "")),
            "allowed_cancer_lineages": trial.get("allowed_cancer_lineages") or [],
            "required_exact_alleles": trial.get("required_exact_alleles") or [],
        }
        enrich_trial_rank_row_from_catalog(row_obj, nct_id)
        international_only = bool(geo_country) and geography_known and not has_country_site
        passes_recommendation_gates = bool(positive_axes) and score > 0.0
        if (
            international_only
            and passes_recommendation_gates
            and is_recruiting
            and nct_id not in HISTORICAL_LANDMARK_NCTS
        ):
            row_obj["partition"] = "international_only"
            international_rows.append(row_obj)
        elif is_recruiting and nct_id not in HISTORICAL_LANDMARK_NCTS:
            active_rows.append(row_obj)
        else:
            landmark_rows.append(row_obj)

    for bucket in (active_rows, landmark_rows, international_rows):
        bucket.sort(key=lambda r: r["_sort_key"])
        for r in bucket:
            r.pop("_sort_key", None)

    ranked = active_rows[:top_k]
    return {
        "status": "ok",
        "engine": "moa_609_signed8d_v2_bilinear",
        "disease": resolved_disease,
        "active_door": door,
        "patient_8d": patient_8d,
        "ranked": ranked,
        "active_recruiting_trials": active_rows[:top_k],
        "historical_landmark_trials": landmark_rows[:top_k],
        "historical_failure_decoder_benchmarks": landmark_rows,
        "international_only_trials": international_rows[:top_k],
        "international_only_count": len(international_rows),
        "patient_geography": {"country": geo_country, "region": geo_region},
        "n_trials_scored": len(active_rows) + len(landmark_rows) + len(international_rows),
        "ranked_count": len(ranked),
        "excluded_by_eligibility_mask_count": excluded_by_mask,
        "excluded_by_eligibility_mask_reasons": excluded_mask_reasons,
        "excluded_no_positive_matched_axis_count": excluded_no_positive_axis,
        "excluded_nonpositive_score_count": excluded_nonpositive_score,
    }
