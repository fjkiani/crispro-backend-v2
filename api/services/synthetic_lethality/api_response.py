"""Shared JSON serialization for synthetic lethality HTTP responses (agents + guidance)."""
from __future__ import annotations

from typing import Any, Dict

from .models import SyntheticLethalityResult
from .v3_contract.wire_finalize import finalize_synthetic_lethality_wire


def build_synthetic_lethality_api_dict(result: SyntheticLethalityResult) -> Dict[str, Any]:
    """v2-shaped outer contract with v3 gating, evidence_matrix, and auditable Evo2 state."""
    finalize_synthetic_lethality_wire(result)
    gating_out = dict(getattr(result, "gating", None) or {})
    psg = gating_out.get("primary_sl_gene")
    if psg is not None:
        gating_out["primaryslgene"] = psg
    prov = result.provenance or {}
    return {
        "patient_id": result.patient_id,
        "disease": result.disease,
        "gating": gating_out,
        "evidence_matrix": prov.get("evidence_matrix"),
        "synthetic_lethality_detected": result.synthetic_lethality_detected,
        "double_hit_description": result.double_hit_description,
        "essentiality_scores": [
            {
                "gene": s.gene,
                "essentiality_score": s.essentiality_score,
                "essentiality_level": s.essentiality_level.value,
                "sequence_disruption": s.sequence_disruption,
                "pathway_impact": s.pathway_impact,
                "functional_consequence": s.functional_consequence,
                "flags": s.flags,
                "evo2_raw_delta": s.evo2_raw_delta,
                "evo2_window_used": s.evo2_window_used,
                "confidence": s.confidence,
            }
            for s in result.essentiality_scores
        ],
        "broken_pathways": [
            {
                "pathway_name": p.pathway_name,
                "pathway_id": p.pathway_id,
                "status": p.status.value,
                "genes_affected": p.genes_affected,
                "disruption_score": p.disruption_score,
                "description": p.description,
                "essentiality_metadata": p.essentiality_metadata,
            }
            for p in result.broken_pathways
        ],
        "essential_pathways": [
            {
                "pathway_name": p.pathway_name,
                "pathway_id": p.pathway_id,
                "status": p.status.value,
                "description": p.description,
                "essentiality_metadata": p.essentiality_metadata,
            }
            for p in result.essential_pathways
        ],
        "recommended_drugs": [
            {
                "drug_name": d.drug_name,
                "drug_class": d.drug_class,
                "target_pathway": d.target_pathway,
                "confidence": d.confidence,
                "mechanism": d.mechanism,
                "fda_approved": d.fda_approved,
                "evidence_tier": d.evidence_tier,
                "rationale": d.rationale,
                "approval_status": getattr(
                    d,
                    "approval_status",
                    "Investigational" if not d.fda_approved else "FDA-approved",
                ),
                "clinical_context": getattr(d, "clinical_context", None),
                "matrix_axis": getattr(d, "matrix_axis", None),
                "override_reason": getattr(d, "override_reason", None),
            }
            for d in result.recommended_drugs
        ],
        "suggested_therapy": result.suggested_therapy,
        "explanation": {
            "audience": result.explanation.audience,
            "summary": result.explanation.summary,
            "full_explanation": result.explanation.full_explanation,
            "key_points": result.explanation.key_points,
            "generated_at": result.explanation.generated_at.isoformat()
            if result.explanation.generated_at
            else None,
            "provider": result.explanation.provider,
        }
        if result.explanation
        else None,
        "calculation_time_ms": result.calculation_time_ms,
        "evo2_used": result.evo2_used,
        "provenance": result.provenance,
    }
