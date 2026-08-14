"""Regenerate the frozen numpy/pandas reference fits for the kinetics equivalence test.

The backend service package ``api/services/tumor_marker_kinetics`` is standard
library only so that it imports cleanly in any deployment. Its numerical results
must nevertheless be identical to the validated numpy/pandas evidence-side
implementation in ``fjkiani/Brenus`` at
``clinical_validation/universal_kinetics/universal_decay_fitter.py``.

This script runs the *evidence-side* fitter over a deterministic case grid and
freezes the inputs and outputs to ``tumor_marker_kinetics_reference_fits.json``.
``tests/unit/test_tumor_marker_kinetics_equivalence.py`` then replays that
fixture through the stdlib fitter, so the equivalence test is hermetic: it needs
neither numpy, pandas, nor a Brenus checkout at test time.

Usage (requires a Brenus checkout and numpy/pandas):

    python tests/fixtures/generate_tumor_marker_kinetics_reference.py \
        --brenus-root /path/to/Brenus
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
from pathlib import Path
from typing import Any, Dict, List

SEED = 20260813
N_CASES = 300
FIXTURE_NAME = "tumor_marker_kinetics_reference_fits.json"


def build_cases() -> List[Dict[str, Any]]:
    """Deterministic case grid exercising every fitter branch. Stdlib only."""
    rng = random.Random(SEED)
    cases: List[Dict[str, Any]] = []

    for index in range(N_CASES):
        family = index % 10
        window_end = rng.choice([28.0, 42.0, 56.0, 112.0, 126.0])
        floor = rng.choice([0.0, 0.0, 0.1, 0.5])
        start = rng.choice([0.0, 0.0, -7.0])
        n_points = rng.randint(1, 8)
        times: List[Any] = []
        values: List[Any] = []

        baseline = rng.uniform(2.0, 500.0)
        rate = rng.uniform(-0.02, 0.09)

        for point in range(n_points):
            t = float(rng.choice([0, 7, 14, 21, 28, 35, 42, 56, 84, 112, 140]))
            noise = math.exp(rng.gauss(0.0, 0.08))
            v = baseline * math.exp(-rate * t) * noise
            times.append(t)
            values.append(v)

        if family == 1 and times:
            # Duplicate elapsed days -> median collapse path.
            times.append(times[0])
            values.append(values[0] * rng.uniform(0.8, 1.2))
        if family == 2 and times:
            # Non-finite time -> invalid-time rejection path.
            times.append(float("nan"))
            values.append(rng.uniform(1.0, 50.0))
        if family == 3 and times:
            # Non-finite value -> invalid-value rejection path.
            times.append(float(rng.choice([7, 14, 21])))
            values.append(float("nan"))
        if family == 4 and times:
            # At/below the positive floor -> floor rejection path.
            times.append(float(rng.choice([7, 14, 21])))
            values.append(0.0)
        if family == 5:
            # Outside the inclusive early window -> window rejection path.
            times.append(window_end + rng.choice([1.0, 14.0, 70.0]))
            values.append(rng.uniform(1.0, 50.0))
        if family == 6:
            # Rank-deficient design: every kept observation at one time.
            times = [14.0, 14.0, 14.0, 14.0]
            values = [10.0, 12.0, 9.0, 11.0]
        if family == 7:
            # Strictly rising marker -> NONDECLINING.
            times = [0.0, 14.0, 28.0, 42.0]
            values = [10.0, 20.0, 40.0, 80.0]
        if family == 8:
            # Exactly at the 3-distinct-time minimum.
            times = [0.0, 14.0, 28.0]
            values = [100.0, 60.0, 35.0]
        if family == 9:
            # String-typed numerics -> coercion path.
            times = ["0", "14", "28", "42"]
            values = ["100", "60", "35", "20"]

        cases.append(
            {
                "case_id": f"case_{index:03d}",
                "time_days": times,
                "marker_values": values,
                "early_window_start_day": start,
                "early_window_end_day": window_end,
                "positive_floor": floor,
            }
        )

    # Explicit canonical case kept first-class and human-checkable.
    cases.append(
        {
            "case_id": "canonical_reference",
            "time_days": [0, 14, 28, 42],
            "marker_values": [100, 60, 35, 20],
            "early_window_start_day": 0.0,
            "early_window_end_day": 56.0,
            "positive_floor": 0.0,
        }
    )
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--brenus-root",
        required=True,
        help="Path to a fjkiani/Brenus checkout containing clinical_validation/",
    )
    parser.add_argument(
        "--out",
        default=str(Path(__file__).resolve().parent / FIXTURE_NAME),
        help="Fixture output path",
    )
    args = parser.parse_args()

    reference_dir = (
        Path(args.brenus_root).resolve() / "clinical_validation" / "universal_kinetics"
    )
    reference_module = reference_dir / "universal_decay_fitter.py"
    if not reference_module.is_file():
        parser.error(f"reference fitter not found at {reference_module}")

    sys.path.insert(0, str(reference_dir))
    from universal_decay_fitter import (  # type: ignore  # noqa: E402
        fit_first_order_decay as reference_fit,
    )

    reference_sha = hashlib.sha256(reference_module.read_bytes()).hexdigest()

    cases = build_cases()
    records: List[Dict[str, Any]] = []
    for case in cases:
        result = reference_fit(
            case["time_days"],
            case["marker_values"],
            early_window_start_day=case["early_window_start_day"],
            early_window_end_day=case["early_window_end_day"],
            positive_floor=case["positive_floor"],
        ).to_dict()
        records.append({"case": case, "expected": result})

    payload = {
        "schema": "tumor_marker_kinetics_reference_fits_v1",
        "reference_implementation": (
            "fjkiani/Brenus clinical_validation/universal_kinetics/"
            "universal_decay_fitter.py"
        ),
        "reference_module_sha256": reference_sha,
        "generator_seed": SEED,
        "n_cases": len(records),
        "model_equation": "log(marker_t) = intercept - k_day * t_day",
        "records": records,
    }

    out_path = Path(args.out)
    out_path.write_text(json.dumps(payload, indent=2, sort_keys=True, allow_nan=True))
    print(f"wrote {out_path} with {len(records)} reference fits")
    print(f"reference module sha256 = {reference_sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
