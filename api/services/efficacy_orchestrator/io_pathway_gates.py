"""
IO Pathway-Based Gates v0.3
============================
Applies IO boost for checkpoint inhibitors. Uses the Zeta IO Profile Card for
domain-aware scoring and prevents boosting in unvalidated domains.

INDEPENDENT CANDIDATE MODEL (v0.3)
----------------------------------
v0.2 evaluated signals in a fall-through chain in which an invalid TMB could
still claim the boost slot, and in which suppressing TMB also suppressed
everything below it. Both halves of that were wrong.

Each biomarker is now scored into a candidate independently, and precedence is
applied only among the candidates that survived validation:

    valid TMB >= 20                 -> candidate 1.35  source=TMB
    valid TMB >= 10                 -> candidate 1.25  source=TMB
    TMB withheld or absent          -> NO TMB candidate; tmb_signal_status
                                       records why
    independent MSI-H               -> candidate 1.30  source=MSI_H
    boostable IO profile card       -> candidate 1.35 / 1.20 source=IO_PATHWAY

Precedence among surviving candidates is unchanged and remains the locked
policy: IO_PATHWAY > TMB > MSI_H > hypermutator flag. Therefore:

    valid TMB-high + valid MSI-H      -> 1.35, source TMB      (unchanged)
    withheld TMB   + valid MSI-H      -> 1.30, source MSI_H    (new; v0.2 gave
                                         1.35 off an excluded number, or 1.0)
    withheld TMB   + no other signal  -> 1.00, source NONE

An invalid TMB withholds ONLY the TMB signal. It never suppresses an
independently valid biomarker.

WHY THE NUMBER IS NEVER READ DIRECTLY
-------------------------------------
Red-team defect 6: cap_biological_tmb ran with strict_cap=True in production,
so a 5000 mut/Mb input returned tmb_out=1000.0 with excluded=True — and
1000.0 still satisfied `tmb >= 20`. An excluded record bought a 1.35x
immunotherapy boost. The raw value is now reached only through
classify_tmb_signal(), which reports VALID / WITHHELD / ABSENT. A withheld
1500 or 5000 can never reach the >= 20 comparison.

If the caller did not run the value through the guard (a plain dict rather
than a TumorContext), the guard is applied here inline. cap_biological_tmb is
pure and cheap, so there is no path on which an unguarded number reaches the
comparison.

Priority order (highest wins):
1. IO Profile Card + domain gate (boost only if can_boost=True)
2. Valid measured TMB >=20 (1.35x) or >=10 (1.25x)
3. Independent MSI-H (1.30x)
4. Hypermutator inference (flag only, no boost)
"""
import logging
import math
from typing import Dict, Any, Optional, List, Tuple, Set

import pandas as pd

from api.services.io_engine.profile_card import generate_io_profile_card
from api.services.io_engine.domain_registry import DomainStatus
from api.services.tmb_guard import cap_biological_tmb
from api.services.tmb_guard.assay_provenance import resolve_assay_provenance

logger = logging.getLogger(__name__)

HYPERMUTATOR_GENES: Set[str] = {"MBD4", "POLE", "POLD1"}

# ------------------------------------------------------------------ vocab
TMB_STATUS_VALID = "VALID"
TMB_STATUS_WITHHELD = "WITHHELD"
TMB_STATUS_ABSENT = "ABSENT"

SOURCE_IO_PATHWAY = "IO_PATHWAY"
SOURCE_TMB = "TMB"
SOURCE_MSI_H = "MSI_H"
SOURCE_NONE = "NONE"

MSI_STATUS_H = "MSI_H"
MSI_STATUS_NOT_H = "NOT_MSI_H"
MSI_STATUS_UNKNOWN = "UNKNOWN"

