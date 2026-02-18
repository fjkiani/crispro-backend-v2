"""
Scenario preview precompute for Ayesha Therapy Fit.

Goal (MVP):
- Precompute real pipeline outputs for L1 + all L2 + all (L2×L3) combinations
- Cache results with stale-while-revalidate behavior
- Surface cache metadata + hashes for auditability

IMPORTANT:
- Previews must be derived from real pipeline runs (no handcrafted scores).
- Synthetic Lethality is NOT precomputed here (on-demand only).
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any, Dict, Optional, Tuple, List
import asyncio
import hashlib
import json
import logging
import os
import time

from api.services.resistance_prophet.constants import PATHWAY_NAMES, PATHWAY_ESCAPE_THRESHOLD, DRUG_PATHWAY_TARGETS

from .builder import build_profile_for_level, build_mutations_for_api
from .expected_mechanism import compute_expected_mechanism
from .scenarios import L2_SCENARIOS, L3_SCENARIOS, SCENARIO_VERSION_HASH
from .service import run_therapy_fit_analysis, _preview_from_efficacy_result

logger = logging.getLogger(__name__)


MECHANISM_AXES: List[str] = list(PATHWAY_NAMES)  # Canonical ordering contract


def _utc_now_iso() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def compute_pipeline_version_hash() -> str:
    """
    Content hash for pipeline semantics that affect preview meaning (not scenario definitions).
    Keep this small and explicit; bumping inputs should change the hash deterministically.
    """
    payload = {
        "mechanism_axes": MECHANISM_AXES,
        "pathway_escape_threshold": PATHWAY_ESCAPE_THRESHOLD,
        "clinical_band_thresholds": [0.80, 0.60, 0.40],
        "drug_pathway_targets_keys": sorted(list(DRUG_PATHWAY_TARGETS.keys())),
        "model_id": "evo2_1b",
        "include_low_confidence": True,
    }
    s = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.md5(s).hexdigest()


PIPELINE_VERSION_HASH = compute_pipeline_version_hash()


def _axis_value(pathway_scores: Dict[str, Any], axis: str) -> float:
    if not isinstance(pathway_scores, dict):
        return 0.0
    # Accept a few common key variants (lower/upper)
    candidates = [
        axis,
        axis.lower(),
        axis.upper(),
        axis.replace("Efflux", "efflux").replace("IO", "io"),
    ]
    for k in candidates:
        if k in pathway_scores:
            try:
                v = float(pathway_scores.get(k) or 0.0)
                # Clamp to [0,1] for UI stability (pathway scores are designed in that range)
                return max(0.0, min(1.0, v))
            except Exception:
                return 0.0
    return 0.0


def _vector_from_pathway_scores(pathway_scores: Dict[str, Any]) -> List[float]:
    return [_axis_value(pathway_scores, axis) for axis in MECHANISM_AXES]


def _infer_drug_key(drug_hint: Optional[str]) -> Optional[str]:
    """
    Best-effort normalization to a key in DRUG_PATHWAY_TARGETS.
    This is deliberately conservative (no guessing beyond simple normalization).
    """
    if not drug_hint or not isinstance(drug_hint, str):
        return None
    k = drug_hint.strip().lower().replace(" ", "_").replace("-", "_")
    if not k:
        return None
    if k in DRUG_PATHWAY_TARGETS:
        return k
    # Common quick matches by substring (still deterministic)
    for key in DRUG_PATHWAY_TARGETS.keys():
        if key in k or k in key:
            return key
    return None


def compute_mechanism_panel(
    baseline_pathway_scores: Dict[str, Any],
    current_pathway_scores: Dict[str, Any],
    drug_hint: Optional[str] = None,
    *,
    baseline_source: str = "L1",
    completeness_level: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Compute a first-class 7D mechanism panel from real pathway scores.

    The mechanism panel is explain-only; it must not re-rank therapies.
    """
    baseline_vec = _vector_from_pathway_scores(baseline_pathway_scores)
    current_vec = _vector_from_pathway_scores(current_pathway_scores)
    delta = [round(c - b, 4) for b, c in zip(baseline_vec, current_vec)]

    top_axes = sorted(
        [{"axis": axis, "value": float(v)} for axis, v in zip(MECHANISM_AXES, current_vec)],
        key=lambda x: x["value"],
        reverse=True,
    )[:2]

    targeted_axes: List[str] = []
    drug_key = _infer_drug_key(drug_hint)
    if drug_key and drug_key in DRUG_PATHWAY_TARGETS:
        targeted_axes = [ax for ax in DRUG_PATHWAY_TARGETS[drug_key] if ax in MECHANISM_AXES]

    escape_warnings: List[Dict[str, Any]] = []
    mechanism_alignment = {axis: float(d) for axis, d in zip(MECHANISM_AXES, delta)}

    # Targeted escape: targeted axis dropped by >= threshold (baseline - current)
    for axis in targeted_axes:
        idx = MECHANISM_AXES.index(axis)
        drop = baseline_vec[idx] - current_vec[idx]
        if drop >= PATHWAY_ESCAPE_THRESHOLD:
            escape_warnings.append({
                "axis": axis,
                "severity": "high",
                "note": f"ESCAPE (targeted): {axis} dropped by {drop:.2f} (≥{PATHWAY_ESCAPE_THRESHOLD:.2f})",
            })

    # Drug-agnostic drift warnings (always available)
    for axis, d in zip(MECHANISM_AXES, delta):
        if d >= PATHWAY_ESCAPE_THRESHOLD:
            escape_warnings.append({
                "axis": axis,
                "severity": "watch",
                "note": f"Drift up: {axis} increased by {d:.2f} (≥{PATHWAY_ESCAPE_THRESHOLD:.2f})",
            })
        elif d <= -PATHWAY_ESCAPE_THRESHOLD:
            escape_warnings.append({
                "axis": axis,
                "severity": "watch",
                "note": f"Drift down: {axis} decreased by {abs(d):.2f} (≥{PATHWAY_ESCAPE_THRESHOLD:.2f})",
            })

    return {
        "mechanism_axes": MECHANISM_AXES,
        "baseline_mechanism_vector": baseline_vec,
        "current_mechanism_vector": current_vec,
        "mechanism_delta": delta,
        "mechanism_top_axes": top_axes,
        "targeted_axes": targeted_axes,
        "mechanism_alignment": mechanism_alignment,
        "escape_warnings": escape_warnings,
        "provenance": {
            "source": "efficacy.provenance.confidence_breakdown.pathway_disruption",
            "baseline_source": baseline_source,
            "drug_hint": drug_hint,
            "drug_key": drug_key,
            "threshold": PATHWAY_ESCAPE_THRESHOLD,
            "scenario_version_hash": SCENARIO_VERSION_HASH,
            "pipeline_version_hash": PIPELINE_VERSION_HASH,
            "completeness_level": completeness_level,
        },
    }


