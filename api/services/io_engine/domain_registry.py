"""
Domain Registry for IO Engine v0.2
===================================
No "failed" language. Honest status and actionable logic.
"""
from enum import Enum


class DomainStatus(Enum):
    DIRECTIONAL = "DIRECTIONAL"  # Real signal exists (p<0.05 on at least 1 pathway)
    PROFILED = "PROFILED"        # Baseline distribution computed, no predictor yet
    UNKNOWN = "UNKNOWN"          # No data for this cancer type


DOMAIN_REGISTRY = {
    "melanoma": {
        "status": DomainStatus.DIRECTIONAL,
        "message": (
            "Melanoma (GSE91061, n=105). TIL and Exhaustion separate R vs NR "
            "(p=0.011, p=0.009). Composite LR separates at p<0.0001. "
            "Directional — not externally validated."
        ),
        "can_boost": True,
    },
    "ovarian": {
        "status": DomainStatus.PROFILED,
        "message": (
            "Ovarian baseline profile (n=168 pooled). No R/NR predictor. "
            "Pembro engages TME (Exhaustion Δ=+0.64, p=0.034) but no survival signal. "
            "Profile card is informational."
        ),
        "can_boost": False,
    },
    "default": {
        "status": DomainStatus.UNKNOWN,
        "message": "No IO data for this cancer type. Raw pathway scores displayed only.",
        "can_boost": False,
    },
}


def get_domain_config(cancer_type: str) -> dict:
    """Returns the domain configuration for a cancer type."""
    ct = cancer_type.lower()
    if "melanoma" in ct:
        return DOMAIN_REGISTRY["melanoma"]
    if any(k in ct for k in ("ovarian", "ovary", "hgsoc", "eoc")):
        return DOMAIN_REGISTRY["ovarian"]
    return DOMAIN_REGISTRY["default"]
