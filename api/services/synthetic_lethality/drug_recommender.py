"""
Drug Recommender - Recommends drugs with E-component augmentation and confidence resolver.

FIXES (Manager Feedback Jan 27, 2026):
1. Evidence gate: cap confidence at 0.6 when Evo2 not used
2. Tier gate: max tier = "Computational" when Evo2 not used or citations missing
3. DepMap boost is now observable (output in rationale)
"""
import logging
from typing import List, Dict, Any, Optional, Tuple

from .models import (
    PathwayAnalysis,
    GeneEssentialityScore,
    DrugRecommendation
)
from .constants import DRUG_CATALOG, PATHWAY_DRUG_MAP

logger = logging.getLogger(__name__)


# Evidence gates for L1 contract
MAX_CONFIDENCE_WITHOUT_EVO2 = 0.6  # Cap when Evo2 not called
MAX_TIER_WITHOUT_CITATIONS = "Computational"  # Cap when no PMIDs


class DrugRecommender:
    """
    Recommend drugs targeting essential backup pathways.
    
    Refinements:
    - E-component augmentation (boost confidence if evidence exists)
    - Confidence resolver (use PMIDs to break ties)
    - Lineage-specific penalties
    - EVIDENCE GATE: Cap confidence when Evo2 not used (Manager fix)
    """
    
    def recommend(
        self,
        essential_pathways: List[PathwayAnalysis],
        disease: str,
        essentiality_scores: List[GeneEssentialityScore]
    ) -> List[DrugRecommendation]:
        """
        Recommend drugs for synthetic lethality targeting.
        """
        recommendations = []
        
        # FIX: Check if Evo2 was used for ANY gene via explicit boolean (HC source-of-truth)
        evo2_used = any(bool((getattr(s, "flags", {}) or {}).get("evo2_called")) for s in essentiality_scores)
        
        for pathway in essential_pathways:
            drugs = PATHWAY_DRUG_MAP.get(pathway.pathway_id, [])
            
            for drug_id in drugs:
                drug_info = DRUG_CATALOG.get(drug_id, {})
                if not drug_info:
                    continue
                
                # Step 3: Calculate confidence with DepMap grounding (from pathway disruption score)
                confidence = self._calculate_drug_confidence(
                    drug_info=drug_info,
                    pathway=pathway,
                    essentiality_scores=essentiality_scores,
                    disease=disease
                )
                
                # Step 4: Confidence Resolver (E-component augmentation)
                confidence, evidence_pmids = self._resolve_confidence(drug_info, confidence)
                
                # FIX: EVIDENCE GATE - Cap confidence when Evo2 not used
                if not evo2_used:
                    confidence = min(confidence, MAX_CONFIDENCE_WITHOUT_EVO2)
                
                # Generate rationale
                rationale = self._generate_rationale(
                    drug_info=drug_info,
                    pathway=pathway,
                    essentiality_scores=essentiality_scores,
                    depmap_boost=pathway.disruption_score,  # FIX: Make observable
                    evo2_used=evo2_used
                )
                if evidence_pmids:
                    rationale.append(f"Supported by clinical evidence (PMIDs: {', '.join(evidence_pmids)})")

                rec = DrugRecommendation(
                    drug_name=drug_info['name'],
                    drug_class=drug_info['class'],
                    target_pathway=pathway.pathway_id,
                    confidence=round(confidence, 3),
                    mechanism=drug_info.get('mechanism', ''),
                    fda_approved=self._check_fda_approved(drug_info, disease),
                    approval_status=str(drug_info.get("approval_status") or ("FDA_APPROVED" if self._check_fda_approved(drug_info, disease) else "NOT_FDA_APPROVED")),
                    clinical_context=drug_info.get("clinical_context"),
                    evidence_tier=self._get_evidence_tier(drug_info, disease, confidence, evo2_used, len(evidence_pmids)),
                    rationale=rationale
                )
                
                recommendations.append(rec)
        
        # Sort by confidence
        recommendations.sort(key=lambda x: x.confidence, reverse=True)
        
        # Remove duplicates
        seen = set()
        unique = []
        for rec in recommendations:
            if rec.drug_name not in seen:
                seen.add(rec.drug_name)
                unique.append(rec)
        
        return unique[:10]

    def _calculate_drug_confidence(
        self,
        drug_info: dict,
        pathway: PathwayAnalysis,
        essentiality_scores: List[GeneEssentialityScore],
        disease: str
    ) -> float:
        """Calculate confidence including DepMap lineage penalties/boosts."""
        base = 0.4
        
        # Indication boost
        if disease.lower() in [i.lower() for i in drug_info.get('indications', [])]:
            base += 0.2
        
        # Target essentiality boost
        target_genes = drug_info.get('target_genes', [])
        for score in essentiality_scores:
            if score.gene in target_genes and score.essentiality_score >= 0.7:
                base += 0.15
                break
        
        # Pathway alignment
        if pathway.pathway_id in drug_info.get('pathways', []):
            base += 0.1
            
        # Functionalized DepMap Grounding (passed via pathway.disruption_score)
        base += pathway.disruption_score 
        
        return min(max(base, 0.0), 0.95)

    def _resolve_confidence(self, drug_info: dict, confidence: float) -> Tuple[float, List[str]]:
        """
        Confidence Resolver: Use PMIDs to break ties and augment score.
        """
        pmids = drug_info.get('evidence_pmids', [])
        if pmids:
            boost = 0.07 if len(pmids) >= 2 else 0.03
            confidence = min(0.99, confidence + boost)
            return confidence, pmids
        return confidence, []

    def _generate_rationale(
        self,
        drug_info: dict,
        pathway: PathwayAnalysis,
        essentiality_scores: List[GeneEssentialityScore],
        depmap_boost: float = 0.0,
        evo2_used: bool = True
    ) -> List[str]:
        """Generate rationale with observable DepMap boost and Evo2 status."""
        rationale = [f"Targets {pathway.pathway_name} pathway"]
        rationale.append(drug_info.get('mechanism', 'Mechanism not specified'))
        
        for score in essentiality_scores:
            if score.essentiality_score >= 0.7:
                rationale.append(f"{score.gene} loss ({score.functional_consequence})")
        
        # FIX: Make DepMap boost observable (Manager feedback)
        if depmap_boost != 0:
            rationale.append(f"DepMap lineage boost: {depmap_boost:+.2f}")
        
        # FIX: Flag when Evo2 not used
        if not evo2_used:
            rationale.append("⚠️ Computational only (Evo2 unavailable)")
        
        return rationale[:6]

    def _check_fda_approved(self, drug_info: dict, disease: str) -> bool:
        """
        IMPORTANT: FDA approval is NOT the same as "disease indication match".
        The catalog's `fda_approved` flag reflects whether the agent treats the drug as FDA-approved
        (for any indication) vs investigational/not approved.
        """
        return bool(drug_info.get("fda_approved", False))

    def _get_evidence_tier(
        self, 
        drug_info: dict, 
        disease: str, 
        confidence: float,
        evo2_used: bool = True,
        citations_count: int = 0
    ) -> str:
        """
        Get evidence tier with proper gating.
        
        FIX (Manager feedback):
        - Decouple FDA-approved from Tier I
        - Cap at 'Computational' when Evo2 not used or citations missing
        - Tier I requires: FDA approved + Evo2 used + citations
        """
        fda_approved = self._check_fda_approved(drug_info, disease)
        
        # FIX: If Evo2 not used OR no citations, max tier = Computational
        if not evo2_used or citations_count == 0:
            return MAX_TIER_WITHOUT_CITATIONS
        
        # With Evo2 + citations, use normal tier logic
        if fda_approved and citations_count > 0:
            return "I"
        elif confidence >= 0.7 and citations_count > 0:
            return "II"
        elif confidence >= 0.5:
            return "III"
        return "Research"

        return "Research"
