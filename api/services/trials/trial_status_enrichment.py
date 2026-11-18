"""Trial status enrichment for 609 bilinear ranker (RUO).

Merges ClinicalTrials.gov-style status from provenance, SQLite CT registries,
MoA vector caches, and decode registry. Never treats pipeline v2_status labels
as recruitment status.

Receipts: docs/proofs/609_TRIAL_OPS_ANCHOR.md · ctgov_ingest_sprint_receipt.json
Coverage after ingest: 609/609 resolved (100%). Partition: historical_failure_decoder_benchmarks
must NEVER be recommended to live patients (see partition_trials_for_ranker).
"""
from __future__ import annotations

import json
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ACTIVE_STATUSES: Set[str] = {
    "RECRUITING",
    "NOT_YET_RECRUITING",
    "ENROLLING_BY_INVITATION",
}

# Audit / reporting bucket may include active-not-recruiting (ranker excludes it).
ACTIVE_FAMILY_STATUSES: Set[str] = ACTIVE_STATUSES | {"ACTIVE_NOT_RECRUITING"}

HISTORICAL_FAILURE_BENCHMARK_NCTS: Set[str] = {
    "NCT00672295",  # GOG-0170M Dasatinib
    "NCT02591095",  # Navitoclax MONAVI
    "NCT03579316",  # Adavosertib platinum-resistant
    "NCT03462342",  # CAPRI ceralasertib+olaparib
    "NCT05450692",  # LATIFY
    "NCT02595892",  # Berzosertib Phase I/II
    "NCT04154956",  # CARMEN-LC03
    "NCT04793958",  # KRYSTAL-10
    "NCT02788279",  # IMblaze370
    "NCT00364013",  # PRIME
    "NCT02870920",  # BOT-BAL
}

_TERMINAL_STATUSES = {
    "COMPLETED",
    "TERMINATED",
    "WITHDRAWN",
    "SUSPENDED",
}

_KNOWN_CTGov_STATUSES = {
    "RECRUITING",
    "NOT_YET_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "ACTIVE_NOT_RECRUITING",
    "COMPLETED",
    "TERMINATED",
    "WITHDRAWN",
    "SUSPENDED",
    "UNKNOWN",
    "NO_LONGER_AVAILABLE",
    "AVAILABLE",
    "TEMPORARILY_NOT_AVAILABLE",
}

# Pipeline / compile labels — not ClinicalTrials.gov overall_status.
_PIPELINE_V2_STATUS_PREFIXES = (
    "COMPILED_",
    "RESCUED_",
    "CURATED_",
    "W_MOA",
    "VIA_W_",
)
_PIPELINE_V2_STATUS_EXACT = frozenset(
    {
        "COMPILED_NONZERO_VIA_W_MOA",
        "RESCUED_ZERO_VECTOR_VIA_W_MOA",
        "CURATED_59_OVARIAN_8D_W_MOA",
    }
)

_BACKEND_ROOT = Path(__file__).resolve().parents[3]
_REPO_ROOT = _BACKEND_ROOT.parents[1]


def _is_pipeline_v2_status(raw: Any) -> bool:
    if raw is None:
        return False
    s = str(raw).strip().upper().replace(" ", "_")
    if s in _PIPELINE_V2_STATUS_EXACT:
        return True
    return any(s.startswith(p) for p in _PIPELINE_V2_STATUS_PREFIXES)


def _norm_status(raw: Any) -> str:
    if raw is None:
        return "UNKNOWN/MISSING"
    s = str(raw).strip().upper().replace(" ", "_")
    if not s:
        return "UNKNOWN/MISSING"
    if _is_pipeline_v2_status(s):
        return "UNKNOWN/MISSING"
    if s in _KNOWN_CTGov_STATUSES:
        return s
    if "ACTIVE" in s and "NOT_RECRUITING" in s:
        return "ACTIVE_NOT_RECRUITING"
    if s in ("TERMINATED", "WITHDRAWN", "SUSPENDED") or any(
        x in s for x in ("TERMINAT", "WITHDRAW", "SUSPEND")
    ):
        return s if s in _TERMINAL_STATUSES else "TERMINATED"
    return s if s in _KNOWN_CTGov_STATUSES else "UNKNOWN/MISSING"


def _clinical_keys() -> Tuple[str, ...]:
    return ("overall_status", "status", "recruitment_status", "ctgov_status")


def _status_from_prov_or_row(obj: Dict[str, Any]) -> Optional[str]:
    for key in _clinical_keys():
        if obj.get(key):
            st = _norm_status(obj[key])
            if st != "UNKNOWN/MISSING":
                return st
    return None


