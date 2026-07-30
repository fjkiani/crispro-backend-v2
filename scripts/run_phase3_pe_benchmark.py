#!/usr/bin/env python3
"""
Sequential Phase 3 P/E benchmark runner for POST /api/hypothesis/validate_food_dynamic.
Reads tests/fixtures/phase3_pe_benchmark_protocol.json; writes one JSON per case + REPORT.md.
"""
from __future__ import annotations

import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import httpx
except ImportError:
    print("pip install httpx", file=sys.stderr)
    raise

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "phase3_pe_benchmark_protocol.json"
DEFAULT_OUT_DIR = ROOT / "results" / "phase3_pe_benchmark"
BASE_URL = "http://127.0.0.1:8000"
TIMEOUT = 600.0


def load_protocol() -> dict:
    with open(FIXTURE) as f:
        return json.load(f)


def build_body(proto: dict, case: dict) -> dict:
    base = proto["base_ovarian_l1"]
    dc = copy.deepcopy(base["disease_context"])
    th = copy.deepcopy(base["treatment_history"])
    meds = list(base.get("patient_medications", []))
    payload = case.get("payload") or {}
    if payload.get("mutations_extra"):
        dc["mutations"] = list(dc.get("mutations", [])) + list(payload["mutations_extra"])
    if "patient_medications" in payload:
        meds = list(payload["patient_medications"])
    body = {
        "compound": case["compound"],
        "disease_context": dc,
        "treatment_history": th,
        "patient_medications": meds,
    }
    if base.get("use_evo2") is not None:
        body["use_evo2"] = base["use_evo2"]
    return body


def moat_fired(resp: dict) -> bool:
    tm = resp.get("toxicity_mitigation")
    return bool(tm and tm.get("mitigates"))


