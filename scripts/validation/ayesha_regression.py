"""
Step I — Regression Suite
Validates pipeline state against 14+ clinical assertions.
Run after every tagging run. Gate: 0 assertion failures.

Usage:
  python3 ayesha_regression.py
"""
import json
import sqlite3
import sys
import math
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = BACKEND_ROOT / "data" / "clinical_trials.db"
VECTORS_PATH = BACKEND_ROOT / "api" / "resources" / "trial_moa_vectors.REBUILT.json"

# AK's SAE mechanism vector
AYESHA_VECTOR = {
    "ddr": 0.9, "mapk": 0.1, "pi3k": 0.1,
    "vegf": 0.7, "her2": 0.1, "io": 0.5, "efflux": 0.2
}


def cosine_sim(a: dict, b: dict) -> float:
    keys = set(a) & set(b)
    dot = sum(float(a.get(k, 0)) * float(b.get(k, 0)) for k in keys)
    mag_a = math.sqrt(sum(float(v)**2 for v in a.values()))
    mag_b = math.sqrt(sum(float(v)**2 for v in b.values()))
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return dot / (mag_a * mag_b)


# ── Assertions ────────────────────────────────────────────────────────────────
# Format: (nct_id, assertion_type, *args)
# Types: 'present', 'absent', 'mf_gt', 'mf_lt', 'mechanism_class', 'has_tag', 'no_tag',
#        'line_bucket', 'hgsoc_relevance', 'arm_inv_contains', 'arm_comp_not_contains'
ASSERTIONS: list = [
    # ── PINNED TRIALS MUST APPEAR ─────────────────────────────────────────────
    ("NCT06619236", "present",          "Rina-S FOLR1 ADC — must be in VIEW"),
    ("NCT05445778", "present",          "GLORIOSA mirvetuximab — must be in VIEW"),
    ("NCT06342986", "present",          "FT536 NK IP — must be in VIEW"),
    ("NCT05239143", "present",          "P-MUC1C-ALLO1 CAR-T — must be in VIEW"),

    # ── CONTAMINATED TRIAL MUST BE ABSENT ─────────────────────────────────────
    ("NCT03067181", "absent",           "Germ cell tumor — must be blocked by VIEW"),

    # ── MECHANISM CLASS CORRECTNESS ───────────────────────────────────────────
    ("NCT06843447", "mechanism_class",  "adc_cdh6",  "R-DXd must be CDH6 ADC"),
    ("NCT05445778", "mechanism_class",  "adc_folr1", "GLORIOSA must be FOLR1 ADC"),
    ("NCT06619236", "mechanism_class",  "adc_folr1", "Rina-S must be FOLR1 ADC"),

    # ── MoA SCORE BOUNDS (cosine sim vs Ayesha's vector) ─────────────────────
    # Olaparib (ddr_parp) must rank high — ddr=0.9 → should score >0.5 vs Ayesha's vec
    # (if vector entry exists)

    # ── CHIP CORRECTNESS ──────────────────────────────────────────────────────
    ("NCT06843447", "has_tag",          "adc",          "R-DXd must have 'adc' chip"),
    ("NCT06843447", "no_tag",           "platinum_based","R-DXd must NOT have 'platinum_based'"),
    ("NCT05445778", "has_tag",          "folr1_targeted","GLORIOSA must have 'folr1_targeted' chip"),
    ("NCT05445778", "no_tag",           "platinum_based","GLORIOSA must NOT have 'platinum_based'"),

    # ── LINE BUCKET ───────────────────────────────────────────────────────────
    ("NCT05445778", "line_bucket",      "maintenance",   "GLORIOSA is a maintenance trial"),

    # ── ARM EXTRACTION ────────────────────────────────────────────────────────
    # Comparator arm must NOT contain carboplatin as investigational
    ("NCT06843447", "arm_inv_contains", "raludotatug",   "R-DXd trial: CDH6 drug in investigational arm"),
    ("NCT06843447", "arm_comp_not_contains", "raludotatug", "Wrong — CDH6 must be investigational not comparator"),

    # ── HGSOC RELEVANCE ───────────────────────────────────────────────────────
    ("NCT05445778", "hgsoc_relevance",  "primary",       "GLORIOSA explicitly targets epithelial ovarian"),
]


