"""
CrisPRO — Reusable Trial Replay Engine
=======================================
Runs retroactive validation for ANY trial config.
No hardcoded trials. No sandbagging. Pure engine output.

Usage:
    # As a module:
    from trial_replay_engine import replay_trial, load_db
    db_trials = load_db()
    result = replay_trial(config, db_trials)

    # As CLI:
    python3 scripts/trial_replay_engine.py --config configs/impassion131.json
    python3 scripts/trial_replay_engine.py --config configs/latify.json
    python3 scripts/trial_replay_engine.py --all-configs configs/

Research Use Only.
"""

import sqlite3
import json
import math
import os
import sys
import argparse
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, asdict
from datetime import datetime

# ── Constants ────────────────────────────────────────────────────────────────
AXES = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]

DB_DEFAULT = os.path.join(
    os.path.dirname(__file__), "..", "data", "clinical_trials.db"
)

# ── MoA tag → axis contribution map ─────────────────────────────────────────
# This is the ONLY place tags are defined. Every trial uses this same mapping.
# To add a new drug class, add ONE entry here. That's it.
TAG_VECTORS = {
    "atr_inhibitor":        {"ddr": 0.85, "io": 0.05},
    "wee1_inhibitor":       {"ddr": 0.80, "mapk": 0.05},
    "parp_inhibitor":       {"ddr": 0.75},
    "ddr":                  {"ddr": 0.60},
    "checkpoint_inhibitor": {"io": 0.70},
    "immunotherapy":        {"io": 0.60},
    "chemotherapy":         {"ddr": 0.20, "mapk": 0.10},
    "platinum_based":       {"ddr": 0.30},
    "taxane":               {"ddr": 0.15, "efflux": 0.20},
    "vegf_inhibitor":       {"vegf": 0.80},
    "anti_angiogenic":      {"vegf": 0.60},
    "her2_inhibitor":       {"her2": 0.80},
    "pi3k_inhibitor":       {"pi3k": 0.80},
    "pi3k_akt_mtor":        {"pi3k": 0.75},
    "akt_inhibitor":        {"pi3k": 0.70},
    "mtor_inhibitor":       {"pi3k": 0.65},
    "efflux_inhibitor":     {"efflux": 0.80},
    "mek_inhibitor":        {"mapk": 0.75},
    "braf_inhibitor":       {"mapk": 0.85},
    "kras_inhibitor":       {"mapk": 0.85},
    "adc":                  {"ddr": 0.15},
    "dm4_maytansinoid":     {"ddr": 0.20},
    "rss_sensitive":        {"rss": 0.20},
    "radiation":            {"ddr": 0.30},
    "cell_therapy":         {"io": 0.50},
    "folate_antagonist":    {"ddr": 0.25},
    "topo1_payload":        {"ddr": 0.30},
    "stk11_sensitive":      {"ddr": 0.40, "io": 0.30, "mapk": 0.20},
}


# ── Vector math — no hardcoding, no cheating ─────────────────────────────────

def tags_to_vector(tags: List[str]) -> List[float]:
    """Build 8D vector from MoA tag list. Uses max-merge across tags."""
    vec = {ax: 0.0 for ax in AXES}
    for tag in (tags or []):
        contrib = TAG_VECTORS.get(tag.lower(), {})
        for ax, v in contrib.items():
            vec[ax] = max(vec[ax], v)
    return [vec[ax] for ax in AXES]


def l2_norm(v: List[float]) -> List[float]:
    mag = math.sqrt(sum(x * x for x in v))
    return [x / mag for x in v] if mag > 0 else [0.0] * len(v)


def cosine_sim(a: List[float], b: List[float]) -> float:
    na, nb = l2_norm(a), l2_norm(b)
    return max(0.0, min(1.0, sum(x * y for x, y in zip(na, nb))))


# ── DB loading ───────────────────────────────────────────────────────────────

