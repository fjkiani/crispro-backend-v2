"""
Holistic Score Utilities

Helper functions for vector operations and normalization.
"""

from typing import Dict, List


def dict_to_vector(moa_dict: Dict[str, float]) -> List[float]:
    """Convert MoA dict to 8D array in canonical order.

    Axes:
      ddr, mapk, pi3k, vegf, her2, io, efflux, rss

    rss (Replication Stress Score) encodes genomic RS alteration burden per
    Konstantinopoulos 2021 (PMID 34552099): CCNE1-amp, RB1-loss, CDKN2A/B-del,
    MYC-amp, MYCL1-amp, KRAS-amp, ERBB2-amp, NF1-loss.
    RS-High → rss ≈ 0.80, RS-Low → rss ≈ 0.20, unknown → 0.0 (neutral).
    """
    order = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]
    out: List[float] = []
    for k in order:
        v = moa_dict.get(k, moa_dict.get(k.upper(), 0.0))
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            out.append(0.0)
    return out


def l2_normalize(vector: List[float]) -> List[float]:
    """L2 normalize a vector."""
    import math
    magnitude = math.sqrt(sum(x * x for x in vector))
    if magnitude == 0:
        return [0.0] * len(vector)
    return [x / magnitude for x in vector]