@dataclass
class ScenarioPreviewEntry:
    status: str  # ok|degraded|failed
    generated_at: Optional[str]
    ttl_seconds: int
    scenario_version_hash: str
    pipeline_version_hash: str
    preview: Optional[Dict[str, Any]] = None
    mechanism_panel: Optional[Dict[str, Any]] = None
    expected_mechanism: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


_CACHE: Dict[str, Any] = {
    "generated_at": None,
    "ttl_seconds": 0,
    "scenario_version_hash": None,
    "pipeline_version_hash": None,
    "status": "empty",
    "errors": [],
    "l1": None,  # baseline entry
    "l2": {},    # scenario_id -> entry
    "l2xl3": {}, # l2_id -> { l3_id -> entry }
}

_RUNNING_TASK: Optional[asyncio.Task] = None
_CACHE_LOCK = asyncio.Lock()


# ---------------------------------------------------------------------------
# Persistence: disk cache so previews survive reloads / multi-worker setups
# ---------------------------------------------------------------------------
_CACHE_DISABLE = str(os.getenv("AYESHA_THERAPY_FIT_PREVIEW_CACHE_DISABLE", "0")).strip().lower() in ("1", "true", "yes", "on")
_CACHE_PERSIST = str(os.getenv("AYESHA_THERAPY_FIT_PREVIEW_CACHE_PERSIST", "1")).strip().lower() in ("1", "true", "yes", "on")
_CACHE_DIR = os.path.expanduser(str(os.getenv("AYESHA_THERAPY_FIT_PREVIEW_CACHE_DIR", "~/.cache/oncology_ayesha_fit")).strip())
_CACHE_FILE = os.path.join(_CACHE_DIR, "therapy_fit_previews_v1.json")


def _ensure_cache_dir() -> None:
    if _CACHE_DISABLE or (not _CACHE_PERSIST):
        return
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
    except Exception:
        return


