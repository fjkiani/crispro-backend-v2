"""Frozen empirical reference CDF for the prostate PSA decline rate.

This module loads and evaluates the frozen VENICE reference distribution of
``k_day`` used to map a prospective decline rate onto the scale the locked
external Cox model was fitted on. Standard library only.

WHY THE CONVENTION MATTERS
--------------------------
The locked model did **not** use the naive empirical CDF ``i/n``. It used the
within-trial inverse-normal **midrank**::

    z_rank = Phi^-1((average_rank(k) - 0.5) / n)

so the reference CDF must satisfy ``F(k_i) = (rank_i - 0.5)/n`` at every
reference value. The closed form used here, for a query ``k`` with
``L = #{k_i < k}`` and ``E = #{k_i == k}``::

    F(k) = (L + E/2) / n

reduces to ``(rank - 0.5)/n`` when ``E == 1`` and reproduces the frozen midrank
for any tie multiplicity. Using ``i/n`` instead would place ``z_rank = +inf`` at
the reference maximum and would be numerically inconsistent with the fitted
coefficient. This is the single most important correctness property of the
artifact and it is asserted by
``tests/unit/test_venice_psa_reference_cdf.py::test_knot_positions_reproduce_frozen_midranks``.

BOUNDS
------
Because the lowest knot carries ``0.5/n`` and the highest carries
``(n - 0.5)/n``, the CDF never returns 0 and never returns 1. The epsilon clamp
applied downstream is therefore defensive only; a test asserts
``epsilon < 0.5/n`` so it can never bind on a real CDF output.

The frozen artifact is a de-identified derived object: sorted decline-rate knots
with their frozen plotting positions. It carries no patient identifier, no
sample identifier, no date, no visit, no covariate, no outcome and no join key.
"""
from __future__ import annotations

import hashlib
import json
import os
from bisect import bisect_left
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple

from api.services.tumor_marker_kinetics.models import PrognosticIneligibilityReason

# ---------------------------------------------------------------------------
# Artifact identity (pinned)
# ---------------------------------------------------------------------------
ARTIFACT_TYPE = "FROZEN_EMPIRICAL_REFERENCE_CDF"
ARTIFACT_FILENAME = "venice_psa_k_day_reference_cdf_v1.json"
ARTIFACT_VERSION = "v1"
SUPPORTED_ARTIFACT_VERSIONS: frozenset = frozenset({"v1"})

#: SHA-256 of the canonical artifact payload (the artifact's own
#: ``content_sha256`` field, which excludes ``content_sha256`` and
#: ``generated_utc`` from the hashed region so the digest is time-invariant).
VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256 = (
    "a1acb23232c13a4089f6eb78a426292816864b2345e4651ccf01eaa7abd9d51f"
)

#: SHA-256 of the artifact file exactly as committed, including
#: ``generated_utc``. Byte-level integrity pin.
VENICE_PSA_REFERENCE_CDF_FILE_SHA256 = (
    "2302bfaba3acdb48dbcc731406cded140ce68169fb922ae516215bc8e80e62da"
)

#: Expected reference denominator. A different value means a different
#: population and must fail closed rather than silently rescale percentiles.
EXPECTED_N_REFERENCE = 446
EXPECTED_N_EVENTS_REFERENCE = 296

#: Defensive clamp only. See module docstring: the CDF is already bounded by
#: ``[0.5/n, (n - 0.5)/n]`` so this can never bind on a real CDF output.
DEFAULT_EPSILON = 1e-12

DATA_DIRNAME = "data"


