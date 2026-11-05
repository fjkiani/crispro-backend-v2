"""Load and resolve disease registry candidates by normalized drug name."""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional


def normalize_drug_key(name: Optional[str]) -> str:
    if not name:
        return ""
    s = str(name).lower().strip()
    s = s.replace("-", "_").replace(" ", "_")
    s = re.sub(r"[^a-z0-9_]", "", s)
    return s


@lru_cache(maxsize=4)
def load_ovarian_registry() -> List[Dict[str, Any]]:
    path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "therapy_fit",
        "candidates",
        "ovarian.json",
    )
    path = os.path.normpath(path)
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, list) else []


def registry_index(candidates: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    rows = candidates if candidates is not None else load_ovarian_registry()
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key in (row.get("drug_name"), row.get("name")):
            nk = normalize_drug_key(key)
            if nk and nk not in out:
                out[nk] = row
    return out


def resolve_registry_candidate(
    drug_name: Optional[str],
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    idx = index if index is not None else registry_index()
    return idx.get(normalize_drug_key(drug_name))


def has_structured_manifest(candidate: Optional[Dict[str, Any]]) -> bool:
    """True when registry row carries typed NCT and/or PMID receipts."""
    if not candidate:
        return False
    manifest = candidate.get("evidence_manifest") or {}
    if not isinstance(manifest, dict):
        return False
    trials = manifest.get("trial_registry_ids") or []
    pmids = manifest.get("pubmed_ids") or []
    return bool(trials) or bool(pmids)