def _load_disk_cache() -> Optional[Dict[str, Any]]:
    if _CACHE_DISABLE or (not _CACHE_PERSIST):
        return None
    try:
        if not os.path.exists(_CACHE_FILE):
            return None
        raw = open(_CACHE_FILE, "r", encoding="utf-8").read()
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _save_disk_cache(cache_obj: Dict[str, Any]) -> None:
    if _CACHE_DISABLE or (not _CACHE_PERSIST):
        return
    try:
        _ensure_cache_dir()
        tmp = _CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(cache_obj, ensure_ascii=False, default=str))
        os.replace(tmp, _CACHE_FILE)
    except Exception:
        return


def _hydrate_cache_from_disk_if_valid() -> None:
    """
    Best-effort: load a previously computed cache snapshot from disk so the UI
    can show previews immediately (instead of sitting in 'computing' forever).
    """
    try:
        disk = _load_disk_cache()
        if not disk:
            return
        # Only hydrate if hashes match current scenario + pipeline semantics.
        if disk.get("scenario_version_hash") != SCENARIO_VERSION_HASH:
            return
        if disk.get("pipeline_version_hash") != PIPELINE_VERSION_HASH:
            return
        for k in (
            "generated_at",
            "_generated_at_ts",
            "ttl_seconds",
            "scenario_version_hash",
            "pipeline_version_hash",
            "errors",
            "status",
            "l1",
            "l2",
            "l2xl3",
        ):
            if k in disk:
                _CACHE[k] = disk.get(k)
    except Exception:
        return


def _compute_progress(cache_obj: Dict[str, Any]) -> Dict[str, Any]:
    try:
        l2_total = len(list(L2_SCENARIOS.keys()))
        l3_total = len(list(L3_SCENARIOS.keys()))

        l2 = cache_obj.get("l2") or {}
        l2_ok = 0
        l2_failed = 0
        if isinstance(l2, dict):
            for _sid, entry in l2.items():
                if not isinstance(entry, dict):
                    continue
                st = entry.get("status")
                if st in ("ok", "degraded"):
                    l2_ok += 1
                elif st == "failed":
                    l2_failed += 1

        l2xl3 = cache_obj.get("l2xl3") or {}
        matrix_total = l2_total * l3_total
        matrix_ok = 0
        matrix_failed = 0
        if isinstance(l2xl3, dict):
            for _l2id, by_l3 in l2xl3.items():
                if not isinstance(by_l3, dict):
                    continue
                for _l3id, entry in by_l3.items():
                    if not isinstance(entry, dict):
                        continue
                    st = entry.get("status")
                    if st in ("ok", "degraded"):
                        matrix_ok += 1
                    elif st == "failed":
                        matrix_failed += 1

        return {
            "l2": {"done": int(l2_ok + l2_failed), "ok": int(l2_ok), "failed": int(l2_failed), "total": int(l2_total)},
            "l2xl3": {"done": int(matrix_ok + matrix_failed), "ok": int(matrix_ok), "failed": int(matrix_failed), "total": int(matrix_total)},
        }
    except Exception:
        return {}


_hydrate_cache_from_disk_if_valid()


def get_cache_snapshot() -> Dict[str, Any]:
    """Return a JSON-safe snapshot of the current cache."""
    # Entries are already dict-friendly (dataclass -> dict where present)
    snap = json.loads(json.dumps(_CACHE, default=str))
    try:
        snap["progress"] = _compute_progress(snap)
        snap["persisted"] = bool(_CACHE_PERSIST and (not _CACHE_DISABLE))
    except Exception:
        pass
    return snap


def _cache_valid(now_ts: float, ttl_seconds: int) -> bool:
    gen = _CACHE.get("generated_at")
    if gen is None:
        return False
    try:
        # generated_at is iso string; store a numeric sibling for internal use is overkill
        # so we keep a best-effort: accept freshness if ttl_seconds is set and cache was recently updated
        # via a stored _generated_at_ts field.
        gen_ts = float(_CACHE.get("_generated_at_ts") or 0.0)
        return (now_ts - gen_ts) < float(ttl_seconds)
    except Exception:
        return False


