#!/usr/bin/env python3
"""Hard runtime anti-answer-key ablations for moa_609_signed8d_v2_synergy.

Prints full stdout numbers for Experiments 1–6 and writes
/tmp/ranker_anti_answer_key_receipt.json
"""
from __future__ import annotations

import json
import math
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.services.trials.moa_609_ranker import (  # noqa: E402
    DOOR1_TARGETED_DRIVER_COLS,
    SUPPORTIVE_ADJUNCT_PATTERNS,
    _CACHE_BUST,
    _enrich_trial_from_ctgov,
    _hard_disease_block,
    _has_contraindicated_intervention,
    _infer_active_door,
    _is_non_therapeutic_trial,
    _load_compiled_trials_cached,
    _load_ctgov_cache,
    _patient_vec,
    _synergy_bilinear_score,
    _trial_text_blob,
    _trial_vec,
    HISTORICAL_FAILURE_BENCHMARK_NCTS,
    HISTORICAL_LANDMARK_NCTS,
    SIGNED_AXIS_ORDER,
    rank_trials_609_signed8d,
)
from api.services.trials.moa_drug_mapper import normalize_disease_query  # noqa: E402
from api.services.trials.trial_status_enrichment import (  # noqa: E402
    ACTIVE_STATUSES,
    enriched_status_with_source,
)

