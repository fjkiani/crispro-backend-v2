"""609-trial signed-8D matching (W_MoA bilinear v2) — RUO.

PATH A: drug ranking via magnitude-preserving dot score (p·t)/||t||₂.
PATH B: trials ranked by same score + CTGov status + disease gates.
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from api.services.trials.moa_drug_mapper import (
    infer_cancer_types,
    map_drugs_to_moa15,
    narrative_patient_8d_priors,
    normalize_disease_query,
    trial_eligible_for_disease,
)
from api.services.trials.bilinear_ml_loto import load_bilinear_contract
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
}

BREAST_ONLY_PATTERNS = re.compile(
    r"\bbreast\b(?!\s*cancer.*ovarian)|\bbreast\s+cancer\b|\bher2\+?\s+breast|\btnbc\b",
    re.I,
)
OVARIAN_SOLID_DEFAULT = frozenset(
    {"ovarian", "fallopian", "peritoneal", "gynecologic", "solid_tumor", "unknown"}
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


def _trial_is_recruiting_family(status: str) -> bool:
    return status in ACTIVE_FAMILY_STATUSES


def _hard_disease_block(trial: Dict[str, Any], disease: Optional[str]) -> bool:
    nct = str(trial.get("nct_id") or "")
    if nct in HARD_BLOCK_NCTS:
        return True
    title = (trial.get("title") or "").lower()
    cond_blob = " ".join(str(c) for c in (trial.get("conditions") or [])).lower()
    blob = f"{title} {cond_blob}"

    if disease in {None, "ovarian", "unknown"}:
        if BREAST_ONLY_PATTERNS.search(blob) and "ovarian" not in blob:
            if not any(k in blob for k in ("fallopian", "peritoneal", "solid tumor", "gynecolog")):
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
    if disease and not trial_eligible_for_disease(trial, disease):
        return True
    return False


def _is_non_therapeutic_trial(trial: Dict[str, Any], ctgov_row: Optional[Dict]) -> bool:
    if trial.get("non_therapeutic_intervention"):
        return True
    blob = f"{trial.get('title') or ''} ".lower()
    if ctgov_row:
        for inv in ctgov_row.get("interventions") or []:
            if isinstance(inv, dict):
                blob += f" {inv.get('name') or ''} {inv.get('description') or ''}"
        blob += " " + " ".join(str(c) for c in (ctgov_row.get("conditions") or []))
    return any(re.search(p, blob) for p in NON_THERAPEUTIC_INTERVENTION_PATTERNS)


def _has_contraindicated_intervention(trial: Dict[str, Any], ctgov_row: Optional[Dict]) -> bool:
    blob = f"{trial.get('title') or ''}"
    if ctgov_row:
        for inv in ctgov_row.get("interventions") or []:
            if isinstance(inv, dict):
                blob += f" {inv.get('name') or ''} {inv.get('description') or ''}"
    blob = blob.lower()
    return any(re.search(p, blob) for p in CONTRAINDICATED_INTERVENTION_PATTERNS)


def _enrich_trial_from_ctgov(trial: Dict[str, Any], ctgov: Dict[str, Any]) -> Dict[str, Any]:
    nct = str(trial.get("nct_id") or "")
    row = ctgov.get(nct) if isinstance(ctgov, dict) else None
    if not isinstance(row, dict):
        return trial
    out = dict(trial)
    out["conditions"] = row.get("conditions") or out.get("conditions") or []
    out["cancer_types"] = infer_cancer_types(
        str(out.get("title") or ""),
        " ".join(out["conditions"]),
    )
    st = row.get("overall_status")
    if st:
        out.setdefault("provenance", {})["overall_status"] = st
        out["overall_status"] = st
    return out


def match_drug_to_patient(patient_8d: Dict[str, float], drug_name: str) -> Dict[str, Any]:
    from api.services.trials.bilinear_ml_loto import load_bilinear_contract_prefer_v2

    contract = load_bilinear_contract_prefer_v2()
    w_moa = contract.get("W_MoA_matrix") or []
    moa15, extra, matched = map_drugs_to_moa15(drug_name)
    from api.services.trials.moa_drug_mapper import MOA_15_CLASSES, project_signed_8d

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
) -> Dict[str, Any]:
    data = _load_compiled_trials_cached(_CACHE_BUST)
    if not data:
        return {"status": "error", "error": "compiled_609_trials_bilinear_8d_v2.json not found"}
    trials_map = data.get("trials") or {}
    ctgov = _load_ctgov_cache()
    disease = normalize_disease_query(disease_query)

    if disease_query and not patient_8d:
        patient_8d = narrative_patient_8d_priors(disease_query)

    p = _patient_vec(patient_8d)
    rows: List[Dict[str, Any]] = []
    for nct_id, trial in trials_map.items():
        trial = _enrich_trial_from_ctgov(trial, ctgov)
        ctgov_row = ctgov.get(nct_id) if isinstance(ctgov, dict) else None
        if _is_non_therapeutic_trial(trial, ctgov_row if isinstance(ctgov_row, dict) else None):
            continue
        if _hard_disease_block(trial, disease):
            continue
        if _has_contraindicated_intervention(trial, ctgov_row if isinstance(ctgov_row, dict) else None):
            continue
        status, status_src = enriched_status_with_source(trial)
        if not _trial_is_recruiting_family(status) and nct_id not in HISTORICAL_FAILURE_BENCHMARK_NCTS:
            continue
        t = _trial_vec(trial)
        if math.sqrt(sum(x * x for x in t)) < 1e-9:
            continue
        score = _dot_score_normalized(p, t)
        raw_dot = float(sum(a * b for a, b in zip(p, t)))
        rows.append(
            {
                "nct_id": nct_id,
                "title": trial.get("title"),
                "match_score": round(score, 4),
                "_raw_dot": raw_dot,
                "learned_signed_8d": trial.get("learned_signed_8d"),
                "moa_vector": trial.get("moa_vector"),
                "overall_status": status,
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
        key=lambda r: (r.get("match_score", 0.0), r.get("_raw_dot", 0.0), r.get("nct_id") or ""),
        reverse=True,
    )
    for r in rows:
        r.pop("_raw_dot", None)
    ranked = rows[:top_k]
    active_list, hist_list = partition_trials_for_ranker(rows)
    return {
        "status": "ok",
        "engine": "moa_609_signed8d_v2",
        "disease": disease,
        "patient_8d": patient_8d,
        "ranked": ranked,
        "active_recruiting_trials": active_list[:top_k],
        "historical_failure_decoder_benchmarks": hist_list,
        "n_trials_scored": len(rows),
        "ranked_count": len(ranked),
    }