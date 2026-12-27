"""MANS preparedness receipt loader — manifest-verified, fail-closed."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from fastapi import HTTPException

MANS_DIR = Path(__file__).resolve().parents[1] / "resources" / "receipts" / "mans"
MANIFEST_PATH = MANS_DIR / "MANIFEST.sha256"


class ReceiptIntegrityError(HTTPException):
    def __init__(self, detail: str) -> None:
        super().__init__(status_code=503, detail={"error": "RECEIPT_INTEGRITY_ERROR", "message": detail})


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def verify_manifest() -> Tuple[str, Dict[str, str]]:
    if not MANIFEST_PATH.is_file():
        raise ReceiptIntegrityError(f"Missing manifest at {MANIFEST_PATH}")
    entries: Dict[str, str] = {}
    for line in MANIFEST_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        digest, rel = line.split("  ", 1)
        rel = rel.strip().lstrip("./")
        entries[rel] = digest.strip()
    for name, expected in entries.items():
        path = MANS_DIR / name
        if not path.is_file():
            raise ReceiptIntegrityError(f"Missing receipt file: {name}")
        got = _sha256_file(path)
        if got != expected:
            raise ReceiptIntegrityError(f"Hash mismatch for {name}: expected {expected}, got {got}")
    manifest_sha = _sha256_file(MANIFEST_PATH)
    return manifest_sha, entries


def _json_safe(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _load_json(name: str) -> Any:
    return _json_safe(json.loads((MANS_DIR / name).read_text(encoding="utf-8")))


def _load_csv_rows(name: str) -> List[Dict[str, str]]:
    with (MANS_DIR / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _parse_paywalled_pmids(dossier: dict) -> List[str]:
    raw = dossier.get("paywalled_pmids_needing_manual_pdf_check") or ""
    items: List[str] = []
    for m in re.finditer(r"PMID\s+(\d+)", raw):
        items.append(f"PMID {m.group(1)}")
    if "GeneReviews NBK624097" in raw or "NBK624097" in raw:
        items.append("GeneReviews NBK624097")
    return items


def _beataml_priming_view(receipt: dict) -> dict:
    guardrails = list(receipt.get("scope_guardrails") or [])
    hsct_bias = next((g for g in guardrails if "HSCT" in g.upper() or "immortal" in g.lower()), None)
    return {
        **receipt,
        "scope_guardrails": {
            "items": guardrails,
            "clinical_hma_ven_os_validated": bool(receipt.get("clinical_hma_ven_os_validated")),
            "hsct_bias_warning": hsct_bias,
            "absent_drugs": list(receipt.get("absent_drugs") or []),
        },
    }


def build_preparedness_payload() -> Dict[str, Any]:
    manifest_sha, _ = verify_manifest()
    normalized = _load_json("nyc_adult_heme_trials_normalized.json")
    dossier = _load_json("mans_mbd4_world_dossier.json")
    beataml = _load_json("beataml_myeloid_priming_receipt.json")
    beataml_v2 = _load_json("beataml_v2_subgroup_and_hsct_receipt.json")
    # Live TCGA receipt stays the c271a3ea entrez-8930 / MBD4 file
    # (SHA f60bf316...). beataml_v2 still carries a historical 0d395f48
    # MAGEB4 quarantine note; do not act on it and do not replace this file.
    tcga = _load_json("tcga_pancan2018_mbd4_receipt.json")
    cooper = _load_csv_rows("cooper2026_mbd4_aml_drivers_for_evo2.csv")

    paywalled = _parse_paywalled_pmids(dossier)
    trials = normalized.get("trials") or []
    counts = normalized.get("counts") or {}
    for facet in (
        "fork_bucket",
        "disease_line",
        "prior_malignancy_tier",
        "t_mn_status",
    ):
        facet_counts = counts.get(facet) or {}
        if sum(facet_counts.values()) != len(trials):
            raise ReceiptIntegrityError(
                f"counts.{facet} sums to {sum(facet_counts.values())}, expected {len(trials)}"
            )

    return {
        "snapshot_utc": normalized.get("snapshot_utc"),
        "manifest_sha256": manifest_sha,
        "beataml_priming": _beataml_priming_view(beataml),
        "beataml_v2": beataml_v2,
        "tcga_mbd4": tcga,
        "world_mbd4_aml_dossier": {
            **dossier,
            "donor_testing_safeguard": dossier.get(
                "verbatim_guidance_heterozygous_hsct_donors_and_dnmt3a_persistence"
            ),
            "paywalled_pmids": paywalled,
        },
        "cooper2026_variants": cooper,
        "nyc_adult_trials": {
            "trials": trials,
            "counts": counts,
            "adult_trial_count": len(trials),
        },
    }