def _repo_db_candidates() -> List[Path]:
    env = os.environ.get("TRIAL_CLINICAL_DB") or os.environ.get("CLINICAL_TRIALS_DB")
    paths: List[Path] = []
    if env:
        paths.append(Path(env))
    paths.extend(
        [
            _BACKEND_ROOT / "data" / "clinical_trials.db",
            _REPO_ROOT / "external" / "crispro-backend-v3-sl-audit" / "data" / "clinical_trials.db",
            _REPO_ROOT / "external" / "crispro-backend-v3-slwire-audit" / "data" / "clinical_trials.db",
            Path.home() / "Desktop" / "development" / "crispro-assistant-main" / "external" / "crispro-backend-v3" / "data" / "clinical_trials.db",
        ]
    )
    seen: Set[str] = set()
    out: List[Path] = []
    for p in paths:
        key = str(p.resolve()) if p.exists() else str(p)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


@lru_cache(maxsize=1)
def _sqlite_status_by_nct() -> Dict[str, str]:
    merged: Dict[str, str] = {}
    for db_path in _repo_db_candidates():
        if not db_path.is_file():
            continue
        try:
            con = sqlite3.connect(db_path)
            cur = con.cursor()
            cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='clinical_trials'"
            )
            if not cur.fetchone():
                con.close()
                continue
            cur.execute(
                "SELECT nct_id, status FROM clinical_trials WHERE nct_id IS NOT NULL AND trim(status) != ''"
            )
            for nct, status in cur.fetchall():
                st = _norm_status(status)
                if st != "UNKNOWN/MISSING" and nct not in merged:
                    merged[str(nct)] = st
            con.close()
        except Exception:  # noqa: BLE001
            continue
    return merged


def _trials_from_moa_json(data: Any) -> List[Dict[str, Any]]:
    trials = data.get("trials", data) if isinstance(data, dict) else data
    if isinstance(trials, dict):
        return list(trials.values())
    if isinstance(trials, list):
        return trials
    return []


def _load_moa_file_status(path: Path) -> Dict[str, str]:
    if not path.is_file():
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, str] = {}
    for row in _trials_from_moa_json(data):
        nct = row.get("nct_id")
        if not nct:
            continue
        st = _status_from_prov_or_row(row.get("provenance") or {}) or _status_from_prov_or_row(row)
        if st:
            out[str(nct)] = st
    return out


@lru_cache(maxsize=1)
def _rebuilt_status_by_nct() -> Dict[str, str]:
    path = _BACKEND_ROOT / "api" / "resources" / "trial_moa_vectors.REBUILT.json"
    return _load_moa_file_status(path)


@lru_cache(maxsize=1)
def _restored_609_status_by_nct() -> Dict[str, str]:
    path = _REPO_ROOT / "publications" / "02-trial-matching" / "artifacts" / "trial_moa_vectors_609_v2_8d_restored.json"
    alt = _REPO_ROOT / "02-trial-matching-v2-complete" / "artifacts" / "trial_moa_vectors_609_v2_8d_restored.json"
    out = _load_moa_file_status(path)
    if alt.is_file():
        for k, v in _load_moa_file_status(alt).items():
            out.setdefault(k, v)
    return out


@lru_cache(maxsize=1)
def _decode_registry_status_by_nct() -> Dict[str, str]:
    path = os.environ.get("TRIAL_DECODE_REGISTRY_V2")
    if not path:
        candidate = Path(
            "/Users/fahadkiani/Desktop/development/Brenus-repo"
            "/engagements/brenus/trial_intelligence/trial_decode_registry_v2.json"
        )
        path = str(candidate) if candidate.is_file() else ""
    if not path or not Path(path).is_file():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        out: Dict[str, str] = {}
        for row in data.get("trials") or []:
            nct = row.get("nct_id")
            if nct:
                st = _norm_status(row.get("status"))
                if st != "UNKNOWN/MISSING":
                    out[str(nct)] = st
        return out
    except Exception:  # noqa: BLE001
        return {}


def _side_cache_path() -> Path:
    env = os.environ.get("TRIAL_STATUS_CACHE_JSON")
    if env:
        return Path(env)
    return _REPO_ROOT / "docs" / "proofs" / "trial_609_status_enrichment_cache.json"


@lru_cache(maxsize=1)
def _side_cache_status_by_nct() -> Dict[str, str]:
    path = _side_cache_path()
    if not path.is_file():
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except Exception:  # noqa: BLE001
        return {}
    rows = data.get("by_nct") or data.get("entries") or data
    out: Dict[str, str] = {}
    if isinstance(rows, dict):
        for nct, row in rows.items():
            if isinstance(row, dict):
                st = _norm_status(row.get("status"))
            else:
                st = _norm_status(row)
            if st != "UNKNOWN/MISSING":
                out[str(nct)] = st
    return out