def run_assertions() -> dict:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    vectors = {}
    if VECTORS_PATH.exists():
        vectors = json.loads(VECTORS_PATH.read_text())

    passed = []
    failed = []

    # Build VIEW nct set
    cur.execute("SELECT id FROM v_discovery_all_active")
    view_ncts = {r["id"] for r in cur.fetchall()}

    for assertion in ASSERTIONS:
        nct = assertion[0]
        atype = assertion[1]
        args = assertion[2:]

        try:
            cur.execute("SELECT * FROM trials WHERE id = ?", (nct,))
            row = cur.fetchone()
            row_dict = dict(row) if row else {}

            if atype == "present":
                ok = nct in view_ncts
                msg = f"{'✅' if ok else '❌'} PRESENT {nct}: {args[0]}"
                reason = None if ok else f"{nct} is NOT in v_discovery_all_active VIEW"

            elif atype == "absent":
                ok = nct not in view_ncts
                msg = f"{'✅' if ok else '❌'} ABSENT  {nct}: {args[0]}"
                reason = None if ok else f"{nct} IS in VIEW but should be blocked"

            elif atype == "mechanism_class":
                expected = args[0]
                actual = row_dict.get("mechanism_class") if row_dict else None
                ok = actual == expected
                msg = f"{'✅' if ok else '❌'} MECH    {nct}: expected={expected}, actual={actual}"
                reason = None if ok else f"mechanism_class is '{actual}', expected '{expected}'"

            elif atype == "has_tag":
                tag = args[0]
                raw = row_dict.get("moa_tags") if row_dict else None
                try:
                    tags = json.loads(raw) if isinstance(raw, str) else (raw or [])
                except Exception:
                    tags = []
                ok = tag in tags
                msg = f"{'✅' if ok else '❌'} HAS_TAG {nct}: tag='{tag}' in {tags}"
                reason = None if ok else f"tag '{tag}' not found in moa_tags: {tags}"

            elif atype == "no_tag":
                tag = args[0]
                raw = row_dict.get("moa_tags") if row_dict else None
                try:
                    tags = json.loads(raw) if isinstance(raw, str) else (raw or [])
                except Exception:
                    tags = []
                ok = tag not in tags
                msg = f"{'✅' if ok else '❌'} NO_TAG  {nct}: tag='{tag}' not in {tags}"
                reason = None if ok else f"tag '{tag}' FOUND in moa_tags: {tags}"

            elif atype == "line_bucket":
                expected = args[0]
                actual = row_dict.get("trial_line_bucket") if row_dict else None
                ok = actual == expected
                msg = f"{'✅' if ok else '❌'} LINE    {nct}: expected={expected}, actual={actual}"
                reason = None if ok else f"trial_line_bucket is '{actual}', expected '{expected}'"

            elif atype == "hgsoc_relevance":
                expected = args[0]
                actual = row_dict.get("hgsoc_relevance") if row_dict else None
                ok = actual == expected
                msg = f"{'✅' if ok else '❌'} HGSOC   {nct}: expected={expected}, actual={actual}"
                reason = None if ok else f"hgsoc_relevance is '{actual}', expected '{expected}'"

            elif atype == "arm_inv_contains":
                substr = args[0].lower()
                arm = (row_dict.get("arm_investigational") or "").lower() if row_dict else ""
                ok = substr in arm
                msg = f"{'✅' if ok else '❌'} ARM_INV {nct}: '{substr}' in arm_investigational"
                reason = None if ok else f"'{substr}' NOT in arm_investigational: '{arm[:100]}'"

            elif atype == "arm_comp_not_contains":
                substr = args[0].lower()
                arm = (row_dict.get("arm_comparator") or "").lower() if row_dict else ""
                ok = substr not in arm
                msg = f"{'✅' if ok else '❌'} ARM_COMP {nct}: '{substr}' not in comparator"
                reason = None if ok else f"'{substr}' IN arm_comparator: '{arm[:100]}'"

            else:
                ok = False
                msg = f"❓ UNKNOWN assertion type: {atype}"
                reason = "Unknown assertion type"

            print(msg)
            if ok:
                passed.append(nct)
            else:
                failed.append({"nct": nct, "type": atype, "reason": reason})

        except Exception as e:
            failed.append({"nct": nct, "type": atype, "reason": str(e)})
            print(f"❌ ERROR {nct} [{atype}]: {e}")

    conn.close()

    print(f"\n{'='*60}")
    print(f"REGRESSION RESULTS: {len(passed)} passed, {len(failed)} failed")
    if failed:
        print("\n❌ FAILURES:")
        for f in failed:
            print(f"  [{f['type']}] {f['nct']}: {f['reason']}")
    else:
        print("✅ ALL ASSERTIONS PASSED — pipeline is production-ready for this gate set")
    print(f"{'='*60}")

    return {
        "passed": len(passed),
        "failed": len(failed),
        "failures": failed,
        "gate": "PASS" if not failed else "FAIL"
    }


if __name__ == "__main__":
    print("🛡️  AYESHA TRIAL PIPELINE — REGRESSION SUITE")
    print("=" * 60)
    results = run_assertions()
    sys.exit(0 if results["gate"] == "PASS" else 1)
