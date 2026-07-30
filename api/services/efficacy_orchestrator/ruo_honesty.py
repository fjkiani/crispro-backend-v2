"""
RUO honesty guard (OV-PLATINUM-01 / AOCS).

Single source of truth for the Research-Use-Only framing that MUST accompany any
efficacy/Therapy-Fit output built on the AOCS-externally-tested sequence (S) candidate,
and a hard ban on overclaiming language.

Why this exists
---------------
The frozen OV-PLATINUM-01 sequence candidate (patient-level max sequence_disruption over
HRR SNVs; evo2_1b_base / conditional_ll) was tested on an INDEPENDENT external cohort
(AOCS, n=77 HGSOC) and FAILED all four frozen promotion thresholds. It is therefore
quarantined (weight 0) in the platinum/ovarian context. This module guarantees the API/UI
copy stays honest about that: the product is production-ready RUO software, NOT a
scientifically validated / predictive platinum biomarker.

These strings are forbidden unless a FUTURE candidate actually clears the frozen bar on a
new independent treatment-context cohort.
"""
from typing import Any, Dict, List, Tuple

# Substrings that must never appear for the quarantined AOCS S candidate (case-insensitive).
FORBIDDEN_CLAIM_SUBSTRINGS: Tuple[str, ...] = (
    "clinically validated",
    "clinical validation",
    "predictive biomarker",
    "evo2 validated for platinum",
    "evo2 is validated",
    "validated for platinum",
    "84.1 months",          # the specific patient-level predicted-OS mapping that is banned
    "predicted os",
    "predicted overall survival",
)

# Canonical RUO disclaimer + AOCS null summary (stamped into provenance when S is quarantined).
RUO_DISCLAIMER = (
    "Research Use Only (RUO). Not for diagnostic or treatment decisions. "
    "The sequence (Evo2) contribution is not a clinical or predictive claim."
)

AOCS_NULL_SUMMARY = (
    "Sequence (S) candidate externally tested on an independent cohort (AOCS, n=77 HGSOC) "
    "and NOT promoted: AUROC 0.595 (95% CI 0.460-0.722), failing all four frozen promotion "
    "thresholds (AUROC>=0.70, CI-lower>0.60, calibration slope in [0.8,1.2], ECE<=0.10); "
    "HRD axis inverted (0.353). Sequence contribution is therefore set to 0 in the "
    "platinum/ovarian context. P (pathway), E (evidence), and SL are unaffected."
)


def build_ruo_status(quarantined: bool, receipt_path: str = "docs/audits/aocs_ov_platinum_01_S_quarantine.md") -> Dict[str, Any]:
    """
    Build the top-level RUO / sequence-status block for response provenance.

    Args:
        quarantined: whether the AOCS S candidate is quarantined for this request context.
        receipt_path: pointer to the audit receipt.

    Returns:
        A provenance dict describing S status honestly (no clinical/predictive claims).
    """
    if quarantined:
        return {
            "ruo": True,
            "ruo_disclaimer": RUO_DISCLAIMER,
            "sequence_status": "EXTERNALLY_TESTED_NOT_PROMOTED",
            "sequence_contribution": "unavailable",
            "clinically_validated": False,
            "predictive_biomarker": False,
            "aocs_null_summary": AOCS_NULL_SUMMARY,
            "receipt": receipt_path,
        }
    return {
        "ruo": True,
        "ruo_disclaimer": RUO_DISCLAIMER,
        "sequence_status": "ACTIVE",
        "clinically_validated": False,
        "predictive_biomarker": False,
    }


def _walk_strings(obj: Any):
    """Yield every string found anywhere in a nested dict/list structure."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str):
                yield k
            yield from _walk_strings(v)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            yield from _walk_strings(v)


def find_forbidden_claims(obj: Any) -> List[Tuple[str, str]]:
    """
    Scan an arbitrary response/provenance structure for forbidden overclaim language.

    Returns a list of (forbidden_substring, offending_string) pairs. Empty list == clean.

    Note: this is intentionally strict and structure-agnostic so it can guard the whole
    assembled response. Callers should pass the serialized response (dict) for the
    quarantined AOCS S candidate.
    """
    hits: List[Tuple[str, str]] = []
    for s in _walk_strings(obj):
        low = s.lower()
        for bad in FORBIDDEN_CLAIM_SUBSTRINGS:
            if bad in low:
                hits.append((bad, s))
    return hits


def assert_no_forbidden_claims(obj: Any) -> None:
    """Raise AssertionError if any forbidden overclaim language is present."""
    hits = find_forbidden_claims(obj)
    assert not hits, f"Forbidden RUO/claim language present: {hits}"
