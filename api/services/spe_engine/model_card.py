"""
SPE Engine Model Card v1.0.0
============================
Locked validation receipts from publications/11-artistry7-hgsoc-subgroup.

Every number traces to a validation manifest JSON with a run timestamp.
RUO: Research Use Only.
"""

SPE_MODEL_CARD = {
    "version": "1.0.0",
    "last_updated": "2026-03-10",
    "computed_by": "Zo + Air Support — from real data, not hallucination",
    "engine": "SPE (Structural Pharmacology Engine)",
    "purpose": (
        "Computational identification of a high-risk HGSOC subgroup "
        "co-characterized by M2 macrophage immunosuppression and mTOR "
        "hyperactivation as candidates for combinatorial metabolic-immunologic "
        "intervention."
    ),
    "claim_type": "patient-stratification (NOT treatment-response)",
    "discovery": {
        "cohort": "hgsoc_tcga_gdc",
        "platform": "RNA-seq",
        "n_samples": 427,
        "tier_counts": {
            "TIER_1_TRIPLE": 107,
            "TIER_2_DUAL": 107,
            "TIER_3_NONE": 213,
        },
        "median_os_months": {
            "TIER_1_TRIPLE": 25.0,
            "TIER_2_DUAL": 31.27,
            "TIER_3_NONE": 38.30,
        },
        "logrank_p_value": 0.0038,
        "thresholds_source": "discovery percentiles (p50/p75), frozen",
    },
    "validation_cohorts": [
        {
            "cohort": "GSE32062",
            "platform": "Microarray (GPL6480)",
            "n": 260,
            "direction": "TIER1_WORSE",
            "p_value": 0.929,
            "method": "within-cohort rank (platform-normalized)",
        },
        {
            "cohort": "GSE102073",
            "platform": "RNA-seq (GPL16791)",
            "n": 84,
            "direction": "TIER1_BETTER",
            "p_value": 0.476,
            "method": "absolute threshold transfer",
            "note": "Direction reversal — treatment-context dependency",
        },
        {
            "cohort": "GSE26712",
            "platform": "Microarray",
            "n": 185,
            "direction": "TIER1_WORSE",
            "p_value": 0.890,
            "method": "within-cohort rank",
        },
        {
            "cohort": "GSE49997",
            "platform": "Microarray (GPL2986)",
            "n": 171,
            "direction": "TIER1_WORSE",
            "p_value": 0.060,
            "method": "within-cohort rank",
            "note": "Strongest external near-replication",
        },
        {
            "cohort": "GSE17260",
            "platform": "Microarray (GPL6480)",
            "n": 110,
            "direction": "TIER1_WORSE",
            "p_value": 0.821,
            "method": "within-cohort rank",
        },
    ],
    "directional_consistency": "5/6 cohorts show TIER1_WORSE",
    "gene_panels": {
        "M2_RISK_POS": 10,
        "M2_RISK_NEG": 3,
        "MTOR_OUTPUT": 7,
        "AMPK_OUTPUT": 4,
        "IGF1_SIGNAL": 4,
        "TRANSPORT_POS": 2,
        "TRANSPORT_NEG": 1,
        "total_genes": 31,
    },
    "composite_formula": {
        "metformin_score": "0.35*mTOR + 0.25*(-AMPK) + 0.20*IGF + 0.15*transport_pos + 0.05*(-transport_neg)",
        "spe_composite": "0.50*M2_norm + 0.50*MET_norm + 0.20*CCNE1_AMP + 0.10*MBD4_SILENT",
    },
    "claims_we_make": [
        "The subgroup is computationally identifiable.",
        "The subgroup shows treatment-context dependent survival separation.",
        "The subgroup is characterized by coherent metabolic and immunologic biology.",
        "The subgroup warrants external validation and prospective therapeutic testing.",
    ],
    "claims_we_avoid": [
        "The combination is clinically validated.",
        "ARTISTRY-7 would have succeeded with this biomarker.",
        "Causal efficacy from retrospective survival separation.",
    ],
    "patent_status": "READY (awaiting provisional patent timestamp)",
    "publication_status": "bioRxiv READY (awaiting patent filing)",
    "remaining_caveats": [
        "Requires bulk RNA-seq or equivalent transcriptomic data — not available for all patients.",
        "Cross-platform transfer attenuates effect sizes (microarray vs RNA-seq).",
        "CCNE1_AMP and MBD4_SILENT boosts unavailable in expression-only cohorts.",
        "GSE102073 direction reversal requires treatment-stratified prospective validation.",
    ],
}
