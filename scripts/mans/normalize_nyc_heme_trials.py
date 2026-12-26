#!/usr/bin/env python3
"""Deterministic NYC adult heme trial normalization + logged CT.gov v2 refresh."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
MANS_DIR = REPO_ROOT / "api" / "resources" / "receipts" / "mans"
SOURCE_JSON = MANS_DIR / "nyc_adult_heme_trials_clean.json"
REFRESH_LOG = MANS_DIR / "ctgov_refresh_log.json"
NORMALIZED_JSON = MANS_DIR / "nyc_adult_heme_trials_normalized.json"
MANIFEST_PATH = MANS_DIR / "MANIFEST.sha256"

API = "https://clinicaltrials.gov/api/v2/studies"

DRUG_TYPES = frozenset({"DRUG", "BIOLOGICAL"})
EXCLUDE_INTERVENTION_NAMES = frozenset(
    {
        "placebo",
        "biospecimen collection",
        "bone marrow aspiration",
        "bone marrow biopsy",
        "echocardiogram",
        "echocardiography test",
        "best practice",
        "biopsy procedure",
        "chest radiography",
        "computed tomography",
        "magnetic resonance imaging",
    }
)

INSTITUTION_RULES: List[tuple[str, re.Pattern[str]]] = [
    ("COLUMBIA", re.compile(r"columbia", re.I)),
    (
        "MSKCC",
        re.compile(
            r"memorial sloan[\s-]*kettering|sloan[\s-]*kettering|\bmsk\b|mskcc",
            re.I,
        ),
    ),
    ("WEILL_CORNELL", re.compile(r"weill cornell|new york.?presbyterian.*cornell|cornell medical", re.I)),
    (
        "MOUNT_SINAI",
        re.compile(r"mount sinai|icahn school of medicine|ichan school of medicine", re.I),
    ),
    (
        "NYU_LANGONE",
        re.compile(
            r"nyu langone|new york university(?:\s+langone)?|langone health|"
            r"perlmutter cancer center|perlmutter|\bnyu\b",
            re.I,
        ),
    ),
]

NYC_METRO_STATES = frozenset({"NEW YORK", "NY", "NEW JERSEY", "NJ", "CONNECTICUT", "CT"})
MOLECULAR_TOKENS = (
    "NPM1",
    "KMT2A",
    "NUP98",
    "IDH1",
    "IDH2",
    "FLT3",
    "TP53",
    "MENIN",
    "CBF",
)
MOLECULAR_RE = re.compile(
    r"\b(" + "|".join(re.escape(t) for t in MOLECULAR_TOKENS) + r")\b", re.I
)

PEDIATRIC_DROP_NCTS = frozenset(
    {
        "NCT04726241",
        "NCT07012044",
        "NCT05849662",
        "NCT06177067",
        "NCT07566377",
        "NCT04644016",
        "NCT06247787",
    }
)

TMN_MAP = {"Y": "ALLOWS", "N": "EXCLUDES", "UNSPECIFIED": "UNSPECIFIED"}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _us_state(state: str) -> str:
    return (state or "").strip().upper()


def _is_nyc_metro_location(loc: dict) -> bool:
    country = (loc.get("country") or "").strip().lower()
    if country not in ("united states", "united states of america", "usa", "u.s.", "u.s.a."):
        return False
    st = _us_state(loc.get("state") or "")
    return st in NYC_METRO_STATES or not st


def _institution_tags_from_site(facility: str, city: str) -> Set[str]:
    blob = f"{facility} {city}"
    tags: Set[str] = set()
    for tag, pat in INSTITUTION_RULES:
        if pat.search(blob):
            tags.add(tag)
    return tags


def _clean_drugs_from_study(study: dict) -> List[str]:
    ps = study.get("protocolSection") or study
    arms = ps.get("armsInterventionsModule") or {}
    out: List[str] = []
    seen: Set[str] = set()
    for iv in arms.get("interventions") or []:
        if not isinstance(iv, dict):
            continue
        iv_type = str(iv.get("type") or "").strip().upper()
        if iv_type not in DRUG_TYPES:
            continue
        name = str(iv.get("name") or "").strip()
        if not name:
            continue
        if name.lower() in EXCLUDE_INTERVENTION_NAMES:
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            out.append(name)
    return sorted(out, key=str.lower)


def _molecular_targets_from_evidence(
    source_trial: dict, live_study: dict, clean_drugs: List[str]
) -> List[str]:
    """Evidence-limited targets: Phylo molecular_target, titles, clean_drugs only (no eligibility text)."""
    found: Set[str] = set()
    ps = live_study.get("protocolSection") or live_study
    text_parts = [
        str(source_trial.get("molecular_target") or ""),
        str(source_trial.get("brief_title") or ""),
        str((ps.get("identificationModule") or {}).get("briefTitle") or ""),
        str((ps.get("identificationModule") or {}).get("officialTitle") or ""),
        " ".join(clean_drugs),
    ]
    blob = " ".join(text_parts)
    mt = str(source_trial.get("molecular_target") or "").strip().upper()
    if mt and mt != "UNSPECIFIED":
        for part in re.split(r"[,;/]+", mt):
            tok = part.strip().upper()
            if tok == "MENIN":
                found.add("MENIN")
            elif tok in MOLECULAR_TOKENS:
                found.add(tok)
    for m in MOLECULAR_RE.finditer(blob):
        tok = m.group(1).upper()
        if tok == "MENIN" or tok in MOLECULAR_TOKENS:
            found.add("MENIN" if tok == "MENIN" else tok)
    return sorted(found)


def _fetch_filter_ids(nct_ids: List[str]) -> tuple[dict, Dict[str, dict]]:
    snapshot_utc = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    params = {
        "filter.ids": ",".join(nct_ids),
        "pageSize": len(nct_ids),
        "fields": "protocolSection",
        "format": "json",
    }
    log: Dict[str, Any] = {
        "snapshot_utc": snapshot_utc,
        "request_url": API,
        "nct_ids_requested": nct_ids,
        "nct_count_requested": len(nct_ids),
        "http_status": None,
        "nct_count_returned": 0,
        "missing_nct_ids": [],
    }
    with httpx.Client(timeout=120.0) as client:
        resp = client.get(API, params=params)
        log["http_status"] = resp.status_code
        resp.raise_for_status()
        data = resp.json()
    studies = list(data.get("studies") or [])
    by_nct: Dict[str, dict] = {}
    for s in studies:
        nct = (
            (s.get("protocolSection") or {}).get("identificationModule") or {}
        ).get("nctId")
        if nct:
            by_nct[str(nct).upper()] = s
    missing = [n for n in nct_ids if n not in by_nct]
    log["nct_count_returned"] = len(by_nct)
    log["missing_nct_ids"] = missing
    return log, by_nct


def _normalize_trial(source: dict, live_by_nct: Dict[str, dict], snapshot_utc: str) -> dict:
    nct = str(source["nct_id"]).upper()
    live = live_by_nct[nct]
    ps = live.get("protocolSection") or live
    clm = ps.get("contactsLocationsModule") or {}

    institution_tags: Set[str] = set()
    nyc_recruiting = False
    for loc in clm.get("locations") or []:
        if not isinstance(loc, dict):
            continue
        if str(loc.get("status") or "").upper() != "RECRUITING":
            continue
        if not _is_nyc_metro_location(loc):
            continue
        nyc_recruiting = True
        institution_tags |= _institution_tags_from_site(
            str(loc.get("facility") or ""), str(loc.get("city") or "")
        )

    flag = source.get("prior_solid_tumor_exclusion_flag") or "MANUAL_REVIEW"
    tmn_raw = str(source.get("allows_t_mn_or_secondary") or "UNSPECIFIED").upper()
    if tmn_raw not in TMN_MAP:
        tmn_raw = "UNSPECIFIED"

    clean_drugs = _clean_drugs_from_study(live)
    return {
        "nct_id": nct,
        "fork_bucket": source.get("bucket"),
        "disease_line": source.get("disease_line"),
        "prior_malignancy_tier": flag,
        "t_mn_status": TMN_MAP[tmn_raw],
        "clean_drugs": clean_drugs,
        "institution_tags": sorted(institution_tags),
        "nyc_site_verified_recruiting": nyc_recruiting,
        "molecular_targets": _molecular_targets_from_evidence(source, live, clean_drugs),
        "snapshot_utc": snapshot_utc,
        "source": {k: source[k] for k in source.keys()},
    }


def _compute_counts(trials: List[dict]) -> dict:
    return {
        "fork_bucket": dict(Counter(t.get("fork_bucket") for t in trials)),
        "disease_line": dict(Counter(t.get("disease_line") for t in trials)),
        "prior_malignancy_tier": dict(Counter(t.get("prior_malignancy_tier") for t in trials)),
        "t_mn_status": dict(Counter(t.get("t_mn_status") for t in trials)),
        "institution_tags": dict(
            Counter(tag for t in trials for tag in (t.get("institution_tags") or []))
        ),
    }


def _write_manifest() -> None:
    lines: List[str] = []
    for path in sorted(MANS_DIR.iterdir(), key=lambda p: p.name):
        if not path.is_file() or path.name == "MANIFEST.sha256":
            continue
        h = _sha256_file(path)
        lines.append(f"{h}  ./{path.name}")
    MANIFEST_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    if not SOURCE_JSON.is_file():
        print(f"Missing {SOURCE_JSON}", file=sys.stderr)
        return 1

    root = json.loads(SOURCE_JSON.read_text(encoding="utf-8"))
    sources = list(root.get("trials") or [])
    nct_ids = sorted({str(t["nct_id"]).upper() for t in sources})
    if len(nct_ids) != 49:
        print(f"Expected 49 adult NCT IDs, got {len(nct_ids)}", file=sys.stderr)
        return 1
    if PEDIATRIC_DROP_NCTS & set(nct_ids):
        print("Pediatric NCT leaked into adult list", file=sys.stderr)
        return 1

    log, live_by_nct = _fetch_filter_ids(nct_ids)
    REFRESH_LOG.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")

    snapshot_utc = log["snapshot_utc"]
    normalized = [_normalize_trial(t, live_by_nct, snapshot_utc) for t in sources]
    out = {
        "snapshot_utc": snapshot_utc,
        "adult_trial_count": len(normalized),
        "trials": normalized,
        "counts": _compute_counts(normalized),
        "ctgov_refresh_log": "ctgov_refresh_log.json",
    }
    NORMALIZED_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    _write_manifest()
    by_nct = {t["nct_id"]: t for t in normalized}
    nct7012 = by_nct["NCT07007312"]
    nct772 = by_nct["NCT07722767"]
    if "FLT3" in nct7012["molecular_targets"]:
        print("ASSERT_FAIL: FLT3 leaked into NCT07007312 molecular_targets", file=sys.stderr)
        return 1
    if "TP53" not in nct772["molecular_targets"]:
        print("ASSERT_FAIL: NCT07722767 missing TP53 in molecular_targets", file=sys.stderr)
        return 1
    if "NYU_LANGONE" not in nct772["institution_tags"]:
        print("ASSERT_FAIL: NCT07722767 missing NYU_LANGONE institution_tags", file=sys.stderr)
        return 1
    print(json.dumps(out["counts"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())