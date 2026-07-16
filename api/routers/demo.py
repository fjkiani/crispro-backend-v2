"""
CrisPRO 8D Trial Simulator — YC Demo Endpoints

Three endpoints:
  GET  /api/demo/scenarios   → 3 pre-defined demo scenarios with metadata
  POST /api/demo/simulate    → rank 815 trials by cosine similarity to patient vector
  GET  /api/demo/health      → health check

Uses SQLite tag-based vectors (same system as retroactive_prediction_run.py).
All math validated against published trial outcomes.

Research Use Only — Not for Clinical Decision Making.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from functools import lru_cache
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, validator

router = APIRouter(prefix="/api/demo", tags=["demo"])

# ── 8D canonical axis order ──────────────────────────────────────────────────
AXES = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]

AXIS_LABELS = {
    "ddr":    "DNA Damage Repair",
    "mapk":   "MAPK / RAS",
    "pi3k":   "PI3K / AKT",
    "vegf":   "VEGF / Angiogenesis",
    "her2":   "HER2",
    "io":     "Immune Oncology",
    "efflux": "Drug Efflux",
    "rss":    "Replication Stress",
}

# ── MoA tag → axis contribution (from retroactive_prediction_run.py) ─────────
TAG_VECTORS: Dict[str, Dict[str, float]] = {
    "atr_inhibitor":        {"ddr": 0.85, "io": 0.05},
    "wee1_inhibitor":       {"ddr": 0.80, "mapk": 0.05},
    "parp_inhibitor":       {"ddr": 0.75},
    "ddr":                  {"ddr": 0.60},
    "checkpoint_inhibitor": {"io": 0.70},
    "immunotherapy":        {"io": 0.60},
    "chemotherapy":         {"ddr": 0.20, "mapk": 0.10},
    "platinum_based":       {"ddr": 0.30},
    "vegf_inhibitor":       {"vegf": 0.80},
    "anti_angiogenic":      {"vegf": 0.70},
    "her2_inhibitor":       {"her2": 0.80},
    "pi3k_inhibitor":       {"pi3k": 0.80},
    "akt_inhibitor":        {"pi3k": 0.70},
    "mtor_inhibitor":       {"pi3k": 0.65},
    "pi3k_akt_mtor":        {"pi3k": 0.75},
    "efflux_inhibitor":     {"efflux": 0.80},
    "rss_sensitive":        {"rss": 0.20},
}

# ── Pre-defined demo scenarios ───────────────────────────────────────────────
SCENARIOS = [
    {
        "id": "S1",
        "cancer_type": "ovarian",
        "cancer_label": "Ovarian Cancer (HGSOC)",
        "title": "Berzosertib — The Evasion Knob",
        "subtitle": "ATR Inhibitor + Gemcitabine · NCT02595892",
        "narrative": (
            "Berzosertib (ATRi) + gemcitabine showed HR=0.57 in platinum-resistant HGSOC — "
            "but only in RS-Low patients. RS-High patients (CCNE1-amp, RB1-loss) already have "
            "maximal replication stress; gemcitabine alone is lethal and ATRi adds nothing. "
            "Dial the RSS axis to watch the trial rank collapse as cancer 'evades' the mechanism."
        ),
        "published_result": "HR=0.57 (RS-Low) vs HR=1.11 (RS-High) · Lancet Oncol 2020",
        "published_doi": "10.1016/s1470-2045(20)30180-7",
        "target_nct_id": "NCT02595892",
        "target_trial_name": "Berzosertib + Gemcitabine (HGSOC)",
        "evasion_axis": "rss",
        "evasion_label": "Replication Stress Score",
        "evasion_description": "High RSS = cancer already stressed; ATRi loses its edge",
        "responder_vector": {"ddr": 0.75, "mapk": 0.10, "pi3k": 0.10, "vegf": 0.05, "her2": 0.05, "io": 0.20, "efflux": 0.10, "rss": 0.20},
        "non_responder_vector": {"ddr": 0.75, "mapk": 0.10, "pi3k": 0.10, "vegf": 0.05, "her2": 0.05, "io": 0.20, "efflux": 0.10, "rss": 0.80},
        "responder_label": "RS-Low (CCNE1-normal, RB1-intact)",
        "non_responder_label": "RS-High (CCNE1-amp or RB1-loss)",
    },
    {
        "id": "S2",
        "cancer_type": "ovarian",
        "cancer_label": "Ovarian Cancer (HGSOC)",
        "title": "Adavosertib — The PI3K Bypass",
        "subtitle": "WEE1 Inhibitor · NCT03579316",
        "narrative": (
            "Adavosertib (WEE1i) showed 36% ORR in CCNE1-amplified HGSOC — but 0% in PTEN-loss patients. "
            "PTEN loss activates AKT/mTOR, bypassing the WEE1-dependent checkpoint entirely. "
            "The drug targets the right pathway in the wrong tumor. "
            "Dial the PI3K axis to see the ranking collapse when the bypass is active."
        ),
        "published_result": "CCNE1-amp ORR 36% vs PTEN-loss ORR 0% · JCO 2023",
        "published_doi": "10.1200/JCO.22.01918",
        "target_nct_id": "NCT03579316",
        "target_trial_name": "Adavosertib ± Olaparib (HGSOC)",
        "evasion_axis": "pi3k",
        "evasion_label": "PI3K / AKT Pathway",
        "evasion_description": "High PI3K = AKT bypass active; WEE1 inhibition becomes irrelevant",
        "responder_vector": {"ddr": 0.70, "mapk": 0.10, "pi3k": 0.10, "vegf": 0.05, "her2": 0.05, "io": 0.15, "efflux": 0.10, "rss": 0.0},
        "non_responder_vector": {"ddr": 0.70, "mapk": 0.10, "pi3k": 0.80, "vegf": 0.05, "her2": 0.05, "io": 0.15, "efflux": 0.10, "rss": 0.0},
        "responder_label": "PTEN-intact (WEE1 checkpoint active)",
        "non_responder_label": "PTEN-loss (AKT bypass, WEE1 irrelevant)",
    },
    {
        "id": "S3",
        "cancer_type": "colorectal",
        "cancer_label": "Colorectal Cancer (MSS mCRC)",
        "title": "IO in CRC — Why MSS Fails",
        "subtitle": "Checkpoint Inhibitor · NCT06513624",
        "narrative": (
            "MSS colorectal cancer is immunologically cold — checkpoint inhibitors fail in >95% of patients. "
            "MSI-H CRC is hot and responds. Same drug, same trial, opposite outcomes. "
            "This is the problem STC-1010 is designed to solve: converting cold MSS tumors into IO-permissive ones. "
            "Dial the IO axis to see the trial rank jump from #692 to #132."
        ),
        "published_result": "MSI-H ORR ~40% vs MSS ORR <5% · multiple Phase 2/3 trials",
        "published_doi": "10.1056/NEJMoa1709069",
        "target_nct_id": "NCT06513624",
        "target_trial_name": "ETC-159 + Pembrolizumab (MSS/pMMR CRC)",
        "evasion_axis": "io",
        "evasion_label": "Immune Oncology Score",
        "evasion_description": "Low IO = MSS cold tumor; High IO = MSI-H hot tumor",
        "responder_vector": {"ddr": 0.30, "mapk": 0.20, "pi3k": 0.10, "vegf": 0.40, "her2": 0.05, "io": 0.85, "efflux": 0.05, "rss": 0.0},
        "non_responder_vector": {"ddr": 0.30, "mapk": 0.20, "pi3k": 0.10, "vegf": 0.40, "her2": 0.05, "io": 0.10, "efflux": 0.05, "rss": 0.0},
        "responder_label": "MSI-H CRC (IO-hot, ~40% ORR)",
        "non_responder_label": "MSS CRC (IO-cold, <5% ORR)",
    },
]

# ── Trial DB (loaded once at startup) ────────────────────────────────────────
_TRIAL_CACHE: Optional[List[Dict]] = None

def _get_db_path() -> str:
    here = os.path.dirname(__file__)
    return os.path.join(here, "..", "..", "data", "clinical_trials.db")

def _load_trials() -> List[Dict]:
    global _TRIAL_CACHE
    if _TRIAL_CACHE is not None:
        return _TRIAL_CACHE
    db_path = _get_db_path()
    if not os.path.exists(db_path):
        raise RuntimeError(f"Trial DB not found: {db_path}")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, title, moa_tags FROM trials "
        "WHERE moa_tags IS NOT NULL AND moa_tags != '[]'"
    ).fetchall()
    con.close()
    trials = []
    for r in rows:
        try:
            tags = json.loads(r["moa_tags"] or "[]")
        except Exception:
            tags = []
        trials.append({"id": r["id"], "title": r["title"] or "", "moa_tags": tags})
    _TRIAL_CACHE = trials
    return trials

# ── Math ─────────────────────────────────────────────────────────────────────
def _tags_to_vector(tags: List[str]) -> List[float]:
    vec = {ax: 0.0 for ax in AXES}
    for tag in tags:
        contrib = TAG_VECTORS.get(tag.lower(), {})
        for ax, v in contrib.items():
            vec[ax] = max(vec[ax], v)
    return [vec[ax] for ax in AXES]

def _l2_normalize(v: List[float]) -> List[float]:
    mag = math.sqrt(sum(x * x for x in v))
    return [x / mag for x in v] if mag > 0 else [0.0] * len(v)

def _cosine_sim(a: List[float], b: List[float]) -> float:
    na, nb = _l2_normalize(a), _l2_normalize(b)
    return max(0.0, min(1.0, sum(x * y for x, y in zip(na, nb))))

def _score_trials(patient_vec: List[float], trials: List[Dict]) -> List[Dict]:
    results = []
    for t in trials:
        trial_vec = _tags_to_vector(t["moa_tags"])
        if sum(trial_vec) == 0:
            continue
        score = _cosine_sim(patient_vec, trial_vec)
        results.append({"nct_id": t["id"], "title": t["title"], "score": round(score, 4)})
    return sorted(results, key=lambda x: -x["score"])

# ── Pydantic models ───────────────────────────────────────────────────────────
class SimulateRequest(BaseModel):
    patient_vector: Dict[str, float] = Field(
        ...,
        description="8D mechanism vector {ddr, mapk, pi3k, vegf, her2, io, efflux, rss} — values 0.0–1.0",
    )
    target_nct_id: Optional[str] = Field(None, description="NCT ID to track in results")
    top_k: int = Field(10, ge=1, le=50, description="Number of top trials to return")

    @validator("patient_vector")
    def validate_vector(cls, v):
        for ax in AXES:
            val = v.get(ax, 0.0)
            if not (0.0 <= float(val) <= 1.0):
                raise ValueError(f"Axis '{ax}' must be between 0.0 and 1.0, got {val}")
        return {ax: float(v.get(ax, 0.0)) for ax in AXES}

class RankedTrial(BaseModel):
    rank: int
    nct_id: str
    title: str
    score: float
    is_target: bool

class SimulateResponse(BaseModel):
    total_scored: int
    top_trials: List[RankedTrial]
    target_trial: Optional[RankedTrial] = None
    delta_to_top: Optional[float] = None
    ruo_disclaimer: str = "Research Use Only — Not for Clinical Decision Making"

# ── Endpoints ─────────────────────────────────────────────────────────────────
@router.get("/scenarios")
async def get_scenarios():
    """Return the 3 pre-defined YC demo scenarios with metadata."""
    return {
        "scenarios": SCENARIOS,
        "axis_labels": AXIS_LABELS,
        "axes": AXES,
        "ruo_disclaimer": "Research Use Only — Not for Clinical Decision Making",
    }

@router.post("/simulate", response_model=SimulateResponse)
async def simulate(request: SimulateRequest):
    """
    Rank 815 clinical trials by cosine similarity to the patient's 8D mechanism vector.

    Uses tag-based MoA vectors from the clinical trials database.
    Same math as the validated retroactive_prediction_run.py script.

    Research Use Only — Not for Clinical Decision Making.
    """
    try:
        trials = _load_trials()
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))

    p_vec = [request.patient_vector.get(ax, 0.0) for ax in AXES]

    if sum(p_vec) == 0:
        raise HTTPException(status_code=400, detail="Patient vector is all zeros — at least one axis must be non-zero")

    ranked = _score_trials(p_vec, trials)

    top_trials: List[RankedTrial] = []
    target_trial: Optional[RankedTrial] = None

    for i, res in enumerate(ranked, 1):
        is_target = bool(request.target_nct_id and res["nct_id"] == request.target_nct_id)
        obj = RankedTrial(
            rank=i,
            nct_id=res["nct_id"],
            title=res["title"][:120],
            score=res["score"],
            is_target=is_target,
        )
        if i <= request.top_k:
            top_trials.append(obj)
        if is_target:
            target_trial = obj

    # If target is outside top_k, still include it
    if target_trial and not any(t.is_target for t in top_trials):
        top_trials.append(target_trial)

    delta = None
    if target_trial and ranked:
        delta = round(ranked[0]["score"] - target_trial.score, 4)

    return SimulateResponse(
        total_scored=len(ranked),
        top_trials=top_trials,
        target_trial=target_trial,
        delta_to_top=delta,
    )

@router.get("/health")
async def health():
    """Health check — verifies trial DB is accessible."""
    try:
        trials = _load_trials()
        return {
            "status": "ok",
            "trials_loaded": len(trials),
            "axes": AXES,
            "ruo_disclaimer": "Research Use Only — Not for Clinical Decision Making",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Trial DB unavailable: {e}")
