#!/usr/bin/env python3
"""Verify completion claims against on-disk artifacts (delivery handoff gate)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def get_by_path(obj: Any, dotted: str) -> Tuple[bool, Any]:
    if not dotted or dotted == ".":
        return True, obj
    cur = obj
    for part in dotted.replace("[", ".").replace("]", "").split("."):
        if not part:
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                return False, None
        else:
            return False, None
    return True, cur


def verify_claim(entry: Dict[str, Any]) -> Dict[str, Any]:
    cid = entry.get("id") or "?"
    claim_text = entry.get("claim") or ""
    artifact = Path(str(entry.get("artifact") or "")).expanduser()
    key = str(entry.get("key_or_metric") or "")
    bounds = entry.get("bounds")
    row: Dict[str, Any] = {
        "id": cid,
        "claim": claim_text,
        "artifact": str(artifact),
        "key_or_metric": key,
        "status": "UNVERIFIABLE",
        "detail": "",
    }
    if not artifact.is_file():
        row["detail"] = "artifact missing"
        return row
    row["artifact_sha256"] = sha256_file(artifact)
    try:
        if artifact.suffix.lower() == ".json":
            data = json.loads(artifact.read_text(encoding="utf-8"))
        else:
            row["detail"] = "non-JSON artifact without manual check"
            return row
    except (json.JSONDecodeError, OSError) as exc:
        row["detail"] = f"read error: {exc}"
        return row
    ok, val = get_by_path(data, key) if key else (True, data)
    if not ok:
        row["detail"] = f"key not found: {key}"
        return row
    if val is None:
        row["detail"] = "null value"
        return row
    expected = entry.get("expected_type")
    if expected == "float":
        try:
            fval = float(val)
        except (TypeError, ValueError):
            row["detail"] = f"not numeric: {val!r}"
            return row
        if math.isnan(fval) or math.isinf(fval):
            row["detail"] = "NaN/Inf"
            return row
        if bounds and len(bounds) == 2:
            lo, hi = float(bounds[0]), float(bounds[1])
            if not (lo <= fval <= hi):
                row["detail"] = f"out of bounds [{lo},{hi}]: {fval}"
                return row
        row["observed"] = fval
    else:
        row["observed"] = val
    row["status"] = "PASS"
    row["detail"] = "ok"
    return row


def main() -> int:
    p = argparse.ArgumentParser(description="Delivery claim verifier")
    p.add_argument("--claims", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    doc = json.loads(args.claims.read_text(encoding="utf-8"))
    claims_in = doc.get("claims") or []
    results: List[Dict[str, Any]] = [verify_claim(c) for c in claims_in]
    n_pass = sum(1 for r in results if r["status"] == "PASS")
    n_fail = sum(1 for r in results if r["status"] == "FAIL")
    n_unv = sum(1 for r in results if r["status"] == "UNVERIFIABLE")
    gate = "PASS" if n_fail == 0 and n_unv == 0 and n_pass > 0 else "FAIL"
    if not claims_in:
        gate = "FAIL"
    verdict = {
        "schema_version": "delivery_verdict_v1",
        "gate_status": gate,
        "pass_count": n_pass,
        "fail_count": n_fail,
        "unverifiable_count": n_unv,
        "claims": results,
        "inputs": {"claims_file": str(args.claims.resolve())},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(json.dumps({"gate_status": gate, "out": str(args.out), "pass": n_pass, "fail": n_fail, "unverifiable": n_unv}))
    return 0 if gate == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())