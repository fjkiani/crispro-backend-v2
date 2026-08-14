"""Source-agnostic normalization of raw tumor-marker records (stdlib only).

Semantics are a faithful port of the validated evidence-side parser in
``fjkiani/Brenus`` at ``clinical_validation/universal_kinetics/
universal_kinetics_parser.py``:

* analyte resolution is **exact normalized alias matching**, never substring;
* units are explicit — a missing unit is a rejection, never an assumption;
* ``week`` times are multiplied by 7.0 to elapsed days, ``day`` times pass
  through; no baseline date is ever inferred;
* duplicate ``(patient, elapsed_day, unit, marker)`` rows are collapsed by
  **median**;
* rejection counters are emitted per category and are non-exclusive, exactly as
  on the evidence side, so a single bad row can raise more than one counter.

The receipt never carries a patient identifier.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from api.services.tumor_marker_kinetics.models import (
    MarkerObservation,
    NormalizedSeries,
    RejectionCounts,
    TimeKind,
)
from api.services.tumor_marker_kinetics.registry import (
    MARKER_BY_ID,
    normalize_label,
    normalize_unit,
    resolve_marker,
)


@dataclass(frozen=True)
class CohortParserSpec:
    """Explicit, per-cohort column and unit mapping. Nothing is inferred."""

    marker_id: str
    patient_column: str
    value_column: str
    unit_column: str
    time_column: str
    time_kind: str
    canonical_unit: str
    unit_factors_to_canonical: Mapping[str, float]
    positive_floor: float
    analyte_column: Optional[str] = None
    analyte_aliases: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.marker_id not in MARKER_BY_ID:
            raise ValueError(f"unknown marker_id {self.marker_id!r}")
        if self.time_kind not in {TimeKind.DAY.value, TimeKind.WEEK.value}:
            raise ValueError("time_kind must be one of: day, week")
        if not math.isfinite(self.positive_floor) or self.positive_floor < 0:
            raise ValueError("positive_floor must be finite and >= 0")
        factors = {
            normalize_unit(k): float(v) for k, v in self.unit_factors_to_canonical.items()
        }
        if not factors or any(
            (not math.isfinite(v)) or v <= 0 for v in factors.values()
        ):
            raise ValueError("unit conversion factors must be finite and > 0")
        object.__setattr__(self, "unit_factors_to_canonical", factors)

        marker = MARKER_BY_ID[self.marker_id]
        aliases = self.analyte_aliases or tuple(sorted(marker.normalized_aliases))
        normalized_aliases = tuple(normalize_label(a) for a in aliases)
        foreign = {
            a
            for a in normalized_aliases
            if a and resolve_marker(a) is not None and resolve_marker(a).marker_id != self.marker_id
        }
        if foreign:
            raise ValueError(
                f"analyte_aliases for {self.marker_id} claim aliases owned by another "
                f"marker: {sorted(foreign)}"
            )
        object.__setattr__(self, "analyte_aliases", normalized_aliases)


def _to_float(value: Any) -> float:
    """Coerce to float, returning NaN for anything non-numeric (pandas-like)."""
    if value is None:
        return float("nan")
    if isinstance(value, bool):
        return float("nan")
    if isinstance(value, (int, float)):
        number = float(value)
        return number
    text = str(value).strip()
    if not text:
        return float("nan")
    try:
        return float(text)
    except ValueError:
        return float("nan")


def normalize_marker_frame(
    rows: Iterable[Mapping[str, Any]],
    spec: CohortParserSpec,
) -> NormalizedSeries:
    """Normalize one trial-scoped marker table into de-identified observations."""
    required = {
        spec.patient_column,
        spec.value_column,
        spec.unit_column,
        spec.time_column,
    }
    if spec.analyte_column:
        required.add(spec.analyte_column)

    materialized: List[Mapping[str, Any]] = list(rows)
    if materialized:
        missing = sorted(required.difference(set(materialized[0].keys())))
        if missing:
            raise KeyError(f"missing required columns: {missing}")

    counts = {
        "missing_patient": 0,
        "analyte_mismatch": 0,
        "missing_unit": 0,
        "unsupported_unit": 0,
        "invalid_value": 0,
        "at_or_below_floor": 0,
        "invalid_time": 0,
    }
    accepted: List[Tuple[str, float, float]] = []

    week_factor = 7.0 if spec.time_kind == TimeKind.WEEK.value else 1.0
    accepted_aliases = set(spec.analyte_aliases)

    for row in materialized:
        reject = False

        raw_patient = row.get(spec.patient_column)
        patient_key = "" if raw_patient is None else str(raw_patient).strip()
        if not patient_key or patient_key.lower() == "nan":
            counts["missing_patient"] += 1
            reject = True

        if spec.analyte_column:
            analyte = normalize_label(row.get(spec.analyte_column))
            if analyte not in accepted_aliases:
                counts["analyte_mismatch"] += 1
                reject = True

        unit = normalize_unit(row.get(spec.unit_column))
        factor: Optional[float] = None
        if not unit:
            counts["missing_unit"] += 1
            reject = True
        elif unit not in spec.unit_factors_to_canonical:
            counts["unsupported_unit"] += 1
            reject = True
        else:
            factor = spec.unit_factors_to_canonical[unit]

        raw_value = _to_float(row.get(spec.value_column))
        if not math.isfinite(raw_value):
            counts["invalid_value"] += 1
            reject = True

        canonical_value = float("nan")
        if factor is not None and math.isfinite(raw_value):
            canonical_value = raw_value * factor
            if canonical_value <= spec.positive_floor:
                counts["at_or_below_floor"] += 1
                reject = True

        raw_time = _to_float(row.get(spec.time_column))
        elapsed_day = raw_time * week_factor if math.isfinite(raw_time) else float("nan")
        if not math.isfinite(elapsed_day):
            counts["invalid_time"] += 1
            reject = True

        if reject:
            continue
        accepted.append((patient_key, float(elapsed_day), float(canonical_value)))

    before_collapse = len(accepted)

    grouped: Dict[Tuple[str, float], List[float]] = {}
    for patient_key, elapsed_day, value in accepted:
        grouped.setdefault((patient_key, elapsed_day), []).append(value)

    observations: List[MarkerObservation] = []
    for (patient_key, elapsed_day) in sorted(grouped, key=lambda kv: (str(kv[0]), kv[1])):
        observations.append(
            MarkerObservation(
                elapsed_day=elapsed_day,
                marker_value=_median(grouped[(patient_key, elapsed_day)]),
                canonical_unit=spec.canonical_unit,
                marker_id=spec.marker_id,
                patient_key=patient_key,
            )
        )

    return NormalizedSeries(
        observations=tuple(observations),
        marker_id=spec.marker_id,
        canonical_unit=spec.canonical_unit,
        time_kind=spec.time_kind,
        n_rows_input=len(materialized),
        n_rows_normalized_before_duplicate_collapse=before_collapse,
        n_duplicate_rows_collapsed=before_collapse - len(observations),
        n_patients_normalized=len({o.patient_key for o in observations}),
        rejections=RejectionCounts(**counts),
    )


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return float(ordered[mid])
    return float((ordered[mid - 1] + ordered[mid]) / 2.0)


def group_by_patient(
    series: NormalizedSeries,
) -> Dict[str, List[MarkerObservation]]:
    """Group normalized observations by the transient in-request patient key."""
    grouped: Dict[str, List[MarkerObservation]] = {}
    for obs in series.observations:
        grouped.setdefault(str(obs.patient_key), []).append(obs)
    for key in grouped:
        grouped[key].sort(key=lambda o: o.elapsed_day)
    return grouped
