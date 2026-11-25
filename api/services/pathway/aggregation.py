"""
Pathway Aggregation: Unweighted variant-to-pathway disruption aggregation.

All `HOTSPOT_GENES` hardcoding and prompt-dictated cross-pathway linear coupling weights
(`0.28 * ber + 0.18 * hrr + 0.10 * tp53`, `0.22 * hrr + 0.14 * ber + ...`) have been removed.
Every variant uses `calibrated_seq_percentile` (when present, else `sequence_disruption`)
uniformly across unweighted binary (`1.0`) ontology pathway memberships.
"""
from __future__ import annotations

from typing import Any, Dict, List


def aggregate_pathways(seq_scores: List[Dict[str, Any]]) -> Dict[str, float]:
    """
    Aggregate sequence disruption percentiles into unweighted pathway-level means.

    Args:
        seq_scores: List of sequence score dictionaries containing `pathway_weights`
            (unweighted binary membership) and `calibrated_seq_percentile` / `sequence_disruption`.

    Returns:
        Dictionary mapping pathway names to unweighted mean disruption scores in [0, 1].
    """
    if not seq_scores:
        return {}

    pathway_totals: Dict[str, float] = {}
    pathway_counts: Dict[str, int] = {}

    for score_dict in seq_scores:
        if not isinstance(score_dict, dict):
            continue

        cal_pct = score_dict.get("calibrated_seq_percentile")
        raw_disruption = float(score_dict.get("sequence_disruption", 0.0) or 0.0)
        if cal_pct is not None:
            disruption = max(0.0, min(1.0, float(cal_pct)))
        else:
            disruption = max(0.0, min(1.0, raw_disruption))

        pathway_membership = score_dict.get("pathway_weights") or {}
        for pathway, member in pathway_membership.items():
            if float(member or 0.0) > 0.0:
                pathway_totals[pathway] = pathway_totals.get(pathway, 0.0) + disruption
                pathway_counts[pathway] = pathway_counts.get(pathway, 0) + 1

    pathway_scores: Dict[str, float] = {}
    for pathway, total in pathway_totals.items():
        count = pathway_counts.get(pathway, 1)
        pathway_scores[pathway] = total / count if count > 0 else 0.0

    # Unweighted coarse DDR summary if sub-pathways are populated without direct `ddr` tag
    if "ddr" not in pathway_scores:
        sub_vals = [pathway_scores[k] for k in ("ber", "hrr", "atr_rss") if k in pathway_scores]
        if sub_vals:
            pathway_scores["ddr"] = sum(sub_vals) / len(sub_vals)

    return pathway_scores
