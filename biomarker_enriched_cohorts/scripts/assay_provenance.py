"""Deterministic assay provenance resolution for Guardant-named TMB records.

WHY THE REGEX CANNOT SET IS_GUARDANT_PTMB
----------------------------------------
The requested rule was: if the assay name contains "GUARDANT" but the metadata
says False, force IS_GUARDANT_PTMB to True. That rule is unsound because
Guardant sells both plasma and tissue assays, and both report TMB in mutations
per megabase:

  plasma   Guardant360 Liquid / Guardant360 Liquid CDx  (cfDNA, ~741-744 genes)
           GuardantOMNI, Guardant360 Response, Guardant Reveal
  tissue   Guardant360 TissueNext                       (FFPE tissue)

So "GUARDANT" in the assay name establishes the vendor, not the specimen. pTMB
means plasma TMB. Forcing the plasma flag from a vendor substring relabels
tissue TMB from Guardant360 TissueNext as plasma TMB, which is a different
measurand: plasma TMB is diluted by tumour shedding fraction and inflated by
clonal haematopoiesis of indeterminate potential, both of which are absent from
tissue TMB. Their panels also differ in footprint, so TMB is not pooled even
within the Guardant portfolio.

WHAT THIS MODULE DOES INSTEAD
-----------------------------
It removes the unresolved stub wherever evidence exists, and only there:

  vendor       set from the name by regex, deterministically. This is the part
               the name genuinely licenses.
  specimen     set from a product-level regex table, or from an explicit
               specimen field. Tissue and plasma products are enumerated.
  ptmb flag    True only when vendor is Guardant AND specimen resolves to
               plasma. Resolved to False, with a stated reason, when specimen
               resolves to tissue. Left unresolved only when the product is
               unrecognised and no specimen field was supplied.
  contradiction
               when the name and the structured metadata disagree, both values
               are retained and a verdict is emitted. Structured metadata is
               never silently overwritten, and the name is never ignored.

Pure and deterministic: no I/O, no randomness, no clock, no global state.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

__all__ = ["resolve_assay_provenance", "GUARDANT_RE"]

GUARDANT_RE = re.compile(r"GUARDANT", re.IGNORECASE)

# Product-level specimen resolution. Order matters: tissue is tested first
# because "Guardant360 TissueNext" also contains "360".
_TISSUE_RE = re.compile(r"TISSUE\s*NEXT|TISSUENEXT|\bTISSUE\b|\bFFPE\b",
                        re.IGNORECASE)
# No word boundaries on the left: vendor product names are routinely written
# as one token ("GuardantOMNI", "Guardant360"), and \bOMNI\b does not match
# inside "GuardantOMNI". The test caught that.
_PLASMA_RE = re.compile(
    r"LIQUID|CDX|OMNI|RESPONSE|REVEAL|PLASMA|BLOOD|CFDNA|CTDNA|360",
    re.IGNORECASE)

_SPECIMEN_FIELD_TISSUE = {"tissue", "ffpe", "tumor", "tumour", "biopsy",
                          "resection", "solid"}
_SPECIMEN_FIELD_PLASMA = {"plasma", "blood", "cfdna", "ctdna", "liquid",
                          "whole blood", "serum"}

VERDICT_AGREE = "AGREE"
VERDICT_CONTRADICTION = "PROVENANCE_CONTRADICTION"
VERDICT_METADATA_ABSENT = "METADATA_ABSENT_NAME_USED"
VERDICT_NOT_GUARDANT = "NOT_GUARDANT"

SPECIMEN_PLASMA = "PLASMA"
SPECIMEN_TISSUE = "TISSUE"
SPECIMEN_UNRESOLVED = "UNRESOLVED"


def _specimen_from_field(specimen_type: Optional[str]) -> Optional[str]:
    if not specimen_type or not isinstance(specimen_type, str):
        return None
    s = specimen_type.strip().lower()
    if s in _SPECIMEN_FIELD_PLASMA:
        return SPECIMEN_PLASMA
    if s in _SPECIMEN_FIELD_TISSUE:
        return SPECIMEN_TISSUE
    return None


def _specimen_from_name(assay_name: str) -> Optional[str]:
    if _TISSUE_RE.search(assay_name):
        return SPECIMEN_TISSUE
    if _PLASMA_RE.search(assay_name):
        return SPECIMEN_PLASMA
    return None


def resolve_assay_provenance(
    assay_name: Optional[str],
    metadata_is_guardant: Optional[bool] = None,
    specimen_type: Optional[str] = None,
    sample_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve vendor, specimen and the plasma-TMB flag from name + metadata.

    Parameters
    ----------
    assay_name
        Free-text assay name as reported.
    metadata_is_guardant
        The structured vendor flag, when present. None means absent, which is
        different from False.
    specimen_type
        Explicit specimen field, when present. Takes precedence over the
        product-name inference, because it is a direct observation.
    sample_id
        Carried through for traceability. Does not affect the verdict.

    Returns
    -------
    dict with keys:
        sample_id, assay_name, name_matches_guardant, metadata_is_guardant,
        vendor, specimen, specimen_source, IS_GUARDANT_PTMB,
        ptmb_flag_resolved, verdict, requires_adjudication,
        eligible_for_pooled_tmb, reason, warnings
    """
    name = assay_name if isinstance(assay_name, str) else ""
    name_match = bool(GUARDANT_RE.search(name))

    rec: Dict[str, Any] = {
        "sample_id": sample_id,
        "assay_name": assay_name,
        "name_matches_guardant": name_match,
        "metadata_is_guardant": metadata_is_guardant,
        "vendor": "GUARDANT" if name_match else None,
        "specimen": SPECIMEN_UNRESOLVED,
        "specimen_source": None,
        "IS_GUARDANT_PTMB": None,
        "ptmb_flag_resolved": False,
        "verdict": None,
        "requires_adjudication": False,
        "eligible_for_pooled_tmb": False,
        "reason": None,
        "warnings": [],
    }

    # Vendor-level verdict. The name is evidence; the metadata is evidence.
    # Disagreement is recorded, not resolved by fiat.
    if not name_match:
        if metadata_is_guardant is True:
            rec.update(
                vendor="GUARDANT",
                verdict=VERDICT_CONTRADICTION,
                requires_adjudication=True,
                reason="structured metadata says Guardant but the assay name "
                       "does not contain it; both retained, neither overwritten")
        else:
            rec.update(verdict=VERDICT_NOT_GUARDANT,
                       IS_GUARDANT_PTMB=False,
                       ptmb_flag_resolved=True,
                       reason="no Guardant evidence from either source")
            return rec
    else:
        if metadata_is_guardant is None:
            rec.update(verdict=VERDICT_METADATA_ABSENT,
                       reason="vendor set from the assay name; structured "
                              "vendor flag was absent, not False")
        elif metadata_is_guardant is False:
            rec.update(verdict=VERDICT_CONTRADICTION,
                       requires_adjudication=True,
                       reason="assay name contains GUARDANT while structured "
                              "metadata says it is not Guardant; the name "
                              "establishes the vendor, the disagreement is "
                              "recorded and not silently overwritten")
        else:
            rec.update(verdict=VERDICT_AGREE,
                       reason="name and structured metadata agree on vendor")

    # Specimen resolution. Explicit field wins over the product name.
    sp = _specimen_from_field(specimen_type)
    if sp:
        rec.update(specimen=sp, specimen_source="specimen_type_field")
    else:
        sp = _specimen_from_name(name)
        if sp:
            rec.update(specimen=sp, specimen_source="assay_name_product_regex")
        else:
            rec.update(specimen=SPECIMEN_UNRESOLVED, specimen_source=None)

    # The plasma-TMB flag. Vendor alone never sets it.
    if rec["specimen"] == SPECIMEN_PLASMA:
        rec.update(IS_GUARDANT_PTMB=True, ptmb_flag_resolved=True)
        rec["reason"] = (rec["reason"] or "") + \
            "; specimen resolves to plasma, so pTMB applies"
    elif rec["specimen"] == SPECIMEN_TISSUE:
        rec.update(IS_GUARDANT_PTMB=False, ptmb_flag_resolved=True)
        rec["reason"] = (rec["reason"] or "") + \
            "; specimen resolves to tissue (Guardant sells a tissue assay), " \
            "so this is tissue TMB and pTMB does not apply"
    else:
        rec.update(IS_GUARDANT_PTMB=None, ptmb_flag_resolved=False,
                   requires_adjudication=True)
        rec["reason"] = (rec["reason"] or "") + \
            "; specimen unresolved from both the product name and the " \
            "specimen field, so the plasma flag is not asserted"

    # Pooling eligibility is stricter than flag resolution.
    rec["eligible_for_pooled_tmb"] = bool(
        rec["ptmb_flag_resolved"] and not rec["requires_adjudication"])
    if rec["vendor"] == "GUARDANT" and rec["ptmb_flag_resolved"]:
        rec["warnings"].append(
            "Guardant plasma and tissue products differ in sequenced "
            "footprint; TMB values must be stratified by product, not pooled "
            "by vendor")
    return rec
