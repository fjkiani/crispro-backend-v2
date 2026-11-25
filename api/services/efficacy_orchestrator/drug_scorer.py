"""
Drug Scorer: Handles individual drug scoring logic.
"""
import math
import os
import logging
from typing import Dict, Any, List, Optional

from .models import DrugScoreResult
from ..sequence_scorers import SeqScore
from ..pathway import (
    get_pathway_weights_for_drug,
    get_pathway_weights_for_gene,
    classify_braf_structural_class,
)
from ..confidence import (
    compute_evidence_tier, compute_confidence, compute_evidence_badges as compute_badges,
    compute_evidence_manifest, compute_rationale_breakdown
)
from ..confidence.fda_mapping import is_on_label
from ..insights import InsightsBundle

logger = logging.getLogger(__name__)


def evaluate_molecular_contraindication_gate(
    drug: Dict[str, Any],
    variants: List[Dict[str, Any]],
    tumor_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Evaluate the Hard Molecular Contraindication Gate G(i, d) in {0.0, 1.0}.

    Enforces:
      1) BRAF_Monomer_Inhibitor (Dabrafenib/Vemurafenib/Encorafenib):
         - G = 1.0 ONLY when a Class I monomeric BRAF V600 (V600E/K/D/R) variant is present.
         - G = 0.0 (CONTRAINDICATED) on BRAF-wildtype tumors (e.g., TP53 R273H alone, KRAS/NRAS mutant)
           or Class III kinase-dead BRAF (D594G/N/A, G466V/E) or Class II BRAF dimers (K601E, L597Q, G469A),
           blocking paradoxical CRAF transactivation.
      2) MEK_Inhibitor (Trametinib/Cobimetinib/Selumetinib):
         - G = 1.0 on KRAS, NRAS, Class I BRAF V600, Class II BRAF, or Class III kinase-dead BRAF (D594G/N/A, G466V/E).
      3) BCL2_Inhibitor (Venetoclax):
         - G = 0.0 when 1q21 / MCL1 / CKS1B / BCL2L1 amplification is present without t(11;14) / CCND1 / BCL2-high.
      4) Proteasome_Inhibitor (Bortezomib/Carfilzomib/Ixazomib):
         - G = 0.0 when PSMB5 binding-pocket mutation (A49T, A108T, G322A, M45I, C52F, T31A) is present.
      5) IMiD_CELMoD (Lenalidomide/Pomalidomide):
         - G = 0.0 when CRBN loss-of-function or IMiD-binding pocket mutation is present.
    """
    drug_name = str(drug.get("name") or "")
    drug_class = str(drug.get("drug_class") or drug_name)
    legacy_name = str(drug.get("legacy_name") or "")
    d_upper = f"{drug_name} {drug_class} {legacy_name}".upper()
    tc = tumor_context or {}

    genes_mut: Dict[str, List[str]] = {}
    consequences: Dict[str, List[str]] = {}
    for v in (variants or []):
        if not isinstance(v, dict):
            continue
        g = str(v.get("gene") or "").strip().upper()
        p = str(v.get("hgvs_p") or v.get("protein_change") or "").strip()
        c = str(v.get("consequence") or "").strip().lower()
        if g:
            genes_mut.setdefault(g, []).append(p)
            consequences.setdefault(g, []).append(c)

    # Check BRAF status
    braf_variants = genes_mut.get("BRAF", [])
    braf_classes = [classify_braf_structural_class(p) for p in braf_variants] if braf_variants else []
    has_braf_class_i = "CLASS_I_V600" in braf_classes
    has_braf_class_iii = "CLASS_III_KINASE_DEAD" in braf_classes
    has_braf_class_ii = "CLASS_II_DIMER" in braf_classes

    # 1. BRAF Monomer Inhibitor Gate
    if "BRAF_MONOMER_INHIBITOR" in d_upper or drug_name.lower() in {"braf inhibitor", "dabrafenib", "vemurafenib", "encorafenib"}:
        if has_braf_class_iii:
            return {
                "gate": 0.0,
                "contraindicated": True,
                "code": "CONTRAINDICATED_CLASS_III_KINASE_DEAD_BRAF",
                "reason": "Class III kinase-dead BRAF (D594G/N/A, G466V/E) signals via RAS-dependent CRAF heterodimers; monomeric BRAF inhibitors are contraindicated (paradoxical CRAF activation). Route to MEK_Inhibitor.",
            }
        if has_braf_class_ii:
            return {
                "gate": 0.0,
                "contraindicated": True,
                "code": "CONTRAINDICATED_CLASS_II_DIMER_BRAF",
                "reason": "Class II BRAF dimer mutation is resistant to monomeric BRAF inhibitors. Route to MEK_Inhibitor.",
            }
        if not has_braf_class_i:
            return {
                "gate": 0.0,
                "contraindicated": True,
                "code": "CONTRAINDICATED_BRAF_WILD_TYPE_PARADOXICAL_ERK",
                "reason": "BRAF-wildtype tumor (no Class I BRAF V600 mutation): monomeric BRAF inhibitor is contraindicated due to paradoxical CRAF transactivation.",
            }
        return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_BRAF_CLASS_I_V600", "reason": "Class I BRAF V600 monomer mutation demonstrated."}

    # 2. MEK Inhibitor Gate
    if "MEK_INHIBITOR" in d_upper or drug_name.lower() in {"mek inhibitor", "trametinib", "cobimetinib", "selumetinib"}:
        has_mapk_driver = any(g in genes_mut for g in ("KRAS", "NRAS", "HRAS", "BRAF", "MAP2K1", "MAP2K2", "MAPK1", "NF1"))
        if has_braf_class_iii:
            return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_CLASS_III_BRAF_CRAF_MEK", "reason": "Class III kinase-dead BRAF activates CRAF->MEK->ERK; sensitive to MEK inhibition."}
        if has_mapk_driver:
            return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_MAPK_DRIVER", "reason": "MAPK/RAS driver mutation demonstrated."}
        return {"gate": 0.0, "contraindicated": False, "code": "NO_MAPK_DRIVER_DEMONSTRATED", "reason": "No RAS/RAF/MEK/NF1 driver mutation demonstrated."}

    # 3. BCL2 Inhibitor Gate (Venetoclax)
    if "BCL2_INHIBITOR" in d_upper or drug_name.lower() in {"bcl2 inhibitor", "venetoclax"}:
        has_t11_14 = bool(tc.get("t_11_14")) or ("CCND1" in genes_mut) or ("BCL2" in genes_mut)
        has_mcl1_amp = bool(tc.get("gain_1q21")) or ("MCL1" in genes_mut) or ("CKS1B" in genes_mut) or ("BCL2L1" in genes_mut)
        if has_mcl1_amp and not has_t11_14:
            return {
                "gate": 0.0,
                "contraindicated": True,
                "code": "CONTRAINDICATED_MCL1_1Q21_RESISTANCE",
                "reason": "1q21 / MCL1 / BCL2L1 co-amplification without t(11;14) confers intrinsic Venetoclax resistance.",
            }
        if has_t11_14:
            return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_T11_14_BCL2_HIGH", "reason": "t(11;14) / CCND1 / BCL2 dependency demonstrated."}
        return {"gate": 0.0, "contraindicated": False, "code": "NO_T11_14_BCL2_BIOMARKER", "reason": "Venetoclax restricted to t(11;14) / high BCL2:(MCL1+BCL2L1) MM (BELLINI safety gate)."}

    # 4. Proteasome Inhibitor Gate (Bortezomib / Carfilzomib / Ixazomib)
    if "PROTEASOME" in d_upper or drug_name.lower() in {"proteasome inhibitor", "bortezomib", "carfilzomib", "ixazomib"}:
        if "PSMB5" in genes_mut:
            return {
                "gate": 0.0,
                "contraindicated": True,
                "code": "CONTRAINDICATED_PSMB5_POCKET_MUTATION",
                "reason": "PSMB5 binding-pocket mutation abrogates 26S proteasome beta5 inhibitor binding.",
            }
        return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_PROTEASOME_BACKBONE", "reason": "PSMB5 intact."}

    # 5. IMiD / CELMoD Gate (Lenalidomide / Pomalidomide)
    if "IMID" in d_upper or "CELMOD" in d_upper or drug_name.lower() in {"imid", "lenalidomide", "pomalidomide", "iberdomide"}:
        if "CRBN" in genes_mut:
            return {
                "gate": 0.0,
                "contraindicated": True,
                "code": "CONTRAINDICATED_CRBN_LOSS_OF_FUNCTION",
                "reason": "CRBN loss-of-function or IMiD-binding pocket mutation abolishes CRL4-CRBN E3 ligase activity.",
            }
        return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_CRBN_INTACT", "reason": "CRBN intact."}

    # 6. FGFR3 Inhibitor Gate (Erdafitinib)
    if "FGFR3_INHIBITOR" in d_upper or drug_name.lower() in {"fgfr3 inhibitor", "erdafitinib"}:
        has_fgfr3 = any(g in genes_mut for g in ("FGFR3", "WHSC1", "NSD2", "MMSET"))
        if has_fgfr3 or bool(tc.get("t_4_14")):
            return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_FGFR3_T4_14", "reason": "FGFR3 / t(4;14) alteration demonstrated."}
        return {"gate": 0.0, "contraindicated": False, "code": "NO_FGFR3_DRIVER", "reason": "No activating FGFR3 mutation or t(4;14) translocation demonstrated."}

    # 7. XPO1 Inhibitor Gate (Selinexor)
    if "XPO1_INHIBITOR" in d_upper or "FGFR3_AND_XPO1_HIGHRISK" in d_upper or drug_name.lower() in {"xpo1 inhibitor", "selinexor"}:
        has_xpo1_tp53 = any(g in genes_mut for g in ("TP53", "XPO1", "RB1", "CDKN2A", "MDM2", "CHEK2"))
        if has_xpo1_tp53 or bool(tc.get("del_17p")):
            return {"gate": 1.0, "contraindicated": False, "code": "ELIGIBLE_TP53_XPO1_HIGHRISK", "reason": "TP53 / del(17p) / XPO1 high-risk nuclear-export alteration demonstrated."}
        return {"gate": 0.0, "contraindicated": False, "code": "NO_TP53_XPO1_HIGHRISK_DRIVER", "reason": "No TP53 / del(17p) / XPO1 high-risk driver demonstrated."}

    return {"gate": 1.0, "contraindicated": False, "code": "UNGATED", "reason": "No contraindication gate triggered."}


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
        tumor_context: Optional[Dict[str, Any]] = None,
        all_variants: Optional[List[Dict[str, Any]]] = None,
        matrix_evidence_strength: Optional[float] = None,
        matrix_evidence_note: Optional[str] = None,
    ) -> DrugScoreResult:
        """Score an individual drug given sequence, pathway, and evidence signals."""
        drug_name = drug["name"]
        drug_moa = drug.get("moa", "")

        # Extract active request context if attached by score_drugs_in_panel
        active_req = getattr(self, "_active_request", None)
        full_seq_scores = getattr(self, "_active_full_seq_scores", None)
        if tumor_context is None and active_req is not None:
            tc_raw = getattr(active_req, "tumor_context", None)
            if isinstance(tc_raw, dict):
                tumor_context = tc_raw
            elif tc_raw is not None and hasattr(tc_raw, "__dict__"):
                tumor_context = tc_raw.__dict__

        # Extract variants for Hard Molecular Contraindication Gate G(i, d)
        if all_variants is not None:
            variants_for_gate = all_variants
        elif active_req is not None and getattr(active_req, "mutations", None):
            variants_for_gate = list(getattr(active_req, "mutations", None) or [])
        elif full_seq_scores:
            variants_for_gate = [(s.variant or {}) for s in full_seq_scores if getattr(s, "variant", None)]
        else:
            variants_for_gate = [(s.variant or {}) for s in (seq_scores or []) if getattr(s, "variant", None)]

        gate_eval = evaluate_molecular_contraindication_gate(
            drug=drug,
            variants=variants_for_gate,
            tumor_context=tumor_context,
        )
        g_val = float(gate_eval.get("gate", 1.0))
        is_contraindicated = bool(gate_eval.get("contraindicated", False))

        # Sequence score (use first/primary variant)
        s_seq = seq_scores[0].sequence_disruption if seq_scores else 0.0
        seq_pct = seq_scores[0].calibrated_seq_percentile or 0.0 if seq_scores else 0.0
        
        # Pathway score (raw) and continuous [0, 1] normalization (no 0.005 -> 0.50 cliff).
        # Variant-derived pathway scores live on [0, 0.50] (0.50 * calibrated_seq_percentile),
        # while tumor-context biomarker micro-boosts (parp_synthetic_lethality, immune, vegf, etc.)
        # live on [0, 0.005] when no variant populates that pathway.
        BIOMARKER_MICRO_PATHWAYS = {
            "parp_synthetic_lethality",
            "platinum_crosslink",
            "atr_replication_stress",
            "wee1_g2m_checkpoint",
            "immune",
            "io",
            "vegf",
            "cell_cycle",
        }
        ORTHOGONAL_DNA_REPAIR_AXES = {"ber", "hrr", "atr_rss"}
        drug_weights = get_pathway_weights_for_drug(drug_name, disease=disease)
        s_path = sum(pathway_scores.get(pathway, 0.0) * weight for pathway, weight in drug_weights.items())
        if s_path > 0:
            s_path_bio = 0.0
            s_path_var = 0.0
            for pathway, weight in drug_weights.items():
                pval = float(pathway_scores.get(pathway, 0.0) or 0.0)
                if pval <= 0.0:
                    continue
                if pathway in BIOMARKER_MICRO_PATHWAYS and pval <= 0.005:
                    s_path_bio += pval * float(weight)
                elif not seq_scores and pval <= 0.015:
                    # Pure biomarker boost (e.g. HRD-only ddr=+0.01 when seq_scores is empty)
                    s_path_bio += min(0.005, pval) * float(weight)
                else:
                    s_path_var += pval * float(weight)
            var_scale = 0.50
            if ORTHOGONAL_DNA_REPAIR_AXES & set(drug_weights.keys()):
                # Soft saturation: avoid many ddr-class drugs clipping to path_pct=1.0
                var_part = 1.0 - math.exp(-3.5 * max(0.0, s_path_var) / var_scale)
            else:
                var_part = min(1.0, max(0.0, s_path_var / var_scale))
            bio_part = min(1.0, (s_path_bio / 0.005)) if s_path_bio > 0.0 else 0.0
            path_pct = min(1.0, max(0.0, 0.88 * var_part + 0.12 * bio_part))
        else:
            path_pct = 0.0
        # Apply Hard Molecular Gate G(i, d) to pathway alignment
        if g_val == 0.0:
            path_pct = 0.0
            s_path = 0.0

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
        matrix_evidence_applied = False
        if matrix_evidence_strength is not None:
            try:
                mes = float(matrix_evidence_strength)
                if mes > s_evd:
                    s_evd = mes
                    matrix_evidence_applied = True
            except Exception:
                pass
        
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
        if matrix_evidence_applied:
            badges.append("SL-MatrixEvidence")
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

        # MM-SPE-ML v2: "+0.01" string tie-breaker REMOVED.
        # Ranking and calibration are now governed by the 6-axis pathway vector,
        # structural kinase class (Class I vs Class III BRAF), and the Hard Molecular
        # Contraindication Gate G(i, d) in {0.0, 1.0}.

        # Check if this is a Multiple Myeloma panel evaluation -> invoke Calibrated MM-SPE-ML v2 Engine
        d_norm_str = str(disease or "").strip().lower().replace(" ", "_")
        is_mm_context = (not d_norm_str) or ("myeloma" in d_norm_str) or (d_norm_str in {"mm", "plasma_cell_myeloma"}) or (
            drug_name in {
                "MEK_Inhibitor", "BRAF_Monomer_Inhibitor", "BCL2_Inhibitor",
                "Proteasome_Inhibitor", "IMiD_CELMoD", "FGFR3_Inhibitor", "XPO1_Inhibitor", "FGFR3_And_XPO1_HighRisk"
            }
        )

        mm_ml_pred = None
        if is_mm_context:
            try:
                try:
                    from api.ml.mm_spe_ml_engine import (
                        get_mm_spe_ml_engine,
                        compute_mm_6axis_pathway_vector,
                    )
                except ImportError:
                    import sys
                    from pathlib import Path
                    repo_root = str(Path(__file__).resolve().parents[5])
                    if repo_root not in sys.path:
                        sys.path.insert(0, repo_root)
                    from src.mm_spe_ml_engine import (
                        get_mm_spe_ml_engine,
                        compute_mm_6axis_pathway_vector,
                    )

                req_ablation = (getattr(active_req, "ablation_mode", None) if active_req else None) or "SPE"
                use_s_in_ablation = "S" in req_ablation.upper()
                all_seq_for_p = full_seq_scores if full_seq_scores is not None else seq_scores
                seq_dicts_all = [self.seq_score_to_dict(s) for s in (all_seq_for_p or [])]
                seq_dicts_active = [self.seq_score_to_dict(s) for s in (seq_scores or [])]
                mm_p_vec = compute_mm_6axis_pathway_vector(
                    seq_dicts_all,
                    tumor_context=tumor_context,
                    use_sequence_magnitude=use_s_in_ablation,
                )
                # Merge any explicit pathway_scores passed into score_drug
                for k_p, v_p in (pathway_scores or {}).items():
                    if k_p not in mm_p_vec or float(v_p or 0.0) > mm_p_vec.get(k_p, 0.0):
                        mm_p_vec[k_p] = float(v_p or 0.0)

                mm_engine = get_mm_spe_ml_engine()
                mm_ml_pred = mm_engine.predict_drug_probability(
                    drug_class=drug_name,
                    mutations=variants_for_gate,
                    seq_scores_dicts=seq_dicts_active if seq_dicts_active else seq_dicts_all,
                    pathway_vec=mm_p_vec if pathway_scores else ({} if "P" not in req_ablation.upper() else mm_p_vec),
                    evidence_strength=s_evd,
                    clinvar_prior=clinvar_prior,
                    ablation_mode=req_ablation,
                    tumor_context=tumor_context,
                )
            except Exception as _mm_err:
                logger.warning(f"MM-SPE-ML v2 engine fallback: {_mm_err}")
                mm_ml_pred = None

        if mm_ml_pred is not None:
            g_val = float(mm_ml_pred.get("gate_value", g_val))
            is_contraindicated = bool(mm_ml_pred.get("contraindicated", is_contraindicated))
            if g_val == 0.0 and ("P" in str(mm_ml_pred.get("ablation_mode", "SPE")) or "E" in str(mm_ml_pred.get("ablation_mode", "SPE"))):
                lob = 0.0
                confidence = 0.0
                tier = "insufficient"
                if "Contraindicated" not in badges:
                    badges.append("Contraindicated")
            else:
                lob = float(mm_ml_pred["efficacy_score"])
                confidence = float(mm_ml_pred["probability"])
                if confidence >= 0.70:
                    tier = "supported"
                elif confidence >= 0.35:
                    tier = "consider"
                else:
                    tier = "insufficient"
        else:
            # Efficacy score (likelihood of benefit) gated by G(i, d)
            panel_evd = float(drug.get("evidence_weight", 0.0) or 0.0) if (not evidence_fallback and s_evd == 0.0 and g_val > 0.0) else s_evd
            effective_evd = max(s_evd, panel_evd * path_pct) if g_val > 0.0 else 0.0
            raw_lob = g_val * (0.30 * seq_pct + 0.45 * path_pct + 0.25 * effective_evd + clinvar_prior)
            if g_val == 0.0:
                lob = 0.0
                confidence = 0.0 if is_contraindicated else min(float(confidence), 0.12)
                tier = "insufficient"
                if is_contraindicated and "Contraindicated" not in badges:
                    badges.append("Contraindicated")
            elif tier != "insufficient":
                lob = min(1.0, raw_lob)
            else:
                if getattr(confidence_config, "allow_insufficient_efficacy", False) or path_pct >= 0.25:
                    lob = min(1.0, raw_lob if path_pct >= 0.25 else raw_lob * 0.5)
                    if path_pct >= 0.25:
                        confidence = max(float(confidence), 0.35 + 0.45 * path_pct + 0.15 * seq_pct)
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
        if g_val == 0.0:
            rationale.append({
                "type": "molecular_contraindication_gate",
                "gate": g_val,
                "contraindicated": is_contraindicated,
                "code": gate_eval.get("code"),
                "message": gate_eval.get("reason"),
            })
        else:
            rationale.append({
                "type": "molecular_contraindication_gate",
                "gate": g_val,
                "contraindicated": False,
                "code": gate_eval.get("code"),
                "message": gate_eval.get("reason"),
            })
        if sl_pathway_gate:
            try:
                rationale.append({
                    "type": "threshold",
                    "message": f"SL panel pathway gate: path_pct {path_pct:.3f} < {sl_min_path:.3f} (confidence capped at {sl_max_conf:.2f})",
                })
            except Exception:
                pass

        if matrix_evidence_applied and matrix_evidence_note:
            rationale.append({
                "type": "evidence_matrix",
                "component": "E (SL matrix)",
                "explanation": matrix_evidence_note,
                "strength": round(float(s_evd), 3),
            })
        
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
        v = score.variant or {}
        return {
            "sequence_disruption": score.sequence_disruption,
            "calibrated_seq_percentile": score.calibrated_seq_percentile,  # For hotspot lifts (e.g., TP53 R175H)
            "variant": v,  # include consequence/hgvs for pathway gating
            # Prefer gene->pathway weights for aggregation (passing hgvs_p so BRAF Class I vs Class III routes accurately)
            "pathway_weights": get_pathway_weights_for_gene(
                v.get("gene", ""),
                hgvs_p=v.get("hgvs_p") or v.get("protein_change") or "",
            ) or {},
        }
