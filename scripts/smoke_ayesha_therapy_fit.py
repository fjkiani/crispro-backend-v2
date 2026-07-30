"""
Manual smoke script for Ayesha Therapy Fit scenarios (no pytest).

What it checks (cheap; no orchestrator calls):
- Scenario normalization works for all registered L2/L3 scenarios
- Applying scenarios to AYESHA_BASE_PROFILE yields:
  - non-empty mutations_used
  - expected tumor_context fields (L2: hrd_score/tmb; L3: expression/ca125_value)

Run:
  python3 scripts/smoke_ayesha_therapy_fit.py
"""

import os
import sys

# Ensure `import api.*` works when run as a script from this repo
_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main() -> int:
    try:
        from api.routers.ayesha_therapy_fit import validate_demo_scenarios
        report = validate_demo_scenarios(strict=True, prune_on_failure=False)
        l2_ok = len(report.get("l2", {}).get("ok", []))
        l2_fail = len(report.get("l2", {}).get("failed", []))
        l3_ok = len(report.get("l3", {}).get("ok", []))
        l3_fail = len(report.get("l3", {}).get("failed", []))
        pair_fail = len(report.get("pairs", {}).get("failed", []))

        print(f"PASS: ayesha_therapy_fit scenarios validated (L2 ok={l2_ok} fail={l2_fail}; L3 ok={l3_ok} fail={l3_fail}; pair_fail={pair_fail})")
        return 0
    except Exception as e:
        print(f"FAIL: ayesha_therapy_fit scenario validation: {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

