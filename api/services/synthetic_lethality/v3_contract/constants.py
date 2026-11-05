"""v3 → v2 contract constants (tiers, mappings)."""

from __future__ import annotations

from typing import Dict, Tuple

# Wire identity for translate layer (distinct from raw v3 orchestrator sprint label).
BRIDGE_ENGINE_ID = "sl_v3_five_layer_matrix_bridge:v4.3.1"

NEGATIVE_TIER = "Not supported / negative"

# Canonical tier for root boolean + suggested_therapy (manuscript: validated lever only).
VALIDATED_SL_THERAPEUTIC_LEVER = "Validated SL therapeutic lever"
STRONG_CANDIDATE_DEPENDENCY_AXIS = "Strong candidate dependency axis"
MECHANISTIC_CANDIDATE_ONLY = "Mechanistic candidate only"

# Matrix tiers that may surface as gated positive drug hypotheses (authority: modality_fuser).
MATRIX_POSITIVE_TIERS = frozenset(
    {
        "Validated SL therapeutic lever",
        "Strong candidate dependency axis",
        "Mechanistic candidate only",
    }
)

# Fixed translation: multimodal recommendation_tier → (confidence, v2 evidence_tier string).
_MULTIMODAL_TIER_TO_V2: Dict[str, Tuple[float, str]] = {
    "Validated SL therapeutic lever": (0.88, "Supported"),
    "Strong candidate dependency axis": (0.74, "Consider"),
    "Mechanistic candidate only": (0.56, "Mechanistic"),
}

# Prefer DDR / common SL drivers when no explicit primary_sl_gene
_DDR_PRIORITY = (
    "BRCA1",
    "BRCA2",
    "PALB2",
    "RAD51C",
    "RAD51D",
    "MBD4",
    "ATM",
    "ATR",
    "CHEK2",
    "ARID1A",
    "TP53",
    "PTEN",
    "BAP1",
    "BRIP1",
    "BARD1",
)
