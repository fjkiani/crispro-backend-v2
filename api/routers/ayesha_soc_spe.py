"""
Ayesha SOC S/P/E Analysis Router

Analyzes S/P/E benefits of current L1 treatment (SOC regimen).
Shows why the treatment works and how it aligns with patient's mutations.
"""
from fastapi import APIRouter, HTTPException
import logging
from typing import Dict, Any

from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
from api.services.efficacy_orchestrator.models import EfficacyRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ayesha", tags=["ayesha"])


@router.post("/soc_spe_analysis")
async def analyze_soc_spe_analysis(
    patient_profile: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Analyze S/P/E benefits of SOC L1 treatment.
    
    Runs S/P/E analysis on SOC drugs:
    - Carboplatin (platinum alkylating agent)
    - Paclitaxel (taxane, microtubule stabilizer)
    - Bevacizumab (anti-VEGF, if ascites/peritoneal disease)
    
    Args:
        patient_profile: Patient profile with mutations and disease context
    
    Returns:
        S/P/E analysis for each SOC drug with confidence, evidence tiers, pathway alignment
    """
    try:
        # Extract mutations from patient profile
        mutations = []
        if patient_profile.get("germline", {}).get("mutations"):
            for mut in patient_profile["germline"]["mutations"]:
                if mut.get("gene") and mut.get("protein_change"):
                    mutations.append({
                        "gene": mut["gene"],
                        "hgvs_p": mut["protein_change"],
                        "consequence": "frameshift_variant" if "fs" in mut.get("protein_change", "").lower() else "missense_variant"
                    })
        
        if patient_profile.get("tumor_context", {}).get("somatic_mutations"):
            for mut in patient_profile["tumor_context"]["somatic_mutations"]:
                if mut.get("gene"):
                    mutations.append({
                        "gene": mut["gene"],
                        "hgvs_p": mut.get("protein_change"),
                        "consequence": mut.get("consequence", "missense_variant")
                    })
        
        if not mutations:
            return {
                "error": "No mutations found in patient profile",
                "soc_drugs": []
            }
        
        # Define SOC drugs
        soc_drugs = [
            {
                "name": "carboplatin",
                "moa": "platinum alkylating agent",
                "target_pathways": ["ddr", "tp53"]
            },
            {
                "name": "paclitaxel",
                "moa": "taxane microtubule stabilizer",
                "target_pathways": ["cell_cycle"]
            }
        ]
        
        # Add bevacizumab if ascites/peritoneal disease
        if patient_profile.get("has_ascites") or patient_profile.get("has_peritoneal_disease"):
            soc_drugs.append({
                "name": "bevacizumab",
                "moa": "anti-VEGF monoclonal antibody",
                "target_pathways": ["vegf"]
            })
        
        # Run S/P/E analysis for each SOC drug
        orchestrator = EfficacyOrchestrator()
        
        request = EfficacyRequest(
            mutations=mutations,
            disease=patient_profile.get("disease", {}).get("type", "ovarian_cancer_hgs"),
            model_id="evo2_1b",
            options={
                "include_synthetic_lethality": True,
                "include_evidence": True,
                "include_insights": True,
                "fast": False
            },
            api_base="http://127.0.0.1:8000"
        )
        
        # Get full efficacy response
        response = await orchestrator.predict(request)
        
        # Extract S/P/E for SOC drugs
        soc_analysis = []
        for soc_drug in soc_drugs:
            # Find matching drug in response
            drug_result = next(
                (d for d in response.drugs if d.get("name", "").lower() == soc_drug["name"].lower()),
                None
            )
            
            if drug_result:
                soc_analysis.append({
                    "drug_name": soc_drug["name"],
                    "moa": soc_drug["moa"],
                    "efficacy_score": drug_result.get("efficacy_score", 0.0),
                    "confidence": drug_result.get("confidence", 0.0),
                    "evidence_tier": drug_result.get("evidence_tier", "insufficient"),
                    "badges": drug_result.get("badges", []),
                    "insights": drug_result.get("insights", {}),
                    "rationale": drug_result.get("rationale", []),
                    "pathway_alignment": {
                        "ddr": drug_result.get("rationale", [{}])[0].get("pathway", {}).get("ddr", 0.0) if drug_result.get("rationale") else 0.0,
                        "tp53": drug_result.get("rationale", [{}])[0].get("pathway", {}).get("tp53", 0.0) if drug_result.get("rationale") else 0.0,
                        "vegf": drug_result.get("rationale", [{}])[0].get("pathway", {}).get("vegf", 0.0) if drug_result.get("rationale") else 0.0
                    },
                    "treatment_benefit": _generate_treatment_benefit_explanation(soc_drug, drug_result, mutations)
                })
            else:
                # Drug not in response (shouldn't happen, but handle gracefully)
                soc_analysis.append({
                    "drug_name": soc_drug["name"],
                    "moa": soc_drug["moa"],
                    "error": "Drug not found in efficacy response",
                    "treatment_benefit": f"{soc_drug['name']} is part of standard first-line treatment for Stage IVB ovarian cancer."
                })
        
        return {
            "soc_regimen": "Carboplatin + Paclitaxel" + (" + Bevacizumab" if len(soc_drugs) > 2 else ""),
            "treatment_line": "L1 (first-line)",
            "soc_drugs": soc_analysis,
            "overall_confidence": max([d.get("confidence", 0.0) for d in soc_analysis] + [0.0]),
            "provenance": {
                "run_id": response.provenance.get("run_id"),
                "profile": response.provenance.get("profile"),
                "mutations_analyzed": [m.get("gene") for m in mutations]
            }
        }
        
    except Exception as e:
        logger.error(f"SOC S/P/E analysis failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"SOC S/P/E analysis failed: {str(e)}")


def _generate_treatment_benefit_explanation(soc_drug: Dict[str, Any], drug_result: Dict[str, Any], mutations: list) -> str:
    """Generate human-readable explanation of why this SOC drug works."""
    drug_name = soc_drug["name"].lower()
    confidence = drug_result.get("confidence", 0.0)
    evidence_tier = drug_result.get("evidence_tier", "insufficient")
    rationale = drug_result.get("rationale", [])
    
    # Extract key signals from rationale
    seq_signal = next((r for r in rationale if r.get("type") == "sequence"), {})
    pathway_signal = next((r for r in rationale if r.get("type") == "pathway"), {})
    evidence_signal = next((r for r in rationale if r.get("type") == "evidence"), {})
    
    explanations = []
    
    if drug_name == "carboplatin":
        explanations.append("DNA crosslinks created by carboplatin require homologous recombination (HR) for repair.")
        if any(m.get("gene") in ["BRCA1", "BRCA2", "MBD4"] for m in mutations):
            explanations.append("Your mutations disrupt DNA repair pathways, making your tumor more vulnerable to DNA-damaging agents like carboplatin.")
        if seq_signal.get("percentile", 0) >= 0.7:
            explanations.append(f"High sequence disruption ({seq_signal.get('percentile', 0):.0%}) indicates significant DNA damage from your mutations.")
        if pathway_signal.get("percentile", 0) >= 0.8:
            explanations.append(f"Strong pathway alignment ({pathway_signal.get('percentile', 0):.0%}) confirms DDR pathway disruption.")
    
    elif drug_name == "paclitaxel":
        explanations.append("Paclitaxel stabilizes microtubules, preventing cell division and causing mitotic arrest.")
        if any(m.get("gene") == "TP53" for m in mutations):
            explanations.append("TP53 mutation reduces checkpoint control, making cells more vulnerable to mitotic disruption.")
        if pathway_signal.get("percentile", 0) >= 0.6:
            explanations.append(f"Pathway alignment ({pathway_signal.get('percentile', 0):.0%}) supports cell cycle targeting.")
    
    elif drug_name == "bevacizumab":
        explanations.append("Bevacizumab blocks VEGF, reducing angiogenesis and ascites formation.")
        if pathway_signal.get("percentile", 0) >= 0.7:
            explanations.append(f"VEGF pathway alignment ({pathway_signal.get('percentile', 0):.0%}) supports anti-angiogenic strategy.")
        explanations.append("Particularly effective for patients with ascites or peritoneal disease (your case).")
    
    # Add evidence strength
    if evidence_tier == "supported":
        explanations.append("Strong clinical evidence (NCCN Category 1, multiple RCTs) supports this treatment.")
    elif evidence_tier == "consider":
        explanations.append("Moderate evidence supports consideration of this treatment.")
    
    return " ".join(explanations) if explanations else f"{soc_drug['name']} is part of standard first-line treatment for Stage IVB ovarian cancer."
