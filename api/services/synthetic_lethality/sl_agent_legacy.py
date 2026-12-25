"""
Synthetic Lethality & Essentiality Agent - Main Orchestrator

Pipeline:
1. Score gene essentiality (Evo2 + pathway impact)
2. Map broken pathways
3. Identify essential backup pathways
4. Recommend drugs targeting essential backups
5. Generate AI explanations

Evo2 usage is reported per-variant via flags.evo2_called receipts; no aggregate accuracy claim.
"""
from typing import List, Optional, Dict, Any
from datetime import datetime
import logging
import asyncio

from .essentiality_scorer import EssentialityScorer
from .pathway_mapper import PathwayMapper
from .dependency_identifier import DependencyIdentifier
from .drug_recommender import DrugRecommender
from .explanation_generator import ExplanationGenerator
from .heuristic_controller import HeuristicController
from api.services.variant_resolution import resolve_hgvs_to_grch38, left_pad_single_base_deletion
from .models import (
    SyntheticLethalityRequest,
    SyntheticLethalityResult,
    GeneEssentialityScore,
    PathwayAnalysis,
    DrugRecommendation,
    PathwayStatus,
    MutationInput,
    EssentialityLevel
)

logger = logging.getLogger(__name__)


class SyntheticLethalityAgent:
    """
    Synthetic Lethality & Gene Essentiality Analysis Agent.
    
    Pipeline:
    1. Score gene essentiality (Evo2 + pathway impact)
    2. Map broken pathways
    3. Identify essential backup pathways
    4. Recommend drugs targeting essential backups
    5. Generate AI explanations
    
    Evo2 usage is reported per-variant via flags.evo2_called receipts; no aggregate accuracy claim.
    """
    
    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
        self.essentiality_scorer = EssentialityScorer(api_base)
        self.pathway_mapper = PathwayMapper()
        self.dependency_identifier = DependencyIdentifier()
        self.drug_recommender = DrugRecommender()
        self.explanation_generator = ExplanationGenerator(api_base)
        self.hc = HeuristicController()
    
    async def analyze(
        self,
        request: SyntheticLethalityRequest
    ) -> SyntheticLethalityResult:
        """
        Perform complete synthetic lethality analysis.
        
        Args:
            request: Patient mutations and disease context
        
        Returns:
            SyntheticLethalityResult with all analyses
        """
        start_time = datetime.utcnow()
        logger.info(f"Starting SL analysis for {request.disease}")
        
        mutations = request.mutations
        disease = request.disease
        options = request.options
        if options is None:
            from .models import SLOptions as _SLOptions
            options = _SLOptions()

        # -----------------------------
        # Step 0: HGVS -> GRCh38 resolve
        # -----------------------------
        # If requested, resolve missing allele-complete fields using Ensembl VEP (receipt-backed),
        # and normalize deletion alleles via left-padding when Ensembl uses ALT='-'.
        hgvs_resolution: List[Dict[str, Any]] = []
        normalized_mutations: List[MutationInput] = []

        for m in (mutations or []):
            # Ensure MutationInput instance
            if not isinstance(m, MutationInput):
                try:
                    m = MutationInput(**dict(m))  # type: ignore[arg-type]
                except Exception:
                    continue

            is_allele_complete = (
                m.chrom is not None
                and m.pos is not None
                and m.ref is not None
                and m.alt is not None
            )
            if is_allele_complete:
                normalized_mutations.append(m)
                continue

            hgvs_used = None
            if bool(getattr(options, "resolve_hgvs_to_grch38", True)) and m.gene and m.hgvs_c:
                # Ensure "GENE:c.123A>T" form (Ensembl VEP HGVS endpoint expects HGVS strings).
                hgvs_used = f"{m.gene}:{m.hgvs_c}" if ":" not in str(m.hgvs_c) else str(m.hgvs_c)

            if not hgvs_used:
                hgvs_resolution.append(
                    {
                        "gene": m.gene,
                        "ok": False,
                        "reason": "missing_allele_complete_fields_no_hgvs_c",
                    }
                )
                normalized_mutations.append(m)
                continue

            receipt = await resolve_hgvs_to_grch38(hgvs=hgvs_used)
            hgvs_resolution.append({"gene": m.gene, "hgvs": hgvs_used, "ok": bool(receipt.get("ok")), "receipt": receipt})
            if receipt.get("ok"):
                resp = receipt.get("response") or {}
                chrom = resp.get("chrom")
                pos = resp.get("pos")
                ref = resp.get("ref")
                alt = resp.get("alt")
                asm = resp.get("assembly") or "GRCh38"
                norm = (resp.get("normalization") or {})

                # If Ensembl reports a deletion as ALT='-' with 1bp REF, left-pad to VCF-style allele.
                if bool(norm.get("needs_left_padding_for_deletion")) and chrom and pos and ref:
                    pad = await left_pad_single_base_deletion(
                        chrom=str(chrom),
                        pos_1based=int(pos),
                        deleted_base_ref=str(ref),
                        assembly=str(asm),
                    )
                    hgvs_resolution.append({"gene": m.gene, "hgvs": hgvs_used, "ok": bool(pad.get("ok")), "note": "left_pad_deletion", "receipt": pad})
                    if pad.get("ok"):
                        nv = pad.get("new_variant") or {}
                        m.chrom = nv.get("chrom")
                        m.pos = nv.get("pos")
                        m.ref = nv.get("ref")
                        m.alt = nv.get("alt")
                else:
                    m.chrom = chrom
                    m.pos = pos
                    m.ref = ref
                    m.alt = alt

            normalized_mutations.append(m)

        mutations = normalized_mutations
        
        # Step 1: Score gene essentiality for each mutation
        logger.info("Step 1: Scoring gene essentiality")
        essentiality_scores = await self._score_all_genes(mutations, disease)
        
        # Step 2: Map broken pathways
        logger.info("Step 2: Mapping broken pathways")
        broken_pathways = self.pathway_mapper.map_broken_pathways(
            essentiality_scores=essentiality_scores
        )
        
        # Step 3: Identify essential backup pathways
        logger.info("Step 3: Identifying essential backups")
        essential_pathways = self.dependency_identifier.identify_dependencies(
            broken_pathways=broken_pathways,
            disease=disease
        )
        
        # Step 4: Recommend drugs targeting essential pathways
        logger.info("Step 4: Recommending drugs")
        recommended_drugs = self.drug_recommender.recommend(
            essential_pathways=essential_pathways,
            disease=disease,
            essentiality_scores=essentiality_scores
        )
        
        # Step 5: Determine if synthetic lethality detected
        sl_detected = self._detect_synthetic_lethality(
            broken_pathways=broken_pathways,
            essential_pathways=essential_pathways
        )
        
        double_hit = self._describe_double_hit(broken_pathways) if sl_detected else None
        
        # Step 6: Generate AI explanation (if requested)
        explanation = None
        if bool(getattr(options, "include_explanations", True)):
            logger.info("Step 6: Generating AI explanation")
            explanation = await self.explanation_generator.generate(
                essentiality_scores=essentiality_scores,
                broken_pathways=broken_pathways,
                essential_pathways=essential_pathways,
                recommended_drugs=recommended_drugs,
                audience=getattr(options, "explanation_audience", "clinician"),
                provider=getattr(options, "explanation_provider", "gemini"),
            )
        
        # Build result
        elapsed_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)
        # NOTE: evo2_used is centrally enforced by HC (flags.evo2_called).
        evo2_used = any(bool((getattr(s, "flags", {}) or {}).get("evo2_called")) for s in essentiality_scores)
        benchmark_note = (
            "Evo2 called on allele-complete variants (per-variant receipts in variants_sent_to_engine)"
            if evo2_used
            else "Evo2 skipped (no allele-complete variants or backend unavailable)"
        )

        # Engine receipts for auditability.
        variants_sent_to_engine: List[Dict[str, Any]] = []
        variants_excluded: List[Dict[str, Any]] = []
        for s in essentiality_scores:
            flags = getattr(s, "flags", {}) or {}
            evo2_receipt = flags.get("evo2_receipt")
            if bool(flags.get("evo2_called")):
                variants_sent_to_engine.append(
                    {
                        "gene": getattr(s, "gene", None),
                        "evo2_raw_delta": float(getattr(s, "evo2_raw_delta", 0.0) or 0.0),
                        "evo2_window_used": int(getattr(s, "evo2_window_used", 0) or 0),
                        "evo2_receipt": evo2_receipt,
                    }
                )
            else:
                reason = None
                try:
                    reason = (evo2_receipt or {}).get("reason") or (evo2_receipt or {}).get("error")
                except Exception:
                    reason = None
                variants_excluded.append(
                    {
                        "gene": getattr(s, "gene", None),
                        "reason": reason or "not_scored",
                        "evo2_receipt": evo2_receipt,
                    }
                )

        # -----------------------------
        # UI helper: explicit gating (prevents frontend guessing)
        # -----------------------------
        gating: Dict[str, Any] = {}
        try:
            essential_ids = {getattr(p, "pathway_id", None) for p in (essential_pathways or [])}
            essential_ids = {str(x) for x in essential_ids if x}
            if ("HR" in essential_ids) or ("PARP" in essential_ids):
                gating["parp_axis"] = {
                    "status": "missing_data",
                    "requires": ["HRD_score", "HRR_biallelic_status_or_LOH", "platinum_phenotype"],
                    "note": "PARP-axis interpretation should be gated by HRD/HRR and clinical phenotype (RUO).",
                }
            if ("ATR" in essential_ids) or ("WEE1" in essential_ids) or ("CHECKPOINT" in essential_ids):
                gating["checkpoint_axis"] = {
                    "status": "present_in_model",
                    "note": "Checkpoint-axis opportunity is mechanism-aligned at the axis level (RUO).",
                }
        except Exception:
            gating = {}

        true_scoring_required = bool(getattr(options, "true_scoring_required", False))
        status = "ok"
        if true_scoring_required:
            # 1) Must have at least one receipt-backed upstream score.
            if not variants_sent_to_engine:
                status = "failed_true_scoring_no_variants_sent"
                sl_detected = False
                double_hit = None
                broken_pathways = []
                essential_pathways = []
                recommended_drugs = []
            else:
                # 2) Any gene used to set a broken pathway must be score-backed.
                genes_required = set()
                for p in (broken_pathways or []):
                    if getattr(p, "status", None) in (PathwayStatus.NON_FUNCTIONAL, PathwayStatus.COMPROMISED):
                        for g in (getattr(p, "genes_affected", None) or []):
                            if g:
                                genes_required.add(str(g).upper())
                scored_genes = set(str(v.get("gene") or "").upper() for v in variants_sent_to_engine)
                missing = sorted(list(genes_required - scored_genes))
                if missing:
                    status = "failed_true_scoring_missing_engine_receipts"
                    sl_detected = False
                    double_hit = None
                    broken_pathways = []
                    essential_pathways = []
                    recommended_drugs = []
        result = SyntheticLethalityResult(
            patient_id=None,  # Set by caller if needed
            disease=disease,
            synthetic_lethality_detected=sl_detected,
            double_hit_description=double_hit,
            essentiality_scores=essentiality_scores,
            broken_pathways=broken_pathways,
            essential_pathways=essential_pathways,
            recommended_drugs=recommended_drugs,
            suggested_therapy=recommended_drugs[0].drug_name if recommended_drugs else "platinum",
            explanation=explanation,
            calculation_time_ms=elapsed_ms,
            evo2_used=evo2_used,
            gating=gating,
            provenance={
                "agent": "SyntheticLethalityAgent",
                "version": "2.1",
                "benchmark_validation": benchmark_note,
                "pipeline": ["essentiality", "pathways", "dependencies", "drugs", "explanation"],
                "status": status,
                "true_scoring_required": true_scoring_required,
                "hgvs_resolution": hgvs_resolution,
                "sequence_scoring": {
                    "engine_used": "evo2_via_api_evo_score_variant_multi",
                    "variants_sent_to_engine": variants_sent_to_engine,
                    "variants_excluded": variants_excluded,
                },
                "decision_rule": {
                    "sl_detected_criteria": {
                        "has_broken_pathway_status_in": ["non_functional", "compromised"],
                        "has_essential_backups": True,
                    }
                },
            },
        )

        # FINAL STEP: Heuristic Controller (HC) / Consistency Gate
        # - Attaches explicit provenance (detection method + signals)
        # - Enforces Evo2 usage integrity via flags.evo2_called
        # - Adds diagnostic-only delta warnings and sanity caps
        result = self.hc.apply(
            result=result,
            essentiality_scores=essentiality_scores,
            broken_pathways=broken_pathways,
            essential_pathways=essential_pathways,
            recommended_drugs=recommended_drugs,
        )
        
        logger.info(
            f"SL analysis complete: detected={sl_detected}, "
            f"drugs={len(recommended_drugs)}, time={elapsed_ms}ms"
        )
        
        return result
    
    async def _score_all_genes(
        self,
        mutations: List[MutationInput],
        disease: str
    ) -> List[GeneEssentialityScore]:
        """Score essentiality for all mutated genes."""
        scores = []
        
        # Score in parallel for speed
        tasks = [
            self.essentiality_scorer.score(mutation, disease)
            for mutation in mutations
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for mutation, result in zip(mutations, results):
            if isinstance(result, Exception):
                logger.warning(f"Failed to score {mutation.gene}: {result}")
                # Return default score on error
                scores.append(self._default_essentiality_score(mutation))
            else:
                scores.append(result)
        
        return scores
    
    def _detect_synthetic_lethality(
        self,
        broken_pathways: List[PathwayAnalysis],
        essential_pathways: List[PathwayAnalysis]
    ) -> bool:
        """
        Detect if synthetic lethality conditions are met.
        
        Criteria:
        1. At least one pathway is NON_FUNCTIONAL or COMPROMISED
        2. At least one essential backup pathway is identified
        """
        has_broken = any(
            p.status in [PathwayStatus.NON_FUNCTIONAL, PathwayStatus.COMPROMISED]
            for p in broken_pathways
        )
        has_essential = len(essential_pathways) > 0
        
        return has_broken and has_essential
    
    def _describe_double_hit(self, broken_pathways: List[PathwayAnalysis]) -> str:
        """Generate human-readable double-hit description."""
        broken_names = [p.pathway_name for p in broken_pathways if p.status == PathwayStatus.NON_FUNCTIONAL]
        
        if len(broken_names) >= 2:
            return f"{broken_names[0]} + {broken_names[1]} double-hit"
        elif len(broken_names) == 1:
            return f"{broken_names[0]} pathway loss"
        else:
            return "Pathway compromise detected"
    
    def _default_essentiality_score(self, mutation: MutationInput) -> GeneEssentialityScore:
        """
        Return default score when Evo2 fails.
        
        FIX: Make fallback NON-ACTIONABLE by design:
        - sequence_disruption=0.0 (not 0.5!)
        - essentiality_score=0.35 (base only, no Evo2 boost)
        - confidence=0.2 (very low - signals uncertainty)
        
        This prevents downstream logic from treating Evo2-down as "actionable-ish"
        """
        return GeneEssentialityScore(
            gene=mutation.gene.upper(),
            essentiality_score=0.35,  # FIX: Base only, no Evo2 boost
            essentiality_level=EssentialityLevel.LOW,  # FIX: Always LOW when Evo2 unavailable
            sequence_disruption=0.0,  # FIX: No disruption detected without Evo2
            pathway_impact="Unknown - Evo2 unavailable",
            functional_consequence="Unknown - computational scoring unavailable",
            flags={"evo2_fallback": True, "evo2_called": False},  # FIX: Explicit HC boolean
            evo2_raw_delta=0.0,
            evo2_window_used=0,  # 0 = Evo2 not called
            confidence=0.2  # FIX: Very low confidence - non-actionable
        )

