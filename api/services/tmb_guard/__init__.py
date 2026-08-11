"""TMB plausibility guard and assay provenance resolution.

Both modules are pure and deterministic: no I/O, no randomness, no clock, no
global state. Thresholds are justified against the cohort files committed in
biomarker_enriched_cohorts/data, not against an assumed impossibility bound.
"""
from .tmb_normalize import (  # noqa: F401
    cap_biological_tmb,
    PHYSICAL_CEILING_MUT_PER_MB,
    PLAUSIBLE_MAX_MUT_PER_MB,
    ULTRAMUTATED_MIN_MUT_PER_MB,
    HYPERMUTATED_MIN_MUT_PER_MB,
)
from .assay_provenance import (  # noqa: F401
    resolve_assay_provenance,
    GUARDANT_RE,
)

__all__ = [
    "cap_biological_tmb",
    "resolve_assay_provenance",
    "GUARDANT_RE",
    "PHYSICAL_CEILING_MUT_PER_MB",
    "PLAUSIBLE_MAX_MUT_PER_MB",
    "ULTRAMUTATED_MIN_MUT_PER_MB",
    "HYPERMUTATED_MIN_MUT_PER_MB",
]
