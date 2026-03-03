"""
Rationale Computation: Rationale breakdown generation.
"""
from typing import Dict, Any, List


def compute_rationale_breakdown(seq_score: float, seq_pct: float, 
                               pathway_scores: Dict[str, float], path_pct: float,
                               evidence_strength: float) -> List[Dict[str, Any]]:
    """
    Compute rationale breakdown for transparency.
    
    Args:
        seq_score: Sequence score
        seq_pct: Sequence percentile
        pathway_scores: Pathway scores dictionary
        path_pct: Pathway percentile
        evidence_strength: Evidence strength
        
    Returns:
        List of rationale components
    """
    # Include all non-zero pathway scores in the breakdown for transparency.
    # Hardcoding ras_mapk/tp53 was masking ddr, vegf, io, etc.
    breakdown = {
        k: round(v, 4)
        for k, v in (pathway_scores or {}).items()
        if isinstance(v, (int, float)) and v > 0
    }
    # Fallback: ensure canonical axes are always present (even as 0) so the UI can render them
    for axis in ("ras_mapk", "tp53", "ddr", "pi3k", "vegf", "io"):
        if axis not in breakdown:
            breakdown[axis] = 0.0

    # Determine the primary pathway (highest scoring non-zero axis)
    primary_pathway = max(breakdown, key=lambda k: breakdown[k]) if breakdown else "alignment"

    rationale = [
        {"type": "sequence", "value": seq_score, "percentile": seq_pct},
        {
            "type": "pathway",
            "percentile": path_pct,
            "primary_pathway": primary_pathway,
            "breakdown": breakdown,
        },
        {"type": "evidence", "strength": evidence_strength},
    ]
    
    return rationale