async def _compute_all_previews() -> None:
    """
    Compute L1 baseline + all L2 + all (L2×L3).
    Stores results into the module-global cache.
    """
    ttl = int(os.getenv("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_TTL_SECONDS", "3600") or "3600")
    conc = int(os.getenv("AYESHA_THERAPY_FIT_PRECOMPUTE_CONCURRENCY", "4") or "4")
    sem = asyncio.Semaphore(max(1, conc))
    per_entry_timeout = float(os.getenv("AYESHA_THERAPY_FIT_PREVIEW_ENTRY_TIMEOUT_SECONDS", "45") or "45")
    scope = str(os.getenv("AYESHA_THERAPY_FIT_PRECOMPUTE_SCOPE", "all") or "all").strip().lower()  # all|l2

    async def _compute_entry(level: str, scenario_id: Optional[str], l3_scenario_id: Optional[str]) -> Tuple[str, ScenarioPreviewEntry]:
        async with sem:
            try:
                profile = build_profile_for_level(level, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
                res = await asyncio.wait_for(
                    run_therapy_fit_analysis(profile, level.upper(), is_preview=(level.lower() != "l1")),
                    timeout=per_entry_timeout,
                )
                preview = _preview_from_efficacy_result(res)
                pathway_scores = res.get("pathway_scores") or {}
                return "ok", ScenarioPreviewEntry(
                    status="ok",
                    generated_at=_utc_now_iso(),
                    ttl_seconds=ttl,
                    scenario_version_hash=SCENARIO_VERSION_HASH,
                    pipeline_version_hash=PIPELINE_VERSION_HASH,
                    preview=preview,
                    mechanism_panel=None,  # filled later (needs baseline)
                    error=None,
                )
            except Exception as e:
                return "failed", ScenarioPreviewEntry(
                    status="failed",
                    generated_at=_utc_now_iso(),
                    ttl_seconds=ttl,
                    scenario_version_hash=SCENARIO_VERSION_HASH,
                    pipeline_version_hash=PIPELINE_VERSION_HASH,
                    preview=None,
                    mechanism_panel=None,
                    error=str(e),
                )

    started_iso = _utc_now_iso()
    started_ts = time.time()
    errors: List[Dict[str, Any]] = []

    # L1 baseline first (needed for mechanism delta)
    base_status, base_entry = await _compute_entry("l1", None, None)
    base_pathway_scores: Dict[str, Any] = {}
    try:
        # Re-run extract from full result by recomputing (we do not store full bundle here)
        base_profile = build_profile_for_level("l1")
        base_res = await asyncio.wait_for(run_therapy_fit_analysis(base_profile, "L1", is_preview=False), timeout=per_entry_timeout)
        base_pathway_scores = base_res.get("pathway_scores") or {}
        drug_hint = (base_res.get("drugs") or [{}])[0].get("name") if base_res.get("drugs") else None
        base_entry.mechanism_panel = compute_mechanism_panel(
            baseline_pathway_scores=base_pathway_scores,
            current_pathway_scores=base_pathway_scores,
            drug_hint=drug_hint,
            baseline_source="L1",
            completeness_level=(base_res.get("completeness") or {}).get("level"),
        )
        # Expected mechanism (context-derived) for L1
        base_entry.expected_mechanism = compute_expected_mechanism(
            tumor_context=base_profile.get("tumor_context") or {},
            somatic_mutations=base_profile.get("somatic_mutations") or [],
            scenario_version_hash=SCENARIO_VERSION_HASH,
        )
    except Exception as e:
        errors.append({"level": "L1", "error": str(e)})

    # L2 scenarios
    l2_entries: Dict[str, Any] = {}
    l2_tasks = {sid: asyncio.create_task(_compute_entry("l2", sid, None)) for sid in list(L2_SCENARIOS.keys())}
    for sid, task in l2_tasks.items():
        st, entry = await task
        if st != "ok":
            errors.append({"level": "L2", "scenario_id": sid, "error": entry.error})
            entry.status = "failed"
        # mechanism panel computed from real pathway scores requires another analysis result
        try:
            profile = build_profile_for_level("l2", scenario_id=sid)
            res = await asyncio.wait_for(run_therapy_fit_analysis(profile, "L2", is_preview=True), timeout=per_entry_timeout)
            pathway_scores = res.get("pathway_scores") or {}
            drug_hint = (res.get("drugs") or [{}])[0].get("name") if res.get("drugs") else None
            entry.mechanism_panel = compute_mechanism_panel(
                baseline_pathway_scores=base_pathway_scores,
                current_pathway_scores=pathway_scores,
                drug_hint=drug_hint,
                baseline_source="L1",
                completeness_level=(res.get("completeness") or {}).get("level"),
            )
            # Expected mechanism (context-derived) for L2
            entry.expected_mechanism = compute_expected_mechanism(
                tumor_context=profile.get("tumor_context") or {},
                somatic_mutations=profile.get("somatic_mutations") or [],
                scenario_version_hash=SCENARIO_VERSION_HASH,
            )
        except Exception as e:
            errors.append({"level": "L2", "scenario_id": sid, "error": str(e)})
        l2_entries[sid] = asdict(entry)

    # L2×L3 matrix (optional; can be expensive)
    l2xl3: Dict[str, Dict[str, Any]] = {sid: {} for sid in list(L2_SCENARIOS.keys())}
    if scope == "all":
        matrix_tasks: Dict[Tuple[str, str], asyncio.Task] = {}
        for l2_id in list(L2_SCENARIOS.keys()):
            for l3_id in list(L3_SCENARIOS.keys()):
                matrix_tasks[(l2_id, l3_id)] = asyncio.create_task(_compute_entry("l3", l2_id, l3_id))
        for (l2_id, l3_id), task in matrix_tasks.items():
            st, entry = await task
            if st != "ok":
                errors.append({"level": "L3", "scenario_id": l2_id, "l3_scenario_id": l3_id, "error": entry.error})
                entry.status = "failed"
            try:
                profile = build_profile_for_level("l3", scenario_id=l2_id, l3_scenario_id=l3_id)
                res = await asyncio.wait_for(run_therapy_fit_analysis(profile, "L3", is_preview=True), timeout=per_entry_timeout)
                pathway_scores = res.get("pathway_scores") or {}
                drug_hint = (res.get("drugs") or [{}])[0].get("name") if res.get("drugs") else None
                entry.mechanism_panel = compute_mechanism_panel(
                    baseline_pathway_scores=base_pathway_scores,
                    current_pathway_scores=pathway_scores,
                    drug_hint=drug_hint,
                    baseline_source="L1",
                    completeness_level=(res.get("completeness") or {}).get("level"),
                )
                # Expected mechanism (context-derived) for L2×L3
                entry.expected_mechanism = compute_expected_mechanism(
                    tumor_context=profile.get("tumor_context") or {},
                    somatic_mutations=profile.get("somatic_mutations") or [],
                    scenario_version_hash=SCENARIO_VERSION_HASH,
                )
            except Exception as e:
                errors.append({"level": "L3", "scenario_id": l2_id, "l3_scenario_id": l3_id, "error": str(e)})
            l2xl3[l2_id][l3_id] = asdict(entry)

    # Write cache atomically
    async with _CACHE_LOCK:
        _CACHE["generated_at"] = started_iso
        _CACHE["_generated_at_ts"] = started_ts
        _CACHE["ttl_seconds"] = ttl
        _CACHE["scenario_version_hash"] = SCENARIO_VERSION_HASH
        _CACHE["pipeline_version_hash"] = PIPELINE_VERSION_HASH
        _CACHE["errors"] = errors
        _CACHE["status"] = "ok" if not errors else "degraded"
        _CACHE["l1"] = asdict(base_entry)
        _CACHE["l2"] = l2_entries
        _CACHE["l2xl3"] = l2xl3
        _CACHE["scope"] = scope

    # Persist snapshot so UI can show previews immediately on refresh/restart.
    try:
        _save_disk_cache(get_cache_snapshot())
    except Exception:
        pass


async def compute_all_previews_async(force: bool = False) -> Dict[str, Any]:
    """
    Public entrypoint: triggers background compute if needed.
    Returns current cache snapshot immediately.
    """
    mode = str(os.getenv("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_MODE", "lazy")).strip().lower()
    if mode == "none":
        return get_cache_snapshot()

    ttl = int(os.getenv("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_TTL_SECONDS", "3600") or "3600")
    now_ts = time.time()

    hashes_match = (
        _CACHE.get("scenario_version_hash") == SCENARIO_VERSION_HASH
        and _CACHE.get("pipeline_version_hash") == PIPELINE_VERSION_HASH
    )
    fresh = hashes_match and _cache_valid(now_ts, ttl)

    should_compute = force or (not fresh) or (mode == "refresh")

    global _RUNNING_TASK
    if should_compute:
        if _RUNNING_TASK is None or _RUNNING_TASK.done():
            _RUNNING_TASK = asyncio.create_task(_compute_all_previews())
        # If we have stale cache, label it (do not block)
        if _CACHE.get("generated_at") is not None:
            _CACHE["status"] = "stale"
        else:
            _CACHE["status"] = "computing"

    return get_cache_snapshot()

