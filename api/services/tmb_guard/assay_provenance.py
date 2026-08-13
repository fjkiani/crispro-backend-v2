"""Deterministic assay provenance resolution, hardened against red-team execution.

WHAT CHANGED AND WHY
--------------------
The previous implementation was executed adversarially and failed in five ways.
Each fix below is keyed to the observed failure, not to a hypothetical.

1. Generic-token plasma inference (observed: 'FoundationOne CDx' with
   metadata_is_guardant=True resolved to Guardant PLASMA with
   IS_GUARDANT_PTMB=True; bare 'Guardant360' resolved to PLASMA, pooled and
   with no adjudication demanded).
   Root cause: _PLASMA_RE contained the bare tokens CDX and 360. That regex
   was widened by removing \\b word boundaries in order to match
   'GuardantOMNI', which traded a false negative for a false positive.
   Fix: free-text names are no longer pattern-guessed into a specimen class.
   They resolve against an explicit versioned product contract table
   (product_contracts.py) by longest-alias match. Bare 'Guardant360' has no
   alias and therefore never resolves to a product.

2. Metadata type validation absent (observed: metadata_is_guardant="false" and
   =0 both reached the agreement branch, yielding verdict=AGREE and
   IS_GUARDANT_PTMB=True).
   Root cause: identity checks against True/False/None let every other type
   fall through to else.
   Fix: the value must be exactly bool or None. Anything else, including
   numpy booleans, numeric 0/1 and the strings "true"/"false", returns a typed
   METADATA_TYPE_INVALID record. Note isinstance(True, int) is True in Python,
   so the bool check is performed before any numeric handling.

3. Brittle specimen parsing (observed: specimen_type="plasma EDTA" resolved to
   UNRESOLVED because only exact vocabulary matches were accepted).
   Fix: token-level containment against a closed vocabulary, with a conflict
   branch when both plasma and tissue tokens appear.

4. Plasma conflated with TMB capability (observed: 'Guardant Reveal', an MRD
   assay that reports no TMB, resolved to IS_GUARDANT_PTMB=True and eligible
   for pooling).
   Fix: the canonical flag additionally requires the product contract to state
   reports_tmb is True. Vendor, specimen class, product identity, TMB
   capability and measurand are five separate fields and are never collapsed.

5. Canonical flag asserted during contradiction (observed: verdict=
   PROVENANCE_CONTRADICTION with IS_GUARDANT_PTMB=True).
   Fix: any vendor or specimen contradiction forces IS_GUARDANT_PTMB=None,
   requires_adjudication=True and eligible_for_pooled_tmb=False. Name-derived
   and metadata-derived candidates are preserved in separate fields so the
   evidence that produced the contradiction is not destroyed.

SEMANTICS OF eligible_for_pooled_tmb
------------------------------------
True means: this record's TMB has a resolved measurand and carries no
adjudication flag, so it may be pooled WITH RECORDS OF THE SAME MEASURAND.
It never licenses pooling bTMB_PLASMA with tTMB_TISSUE. Those are different
measurands: bTMB 16 mut/Mb corresponds to tTMB 10 mut/Mb in newly diagnosed
advanced NSCLC, and plasma values are additionally diluted by tumour shedding
fraction and inflated by clonal haematopoiesis.

Pure and deterministic: no I/O, no randomness, no clock, no global state.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from api.services.tmb_guard.product_contracts import (
    MEASURAND_NONE,
    MEASURAND_UNRESOLVED,
    SPECIMEN_PLASMA,
    SPECIMEN_TISSUE,
    SPECIMEN_UNRESOLVED,
    ProductContract,
    contract_to_dict,
    get_contract,
    match_contract_by_name,
)

__all__ = [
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
]

GUARDANT_RE = re.compile(r"GUARDANT", re.IGNORECASE)

VERDICT_AGREE = "AGREE"
VERDICT_CONTRADICTION = "PROVENANCE_CONTRADICTION"
VERDICT_METADATA_ABSENT = "METADATA_ABSENT_NAME_USED"
VERDICT_NOT_GUARDANT = "NOT_GUARDANT"
VERDICT_METADATA_TYPE_INVALID = "METADATA_TYPE_INVALID"
VERDICT_PRODUCT_UNRESOLVED = "PRODUCT_UNRESOLVED"

REPORTS_TMB_YES = "YES"
REPORTS_TMB_NO = "NO"
REPORTS_TMB_UNRESOLVED = "UNRESOLVED"

VENDOR_GUARDANT = "GUARDANT"
VENDOR_NOT_GUARDANT = "NOT_GUARDANT"

PRODUCT_UNRESOLVED = "UNRESOLVED"

# Closed specimen vocabularies. Matching is token containment on a normalised
# string, not equality, so 'plasma EDTA' and 'FFPE block' both resolve.
_PLASMA_TOKENS = (
    "plasma",
    "blood",
    "cfdna",
    "ctdna",
    "liquid",
    "serum",
    "buffycoat",
    "streck",
)
_TISSUE_TOKENS = (
    "tissue",
    "ffpe",
    "tumor",
    "tumour",
    "biopsy",
    "resection",
    "solid",
    "frozen",
    "primary",
    "metastasis",
    "metastatic",
    "ascites",
    "block",
    "slide",
    "core",
)

_WS = re.compile(r"[^a-z0-9]+")


def _normalise_specimen_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _WS.sub(" ", value.strip().lower()).strip()


def _specimen_from_field(specimen_type: Any) -> Optional[str]:
    """Resolve an explicit specimen field by token containment.

    Returns PLASMA, TISSUE, None (nothing recognised) or the string
    'CONFLICT' when both vocabularies match, which must not be resolved.
    """
    text = _normalise_specimen_text(specimen_type)
    if not text:
        return None
    padded = " %s " % text.replace(" ", "  ")
    compact = text.replace(" ", "")
    plasma_hit = any(
        (" %s " % t) in padded or t in compact for t in _PLASMA_TOKENS
    )
    tissue_hit = any(
        (" %s " % t) in padded or t in compact for t in _TISSUE_TOKENS
    )
    if plasma_hit and tissue_hit:
        return "CONFLICT"
    if plasma_hit:
        return SPECIMEN_PLASMA
    if tissue_hit:
        return SPECIMEN_TISSUE
    return None


def _reports_tmb_str(value: Optional[bool]) -> str:
    if value is True:
        return REPORTS_TMB_YES
    if value is False:
        return REPORTS_TMB_NO
    return REPORTS_TMB_UNRESOLVED


def _blank_record(
    sample_id: Optional[str], assay_name: Any, metadata_is_guardant: Any
) -> Dict[str, Any]:
    return {
        "sample_id": sample_id,
        "assay_name": assay_name,
        "name_matches_guardant": False,
        # Name-derived candidates, preserved separately and never overwritten.
        "name_derived_vendor": None,
        "name_derived_product": PRODUCT_UNRESOLVED,
        "name_derived_product_version": PRODUCT_UNRESOLVED,
        "name_derived_specimen": SPECIMEN_UNRESOLVED,
        "name_derived_reports_tmb": REPORTS_TMB_UNRESOLVED,
        # Metadata-derived candidates, preserved separately.
        "metadata_is_guardant": metadata_is_guardant,
        "metadata_derived_vendor": None,
        "metadata_derived_specimen": SPECIMEN_UNRESOLVED,
        # Canonical resolution.
        "vendor": None,
        "product": PRODUCT_UNRESOLVED,
        "product_version": PRODUCT_UNRESOLVED,
        "specimen": SPECIMEN_UNRESOLVED,
        "specimen_source": None,
        "reports_tmb": REPORTS_TMB_UNRESOLVED,
        "tmb_measurand": MEASURAND_UNRESOLVED,
        "panel_footprint_mb": None,
        "IS_GUARDANT_PTMB": None,
        "ptmb_flag_resolved": False,
        "verdict": None,
        "requires_adjudication": False,
        "eligible_for_pooled_tmb": False,
        "reason": None,
        "warnings": [],
        "contract_evidence": None,
    }


def resolve_assay_provenance(
    assay_name: Optional[str],
    metadata_is_guardant: Optional[bool] = None,
    specimen_type: Optional[str] = None,
    sample_id: Optional[str] = None,
    product: Optional[str] = None,
    product_version: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve vendor, product, specimen, TMB capability and the pTMB flag.

    Parameters
    ----------
    assay_name
        Free-text assay name as reported. Resolved against the versioned
        product contract table by longest-alias match. Never pattern-guessed.
    metadata_is_guardant
        Structured vendor flag. Must be exactly bool or None. None means
        absent, which is different from False. Any other type, including
        "false", "true", 0, 1 and numpy booleans, is rejected as
        METADATA_TYPE_INVALID.
    specimen_type
        Explicit specimen field. Resolved by token containment, so 'plasma
        EDTA' and 'FFPE block' both work. A string containing both plasma and
        tissue tokens is a conflict and is not resolved.
    sample_id
        Carried through for traceability. Does not affect the verdict.
    product, product_version
        Explicit structured product identity. Takes precedence over the
        free-text name and is the only route to contracts that are not
        name-matchable, such as the Guardant360 plasma LDT.

    Returns
    -------
    dict. See _blank_record for the full key set. The canonical fields are
    vendor, product, product_version, specimen, reports_tmb, tmb_measurand and
    IS_GUARDANT_PTMB. The name_derived_* and metadata_derived_* fields hold the
    unmerged evidence and are never overwritten by the canonical resolution.
    """
    rec = _blank_record(sample_id, assay_name, metadata_is_guardant)

    # ------------------------------------------------------------------
    # 0. Strict metadata typing. isinstance(True, int) is True, so the bool
    #    test must come first and nothing may fall through to a numeric path.
    # ------------------------------------------------------------------
    if metadata_is_guardant is not None and not isinstance(
        metadata_is_guardant, bool
    ):
        rec.update(
            verdict=VERDICT_METADATA_TYPE_INVALID,
            requires_adjudication=True,
            eligible_for_pooled_tmb=False,
            IS_GUARDANT_PTMB=None,
            ptmb_flag_resolved=False,
            reason=(
                "metadata_is_guardant must be exactly bool or None; received "
                "%s of type %s. Strings such as \"false\" and numerics such "
                "as 0 or 1 are rejected rather than coerced, because coercion "
                "silently turned a negative flag into an agreement verdict."
                % (repr(metadata_is_guardant), type(metadata_is_guardant).__name__)
            ),
        )
        rec["warnings"].append("METADATA_TYPE_INVALID")
        return rec

    name = assay_name if isinstance(assay_name, str) else ""
    rec["name_matches_guardant"] = bool(GUARDANT_RE.search(name))

    # ------------------------------------------------------------------
    # 1. Product contract resolution. Explicit product field wins over name.
    # ------------------------------------------------------------------
    contract: Optional[ProductContract] = None
    contract_source: Optional[str] = None
    if isinstance(product, str) and product.strip():
        contract = get_contract(product, product_version)
        if contract is not None:
            contract_source = "explicit_product_field"
        else:
            rec["warnings"].append(
                "explicit product %r (version %r) is not in the contract table"
                % (product, product_version)
            )
    if contract is None and name:
        contract = match_contract_by_name(name)
        if contract is not None:
            contract_source = "product_contract_name_match"

    if contract is not None:
        rec.update(
            name_derived_vendor=contract.vendor,
            name_derived_product=contract.product,
            name_derived_product_version=contract.product_version,
            name_derived_specimen=contract.specimen_class,
            name_derived_reports_tmb=_reports_tmb_str(contract.reports_tmb),
            contract_evidence=contract.evidence,
        )
    elif rec["name_matches_guardant"]:
        # Vendor is licensed by the name; nothing else is. Every product in
        # the Guardant360 family is a Guardant product, so the vendor token is
        # safe. Product identity, specimen class and TMB capability are not.
        rec["name_derived_vendor"] = VENDOR_GUARDANT

    # ------------------------------------------------------------------
    # 2. Metadata-derived candidates.
    # ------------------------------------------------------------------
    if metadata_is_guardant is True:
        rec["metadata_derived_vendor"] = VENDOR_GUARDANT
    elif metadata_is_guardant is False:
        rec["metadata_derived_vendor"] = VENDOR_NOT_GUARDANT

    field_specimen = _specimen_from_field(specimen_type)
    specimen_field_conflict = field_specimen == "CONFLICT"
    if specimen_field_conflict:
        rec["metadata_derived_specimen"] = SPECIMEN_UNRESOLVED
        rec["warnings"].append(
            "specimen_type %r contains both plasma and tissue vocabulary"
            % (specimen_type,)
        )
    elif field_specimen in (SPECIMEN_PLASMA, SPECIMEN_TISSUE):
        rec["metadata_derived_specimen"] = field_specimen

    # ------------------------------------------------------------------
    # 3. Contradiction detection. Both candidates are already stored above;
    #    this only decides whether a canonical value may be emitted.
    # ------------------------------------------------------------------
    contradictions: List[str] = []

    nd_vendor = rec["name_derived_vendor"]
    md_vendor = rec["metadata_derived_vendor"]
    if nd_vendor is not None and md_vendor is not None:
        nd_is_g = nd_vendor == VENDOR_GUARDANT
        md_is_g = md_vendor == VENDOR_GUARDANT
        if nd_is_g != md_is_g:
            contradictions.append(
                "vendor: name-derived %s vs metadata-derived %s"
                % (nd_vendor, md_vendor)
            )
    elif nd_vendor is None and md_vendor == VENDOR_GUARDANT:
        contradictions.append(
            "vendor: structured metadata says Guardant but the assay name "
            "resolves to no Guardant product and contains no Guardant token"
        )

    nd_spec = rec["name_derived_specimen"]
    md_spec = rec["metadata_derived_specimen"]
    if (
        nd_spec in (SPECIMEN_PLASMA, SPECIMEN_TISSUE)
        and md_spec in (SPECIMEN_PLASMA, SPECIMEN_TISSUE)
        and nd_spec != md_spec
    ):
        contradictions.append(
            "specimen: product contract says %s but the explicit specimen "
            "field says %s" % (nd_spec, md_spec)
        )

    if specimen_field_conflict:
        contradictions.append(
            "specimen: explicit field is internally inconsistent"
        )

    # ------------------------------------------------------------------
    # 4. Canonical resolution.
    # ------------------------------------------------------------------
    if contradictions:
        rec.update(
            vendor=None,
            product=PRODUCT_UNRESOLVED,
            product_version=PRODUCT_UNRESOLVED,
            specimen=SPECIMEN_UNRESOLVED,
            specimen_source=None,
            reports_tmb=REPORTS_TMB_UNRESOLVED,
            tmb_measurand=MEASURAND_UNRESOLVED,
            panel_footprint_mb=None,
            IS_GUARDANT_PTMB=None,
            ptmb_flag_resolved=False,
            verdict=VERDICT_CONTRADICTION,
            requires_adjudication=True,
            eligible_for_pooled_tmb=False,
            reason=(
                "provenance contradiction; canonical values withheld and both "
                "candidate sets preserved: " + "; ".join(contradictions)
            ),
        )
        rec["warnings"].append("PROVENANCE_CONTRADICTION")
        return rec

    # No contradiction. Nothing Guardant and no contract at all.
    if contract is None and nd_vendor is None and md_vendor != VENDOR_GUARDANT:
        rec.update(
            vendor=(VENDOR_NOT_GUARDANT if md_vendor == VENDOR_NOT_GUARDANT
                    else None),
            specimen=(md_spec if md_spec in (SPECIMEN_PLASMA, SPECIMEN_TISSUE)
                      else SPECIMEN_UNRESOLVED),
            specimen_source=("specimen_type_field"
                            if md_spec in (SPECIMEN_PLASMA, SPECIMEN_TISSUE)
                            else None),
            IS_GUARDANT_PTMB=False,
            ptmb_flag_resolved=True,
            verdict=VERDICT_NOT_GUARDANT,
            requires_adjudication=False,
            eligible_for_pooled_tmb=False,
            reason=(
                "no Guardant evidence from either source and no product "
                "contract matched; this is not a Guardant plasma TMB record"
            ),
        )
        return rec

    # Vendor.
    canonical_vendor = nd_vendor or (
        VENDOR_GUARDANT if md_vendor == VENDOR_GUARDANT else None
    )
    rec["vendor"] = canonical_vendor

    # Specimen. The explicit field is a direct observation and wins when the
    # contract did not resolve one; when both resolved they already agree.
    if nd_spec in (SPECIMEN_PLASMA, SPECIMEN_TISSUE):
        rec["specimen"] = nd_spec
        rec["specimen_source"] = contract_source or "product_contract"
    elif md_spec in (SPECIMEN_PLASMA, SPECIMEN_TISSUE):
        rec["specimen"] = md_spec
        rec["specimen_source"] = "specimen_type_field"
    else:
        rec["specimen"] = SPECIMEN_UNRESOLVED
        rec["specimen_source"] = None

    # Product identity and TMB capability come only from a contract.
    if contract is not None:
        rec.update(
            product=contract.product,
            product_version=contract.product_version,
            reports_tmb=_reports_tmb_str(contract.reports_tmb),
            tmb_measurand=contract.tmb_measurand,
            panel_footprint_mb=contract.panel_footprint_mb,
        )
    else:
        rec.update(
            product=PRODUCT_UNRESOLVED,
            product_version=PRODUCT_UNRESOLVED,
            reports_tmb=REPORTS_TMB_UNRESOLVED,
            tmb_measurand=MEASURAND_UNRESOLVED,
            panel_footprint_mb=None,
        )

    is_guardant = canonical_vendor == VENDOR_GUARDANT

    # Verdict on the vendor evidence.
    if not is_guardant:
        rec["verdict"] = VERDICT_NOT_GUARDANT
        rec["reason"] = (
            "vendor resolves to %s, which is not Guardant" % (canonical_vendor,)
        )
    elif md_vendor is None:
        rec["verdict"] = VERDICT_METADATA_ABSENT
        rec["reason"] = (
            "vendor established from the assay name or explicit product; the "
            "structured vendor flag was absent, not False"
        )
    else:
        rec["verdict"] = VERDICT_AGREE
        rec["reason"] = "name/product and structured metadata agree on vendor"

    # ------------------------------------------------------------------
    # 5. Canonical pTMB flag.
    #
    # IS_GUARDANT_PTMB answers exactly one question: "is this a Guardant
    # PLASMA TMB measurement?" It is True only when vendor, plasma specimen
    # AND product-level TMB-reporting capability are all resolved. It is False
    # only when something positively rules that out. Otherwise it is None.
    #
    # Branch order matters and is deliberate:
    #   non-Guardant vendor  -> definitively False, no adjudication needed for
    #                           THIS flag (capability still gates pooling).
    #   tissue specimen      -> definitively False; tissue TMB is a different
    #                           measurand, and this vendor sells tissue assays.
    #   no product contract  -> None. This is the bare 'Guardant360' path: the
    #                           family spans products that differ in BOTH
    #                           specimen class and TMB capability.
    #   reports_tmb False    -> definitively False. This is the Guardant Reveal
    #                           fix: plasma + Guardant + no TMB output at all.
    #   reports_tmb None     -> None. Capability unresolved is not capability
    #                           absent and is not capability present.
    #   plasma + capable     -> True.
    # ------------------------------------------------------------------
    capability = contract.reports_tmb if contract is not None else None

    if not is_guardant:
        rec.update(
            IS_GUARDANT_PTMB=False,
            ptmb_flag_resolved=True,
            reason=(rec["reason"] or "")
            + "; not a Guardant plasma TMB record",
        )
    elif rec["specimen"] == SPECIMEN_TISSUE:
        rec.update(
            IS_GUARDANT_PTMB=False,
            ptmb_flag_resolved=True,
            reason=(
                (rec["reason"] or "")
                + "; specimen resolves to TISSUE (this vendor sells tissue "
                "assays), so the measurand is %s and pTMB does not apply"
                % (rec["tmb_measurand"],)
            ),
        )
    elif contract is None:
        rec.update(
            IS_GUARDANT_PTMB=None,
            ptmb_flag_resolved=False,
            requires_adjudication=True,
            verdict=VERDICT_PRODUCT_UNRESOLVED,
            reason=(
                "vendor resolves to %s but the product does not. A bare "
                "vendor-family string is ambiguous across products that "
                "differ in BOTH specimen class and TMB-reporting capability, "
                "so neither is inferred from it. Supply an exact product "
                "string, an explicit product field, or a validated specimen "
                "field." % (canonical_vendor,)
            ),
        )
        rec["warnings"].append("PRODUCT_UNRESOLVED")
    elif capability is False:
        rec.update(
            IS_GUARDANT_PTMB=False,
            ptmb_flag_resolved=True,
            reason=(
                (rec["reason"] or "")
                + "; product %s reports no TMB at all (measurand %s), so a "
                "plasma specimen does not make this a pTMB record"
                % (contract.product, MEASURAND_NONE)
            ),
        )
    elif capability is None:
        rec.update(
            IS_GUARDANT_PTMB=None,
            ptmb_flag_resolved=False,
            requires_adjudication=True,
            reason=(
                (rec["reason"] or "")
                + "; product %s %s is documented but its TMB-reporting "
                "capability is not established by any retrieved source, so "
                "capability is UNRESOLVED and its TMB is not pooled"
                % (contract.product, contract.product_version)
            ),
        )
        rec["warnings"].append("TMB_CAPABILITY_UNRESOLVED")
    elif rec["specimen"] == SPECIMEN_PLASMA:
        rec.update(
            IS_GUARDANT_PTMB=True,
            ptmb_flag_resolved=True,
            reason=(
                (rec["reason"] or "")
                + "; vendor GUARDANT, specimen PLASMA and product-level TMB "
                "capability are all resolved, so pTMB applies (measurand %s)"
                % (contract.tmb_measurand,)
            ),
        )
    else:
        rec.update(
            IS_GUARDANT_PTMB=None,
            ptmb_flag_resolved=False,
            requires_adjudication=True,
            reason=(
                (rec["reason"] or "")
                + "; specimen unresolved from both the product contract and "
                "the specimen field, so the plasma flag is not asserted"
            ),
        )
        rec["warnings"].append("SPECIMEN_UNRESOLVED")

    # ------------------------------------------------------------------
    # 6. Pooling eligibility. Stricter than flag resolution: it requires a
    #    resolved, non-NONE measurand and no adjudication flag. It licenses
    #    pooling only with records carrying the identical measurand.
    # ------------------------------------------------------------------
    rec["eligible_for_pooled_tmb"] = bool(
        contract is not None
        and contract.reports_tmb is True
        and rec["tmb_measurand"] not in (MEASURAND_UNRESOLVED, MEASURAND_NONE)
        and rec["specimen"] in (SPECIMEN_PLASMA, SPECIMEN_TISSUE)
        and not rec["requires_adjudication"]
    )

    if rec["eligible_for_pooled_tmb"]:
        rec["warnings"].append(
            "pool only with measurand %s; plasma and tissue TMB are different "
            "measurands and panel footprints differ between products"
            % (rec["tmb_measurand"],)
        )
    return rec
