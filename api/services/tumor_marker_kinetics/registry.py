"""Marker and axis registries for the universal tumor-marker kinetics engine.

Two registries live here:

1. ``MARKERS`` — the canonical serum tumor markers. Alias sets are **disjoint by
   construction** and that invariant is asserted at import time. CA 27-29 is a
   separate marker from CA 15-3, and SCLC NSE / ProGRP are separate markers from
   NSCLC CYFRA 21-1. Aliasing them together would silently merge distinct
   analytes with different assays, units and reference ranges.

2. ``AXIS_CONTRACTS`` — the four registered Therapy-Fit kinetics axes with their
   evidence-safe maturity states. Every numeric statement carried here is copied
   verbatim from a frozen, SHA-256-pinned evidence receipt in ``fjkiani/Brenus``
   at ``clinical_validation/universal_kinetics/receipts/``.

Nothing in this module computes or stores a calibrated score. Nothing here reads
a file or opens a network connection.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from api.services.tumor_marker_kinetics.models import (
    ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES,
    PROGNOSTIC_INDEX_AXIS_STATUSES,
    PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    TREATMENT_PREDICTIVE_AXIS_STATUSES,
    AxisContract,
    AxisStatus,
    EvidenceReceiptRef,
)

#: Capability separation, re-exported here so the registry is the single place a
#: caller has to look. ``PROGNOSTIC_INDEX_AXIS_STATUSES`` authorizes a RELATIVE
#: prognostic index only. The other two sets are empty and no code path adds to
#: them: nothing in this release is absolute-risk calibrated and nothing is
#: treatment-predictive.
__all_capability_sets__ = (
    "PROGNOSTIC_INDEX_AXIS_STATUSES",
    "ABSOLUTE_RISK_CALIBRATED_AXIS_STATUSES",
    "TREATMENT_PREDICTIVE_AXIS_STATUSES",
)

EVIDENCE_REPOSITORY = "fjkiani/Brenus"
EVIDENCE_DIR = "clinical_validation/universal_kinetics/receipts"


def _receipt(receipt_id: str, sha256: str, filename: str) -> EvidenceReceiptRef:
    return EvidenceReceiptRef(
        receipt_id=receipt_id,
        sha256=sha256,
        repository=EVIDENCE_REPOSITORY,
        path=f"{EVIDENCE_DIR}/{filename}",
    )


# ---------------------------------------------------------------------------
# Frozen evidence receipts (SHA-256 pinned)
# ---------------------------------------------------------------------------
AXIS_EVIDENCE_STATE_RECEIPT = _receipt(
    "zeta_core_v4_axis_evidence_state_v1",
    "c538e5408b25c3935fa6d93745e86514a1d69fc5ed93e7e95526998fec21a286",
    "zeta_core_v4_axis_evidence_state_v1.json",
)
CRC_ADAM_RECEIPT = _receipt(
    "crc_cea_adam_landmark_validation",
    "7869ec5bb91c8100e6a60236f9ea23b553947e8f70e0539e62e52e8610d532e0",
    "crc_cea_adam_landmark_validation.json",
)
CRC_LEGACY_OLS_RECEIPT = _receipt(
    "crc_cea_legacy_ols_landmark_validation",
    "f5cfa3606c36c65266b215dc84d063235d6b9fb1ff044f471b2e640698708dbc",
    "crc_cea_legacy_ols_landmark_validation.json",
)
CRC_RECONSTRUCTION_RECEIPT = _receipt(
    "crc_legacy_reconstruction",
    "42c84c40c1e75bd8ff5fc2e8f7c9614657c4d19872c4c4157ae5988ec00e39aa",
    "crc_legacy_reconstruction.json",
)
PROSTATE_COX_ANCHOR_RECEIPT = _receipt(
    "prostate_cox_anchor_verification",
    "c3f6380f70460bc7d266cc93ae6029231d86a3532c007162f33831f0b0e1d721",
    "prostate_cox_anchor_verification.json",
)
PROSTATE_FITTER_BRIDGE_RECEIPT = _receipt(
    "prostate_universal_fitter_bridge",
    "111c33a3634890727d81d38a532eea2b78313377184ac5c7904dfbf96aed5eac",
    "prostate_universal_fitter_bridge.json",
)
FROZEN_PROSTATE_COX_RECEIPT = EvidenceReceiptRef(
    receipt_id="kelim_multicohort_rank_cox",
    sha256="21f3a2674368b4d95e3d1e283466fb511fa87bcb4be12354383f6b23d248e9c2",
    repository=EVIDENCE_REPOSITORY,
    # Verified against the Brenus evidence branch: this frozen upstream Cox
    # receipt lives outside EVIDENCE_DIR, under the KELIM validation folder.
    path="clinical_validation/kelim/kelim_multicohort_rank_cox.json",
)

#: Every receipt this service pins, with the exact repository-relative path it
#: must resolve to. Path resolution is verified out-of-band against a Brenus
#: checkout; this tuple is the in-repo lock that makes a silent path edit fail
#: a test rather than break the chain of custody at audit time.
PINNED_RECEIPT_PATHS: tuple[tuple[str, str], ...] = (
    (
        "zeta_core_v4_axis_evidence_state_v1",
        f"{EVIDENCE_DIR}/zeta_core_v4_axis_evidence_state_v1.json",
    ),
    (
        "crc_cea_adam_landmark_validation",
        f"{EVIDENCE_DIR}/crc_cea_adam_landmark_validation.json",
    ),
    (
        "crc_cea_legacy_ols_landmark_validation",
        f"{EVIDENCE_DIR}/crc_cea_legacy_ols_landmark_validation.json",
    ),
    (
        "crc_legacy_reconstruction",
        f"{EVIDENCE_DIR}/crc_legacy_reconstruction.json",
    ),
    (
        "prostate_cox_anchor_verification",
        f"{EVIDENCE_DIR}/prostate_cox_anchor_verification.json",
    ),
    (
        "prostate_universal_fitter_bridge",
        f"{EVIDENCE_DIR}/prostate_universal_fitter_bridge.json",
    ),
    (
        "kelim_multicohort_rank_cox",
        "clinical_validation/kelim/kelim_multicohort_rank_cox.json",
    ),
)


# ---------------------------------------------------------------------------
# Marker registry
# ---------------------------------------------------------------------------
def normalize_label(value: Any) -> str:
    """Uppercase and keep only alphanumerics. ``None`` maps to ``""``."""
    if value is None:
        return ""
    return "".join(ch for ch in str(value).upper() if ch.isalnum())


def normalize_unit(value: Any) -> str:
    """Uppercase, strip spaces, and fold the micro sign onto ``U``."""
    if value is None:
        return ""
    text = str(value)
    if text.strip().lower() == "nan":
        return ""
    return (
        text.upper()
        .replace(" ", "")
        .replace("\u00b5", "U")  # MICRO SIGN
        .replace("\u03bc", "U")  # GREEK SMALL LETTER MU
        .replace("\u039c", "U")  # GREEK CAPITAL LETTER MU
    )


@dataclass(frozen=True)
class MarkerDefinition:
    marker_id: str
    indication: str
    code_aliases: Tuple[str, ...]
    name_aliases: Tuple[str, ...]
    accepted_units: Tuple[str, ...]

    @property
    def normalized_aliases(self) -> frozenset:
        return frozenset(
            normalize_label(a) for a in (self.code_aliases + self.name_aliases)
        )

    @property
    def normalized_units(self) -> frozenset:
        return frozenset(normalize_unit(u) for u in self.accepted_units)


MARKERS: Tuple[MarkerDefinition, ...] = (
    MarkerDefinition(
        "CEA",
        "colorectal",
        ("CEA",),
        ("CARCINOEMBRYONICANTIGEN",),
        ("UG/L", "NG/ML"),
    ),
    MarkerDefinition(
        "PSA",
        "prostate",
        ("PSA", "TPSA"),
        ("PROSTATESPECIFICANTIGEN", "TOTALPROSTATESPECIFICANTIGEN"),
        ("NG/ML", "UG/L"),
    ),
    MarkerDefinition(
        "CA15_3",
        "breast",
        ("CA153", "CA15-3", "CA15.3"),
        ("CANCERANTIGEN153", "CARBOHYDRATEANTIGEN153"),
        ("U/ML", "KU/L"),
    ),
    MarkerDefinition(
        "CA27_29",
        "breast",
        ("CA2729", "CA27-29", "CA27.29"),
        ("CANCERANTIGEN2729", "CARBOHYDRATEANTIGEN2729"),
        ("U/ML", "KU/L"),
    ),
    MarkerDefinition(
        "CYFRA21_1",
        "lung_nsclc",
        ("CYFRA", "CYFRA211", "CYFRA21-1", "CYFRA21.1"),
        ("CYFRA211", "CYTOKERATIN19FRAGMENT"),
        ("NG/ML", "UG/L"),
    ),
    MarkerDefinition(
        "NSE",
        "lung_sclc",
        ("NSE",),
        ("NEURONSPECIFICENOLASE",),
        ("NG/ML", "UG/L"),
    ),
    MarkerDefinition(
        "PROGRP",
        "lung_sclc",
        ("PROGRP", "PRO-GRP"),
        ("PROGASTRINRELEASINGPEPTIDE",),
        ("PG/ML", "NG/L"),
    ),
)

MARKER_BY_ID: Dict[str, MarkerDefinition] = {m.marker_id: m for m in MARKERS}

#: Marker pairs that must never be merged, aliased, or pooled.
DISJOINT_MARKER_ASSERTIONS: Tuple[Tuple[str, str], ...] = (
    ("CA15_3", "CA27_29"),
    ("CYFRA21_1", "NSE"),
    ("CYFRA21_1", "PROGRP"),
    ("NSE", "PROGRP"),
)


def _assert_disjoint_alias_sets() -> None:
    seen: Dict[str, str] = {}
    for marker in MARKERS:
        for alias in marker.normalized_aliases:
            owner = seen.get(alias)
            if owner is not None and owner != marker.marker_id:
                raise ValueError(
                    f"alias {alias!r} is claimed by both {owner} and {marker.marker_id}; "
                    "marker alias sets must stay disjoint"
                )
            seen[alias] = marker.marker_id
    for left, right in DISJOINT_MARKER_ASSERTIONS:
        overlap = MARKER_BY_ID[left].normalized_aliases & MARKER_BY_ID[right].normalized_aliases
        if overlap:
            raise ValueError(f"{left} and {right} must not share aliases: {sorted(overlap)}")


_assert_disjoint_alias_sets()


def resolve_marker(analyte_label: Any) -> Optional[MarkerDefinition]:
    """Resolve a raw analyte label to a marker by exact normalized alias match.

    Substring matching is deliberately NOT used: ``"CA125"`` must not resolve to
    ``CA15_3``, and ``"NSE"`` must not be reached from ``"CYFRA/NSE PANEL"``.
    """
    key = normalize_label(analyte_label)
    if not key:
        return None
    for marker in MARKERS:
        if key in marker.normalized_aliases:
            return marker
    return None


# ---------------------------------------------------------------------------
# Axis contracts
# ---------------------------------------------------------------------------
CRC_AXIS = AxisContract(
    axis_id="CRC_CEA_KINETICS",
    label="Colorectal CEA Kinetics Therapy-Fit",
    tumor="colorectal",
    marker_id="CEA",
    status=AxisStatus.MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED,
    reason=(
        "The CEA first-order early-decline rate replicates as a landmark prognostic "
        "association across independent colorectal comparator arms, but the frozen "
        "response-calibration gate FAILS. A prognostic association is not a "
        "calibrated response probability, so no numeric score is emitted."
    ),
    released_outputs=("k_day", "fit_qc"),
    definition_needed=(
        "A pre-registered calibration of the CEA early-decline rate to a decision "
        "endpoint, clearing the frozen gate (AUROC >= 0.70, CI lower > 0.60, "
        "calibration slope 0.8-1.2, ECE <= 0.10) on a held-out cohort."
    ),
    data_needed=(
        "A frozen external holdout with matched response labels and the archived "
        "modeling frame, so calibration is reproducible rather than "
        "artifact-verified only."
    ),
    status_derivation=(
        "Composite of (a) the frozen CRC response-calibration gate, which FAILS and "
        "remains NOT_YET_CALIBRATED, and (b) replicated landmark prognostic "
        "associations in legacy trials 263 and 264, their trial-stratified pool, and "
        "the fixed-effect meta-analysis. A prognostic association is not a calibrated "
        "response probability and confers no clinical utility claim."
    ),
    evidence_receipts=(
        AXIS_EVIDENCE_STATE_RECEIPT,
        CRC_LEGACY_OLS_RECEIPT,
        CRC_ADAM_RECEIPT,
        CRC_RECONSTRUCTION_RECEIPT,
    ),
    extra={
        "response_calibration_gate_status": "NOT_YET_CALIBRATED",
        "response_calibration_gate_pass": False,
        "claim_boundary": (
            "Fit and QC outputs only; no numeric CRC score or response probability."
        ),
        "implementation_state": "VALIDATION_FIT_QC_ONLY",
        "qualified_longitudinal_cohorts": [
            "Colorec_Amgen_2004_310",
            "Colorec_Amgen_2005_262",
            "Colorec_Amgen_2006_263",
            "Colorec_Amgen_2006_264",
            "Colorec_Amgen_2006_309",
        ],
        "qualification_counts_are_endpoint_filtered": False,
        "landmark_prognostic_association": {
            "endpoint": "PFS",
            "design": "day-154 landmark, control/comparator arms only",
            "effect_scale": "per within-trial inverse-normal midrank unit of k_day",
            "landmark_day": 154.0,
            "source_measurement_cutoff_week": 20.0,
            "trial_263": {
                "HR": 0.8094642143577957,
                "ci_low": 0.6648403951063457,
                "ci_high": 0.9855482897080503,
                "p": 0.03529807455891434,
            },
            "trial_264": {
                "HR": 0.8512995640017005,
                "ci_low": 0.7386135796049402,
                "ci_high": 0.9811773946223803,
                "p": 0.026265717527340544,
            },
            "pooled_trial_stratified": {
                "HR": 0.8713238031524584,
                "ci_low": 0.794479477080306,
                "ci_high": 0.9556007321046551,
                "p": 0.0034549415967748197,
            },
            "fixed_effect_meta": {
                "HR": 0.8367420901402063,
                "ci_low": 0.7457280174124481,
                "ci_high": 0.9388641824690467,
                "p": 0.002415490556634957,
                "I2_pct": 0.0,
                "trials": ["263", "264"],
            },
            "trial_262_model_status": "MODEL_NOT_IDENTIFIABLE_CONSTANT_COVARIATE",
            "ecog_harmonization": (
                "Binary ECOG>=2; trial 264 released only grouped 0-or-1 versus 2"
            ),
        },
        "legacy_two_point_mode": {
            "separate_from_primary_model": True,
            "rate_unit": "week^-1",
            "note": (
                "The legacy CRC two-point landmark rate is reported in week^-1 and is "
                "deliberately not named k_day; it must not be pooled with the "
                ">=3-observation day-scale OLS estimate."
            ),
        },
    },
)

PROSTATE_AXIS = AxisContract(
    axis_id="PROSTATE_PSA_KINETICS",
    label="Prostate PSA Kinetics Therapy-Fit",
    tumor="prostate",
    marker_id="PSA",
    status=AxisStatus.EXTERNALLY_OS_ASSOCIATED,
    reason=(
        "The first-order PSA decline rate is independently associated with overall "
        "survival in an external cohort among week-15 landmark survivors with a "
        "positive, estimable k_day. This is an association, not a calibrated "
        "survival probability, and the A1-RSE precision gate failed."
    ),
    released_outputs=PROSTATE_PROGNOSTIC_RELEASED_OUTPUTS,
    definition_needed=(
        "A calibrated mapping from k_day to an absolute survival probability with a "
        "pre-registered gate, plus clearance of the A1-RSE precision requirement."
    ),
    data_needed=(
        "Additional released prostate cohorts carrying ECOG/WHO/Karnofsky performance "
        "status so the locked Cox model is estimable beyond TAX327 and VENICE."
    ),
    label_qualifiers=(
        "prostate PSA early-decline proxy",
        "week-15 landmark population",
        "not a calibrated survival probability",
        "A1-RSE precision gate failed: 66.5% vs 80%",
    ),
    status_derivation=(
        "Independently replicated external association between the first-order PSA "
        "decline rate and overall survival among week-15 landmark survivors with a "
        "positive, estimable k_day. This is an association, not calibration, not "
        "treatment-effect prediction, and not production readiness."
    ),
    evidence_receipts=(
        AXIS_EVIDENCE_STATE_RECEIPT,
        PROSTATE_COX_ANCHOR_RECEIPT,
        PROSTATE_FITTER_BRIDGE_RECEIPT,
        FROZEN_PROSTATE_COX_RECEIPT,
    ),
    extra={
        "claim_boundary": (
            "Raw k_day and fit QC only, under an externally OS-associated label. "
            "No calibrated survival probability and no Therapy-Fit score."
        ),
        "implementation_state": "OS_ANCHORED_EARLY_DECLINE_PROXY",
        "external_os_association": {
            "external_validation_cohort": "VENICE",
            "effect_scale": "per within-trial inverse-normal midrank unit of k_day",
            "cohort_counts": {
                "TAX327": {"n": 166, "events": 77},
                "VENICE": {"n": 446, "events": 296},
            },
            "external_only_z_rank": {
                "HR": 0.8413191567940249,
                "ci_low": 0.7527094614749995,
                "ci_high": 0.9403600722668988,
                "p": 0.0023430274966805002,
            },
            "discovery_and_external_trial_stratified_z_rank": {
                "HR": 0.8416982786956889,
                "ci_low": 0.761988399637044,
                "ci_high": 0.929746427500396,
                "p": 0.0006863292321327803,
            },
            "fixed_effect_meta_z_rank": {
                "HR": 0.8449434943250309,
                "ci_low": 0.7642179916655005,
                "ci_high": 0.9341961539616327,
                "p": 0.0010068221701408009,
                "I2_pct": 0.0,
                "trials": ["TAX327", "VENICE"],
            },
        },
        "precision_gate": {
            "gate": "A1-RSE",
            "requirement_pct": 80.0,
            "observed_pct": 66.5,
            "passed": False,
            "frozen_boundary_statement": "FAILED at 66.5% with RSE<0.5; unchanged",
        },
        "eligibility_scope": [
            "positive estimable k_day",
            "survived through the week-15 landmark",
            "complete age and ECOG covariates",
            "TAX327 and VENICE OS anchor",
        ],
        "excluded_from_confirmatory_cox": {
            "TROPIC": "Released cohort lacks ECOG required by the locked Cox model."
        },
        "qualified_longitudinal_cohorts": [
            "Prostat_Sanofi_2007_79",
            "Prostat_Sanofi_2007_83",
        ],
        "qualification_counts_are_endpoint_filtered": False,
        "superseded_upstream_promotion": {
            "label": (
                "ALGORITHM-VALIDATED (prostate PSA proxy, OS-anchored, "
                "early-decline population)"
            ),
            "verdict": "ALGORITHM_VALIDATED_PROSTATE_PSA_PROXY_OS_ANCHORED_EARLY_DECLINE",
            "superseded_because": (
                "'ALGORITHM-VALIDATED' overstates an external prognostic association. "
                "It is replaced by EXTERNALLY_OS_ASSOCIATED throughout the contract."
            ),
        },
    },
)

BREAST_AXIS = AxisContract(
    axis_id="BREAST_CA153_KINETICS",
    label="Breast CA 15-3 Kinetics Therapy-Fit",
    tumor="breast",
    marker_id="CA15_3",
    status=AxisStatus.NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER,
    reason=(
        "Neither CA 15-3 nor CA 27-29 was detected as a released longitudinal lab "
        "value in the 17 target breast cohorts, so no kinetics axis can be built "
        "without fabricating data."
    ),
    released_outputs=(),
    definition_needed=(
        "Confirm CA 15-3 as a released longitudinal lab value, then define a "
        "pre-registered early-decline metric with explicit decision thresholds."
    ),
    data_needed=(
        "Breast comparator-arm cohorts carrying longitudinal CA 15-3 with matched "
        "response / PFS / OS endpoints."
    ),
    evidence_receipts=(AXIS_EVIDENCE_STATE_RECEIPT,),
    extra={
        "claim_boundary": "No numerical activation.",
        "implementation_state": "NO_QUALIFYING_RELEASED_DATA",
        "released_inventory_result": (
            "Neither CA15-3 nor CA27-29 was detected in the 17 target breast caslibs."
        ),
        "marker_separation": "CA15-3 and CA27-29 are distinct and must not be pooled.",
        "separate_markers_not_aliased": ["CA15_3", "CA27_29"],
    },
)

LUNG_AXIS = AxisContract(
    axis_id="LUNG_CYFRA_KINETICS",
    label="NSCLC CYFRA 21-1 Kinetics Therapy-Fit",
    tumor="lung_nsclc",
    marker_id="CYFRA21_1",
    status=AxisStatus.NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER,
    reason=(
        "CYFRA 21-1, NSE and ProGRP were not detected as released longitudinal lab "
        "values in the 9 NSCLC and 6 SCLC target cohorts, so no kinetics axis can be "
        "built without fabricating data."
    ),
    released_outputs=(),
    definition_needed=(
        "Confirm CYFRA 21-1 as a released longitudinal NSCLC lab value, then define a "
        "pre-registered early-decline metric with explicit decision thresholds. SCLC "
        "NSE / ProGRP would require their own separate axes."
    ),
    data_needed=(
        "NSCLC comparator-arm cohorts carrying longitudinal CYFRA 21-1 with matched "
        "response / PFS / OS endpoints."
    ),
    evidence_receipts=(AXIS_EVIDENCE_STATE_RECEIPT,),
    extra={
        "claim_boundary": "No numerical activation.",
        "implementation_state": "NO_QUALIFYING_RELEASED_DATA",
        "released_inventory_result": (
            "CYFRA 21-1, NSE, and ProGRP were not detected in the 9 NSCLC and 6 SCLC "
            "target caslibs."
        ),
        "marker_separation": (
            "NSCLC CYFRA 21-1 is distinct from SCLC NSE and ProGRP."
        ),
        "separate_markers_not_aliased": ["CYFRA21_1", "NSE", "PROGRP"],
    },
)

AXIS_CONTRACTS: Dict[str, AxisContract] = {
    axis.axis_id: axis for axis in (CRC_AXIS, PROSTATE_AXIS, BREAST_AXIS, LUNG_AXIS)
}

AXIS_IDS: Tuple[str, ...] = tuple(AXIS_CONTRACTS)

#: Locked expected status per axis. Any drift is a contract violation.
AXIS_STATUS: Dict[str, str] = {
    "CRC_CEA_KINETICS": AxisStatus.MULTITRIAL_PROGNOSTIC_ASSOCIATION_NOT_CALIBRATED.value,
    "PROSTATE_PSA_KINETICS": AxisStatus.EXTERNALLY_OS_ASSOCIATED.value,
    "BREAST_CA153_KINETICS": AxisStatus.NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER.value,
    "LUNG_CYFRA_KINETICS": AxisStatus.NOT_IMPLEMENTED_NO_RELEASED_LONGITUDINAL_MARKER.value,
}

#: Legacy pan-tumor axis IDs kept for backward compatibility. They are NOT the
#: same axes: LDH is a non-specific burden proxy, not CYFRA 21-1, and the generic
#: breast axis never named a specific analyte.
LEGACY_AXIS_SUPERSESSION: Dict[str, Optional[str]] = {
    "LUNG_LDH_KINETICS": "LUNG_CYFRA_KINETICS",
    "BREAST_MARKER_KINETICS": "BREAST_CA153_KINETICS",
}

#: Numeric strings that must never appear in any emitted payload. These were
#: circulated as a CRC headline result but are not supported by any receipt.
PROHIBITED_CLAIM_TOKENS: Tuple[str, ...] = (
    "0.726",
    "2.7e-50",
    "1,554",
    "0.045",
    "PATH B",
)


def axis_contract(axis_id: str) -> AxisContract:
    try:
        return AXIS_CONTRACTS[axis_id]
    except KeyError:
        raise KeyError(f"unknown tumor-marker kinetics axis: {axis_id!r}") from None
