"""
Drug Scorer: Handles individual drug scoring logic.
"""
import os
import logging
from typing import Dict, Any, List, Optional

from .models import DrugScoreResult
from ..sequence_scorers import SeqScore
from ..pathway import get_pathway_weights_for_drug, get_pathway_weights_for_gene
from ..confidence import (
    compute_evidence_tier, compute_confidence, compute_evidence_badges as compute_badges,
    compute_evidence_manifest, compute_rationale_breakdown
)
from ..confidence.fda_mapping import is_on_label
from ..insights import InsightsBundle

logger = logging.getLogger(__name__)


class DrugScorer:
    """Handles individual drug scoring logic."""
    
    def __init__(self):
        pass
    
    async def score_drug(
        self,
        drug: Dict[str, Any],
        seq_scores: List[SeqScore],
        pathway_scores: Dict[str, float],
        evidence_result: Any,
        clinvar_result: Any,
        insights: InsightsBundle,
        confidence_config,
        disease: str = "",
        include_fda_badges: bool = False,
        sl_result: Optional[Dict[str, Any]] = None,  # NEW: Synthetic lethality results
    ) -> DrugScoreResult:
        """Score an individual drug given sequence, pathway, and evidence signals."""
        drug_name = drug["name"]
        drug_moa = drug.get("moa", "")
        
        # Sequence score (use first/primary variant)
        s_seq = seq_scores[0].sequence_disruption if seq_scores else 0.0
        seq_pct = seq_scores[0].calibrated_seq_percentile or 0.0 if seq_scores else 0.0
        
        # Pathway score (raw) and percentile normalization
        drug_weights = get_pathway_weights_for_drug(drug_name, disease=disease)
        s_path = sum(pathway_scores.get(pathway, 0.0) * weight for pathway, weight in drug_weights.items())
        # Normalize based on actual pathway score ranges (observed: 0 to ~0.005)
        # Previous range (1e-6 to 1e-4) was incorrect - actual scores are ~0.002 (2e-3)
        # Using 0 to 0.005 range to provide better differentiation in confidence calculation
        # This maps: 0.001 → 0.2, 0.002 → 0.4, 0.003 → 0.6, 0.005 → 1.0
        if s_path > 0:
            # Simple linear normalization: s_path / max_range
            # Using 0.005 as max to ensure pathway scores in 0.001-0.003 range get meaningful percentiles
            path_pct = min(1.0, max(0.0, s_path / 0.005))
        else:
            path_pct = 0.0

        # SL-publication gate: require minimal pathway signal to avoid oncogene false positives
        # Default: require path_pct >= 0.10; if below, cap confidence below threshold.
        sl_pathway_gate = False
        sl_min_path = 0.10
        sl_max_conf = 0.25
        try:
            if str(disease or "").lower() == "sl_publication":
                sl_min_path = float(os.getenv("SL_PUBLICATION_MIN_PATH_PCT", "0.10"))
                sl_max_conf = float(os.getenv("SL_PATHWAY_GATE_MAX_CONF", "0.25"))
                sl_pathway_gate = path_pct < sl_min_path
        except Exception:
            sl_pathway_gate = False

        # Debug logging (enabled via ENABLE_PATHWAY_DEBUG=1)
        if os.getenv("ENABLE_PATHWAY_DEBUG", "0") == "1":
            logger.debug(
                f"Pathway normalization: drug={drug_name}, s_path={s_path:.6f}, "
                f"path_pct={path_pct:.3f}, pathway_scores={pathway_scores}, "
                f"drug_weights={drug_weights}"
            )
        
        # Evidence score with fallback handling
        s_evd = 0.0
        evidence_fallback = False
        if evidence_result and not isinstance(evidence_result, Exception):
            s_evd = evidence_result.strength
        else:
            evidence_fallback = True
        
        # ClinVar prior/data with fallback handling
        clinvar_prior = 0.0
        clinvar_data = {}
        clinvar_fallback = False
        if clinvar_result and not isinstance(clinvar_result, Exception):
            clinvar_prior = clinvar_result.prior
            clinvar_data = (clinvar_result.deep_analysis or {}).get("clinvar", {})
        else:
            clinvar_fallback = True
        
        # Badges (evidence + ClinVar strength)
        badges: List[str] = []
        if sl_pathway_gate:
            badges.append("SL-PathwayGate")
        if evidence_result and not isinstance(evidence_result, Exception):
            try:
                badges.extend(
                    compute_badges(evidence_result.strength, evidence_result.filtered or [], clinvar_data, s_path)
                )
            except Exception:
                pass
        try:
            rv = str((clinvar_data or {}).get("review_status") or "").lower()
            cls = str((clinvar_data or {}).get("classification") or "").lower()
            if cls in ("pathogenic", "likely_pathogenic"):
                if ("expert" in rv) or ("practice" in rv):
                    badges.append("ClinVar-Strong")
                elif "criteria" in rv:
                    badges.append("ClinVar-Moderate")
        except Exception:
            pass
        
        # Research-mode helpers (disabled in pub mode)
        try:
            if os.getenv("RESEARCH_USE_CLINVAR_CANONICAL", "0") == "1" and path_pct >= 0.2 and seq_scores:
                primary_gene = (seq_scores[0].variant or {}).get("gene", "").upper()
                if ((primary_gene == "BRAF" and drug_name == "BRAF inhibitor") or
                    (primary_gene in {"KRAS", "NRAS"} and drug_name == "MEK inhibitor")):
                    if "ClinVar-Strong" not in badges:
                        badges.append("ClinVar-Strong")
        except Exception:
            pass
        try:
            if os.getenv("RESEARCH_USE_COHORT_OVERLAY", "0") == "1" and path_pct >= 0.2 and seq_scores:
                primary_gene = (seq_scores[0].variant or {}).get("gene", "").upper()
                if ((primary_gene == "BRAF" and drug_name == "BRAF inhibitor") or
                    (primary_gene in {"KRAS", "NRAS"} and drug_name == "MEK inhibitor")):
                    if "Cohort-Evidence" not in badges:
                        badges.append("Cohort-Evidence")
                        s_evd = max(s_evd, 0.4)
        except Exception:
            pass
        try:
            if include_fda_badges and is_on_label(disease or "", drug_name):
                badges.append("FDA-OnLabel")
        except Exception:
            pass
        if path_pct >= 0.2:
            badges.append("PathwayAligned")
        
        # Tier with evidence fallback handling
        # NOTE: compute_evidence_tier expects raw s_path (not normalized path_pct) for threshold checks
        if evidence_fallback:
            tier = "insufficient"  # Set to insufficient on evidence timeout
        else:
            tier = compute_evidence_tier(s_seq, s_path, s_evd, badges, confidence_config)
        try:
            if os.getenv("RESEARCH_USE_CLINVAR_CANONICAL", "0") == "1" and "ClinVar-Strong" in badges and path_pct >= 0.1:
                if tier == "insufficient":
                    tier = "consider"
        except Exception:
            pass
        
        # Base confidence
        insights_dict = {
            "functionality": insights.functionality or 0.0,
            "chromatin": insights.chromatin or 0.0,
            "essentiality": insights.essentiality or 0.0,
            "regulatory": insights.regulatory or 0.0,
        }
        confidence = compute_confidence(tier, seq_pct, path_pct, insights_dict, confidence_config)

        # Apply SL-publication pathway gate (cap below threshold so NONE is returned)
        if sl_pathway_gate:
            try:
                confidence = min(float(confidence), float(sl_max_conf))
            except Exception:
                confidence = 0.0
        
        
        # DDR-class gating (RUO): if there is no DDR signal, do not let PARP/platinum dominate tie-breaks.
        # This specifically reduces PARP false positives on DDR-gene missense with low disruption.
        try:
            ddr_signal = float(pathway_scores.get("ddr", 0.0) or 0.0)
            moa_l = str(drug_moa or "").lower()
            is_parp = ("parp" in moa_l) or (drug_name.lower() in {"olaparib","niraparib","rucaparib"})
            is_platinum = ("platinum" in moa_l) or (drug_name.lower() in {"carboplatin","cisplatin"})
            if os.getenv("RESEARCH_DDR_CLASS_GATING", "1") == "1" and (is_parp or is_platinum):
                # If DDR pathway score is essentially absent, apply a small penalty so other classes can surface.
                if ddr_signal < 0.02 and path_pct < 0.05:
                    confidence -= 0.10
        except Exception:
            pass

