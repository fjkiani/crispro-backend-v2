"""
FDA/Guideline Mapping: disease→on-label drug classes.

Research-mode stub; replace with curated tables.
"""
from typing import Dict, Set


_MM_ON_LABEL: Set[str] = {
    "IMiD",
    "Proteasome inhibitor",
    "Anti-CD38",
    "MEK_Inhibitor",
    "BRAF_Monomer_Inhibitor",
    "BCL2_Inhibitor",
    "Proteasome_Inhibitor",
    "IMiD_CELMoD",
    "FGFR3_And_XPO1_HighRisk",
}


def is_on_label(disease: str, drug_class: str) -> bool:
    d = (disease or "").strip().lower().replace("_", " ")
    if d in {"multiple myeloma", "mm", "plasma cell myeloma"}:
        return drug_class in _MM_ON_LABEL
    return False


