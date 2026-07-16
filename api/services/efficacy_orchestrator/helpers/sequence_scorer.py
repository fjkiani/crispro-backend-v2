"""
Sequence Scorer Helper
Extracts sequence scoring and pathway aggregation logic.
"""
from typing import Tuple, List, Dict
from ..models import EfficacyRequest
from ..sequence_processor import SequenceProcessor
from ..drug_scorer import DrugScorer
from ...pathway import aggregate_pathways

async def score_sequences_and_pathways(
    sequence_processor: SequenceProcessor,
    drug_scorer: DrugScorer,
    request: EfficacyRequest,
    feature_flags: Dict
) -> Tuple[List, Dict, Dict]:
    """
    Score sequences and aggregate pathways.
    
    Args:
        sequence_processor: Sequence processor instance
        drug_scorer: Drug scorer instance
        request: Efficacy request
        feature_flags: Feature flags dict
        
    Returns:
        Tuple of (seq_scores, pathway_scores, provenance)
    """
    # 1) Sequence scoring (+ engine receipts)
    seq_scores, receipts = await sequence_processor.score_sequences(request, feature_flags)
    provenance = {
        # Manager-required receipts for "did we invoke Evo2?" and "did we silently fallback?"
        "sequence_scoring": {
            **(receipts or {}),
            "mode": seq_scores[0].scoring_mode if seq_scores else "none",
            "count": len(seq_scores),
        }
    }
    
    
    # 2) Pathway aggregation
    # Even if seq_scores is empty, we must initialize pathway_scores for context boosts (HRD/TMB)
    pathway_scores = aggregate_pathways(
        [drug_scorer.seq_score_to_dict(score) for score in (seq_scores or [])]
    )

    # 3) Biomarker / Tumor Context Integration (Phase 0 Fix)
    # Ensure HRD/TMB/Expression context actually influences the pathway scores.
    # Without this, "DDR" score relies solely on mutations (e.g. TP53), ignoring HRD status.
    # NOTE: We allow this to run even if seq_scores is empty (e.g. broad biomarker driven)
    try:
        tc = request.tumor_context or {}
        
        # A. HRD Boost for DDR Pathway
        hrd_status = str(tc.get("hrd_status") or "").upper()
        hrd_score = tc.get("hrd_score")
        if hrd_status == "HIGH" or (isinstance(hrd_score, (int, float)) and hrd_score >= 42):
            # Boost DDR significant amount (base range is ~0.002, so +0.01 is strong)
            pathway_scores["ddr"] = pathway_scores.get("ddr", 0.0) + 0.01
            # HRD-HIGH specifically enables the PARP synthetic-lethal + platinum
            # sub-axes (homologous-recombination deficiency is the biomarker that
            # licenses PARP/platinum benefit). Route the biomarker boost onto the
            # MoA-aligned sub-pathways so PARP/platinum differentiate from ATR/WEE1.
            #
            # Boost magnitudes are deliberately kept in the ~0.001-0.003 band (NOT the
            # +0.01 used for the coarse `ddr` key). The drug-side `path_pct` clips at
            # s_path/0.005, so a large boost would saturate every DDR drug to
            # path_pct=1.0 and erase the mechanism ordering in the final score. Small,
            # graded boosts keep PARP > platinum > ATR distinguishable AFTER the clip.
            pathway_scores["parp_synthetic_lethality"] = pathway_scores.get("parp_synthetic_lethality", 0.0) + 0.0020
            pathway_scores["platinum_crosslink"] = pathway_scores.get("platinum_crosslink", 0.0) + 0.0012

        # A2. MSI-H / dMMR biomarker → replication-stress vulnerability, PARP-REFRACTORY.
        # MSI-high (or dMMR, or MBD4-driven hypermutation) shifts the exploitable DDR
        # axis toward ATR / WEE1 checkpoint abrogation and AWAY from PARP synthetic
        # lethality. Encode that "falsified-PARP" axis at the biomarker level: boost
        # ATR/WEE1 sub-pathways, and do NOT boost (leave weak) the PARP axis.
        # Same small-magnitude rationale as the HRD block above (keep below the clip).
        msi_status = str(tc.get("msi_status") or tc.get("mmr_status") or "").upper()
        is_msi_high = ("HIGH" in msi_status) or ("MSI-H" in msi_status) or ("DMMR" in msi_status) or ("DEFICIENT" in msi_status)
        if is_msi_high:
            pathway_scores["atr_replication_stress"] = pathway_scores.get("atr_replication_stress", 0.0) + 0.0020
            pathway_scores["wee1_g2m_checkpoint"] = pathway_scores.get("wee1_g2m_checkpoint", 0.0) + 0.0014

        # B. TMB Boost for Immuno Pathway
        tmb_status = str(tc.get("tmb_status") or "").upper()
        if tmb_status == "HIGH":
            pathway_scores["immune"] = pathway_scores.get("immune", 0.0) + 0.003

        # B2. PD-L1 → IO base pathway score, LINEAGE-GATED (canon fix, governance-approved
        # 2026-07; lineage-gating safety constraint added per manager directive).
        #
        # DEFECT THIS FIXES: `apply_io_boost` (io_pathway_gates.py) is a MULTIPLIER only
        # (returns io_boost >= 1.0). It never establishes a base `io` pathway score, so a
        # PD-L1-positive patient whose io base is 0.0 gets 1.0 * 0.0 = 0.0 for every IO
        # drug (pembrolizumab/nivolumab weight {io:0.8}) — the "IO black hole". TMB-high
        # was routed to `immune`, NOT `io`, and PD-L1 was consumed nowhere in scoring.
        #
        # SAFETY CONSTRAINT: PD-L1 CPS is NOT lineage-portable. A flat CPS -> io base
        # over-credits single-agent IO in tumors where it underperforms (e.g. ovarian:
        # KEYNOTE-100 ORR ~7-10%, 17-18% at CPS>=10 but median PFS ~2.1 mo). The io base
        # is therefore GATED by a lineage predictive-weight matrix, with an MSI-H/dMMR
        # tissue-agnostic rescue. See io_lineage_gate.compute_lineage_gated_io_base.
        #
        # This block runs BEFORE apply_io_boost's multiplier downstream, so IO drugs get a
        # lineage-appropriate base first; MSI/TMB/IO-card multipliers then compose ON TOP.
        # Scope: S.P.E pathway `io` score ONLY; independent of the validated IO efficacy
        # model card (GSE227666 LOO-CV AUC).
        try:
            from ..io_lineage_gate import compute_lineage_gated_io_base
            _io_delta, _io_rationale = compute_lineage_gated_io_base(
                tumor_context=tc, disease=getattr(request, "disease", None)
            )
            if _io_delta > 0.0:
                pathway_scores["io"] = pathway_scores.get("io", 0.0) + _io_delta
            # Surface the lineage-gate decision in provenance for auditability.
            provenance.setdefault("biomarker_gates", {})["pd_l1_io_lineage"] = _io_rationale
        except Exception:
            # Robust fallback: never let IO gating crash the scorer.
            pass

        # C. Expression Overrides
        # specific to L3 scenarios
        expr = tc.get("expression") or {}
        if expr:
            # If VEGF is expressed high, boost VEGF pathway
            vegfa = float(expr.get("VEGFA", 0.0))
            if vegfa > 9.0:
                 pathway_scores["vegf"] = pathway_scores.get("vegf", 0.0) + 0.003
                 
            # If CCNE1 is amplified (often in somatic mutations), it might be handled there.
            # But checking expression fallback:
            ccne1 = float(expr.get("CCNE1", 0.0))
            if ccne1 > 9.0:
                 pathway_scores["cell_cycle"] = pathway_scores.get("cell_cycle", 0.0) + 0.003

    except Exception:
        pass # robust fallback

    if not seq_scores:
        # If no sequences, we can't sort or highlight primary variants.
        # But we DO return the pathway scores we just calculated/boosted.
        return [], pathway_scores, provenance

    # IMPORTANT: Ordering of seq_scores matters.

    # - DrugScorer uses seq_scores[0] as the "primary" variant for Sequence (S) component
    # - Evidence + ClinVar are gathered ONLY for this primary variant
    #
    # If upstream provides mutations in arbitrary order (common in cohorts),
    # we can gather evidence for a passenger variant and artificially suppress
    # tier/confidence. Promote the most impactful variant to index 0.
    try:
        seq_scores = sorted(
            seq_scores,
            key=lambda s: (
                float(getattr(s, "calibrated_seq_percentile", 0.0) or 0.0),
                float(getattr(s, "sequence_disruption", 0.0) or 0.0),
            ),
            reverse=True,
        )
        provenance["primary_variant_selection"] = {
            "strategy": "max(calibrated_seq_percentile, sequence_disruption)",
            "primary_gene": (seq_scores[0].variant or {}).get("gene"),
            "primary_hgvs_p": (seq_scores[0].variant or {}).get("hgvs_p"),
        }
    except Exception:
        provenance["primary_variant_selection"] = {"strategy": "fallback_original_order"}
    

    
    return seq_scores, pathway_scores, provenance
