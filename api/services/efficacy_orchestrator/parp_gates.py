"""
PARP Inhibitor Gates (Germline + HRD Rescue)

Applies PARP penalty/rescue logic based on germline status and HRD score.
Critical for sporadic ovarian cancer patients (85-90% of cases).

Logic:
- Germline positive → Full PARP effect (1.0x)
- Germline negative + HRD ≥42 → Rescue PARP! (1.0x) ⚔️
- Germline negative + HRD <42 → Reduced effect (0.6x)
- Unknown germline + unknown HRD → Conservative penalty (0.8x)
"""
import logging
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger(__name__)


# Canonical Homologous Recombination Repair (HRR) genes whose pathogenic germline loss
# directly licenses synthetic-lethal PARP inhibitor sensitivity (SOLO1/PAOLA-1/PRIMA/NCCN).
# Non-HRR germline genes (e.g., BER glycosylase MBD4, MMR genes MLH1/MSH2, PDGFRA VUS)
# must NOT trigger PARP_GERMLINE; they fall through to somatic HRD evaluation.
HRR_GERMLINE_GENES = frozenset({
    "BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D",
    "BRIP1", "BARD1", "ATM", "CHEK2", "NBN", "RAD51B", "CDK12",
})

NON_ACTIONABLE_CLASSIFICATIONS = frozenset({
    "vus", "variant_of_uncertain_significance", "uncertain_significance",
    "benign", "likely_benign",
})


def apply_parp_gates(
    drug_class: str,
    moa: str,
    germline_status: str,
    tumor_context: Optional[Dict[str, Any]] = None,
    expression_data: Optional[Any] = None,  # For future pathway-based PARP prediction
    cancer_type: Optional[str] = None,
    germline_mutations: Optional[Any] = None,
) -> Tuple[float, Dict[str, Any]]:
    """
    Apply PARP inhibitor penalty/rescue gates.
    
    Args:
        drug_class: Drug class (e.g., "PARP inhibitor")
        moa: Mechanism of action
        germline_status: "positive", "negative", "unknown"
        tumor_context: TumorContext dict with HRD score
        expression_data: Optional expression data (for future pathway-based prediction)
        cancer_type: Cancer type (for future pathway-based prediction)
        germline_mutations: Optional list of germline variant dicts to verify HRR gene identity
    
    Returns:
        Tuple of (parp_penalty_factor, rationale_dict)
        - parp_penalty_factor: Multiplier for efficacy score (1.0 = no penalty)
        - rationale_dict: Contains penalty value, gate name, reason, HRD score if applicable
    """
    # Check if this is a PARP inhibitor
    if "parp" not in drug_class.lower() and "parp" not in moa.lower():
        return 1.0, {
            "gate": None,
            "verdict": "NOT_PARP",
            "penalty": 1.0,
            "reason": "Not a PARP inhibitor - no PARP gates applied"
        }
    
    parp_penalty = 1.0  # Default: no penalty
    rationale_dict = {
        "gate": None,
        "verdict": "NO_PENALTY",
        "penalty": 1.0,
        "reason": "PARP gates not applied"
    }

    # Verify whether germline_status == "positive" actually reflects an actionable HRR gene
    has_hrr_germline = False
    non_hrr_genes = []
    if germline_status == "positive":
        if germline_mutations is None:
            # Backward compatibility when caller only supplies coarse germline_status="positive"
            has_hrr_germline = True
            matched_hrr_genes = ["BRCA1/2_assumed_untyped"]
        else:
            matched_hrr_genes = []
            for gm in (germline_mutations or []):
                if not isinstance(gm, dict):
                    continue
                g_sym = str(gm.get("gene") or "").strip().upper()
                if not g_sym:
                    continue
                cls_norm = str(gm.get("classification") or "").strip().lower().replace(" ", "_")
                if cls_norm in NON_ACTIONABLE_CLASSIFICATIONS:
                    continue
                if g_sym in HRR_GERMLINE_GENES:
                    matched_hrr_genes.append(g_sym)
                else:
                    non_hrr_genes.append(g_sym)
            has_hrr_germline = len(matched_hrr_genes) > 0

    if germline_status == "positive" and has_hrr_germline:
        hrr_label = "/".join(dict.fromkeys(matched_hrr_genes))
        parp_penalty = 1.0
        rationale_dict = {
            "gate": "PARP_GERMLINE",
            "verdict": "FULL_EFFECT",
            "penalty": 1.0,
            "hrr_genes": matched_hrr_genes,
            "reason": f"Germline HRR ({hrr_label}) positive → PARP inhibitor appropriate"
        }

    elif germline_status == "negative" or (germline_status == "positive" and not has_hrr_germline):
        germline_desc = (
            f"Germline positive in non-HRR gene ({', '.join(dict.fromkeys(non_hrr_genes)) or 'no actionable HRR gene'}; HRR-negative)"
            if germline_status == "positive"
            else "Germline negative"
        )
        # Non-HRR germline or germline-negative → check somatic tumor HRD
        if tumor_context and tumor_context.get("hrd_score") is not None:
            hrd_score = tumor_context["hrd_score"]
            
            if hrd_score >= 42:
                # HRD-high rescue! ⚔️
                parp_penalty = 1.0
                rationale_dict = {
                    "gate": "PARP_HRD_RESCUE",
                    "verdict": "RESCUED",
                    "penalty": 1.0,
                    "hrd_score": hrd_score,
                    "non_hrr_germline_genes": non_hrr_genes or None,
                    "reason": f"{germline_desc} BUT HRD-high (≥42): score={hrd_score:.1f} → PARP rescued! ⚔️"
                }
            else:
                # HRD present but <42
                parp_penalty = 0.6
                rationale_dict = {
                    "gate": "PARP_HRD_LOW",
                    "verdict": "REDUCED",
                    "penalty": 0.6,
                    "hrd_score": hrd_score,
                    "non_hrr_germline_genes": non_hrr_genes or None,
                    "reason": f"{germline_desc}, HRD<42 (score={hrd_score:.1f}) → PARP reduced to 0.6x"
                }
        else:
            # Unknown HRD, germline HRR-negative
            parp_penalty = 0.8
            rationale_dict = {
                "gate": "PARP_UNKNOWN_HRD",
                "verdict": "CONSERVATIVE",
                "penalty": 0.8,
                "non_hrr_germline_genes": non_hrr_genes or None,
                "reason": f"{germline_desc}, somatic HRD unknown → PARP conservative penalty 0.8x"
            }
    
    elif germline_status == "unknown":
        # Unknown germline, unknown HRD
        parp_penalty = 0.8
        rationale_dict = {
            "gate": "PARP_UNKNOWN_GERMLINE",
            "verdict": "CONSERVATIVE",
            "penalty": 0.8,
            "reason": "Germline status unknown → PARP conservative penalty 0.8x"
        }
    
    return parp_penalty, rationale_dict
