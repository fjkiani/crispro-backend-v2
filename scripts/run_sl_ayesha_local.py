"""
Run Synthetic Lethality agent for Ayesha (AK) locally.

Goal:
- Produce a real `recommended_drugs` ranking (incl. PARP inhibitors) with rationales.
- Avoid any hard-coded UI payloads.
- When allele-complete variants are provided, actually call Evo2 and prove it via
  evo2_raw_delta / evo2_window_used (and sequence_disruption) in the output.

Prerequisites:
- Backend running (e.g. uvicorn) so /api/evo/score_variant_multi is available.
- EVO_URL_1B in .env points at Modal Evo2 (e.g. https://crispro--evo-service-evoservice-api.modal.run).
  The backend proxies SL agent -> /api/evo -> EVO_URL_1B -> Modal /score_variant_multi;
  Modal returns min_delta/window_used -> scorer -> sequence_disruption, evo2_raw_delta, evo2_window_used.

Notes:
- We disable AI explanations to avoid external LLM dependencies.
- We use allele-complete MBD4 + TP53 from benchmark-style coords so Evo2 is
  actually invoked. MBD4: Ayesha-like LOF (frameshift); TP53: missense proxy.
"""

import asyncio
import json
import sys

from api.services.synthetic_lethality.models import MutationInput, SLOptions, SyntheticLethalityRequest
from api.services.synthetic_lethality.sl_agent import SyntheticLethalityAgent


# Allele-complete variants (GRCh38) so EssentialityScorer calls Evo2.
# MBD4: benchmark MBD4|p.Trp569Ter (LOF proxy for Ayesha MBD4). TP53: p.R175H.
AYESHA_MUTATIONS_ALLELE_COMPLETE = [
    MutationInput(
        gene="MBD4",
        hgvs_c="c.1706G>A",
        hgvs_p="p.Trp569Ter",
        consequence="stop_gained",
        chrom="3",
        pos=129150847,
        ref="G",
        alt="A",
    ),
    MutationInput(
        gene="TP53",
        hgvs_c="c.524G>A",
        hgvs_p="p.R175H",
        consequence="missense_variant",
        chrom="17",
        pos=7578406,
        ref="A",
        alt="C",
    ),
]


async def main() -> None:
    req = SyntheticLethalityRequest(
        disease="ovarian_cancer",
        mutations=AYESHA_MUTATIONS_ALLELE_COMPLETE,
        options=SLOptions(
            model_id="evo2_1b",
            include_explanations=False,
            explanation_audience="clinician",
        ),
    )

    agent = SyntheticLethalityAgent()
    res = await agent.analyze(req)

    out = {
        "synthetic_lethality_detected": res.synthetic_lethality_detected,
        "double_hit_description": res.double_hit_description,
        "evo2_called": res.evo2_used,
        "essentiality_scores": [
            {
                "gene": s.gene,
                "essentiality_score": s.essentiality_score,
                "essentiality_level": s.essentiality_level.value,
                "sequence_disruption": s.sequence_disruption,
                "evo2_raw_delta": getattr(s, "evo2_raw_delta", None),
                "evo2_window_used": getattr(s, "evo2_window_used", None),
                "pathway_impact": s.pathway_impact,
                "functional_consequence": s.functional_consequence,
                "flags": s.flags,
                "confidence": s.confidence,
            }
            for s in res.essentiality_scores
        ],
        "broken_pathways": [
            {
                "pathway_name": p.pathway_name,
                "pathway_id": p.pathway_id,
                "status": p.status.value,
                "genes_affected": p.genes_affected,
                "disruption_score": p.disruption_score,
                "description": p.description,
            }
            for p in res.broken_pathways
        ],
        "essential_pathways": [
            {
                "pathway_name": p.pathway_name,
                "pathway_id": p.pathway_id,
                "status": p.status.value,
                "description": p.description,
                "disruption_score": p.disruption_score,
            }
            for p in res.essential_pathways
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
            }
            for d in res.recommended_drugs
        ],
        "suggested_therapy": res.suggested_therapy,
        "provenance": res.provenance,
    }

    print(json.dumps(out, indent=2))

    # Assert Evo2 was actually called when we send allele-complete variants.
    if not res.evo2_used:
        print(
            "\nFAIL: evo2_called=false. Backend /api/evo and EVO_URL_1B must be up; "
            "EssentialityScorer skips Evo2 when chrom/pos/ref/alt missing.",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())

