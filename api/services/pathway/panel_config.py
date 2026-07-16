"""
Panel Configuration: Drug panel configuration management.
"""
from typing import Dict, Any, List


# Simple configurable panel (extensible via env or future DB)
DEFAULT_MM_PANEL: List[Dict[str, Any]] = [
    # PATH 4 (governance override, signed 2026-07-10): drug MoA is tissue-agnostic. The canonical
    # BRAFi/MEKi vector is MAPK-dominant in ALL panels; co-occurring TP53 loss is handled by the
    # PATIENT vector, not the drug vector. Normalized from the former MM-specific {ras_mapk:0.8,tp53:0.2}
    # / {ras_mapk:0.9,tp53:0.1} to match the melanoma canonical {ras_mapk:0.9}.
    {"name": "BRAF inhibitor", "moa": "MAPK blockade", "pathway_weights": {"ras_mapk": 0.9}},
    {"name": "MEK inhibitor", "moa": "MAPK downstream blockade", "pathway_weights": {"ras_mapk": 0.9}},
    {"name": "IMiD", "moa": "immunomodulatory", "pathway_weights": {"ras_mapk": 0.2, "tp53": 0.3}},
    {"name": "Proteasome inhibitor", "moa": "proteostasis stress", "pathway_weights": {"ras_mapk": 0.3, "tp53": 0.4}},
    {"name": "Anti-CD38", "moa": "antibody", "pathway_weights": {"ras_mapk": 0.1, "tp53": 0.1}},
]

# Ovarian cancer drug panel
DEFAULT_OVARIAN_PANEL: List[Dict[str, Any]] = [
    # PARP / Platinum should primarily align to DDR (avoid accidental TP53-only alignment)
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "niraparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "rucaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "carboplatin", "moa": "platinum alkylating agent", "pathway_weights": {"ddr": 1.0}},
    # Include taxane backbone so SOC validation can compute WIWFM overlay
    # (carboplatin + paclitaxel is the SOC backbone for first-line HGSOC).
    # Pathway weights are conservative proxies (taxanes are cytotoxic and not pathway-specific in our current P set).
    {"name": "paclitaxel", "moa": "taxane chemotherapy", "pathway_weights": {"tp53": 0.6, "ddr": 0.4}},

    # Hard-set critical non-DDR mechanisms (so S/P/E can win beyond DDR→PARP)
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},
    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "trametinib", "moa": "MEK inhibitor", "pathway_weights": {"ras_mapk": 1.0}},

    {"name": "bevacizumab", "moa": "anti-VEGF", "pathway_weights": {"vegf": 0.9}},
    {"name": "pembrolizumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},

    # Repurposing / non-oncology agent (RUO): keep pathway alignment empty so it can't win by fake mechanism fit.
    {"name": "ivermectin", "moa": "antiparasitic (repurposing hypothesis; preclinical-only in gyn/ovarian)", "pathway_weights": {}},
]



# Breast cancer drug panel (minimal for benchmarking)
DEFAULT_BREAST_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "talazoparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},
    {"name": "trametinib", "moa": "MEK inhibitor", "pathway_weights": {"ras_mapk": 1.0}},
    {"name": "pembrolizumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},
]

# Prostate cancer drug panel (minimal for benchmarking)
DEFAULT_PROSTATE_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "talazoparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},
]



