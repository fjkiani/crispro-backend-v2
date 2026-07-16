"""
AI Explanation Generator - Generates audience-appropriate explanations.
"""
from typing import List, Optional
from datetime import datetime
import logging

from ..llm_service import generate_explanation

from .models import (
    GeneEssentialityScore,
    PathwayAnalysis,
    DrugRecommendation,
    AIExplanation
)

logger = logging.getLogger(__name__)


class ExplanationGenerator:
    """
    Generate AI-powered explanations for synthetic lethality results.
    
    Audiences:
    - Clinician: Medical terminology, mechanism details, citations
    - Patient: Simple language, analogies, reassuring tone
    - Researcher: Molecular mechanisms, pathway details, combination strategies
    """
    
    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
    
    async def generate(
        self,
        essentiality_scores: List[GeneEssentialityScore],
        broken_pathways: List[PathwayAnalysis],
        essential_pathways: List[PathwayAnalysis],
        recommended_drugs: List[DrugRecommendation],
        audience: str = "clinician",
        provider: str = "gemini",
        matrix_verdict_summary: str = "",
        evo2_used_on_wire: bool = False,
    ) -> Optional[AIExplanation]:
        """
        Generate AI explanation for results.
        
        Args:
            essentiality_scores: Gene scores
            broken_pathways: Disrupted pathways
            essential_pathways: Essential backups
            recommended_drugs: Drug recommendations
            audience: clinician/patient/researcher
        
        Returns:
            AIExplanation or None if LLM unavailable
        """
        try:
            prompt = self._build_prompt(
                essentiality_scores=essentiality_scores,
                broken_pathways=broken_pathways,
                essential_pathways=essential_pathways,
                recommended_drugs=recommended_drugs,
                audience=audience,
                matrix_verdict_summary=matrix_verdict_summary,
                evo2_used_on_wire=evo2_used_on_wire,
            )
            
            llm_provider = (provider or "gemini").strip().lower()
            if llm_provider in ("ollama",):
                llm_provider = "llama"
            # Call LLM in-process (same env as GROQ/Gemini keys); avoids HTTP loopback to /api/llm/explain.
            internal = "llama" if llm_provider in ("llama", "ollama") else llm_provider
            explanation_text = await generate_explanation(prompt, provider=internal)

            # FIX-1: If all providers returned empty string (404, key missing, etc.),
            # return None so the caller omits the explanation block entirely.
            # This prevents empty summary/full_explanation fields reaching the UI.
            if not explanation_text or not explanation_text.strip():
                logger.warning("ExplanationGenerator: all LLM providers returned empty — explanation omitted.")
                return None

            display_provider = (
                "llama" if llm_provider in ("llama", "ollama") else ("openai" if llm_provider in ("openai", "gpt", "gpt4") else "gemini")
            )

            return AIExplanation(
                audience=audience,
                summary=self._extract_summary(explanation_text),
                full_explanation=explanation_text,
                key_points=self._extract_key_points(explanation_text),
                generated_at=datetime.utcnow(),
                provider=str(display_provider),
            )
        
        except Exception as e:
            logger.error(f"Explanation generation failed: {e}")
            return None
    
    def _build_prompt(
        self,
        essentiality_scores: List[GeneEssentialityScore],
        broken_pathways: List[PathwayAnalysis],
        essential_pathways: List[PathwayAnalysis],
        recommended_drugs: List[DrugRecommendation],
        audience: str,
        matrix_verdict_summary: str = "",
        evo2_used_on_wire: bool = False,
    ) -> str:
        """Build audience-appropriate prompt."""
        evo2_line = (
            "Evo2 variant scoring **was** used for this response (see essentiality flags / provenance)."
            if evo2_used_on_wire
            else (
                "Evo2 variant scoring **was not** used on this wire path. Essentiality reflects "
                "v3/DepMap-style signals and matrix gating — do **not** claim Evo2 deltas drove the verdict."
            )
        )
        matrix_block = (matrix_verdict_summary or "").strip() or "(matrix summary not attached)"
        # Build context section
        context = f"""
## Synthetic Lethality Analysis Results

### Evidence matrix verdicts (AUTHORITATIVE — do not contradict):
{matrix_block}

### Evo2 on this response (auditable):
- evo2_used_on_wire={evo2_used_on_wire}
- {evo2_line}

### Hard rules for your narrative:
1. Discuss **only** drugs listed under "Recommended Therapies" below. Do **not** name or promote drug classes whose matrix axis is "Not supported / negative" unless that exact drug appears with an explicit override in the list.
2. If "Recommended Therapies" is empty, state that **no matrix-gated therapeutic hypothesis** was emitted and **do not** recommend specific agents (PARP, ATR, etc.) as if supported.
3. Align opening summary with matrix tiers above and with synthetic_lethality_detected implied by the drug list (empty list = no positive SL drug hypothesis).

### Important interpretation note (RUO):
- When the v3 engine is used, drug recommendations are **gated by the evidence matrix**; pathway/essentiality tables support context but do not override negative matrix axes.
- Evo2 deltas are relevant **only** when evo2_used_on_wire is true and flags indicate Evo2 receipts.

### Gene Essentiality Scores:
{self._format_scores(essentiality_scores)}

### Broken Pathways:
{self._format_pathways(broken_pathways)}

### Essential Backup Pathways (Cancer Dependencies):
{self._format_pathways(essential_pathways)}

### Recommended Therapies (only these may be promoted as actionable hypotheses):
{self._format_drugs(recommended_drugs)}
"""
        
        # Audience-specific instructions
        instructions = {
            'clinician': """
Explain these results for a practicing oncologist. Include:
1. Clinical significance of each gene's essentiality
2. Mechanism of synthetic lethality (why targeting backups works)
3. Rationale for drug recommendations with evidence tier
4. Key monitoring considerations
Use appropriate medical terminology.
""",
            'patient': """
Explain these results for a cancer patient with no medical background. Include:
1. What the genetic mutations mean in simple terms
2. Why certain treatments might work better for them
3. What "synthetic lethality" means using everyday analogies
4. Reassuring but honest tone about treatment options
Avoid medical jargon. Use 8th-grade reading level.
""",
            'researcher': """
Provide a detailed scientific explanation including:
1. Molecular mechanisms of pathway disruption
2. Evidence from literature supporting synthetic lethality relationships
3. Potential resistance mechanisms to monitor
4. Suggestions for combination therapy rationale
Include pathway-level detail and mechanistic insights.
"""
        }
        
        return f"{context}\n\n{instructions.get(audience, instructions['clinician'])}"
    
    def _format_scores(self, scores: List[GeneEssentialityScore]) -> str:
        """Format essentiality scores for prompt."""
        lines = []
        for s in scores:
            evo2_flag = (s.flags or {}).get("evo2_used")
            evo2_note = f" evo2_used={evo2_flag}" if evo2_flag is not None else ""
            lines.append(
                f"- {s.gene}: {s.essentiality_score:.2f} ({s.essentiality_level.value}) - {s.pathway_impact}{evo2_note}"
            )
        return '\n'.join(lines)
    
    def _format_pathways(self, pathways: List[PathwayAnalysis]) -> str:
        """Format pathways for prompt."""
        lines = []
        for p in pathways:
            lines.append(f"- {p.pathway_name}: {p.status.value} (score: {p.disruption_score:.2f})")
        return '\n'.join(lines)
    
    def _format_drugs(self, drugs: List[DrugRecommendation]) -> str:
        """Format drugs for prompt."""
        if not drugs:
            return "(none — matrix gating produced no positive drug hypotheses)"
        lines = []
        for i, d in enumerate(drugs[:10], 1):
            fda = "FDA ✓" if d.fda_approved else "Clinical"
            ax = getattr(d, "matrix_axis", None) or "?"
            ov = getattr(d, "override_reason", None)
            ov_s = f" | OVERRIDE: {ov}" if ov else ""
            lines.append(
                f"{i}. {d.drug_name} ({d.drug_class}) axis={ax} - {d.confidence*100:.0f}% [{fda}]{ov_s}"
            )
        return '\n'.join(lines)
    
    def _extract_summary(self, text: str) -> str:
        """Extract first paragraph as summary."""
        paragraphs = text.strip().split('\n\n')
        return paragraphs[0] if paragraphs else text[:200]
    
    def _extract_key_points(self, text: str) -> List[str]:
        """Extract bullet points from explanation."""
        points = []
        for line in text.split('\n'):
            line = line.strip()
            if line.startswith(('- ', '• ', '* ', '1.', '2.', '3.')):
                points.append(line.lstrip('- •* 0123456789.'))
        return points[:5]