def load_db(db_path: str = DB_DEFAULT) -> List[Dict[str, Any]]:
    """Load all tagged trials from the DB. Returns list of dicts."""
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, title, moa_tags FROM trials "
        "WHERE moa_tags IS NOT NULL AND moa_tags != '[]'"
    ).fetchall()
    con.close()
    return [dict(r) for r in rows]


def check_trial_in_db(nct_id: str, db_trials: List[Dict]) -> Optional[Dict]:
    """Check if a specific trial exists in the loaded DB."""
    for t in db_trials:
        if t["id"] == nct_id:
            return t
    return None


# ── Scoring engine ───────────────────────────────────────────────────────────

def score_patient_vector(
    patient_vec: List[float],
    db_trials: List[Dict],
) -> List[Dict[str, Any]]:
    """
    Score a patient vector against ALL tagged trials.
    Returns sorted list (highest score first).

    This is the SAME engine as retroactive_prediction_run.py.
    No special cases. No override. Pure cosine.
    """
    results = []
    for t in db_trials:
        tags = json.loads(t["moa_tags"] or "[]")
        trial_vec = tags_to_vector(tags)
        if sum(trial_vec) == 0:
            continue
        score = cosine_sim(patient_vec, trial_vec)
        results.append({
            "id": t["id"],
            "title": t["title"][:70] if t.get("title") else "?",
            "tags": tags,
            "trial_vector": trial_vec,
            "score": round(score, 4),
        })
    return sorted(results, key=lambda x: x["score"], reverse=True)


def rank_of(nct_id: str, ranked: List[Dict]) -> Optional[int]:
    """Find the rank (1-indexed) of a specific trial in scored results."""
    for i, t in enumerate(ranked, 1):
        if t["id"] == nct_id:
            return i
    return None


# ── Trial config schema ─────────────────────────────────────────────────────

@dataclass
class TrialConfig:
    """
    Declarative trial configuration. This is the ONLY input needed.
    No engine changes required to add a new trial.
    """
    nct_id: str
    name: str
    drug: str
    cancer: str
    expected_outcome: str  # "success" or "failure"
    published_ref: str     # PMID or citation
    why_failed_or_succeeded: str

    # The hypothesis: what biology separates RESP from NR
    responder: Dict[str, Any]      # {"label": str, "vector": {axis: float}}
    non_responder: Dict[str, Any]  # {"label": str, "vector": {axis: float}}
    discriminating_axes: str        # Human-readable axis description


@dataclass
class ReplayResult:
    """Engine output. Completely determined by the config + DB state."""
    nct_id: str
    name: str
    expected_outcome: str
    db_total_tagged: int
    db_trial_found: bool
    db_trial_tags: Optional[List[str]]

    resp_score: float
    resp_rank: Optional[int]
    resp_vector: List[float]

    nr_score: float
    nr_rank: Optional[int]
    nr_vector: List[float]

    delta: float
    top_resp: List[Dict]  # top 5 for responder
    top_nr: List[Dict]    # top 5 for non-responder

    verdict: str  # "PASS", "REVIEW", "FAIL"
    verdict_reason: str
    timestamp: str


# ── The replay function ─────────────────────────────────────────────────────

