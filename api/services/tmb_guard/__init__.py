"""TMB plausibility guard, versioned assay product contracts, and assay
provenance resolution.

All three modules are pure and deterministic: no I/O, no randomness, no clock,
no global mutable state. Thresholds are justified against the cohort files
committed in biomarker_enriched_cohorts/data, not against an assumed
impossibility bound.

Layering:

    product_contracts   facts about an assay product+version. No inference.
    assay_provenance    resolves a record to at most one contract row, or to
                        an explicit UNRESOLVED with requires_adjudication.
    tmb_normalize       classifies a numeric TMB against physical and
                        plausibility bounds. Knows nothing about vendors.

Nothing in this package guesses a capability it cannot source. reports_tmb is
tri-state (True / False / None=UNRESOLVED) precisely so that "plasma assay"
never implies "reports TMB".
"""
from .tmb_normalize import (  # noqa: F401
    cap_biological_tmb,
    validate_panel_size_mb,
    PHYSICAL_CEILING_MUT_PER_MB,
    PLAUSIBLE_MAX_MUT_PER_MB,
    ULTRAMUTATED_MIN_MUT_PER_MB,
    HYPERMUTATED_MIN_MUT_PER_MB,
    FLAG_OVERFLOW_EXCLUDED,
    FLAG_OVERFLOW_ADJUDICATION,
    FLAG_PANEL_INVALID,
)
from .assay_provenance import (  # noqa: F401
    resolve_assay_provenance,
    GUARDANT_RE,
    VERDICT_AGREE,
    VERDICT_CONTRADICTION,
    VERDICT_METADATA_ABSENT,
    VERDICT_NOT_GUARDANT,
    VERDICT_METADATA_TYPE_INVALID,
    VERDICT_PRODUCT_UNRESOLVED,
    REPORTS_TMB_YES,
    REPORTS_TMB_NO,
    REPORTS_TMB_UNRESOLVED,
)
from .product_contracts import (  # noqa: F401
    ProductContract,
    CONTRACTS,
    SPECIMEN_PLASMA,
    SPECIMEN_TISSUE,
    SPECIMEN_UNRESOLVED,
    MEASURAND_PLASMA,
    MEASURAND_TISSUE,
    MEASURAND_NONE,
    MEASURAND_UNRESOLVED,
    VERSION_AMBIGUOUS,
    normalize_assay_name,
    match_contract_by_name,
    get_contract,
    contract_to_dict,
)

__all__ = [
    # guard
    "cap_biological_tmb",
    "validate_panel_size_mb",
    "PHYSICAL_CEILING_MUT_PER_MB",
    "PLAUSIBLE_MAX_MUT_PER_MB",
    "ULTRAMUTATED_MIN_MUT_PER_MB",
    "HYPERMUTATED_MIN_MUT_PER_MB",
    "FLAG_OVERFLOW_EXCLUDED",
    "FLAG_OVERFLOW_ADJUDICATION",
    "FLAG_PANEL_INVALID",
    # provenance
    "resolve_assay_provenance",
    "GUARDANT_RE",
    "VERDICT_AGREE",
    "VERDICT_CONTRADICTION",
    "VERDICT_METADATA_ABSENT",
    "VERDICT_NOT_GUARDANT",
    "VERDICT_METADATA_TYPE_INVALID",
    "VERDICT_PRODUCT_UNRESOLVED",
    "REPORTS_TMB_YES",
    "REPORTS_TMB_NO",
    "REPORTS_TMB_UNRESOLVED",
    # contracts
    "ProductContract",
    "CONTRACTS",
    "SPECIMEN_PLASMA",
    "SPECIMEN_TISSUE",
    "SPECIMEN_UNRESOLVED",
    "MEASURAND_PLASMA",
    "MEASURAND_TISSUE",
    "MEASURAND_NONE",
    "MEASURAND_UNRESOLVED",
    "VERSION_AMBIGUOUS",
    "normalize_assay_name",
    "match_contract_by_name",
    "get_contract",
    "contract_to_dict",
]