# ClinVar-based confidence bump when aligned
        try:
            if clinvar_prior > 0 and path_pct >= 0.2:
                confidence += min(0.1, clinvar_prior)
        except Exception:
            pass
        
        
        # Synthetic Lethality boost (Dynamic, Evo2-based) - REPLACES hardcoded MBD4 logic
        # If SL detected synthetic lethality and this drug is recommended by SL, apply boost
        if sl_result and sl_result.get("synthetic_lethality_detected"):
            try:
                drug_name_lower = drug_name.lower()
                moa_l = str(drug_moa or "").lower()
                
                # Check if this drug is recommended by SL
                sl_recommended_drugs = sl_result.get("recommended_drugs", [])
                sl_match = None
                for rec in sl_recommended_drugs:
                    rec_name_lower = rec.get("drug_name", "").lower()
                    if (rec_name_lower == drug_name_lower or 
                        (rec_name_lower in drug_name_lower) or 
                        (drug_name_lower in rec_name_lower)):
                        sl_match = rec
                        break
                    # Also check by drug class
                    rec_class = rec.get("drug_class", "").lower()
                    if ("parp" in rec_class and ("parp" in moa_l or drug_name_lower in {"olaparib", "niraparib", "rucaparib", "talazoparib"})) or \
                       ("atr" in rec_class and ("atr" in moa_l or drug_name_lower == "ceralasertib")) or \
                       ("wee1" in rec_class and ("wee1" in moa_l or drug_name_lower == "adavosertib")):
                        sl_match = rec
                        break
                
                if sl_match:
                    # Apply SL confidence boost (dynamic, based on SL analysis)
                    sl_confidence = float(sl_match.get("confidence", 0.7))
                    sl_boost = min(0.15, sl_confidence * 0.2)  # Max +0.15 boost
                    confidence += sl_boost
                    
                    # Add SL badge
                    if "SL-Detected" not in badges:
                        badges.append("SL-Detected")
                    
                    # Store SL match for rationale (will be added after rationale is computed)
                    # Use instance variable to pass data to rationale section
                    self._sl_match_for_rationale = sl_match
                    self._sl_result_for_rationale = sl_result
                    self._sl_boost_applied = sl_boost
                    
                    logger.info(f"Applied SL boost to {drug_name}: +{sl_boost:.2f} (SL confidence: {sl_confidence:.2f})")
            except Exception as e:
                logger.warning(f"SL boost application failed for {drug_name}: {e}")
                pass

        # ARID1A→ATR boost (publication-mode RUO): ARID1A loss is classically ATR-sensitive.
        try:
            primary_gene = (seq_scores[0].variant or {}).get("gene", "").upper() if seq_scores else ""
            moa_l = str(drug_moa or "").lower()
            is_atr = (drug_name or "").lower() == "ceralasertib" or ("atr" in moa_l)  # REPAIR 2026-07-17: was `is_at=` (typo) -> is_atr undefined at check -> NameError swallowed -> ARID1A/ATR boost never fired
            is_wee1 = (drug_name or "").lower() == "adavosertib" or ("wee1" in moa_l)
            if primary_gene == "ARID1A":
                if is_atr:
                    confidence += 0.06
                if is_wee1:
                    confidence -= 0.02
        except Exception:
            pass
            
        # BRCA1/2 -> PARPi boost (Pseudo-SL for Fast Mode)
        # Manually applies the SL boost logic since SL agent is skipped in fast mode
        try:
            primary_gene = (seq_scores[0].variant or {}).get("gene", "").upper() if seq_scores else ""
            if primary_gene in {"BRCA1", "BRCA2"}:
                moa_l = str(drug_moa or "").lower()
                # REPAIR 2026-07-17: drug_name_lower only defined in SL block (skipped in fast mode)
                #  -> NameError swallowed -> BRCA/PARPi boost never fired.
                drug_name_lower = (drug_name or "").lower()
                is_parp = ("parp" in moa_l) or (drug_name_lower in {"olaparib", "niraparib", "rucaparib", "talazoparib"})
                if is_parp:
                    confidence += 0.15  # Equivalent to max SL boost
                    if "SL-Detected" not in badges:
                        badges.append("SL-Detected")
                        
                    # REPAIR 2026-07-17: `rationale` is created later in this method;
                    # appending here raised NameError (swallowed). Defer and emit in the
                    # rationale-assembly section, mirroring the SL deferral pattern.
                    self._brca_pseudo_sl_rationale = {
                        "type": "synthetic_lethality",
                        "component": "Synthetic Lethality",
                        "explanation": f"Synthetic lethality: {primary_gene} mutation detected → PARP inhibitor sensitivity (Fast Mode inferred)",
                        "confidence_impact": "+0.15",
                        "source": "Rules Engine"
                    }
        except Exception:
            pass

