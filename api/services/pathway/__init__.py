"""
Pathway Package: Gene-to-pathway mapping and aggregation logic.
"""
from .models import DrugPanel
from .panel_config import get_default_panel, get_panel_for_disease
from .aggregation import aggregate_pathways
from .drug_mapping import (
    get_pathway_weights_for_drug,
    get_drug_moa,
    get_pathway_weights_for_gene,
    classify_braf_structural_class,
)

__all__ = [
    "DrugPanel",
    "get_default_panel",
    "get_panel_for_disease",
    "aggregate_pathways", 
    "get_pathway_weights_for_drug",
    "get_pathway_weights_for_gene",
    "classify_braf_structural_class",
    "get_drug_moa"
]