# Withheld reasons. Ordered most specific first in classify_tmb_signal().
WITHHELD_TMB_NON_NUMERIC = "TMB_NON_NUMERIC"
WITHHELD_TMB_GUARD_CAPPED = "TMB_GUARD_CAPPED"
WITHHELD_TMB_GUARD_EXCLUDED = "TMB_GUARD_EXCLUDED"
WITHHELD_PROVENANCE_ADJUDICATION = "PROVENANCE_REQUIRES_ADJUDICATION"
WITHHELD_NOT_POOLABLE = "NOT_ELIGIBLE_FOR_POOLED_TMB"
# v0.4: absence of provenance is no longer a pass. A TMB value with no assay
# record cannot be attributed to a measurand or a panel footprint, so it has no
# interpretable threshold and is withheld rather than assumed to be tissue.
WITHHELD_ASSAY_PROVENANCE_MISSING = "ASSAY_PROVENANCE_MISSING"
# Provenance resolved and eligible, but the measurand is neither tissue nor
# plasma (NONE / UNRESOLVED / absent key). Fail closed rather than guess.
WITHHELD_MEASURAND_UNRESOLVED = "TMB_MEASURAND_UNRESOLVED"
# Plasma-specific: eligible bTMB whose product has no sourced cutoff here.
WITHHELD_PLASMA_THRESHOLD_NOT_SOURCED = "PLASMA_TMB_THRESHOLD_NOT_SOURCED"

_MSI_H_TOKENS = {"MSI-H", "MSI-HIGH", "MSI_H", "MSIH", "MSI HIGH"}

# TISSUE thresholds. These are tTMB_TISSUE cutoffs and are applied ONLY when
# the resolved measurand is tTMB_TISSUE. They are not generic TMB thresholds.
TMB_HIGH_MUT_PER_MB = 20.0
TMB_INTERMEDIATE_MUT_PER_MB = 10.0
BOOST_TMB_HIGH = 1.35
BOOST_TMB_INTERMEDIATE = 1.25
BOOST_MSI_H = 1.30

# ------------------------------------------------------- plasma bTMB policy
# Deliberately EMPTY of generic entries. Plasma bTMB cutoffs are product- AND
# disease-specific, and no single global plasma number is defensible:
#
#   GuardantOMNI bTMB >= 20 mut/Mb   MYSTIC (NCT02453282), NSCLC
#   GuardantOMNI pTMB >= 28 mut/Mb   CO.26, CRC -- already encoded elsewhere in
#                                    this repo (api/routers/ceacam5_demo.py)
#   Guardant360 LDT  bTMB 16 ~ tTMB 10 mut/Mb, newly diagnosed advanced NSCLC
#
# The same vendor and the same measurand therefore take 20 in NSCLC and 28 in
# CRC. classify_tmb_signal() receives no disease context, so it cannot select
# between them, and inventing a global plasma cutoff would fabricate a number
# no source supports. Until a (vendor, product) entry is added WITH a disease
# key threaded through, eligible plasma TMB is withheld.
#
# Key:   (vendor, product)
# Value: {"disease": {"high": float, "intermediate": float, "evidence": str}}
_PLASMA_TMB_POLICY: Dict[Tuple[str, str], Dict[str, Any]] = {}


def _panel_size_from_context(tumor_context: Dict[str, Any]) -> Optional[float]:
    """Best-effort footprint lookup. Never raises; None means not supplied."""
    metrics = tumor_context.get("tmb_metrics")
    if isinstance(metrics, dict):
        return metrics.get("panel_size_mb")
    return getattr(metrics, "panel_size_mb", None) if metrics is not None else None


