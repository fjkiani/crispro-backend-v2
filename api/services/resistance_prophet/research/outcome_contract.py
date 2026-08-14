"""PRIMARY_PLATINUM_RESISTANT_RESEARCH - versioned clinical outcome contract.

The endpoint is derived from clinical platinum-response variables and is *structurally
prevented* from reading any s3 / copy-number-signature field. S3 may be evaluated
against this endpoint; it can never define it.

Source reality (verified against ``britroc_master_published.csv``, 159 x 30)
---------------------------------------------------------------------------
* ``pt_sensitivity_at_reg``: 'Pt sensitive' 76, 'Pt resistant' 19, missing 64
* ``resistant``: a strict binary re-encoding of the above (crosstab is perfectly
  diagonal: 19/0/0 and 0/76/0), non-null 95
* ``os_time`` / ``os_event``: 159 each
* **No PFI, progression-date, TFI or PTPI column exists.**

Consequences, recorded rather than papered over:

1. ``PRIMARY_REFRACTORY`` cannot be separated from ``PRIMARY_RESISTANT``: that split
   needs a platinum-free interval (progression on/within ~1 month of platinum), and no
   PFI field exists.
2. ``CENSORED_BEFORE_ASSESSMENT`` cannot be established: it needs progression/assessment
   dates, which are absent.
3. Semantic caveat: the source variable is sensitivity **at registration**. BriTROC-1
   registered patients at relapse, so this is not strictly a primary-therapy endpoint.
   The ``v1`` rule is faithful to the available field; the name should be read as
   "platinum-resistant per the registration assessment".

Unpopulatable categories remain in the enum (so downstream code can handle them once a
PFI source exists) but are reported as UNPOPULATED with an explicit reason.

RESEARCH USE ONLY.
"""

from __future__ import annotations

import csv
import math
import pathlib
from dataclasses import dataclass, asdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

SCHEMA_VERSION = "resistance_prophet.research.outcome_contract.v1"
ENDPOINT_ID = "PRIMARY_PLATINUM_RESISTANT_RESEARCH"


class OutcomeCategory:
    """Mutually exclusive outcome categories, encoded separately."""

    PRIMARY_REFRACTORY = "PRIMARY_REFRACTORY"
    PRIMARY_RESISTANT = "PRIMARY_RESISTANT"
    PLATINUM_SENSITIVE = "PLATINUM_SENSITIVE"
    CENSORED_BEFORE_ASSESSMENT = "CENSORED_BEFORE_ASSESSMENT"
    INDETERMINATE = "INDETERMINATE"

    ALL = (
        PRIMARY_REFRACTORY,
        PRIMARY_RESISTANT,
        PLATINUM_SENSITIVE,
        CENSORED_BEFORE_ASSESSMENT,
        INDETERMINATE,
    )


#: Categories that the available source fields cannot populate, with reasons.
UNPOPULATABLE: Dict[str, str] = {
    OutcomeCategory.PRIMARY_REFRACTORY: (
        "Requires a platinum-free interval (progression on or within ~1 month of "
        "platinum). No PFI/progression-date column exists in the source."
    ),
    OutcomeCategory.CENSORED_BEFORE_ASSESSMENT: (
        "Requires progression/response assessment dates to establish censoring before "
        "first assessment. No such column exists in the source."
    ),
}

#: Any field name matching these tokens is a signature/CN input and is forbidden as an
#: endpoint input. This is what makes "S3 cannot define the endpoint" enforceable.
FORBIDDEN_INPUT_TOKENS: Sequence[str] = (
    "s1_", "s2_", "s3_", "s4_", "s5_", "s6_", "s7_",
    "s3", "signature", "sig_", "cn_", "copy_number", "exposure", "prophet_score",
)


class OutcomeContractViolation(Exception):
    """Raised when an endpoint rule attempts to use a forbidden input."""


def assert_independent_of_s3(fields: Iterable[str]) -> None:
    """Reject any endpoint rule that reads a signature/CN field."""
    offenders = []
    for f in fields:
        low = str(f).lower()
        for tok in FORBIDDEN_INPUT_TOKENS:
            if low == tok.rstrip("_") or low.startswith(tok) or tok in low:
                offenders.append(f)
                break
    if offenders:
        raise OutcomeContractViolation(
            "endpoint %s must be independent of s3/CN inputs; forbidden fields: %r"
            % (ENDPOINT_ID, sorted(set(offenders)))
        )


@dataclass(frozen=True)
class OutcomeRule:
    """A versioned endpoint derivation rule."""

    rule_id: str
    version: str
    input_fields: Sequence[str]
    description: str
    is_primary: bool

    def to_dict(self) -> dict:
        return asdict(self)


