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

_MSI_H_TOKENS = {"MSI-H", "MSI-HIGH", "MSI_H", "MSIH", "MSI HIGH"}

TMB_HIGH_MUT_PER_MB = 20.0
TMB_INTERMEDIATE_MUT_PER_MB = 10.0
BOOST_TMB_HIGH = 1.35
BOOST_TMB_INTERMEDIATE = 1.25
BOOST_MSI_H = 1.30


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

    # Provenance. Present => enforced strictly. Absent => NOT withheld on
    # provenance grounds.
    #
    # FAIL-OPEN PATH, NAMED RATHER THAN HIDDEN: TumorContext only populates
    # assay_provenance when assay input exists, so requiring
    # eligible_for_pooled_tmb is True unconditionally would withhold TMB for
    # every legacy context that never named an assay, i.e. most of the
    # existing corpus. Closing it is a one-line change.
    prov = tumor_context.get("assay_provenance")
    if isinstance(prov, dict):
        detail["assay_provenance_verdict"] = prov.get("verdict")
        if prov.get("requires_adjudication") is True:
            return (TMB_STATUS_WITHHELD, WITHHELD_PROVENANCE_ADJUDICATION,
                    None, detail)
        if prov.get("eligible_for_pooled_tmb") is False:
            return TMB_STATUS_WITHHELD, WITHHELD_NOT_POOLABLE, None, detail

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
    if io_boost == 1.0 and tmb_status == TMB_STATUS_VALID and tmb_value is not None:
        if tmb_value >= TMB_HIGH_MUT_PER_MB:
            io_boost = BOOST_TMB_HIGH
            rationale.update({
                "gate": "IO_TMB_BOOST",
                "verdict": "BOOSTED",
                "boost": BOOST_TMB_HIGH,
                "io_boost": BOOST_TMB_HIGH,
                "io_boost_source": SOURCE_TMB,
                "tmb": tmb_value,
                "reason": f"TMB-high (≥20): {tmb_value:.1f} mut/Mb → 1.35x boost",
            })
        elif tmb_value >= TMB_INTERMEDIATE_MUT_PER_MB:
            io_boost = BOOST_TMB_INTERMEDIATE
            rationale.update({
                "gate": "IO_TMB_BOOST",
                "verdict": "BOOSTED",
                "boost": BOOST_TMB_INTERMEDIATE,
                "io_boost": BOOST_TMB_INTERMEDIATE,
                "io_boost_source": SOURCE_TMB,
                "tmb": tmb_value,
                "reason": (f"TMB-intermediate (≥10): {tmb_value:.1f} mut/Mb "
                           f"→ 1.25x boost"),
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
