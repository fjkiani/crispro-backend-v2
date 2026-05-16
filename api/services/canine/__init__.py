"""
Canine oncology module for CrisPRO.

Currently supported cancer types:
  - tcc: Transitional Cell Carcinoma (Urothelial Carcinoma) of the bladder

RUO: Research Use Only.
"""

from .tcc_gene_panels import (
    TCC_PANEL_GENES_TIER_A,
    TCC_PANEL_GENES_TIER_B,
    TCC_PANEL_GENES_TIER_C,
    TCC_COX2_GENES,
    TCC_LUMINAL_MARKERS,
    TCC_BASAL_MARKERS,
    TCC_PROLIFERATION_MARKERS,
    TCC_IMMUNE_MARKERS,
    TCC_DRUG_PANEL,
    TCC_BRAF_BREED_PRIORS,
    ALL_TCC_PANEL_GENES,
)
from .tcc_scorer import TCCResult, score_tcc

__all__ = [
    "TCC_PANEL_GENES_TIER_A",
    "TCC_PANEL_GENES_TIER_B",
    "TCC_PANEL_GENES_TIER_C",
    "TCC_COX2_GENES",
    "TCC_LUMINAL_MARKERS",
    "TCC_BASAL_MARKERS",
    "TCC_PROLIFERATION_MARKERS",
    "TCC_IMMUNE_MARKERS",
    "TCC_DRUG_PANEL",
    "TCC_BRAF_BREED_PRIORS",
    "ALL_TCC_PANEL_GENES",
    "TCCResult",
    "score_tcc",
]
