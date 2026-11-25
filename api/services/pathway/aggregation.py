"""Pathway Aggregation: Sequence score aggregation by pathway.

Key doctrine change:
- Pathway aggregation must not be dominated by percentile-like calibrations.
- Use raw sequence disruption as the primary signal.
- Allow *selective* hotspot lift for a small set of genes (TP53/BRAF/KRAS/NRAS) to support class selection.
- Apply conservative DDR missense gating to reduce PARP false positives on DDR-but-benign variants.

This module is RUO and designed for benchmarking stability.
"""

from typing import Any, Dict, List


HOTSPOT_GENES = {"TP53", "BRAF", "KRAS", "NRAS", "BRCA1", "BRCA2", "FGFR3", "CCND1", "BCL2", "CRBN", "PSMB5", "XBP1", "ERN1", "IRF4", "IKZF1", "IKZF3", "XPO1", "DIS3"}


def aggregate_pathways(seq_scores: List[Dict[str, Any]]) -> Dict[str, float]:
    """Aggregate sequence scores by pathway.

    Args:
        seq_scores: list of dicts from DrugScorer.seq_score_to_dict

    Returns:
        pathway -> aggregated score
    """
    pathway_totals: Dict[str, float] = {}
    pathway_counts: Dict[str, int] = {}

    for score in seq_scores:
        if not isinstance(score, dict):
            continue

        pathway_weights = score.get("pathway_weights") or {}
        if not isinstance(pathway_weights, dict):
            continue

        variant = score.get("variant") or {}
        gene = str((variant.get("gene") or "")).strip().upper()
        consequence = str((variant.get("consequence") or "")).lower()

        # Quantitative gene-unbiased pathway aggregation on [0.0, 0.50]:
        # Every variant with an active sequence score propagates proportionally to its
        # calibrated Evo2 disruption (0.50 * pct), without a hardcoded HOTSPOT_GENES whitelist.
        raw = float(score.get("sequence_disruption") or 0.0)
        pct = float(score.get("calibrated_seq_percentile") or 0.0)

        if raw > 0.0:
            signal = (0.50 * pct) if pct > 0.0 else min(0.50, raw)
        elif raw == 0.0 and score.get("pathway_weights"):
            # P-only / PE ablation mode: sequence_disruption is masked to 0, so pathway aggregation
            # uses a canonical full-scale unit gene-to-pathway indicator (0.50 -> path_pct = 1.0).
            signal = 0.50
        else:
            signal = 0.0

        for pathway, weight in pathway_weights.items():
            if not isinstance(weight, (int, float)):
                continue


            pathway_totals[pathway] = pathway_totals.get(pathway, 0.0) + (signal * float(weight))
            pathway_counts[pathway] = pathway_counts.get(pathway, 0) + 1

    pathway_scores: Dict[str, float] = {}
    for pathway, total in pathway_totals.items():
        n = pathway_counts.get(pathway, 0)
        pathway_scores[pathway] = (total / n) if n else 0.0

    ber = float(pathway_scores.get("ber", 0.0) or 0.0)
    hrr = float(pathway_scores.get("hrr", 0.0) or 0.0)
    atr = float(pathway_scores.get("atr_rss", 0.0) or 0.0)
    tp53 = float(pathway_scores.get("tp53", 0.0) or 0.0)

    # Coupled replication-stress load: BER base damage + TP53 checkpoint loss → ATR/WEE1 axis
    rs_coupling = min(0.50, 0.28 * ber + 0.18 * min(tp53, 0.50))
    if rs_coupling > 0.0:
        pathway_scores["atr_rss"] = min(0.50, atr + rs_coupling)

    # Backward-compatible coarse DDR for 8D consumers (weighted mix of orthogonal sub-axes)
    ddr_coarse = 0.40 * hrr + 0.35 * ber + 0.25 * float(pathway_scores.get("atr_rss", atr) or 0.0)
    if ddr_coarse > 0.0:
        pathway_scores["ddr"] = min(0.50, max(float(pathway_scores.get("ddr", 0.0) or 0.0), ddr_coarse))

    for key in ("ber", "hrr", "atr_rss", "ddr", "tp53", "mapk", "pi3k", "vegf", "io", "efflux", "her2", "ras_mapk"):
        pathway_scores.setdefault(key, 0.0)

    return pathway_scores
