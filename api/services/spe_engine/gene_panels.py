"""
SPE Gene Panels — Frozen from TCGA Discovery Cohort (hgsoc_tcga_gdc, n=427).

Source: publications/11-artistry7-hgsoc-subgroup/scripts/validate_gse32062.py L25-L31
DO NOT MODIFY — these are publication-locked gene sets.
RUO: Research Use Only.
"""

from typing import Dict, List

# --------------------------------------------------------------------------
# M2 Macrophage Immunosuppression Signature
# Published ovarian cancer macrophage-risk signature (Cheng et al.)
# --------------------------------------------------------------------------
# PRODUCT_FORBIDDEN: exploratory M2-on-platinum (GSE63885) AUROC≈0.54 is NOT an
# IO hot/cold product metric. Do not market or wire as pembro/IO response.
PRODUCT_FORBIDDEN_M2_PLATINUM_AS_IO: bool = True
M2_EXPLORATORY_PLATINUM_AUROC: float = 0.5359
M2_PRODUCT_LABEL: str = "NOT_IO_PRODUCT"

M2_RISK_GENES_POS: List[str] = [
    "APOC1", "FOLR2", "MRC1", "MS4A4A", "RBPJ",
    "SEPP1", "CD163", "CCL18", "LGMN", "TREM2",
]
M2_RISK_GENES_NEG: List[str] = ["LAMP3", "IDO1", "CCL19"]

# --------------------------------------------------------------------------
# Metformin Sensitivity Composite Sub-Panels
# Downstream mTOR effector output, AMPK suppression, IGF1/insulin signaling,
# and metformin transporter genes.
# --------------------------------------------------------------------------
MTOR_OUTPUT_GENES: List[str] = [
    "RPS6", "EIF4B", "CCND1", "MYC", "HIF1A", "FASN", "ACACA",
]
AMPK_OUTPUT_GENES: List[str] = ["FOXO3", "PRKAB1", "TSC2", "ULK1"]
IGF1_SIGNAL_GENES: List[str] = ["IGF1R", "IRS2", "PIK3R1", "INSR"]
TRANSPORT_POS_GENES: List[str] = ["SLC22A1", "SLC22A3"]  # Uptake
TRANSPORT_NEG_GENES: List[str] = ["SLC47A1"]  # Efflux

# --------------------------------------------------------------------------
# Metformin composite weights (frozen)
# Source: validate_gse32062.py L211-L217
# --------------------------------------------------------------------------
METFORMIN_WEIGHTS: Dict[str, float] = {
    "mtor": 0.35,
    "ampk_inv": 0.25,
    "igf": 0.20,
    "transport_pos": 0.15,
    "transport_neg_inv": 0.05,
}

# --------------------------------------------------------------------------
# SPE Composite weights (frozen)
# Source: validate_gse32062.py L233
# --------------------------------------------------------------------------
SPE_COMPOSITE_WEIGHTS: Dict[str, float] = {
    "m2_norm": 0.50,
    "met_norm": 0.50,
    "ccne1_amp": 0.20,
    "mbd4_silent": 0.10,
}

# --------------------------------------------------------------------------
# All panel genes combined (for quick lookups)
# --------------------------------------------------------------------------
ALL_PANEL_GENES: List[str] = sorted(set(
    M2_RISK_GENES_POS
    + M2_RISK_GENES_NEG
    + MTOR_OUTPUT_GENES
    + AMPK_OUTPUT_GENES
    + IGF1_SIGNAL_GENES
    + TRANSPORT_POS_GENES
    + TRANSPORT_NEG_GENES
))
