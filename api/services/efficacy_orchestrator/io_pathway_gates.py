"""
IO Pathway-Based Gates v0.2
============================
Applies IO boost for checkpoint inhibitors. Now uses Zeta IO Profile Card
for domain-aware scoring and prevents boosting in unvalidated domains.

Priority order (mutually exclusive, highest priority wins):
1. IO Profile Card + domain gate (boost only if can_boost=True)
2. Measured TMB ≥20 (1.35x) or TMB ≥10 (1.25x)
3. MSI-H (1.30x)
4. Hypermutator inference (flag only, no boost)
"""
import logging
from typing import Dict, Any, Optional, List, Tuple, Set
import pandas as pd

from api.services.io_engine.profile_card import generate_io_profile_card
from api.services.io_engine.domain_registry import DomainStatus

logger = logging.getLogger(__name__)

HYPERMUTATOR_GENES: Set[str] = {"MBD4", "POLE", "POLD1"}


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
    """
    io_boost = 1.0
    rationale: Dict[str, Any] = {
        "gate": None,
        "verdict": "NO_BOOST",
        "boost": 1.0,
        "reason": "No IO boost signals detected",
    }

    tmb = tumor_context.get("tmb")
    msi_status = tumor_context.get("msi_status")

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
    # PRIORITY 2: TMB BOOST
    # ==================================================================
    if io_boost == 1.0 and tmb is not None:
        if tmb >= 20:
            io_boost = 1.35
            rationale = {
                "gate": "IO_TMB_BOOST",
                "verdict": "BOOSTED",
                "boost": 1.35,
                "tmb": tmb,
                "reason": f"TMB-high (≥20): {tmb:.1f} mut/Mb → 1.35x boost",
            }
        elif tmb >= 10:
            io_boost = 1.25
            rationale = {
                "gate": "IO_TMB_BOOST",
                "verdict": "BOOSTED",
                "boost": 1.25,
                "tmb": tmb,
                "reason": f"TMB-intermediate (≥10): {tmb:.1f} mut/Mb → 1.25x boost",
            }

    # ==================================================================
    # PRIORITY 3: MSI-H BOOST
    # ==================================================================
    if io_boost == 1.0 and msi_status and str(msi_status).upper() in ("MSI-H", "MSI-HIGH"):
        io_boost = 1.30
        rationale = {
            "gate": "IO_MSI_BOOST",
            "verdict": "BOOSTED",
            "boost": 1.30,
            "msi_status": msi_status,
            "reason": f"MSI-High ({msi_status}) → 1.30x boost",
        }

    # ==================================================================
    # PRIORITY 4: HYPERMUTATOR FLAG (no boost)
    # ==================================================================
    if io_boost == 1.0 and tmb is None:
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
            rationale = {
                "gate": "IO_HYPERMUTATOR_FLAG",
                "verdict": "SUSPECTED_HYPERMUTATION",
                "boost": 1.0,
                "hypermutator_genes": list(hits),
                "reason": (
                    f"Hypermutator gene ({', '.join(hits)}) with unknown TMB. "
                    "Recommend measuring TMB/MSI."
                ),
                "action": "MEASURE_TMB_MSI",
            }

    return io_boost, rationale
