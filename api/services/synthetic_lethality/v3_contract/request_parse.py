"""Request → primary gene, cancer type, disease string."""

from __future__ import annotations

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


def resolve_primary_gene(request: SyntheticLethalityRequest) -> str:
    genes = [m.gene for m in request.mutations if m.gene]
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


def resolve_primary_mutation(request: SyntheticLethalityRequest, primary_gene: str):
    """Return the MutationInput for the resolved primary gene (or None)."""
    if not primary_gene:
        return None
    pg = primary_gene.upper()
    for m in request.mutations:
        if (m.gene or "").upper() == pg:
            return m
    return None


def derive_mutation_type(request: SyntheticLethalityRequest, primary_gene: str) -> str:
    """
    Hybrid mutation_type routing for cell-line stratification.

    Precedence:
      1. Explicit caller override on SLOptions.mutation_type (honored verbatim).
      2. Derive from the primary variant's functional consequence, reusing the
         SAME classifier as the essentiality scorer (no parallel logic):
           - truncating / frameshift / splice   -> 'loss_of_function'
           - known hotspot (activating/oncogene) -> 'any_mutation'
           - missense-only (VUS-like)            -> 'any_mutation'
           - no variant detail                   -> 'loss_of_function'
             (SL is fundamentally a loss-of-function relationship; querying
              ALL mutations dilutes the signal with passengers/VUS — see
              BRCA2 validation: PARP1 delta -0.008 [ANY] vs -0.071 [LOF]).

    Returns a MutationType enum *value* string accepted by get_mutant_wt_lines.
    """
    opts = request.options or SLOptions()
    override = getattr(opts, "mutation_type", None)
    if override:
        val = override.value if hasattr(override, "value") else str(override)
        return val

    mut = resolve_primary_mutation(request, primary_gene)
    if mut is None:
        return "loss_of_function"

    # Reuse the scorer's validated flag classifier (consequence OR hgvs_p based).
    from ..essentiality_scorer import EssentialityScorer

    flags = EssentialityScorer._get_variant_flags(EssentialityScorer.__new__(EssentialityScorer), mut)
    if flags.get("truncation") or flags.get("frameshift") or flags.get("splice"):
        return "loss_of_function"
    if flags.get("hotspot"):
        return "any_mutation"
    if flags.get("missense"):
        return "any_mutation"
    return "loss_of_function"
