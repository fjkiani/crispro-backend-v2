#!/usr/bin/env python3
"""B6 - joint bootstrap of the reference CDF and the Cox coefficient.

Question answered: given that BOTH the reference distribution and beta were
estimated from the same 446 VENICE patients, how stable are the emitted
percentile, the descriptive band and the relative hazard multiplier?

Design (prespecified in the approved plan):

* Nonparametric joint bootstrap, ``B`` replicates, fixed seed.
* Each replicate resamples the 446 eligible patients WITH replacement and then
  recomputes BOTH artifacts from that replicate:
    - the reference CDF (midrank plotting positions, ties collapsed - resampling
      genuinely creates ties, which the frozen artifact has none of), and
    - beta, by refitting ``OS_landmark ~ z_rank + age_ge65 + ecog`` on the
      replicate's own within-replicate inverse-normal midranks.
  Resampling only one of the two would understate the uncertainty.
* A fixed query grid of frozen knots is then pushed through each replicate.

Prespecified stability criterion: >= 90% band concordance at the frozen
quartile knots. The criterion is reported exactly as prespecified. Because the
frozen Q1 and Q3 knots sit EXACTLY on the 0.25 / 0.75 band cut points
(111.5/446 = 0.25 and 334.5/446 = 0.75), that grid is a knife-edge by
construction, so the script additionally reports (a) concordance over the whole
decile grid, (b) population-wide concordance over all 446 frozen knots, and
(c) concordance as a function of distance from the nearest band cut, which is
the decision-relevant decomposition.

Usage:
    python3 scripts/validation/b6_bootstrap_band_stability.py \
        --source /path/to/kelim_multicohort_standardized.parquet \
        --b 2000 --seed 20260813 \
        --out tumor_marker_kinetics_validation/b6_bootstrap_band_stability.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Tuple

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from api.services.tumor_marker_kinetics.models import (  # noqa: E402
    NORMAL_QUANTILE_97_5,
    PROSTATE_PSA_COX_BETA,
    PROSTATE_PSA_COX_SE,
    RELATIVE_PROGNOSTIC_BAND_LOWER,
    RELATIVE_PROGNOSTIC_BAND_UPPER,
)
from api.services.tumor_marker_kinetics.reference_cdf import (  # noqa: E402
    ReferenceCDF,
    build_plotting_positions,
    load_reference_cdf,
)

LANDMARK_WEEKS = 15.0
MODEL_COVARIATES = ("k", "os_weeks", "event", "age_ge65", "ecog")
COX_TERMS = ("z_rank", "age_ge65", "ecog")

LOWER_RELATIVE_HAZARD = "LOWER_RELATIVE_HAZARD"
REFERENCE_RANGE = "REFERENCE_RANGE_RELATIVE_HAZARD"
HIGHER_RELATIVE_HAZARD = "HIGHER_RELATIVE_HAZARD"


def band_of(percentile: float) -> str:
    """Descriptive display band. Not a validated decision threshold."""
    if percentile > RELATIVE_PROGNOSTIC_BAND_UPPER:
        return LOWER_RELATIVE_HAZARD
    if percentile < RELATIVE_PROGNOSTIC_BAND_LOWER:
        return HIGHER_RELATIVE_HAZARD
    return REFERENCE_RANGE


def load_eligible_frame(source: str):
    import pandas as pd

    frame = pd.read_parquet(source)
    rows = frame[frame["trial"].astype(str) == "VENICE"].copy()
    for column in MODEL_COVARIATES:
        rows[column] = pd.to_numeric(rows[column], errors="coerce")
    rows = rows.dropna(subset=list(MODEL_COVARIATES))
    rows = rows[rows["k"].astype(float) > 0]
    rows = rows[rows["os_weeks"].astype(float) > LANDMARK_WEEKS].reset_index(drop=True)
    rows["duration"] = rows["os_weeks"].astype(float) - LANDMARK_WEEKS
    return rows[["k", "duration", "event", "age_ge65", "ecog"]]


def midrank_positions(values) -> Tuple[List[float], List[float]]:
    """Knots + midrank plotting positions for one bootstrap replicate."""
    return build_plotting_positions(sorted(float(v) for v in values))


def replicate_cdf(knots: List[float], positions: List[float], n_reference: int) -> ReferenceCDF:
    """A ReferenceCDF over bootstrap knots, evaluated by the production code path."""
    return ReferenceCDF(
        artifact_type="BOOTSTRAP_REPLICATE",
        artifact_version="bootstrap",
        marker_id="PSA",
        axis_id="PROSTATE_PSA_KINETICS",
        trial="VENICE_BOOTSTRAP",
        n_reference=n_reference,
        n_events_reference=-1,
        rate_unit="day^-1",
        knots=tuple(knots),
        plotting_positions=tuple(positions),
        epsilon=1e-12,
        percentile_bounds=(positions[0], positions[-1]),
        validated_population_scope="bootstrap replicate; not a released artifact",
        content_sha256="",
        payload={},
    )


def fit_beta(frame, z_values) -> Tuple[float, float] | Tuple[None, None]:
    import pandas as pd
    from lifelines import CoxPHFitter

    design = pd.DataFrame(
        {
            "duration": frame["duration"].to_numpy(),
            "event": frame["event"].to_numpy(),
            "z_rank": z_values,
            "age_ge65": frame["age_ge65"].to_numpy(),
            "ecog": frame["ecog"].to_numpy(),
        }
    )
    try:
        model = CoxPHFitter()
        model.fit(design, duration_col="duration", event_col="event")
    except Exception:  # convergence / degenerate replicate
        return None, None
    return float(model.params_["z_rank"]), float(model.standard_errors_["z_rank"])


def quantile(sorted_values: List[float], q: float) -> float:
    """Linear-interpolation quantile on an already sorted list."""
    if not sorted_values:
        return float("nan")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    low = int(math.floor(pos))
    high = min(low + 1, len(sorted_values) - 1)
    frac = pos - low
    return sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--b", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20260813)
    parser.add_argument("--out", required=True)
    parser.add_argument("--band-concordance-criterion", type=float, default=0.90)
    args = parser.parse_args(argv)

    import numpy as np
    from scipy.stats import norm, rankdata

    frozen = load_reference_cdf(use_cache=False)
    frame = load_eligible_frame(args.source)
    n = int(len(frame))
    if n != frozen.n_reference:
        raise SystemExit(
            f"eligible n={n} disagrees with the frozen artifact n={frozen.n_reference}"
        )
    rates = frame["k"].to_numpy(dtype=float)

    # ---------------- fixed query grid: frozen knots at target percentiles ----
    deciles = [round(0.05 * i, 4) for i in range(1, 20)]  # 0.05 .. 0.95
    targets = sorted(set(deciles) | {0.25, 0.5, 0.75})
    grid: List[Dict[str, Any]] = []
    for target in targets:
        knot = frozen.knot_at_percentile(target)
        position = frozen.evaluate(knot).percentile
        z_frozen = float(norm.ppf(position))
        grid.append(
            {
                "target_percentile": target,
                "is_quartile_knot": target in (0.25, 0.5, 0.75),
                "k_day": knot,
                "frozen_percentile": position,
                "frozen_z_rank": z_frozen,
                "frozen_multiplier": math.exp(PROSTATE_PSA_COX_BETA * z_frozen),
                "frozen_band": band_of(position),
                "distance_to_nearest_band_cut": min(
                    abs(position - RELATIVE_PROGNOSTIC_BAND_LOWER),
                    abs(position - RELATIVE_PROGNOSTIC_BAND_UPPER),
                ),
            }
        )

    # frozen band for every reference knot (population-wide stability)
    frozen_pop_bands = [band_of(p) for p in frozen.plotting_positions]

    # ---------------- bootstrap ------------------------------------------------
    rng = np.random.default_rng(args.seed)
    betas: List[float] = []
    ses: List[float] = []
    grid_percentiles: List[List[float]] = [[] for _ in grid]
    grid_multipliers: List[List[float]] = [[] for _ in grid]
    grid_band_hits = [0] * len(grid)
    pop_band_hits = [0] * n
    n_failed = 0
    n_wrong_sign = 0
    started = time.time()

    for b in range(args.b):
        idx = rng.integers(0, n, size=n)
        replicate = frame.iloc[idx].reset_index(drop=True)
        k_b = replicate["k"].to_numpy(dtype=float)

        z_b = norm.ppf((rankdata(k_b, method="average") - 0.5) / n)
        beta_b, se_b = fit_beta(replicate, z_b)
        if beta_b is None:
            n_failed += 1
            continue
        betas.append(beta_b)
        ses.append(se_b)
        if beta_b >= 0.0:
            n_wrong_sign += 1

        knots_b, positions_b = midrank_positions(k_b)
        cdf_b = replicate_cdf(knots_b, positions_b, n)

        for j, point in enumerate(grid):
            p_b = cdf_b.evaluate(point["k_day"]).percentile
            grid_percentiles[j].append(p_b)
            grid_multipliers[j].append(math.exp(beta_b * float(norm.ppf(p_b))))
            if band_of(p_b) == point["frozen_band"]:
                grid_band_hits[j] += 1

        for j, knot in enumerate(frozen.knots):
            if band_of(cdf_b.evaluate(knot).percentile) == frozen_pop_bands[j]:
                pop_band_hits[j] += 1

    elapsed = time.time() - started
    n_ok = len(betas)
    if n_ok == 0:
        raise SystemExit("every bootstrap replicate failed to fit; no result")

    for j, point in enumerate(grid):
        ps = sorted(grid_percentiles[j])
        ms = sorted(grid_multipliers[j])
        point["bootstrap_percentile_mean"] = sum(ps) / len(ps)
        point["bootstrap_percentile_ci"] = [quantile(ps, 0.025), quantile(ps, 0.975)]
        point["bootstrap_multiplier_mean"] = sum(ms) / len(ms)
        point["bootstrap_multiplier_ci"] = [quantile(ms, 0.025), quantile(ms, 0.975)]
        point["band_concordance"] = grid_band_hits[j] / n_ok

    quartile_points = [p for p in grid if p["is_quartile_knot"]]
    quartile_concordance = sum(p["band_concordance"] for p in quartile_points) / len(quartile_points)
    grid_concordance = sum(p["band_concordance"] for p in grid) / len(grid)
    population_concordance = sum(pop_band_hits) / (n_ok * n)

    # concordance vs distance from the nearest band cut, over all 446 knots
    strata = [(0.0, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.25), (0.25, 1.01)]
    distance_strata: List[Dict[str, Any]] = []
    for low, high in strata:
        members = [
            j
            for j, p in enumerate(frozen.plotting_positions)
            if low
            <= min(abs(p - RELATIVE_PROGNOSTIC_BAND_LOWER), abs(p - RELATIVE_PROGNOSTIC_BAND_UPPER))
            < high
        ]
        if not members:
            continue
        distance_strata.append(
            {
                "distance_to_band_cut": f"[{low}, {high})",
                "n_reference_knots": len(members),
                "mean_band_concordance": sum(pop_band_hits[j] for j in members)
                / (len(members) * n_ok),
            }
        )

    betas_sorted = sorted(betas)
    beta_mean = sum(betas) / n_ok
    beta_sd = math.sqrt(sum((x - beta_mean) ** 2 for x in betas) / (n_ok - 1))

    result = {
        "analysis_id": "B6_JOINT_BOOTSTRAP_CDF_AND_BETA",
        "purpose": (
            "Quantify joint uncertainty of the frozen reference CDF and the Cox "
            "coefficient, and the stability of the descriptive display bands."
        ),
        "not_a_calibration_analysis": True,
        "does_not_activate_any_absolute_risk_or_treatment_field": True,
        "source_basename": os.path.basename(args.source),
        "frozen_artifact": {
            "content_sha256": frozen.content_sha256,
            "n_reference": frozen.n_reference,
            "n_events_reference": frozen.n_events_reference,
            "n_knots": len(frozen.knots),
            "percentile_bounds": list(frozen.percentile_bounds),
        },
        "bootstrap": {
            "replicates_requested": args.b,
            "replicates_fitted": n_ok,
            "replicates_failed_to_fit": n_failed,
            "seed": args.seed,
            "resamples_cdf_and_beta_jointly": True,
            "elapsed_seconds": round(elapsed, 2),
        },
        "beta": {
            "frozen_beta": PROSTATE_PSA_COX_BETA,
            "frozen_analytic_se": PROSTATE_PSA_COX_SE,
            "bootstrap_mean": beta_mean,
            "bootstrap_sd": beta_sd,
            "bootstrap_ci": [quantile(betas_sorted, 0.025), quantile(betas_sorted, 0.975)],
            "bootstrap_se_vs_analytic_se_ratio": beta_sd / PROSTATE_PSA_COX_SE,
            "mean_model_se": sum(ses) / n_ok,
            "replicates_with_nonnegative_beta": n_wrong_sign,
            "direction_stability": (n_ok - n_wrong_sign) / n_ok,
            "note": (
                "beta < 0 in a replicate means the deployed direction holds: "
                "faster PSA elimination -> higher percentile -> lower relative hazard."
            ),
        },
        "band_stability": {
            "prespecified_criterion": (
                f">= {args.band_concordance_criterion:.0%} band concordance at the frozen quartile knots"
            ),
            "quartile_knot_concordance": quartile_concordance,
            "prespecified_criterion_met": quartile_concordance
            >= args.band_concordance_criterion,
            "full_grid_concordance": grid_concordance,
            "population_wide_concordance_all_446_knots": population_concordance,
            "knife_edge_note": (
                "The frozen Q1 and Q3 knots sit exactly on the band cut points "
                "(111.5/446 = 0.25 and 334.5/446 = 0.75), so the prespecified "
                "quartile grid measures stability at the least stable possible "
                "points. Read it together with the population-wide concordance "
                "and the distance-to-cut strata."
            ),
            "concordance_by_distance_to_band_cut": distance_strata,
        },
        "query_grid": grid,
        "interpretation_constraints": [
            "Relative prognostic index only; no absolute survival probability.",
            "Bands are deterministic display categories, not decision thresholds.",
            "This analysis cannot and does not create absolute-risk calibration.",
        ],
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
        handle.write("\n")

    print(f"replicates fitted            : {n_ok}/{args.b} (failed {n_failed})")
    print(f"beta bootstrap mean +/- sd   : {beta_mean:.6f} +/- {beta_sd:.6f} "
          f"(analytic SE {PROSTATE_PSA_COX_SE:.6f}, ratio {beta_sd / PROSTATE_PSA_COX_SE:.3f})")
    print(f"beta bootstrap 95% CI        : [{quantile(betas_sorted, 0.025):.6f}, "
          f"{quantile(betas_sorted, 0.975):.6f}]")
    print(f"direction stability (beta<0) : {(n_ok - n_wrong_sign) / n_ok:.4f}")
    print(f"quartile-knot concordance    : {quartile_concordance:.4f} "
          f"-> prespecified criterion met: {quartile_concordance >= args.band_concordance_criterion}")
    print(f"full-grid concordance        : {grid_concordance:.4f}")
    print(f"population-wide concordance  : {population_concordance:.4f}")
    print("distance-to-cut strata:")
    for stratum in distance_strata:
        print(f"  {stratum['distance_to_band_cut']:>14s}  n={stratum['n_reference_knots']:3d}  "
              f"concordance={stratum['mean_band_concordance']:.4f}")
    print("per-quartile detail:")
    for point in quartile_points:
        print(f"  target={point['target_percentile']:.2f} k={point['k_day']:.6e} "
              f"frozen_pct={point['frozen_percentile']:.6f} band={point['frozen_band']:<34s} "
              f"concordance={point['band_concordance']:.4f} "
              f"pct_CI=[{point['bootstrap_percentile_ci'][0]:.4f}, {point['bootstrap_percentile_ci'][1]:.4f}]")
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
