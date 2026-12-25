"""Request → primary gene, cancer type, disease string."""

from __future__ import annotations

from typing import Optional

from ..models import SyntheticLethalityRequest, SLOptions

from .constants import _DDR_PRIORITY


def normalize_cancer_type(disease: str) -> str:
    raw = (disease or "ovary").lower()
    if "ovarian" in raw:
        return "ovary"
    if "breast" in raw:
        return "breast"
    if "lung" in raw:
        return "lung"
    if "colon" in raw or "colorectal" in raw or "bowel" in raw:
        return "bowel"
    if "melanoma" in raw or "skin" in raw:
        return "skin"
    if "prostate" in raw:
        return "prostate"
    return raw.replace("_cancer", "").replace("_tumor", "").strip() or "ovary"


def disease_from_cancer_type(cancer_type: str, request_disease: str) -> str:
    if (request_disease or "").strip():
        return request_disease.strip()
    ct = (cancer_type or "").lower()
    if ct == "ovary":
        return "ovarian_cancer"
    if ct == "breast":
        return "breast_cancer"
    if ct == "lung":
        return "lung_cancer"
    if ct == "bowel":
        return "colorectal_cancer"
    if ct == "skin":
        return "melanoma"
    if ct == "prostate":
        return "prostate_cancer"
    return ct or "unknown"


def resolve_primary_gene(
    request: SyntheticLethalityRequest,
    allowed_genes: Optional[list] = None,
) -> str:
    genes = [m.gene for m in request.mutations if m.gene]
    if allowed_genes is not None:
        allowed = {str(g).upper() for g in allowed_genes if g}
        genes = [g for g in genes if g.upper() in allowed]
    if not genes:
        return ""
    opts = request.options or SLOptions()
    if getattr(opts, "primary_sl_gene", None):
        g = opts.primary_sl_gene.strip().upper()
        if g in {x.upper() for x in genes}:
            return next(x for x in genes if x.upper() == g)
    upper_set = {g.upper(): g for g in genes}
    for pref in _DDR_PRIORITY:
        if pref.upper() in upper_set:
            return upper_set[pref.upper()]
    return genes[0]
