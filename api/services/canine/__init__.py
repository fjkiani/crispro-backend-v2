"""
Canine oncology module for CrisPRO.

Currently supported cancer types:
  - tcc: Transitional Cell Carcinoma (Urothelial Carcinoma) of the bladder

Services:
  - tcc_gene_panels: 19-gene panel, drug panel (7 PASS + 3 QUARANTINE), breed BRAF priors
  - tcc_scorer: score_tcc() → TCCResult with ranked drug recommendations
  - chembl_client: ChEMBL compound enrichment (IC50, MW, SMILES, gap ratio)
  - tcc_dosing: Weight-based canine dosing with renal/hepatic adjustments
  - recipe_generator: Vet pharmacist recipe card generator
  - tcc_test_analyzer: VCOG-CTCAE v1.1 test result interpretation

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
from .chembl_client import ChEMBLClient, get_chembl_client
from .tcc_dosing import DosageResult, compute_canine_dose, compute_full_panel_dosage
from .recipe_generator import RecipeCard, RecipeItem, generate_recipe_card
from .tcc_test_analyzer import (
    TestAnalysisResult,
    TestAlert,
    DrugAdjustmentFlag,
    NextTestRecommendation,
    analyze_test_results,
)

__all__ = [
    # Gene panels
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
    # Scorer
    "TCCResult",
    "score_tcc",
    # ChEMBL
    "ChEMBLClient",
    "get_chembl_client",
    # Dosing
    "DosageResult",
    "compute_canine_dose",
    "compute_full_panel_dosage",
    # Recipe
    "RecipeCard",
    "RecipeItem",
    "generate_recipe_card",
    # Test analyzer
    "TestAnalysisResult",
    "TestAlert",
    "DrugAdjustmentFlag",
    "NextTestRecommendation",
    "analyze_test_results",
]
