"""
Repurposing Arsenal API Router
-------------------------------
Serves the SPE (Structural Pharmacology Engine) repurposing arsenal data
to the frontend. All feasibility verdicts, display cards, and evidence
manifests are computed server-side — the frontend renders, never computes.

Routes:
  GET /api/therapy-fit/repurposing-arsenal         → all drugs with evidence_tier + feasibility_gate
  GET /api/therapy-fit/repurposing-arsenal/{slug}   → single drug detail
"""
import json
import os
from fastapi import APIRouter, HTTPException

from api.services.therapy_fit.feasibility_gate import (
    compute_feasibility,
    build_display_card,
)

router = APIRouter(prefix="/api/ayesha/therapy-fit", tags=["therapy-fit"])

CANDIDATES_PATH = os.path.join(
    os.path.dirname(__file__),
    "..", "services", "therapy_fit", "candidates", "ovarian.json"
)


def _load_arsenal():
    """Load all drugs with evidence_tier + feasibility_gate from candidates file."""
    with open(CANDIDATES_PATH) as f:
        all_drugs = json.load(f)
    arsenal = []
    for drug in all_drugs:
        if drug.get("evidence_tier") and drug.get("feasibility_gate"):
            gate = drug["feasibility_gate"]
            # Compute live feasibility
            feas = compute_feasibility(drug)
            card = build_display_card(drug, feas)
            # Merge raw PK values into feasibility for UI transparency
            feas["ic50_um"] = gate.get("ic50_um")
            feas["free_cmax_um"] = gate.get("free_cmax_um")
            feas["ppb"] = gate.get("plasma_protein_binding")
            feas["cmax_um"] = gate.get("cmax_um")
            feas["source"] = gate.get("source", "")
            arsenal.append({
                "drug_name": drug.get("drug_name"),
                "name": drug.get("name", drug.get("drug_name")),
                "slug": drug.get("drug_name", "").lower().replace(" ", "-"),
                "moa": drug.get("moa", ""),
                "mechanism": drug.get("mechanism", ""),
                "rationale": drug.get("rationale", ""),
                "targets": drug.get("targets", []),
                # Feasibility (includes raw PK for UI transparency)
                "feasibility": feas,
                "display_card": card,
                # Evidence
                "evidence_tier": drug.get("evidence_tier"),
                "evidence_manifest": drug.get("evidence_manifest", {}),
                # Kill chain
                "kill_chain_action": drug.get("kill_chain_action", "WATCH"),
                "score_floor": drug.get("score_floor"),
                "ruo_reasons": drug.get("ruo_reasons", []),
                # Pathway alignment
                "pathway_alignment": drug.get("pathway_alignment", {}),
                # Mars-rules trial autopsy (None for drugs without audited trials)
                "trial_autopsy": drug.get("trial_autopsy"),
            })
    return arsenal


@router.get("/repurposing-arsenal")
def get_repurposing_arsenal():
    """Return all repurposed drugs with computed feasibility verdicts and display cards."""
    arsenal = _load_arsenal()
    # Sort: evaluable first (not quarantined), then by gap ratio
    def sort_key(d):
        quarantined = (
            d["kill_chain_action"] in ("QUARANTINE", "WATCH_HISTORICAL")
            or d.get("score_floor") == 0
        )
        gap = d["feasibility"].get("gap_ratio") or 99999
        return (quarantined, gap)
    arsenal.sort(key=sort_key)
    # TF2-SLOP-010: explicit deprecation markers so consumers can migrate
    return {
        "total": len(arsenal),
        "drugs": arsenal,
        "meta": {
            "engine": "SPE (Structural Pharmacology Engine)",
            "version": "1.0.0",
            "gate_thresholds": {
                "pass": "< 5×",
                "conditional": "5–50×",
                "fail": "> 50×",
            },
            # Deprecation markers — surface_kind + use_instead for migration
            "deprecated": True,
            "surface_kind": "legacy_repurposing_arsenal_v1",
            "use_instead": "/api/ayesha/therapy-fit/bundle",
            "deprecation_note": (
                "This endpoint is a legacy surface. Use POST /api/ayesha/therapy-fit/bundle "
                "for canonical therapy fit results with full honesty labels and policy overlays."
            ),
        },
    }


@router.get("/repurposing-arsenal/{slug}")
def get_drug_detail(slug: str):
    """Return a single drug's full detail including feasibility, evidence, and pathway data."""
    arsenal = _load_arsenal()
    for drug in arsenal:
        if drug["slug"] == slug or drug["drug_name"] == slug:
            return drug
    raise HTTPException(status_code=404, detail=f"Drug '{slug}' not found in arsenal")