P_A = {
    "d1_ddr_rs": 0.72,
    "d2_hibernation_sen": 0.18,
    "d3_rtk_egfr_addiction": 0.10,
    "d4_ras_raf_oncogenic": 0.08,
    "d5_io_effector": 0.22,
    "d6_stroma_myeloid_barrier": 0.35,
    "d7_surface_adc_payload": 0.68,
    "d8_angio_metabolic_safety": 0.40,
}
P_Z = {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
DOOR = "DOOR_1_DDR_REPLICATION_STRESS"
DISEASE = "ovarian"


def jaccard(a: List[str], b: List[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


def micro_for(nct: str) -> float:
    nct_num = int(re.sub(r"\D", "", nct) or "0")
    return (nct_num % 997) * 1e-6


def door1_bonus_breakdown(
    trial: Dict[str, Any],
    ctgov_row: Optional[Dict[str, Any]],
    *,
    parp_falsified: bool = False,
    v14_subgates: Optional[Dict[str, float]] = None,
) -> Tuple[float, List[Dict[str, Any]]]:
    """Duplicate Door1 bonus terms from _synergy_bilinear_score for audit."""
    w24 = trial.get("moa_24d_weights") or trial.get("moa_15d_weights") or {}
    blob = _trial_text_blob(trial, ctgov_row)
    sg = v14_subgates or {}
    d1a_parp = float(sg.get("Door1A_PARP_Specific", 0.0))
    d1b_cin = float(sg.get("Door1B_CDK2_PKMYT1_CIN_Specific", 0.0))
    has_ccne1 = float(sg.get("has_ccne1", 0.0)) > 0.0
    brca12_alt = float(sg.get("brca12_alt", 0.0)) > 0.0
    bonus = 0.0
    terms: List[Dict[str, Any]] = []
    matched_drivers: List[str] = []

    for col in DOOR1_TARGETED_DRIVER_COLS:
        if float(w24.get(col, 0.0)) > 0.0:
            bonus += 0.15
            matched_drivers.append(col)
            terms.append({"term": f"targeted_{col}", "delta": 0.15, "source": "moa_24d_weights"})
    if not parp_falsified and float(w24.get("PARP_Inhibitor", 0.0)) > 0.0:
        matched_drivers.append("PARP_Inhibitor")
        delta = 0.15 + (0.45 * d1a_parp if brca12_alt else 0.0)
        bonus += delta
        terms.append({"term": "PARP_Inhibitor", "delta": delta, "source": "moa_24d_weights"})
    if float(w24.get("ATR_WEE1_Inhibitor", 0.0)) > 0.0:
        bonus += 0.35
        terms.append({"term": "ATR_WEE1_extra", "delta": 0.35, "source": "moa_24d_weights"})
    if float(w24.get("CDK2_PKMYT1", 0.0)) > 0.0:
        delta = 0.60 + (0.35 * d1b_cin if has_ccne1 else 0.0)
        bonus += delta
        terms.append({"term": "CDK2_PKMYT1_extra", "delta": delta, "source": "moa_24d_weights"})
    if (float(w24.get("FOLR1_ADC", 0.0)) > 0.0 or float(w24.get("CDH6_ADC", 0.0)) > 0.0) and float(
        w24.get("FOLFIRI_Irinotecan_TOP1", 0.0)
    ) > 0.0:
        bonus += 0.35
        terms.append({"term": "ADC_TOP1_combo", "delta": 0.35, "source": "moa_24d_weights"})
    if float(w24.get("FOLR1_ADC", 0.0)) > 0.0 and float(w24.get("Anti_PD1_PDL1", 0.0)) > 0.0 and any(
        k in blob for k in ("cemiplimab", "sarilumab", "tocilizumab", "regn4018")
    ):
        bonus += 0.65
        terms.append({"term": "FOLR1_IO_keyword", "delta": 0.65, "source": "moa_24d+keyword"})
    if float(w24.get("CDH6_ADC", 0.0)) > 0.0 and float(w24.get("FOLFIRI_Irinotecan_TOP1", 0.0)) > 0.0:
        bonus += 0.25
        terms.append({"term": "CDH6_TOP1_extra", "delta": 0.25, "source": "moa_24d_weights"})
    cond_str = " ".join(str(c) for c in (trial.get("conditions") or [])).lower()
    if any(k in f"{blob} {cond_str}" for k in ("high-grade serous", "high grade serous", "ovarian", "fallopian", "peritoneal")):
        bonus += 0.12
        terms.append({"term": "ovarian_keyword", "delta": 0.12, "source": "keyword_independent_of_patient"})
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
        terms.append({"term": "priority_drug_keyword", "delta": 0.25, "source": "keyword_independent_of_patient"})
    if trial.get("supportive_adjunct_or_hipec_only") or any(re.search(pat, blob) for pat in SUPPORTIVE_ADJUNCT_PATTERNS):
        if not matched_drivers:
            bonus -= 0.55
            terms.append({"term": "supportive_penalty", "delta": -0.55, "source": "keyword"})
    return bonus, terms


def score_pool(
    patient_8d: Dict[str, float],
    *,
    scramble_t: bool = False,
    scramble_seed: int = 0,
    zero_t: bool = False,
) -> List[Dict[str, Any]]:
    data = _load_compiled_trials_cached(_CACHE_BUST)
    if not data:
        raise RuntimeError("compiled_609_trials_bilinear_8d_v2.json not found")
    trials_map = data.get("trials") or {}
    ctgov = _load_ctgov_cache()
    disease = normalize_disease_query(DISEASE)
    door = _infer_active_door(patient_8d, DOOR)
    p = _patient_vec(patient_8d)
    rng = random.Random(scramble_seed)
    rows: List[Dict[str, Any]] = []

    for nct_id, trial0 in trials_map.items():
        trial = _enrich_trial_from_ctgov(trial0, ctgov)
        ctgov_row = ctgov.get(nct_id) if isinstance(ctgov, dict) else None
        ctgov_d = ctgov_row if isinstance(ctgov_row, dict) else None
        if _is_non_therapeutic_trial(trial, ctgov_d):
            continue
        if _hard_disease_block(trial, disease):
            continue
        if _has_contraindicated_intervention(trial, ctgov_d):
            continue
        status, status_src = enriched_status_with_source(trial)
        is_recruiting = status in ACTIVE_STATUSES
        is_landmark = nct_id in HISTORICAL_LANDMARK_NCTS or status == "ACTIVE_NOT_RECRUITING"
        if not is_recruiting and not is_landmark:
            continue
        if not (is_recruiting and nct_id not in HISTORICAL_FAILURE_BENCHMARK_NCTS):
            continue  # active recruiting pool only for ranking ablations
        t = _trial_vec(trial)
        if math.sqrt(sum(x * x for x in t)) < 1e-9:
            continue
        t_used = list(t)
        if zero_t:
            t_used = [0.0] * 8
        elif scramble_t:
            # Scramble: permute axes of trial vector so patient·t is nonsense,
            # while door bonuses (moa_24d / keywords) stay intact.
            idxs = list(range(8))
            rng.shuffle(idxs)
            t_used = [t[i] for i in idxs]
            # Also add noise so scramble is not a recoverable permutation of biology
            noise = [rng.uniform(-1.0, 1.0) for _ in range(8)]
            t_used = [a + 0.5 * b for a, b in zip(t_used, noise)]

        score, base_dot, bonus, micro, matched = _synergy_bilinear_score(
            p, t_used, trial, ctgov_d, door
        )
        bonus_audit, terms = door1_bonus_breakdown(trial, ctgov_d)
        rows.append(
            {
                "nct_id": nct_id,
                "title": trial.get("title"),
                "match_score": float(score),
                "base_dot": float(base_dot),
                "bonus": float(bonus),
                "bonus_audit": float(bonus_audit),
                "micro": float(micro),
                "bonus_pct_of_score": (bonus / score * 100.0) if abs(score) > 1e-12 else float("nan"),
                "matched_targeted_drivers": matched,
                "bonus_terms": terms,
                "overall_status": status,
                "status_source": status_src,
                "learned_signed_8d": {ax: float(t[i]) for i, ax in enumerate(SIGNED_AXIS_ORDER)},
                "t_used": t_used,
            }
        )
    return rows


def top_ncts(rows: List[Dict[str, Any]], key: str, n: int = 5) -> List[Dict[str, Any]]:
    return sorted(rows, key=lambda r: (r[key], r["nct_id"]), reverse=True)[:n]


def print_table(title: str, rows: List[Dict[str, Any]], keys: List[str]) -> None:
    print(f"\n=== {title} ===")
    hdr = " | ".join(f"{k:>14}" for k in keys)
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        cells = []
        for k in keys:
            v = r.get(k)
            if isinstance(v, float):
                cells.append(f"{v:14.6f}")
            else:
                cells.append(f"{str(v):>14}")
        print(" | ".join(cells))


def main() -> None:
    print("=" * 72)
    print("RANKER ANTI-ANSWER-KEY ABLATION — LIVE RUNTIME")
    print("engine: moa_609_signed8d_v2_synergy")
    print("=" * 72)

    # Sanity: official API top10 for P_A
    api_pa = rank_trials_609_signed8d(P_A, top_k=10, disease_query=DISEASE, active_door=DOOR)
    api_pz = rank_trials_609_signed8d(P_Z, top_k=10, disease_query=DISEASE, active_door=DOOR)
    print(f"\nAPI status P_A={api_pa.get('status')} n_scored={api_pa.get('n_trials_scored')} door={api_pa.get('active_door')}")
    print(f"API status P_Z={api_pz.get('status')} n_scored={api_pz.get('n_trials_scored')} door={api_pz.get('active_door')}")
    print(
        "API P_A top10 NCT/match/base_dot/bonus/micro:",
        [
            (r["nct_id"], r["match_score"], r.get("base_dot"), r.get("bonus"), r.get("micro"))
            for r in api_pa["ranked"]
        ],
    )
    print(
        "API P_Z top10 NCT/match/base_dot/bonus/micro:",
        [
            (r["nct_id"], r["match_score"], r.get("base_dot"), r.get("bonus"), r.get("micro"))
            for r in api_pz["ranked"]
        ],
    )

    # API-returned split identity: round(base+bonus+micro,4)==match_score
    def _api_split_identity(label: str, ranked: List[Dict[str, Any]]) -> None:
        ok_round = True
        for r in ranked:
            bd = float(r["base_dot"])
            bn = float(r["bonus"])
            mi = float(r["micro"])
            ms = float(r["match_score"])
            if round(bd + bn + mi, 4) != ms:
                ok_round = False
                print(
                    f"  FAIL {label} {r['nct_id']}: round({bd}+{bn}+{mi},4)="
                    f"{round(bd + bn + mi, 4)} != match_score={ms}"
                )
        print(f"API {label} top{len(ranked)} round(base_dot+bonus+micro,4)==match_score: {ok_round}")

    _api_split_identity("P_A", api_pa["ranked"])
    _api_split_identity("P_Z", api_pz["ranked"])
    if api_pz["ranked"]:
        top_z = api_pz["ranked"][0]
        print(
            f"API P_Z top1: nct={top_z['nct_id']} match={top_z['match_score']} "
            f"base_dot={top_z['base_dot']} bonus={top_z['bonus']} micro={top_z['micro']}"
        )

    # ---- Experiment 1 ----
    print("\n" + "#" * 72)
    print("# EXPERIMENT 1 — Score split on real ranked rows (P_A Door1 ovarian)")
    print("#" * 72)
    pool_a = score_pool(P_A)
    pool_z = score_pool(P_Z)
    print(f"Active recruiting scored pool size: P_A={len(pool_a)} P_Z={len(pool_z)}")
    top10_a = top_ncts(pool_a, "match_score", 10)
    # Cross-check API order
    api_ncts = [r["nct_id"] for r in api_pa["ranked"]]
    our_ncts = [r["nct_id"] for r in top10_a]
    print(f"API top10 vs recomputed top10 identical: {api_ncts == our_ncts}")
    if api_ncts != our_ncts:
        print("  API:", api_ncts)
        print("  OURS:", our_ncts)

    exp1_rows = []
    print(
        f"{'NCT':<12} {'match':>10} {'base_dot':>10} {'bonus':>10} {'micro':>12} {'bonus%':>8} drivers"
    )
    for r in top10_a:
        bp = r["bonus_pct_of_score"]
        print(
            f"{r['nct_id']:<12} {r['match_score']:10.6f} {r['base_dot']:10.6f} "
            f"{r['bonus']:10.6f} {r['micro']:12.6e} {bp:7.1f}% {r['matched_targeted_drivers']}"
        )
        exp1_rows.append(
            {
                "nct_id": r["nct_id"],
                "match_score": r["match_score"],
                "base_dot": r["base_dot"],
                "bonus": r["bonus"],
                "micro": r["micro"],
                "bonus_pct_of_score": r["bonus_pct_of_score"],
                "matched_targeted_drivers": r["matched_targeted_drivers"],
                "bonus_terms": r["bonus_terms"],
            }
        )
    bonus_pcts = [r["bonus_pct_of_score"] for r in top10_a]
    print(
        f"Top10 bonus% of score: min={min(bonus_pcts):.1f} median={sorted(bonus_pcts)[len(bonus_pcts)//2]:.1f} "
        f"max={max(bonus_pcts):.1f} mean={sum(bonus_pcts)/len(bonus_pcts):.1f}"
    )

    # ---- Experiment 2 ----
    print("\n" + "#" * 72)
    print("# EXPERIMENT 2 — Biology-only vs full vs bonus-dominated ranking")
    print("#" * 72)

    def ranking_bundle(pool: List[Dict[str, Any]], label: str) -> Dict[str, Any]:
        full = top_ncts(pool, "match_score", 5)
        base = top_ncts(pool, "base_dot", 5)
        bonus = top_ncts(pool, "bonus", 5)
        full_ids = [r["nct_id"] for r in full]
        base_ids = [r["nct_id"] for r in base]
        bonus_ids = [r["nct_id"] for r in bonus]
        print(f"\n-- {label} --")
        print_table(
            f"{label} FULL top5",
            full,
            ["nct_id", "match_score", "base_dot", "bonus"],
        )
        print_table(
            f"{label} BASE_DOT-ONLY top5",
            base,
            ["nct_id", "base_dot", "match_score", "bonus"],
        )
        print_table(
            f"{label} BONUS-ONLY top5",
            bonus,
            ["nct_id", "bonus", "match_score", "base_dot"],
        )
        n_full_in_base = len(set(full_ids) & set(base_ids))
        n_full_in_bonus = len(set(full_ids) & set(bonus_ids))
        j_fb = jaccard(full_ids, base_ids)
        j_fbon = jaccard(full_ids, bonus_ids)
        j_bb = jaccard(base_ids, bonus_ids)
        print(
            f"{label} OVERLAP: full∩base_dot={n_full_in_base}/5 Jaccard={j_fb:.3f} | "
            f"full∩bonus={n_full_in_bonus}/5 Jaccard={j_fbon:.3f} | "
            f"base∩bonus Jaccard={j_bb:.3f}"
        )
        return {
            "full": full,
            "base_dot": base,
            "bonus": bonus,
            "full_ids": full_ids,
            "base_ids": base_ids,
            "bonus_ids": bonus_ids,
            "n_full_in_base": n_full_in_base,
            "n_full_in_bonus": n_full_in_bonus,
            "jaccard_full_base": j_fb,
            "jaccard_full_bonus": j_fbon,
            "jaccard_base_bonus": j_bb,
        }

    bundle_a = ranking_bundle(pool_a, "P_A")
    bundle_z = ranking_bundle(pool_z, "P_Z")

    # P_Z must have base_dot ~ 0
    z_base_abs = [abs(r["base_dot"]) for r in pool_z]
    print(
        f"\nP_Z base_dot sanity: max|base_dot|={max(z_base_abs):.6e} "
        f"mean|base_dot|={sum(z_base_abs)/len(z_base_abs):.6e}"
    )
    print("P_Z top5 FULL (bonus floor):")
    for r in bundle_z["full"]:
        print(
            f"  {r['nct_id']} match={r['match_score']:.6f} base_dot={r['base_dot']:.6e} "
            f"bonus={r['bonus']:.6f} bonus%={r['bonus_pct_of_score']:.1f}"
        )

    # ---- Experiment 3 ----
    print("\n" + "#" * 72)
    print("# EXPERIMENT 3 — Scramble trial vector contribution; KEEP door bonuses")
    print("# What scrambled: learned_signed_8d trial vector t (axis permute + noise).")
    print("# What kept: moa_24d_weights + keyword door bonus logic + micro.")
    print("#" * 72)
    pool_a_scr = score_pool(P_A, scramble_t=True, scramble_seed=42)
    pool_a_zerot = score_pool(P_A, zero_t=True)
    full_scr = top_ncts(pool_a_scr, "match_score", 5)
    full_zerot = top_ncts(pool_a_zerot, "match_score", 5)
    ids_full = bundle_a["full_ids"]
    ids_scr = [r["nct_id"] for r in full_scr]
    ids_zerot = [r["nct_id"] for r in full_zerot]
    print_table("P_A SCRAMBLED-t FULL top5", full_scr, ["nct_id", "match_score", "base_dot", "bonus"])
    print_table("P_A ZERO-t (bonus-only biology path) FULL top5", full_zerot, ["nct_id", "match_score", "base_dot", "bonus"])
    print(
        f"Jaccard unscrambled-full vs scrambled-t-full: {jaccard(ids_full, ids_scr):.3f} "
        f"overlap={len(set(ids_full)&set(ids_scr))}/5"
    )
    print(
        f"Jaccard unscrambled-full vs zero-t-full: {jaccard(ids_full, ids_zerot):.3f} "
        f"overlap={len(set(ids_full)&set(ids_zerot))}/5"
    )
    print(
        f"Jaccard scrambled-t-full vs bonus-only top5: {jaccard(ids_scr, bundle_a['bonus_ids']):.3f}"
    )
    print(
        f"Jaccard zero-t-full vs bonus-only top5: {jaccard(ids_zerot, bundle_a['bonus_ids']):.3f}"
    )
    print(
        f"Jaccard P_A full vs P_Z full: {jaccard(ids_full, bundle_z['full_ids']):.3f} "
        f"overlap={len(set(ids_full)&set(bundle_z['full_ids']))}/5"
    )

    # Also scramble across multiple seeds for stability of conclusion
    overlaps = []
    for seed in range(10):
        scr = score_pool(P_A, scramble_t=True, scramble_seed=seed)
        ids = [r["nct_id"] for r in top_ncts(scr, "match_score", 5)]
        overlaps.append(len(set(ids_full) & set(ids)))
    print(f"Scramble seeds 0..9: unscrambled-full∩scrambled-full counts = {overlaps} mean={sum(overlaps)/len(overlaps):.2f}/5")

    # ---- Experiment 4 ----
    print("\n" + "#" * 72)
    print("# EXPERIMENT 4 — Door bonus keyword answer key (P_Z top3)")
    print("# Patient biology magnitude is ZERO; bonuses must come from MoA/keywords only.")
    print("#" * 72)
    pz_top3 = top_ncts(pool_z, "match_score", 3)
    exp4 = []
    for r in pz_top3:
        print(f"\n{r['nct_id']}  match={r['match_score']:.6f} base_dot={r['base_dot']:.6e} bonus={r['bonus']:.6f}")
        print(f"  title: {str(r.get('title') or '')[:100]}")
        print(f"  drivers: {r['matched_targeted_drivers']}")
        for t in r["bonus_terms"]:
            print(f"    +{t['delta']:+.2f}  {t['term']}  [{t['source']}]")
        print(f"  sum(terms)={sum(t['delta'] for t in r['bonus_terms']):.6f}  bonus_from_score_split={r['bonus']:.6f}")
        exp4.append(
            {
                "nct_id": r["nct_id"],
                "match_score": r["match_score"],
                "base_dot": r["base_dot"],
                "bonus": r["bonus"],
                "bonus_terms": r["bonus_terms"],
                "matched_targeted_drivers": r["matched_targeted_drivers"],
            }
        )

    # Quantify: same bonus for P_A and P_Z on same NCT?
    a_by = {r["nct_id"]: r for r in pool_a}
    z_by = {r["nct_id"]: r for r in pool_z}
    shared = sorted(set(a_by) & set(z_by))
    bonus_diffs = [abs(a_by[n]["bonus"] - z_by[n]["bonus"]) for n in shared]
    print(
        f"\nBonus(P_A)-Bonus(P_Z) across {len(shared)} shared NCTs: "
        f"max_abs_diff={max(bonus_diffs):.6e} mean_abs={sum(bonus_diffs)/len(bonus_diffs):.6e}"
    )
    print("(Expect ~0 when v14_subgates empty — Door1 bonuses independent of patient magnitude)")

    # ---- Experiment 5 ----
    print("\n" + "#" * 72)
    print("# EXPERIMENT 5 — External vs baked LOTO AUROCs")
    print("#" * 72)
    decoder_path = ROOT / "api" / "services" / "trials" / "models" / "crispro_8d_bilinear_decoder_v2.json"
    decoder = json.loads(decoder_path.read_text())
    summary = decoder.get("loto_validation_summary") or {}
    cohorts = decoder.get("loto_patient_cohorts") or []
    print(f"decoder: {decoder_path}")
    print(f"mean_loto_cohort_auroc (STORED): {summary.get('mean_loto_cohort_auroc')}")
    print(f"n cohorts: {len(cohorts)}")
    print("Per-cohort STORED loto_heldout_auroc:")
    for c in cohorts:
        print(
            f"  {c.get('cohort_id')}: auroc={c.get('loto_heldout_auroc')} "
            f"n={c.get('n_total')} has_learned_vector={'learned_loto_vector_8d' in c} "
            f"has_patient_level_scores={'patient_scores' in c or 'per_patient' in c}"
        )

    # Search for recomputation artifacts / scripts
    hits = []
    for pat in ("**/fit_bilinear*", "**/build*bilinear*", "**/loto*", "**/*decoder*receipt*"):
        hits.extend(str(p) for p in ROOT.glob(pat) if p.is_file())
    # Also search py for recompute functions
    recompute_mentions = []
    for p in (ROOT / "scripts").rglob("*.py"):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "loto_heldout_auroc" in txt or "loto_patient_cohorts" in txt:
            recompute_mentions.append(str(p.relative_to(ROOT)))
    for p in (ROOT / "api").rglob("*.py"):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "loto_heldout_auroc" in txt and ("roc_auc" in txt or "recompute" in txt.lower()):
            recompute_mentions.append(str(p.relative_to(ROOT)))

    print(f"Artifact glob hits (fit/build/loto/decoder receipts): {hits[:20] or 'NONE'}")
    print(f"Scripts mentioning loto_heldout_auroc / loto_patient_cohorts: {recompute_mentions or 'NONE'}")
    print(
        "VERDICT Exp5: LOTO AUROCs are BAKED CLAIMS in JSON. "
        "Cohorts store aggregate auroc + a single learned_loto_vector_8d; "
        "NO per-patient response labels / score matrices on disk to recompute AUROC. "
        "bilinear_ml_loto.py scores a patient against MoA weights; it does NOT recompute LOTO AUROCs. "
        "api/tests/test_bilinear_ml_loto_engine.py only checks fixture scoring, not AUROC recomputation."
    )

    # ---- Experiment 6 ----
    print("\n" + "#" * 72)
    print("# EXPERIMENT 6 — Published HR contrast PRIME_RAS_WT_vs_MUT")
    print("#" * 72)
    contrasts = decoder.get("loto_subgroup_hr_contrasts") or []
    prime = next(c for c in contrasts if c.get("contrast_id") == "PRIME_RAS_WT_vs_MUT")
    print(json.dumps(prime, indent=2))
    stored_delta = float(prime["loto_predicted_delta"])
    from_scores = float(prime["loto_score_pos"]) - float(prime["loto_score_neg"])
    print(f"stored loto_predicted_delta={stored_delta}")
    print(f"recomputed from stored scores pos-neg={from_scores}  abs_err={abs(stored_delta-from_scores):.6e}")
    print(
        "Independent recompute from vectors? "
        "JSON has loto_score_pos/neg and published HRs side-by-side, but NO pos/neg patient "
        "or drug vectors for this contrast. Cannot independently recompute delta from W_MoA "
        "without external cohort matrices. Delta is STORED (arithmetically consistent with "
        "its own stored scores), not independently recomputed here."
    )
    print(f"published HR pos={prime['hr_biomarker_pos']} neg={prime['hr_biomarker_neg']} "
          f"published_log_hr_contrast={prime['published_log_hr_contrast']}")

    # ---- Summary stats for verdict ----
    print("\n" + "#" * 72)
    print("# VERDICT STATS")
    print("#" * 72)
    print(
        f"P_A: full∩base={bundle_a['n_full_in_base']}/5 (J={bundle_a['jaccard_full_base']:.3f}) "
        f"full∩bonus={bundle_a['n_full_in_bonus']}/5 (J={bundle_a['jaccard_full_bonus']:.3f})"
    )
    print(
        f"P_Z: all base_dot≈0; ranking IS bonus ranking. "
        f"full∩bonus={bundle_z['n_full_in_bonus']}/5"
    )
    print(
        f"Scramble mean overlap with unscrambled top5: {sum(overlaps)/len(overlaps):.2f}/5"
    )
    mean_bonus_pct_top5 = sum(r["bonus_pct_of_score"] for r in bundle_a["full"]) / 5
    print(f"P_A full top5 mean bonus% of score: {mean_bonus_pct_top5:.1f}%")

    receipt = {
        "engine": "moa_609_signed8d_v2_synergy",
        "door": DOOR,
        "disease": DISEASE,
        "patients": {"P_A": P_A, "P_Z": P_Z},
        "pool_sizes": {"P_A": len(pool_a), "P_Z": len(pool_z)},
        "experiment_1_pa_top10": exp1_rows,
        "experiment_2": {
            "P_A": {
                "full_top5": [
                    {"nct_id": r["nct_id"], "match_score": r["match_score"], "base_dot": r["base_dot"], "bonus": r["bonus"]}
                    for r in bundle_a["full"]
                ],
                "base_dot_top5": [
                    {"nct_id": r["nct_id"], "base_dot": r["base_dot"], "match_score": r["match_score"], "bonus": r["bonus"]}
                    for r in bundle_a["base_dot"]
                ],
                "bonus_top5": [
                    {"nct_id": r["nct_id"], "bonus": r["bonus"], "match_score": r["match_score"], "base_dot": r["base_dot"]}
                    for r in bundle_a["bonus"]
                ],
                "jaccard_full_base": bundle_a["jaccard_full_base"],
                "jaccard_full_bonus": bundle_a["jaccard_full_bonus"],
                "n_full_in_base": bundle_a["n_full_in_base"],
                "n_full_in_bonus": bundle_a["n_full_in_bonus"],
            },
            "P_Z": {
                "full_top5": [
                    {
                        "nct_id": r["nct_id"],
                        "match_score": r["match_score"],
                        "base_dot": r["base_dot"],
                        "bonus": r["bonus"],
                        "bonus_pct_of_score": r["bonus_pct_of_score"],
                    }
                    for r in bundle_z["full"]
                ],
                "jaccard_full_bonus": bundle_z["jaccard_full_bonus"],
                "max_abs_base_dot": max(z_base_abs),
            },
        },
        "experiment_3_scramble": {
            "what_scrambled": "trial learned_signed_8d vector t: axis permute + Uniform(-1,1)*0.5 noise",
            "what_kept": "door bonus logic from moa_24d_weights + keywords + micro",
            "unscrambled_full_top5": ids_full,
            "scrambled_seed42_full_top5": ids_scr,
            "zero_t_full_top5": ids_zerot,
            "jaccard_full_vs_scrambled": jaccard(ids_full, ids_scr),
            "jaccard_full_vs_zerot": jaccard(ids_full, ids_zerot),
            "jaccard_pa_full_vs_pz_full": jaccard(ids_full, bundle_z["full_ids"]),
            "scramble_seed_overlaps_with_unscrambled_top5": overlaps,
            "scramble_mean_overlap": sum(overlaps) / len(overlaps),
        },
        "experiment_4_pz_bonus_breakdown": exp4,
        "bonus_independence": {
            "n_shared_ncts": len(shared),
            "max_abs_bonus_diff_pa_vs_pz": max(bonus_diffs),
            "mean_abs_bonus_diff_pa_vs_pz": sum(bonus_diffs) / len(bonus_diffs),
        },
        "experiment_5_loto": {
            "recomputable": False,
            "reason": "AUROCs baked in decoder JSON; no per-patient labels/scores on disk",
            "mean_loto_cohort_auroc_stored": summary.get("mean_loto_cohort_auroc"),
            "cohort_ids": [c.get("cohort_id") for c in cohorts],
            "artifact_hits": hits[:20],
            "script_mentions": recompute_mentions,
        },
        "experiment_6_prime_ras": {
            "contrast": prime,
            "delta_from_stored_scores": from_scores,
            "independently_recomputable_from_vectors": False,
        },
        "verdict": {
            "one_liner": (
                "PARTIALLY grading an answer key: Door1 bonuses (MoA weights + keywords) dominate "
                "top-k; biology (base_dot) is secondary; all-zero patient still ranks via bonus floor; "
                "LOTO AUROCs are stored claims not recomputable from disk."
            ),
            "pa_mean_bonus_pct_top5": mean_bonus_pct_top5,
            "pa_jaccard_full_base": bundle_a["jaccard_full_base"],
            "pa_jaccard_full_bonus": bundle_a["jaccard_full_bonus"],
            "scramble_mean_overlap": sum(overlaps) / len(overlaps),
        },
        "all_pa_scored_rows_top20": [
            {
                "nct_id": r["nct_id"],
                "match_score": r["match_score"],
                "base_dot": r["base_dot"],
                "bonus": r["bonus"],
                "micro": r["micro"],
                "bonus_pct_of_score": r["bonus_pct_of_score"],
            }
            for r in top_ncts(pool_a, "match_score", 20)
        ],
        "all_pz_scored_rows_top20": [
            {
                "nct_id": r["nct_id"],
                "match_score": r["match_score"],
                "base_dot": r["base_dot"],
                "bonus": r["bonus"],
                "micro": r["micro"],
                "bonus_pct_of_score": r["bonus_pct_of_score"],
            }
            for r in top_ncts(pool_z, "match_score", 20)
        ],
    }

    out = Path("/tmp/ranker_anti_answer_key_receipt.json")
    out.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(f"\nWrote receipt: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