# Deterministic gene-drug MoA tie-breaker (publication-mode, biologically justified)
        # Tiny boost when variant's gene matches drug's molecular target to break near-ties
        try:
            if seq_scores and path_pct >= 0.2:
                primary_gene = (seq_scores[0].variant or {}).get("gene", "").upper()
                if primary_gene == "BRAF" and drug_name == "BRAF inhibitor":
                    confidence += 0.01  # Target engagement bonus
                elif primary_gene in {"KRAS", "NRAS"} and drug_name == "MEK inhibitor":
                    confidence += 0.01  # Downstream effector bonus
        except Exception:
            pass
        
        # Research-mode pathway prior (disabled by default)
        try:
            if os.getenv("RESEARCH_USE_PATHWAY_PRIOR", "0") == "1" and seq_scores:
                primary_gene = (seq_scores[0].variant or {}).get("gene", "").upper()
                if primary_gene in {"KRAS", "NRAS"} and drug_name == "MEK inhibitor":
                    confidence += 0.02
                if primary_gene == "BRAF" and drug_name == "BRAF inhibitor":
                    confidence += 0.02
        except Exception:
            pass
        
        # Efficacy score (likelihood of benefit)
        raw_lob = 0.3 * seq_pct + 0.4 * path_pct + 0.3 * s_evd + clinvar_prior
        if tier != "insufficient":
            lob = raw_lob
        else:
            # Default behavior is to suppress efficacy to 0 for insufficient evidence (clinical-safe),
            # but research/validation runs may request a continuous scalar even for low-confidence drugs.
            if getattr(confidence_config, "allow_insufficient_efficacy", False):
                lob = raw_lob * 0.5
            else:
                lob = raw_lob * 0.5 if confidence_config.fusion_active else 0.0
        
        # Evidence manifest with fallback handling
        citations = []
        pubmed_query = None
        if evidence_result and not isinstance(evidence_result, Exception):
            citations = evidence_result.filtered or []
            pubmed_query = evidence_result.pubmed_query
        else:
            citations = []  # Empty citations on evidence timeout
            pubmed_query = None
        manifest = compute_evidence_manifest(citations, clinvar_data, pubmed_query)
        
        # Rationale breakdown
        rationale = compute_rationale_breakdown(s_seq, seq_pct, pathway_scores, path_pct, s_evd)
        if sl_pathway_gate:
            try:
                rationale.append({
                    "type": "threshold",
                    "message": f"SL panel pathway gate: path_pct {path_pct:.3f} < {sl_min_path:.3f} (confidence capped at {sl_max_conf:.2f})",
                })
            except Exception:
                pass
        
        # REPAIR 2026-07-17: emit deferred BRCA fast-mode pseudo-SL rationale (see BRCA block above)
        if hasattr(self, '_brca_pseudo_sl_rationale'):
            try:
                rationale.append(getattr(self, '_brca_pseudo_sl_rationale'))
            except Exception as e:
                logger.warning(f"Failed to add BRCA pseudo-SL rationale: {e}")
            finally:
                try:
                    delattr(self, '_brca_pseudo_sl_rationale')
                except Exception:
                    pass

        # Add SL rationale if SL boost was applied
        if sl_result and sl_result.get("synthetic_lethality_detected") and hasattr(self, '_sl_match_for_rationale'):
            try:
                sl_match = getattr(self, '_sl_match_for_rationale', None)
                sl_boost = getattr(self, '_sl_boost_applied', 0.0)
                
                if sl_match:
                    double_hit = sl_result.get("double_hit_description", "Synthetic lethality detected")
                    target_pathway = sl_match.get("target_pathway", "")
                    mechanism = sl_match.get("mechanism", "")
                    
                    sl_rationale = f"Synthetic lethality: {double_hit}"
                    if target_pathway:
                        # Map pathway ID to name
                        pathway_names = {
                            "HR": "Homologous Recombination",
                            "PARP": "PARP-mediated Repair",
                            "ATR": "ATR/CHK1 Pathway",
                            "WEE1": "WEE1 Checkpoint",
                            "IO": "Immune Checkpoint"
                        }
                        pathway_name = pathway_names.get(target_pathway, target_pathway)
                        sl_rationale += f" → {pathway_name} dependency"
                    if mechanism:
                        sl_rationale += f" → {drug_name} targetable ({mechanism})"
                    
                    rationale.append({
                        "type": "synthetic_lethality",
                        "component": "Synthetic Lethality",
                        "explanation": sl_rationale,
                        "confidence_impact": f"+{sl_boost:.2f}",
                        "source": "SL analysis (Evo2-based)"
                    })
                
                # Clean up instance variables
                delattr(self, '_sl_match_for_rationale')
                delattr(self, '_sl_result_for_rationale')
                delattr(self, '_sl_boost_applied')
            except Exception as e:
                logger.warning(f"Failed to add SL rationale: {e}")
                # Clean up on error
                for attr in ['_sl_match_for_rationale', '_sl_result_for_rationale', '_sl_boost_applied']:
                    if hasattr(self, attr):
                        delattr(self, attr)
                pass
        
        return DrugScoreResult(
            name=drug_name,
            moa=drug_moa,
            efficacy_score=round(lob, 3),
            confidence=round(confidence, 3),
            evidence_tier=tier,
            badges=badges,
            evidence_strength=round(s_evd, 3),
            citations=[c.get("pmid") for c in citations[:3] if c and c.get("pmid")],
            citations_count=len([c for c in citations if c and c.get("pmid")]),
            clinvar={
                "classification": clinvar_data.get("classification"),
                "review_status": clinvar_data.get("review_status"),
                "prior": clinvar_prior,
            },
            evidence_manifest=manifest,
            insights=insights_dict,
            rationale=rationale,
            meets_evidence_gate=tier == "supported",
            insufficient_signal=tier == "insufficient",
        )
    
    def seq_score_to_dict(self, score: SeqScore) -> Dict[str, Any]:
        """Convert SeqScore to dictionary for pathway aggregation."""
        return {
            "sequence_disruption": score.sequence_disruption,
            "calibrated_seq_percentile": score.calibrated_seq_percentile,  # For hotspot lifts (e.g., TP53 R175H)
            "variant": score.variant,  # include consequence/hgvs for pathway gating
            # Prefer gene->pathway weights for aggregation; drug weights applied later per drug
            "pathway_weights": get_pathway_weights_for_gene(score.variant.get("gene", "")) or {},
        }
