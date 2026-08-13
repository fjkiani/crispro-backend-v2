"""Versioned assay product contracts.

WHY THIS TABLE IS VERSIONED
---------------------------
Guardant360 TissueNext is documented at 84 genes in older material and at 498
genes after the 2024 upgrade, and TissueGUARDANT360 (741 DNA + 367 RNA genes)
is a separate product entirely. A single unversioned row per product would be
factually wrong, so (product, product_version) is the primary key.

WHY reports_tmb IS TRI-STATE
----------------------------
Plasma does not prove that an assay reports TMB. Guardant Reveal is a plasma
assay that outputs ctDNA detected / not detected plus tumour fraction and no
TMB at all. Guardant360 CDx is an FDA-approved plasma IVD whose listed outputs
are SNV/indel in 55 genes, CNA in 2 and fusions in 4; TMB does not appear in
the retrieved FDA documentation. Guessing True for either would be inventing a
capability. None means UNRESOLVED and blocks pooled pTMB, by design.

WHY tmb_measurand EXISTS SEPARATELY FROM specimen_class
-------------------------------------------------------
Plasma TMB and tissue TMB are different measurands, not the same number from
different tubes. Plasma TMB is diluted by tumour shedding fraction and inflated
by clonal haematopoiesis; tissue TMB is neither. Quantitatively, bTMB
16 mut/Mb corresponds to tTMB 10 mut/Mb in newly diagnosed advanced NSCLC.
Records pool only when tmb_measurand is identical and resolved.

Pure and deterministic: no I/O, no randomness, no clock, no global mutation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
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

SPECIMEN_PLASMA = "PLASMA"
SPECIMEN_TISSUE = "TISSUE"
SPECIMEN_UNRESOLVED = "UNRESOLVED"

MEASURAND_PLASMA = "bTMB_PLASMA"
MEASURAND_TISSUE = "tTMB_TISSUE"
MEASURAND_NONE = "NONE"
MEASURAND_UNRESOLVED = "UNRESOLVED"

VERSION_AMBIGUOUS = "AMBIGUOUS"

_NON_ALNUM = re.compile(r"[^A-Z0-9]+")


def normalize_assay_name(value: Optional[str]) -> str:
    """Uppercase and strip every non-alphanumeric character.

    'Guardant360 Liquid CDx' -> 'GUARDANT360LIQUIDCDX'
    This makes alias matching insensitive to spacing, hyphens and case without
    making it insensitive to which product was actually named.
    """
    if not isinstance(value, str):
        return ""
    return _NON_ALNUM.sub("", value.upper())


@dataclass(frozen=True)
class ProductContract:
    """One assay product at one version.

    Attributes
    ----------
    vendor
        Manufacturer, e.g. GUARDANT, FOUNDATION_MEDICINE.
    product
        Exact product name as marketed.
    product_version
        Required. Distinguishes documented revisions of the same product.
    specimen_class
        PLASMA or TISSUE. Never inferred from vendor.
    reports_tmb
        True  = the product is documented to report TMB.
        False = the product is documented not to report TMB.
        None  = UNRESOLVED. Not established by any retrieved source. Blocks
                pooled TMB rather than defaulting either way.
    tmb_measurand
        bTMB_PLASMA, tTMB_TISSUE, NONE (product reports no TMB) or UNRESOLVED.
    panel_footprint_mb
        Sequenced footprint in megabases when documented, else None.
    name_matchable
        Whether this row may be reached by matching a free-text assay name.
        False for rows whose only plausible name string is ambiguous across
        several products (bare 'Guardant360').
    aliases
        Normalized name fragments that identify this product. Matching picks
        the longest alias that occurs in the normalized assay name.
    evidence
        Source attribution. An empty string is a build-time error.
    """

    vendor: str
    product: str
    product_version: str
    specimen_class: str
    reports_tmb: Optional[bool]
    tmb_measurand: str
    panel_footprint_mb: Optional[float]
    name_matchable: bool
    aliases: Tuple[str, ...]
    evidence: str


CONTRACTS: Tuple[ProductContract, ...] = (
    ProductContract(
        vendor="GUARDANT",
        product="GuardantOMNI",
        product_version="v1",
        specimen_class=SPECIMEN_PLASMA,
        reports_tmb=True,
        tmb_measurand=MEASURAND_PLASMA,
        panel_footprint_mb=2.145,
        name_matchable=True,
        aliases=("GUARDANTOMNI", "GHOMNI"),
        evidence=(
            "500 genes, 2.145 Mb genomic coverage (1.0 Mb coding). TMB "
            "algorithm counts somatic SNVs including synonymous plus indels "
            "at all VAFs, optimised to 0.3% maximum VAF, with putative clonal "
            "haematopoiesis variants excluded from a curated database. Used "
            "for bTMB in MYSTIC (NCT02453282) at a 20 mut/Mb cutoff."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="Guardant360 (plasma LDT)",
        product_version="v1",
        specimen_class=SPECIMEN_PLASMA,
        reports_tmb=True,
        tmb_measurand=MEASURAND_PLASMA,
        panel_footprint_mb=1.0,
        # Not name-matchable: the only string that would reach this row is
        # bare 'Guardant360', which is ambiguous across the CDx, TissueNext
        # and Response products. Reachable only via an explicit product field.
        name_matchable=False,
        aliases=(),
        evidence=(
            "bTMB derived across a 1.0 Mb genomic footprint from synonymous "
            "and non-synonymous SNVs and indels; assessed successfully in "
            "4,275/5,610 = 76.3% of samples; bTMB 16 mut/Mb corresponds to "
            "tTMB 10 mut/Mb in newly diagnosed advanced NSCLC."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="Guardant360 CDx",
        product_version="v1_P200010",
        specimen_class=SPECIMEN_PLASMA,
        reports_tmb=None,
        tmb_measurand=MEASURAND_UNRESOLVED,
        panel_footprint_mb=None,
        name_matchable=True,
        aliases=("GUARDANT360CDX", "GUARDANT360LIQUIDCDX"),
        evidence=(
            "FDA PMA P200010 (approved 2020-08-07; supplements S002, S010). "
            "Qualitative IVD reporting SNVs/indels in 55 genes, CNAs in 2 and "
            "fusions in 4, from cfDNA in Streck tubes. TMB is NOT among the "
            "listed outputs in any retrieved FDA document, so TMB-reporting "
            "capability is UNRESOLVED and must not be asserted."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="Guardant360 TissueNext",
        product_version="v1_84gene",
        specimen_class=SPECIMEN_TISSUE,
        reports_tmb=True,
        tmb_measurand=MEASURAND_TISSUE,
        panel_footprint_mb=None,
        name_matchable=True,
        aliases=("GUARDANT360TISSUENEXT", "TISSUENEXT"),
        evidence=(
            "FFPE tissue, tumour content >=5% nuclei required. Reports TMB in "
            "mutations per megabase, MSI status and PD-L1. 84-gene "
            "configuration documented before the 2024 upgrade."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="Guardant360 TissueNext",
        product_version="v2_498gene",
        specimen_class=SPECIMEN_TISSUE,
        reports_tmb=True,
        tmb_measurand=MEASURAND_TISSUE,
        panel_footprint_mb=None,
        name_matchable=True,
        aliases=("GUARDANT360TISSUENEXT", "TISSUENEXT"),
        evidence=(
            "FFPE tissue. 498-gene configuration documented after the 2024 "
            "upgrade. Same specimen class and measurand as v1_84gene; gene "
            "count and therefore footprint differ."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="TissueGUARDANT360",
        product_version="v1",
        specimen_class=SPECIMEN_TISSUE,
        reports_tmb=True,
        tmb_measurand=MEASURAND_TISSUE,
        panel_footprint_mb=None,
        name_matchable=True,
        aliases=("TISSUEGUARDANT360",),
        evidence=(
            "Distinct product from Guardant360 TissueNext: 741 DNA genes and "
            "367 RNA genes, reporting TMB, MSI, promoter methylation across "
            "48 genes, HRD and HLA genotyping."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="Guardant Reveal",
        product_version="v1",
        specimen_class=SPECIMEN_PLASMA,
        reports_tmb=False,
        tmb_measurand=MEASURAND_NONE,
        panel_footprint_mb=0.5,
        name_matchable=True,
        aliases=("GUARDANTREVEAL", "REVEAL"),
        evidence=(
            "Tissue-free MRD/recurrence test, formerly LUNAR-1. Methylation "
            "based, >20,000 epigenomic signals; outputs ctDNA detected / not "
            "detected and, when detectable, a tumour fraction. CPT PLA 0569U. "
            "Combines a fixed ~500 kb targeted panel with methylation. No TMB "
            "output in any retrieved source. Methodological corroboration: "
            "TMB accuracy is compromised when bait size is below 0.5 Mb "
            "(Chalmers et al.), which is exactly this footprint."
        ),
    ),
    ProductContract(
        vendor="GUARDANT",
        product="Guardant360 Response",
        product_version="v1",
        specimen_class=SPECIMEN_PLASMA,
        reports_tmb=None,
        tmb_measurand=MEASURAND_UNRESOLVED,
        panel_footprint_mb=None,
        name_matchable=True,
        aliases=("GUARDANT360RESPONSE", "GUARDANTRESPONSE"),
        evidence=(
            "Plasma product. No TMB-reporting capability evidence retrieved; "
            "capability is UNRESOLVED and must not be asserted."
        ),
    ),
    ProductContract(
        vendor="FOUNDATION_MEDICINE",
        product="FoundationOne Liquid CDx",
        product_version="v1_bTMB",
        specimen_class=SPECIMEN_PLASMA,
        reports_tmb=True,
        tmb_measurand=MEASURAND_PLASMA,
        panel_footprint_mb=1.14,
        name_matchable=True,
        aliases=("FOUNDATIONONELIQUIDCDX", "F1LIQUIDCDX", "FMIBTMB"),
        evidence=(
            "394 genes, 1.14 Mb. Validated to report blood TMB. Absolute TMB "
            "values differ from GuardantOMNI on the same specimen class due "
            "to depth, algorithm and allele-frequency cutoff, so the two are "
            "not interchangeable even though both are bTMB_PLASMA."
        ),
    ),
    ProductContract(
        vendor="FOUNDATION_MEDICINE",
        product="FoundationOne CDx",
        product_version="v1",
        specimen_class=SPECIMEN_TISSUE,
        reports_tmb=True,
        tmb_measurand=MEASURAND_TISSUE,
        panel_footprint_mb=None,
        name_matchable=True,
        aliases=("FOUNDATIONONECDX", "F1CDX", "FOUNDATIONONE"),
        evidence=(
            "Tissue comprehensive genomic profiling assay. Clinical and "
            "analytical validation (Milbury et al., PLOS ONE 2022, "
            "doi:10.1371/journal.pone.0264138) reports clinically validated "
            "analytical performance for TMB and supports use as a companion "
            "diagnostic for pembrolizumab in TMB-high tumours. FoundationOne "
            "CDx TMB thresholds are used prospectively in MyPathway "
            "(doi:10.1158/2159-8290.cd-21-0450, TMB >=16 vs 10-16 mut/Mb). "
            "Footprint not sourced here and therefore withheld."
        ),
    ),
)


# --------------------------------------------------------------------------
# Build-time integrity checks. These run at import so a malformed table can
# never reach production silently.
# --------------------------------------------------------------------------
def _validate_table(rows: Tuple[ProductContract, ...]) -> None:
    seen: set = set()
    for c in rows:
        key = (c.product, c.product_version)
        if key in seen:
            raise ValueError(f"duplicate product contract key: {key}")
        seen.add(key)
        if not c.evidence.strip():
            raise ValueError(f"contract {key} has empty evidence")
        if c.specimen_class not in (SPECIMEN_PLASMA, SPECIMEN_TISSUE):
            raise ValueError(f"contract {key} has invalid specimen_class")
        if c.reports_tmb is True and c.tmb_measurand not in (
            MEASURAND_PLASMA,
            MEASURAND_TISSUE,
        ):
            raise ValueError(
                f"contract {key} claims reports_tmb=True with measurand "
                f"{c.tmb_measurand!r}"
            )
        if c.reports_tmb is False and c.tmb_measurand != MEASURAND_NONE:
            raise ValueError(
                f"contract {key} claims reports_tmb=False with measurand "
                f"{c.tmb_measurand!r}"
            )
        if c.reports_tmb is None and c.tmb_measurand != MEASURAND_UNRESOLVED:
            raise ValueError(
                f"contract {key} has unresolved capability but measurand "
                f"{c.tmb_measurand!r}"
            )
        if c.specimen_class == SPECIMEN_PLASMA and c.tmb_measurand == \
                MEASURAND_TISSUE:
            raise ValueError(f"contract {key} pairs PLASMA with tissue TMB")
        if c.specimen_class == SPECIMEN_TISSUE and c.tmb_measurand == \
                MEASURAND_PLASMA:
            raise ValueError(f"contract {key} pairs TISSUE with plasma TMB")
        if c.name_matchable and not c.aliases:
            raise ValueError(f"contract {key} is name_matchable with no alias")
        if not c.name_matchable and c.aliases:
            raise ValueError(
                f"contract {key} is not name_matchable but declares aliases"
            )
        if c.panel_footprint_mb is not None and c.panel_footprint_mb <= 0:
            raise ValueError(f"contract {key} has non-positive footprint")


_validate_table(CONTRACTS)


def get_contract(
    product: Optional[str], product_version: Optional[str] = None
) -> Optional[ProductContract]:
    """Exact lookup by product name, optionally pinned to a version."""
    if not isinstance(product, str) or not product.strip():
        return None
    target = normalize_assay_name(product)
    hits = [c for c in CONTRACTS if normalize_assay_name(c.product) == target]
    if not hits:
        return None
    if product_version is None:
        return _collapse_versions(hits)
    for c in hits:
        if c.product_version == product_version:
            return c
    return None


def _collapse_versions(
    hits: List[ProductContract],
) -> Optional[ProductContract]:
    """Reduce several versions of one product to a single usable contract.

    If every version agrees on specimen class, TMB capability and measurand,
    return a synthesized AMBIGUOUS-version contract with footprint dropped,
    because footprint is the field that actually differs. If the versions
    disagree on anything material, return None so the caller routes the record
    to adjudication instead of picking one.
    """
    if not hits:
        return None
    if len(hits) == 1:
        return hits[0]
    first = hits[0]
    material = {
        (c.vendor, c.specimen_class, c.reports_tmb, c.tmb_measurand)
        for c in hits
    }
    if len(material) != 1:
        return None
    footprints = {c.panel_footprint_mb for c in hits}
    return ProductContract(
        vendor=first.vendor,
        product=first.product,
        product_version=VERSION_AMBIGUOUS,
        specimen_class=first.specimen_class,
        reports_tmb=first.reports_tmb,
        tmb_measurand=first.tmb_measurand,
        panel_footprint_mb=(
            footprints.pop() if len(footprints) == 1 else None
        ),
        name_matchable=first.name_matchable,
        aliases=first.aliases,
        evidence=(
            f"version ambiguous across {len(hits)} documented revisions of "
            f"{first.product}; specimen class, TMB capability and measurand "
            f"agree across versions, footprint does not and is withheld"
        ),
    )


def match_contract_by_name(assay_name: Optional[str]) -> Optional[ProductContract]:
    """Resolve a free-text assay name to exactly one product contract.

    Matching is longest-alias-first over name_matchable rows only. Bare
    'Guardant360' has no alias in the table and therefore never matches, which
    is the required behaviour: it is ambiguous across the CDx, TissueNext and
    Response products, which differ in specimen class AND in TMB capability.
    """
    norm = normalize_assay_name(assay_name)
    if not norm:
        return None

    best_alias = ""
    for c in CONTRACTS:
        if not c.name_matchable:
            continue
        for alias in c.aliases:
            if alias and alias in norm and len(alias) > len(best_alias):
                best_alias = alias
    if not best_alias:
        return None

    hits = [
        c
        for c in CONTRACTS
        if c.name_matchable and best_alias in c.aliases
    ]
    return _collapse_versions(hits)


def contract_to_dict(c: Optional[ProductContract]) -> Dict[str, Any]:
    """Serialise a contract for embedding in a provenance record."""
    if c is None:
        return {
            "vendor": None,
            "product": "UNRESOLVED",
            "product_version": "UNRESOLVED",
            "specimen_class": SPECIMEN_UNRESOLVED,
            "reports_tmb": None,
            "tmb_measurand": MEASURAND_UNRESOLVED,
            "panel_footprint_mb": None,
            "evidence": None,
        }
    return {
        "vendor": c.vendor,
        "product": c.product,
        "product_version": c.product_version,
        "specimen_class": c.specimen_class,
        "reports_tmb": c.reports_tmb,
        "tmb_measurand": c.tmb_measurand,
        "panel_footprint_mb": c.panel_footprint_mb,
        "evidence": c.evidence,
    }
