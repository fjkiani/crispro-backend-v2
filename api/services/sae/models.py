"""
SAE Data Models
===============
Dataclasses for the SAE feature bundle. Separated from service logic
so callers can import types without pulling in computation dependencies.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any


@dataclass
class SAEFeatures:
    """
    SAE Feature Bundle (Post-NGS)

    Computed from:
    - Insights Bundle (functionality, chromatin, essentiality, regulatory)
    - Pathway Scores (P from S/P/E)
    - Tumor Context (HRD, TMB, MSI, somatic mutations)
    - Treatment History
    - CA-125 Intelligence

    Manager Policy: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (C1-C10)
    """
    # Core Features (C1, C2)
    dna_repair_capacity:   Optional[float]   # 0-1 or None
    pathway_burden_ddr:    Optional[float]   # 0-1 or None
    pathway_burden_mapk:   Optional[float]   # 0-1 or None
    pathway_burden_pi3k:   Optional[float]   # 0-1 or None
    pathway_burden_vegf:   Optional[float]   # 0-1 or None
    pathway_burden_her2:   Optional[float]   # 0-1 or None
    io_eligible:           Optional[bool]    # True/False or None
    cross_resistance_risk: Optional[float]   # 0-1 or None

    # Enhanced Features (C3, C4)
    essentiality_hrr_genes: Optional[float]  # 0-1 or None
    exon_disruption_score:  Optional[float]  # 0-1 or None

    # ⚔️ P0 FIX #3: Hotspot Mutation Detection (C2 — Jan 13, 2025)
    hotspot_mutation: bool                        # True if KRAS/BRAF/NRAS COSMIC hotspot
    hotspot_details:  Optional[Dict[str, Any]]    # COSMIC hotspot details

    # Mechanism Vector (7D for cosine similarity with trial MoA)
    mechanism_vector: List[float]  # [DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]

    # Resistance Detection (C7)
    resistance_signals: Dict[str, Any]  # 2-of-3 trigger logic

    # Pathway Interpretation (Serial SAE Validation — US-SAE-01)
    pathway_interpretation: Optional[Dict[str, Any]]  # {DDR: suppressed|normal|elevated, ...}

    # Provenance
    provenance: Dict[str, Any]