def enriched_status_with_source(
    trial: Dict[str, Any], *, skip_side_cache: bool = False
) -> Tuple[str, str]:
    """Return (normalized_status, source_tag) without inventing values."""
    nct = str(trial.get("nct_id") or "")

    prov = trial.get("provenance") or {}
    st = _status_from_prov_or_row(prov) or _status_from_prov_or_row(trial)
    if st:
        return st, "trial_provenance"

    if not skip_side_cache:
        side = _side_cache_status_by_nct()
        if nct and nct in side:
            return side[nct], "side_cache_json"

    sqlite = _sqlite_status_by_nct()
    if nct and nct in sqlite:
        return sqlite[nct], "clinical_trials_sqlite"

    rebuilt = _rebuilt_status_by_nct()
    if nct and nct in rebuilt:
        return rebuilt[nct], "trial_moa_vectors_REBUILT"

    restored = _restored_609_status_by_nct()
    if nct and nct in restored:
        return restored[nct], "trial_moa_vectors_609_restored"

    decode = _decode_registry_status_by_nct()
    if nct and nct in decode:
        return decode[nct], "trial_decode_registry_v2"

    return "UNKNOWN/MISSING", "none"


def enriched_status(trial: Dict[str, Any]) -> str:
    return enriched_status_with_source(trial)[0]


def build_status_enrichment_artifact(trials: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Materialize per-NCT enrichment + aggregate coverage for audit receipts."""
    by_nct: Dict[str, Dict[str, str]] = {}
    source_counts: Dict[str, int] = {}
    status_counts: Dict[str, int] = {}
    for tr in trials:
        nct = str(tr.get("nct_id") or "")
        if not nct:
            continue
        st, src = enriched_status_with_source(tr, skip_side_cache=True)
        by_nct[nct] = {"status": st, "source": src}
        source_counts[src] = source_counts.get(src, 0) + 1
        status_counts[st] = status_counts.get(st, 0) + 1
    resolved = sum(1 for v in by_nct.values() if v["status"] != "UNKNOWN/MISSING")
    return {
        "total_trials": len(trials),
        "nct_rows": len(by_nct),
        "resolved_status_count": resolved,
        "unresolved_count": len(by_nct) - resolved,
        "coverage_pct": round(100.0 * resolved / len(by_nct), 2) if by_nct else 0.0,
        "source_breakdown": source_counts,
        "status_breakdown": status_counts,
        "db_paths_considered": [str(p) for p in _repo_db_candidates() if p.is_file()],
        "side_cache_path": str(_side_cache_path()),
        "by_nct": by_nct,
    }


def write_status_enrichment_cache(trials: List[Dict[str, Any]], path: Optional[Path] = None) -> Path:
    path = path or _side_cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    artifact = build_status_enrichment_artifact(trials)
    with path.open("w", encoding="utf-8") as f:
        json.dump(artifact, f, indent=2)
    _side_cache_status_by_nct.cache_clear()
    return path


def has_nonzero_signed_8d(trial: Dict[str, Any]) -> bool:
    signed = trial.get("learned_signed_8d") or {}
    if not signed:
        return False
    vals = [abs(float(signed.get(k, 0) or 0)) for k in signed]
    return max(vals) > 1e-9


def is_active_recruiting_trial(trial: Dict[str, Any]) -> bool:
    return enriched_status(trial) in ACTIVE_STATUSES and has_nonzero_signed_8d(trial)


def is_historical_failure_benchmark(trial: Dict[str, Any]) -> bool:
    nct = str(trial.get("nct_id") or "")
    if nct in HISTORICAL_FAILURE_BENCHMARK_NCTS:
        return True
    st = enriched_status(trial)
    if st in _TERMINAL_STATUSES and has_nonzero_signed_8d(trial):
        title = (trial.get("title") or "").lower()
        if "phase ii" in title or "phase 2" in title or "phase iii" in title or "phase 3" in title:
            return nct in HISTORICAL_FAILURE_BENCHMARK_NCTS
    return False


def partition_trials_for_ranker(
    scored_trials: list[Dict[str, Any]],
) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]]]:
    """Split scored trial rows into (active_recruiting, historical_benchmarks)."""
    active: list[Dict[str, Any]] = []
    historical: list[Dict[str, Any]] = []
    for row in scored_trials:
        tr = row.get("trial") if isinstance(row.get("trial"), dict) else row
        st, src = enriched_status_with_source(tr)
        payload = {
            **row,
            "enriched_status": st,
            "status_source": src,
            "recommendable": False,
        }
        if is_historical_failure_benchmark(tr) or row.get("partition") == "historical_failure_decoder_benchmark":
            payload["recommendable"] = False
            payload["partition"] = "historical_failure_decoder_benchmark"
            historical.append(payload)
        elif is_active_recruiting_trial(tr) or row.get("recommendable") is True:
            payload["recommendable"] = True
            payload["partition"] = "active_recruiting"
            active.append(payload)
    return active, historical