def classify_tmb_signal(
    tumor_context: Dict[str, Any],
) -> Tuple[str, Optional[str], Optional[float], Dict[str, Any]]:
    """Decide whether the TMB signal may be used, and why not when it may not.

    Returns
    -------
    (status, withheld_reason, usable_value, detail)
        status          VALID | WITHHELD | ABSENT
        withheld_reason None unless status is WITHHELD
        usable_value    float, only when status is VALID; None otherwise
        detail          audit fields (guard flag, provenance verdict, source
                        of the guard record)

    The usable value is returned ONLY for VALID. Callers cannot accidentally
    compare a withheld number because they are never handed one.
    """
    detail: Dict[str, Any] = {
        "tmb_guard_flag": None,
        "tmb_guard_source": None,
        "assay_provenance_verdict": None,
        "assay_provenance_source": None,
        # Populated only when provenance resolves. Absent thresholds are how a
        # caller can tell that no comparison was authorised.
        "tmb_measurand": None,
        "tmb_threshold_high": None,
        "tmb_threshold_intermediate": None,
        "tmb_threshold_basis": None,
    }

    raw = tumor_context.get("tmb")
    if raw is None:
        return TMB_STATUS_ABSENT, None, None, detail

    guard = tumor_context.get("tmb_guard")
    if isinstance(guard, dict) and guard.get("flag") is not None:
        detail["tmb_guard_source"] = "context"
    else:
        # No guard record on the context: this is a plain dict that never went
        # through TumorContext. Guard it here rather than trusting the number.
        guard = cap_biological_tmb(
            raw,
            panel_size_mb=_panel_size_from_context(tumor_context),
            strict_cap=False,
        )
        detail["tmb_guard_source"] = "computed_inline"

    detail["tmb_guard_flag"] = guard.get("flag")

    if guard.get("flag") == "MISSING":
        return TMB_STATUS_ABSENT, None, None, detail
    if guard.get("flag") == "NON_NUMERIC":
        return TMB_STATUS_WITHHELD, WITHHELD_TMB_NON_NUMERIC, None, detail
    # Capped before excluded: capping is the more specific fact and names the
    # exact v0.2 failure, where a capped 1000.0 still cleared the >=20 gate.
    if guard.get("capped") is True:
        return TMB_STATUS_WITHHELD, WITHHELD_TMB_GUARD_CAPPED, None, detail
    if guard.get("excluded") is True:
        return TMB_STATUS_WITHHELD, WITHHELD_TMB_GUARD_EXCLUDED, None, detail

    # ------------------------------------------------------------ provenance
    # FAIL-CLOSED (v0.4). The v0.3 fail-open is closed here: an absent
    # assay_provenance no longer skips provenance enforcement.
    #
    # Rationale for closing it rather than grandfathering: a bare TMB number
    # carries no measurand and no panel footprint, so there is no threshold it
    # can legitimately be compared against. Treating it as tissue silently
    # assumed the most permissive interpretation of an unknown assay. The size
    # of the affected corpus is a migration cost, recorded in
    # scripts/provenance_failclosed_blast_radius.py, not a reason to keep the
    # gate open.
    prov = tumor_context.get("assay_provenance")
    if isinstance(prov, dict):
        detail["assay_provenance_source"] = "context"
    else:
        # Mirror of the inline TMB guard above. TumorContext resolves
        # provenance during validation, but the production caller in
        # sporadic_gates passes a plain dict that never met the schema. If such
        # a dict NAMES its assay, the provenance is derivable and withholding
        # on "missing" would be wrong -- and would make the ordered upstream
        # backfill ineffective for that path, since adding assay_name would
        # have no effect. Absent any assay identifier, it stays missing.
        if any(tumor_context.get(k) is not None for k in
               ("assay_name", "assay_product", "assay_specimen_text",
                "metadata_is_guardant")):
            prov = resolve_assay_provenance(
                assay_name=tumor_context.get("assay_name"),
                metadata_is_guardant=tumor_context.get("metadata_is_guardant"),
                specimen_type=tumor_context.get("assay_specimen_text"),
                product=tumor_context.get("assay_product"),
                product_version=tumor_context.get("assay_product_version"),
            )
            detail["assay_provenance_source"] = "computed_inline"
        else:
            return (TMB_STATUS_WITHHELD, WITHHELD_ASSAY_PROVENANCE_MISSING,
                    None, detail)

    detail["assay_provenance_verdict"] = prov.get("verdict")
    if prov.get("requires_adjudication") is True:
        return (TMB_STATUS_WITHHELD, WITHHELD_PROVENANCE_ADJUDICATION,
                None, detail)
    # `is not True` rather than `is False`: a missing or null eligibility field
    # is an unanswered question, not a yes.
    if prov.get("eligible_for_pooled_tmb") is not True:
        return TMB_STATUS_WITHHELD, WITHHELD_NOT_POOLABLE, None, detail

    # ------------------------------------------------------------- measurand
    # Thresholds are selected by measurand and returned in `detail`, so the
    # caller cannot apply a tissue cutoff to a plasma value: it never sees one.
    measurand = prov.get("tmb_measurand")
    detail["tmb_measurand"] = measurand

    if measurand == "tTMB_TISSUE":
        detail["tmb_threshold_high"] = TMB_HIGH_MUT_PER_MB
        detail["tmb_threshold_intermediate"] = TMB_INTERMEDIATE_MUT_PER_MB
        detail["tmb_threshold_basis"] = "tissue_tTMB"
    elif measurand == "bTMB_PLASMA":
        policy = _PLASMA_TMB_POLICY.get(
            (prov.get("vendor"), prov.get("product"))
        )
        if not policy:
            # No tissue-threshold reuse. Nothing to compare against => withheld.
            return (TMB_STATUS_WITHHELD, WITHHELD_PLASMA_THRESHOLD_NOT_SOURCED,
                    None, detail)
        detail["tmb_threshold_high"] = policy["high"]
        detail["tmb_threshold_intermediate"] = policy["intermediate"]
        detail["tmb_threshold_basis"] = "plasma_bTMB:%s" % policy.get(
            "evidence", "unsourced")
    else:
        return (TMB_STATUS_WITHHELD, WITHHELD_MEASURAND_UNRESOLVED,
                None, detail)

    value = guard.get("tmb_out")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return TMB_STATUS_WITHHELD, WITHHELD_TMB_NON_NUMERIC, None, detail
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        return TMB_STATUS_WITHHELD, WITHHELD_TMB_NON_NUMERIC, None, detail

    return TMB_STATUS_VALID, None, value, detail