def artifact_path() -> str:
    """Absolute path of the committed frozen artifact."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), DATA_DIRNAME, ARTIFACT_FILENAME)


# ---------------------------------------------------------------------------
# Canonical serialization (single source of truth for the generator and tests)
# ---------------------------------------------------------------------------
#: Fields excluded from the hashed region so that ``content_sha256`` is invariant
#: to when the artifact was generated. Byte-level reproducibility is proven
#: separately by generating twice with the same pinned ``generated_utc``.
UNHASHED_FIELDS: Tuple[str, ...] = ("content_sha256", "generated_utc")


def canonical_json_bytes(payload: Mapping[str, Any]) -> bytes:
    """Deterministic UTF-8 JSON bytes: sorted keys, no whitespace, LF-terminated.

    Python's ``float.__repr__`` emits the shortest string that round-trips
    exactly, so no precision is lost and no platform-dependent formatting is
    introduced.
    """
    return (
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        + "\n"
    ).encode("utf-8")


def content_digest(payload: Mapping[str, Any]) -> str:
    """SHA-256 over the canonical payload with ``UNHASHED_FIELDS`` removed."""
    hashed = {k: v for k, v in payload.items() if k not in UNHASHED_FIELDS}
    return hashlib.sha256(canonical_json_bytes(hashed)).hexdigest()


def file_digest(raw: bytes) -> str:
    """SHA-256 over exact file bytes."""
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class ReferenceCDFError(RuntimeError):
    """Raised when the frozen reference distribution cannot be trusted.

    Always carries a typed ``PrognosticIneligibilityReason`` so the caller can
    fail closed with a reason instead of substituting a default percentile.
    """

    def __init__(self, reason: PrognosticIneligibilityReason, detail: str) -> None:
        super().__init__(f"{reason.value}: {detail}")
        self.reason = reason
        self.detail = detail


# ---------------------------------------------------------------------------
# Evaluation result
# ---------------------------------------------------------------------------
AT_KNOT = "AT_KNOT"
INTERPOLATED = "INTERPOLATED"
EXTRAPOLATED_BELOW = "EXTRAPOLATED_BELOW"
EXTRAPOLATED_ABOVE = "EXTRAPOLATED_ABOVE"


@dataclass(frozen=True)
class PercentileResult:
    percentile: float
    mode: str


# ---------------------------------------------------------------------------
# The frozen CDF
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ReferenceCDF:
    """Immutable frozen empirical reference CDF."""

    artifact_type: str
    artifact_version: str
    marker_id: str
    axis_id: str
    trial: str
    n_reference: int
    n_events_reference: int
    rate_unit: str
    knots: Tuple[float, ...]
    plotting_positions: Tuple[float, ...]
    epsilon: float
    percentile_bounds: Tuple[float, float]
    validated_population_scope: str
    content_sha256: str
    payload: Mapping[str, Any]

    # -- construction -----------------------------------------------------
    @classmethod
    def from_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        expected_content_sha256: Optional[str] = VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256,
        expected_n_reference: Optional[int] = EXPECTED_N_REFERENCE,
    ) -> "ReferenceCDF":
        version = payload.get("artifact_version")
        if version not in SUPPORTED_ARTIFACT_VERSIONS:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_VERSION_UNSUPPORTED,
                f"artifact_version {version!r} is not in {sorted(SUPPORTED_ARTIFACT_VERSIONS)}",
            )
        if payload.get("artifact_type") != ARTIFACT_TYPE:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_VERSION_UNSUPPORTED,
                f"artifact_type {payload.get('artifact_type')!r} is not {ARTIFACT_TYPE!r}",
            )

        recorded = payload.get("content_sha256")
        recomputed = content_digest(payload)
        if recorded != recomputed:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH,
                f"recorded content_sha256 {recorded!r} != recomputed {recomputed!r}",
            )
        if expected_content_sha256 is not None and recomputed != expected_content_sha256:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH,
                f"content_sha256 {recomputed!r} != pinned {expected_content_sha256!r}",
            )

        n_reference = payload.get("n_reference")
        if not isinstance(n_reference, int) or n_reference < 2:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                f"n_reference {n_reference!r} is not a usable integer",
            )
        if expected_n_reference is not None and n_reference != expected_n_reference:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH,
                f"n_reference {n_reference} != expected {expected_n_reference}; "
                "a different reference population must not be used silently",
            )

        knots = tuple(float(v) for v in payload.get("knots", ()))
        positions = tuple(float(v) for v in payload.get("knot_plotting_positions", ()))
        cls._validate_grid(knots, positions, n_reference)

        epsilon = float(payload.get("epsilon", DEFAULT_EPSILON))
        if not (0.0 < epsilon < 0.5 / n_reference):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                f"epsilon {epsilon!r} must be positive and strictly below "
                f"0.5/n = {0.5 / n_reference!r} so it cannot bind on a CDF output",
            )

        bounds = payload.get("percentile_bounds")
        if (
            not isinstance(bounds, (list, tuple))
            or len(bounds) != 2
            or float(bounds[0]) != positions[0]
            or float(bounds[1]) != positions[-1]
        ):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                f"percentile_bounds {bounds!r} disagree with the knot grid",
            )

        return cls(
            artifact_type=str(payload["artifact_type"]),
            artifact_version=str(version),
            marker_id=str(payload.get("marker_id", "")),
            axis_id=str(payload.get("axis_id", "")),
            trial=str(payload.get("trial", "")),
            n_reference=n_reference,
            n_events_reference=int(payload.get("n_events_reference", -1)),
            rate_unit=str(payload.get("rate_unit", "")),
            knots=knots,
            plotting_positions=positions,
            epsilon=epsilon,
            percentile_bounds=(positions[0], positions[-1]),
            validated_population_scope=str(payload.get("validated_population_scope", "")),
            content_sha256=str(recomputed),
            payload=dict(payload),
        )

    @staticmethod
    def _validate_grid(
        knots: Tuple[float, ...], positions: Tuple[float, ...], n_reference: int
    ) -> None:
        if len(knots) < 2 or len(knots) != len(positions):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                f"knot grid is unusable: {len(knots)} knots, {len(positions)} positions",
            )
        if len(knots) > n_reference:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                f"{len(knots)} knots exceed n_reference {n_reference}",
            )
        for index in range(len(knots)):
            k = knots[index]
            p = positions[index]
            if k != k or k in (float("inf"), float("-inf")) or k <= 0.0:
                raise ReferenceCDFError(
                    PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                    f"knot[{index}] = {k!r} is not a finite positive rate",
                )
            if not (0.0 < p < 1.0):
                raise ReferenceCDFError(
                    PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                    f"plotting_positions[{index}] = {p!r} is not strictly inside (0, 1)",
                )
            if index and not (knots[index - 1] < k and positions[index - 1] < p):
                raise ReferenceCDFError(
                    PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
                    "knots and plotting positions must both be strictly increasing "
                    f"(violated at index {index})",
                )

    # -- evaluation -------------------------------------------------------
    def evaluate(self, k_day: Any) -> PercentileResult:
        """Map a prospective ``k_day`` onto the frozen reference percentile.

        Fails closed on a nonfinite or nonpositive rate. Never returns 0 or 1.
        The prospective value is mapped **against** the frozen distribution; it
        is never added to it.
        """
        try:
            rate = float(k_day)
        except (TypeError, ValueError):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.INVALID_MARKER_VALUE,
                f"k_day {k_day!r} is not numeric",
            ) from None
        if rate != rate or rate in (float("inf"), float("-inf")):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.INVALID_MARKER_VALUE,
                f"k_day {k_day!r} is not finite",
            )
        if rate <= 0.0:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.NONPOSITIVE_DECLINE_RATE,
                f"k_day {rate!r} is not a positive decline rate; the validated "
                "population is restricted to positive estimable decline",
            )

        knots = self.knots
        positions = self.plotting_positions
        index = bisect_left(knots, rate)
        if index == 0:
            mode = AT_KNOT if rate == knots[0] else EXTRAPOLATED_BELOW
            result = positions[0]
        elif index >= len(knots):
            mode = EXTRAPOLATED_ABOVE
            result = positions[-1]
        elif knots[index] == rate:
            mode = AT_KNOT
            result = positions[index]
        else:
            lo_k, hi_k = knots[index - 1], knots[index]
            lo_p, hi_p = positions[index - 1], positions[index]
            mode = INTERPOLATED
            result = lo_p + (hi_p - lo_p) * ((rate - lo_k) / (hi_k - lo_k))

        if result != result or not (0.0 < result < 1.0):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.INVALID_CDF_OUTPUT,
                f"reference CDF produced {result!r} for k_day {rate!r}",
            )
        lower, upper = self.percentile_bounds
        if not (lower - 1e-15 <= result <= upper + 1e-15):
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.INVALID_CDF_OUTPUT,
                f"reference CDF output {result!r} escaped bounds {self.percentile_bounds!r}",
            )
        return PercentileResult(percentile=result, mode=mode)

    def percentile(self, k_day: Any) -> float:
        return self.evaluate(k_day).percentile

    # -- introspection ----------------------------------------------------
    @property
    def reference_median(self) -> float:
        """Median of the reference rates, reconstructed from the knot grid.

        For an even ``n`` with no ties this is the midpoint of the two central
        knots, which the linear interpolation maps to a percentile of exactly
        0.5 and therefore ``z_rank = 0``.
        """
        n = len(self.knots)
        if n % 2:
            return self.knots[n // 2]
        return 0.5 * (self.knots[n // 2 - 1] + self.knots[n // 2])

    def knot_at_percentile(self, target: float) -> float:
        """The knot whose frozen plotting position is closest to ``target``."""
        best = min(
            range(len(self.plotting_positions)),
            key=lambda i: (abs(self.plotting_positions[i] - target), i),
        )
        return self.knots[best]


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
_CACHE: Dict[str, ReferenceCDF] = {}


def load_reference_cdf(
    path: Optional[str] = None,
    *,
    expected_file_sha256: Optional[str] = VENICE_PSA_REFERENCE_CDF_FILE_SHA256,
    expected_content_sha256: Optional[str] = VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256,
    expected_n_reference: Optional[int] = EXPECTED_N_REFERENCE,
    use_cache: bool = True,
) -> ReferenceCDF:
    """Load, verify and return the frozen reference CDF.

    Raises ``ReferenceCDFError`` with a typed reason on a missing file, a
    checksum mismatch, an unsupported version or an unusable grid. Never returns
    a partially validated object and never falls back to a default distribution.
    """
    resolved = path or artifact_path()
    cache_key = f"{resolved}|{expected_file_sha256}|{expected_content_sha256}|{expected_n_reference}"
    if use_cache and cache_key in _CACHE:
        return _CACHE[cache_key]

    try:
        with open(resolved, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        raise ReferenceCDFError(
            PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
            f"cannot read frozen reference artifact at {resolved}: {exc}",
        ) from None

    if expected_file_sha256 is not None:
        actual = file_digest(raw)
        if actual != expected_file_sha256:
            raise ReferenceCDFError(
                PrognosticIneligibilityReason.REFERENCE_CHECKSUM_MISMATCH,
                f"artifact file sha256 {actual!r} != pinned {expected_file_sha256!r}",
            )

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReferenceCDFError(
            PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
            f"frozen reference artifact at {resolved} is not valid JSON: {exc}",
        ) from None
    if not isinstance(payload, dict):
        raise ReferenceCDFError(
            PrognosticIneligibilityReason.REFERENCE_ARTIFACT_MISSING,
            "frozen reference artifact is not a JSON object",
        )

    cdf = ReferenceCDF.from_payload(
        payload,
        expected_content_sha256=expected_content_sha256,
        expected_n_reference=expected_n_reference,
    )
    if use_cache:
        _CACHE[cache_key] = cdf
    return cdf


def build_plotting_positions(sorted_rates: List[float]) -> Tuple[List[float], List[float]]:
    """Collapse sorted rates into knots with frozen midrank plotting positions.

    ``F(k) = (L + E/2)/n`` with ``L = #{k_i < k}`` and ``E = #{k_i == k}``. For a
    distinct value at 1-indexed rank ``r`` this is exactly ``(r - 0.5)/n``, the
    transformation the locked Cox model was fitted on.

    Shared by the generator and by the tests, so the artifact and the runtime
    agree by construction rather than by convention.
    """
    n = len(sorted_rates)
    if n < 2:
        raise ValueError("at least two reference rates are required")
    for index in range(1, n):
        if sorted_rates[index] < sorted_rates[index - 1]:
            raise ValueError("reference rates must be sorted ascending")
    knots: List[float] = []
    positions: List[float] = []
    index = 0
    while index < n:
        value = sorted_rates[index]
        below = index
        multiplicity = 1
        while index + multiplicity < n and sorted_rates[index + multiplicity] == value:
            multiplicity += 1
        knots.append(value)
        positions.append((below + multiplicity / 2.0) / n)
        index += multiplicity
    return knots, positions
