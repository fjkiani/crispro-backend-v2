"""
Panel Loader Helper
Extracts panel loading logic from orchestrator.
"""
from typing import Tuple, List, Dict
from ..models import EfficacyRequest

def load_drug_panel(request: EfficacyRequest) -> Tuple[str, List[Dict]]:
    """
    Load disease-specific drug panel with overrides.
    
    Args:
        request: Efficacy request with disease and options
        
    Returns:
        Tuple of (panel_disease, panel_list)
    """
    from ...pathway import get_panel_for_disease
    
    # Get disease-specific drug panel
    panel_disease = request.disease or ""
    panel = get_panel_for_disease(panel_disease)

    # Publication/benchmark panel override
    try:
        panel_id = str((request.options or {}).get("panel_id") or "").strip()
    except Exception:
        panel_id = ""
    if panel_id:
        panel_disease = panel_id
        panel = get_panel_for_disease(panel_id)

    # Optional: limit panel size for fast-mode runs to reduce work
    limit_n = 0
    try:
        limit_n = int((request.options or {}).get("limit_panel", 0))
    except Exception:
        limit_n = 0
    if limit_n and limit_n > 0:
        panel = panel[:limit_n]
    
    return panel_disease, panel