def replay_trial(
    config: TrialConfig,
    db_trials: List[Dict],
) -> ReplayResult:
    """
    Run a single retroactive trial replay.

    No hardcoding. No special cases. The engine doesn't know if the trial
    succeeded or failed — it just scores vectors and reports what it sees.
    """
    nct = config.nct_id

    # ── 1. DB preflight ──────────────────────────────────────────────────
    db_entry = check_trial_in_db(nct, db_trials)
    db_tags = json.loads(db_entry["moa_tags"]) if db_entry else None

    # ── 2. Build patient vectors from config ─────────────────────────────
    resp_vec = [config.responder["vector"].get(ax, 0.0) for ax in AXES]
    nr_vec = [config.non_responder["vector"].get(ax, 0.0) for ax in AXES]

    # ── 3. Score both vectors against entire DB ──────────────────────────
    ranked_resp = score_patient_vector(resp_vec, db_trials)
    ranked_nr = score_patient_vector(nr_vec, db_trials)

    # ── 4. Find target trial in results ──────────────────────────────────
    resp_rank = rank_of(nct, ranked_resp)
    nr_rank = rank_of(nct, ranked_nr)

    resp_score = next(
        (t["score"] for t in ranked_resp if t["id"] == nct), 0.0
    )
    nr_score = next(
        (t["score"] for t in ranked_nr if t["id"] == nct), 0.0
    )

    delta = round(resp_score - nr_score, 4)

    # ── 5. Verdict — pure rules, no manipulation ────────────────────────
    # For SUCCESS trials: RESP should outscore NR (positive delta)
    # For FAILURE trials: delta should be small or negative (no stratification)
    if config.expected_outcome == "success":
        if delta >= 0.10 and resp_rank and resp_rank <= 5:
            verdict = "PASS"
            reason = f"Δ={delta:+.4f}, RESP rank #{resp_rank} — engine correctly stratifies"
        elif delta >= 0.05:
            verdict = "REVIEW"
            reason = f"Δ={delta:+.4f} — marginal stratification"
        else:
            verdict = "FAIL"
            reason = f"Δ={delta:+.4f} — engine does NOT stratify this trial"
    elif config.expected_outcome == "failure":
        if abs(delta) <= 0.05:
            verdict = "PASS"
            reason = f"Δ={delta:+.4f} — engine sees no stratification basis (correctly predicts failure)"
        elif delta < 0:
            verdict = "PASS"
            reason = f"Δ={delta:+.4f} — engine shows REVERSE stratification (NR scores higher = wrong patient)"
        elif delta <= 0.10:
            verdict = "REVIEW"
            reason = f"Δ={delta:+.4f} — weak stratification, consistent with marginal/failed trial"
        else:
            verdict = "FAIL"
            reason = f"Δ={delta:+.4f} — engine predicts stratification but trial failed. Investigate."
    else:
        verdict = "UNKNOWN"
        reason = f"Unknown expected_outcome: {config.expected_outcome}"

    return ReplayResult(
        nct_id=nct,
        name=config.name,
        expected_outcome=config.expected_outcome,
        db_total_tagged=len(db_trials),
        db_trial_found=db_entry is not None,
        db_trial_tags=db_tags,
        resp_score=resp_score,
        resp_rank=resp_rank,
        resp_vector=resp_vec,
        nr_score=nr_score,
        nr_rank=nr_rank,
        nr_vector=nr_vec,
        delta=delta,
        top_resp=[
            {"rank": i + 1, "id": t["id"], "score": t["score"], "title": t["title"][:50]}
            for i, t in enumerate(ranked_resp[:5])
        ],
        top_nr=[
            {"rank": i + 1, "id": t["id"], "score": t["score"], "title": t["title"][:50]}
            for i, t in enumerate(ranked_nr[:5])
        ],
        verdict=verdict,
        verdict_reason=reason,
        timestamp=datetime.utcnow().isoformat() + "Z",
    )


# ── Output helpers ───────────────────────────────────────────────────────────

def print_result(result: ReplayResult, config: TrialConfig):
    """Pretty-print a replay result to stdout."""
    print(f"\n{'═' * 72}")
    print(f"  TRIAL: {result.name} ({result.nct_id})")
    print(f"  Drug: {config.drug}")
    print(f"  Cancer: {config.cancer}")
    print(f"  Expected: {result.expected_outcome.upper()}")
    print(f"  Published: {config.published_ref}")
    print(f"{'═' * 72}")

    print(f"\n  DB: {result.db_total_tagged} tagged trials | "
          f"Target trial {'FOUND' if result.db_trial_found else 'MISSING'}")
    if result.db_trial_tags:
        print(f"  Tags: {result.db_trial_tags}")

    print(f"\n  {'─' * 68}")
    print(f"  RESPONDER: {config.responder['label']}")
    print(f"  Vector: {dict(zip(AXES, result.resp_vector))}")
    print(f"  Top 5:")
    for t in result.top_resp:
        marker = " ◄ TARGET" if t["id"] == result.nct_id else ""
        print(f"    #{t['rank']:>2}  {t['score']:.4f}  {t['id']}  {t['title']}{marker}")

    print(f"\n  {'─' * 68}")
    print(f"  NON-RESPONDER: {config.non_responder['label']}")
    print(f"  Vector: {dict(zip(AXES, result.nr_vector))}")
    print(f"  Top 5:")
    for t in result.top_nr:
        marker = " ◄ TARGET" if t["id"] == result.nct_id else ""
        print(f"    #{t['rank']:>2}  {t['score']:.4f}  {t['id']}  {t['title']}{marker}")

    print(f"\n  {'─' * 68}")
    print(f"  RESP score:  {result.resp_score:.4f}  (rank #{result.resp_rank or '?'})")
    print(f"  NR score:    {result.nr_score:.4f}  (rank #{result.nr_rank or '?'})")
    print(f"  Delta:       {result.delta:+.4f}")
    print(f"\n  VERDICT: {result.verdict} — {result.verdict_reason}")
    print(f"{'═' * 72}\n")


