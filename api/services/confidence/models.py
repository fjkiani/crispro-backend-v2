"""
Confidence Models: Data classes for confidence computation.
"""
from dataclasses import dataclass


@dataclass
class ConfidenceConfig:
    """Configuration for confidence computation."""
    evidence_gate_threshold: float = 0.7
    pathway_alignment_threshold: float = 0.2
    insufficient_signal_threshold: float = 0.02
    fusion_active: bool = False
    # When true, allow non-zero efficacy_score even for "insufficient" evidence tiers.
    # This is useful for research/validation runs that request the full low-confidence panel
    # and need a continuous scalar for outcome-linked evaluation.
    allow_insufficient_efficacy: bool = False