RULE_V1_BINARY = OutcomeRule(
    rule_id="britroc_registration_binary",
    version="v1",
    input_fields=("resistant",),
    description=(
        "PRIMARY rule, preserved exactly from the existing pipeline: the binary "
        "'resistant' field (1 = platinum-resistant, 0 = platinum-sensitive) as assessed "
        "at registration. Missing -> INDETERMINATE."
    ),
    is_primary=True,
)

RULE_V1_STRING = OutcomeRule(
    rule_id="britroc_registration_categorical",
    version="v1",
    input_fields=("pt_sensitivity_at_reg",),
    description=(
        "SENSITIVITY VARIANT: derive from the categorical 'pt_sensitivity_at_reg' string "
        "instead of the binary encoding. Expected to agree exactly with the primary rule; "
        "disagreement indicates upstream encoding drift."
    ),
    is_primary=False,
)

RULES: Dict[str, OutcomeRule] = {
    "v1_primary": RULE_V1_BINARY,
    "v1_sensitivity_categorical": RULE_V1_STRING,
}
PRIMARY_RULE_KEY = "v1_primary"

_STRING_MAP = {
    "pt resistant": OutcomeCategory.PRIMARY_RESISTANT,
    "pt sensitive": OutcomeCategory.PLATINUM_SENSITIVE,
}


def _is_missing(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str) and v.strip() == "":
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return False


def classify(row: Mapping[str, Any], rule_key: str = PRIMARY_RULE_KEY) -> str:
    """Classify a single subject row into an :class:`OutcomeCategory`."""
    if rule_key not in RULES:
        raise OutcomeContractViolation("unknown rule_key: %r" % (rule_key,))
    rule = RULES[rule_key]
    assert_independent_of_s3(rule.input_fields)

    if rule is RULE_V1_BINARY:
        raw = row.get("resistant")
        if _is_missing(raw):
            return OutcomeCategory.INDETERMINATE
        try:
            f = float(raw)
        except (TypeError, ValueError):
            return OutcomeCategory.INDETERMINATE
        if not math.isfinite(f):
            return OutcomeCategory.INDETERMINATE
        if f == 1.0:
            return OutcomeCategory.PRIMARY_RESISTANT
        if f == 0.0:
            return OutcomeCategory.PLATINUM_SENSITIVE
        return OutcomeCategory.INDETERMINATE

    raw = row.get("pt_sensitivity_at_reg")
    if _is_missing(raw):
        return OutcomeCategory.INDETERMINATE
    return _STRING_MAP.get(str(raw).strip().lower(), OutcomeCategory.INDETERMINATE)


def derive(
    rows: Iterable[Mapping[str, Any]],
    rule_key: str = PRIMARY_RULE_KEY,
) -> Dict[str, Any]:
    """Derive the endpoint over a cohort and report the full denominator chain."""
    rows = list(rows)
    labels = [classify(r, rule_key) for r in rows]
    counts = {c: labels.count(c) for c in OutcomeCategory.ALL}
    evaluable = counts[OutcomeCategory.PRIMARY_RESISTANT] + counts[OutcomeCategory.PLATINUM_SENSITIVE]
    return {
        "schema_version": SCHEMA_VERSION,
        "endpoint_id": ENDPOINT_ID,
        "rule": RULES[rule_key].to_dict(),
        "rule_key": rule_key,
        "labels": labels,
        "counts": counts,
        "denominator": {
            "rows_total": len(rows),
            "evaluable_analysis_set": evaluable,
            "indeterminate_excluded": counts[OutcomeCategory.INDETERMINATE],
            "events_resistant": counts[OutcomeCategory.PRIMARY_RESISTANT],
            "prevalence_in_evaluable": (
                counts[OutcomeCategory.PRIMARY_RESISTANT] / evaluable if evaluable else None
            ),
        },
        "unpopulatable_categories": dict(UNPOPULATABLE),
        "derived_from_s3": False,
        "independence_enforced": True,
        "semantic_caveat": (
            "Source variable is platinum sensitivity AT REGISTRATION. BriTROC-1 registered "
            "patients at relapse, so this is not strictly a primary-therapy endpoint."
        ),
    }


def derive_from_csv(
    path: pathlib.Path,
    rule_key: str = PRIMARY_RULE_KEY,
) -> Dict[str, Any]:
    """Derive the endpoint from a BriTROC-format CSV (stdlib csv; no pandas needed)."""
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = derive(rows, rule_key)
    out["source"] = {"path": str(path), "rows_read": len(rows)}
    return out


def compare_rules(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Cross-check the primary rule against its sensitivity variant."""
    rows = list(rows)
    a = [classify(r, "v1_primary") for r in rows]
    b = [classify(r, "v1_sensitivity_categorical") for r in rows]
    disagree = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    return {
        "n": len(rows),
        "n_disagreements": len(disagree),
        "disagreement_indices": disagree[:50],
        "agree": not disagree,
    }