# Synthetic lethality publication panel (minimal, avoids non-specific chemo confounds)
# Goal: benchmark SL-specific ranking (PARP/ATR/WEE1) without carboplatin dominating ties.
DEFAULT_SL_PUBLICATION_PANEL: List[Dict[str, Any]] = [
    {"name": "olaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "niraparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "rucaparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "talazoparib", "moa": "PARP inhibitor", "pathway_weights": {"ddr": 1.0}},

    {"name": "ceralasertib", "moa": "ATR inhibitor", "pathway_weights": {"ddr": 1.0}},
    {"name": "adavosertib", "moa": "WEE1 inhibitor", "pathway_weights": {"tp53": 1.0}},

]

# Melanoma drug panel
DEFAULT_MELANOMA_PANEL: List[Dict[str, Any]] = [
    {"name": "BRAF inhibitor", "moa": "MAPK blockade", "pathway_weights": {"ras_mapk": 0.9}},
    {"name": "MEK inhibitor", "moa": "MAPK downstream blockade", "pathway_weights": {"ras_mapk": 0.9}},
    {"name": "pembrolizumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},
    {"name": "nivolumab", "moa": "anti-PD-1", "pathway_weights": {"io": 0.8}},
    {"name": "ipilimumab", "moa": "anti-CTLA-4", "pathway_weights": {"io": 0.7}},
]


# PATH 5: drug_class schema for UI routing. Additive metadata derived from each drug's MoA.
# Single source of truth; injected at panel-access time so weight dicts stay untouched.
DRUG_CLASS_MAP: Dict[str, str] = {
    "PARP inhibitor": "PARP_INHIBITOR",
    "ATR inhibitor": "ATR_INHIBITOR",
    "WEE1 inhibitor": "WEE1_INHIBITOR",
    "platinum alkylating agent": "PLATINUM_CHEMO",
    "taxane chemotherapy": "TAXANE_CHEMO",
    "MAPK blockade": "BRAF_INHIBITOR",
    "MAPK downstream blockade": "MEK_INHIBITOR",
    "MEK inhibitor": "MEK_INHIBITOR",
    "anti-VEGF": "ANTI_ANGIOGENIC",
    "anti-PD-1": "IMMUNE_CHECKPOINT",
    "anti-CTLA-4": "IMMUNE_CHECKPOINT",
    "immunomodulatory": "IMID",
    "proteostasis stress": "PROTEASOME_INHIBITOR",
    "antibody": "MONOCLONAL_ANTIBODY",
    "antiparasitic (repurposing hypothesis; preclinical-only in gyn/ovarian)": "REPURPOSING_RUO",
}


def _annotate_drug_class(panel: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach a drug_class field to each drug (additive; derived from moa). UI-routing metadata."""
    out = []
    for drug in panel:
        d = dict(drug)  # shallow copy so we never mutate the module-level template
        if "drug_class" not in d:
            moa = str(d.get("moa", ""))
            d["drug_class"] = DRUG_CLASS_MAP.get(moa, "OTHER")
        out.append(d)
    return out


def get_default_panel() -> List[Dict[str, Any]]:
    """Get the default MM drug panel configuration (with drug_class annotations)."""
    return _annotate_drug_class(DEFAULT_MM_PANEL)


def get_panel_for_disease(disease: str = None) -> List[Dict[str, Any]]:
    """
    Get disease-specific drug panel.
    
    Args:
        disease: Disease name (e.g., "ovarian_cancer", "melanoma", "multiple_myeloma")
        
    Returns:
        List of drug dictionaries with pathway weights
    """
    if not disease:
        return get_default_panel()  # Backward compatible
    
    disease_lower = disease.lower().replace(" ", "_")
    
    if "sl_publication" in disease_lower or disease_lower in {"sl", "synthetic_lethality"}:
        return _annotate_drug_class(DEFAULT_SL_PUBLICATION_PANEL)
    if "ovarian" in disease_lower:
        return _annotate_drug_class(DEFAULT_OVARIAN_PANEL)
    elif "breast" in disease_lower:
        return _annotate_drug_class(DEFAULT_BREAST_PANEL)
    elif "prostate" in disease_lower:
        return _annotate_drug_class(DEFAULT_PROSTATE_PANEL)
    elif "melanoma" in disease_lower:
        return _annotate_drug_class(DEFAULT_MELANOMA_PANEL)
    elif "myeloma" in disease_lower or disease_lower == "mm":
        return _annotate_drug_class(DEFAULT_MM_PANEL)
    
    # Fallback to MM panel for unknown diseases
    return get_default_panel()