def classify_msi_signal(tumor_context: Dict[str, Any]) -> str:
    """MSI-H / not / unknown, computed independently of the TMB verdict."""
    msi_status = tumor_context.get("msi_status")
    if msi_status is None or msi_status == "":
        return MSI_STATUS_UNKNOWN
    token = str(msi_status).strip().upper()
    if token in _MSI_H_TOKENS:
        return MSI_STATUS_H
    return MSI_STATUS_NOT_H


def apply_io_boost(
    tumor_context: Dict[str, Any],
    expression_data: Optional[pd.DataFrame] = None,
    germline_mutations: Optional[List[Dict[str, Any]]] = None,
    cancer_type: Optional[str] = None,
) -> Tuple[float, Dict[str, Any]]:
    """
    Apply IO boost with multi-signal integration.

    Returns:
        (io_boost_factor, rationale_dict)

    The tuple signature is unchanged so no caller breaks. Five fields are added
    to the rationale dict: io_boost, io_boost_source, tmb_signal_status,
    tmb_withheld_reason, independent_msi_status.
    """
    io_boost = 1.0

    tmb_status, tmb_withheld_reason, tmb_value, tmb_detail = \
        classify_tmb_signal(tumor_context)
    msi_state = classify_msi_signal(tumor_context)
    raw_tmb = tumor_context.get("tmb")

    rationale: Dict[str, Any] = {
        "gate": None,
        "verdict": "NO_BOOST",
        "boost": 1.0,
        "reason": "No IO boost signals detected",
        # -- independent-candidate audit fields
        "io_boost": 1.0,
        "io_boost_source": SOURCE_NONE,
        "tmb_signal_status": tmb_status,
        "tmb_withheld_reason": tmb_withheld_reason,
        "independent_msi_status": msi_state,
        "tmb_guard_flag": tmb_detail["tmb_guard_flag"],
        "tmb_guard_source": tmb_detail["tmb_guard_source"],
        "assay_provenance_verdict": tmb_detail["assay_provenance_verdict"],
        "assay_provenance_source": tmb_detail.get("assay_provenance_source"),
        "tmb_measurand": tmb_detail.get("tmb_measurand"),
        "tmb_threshold_basis": tmb_detail.get("tmb_threshold_basis"),
    }

    if tmb_status == TMB_STATUS_WITHHELD:
        rationale["warnings"] = [
            "TMB_SIGNAL_WITHHELD: %s. The reported value %r is not used for "
            "any IO boost decision. Independently valid biomarkers are "
            "unaffected." % (tmb_withheld_reason, raw_tmb)
        ]

    # ==================================================================
    # PRIORITY 1: IO PROFILE CARD
    # ==================================================================
    if expression_data is not None:
        try:
            if isinstance(expression_data, pd.DataFrame):
                expr_dict = expression_data.iloc[:, 0].to_dict()
            elif isinstance(expression_data, dict):
                expr_dict = expression_data
            else:
                expr_dict = None

            if expr_dict is not None:
                card = generate_io_profile_card(expr_dict, cancer_type or "Unknown")
                rationale["io_profile_card"] = card

                if card.get("can_boost"):
                    # Melanoma (DIRECTIONAL): boost based on classification
                    overall = card.get("overall_classification", "IO_MIXED")
                    if overall == "IO_HOT":
                        io_boost = 1.35
                    elif overall == "IO_WARM":
                        io_boost = 1.20
                    # IO_MIXED / IO_COLD → no pathway boost, fall to TMB/MSI

                    if io_boost > 1.0:
                        rationale.update({
                            "gate": "IO_PATHWAY_BOOST",
                            "verdict": "BOOSTED",
                            "boost": io_boost,
                            "io_boost": io_boost,
                            "io_boost_source": SOURCE_IO_PATHWAY,
                            "reason": (
                                f"IO Profile: {overall} in {cancer_type} "
                                f"(domain=DIRECTIONAL). Boost {io_boost:.2f}x."
                            ),
                        })
                        return io_boost, rationale  # EXIT — no fall-through
                else:
                    # Non-boostable domain (Ovarian, Unknown)
                    rationale.update({
                        "gate": "IO_PROFILE_ONLY",
                        "verdict": card["domain_status"],
                        "boost": 1.0,
                        "reason": card["domain_message"],
                    })
                    # DO NOT return early — let TMB/MSI still apply
        except Exception as e:
            logger.warning(f"IO Profile Card generation failed: {e}")

    # ==================================================================
    # PRIORITY 2: TMB BOOST — only from a VALID signal
    # ==================================================================
    # tmb_value is None unless the classifier returned VALID, so a withheld
    # 1500 or 5000 is not merely skipped here, it is unavailable.
    # Thresholds come from the classifier's detail, never from module constants
    # directly, so a plasma measurand cannot be scored on a tissue cutoff.
    _t_high = tmb_detail.get("tmb_threshold_high")
    _t_int = tmb_detail.get("tmb_threshold_intermediate")
    if (io_boost == 1.0 and tmb_status == TMB_STATUS_VALID
            and tmb_value is not None
            and _t_high is not None and _t_int is not None):
        if tmb_value >= _t_high:
            io_boost = BOOST_TMB_HIGH
            rationale.update({
                "gate": "IO_TMB_BOOST",
                "verdict": "BOOSTED",
                "boost": BOOST_TMB_HIGH,
                "io_boost": BOOST_TMB_HIGH,
                "io_boost_source": SOURCE_TMB,
                "tmb": tmb_value,
                "reason": (f"TMB-high (≥{_t_high:g}, basis "
                           f"{tmb_detail.get('tmb_threshold_basis')}): "
                           f"{tmb_value:.1f} mut/Mb → 1.35x boost"),
            })
        elif tmb_value >= _t_int:
            io_boost = BOOST_TMB_INTERMEDIATE
            rationale.update({
                "gate": "IO_TMB_BOOST",
                "verdict": "BOOSTED",
                "boost": BOOST_TMB_INTERMEDIATE,
                "io_boost": BOOST_TMB_INTERMEDIATE,
                "io_boost_source": SOURCE_TMB,
                "tmb": tmb_value,
                "reason": (f"TMB-intermediate (≥{_t_int:g}, basis "
                           f"{tmb_detail.get('tmb_threshold_basis')}): "
                           f"{tmb_value:.1f} mut/Mb → 1.25x boost"),
            })

    # ==================================================================
    # PRIORITY 3: MSI-H BOOST — independent of the TMB verdict
    # ==================================================================
    # Reached when no TMB candidate won, INCLUDING when the TMB signal was
    # withheld. Withholding TMB must not suppress an independently valid
    # biomarker.
    if io_boost == 1.0 and msi_state == MSI_STATUS_H:
        io_boost = BOOST_MSI_H
        reason = f"MSI-High ({tumor_context.get('msi_status')}) → 1.30x boost"
        if tmb_status == TMB_STATUS_WITHHELD:
            reason += (f" (TMB signal withheld: {tmb_withheld_reason}; MSI-H "
                       f"is an independent biomarker and is unaffected)")
        rationale.update({
            "gate": "IO_MSI_BOOST",
            "verdict": "BOOSTED",
            "boost": BOOST_MSI_H,
            "io_boost": BOOST_MSI_H,
            "io_boost_source": SOURCE_MSI_H,
            "msi_status": tumor_context.get("msi_status"),
            "reason": reason,
        })

    # ==================================================================
    # PRIORITY 4: HYPERMUTATOR FLAG (no boost)
    # ==================================================================
    # Extended from "tmb is None" to "no usable TMB signal". A POLE-mutant
    # case whose TMB was withheld still needs MEASURE_TMB_MSI surfaced.
    if io_boost == 1.0 and tmb_status in (TMB_STATUS_ABSENT, TMB_STATUS_WITHHELD):
        mutated_genes: Set[str] = set()

        if tumor_context.get("mutations"):
            for m in tumor_context["mutations"]:
                gene = (m.get("gene") or m.get("hugoGeneSymbol") or "").upper()
                if gene:
                    mutated_genes.add(gene)

        if germline_mutations:
            for m in germline_mutations:
                gene = (m.get("gene") or "").upper()
                if gene:
                    mutated_genes.add(gene)

        if tumor_context.get("germline"):
            for m in tumor_context["germline"].get("mutations", []):
                gene = (m.get("gene") or "").upper()
                if gene:
                    mutated_genes.add(gene)

        hits = mutated_genes & HYPERMUTATOR_GENES
        if hits:
            tmb_clause = ("unknown TMB" if tmb_status == TMB_STATUS_ABSENT
                          else "withheld TMB (%s)" % tmb_withheld_reason)
            rationale.update({
                "gate": "IO_HYPERMUTATOR_FLAG",
                "verdict": "SUSPECTED_HYPERMUTATION",
                "boost": 1.0,
                "io_boost": 1.0,
                "io_boost_source": SOURCE_NONE,
                "hypermutator_genes": list(hits),
                "reason": (
                    f"Hypermutator gene ({', '.join(hits)}) with {tmb_clause}. "
                    "Recommend measuring TMB/MSI."
                ),
                "action": "MEASURE_TMB_MSI",
            })

    rationale["boost"] = io_boost
    rationale["io_boost"] = io_boost
    return io_boost, rationale
