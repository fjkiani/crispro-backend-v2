#!/usr/bin/env python3
"""Hydrate eligibility criteria + site locations for every NCT in the compiled 609 catalog.

Source: ClinicalTrials.gov API v2 (`/api/v2/studies?filter.ids=...`).
Output: api/resources/ctgov_609_eligibility_locations_v1.json (sha256-locked canonical payload).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
COMPILED_PATH = ROOT / "api" / "resources" / "compiled_609_trials_bilinear_8d_v2.json"
OUT_PATH = ROOT / "api" / "resources" / "ctgov_609_eligibility_locations_v1.json"
API = "https://clinicaltrials.gov/api/v2/studies"
FIELDS = "NCTId,EligibilityCriteria,LocationCountry,LocationState,LocationCity,LocationStatus,LocationFacility"

_EXCL_SPLIT_RE = re.compile(r"\n\s*\**\s*exclusion\s+criteria\s*:?\**", re.IGNORECASE)
_INCL_HEAD_RE = re.compile(r"^\s*\**\s*inclusion\s+criteria\s*:?\**", re.IGNORECASE)


def split_inclusion_exclusion(text: str) -> Dict[str, str]:
    if not text:
        return {"inclusion_text": "", "exclusion_text": ""}
    parts = _EXCL_SPLIT_RE.split("\n" + text, maxsplit=1)
    incl = _INCL_HEAD_RE.sub("", parts[0].strip()).strip()
    excl = parts[1].strip() if len(parts) > 1 else ""
    return {"inclusion_text": incl, "exclusion_text": excl}


def _fetch(ids: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    token = None
    while True:
        q = {"filter.ids": ",".join(ids), "fields": FIELDS, "pageSize": str(len(ids))}
        if token:
            q["pageToken"] = token
        url = API + "?" + urllib.parse.urlencode(q)
        for attempt in range(4):
            try:
                with urllib.request.urlopen(url, timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
                break
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)
        out.extend(data.get("studies") or [])
        token = data.get("nextPageToken")
        if not token:
            return out


def _row(study: Dict[str, Any]) -> Dict[str, Any]:
    ps = study.get("protocolSection") or {}
    nct = ((ps.get("identificationModule") or {}).get("nctId")) or ""
    elig = str((ps.get("eligibilityModule") or {}).get("eligibilityCriteria") or "")
    locs_raw = (ps.get("contactsLocationsModule") or {}).get("locations") or []
    locations = [
        {
            "facility": str(l.get("facility") or ""),
            "city": str(l.get("city") or ""),
            "state": str(l.get("state") or ""),
            "country": str(l.get("country") or ""),
            "status": str(l.get("status") or ""),
        }
        for l in locs_raw
    ]
    countries = sorted({l["country"] for l in locations if l["country"]})
    us_states = sorted({l["state"] for l in locations if l["country"] == "United States" and l["state"]})
    return {
        "nct_id": nct,
        **split_inclusion_exclusion(elig),
        "eligibility_criteria_sha256": hashlib.sha256(elig.encode("utf-8")).hexdigest(),
        "locations": locations,
        "countries": countries,
        "us_states": us_states,
        "has_us_site": "United States" in countries,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", type=int, default=50)
    args = ap.parse_args()
    ids = sorted((json.loads(COMPILED_PATH.read_text(encoding="utf-8")).get("trials") or {}).keys())
    by_nct: Dict[str, Any] = {}
    for i in range(0, len(ids), args.batch):
        for s in _fetch(ids[i : i + args.batch]):
            row = _row(s)
            if row["nct_id"]:
                by_nct[row["nct_id"]] = row
        print(f"fetched {min(i + args.batch, len(ids))}/{len(ids)}", flush=True)
    missing = [n for n in ids if n not in by_nct]
    canonical = json.dumps(by_nct, sort_keys=True, separators=(",", ":"))
    payload = {
        "schema_version": "ctgov_609_eligibility_locations_v1",
        "source": API,
        "fields": FIELDS,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "n_requested": len(ids),
        "n_hydrated": len(by_nct),
        "missing_nct_ids": missing,
        "canonical_by_nct_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "by_nct": by_nct,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {OUT_PATH} hydrated={len(by_nct)} missing={len(missing)} sha={payload['canonical_by_nct_sha256']}")


if __name__ == "__main__":
    main()
