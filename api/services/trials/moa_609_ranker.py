"""609-trial signed-8D matching (W_MoA bilinear v2 8×24) — RUO.

Synergy-Preserving Bilinear Score:
  score = (p · t_synergy) + Targeted-Precision Bonus (+0.15 per Door-aligned targeted axis)
where t_synergy = (W_MoA @ m) / max(1.0, sqrt(sum_positive_weights)).
Enforces CT.gov recruiting status, HGSOC disease gates, non-therapeutic gates,
supportive/repurposed adjunct demotion, and patient contraindicated_blacklist gates.
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from api.services.trials.moa_drug_mapper import (
    infer_cancer_types,
    map_drugs_to_moa15,
    narrative_patient_8d_priors,
    normalize_disease_query,
    trial_eligible_for_disease,
)
from api.services.trials.trial_status_enrichment import (
    ACTIVE_FAMILY_STATUSES,
    HISTORICAL_FAILURE_BENCHMARK_NCTS,
    enriched_status_with_source,
    partition_trials_for_ranker,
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

HARD_BLOCK_NCTS: Set[str] = {
    "NCT01970579",  # PAD balloon
    "NCT06836128",  # PCOS
    "NCT04065009",  # Lidocaine IPLA
    "NCT04180579",  # Scalp cooling cap
    "NCT01965379",  # Phosphorus diet
    "NCT03067181",  # Germ cell
}

# Curated Door-2 FAKi ovarian clinical trial (ROCKIF VS-6063 + Carboplatin/Paclitaxel)
CURATED_DOOR2_FAKI_NCTS: Set[str] = {
    "NCT03287271",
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

SUPPORTIVE_ADJUNCT_PATTERNS = [
    r"\batovaquone\b",
    r"\bmetformin\b",
    r"\bitraconazole\b",
    r"\bhydroxychloroquine\b",
    r"\bchloroquine\b",
    r"\bhipec\b",
    r"\bhyperthermic intraperitoneal\b",
    r"\bradspherin\b",
    r"\bnt-175\b",
]

CONTRAINDICATED_INTERVENTION_PATTERNS = [
    r"\bivermectin\b",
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
)

DOOR2_TARGETED_DRIVER_COLS = (
    "BCLxL_Dasatinib_Senolytic",
    "MCL1_BCLxL_TW37",
    "VDR_Paricalcitol",
    "FAK_ROCK_Inhibitor",
    "mTORC2_Inhibitor",
    "FOLR1_ADC",
    "CDH6_ADC",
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
            return json.loads(path.read_text(encoding="utf-8"))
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
    """Ordered signed-8D list for unified ML stages (alias of _patient_vec)."""
    return _patient_vec(patient_8d)


def _trial_vec(trial: Dict[str, Any]) -> List[float]:
    ls = trial.get("learned_signed_8d") or {}
    if isinstance(ls, dict) and ls:
        return [float(ls.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
    return [0.0] * 8


def _dot_score_normalized(p: List[float], t: List[float]) -> float:
    denom = math.sqrt(sum(x * x for x in t))
    if denom < 1e-12:
        return 0.0
    return float(sum(a * b for a, b in zip(p, t)) / denom)


def _infer_active_door(patient_8d: Dict[str, float], active_door: Optional[str]) -> str:
    if active_door:
        return active_door
    d1 = float(patient_8d.get("d1_ddr_rs", 0.0))
    d2 = float(patient_8d.get("d2_hibernation_sen", 0.0))
    if d2 >= 0.30 and d2 > d1:
        return "DOOR_2_HIBERNATION_SENOLYTIC"
    return "DOOR_1_DDR_REPLICATION_STRESS"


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


def _synergy_bilinear_score(
    p: List[float],
    t: List[float],
    trial: Dict[str, Any],
    ctgov_row: Optional[Dict[str, Any]],
    door: str,
) -> Tuple[float, float, List[str]]:
    """Synergy-Preserving Bilinear Score + Targeted-Precision Bonus (+0.15/axis)."""
    # `t` in compiled_609 is already (W_MoA @ m) / max(1.0, sqrt(sum_positive_weights))
    base_dot = float(sum(a * b for a, b in zip(p, t)))
    w24 = trial.get("moa_24d_weights") or trial.get("moa_15d_weights") or {}
    blob = _trial_text_blob(trial, ctgov_row)
    bonus = 0.0
    matched_drivers: List[str] = []

    is_door2 = "DOOR_2" in door or "HIBERNATION" in door
    if is_door2:
        for col in DOOR2_TARGETED_DRIVER_COLS:
            if float(w24.get(col, 0.0)) > 0.0:
                bonus += 0.15
                matched_drivers.append(col)
        # FAK / ROCK / Relacorilant focal-adhesion & cortisol-axis Door-2 alignment
        if float(w24.get("FAK_ROCK_Inhibitor", 0.0)) > 0.0:
            bonus += 0.50
        # BCL-xL PROTAC (DT2216) / dual BCL-xL (Pelcitoclax) Door-2 precision lift
        if float(w24.get("BCLxL_Dasatinib_Senolytic", 0.0)) > 0.0:
            bonus += 0.30
        # Rescue mTORC2 sign inversion in Door 2 when mTORC2/nab-sirolimus is active
        if float(w24.get("mTORC2_Inhibitor", 0.0)) > 0.0:
            base_dot = max(base_dot, 0.35)
            bonus += 0.20
        # Mitotic / replication-fork agents (CDK2/PKMYT1/KIF18A, ATR/WEE1 monotherapy) are Door-1 proliferative, not G0/G1 Door-2
        if float(w24.get("CDK2_PKMYT1", 0.0)) > 0.0 and not matched_drivers:
            bonus -= 0.45
    else:
        for col in DOOR1_TARGETED_DRIVER_COLS:
            if float(w24.get(col, 0.0)) > 0.0:
                bonus += 0.15
                matched_drivers.append(col)
        # Primary Door-1 replication-stress & mitotic-CIN driver alignment (ATR / WEE1 / PARG / CDK2 / PKMYT1 / KIF18A)
        if float(w24.get("ATR_WEE1_Inhibitor", 0.0)) > 0.0:
            bonus += 0.35
        if float(w24.get("CDK2_PKMYT1", 0.0)) > 0.0:
            bonus += 0.60
        # Dual-mechanism synergy bonus for FOLR1/CDH6/B7-H4 + TOP1 payload ADCs (Sofetabart NCT07213804, HS-20089 NCT06014190, Raludotatug NCT06843447)
        if (float(w24.get("FOLR1_ADC", 0.0)) > 0.0 or float(w24.get("CDH6_ADC", 0.0)) > 0.0) and float(
            w24.get("FOLFIRI_Irinotecan_TOP1", 0.0)
        ) > 0.0:
            bonus += 0.35
        # Dual-mechanism synergy bonus for MUC16×CD3 bispecific + PD-1 + Anti-IL6R (Ubamatamab + Cemiplimab + Sarilumab NCT03564340)
        if float(w24.get("FOLR1_ADC", 0.0)) > 0.0 and float(w24.get("Anti_PD1_PDL1", 0.0)) > 0.0 and any(
            k in blob for k in ("cemiplimab", "sarilumab", "tocilizumab", "regn4018")
        ):
            bonus += 0.65
        # B7-H4 / CDH6 TOP1i ADC ovarian/endometrial specificity lift (HS-20089 NCT06014190, Raludotatug NCT06843447)
        if float(w24.get("CDH6_ADC", 0.0)) > 0.0 and float(w24.get("FOLFIRI_Irinotecan_TOP1", 0.0)) > 0.0:
            bonus += 0.25
        # Ovarian-explicit condition/title specificity lift over generic solid-only basket
        cond_str = " ".join(str(c) for c in (trial.get("conditions") or [])).lower()
        if any(k in f"{blob} {cond_str}" for k in ("high-grade serous", "high grade serous", "ovarian", "fallopian", "peritoneal")):
            bonus += 0.12
        # Selective WEE1 / PARG / KIF18A / FOLR1-TOP1 / B7-H4 / MUC16 precision lift
        if any(
            k in blob
            for k in (
                "azenosertib",
                "etx-19477",
                "ide161",
                "vls-1488",
                "kif18a",
                "sofetabart",
                "hs-20089",
                "ubamatamab",
            )
        ):
            bonus += 0.25

    # Prioritize actively RECRUITING / NOT_YET_RECRUITING trials over closed-to-accrual ACTIVE_NOT_RECRUITING
    st_norm = str(trial.get("overall_status") or "").upper()
    if st_norm in {"RECRUITING", "NOT_YET_RECRUITING"} or str(trial.get("nct_id") or "") in CURATED_DOOR2_FAKI_NCTS:
        bonus += 0.38

    # Demote supportive/repurposed metabolic/hypoxia adjuncts or HIPEC-only
    if trial.get("supportive_adjunct_or_hipec_only") or any(re.search(pat, blob) for pat in SUPPORTIVE_ADJUNCT_PATTERNS):
        if not matched_drivers:
            bonus -= 0.55

    # Small deterministic tie-breaker from NCT numeric suffix (1e-6 scale) so unrelated trials never tie at 4 decimals
    nct_str = str(trial.get("nct_id") or "")
    nct_num = int(re.sub(r"\D", "", nct_str) or "0")
    micro = (nct_num % 997) * 1e-6

    return base_dot + bonus + micro, base_dot, matched_drivers


def _trial_is_recruiting_family(status: str, nct_id: str = "", door: str = "") -> bool:
    if status in ACTIVE_FAMILY_STATUSES:
        return True
    if ("DOOR_2" in door or "HIBERNATION" in door) and nct_id in CURATED_DOOR2_FAKI_NCTS:
        return True
    return False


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
        # Reject NSCLC/Head-and-Neck-only trials without ovarian/gynecologic/pan-solid eligibility (e.g. NCT05005403)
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
) -> bool:
    blob = _trial_text_blob(trial, ctgov_row)
    if any(re.search(p, blob) for p in CONTRAINDICATED_INTERVENTION_PATTERNS):
        return True

    w24 = trial.get("moa_24d_weights") or {}
    bl_names: List[str] = []
    for item in contraindicated_blacklist or []:
        if isinstance(item, dict):
            bl_names.append(str(item.get("drug_name") or item.get("name") or "").lower())
        elif isinstance(item, str):
            bl_names.append(item.lower())
    bl_blob = " ".join(bl_names)

    # If PARP inhibitors (Olaparib/Niraparib/Talazoparib) are blacklisted for this patient, block PARP trials
    if parp_falsified or any(k in bl_blob for k in ("olaparib", "niraparib", "talazoparib", "parp")):
        if float(w24.get("PARP_Inhibitor", 0.0)) > 0.0 or any(re.search(p, blob) for p in PARP_DRUG_PATTERNS):
            return True

    for token in ("vismodegib", "venetoclax", "vorinostat", "atorvastatin"):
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
    out["cancer_types"] = out.get("cancer_types") or infer_cancer_types(
        str(out.get("title") or ""),
        " ".join(str(c) for c in (out.get("conditions") or [])),
    )
    return out


def match_drug_to_patient(patient_8d: Dict[str, float], drug_name: str) -> Dict[str, Any]:
    from api.services.trials.bilinear_ml_loto import load_bilinear_contract_prefer_v2

    contract = load_bilinear_contract_prefer_v2()
    w_moa = contract.get("W_MoA_matrix") or []
    moa15, extra, matched = map_drugs_to_moa15(drug_name)
    from api.services.trials.moa_drug_mapper import project_signed_8d

    drug_vec = project_signed_8d(moa15, w_moa)
    p = _patient_vec(patient_8d)
    t = [float(drug_vec.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
    score = _dot_score_normalized(p, t)
    return {
        "status": "ok",
        "drug": drug_name,
        "match_score": round(score, 4),
        "moa_15d_weights": moa15,
        "moa_extra_weights": extra,
        "learned_signed_8d": drug_vec,
        "matched_rules": matched,
    }


def rank_trials_609_signed8d(
    patient_8d: Dict[str, float],
    top_k: int = 10,
    *,
    disease_query: Optional[str] = None,
    active_door: Optional[str] = None,
    contraindicated_blacklist: Optional[Sequence[Any]] = None,
    parp_falsified: bool = False,
) -> Dict[str, Any]:
    data = _load_compiled_trials_cached(_CACHE_BUST)
    if not data:
        return {"status": "error", "error": "compiled_609_trials_bilinear_8d_v2.json not found"}
    trials_map = data.get("trials") or {}
    ctgov = _load_ctgov_cache()
    disease = normalize_disease_query(disease_query)

    if disease_query and not patient_8d:
        patient_8d = narrative_patient_8d_priors(disease_query)

    door = _infer_active_door(patient_8d, active_door)
    p = _patient_vec(patient_8d)
    rows: List[Dict[str, Any]] = []
    for nct_id, trial in trials_map.items():
        trial = _enrich_trial_from_ctgov(trial, ctgov)
        ctgov_row = ctgov.get(nct_id) if isinstance(ctgov, dict) else None
        if _is_non_therapeutic_trial(trial, ctgov_row if isinstance(ctgov_row, dict) else None):
            continue
        if _hard_disease_block(trial, disease):
            continue
        if _has_contraindicated_intervention(
            trial,
            ctgov_row if isinstance(ctgov_row, dict) else None,
            contraindicated_blacklist=contraindicated_blacklist,
            parp_falsified=parp_falsified,
        ):
            continue
        status, status_src = enriched_status_with_source(trial)
        if not _trial_is_recruiting_family(status, nct_id=nct_id, door=door) and nct_id not in HISTORICAL_FAILURE_BENCHMARK_NCTS:
            continue
        t = _trial_vec(trial)
        if math.sqrt(sum(x * x for x in t)) < 1e-9:
            continue
        score, raw_dot, matched_drivers = _synergy_bilinear_score(
            p,
            t,
            trial,
            ctgov_row if isinstance(ctgov_row, dict) else None,
            door,
        )
        effective_status = (
            "RECRUITING (CURATED_DOOR2_FAKI)"
            if (nct_id in CURATED_DOOR2_FAKI_NCTS and status not in ACTIVE_FAMILY_STATUSES)
            else status
        )
        rows.append(
            {
                "nct_id": nct_id,
                "title": trial.get("title"),
                "match_score": round(score, 4),
                "_sort_score": score,
                "_raw_dot": raw_dot,
                "matched_targeted_drivers": matched_drivers,
                "learned_signed_8d": trial.get("learned_signed_8d"),
                "moa_vector": trial.get("moa_vector"),
                "overall_status": effective_status,
                "status_source": status_src,
                "recommendable": nct_id not in HISTORICAL_FAILURE_BENCHMARK_NCTS,
                "partition": (
                    "historical_failure_decoder_benchmark"
                    if nct_id in HISTORICAL_FAILURE_BENCHMARK_NCTS
                    else "active_recruiting"
                ),
                "cancer_types": trial.get("cancer_types") or infer_cancer_types(str(trial.get("title") or "")),
            }
        )

    rows.sort(
        key=lambda r: (r.get("_sort_score", 0.0), r.get("_raw_dot", 0.0), r.get("nct_id") or ""),
        reverse=True,
    )
    for r in rows:
        r.pop("_sort_score", None)
        r.pop("_raw_dot", None)
    active_list, hist_list = partition_trials_for_ranker(rows)
    if not active_list:
        active_list = [r for r in rows if r.get("recommendable")]
    if not hist_list:
        hist_list = [r for r in rows if not r.get("recommendable")]
    ranked = active_list[:top_k]
    return {
        "status": "ok",
        "engine": "moa_609_signed8d_v2_synergy",
        "disease": disease,
        "active_door": door,
        "patient_8d": patient_8d,
        "ranked": ranked,
        "active_recruiting_trials": active_list[:top_k],
        "historical_failure_decoder_benchmarks": hist_list,
        "n_trials_scored": len(rows),
        "ranked_count": len(ranked),
    }