def save_evidence(
    result: ReplayResult,
    config: TrialConfig,
    output_dir: str,
):
    """Save all evidence artifacts to a trial folder."""
    os.makedirs(output_dir, exist_ok=True)

    # engine_receipt.json
    with open(os.path.join(output_dir, "engine_receipt.json"), "w") as f:
        json.dump(asdict(result), f, indent=2)

    # vectors.json
    vectors = {
        "responder": {
            "label": config.responder["label"],
            "vector": dict(zip(AXES, result.resp_vector)),
        },
        "non_responder": {
            "label": config.non_responder["label"],
            "vector": dict(zip(AXES, result.nr_vector)),
        },
        "discriminating_axes": config.discriminating_axes,
    }
    with open(os.path.join(output_dir, "vectors.json"), "w") as f:
        json.dump(vectors, f, indent=2)

    # db_preflight.json
    preflight = {
        "nct_id": result.nct_id,
        "db_trial_found": result.db_trial_found,
        "db_trial_tags": result.db_trial_tags,
        "db_total_tagged": result.db_total_tagged,
        "timestamp": result.timestamp,
    }
    with open(os.path.join(output_dir, "db_preflight.json"), "w") as f:
        json.dump(preflight, f, indent=2)

    # citations.json
    citations = {"published_ref": config.published_ref}
    with open(os.path.join(output_dir, "citations.json"), "w") as f:
        json.dump(citations, f, indent=2)

    # trial_config.json (the input — full provenance)
    with open(os.path.join(output_dir, "trial_config.json"), "w") as f:
        json.dump(asdict(config), f, indent=2)

    print(f"  Evidence saved to: {output_dir}")


def load_config_from_json(path: str) -> TrialConfig:
    """Load a trial config from a JSON file."""
    with open(path) as f:
        data = json.load(f)
    return TrialConfig(**data)


# ── CLI ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="CrisPRO Retroactive Trial Replay Engine"
    )
    parser.add_argument(
        "--config", type=str, required=True,
        help="Path to trial config JSON file, or directory of configs"
    )
    parser.add_argument(
        "--db", type=str, default=DB_DEFAULT,
        help="Path to clinical_trials.db"
    )
    parser.add_argument(
        "--output-dir", type=str, default=None,
        help="Output directory for evidence artifacts"
    )
    args = parser.parse_args()

    # Load DB once
    db_trials = load_db(args.db)
    print(f"✅ Loaded {len(db_trials)} tagged trials from DB\n")

    # Handle single file or directory of configs
    if os.path.isdir(args.config):
        config_files = sorted([
            os.path.join(args.config, f)
            for f in os.listdir(args.config)
            if f.endswith(".json")
        ])
    else:
        config_files = [args.config]

    for config_path in config_files:
        config = load_config_from_json(config_path)
        result = replay_trial(config, db_trials)
        print_result(result, config)

        if args.output_dir:
            trial_dir = os.path.join(args.output_dir, f"{config.nct_id}")
            save_evidence(result, config, trial_dir)


if __name__ == "__main__":
    main()