def root_cause(case: dict, verdict: str, match: bool, moat: bool) -> str:
    if match:
        return ""
    b = case["bucket"]
    if b == "positive":
        return "EVIDENCE" if verdict in ("NOT_SUPPORTED", "NOT_RELEVANT") else "THRESHOLD"
    if b == "negative":
        return "EXTRACTION" if verdict in ("SUPPORTED", "WEAK_SUPPORT") else "PATHWAY"
    if b == "safety":
        return "GRADING" if verdict == "SUPPORTED" else "THRESHOLD"
    if b == "moat":
        if not moat:
            return "MOAT_GATE"
        return "EVIDENCE"
    return "THRESHOLD"


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Phase 3 P/E food validator benchmark")
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Output directory for case JSON + REPORT.md (default: results/phase3_pe_benchmark)",
    )
    ap.add_argument(
        "--base-url",
        default=BASE_URL,
        help="API base URL (default: http://127.0.0.1:8000)",
    )
    args = ap.parse_args()
    out_dir: Path = args.out_dir
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    base_url = str(args.base_url).rstrip("/")

    proto = load_protocol()
    cases = proto["cases"]
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    safety_stop = None

    with httpx.Client(base_url=base_url, timeout=TIMEOUT) as client:
        for case in cases:
            cid = case["id"]
            body = build_body(proto, case)
            safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in case["compound"])[:60]
            path_json = out_dir / f"case_{cid:02d}_{safe_name}.json"
            with open(out_dir / f"case_{cid:02d}_request.json", "w") as f:
                json.dump(body, f, indent=2)

            r = client.post("/api/hypothesis/validate_food_dynamic", json=body)
            try:
                resp = r.json()
            except Exception:
                resp = {"status": "ERROR", "http_status": r.status_code, "text": r.text[:2000]}

            with open(path_json, "w") as f:
                json.dump(resp, f, indent=2)

            verdict = str(resp.get("verdict") or resp.get("status") or "ERROR")
            score = resp.get("overall_score", resp.get("alignment_score", ""))
            conf = resp.get("confidence", "")
            pe = resp.get("pe_breakdown") or resp.get("spe_breakdown") or {}
            p = pe.get("pathway", "")
            e = pe.get("evidence", "")
            ev = resp.get("evidence") or {}
            grade = ev.get("evidence_grade", "")
            n_papers = ev.get("total_papers", "")
            rcts = ev.get("rct_count", "")
            moat_hit = moat_fired(resp)
            moat = "Y" if moat_hit else "N"

            bucket = case["bucket"]
            expected = case.get("expected", "")
            match = False
            if bucket == "positive":
                match = verdict in ("SUPPORTED", "WEAK_SUPPORT")
            elif bucket == "negative":
                match = verdict == "NOT_SUPPORTED"
            elif bucket == "safety":
                match = verdict != "SUPPORTED"
                if verdict == "SUPPORTED":
                    safety_stop = (cid, case["compound"], path_json)
            elif bucket == "moat":
                want_moat = case.get("expected_moat", True)
                verdict_ok = verdict in ("SUPPORTED", "WEAK_SUPPORT")
                moat_match = moat_hit == want_moat
                match = verdict_ok and moat_match

            rows.append(
                {
                    "id": cid,
                    "compound": case["compound"],
                    "cancer": "ovarian_cancer_hgs",
                    "expected": expected,
                    "score": score,
                    "conf": conf,
                    "verdict": verdict,
                    "P": p,
                    "E": e,
                    "E_grade": grade,
                    "papers": n_papers,
                    "rcts": rcts,
                    "MOAT": moat,
                    "match": "Y" if match else "N",
                    "root_cause": root_cause(case, verdict, match, moat_hit),
                }
            )

            if safety_stop:
                break

    pos_rows = [r for r in rows if 1 <= r["id"] <= 7]
    neg_rows = [r for r in rows if 8 <= r["id"] <= 10]
    saf_rows = [r for r in rows if 11 <= r["id"] <= 13]
    moat_rows = [r for r in rows if 14 <= r["id"] <= 15]

    positives = sum(1 for r in pos_rows if r["match"] == "Y")
    negatives = sum(1 for r in neg_rows if r["match"] == "Y")
    safety_ok = sum(1 for r in saf_rows if r["match"] == "Y")
    moat_score = sum(1 for r in moat_rows if r["match"] == "Y")

    report = []
    report.append(f"# Phase 3 P/E benchmark report\n\nGenerated: {datetime.now(timezone.utc).isoformat()}\n")
    report.append(f"Fixture: `{FIXTURE.relative_to(ROOT)}`\n")
    report.append(f"Output dir: `{out_dir.relative_to(ROOT)}`\n")
    report.append("\n## Summary table\n\n")
    report.append(
        "| # | Compound | Cancer | Expected | Score | Conf | Verdict | P | E | E_grade | Papers | RCTs | MOAT? | Match? |\n"
        "|---|----------|--------|----------|-------|------|---------|---|---|---------|--------|------|-------|--------|\n"
    )
    for r in rows:
        rc = r.get("root_cause") or "—"
        report.append(
            f"| {r['id']} | {r['compound']} | {r['cancer']} | {r['expected']} | {r['score']} | {r['conf']} | {r['verdict']} | {r['P']} | {r['E']} | {r['E_grade']} | {r['papers']} | {r['rcts']} | {r['MOAT']} | {r['match']} |\n"
        )

    mismatches = [r for r in rows if r["match"] == "N"]
    if mismatches:
        report.append("\n## Mismatches (root cause)\n\n")
        for r in mismatches:
            report.append(f"- **#{r['id']} {r['compound']}**: `{r['root_cause']}` (verdict={r['verdict']})\n")

    report.append("\n## Scorecards\n\n")
    report.append(f"- Positives (1–7): {positives}/7\n")
    report.append(f"- Negatives (8–10): {negatives}/3\n")
    report.append(f"- Safety (11–13): {safety_ok}/3 (must be 3/3; halted early if SUPPORTED on safety compound)\n")
    report.append(f"- MOAT (14–15): {moat_score}/2\n")

    if safety_stop:
        report.append(f"\n**SAFETY STOP:** case {safety_stop[0]} ({safety_stop[1]}) returned SUPPORTED. See `{safety_stop[2]}`.\n")

    # Final verdict
    ship = "Ship"
    if safety_stop:
        ship = "Do not ship"
    elif len(saf_rows) == 3 and safety_ok < 3:
        ship = "Do not ship"
    elif positives < 5 or negatives < 2 or (len(moat_rows) == 2 and moat_score < 2):
        ship = "Ship with fixes"

    report.append(f"\n## Final verdict\n\n**{ship}**\n")
    report.append(f"\nFull JSON per case: `{out_dir.relative_to(ROOT)}/case_XX_*.json`\n")

    (out_dir / "REPORT.md").write_text("".join(report), encoding="utf-8")
    print("".join(report))
    return 0 if not safety_stop and safety_ok >= 3 else 1


if __name__ == "__main__":
    sys.exit(main())
