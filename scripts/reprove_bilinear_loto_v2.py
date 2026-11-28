#!/usr/bin/env python3
"""Cold-checkout LOTO & W_MoA (8x24) reproducibility verifier for crispro-backend-v2.

Runs L-BFGS-B from scratch across all 10 per-patient responder cohorts (1,292 rows) and
12 published trial subgroup HR contrasts checked into `api/services/trials/models/loto_10_cohorts_per_patient_v2.json`,
asserting exact numerical reproduction of `crispro_8d_bilinear_decoder_v2.json`
(SHA-256 `189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571`) and
`mean_loto_cohort_auroc == 0.807816`.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from api.services.trials.loto_repro import recompute_and_verify_bilinear_v2  # noqa: E402


def main() -> int:
    t0 = time.time()
    report = recompute_and_verify_bilinear_v2()
    elapsed = round(time.time() - t0, 3)
    print(json.dumps({"elapsed_sec": elapsed, **report}, indent=2))
    if not report["exact_match"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
