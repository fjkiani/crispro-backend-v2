"""
IO Ovarian Model Card — Locked v1.0
====================================
Internally evaluated on GSE227666 NeoPembrOV NACT+P arm; small-n; rule-out oriented; RUO.

Independently computed by Zo from source data (GSE227666_source_data.xlsx).
Per-patient probabilities saved in GSE227666_loo_cv_probabilities.csv.

Research Use Only — Not for Clinical Decision Making
"""

OVARIAN_MODEL_CARD = {
    "version": "1.0.0",
    "locked_date": "2026-03-04",
    "status": "INTERNALLY_EVALUATED",  # NOT "validated"
    "use_orientation": "RULE_OUT",  # Primary value is identifying non-responders

    # =========================================================================
    # COHORT DEFINITION
    # =========================================================================
    "cohort": {
        "dataset": "GSE227666",
        "trial": "NeoPembrOV (NCT03275506)",
        "arm": "NACT+P (Neoadjuvant Chemotherapy + Pembrolizumab)",
        "cancer_type": "HGSOC (High-Grade Serous Ovarian Carcinoma)",
        "treatment": "Neoadjuvant pembrolizumab + carboplatin",
        "n_total": 29,  # Complete 3-biomarker data after merge
        "n_responders": 13,  # NPr (non-progressors at 24 months)
        "n_non_responders": 16,  # Pr (progressors at 24 months)
        "endpoint": "Non-progression at 24 months (RECIST 1.1-based)",
        "inclusion_note": (
            "29 of 32 NACT+P patients with complete data across all 3 biomarker "
            "sheets (CD8B/FOXP3 from Supp Fig 5, Monocytes from Fig 4, "
            "Endothelial from Fig 6). 3 patients lacked at least one biomarker."
        ),
        "data_source": "GSE227666_source_data.xlsx (Le Saux et al., Nat Commun 2024)",
        "crosswalk": "CD8B/FOXP3 rank-order fingerprint (Spearman ρ=0.9997, p=1.83e-50)",
    },

    # =========================================================================
    # FEATURES
    # =========================================================================
    "features": [
        {
            "name": "CD8B/FOXP3",
            "source": "Supplementary Figures 5 a,c,d",
            "derivation": "Ratio of CD8B to FOXP3 deconvolution scores",
            "biology": "Killer T cells vs regulatory T cells. High = immune attack active.",
        },
        {
            "name": "quantiseq_Monocytes",
            "source": "Figures 4 a,b,c,d",
            "derivation": "quanTIseq cell-type deconvolution",
            "biology": "Monocyte infiltration. Low = less immune suppression.",
        },
        {
            "name": "MCP_Endothelial_cells",
            "source": "Figures 6 a,c,d",
            "derivation": "MCP-counter cell-type deconvolution",
            "biology": "Endothelial cells. High = vasculature present for immune access.",
        },
    ],

    # =========================================================================
    # AUDITED METRICS (independently computed, locked)
    # =========================================================================
    "metrics": {
        "loo_cv_auc": 0.822,
        "bootstrap_95ci": [0.644, 0.960],
        "bootstrap_mean_auc": 0.823,
        "permutation_p": 0.003,  # n=1000 permutations; REAL signal
        "permutation_mean_auc": 0.388,  # Random baseline
        "computation_source": "GSE227666_loo_cv_probabilities.csv",
        "computation_method": (
            "LOO-CV with StandardScaler + LogisticRegression (sklearn, max_iter=1000, "
            "solver=lbfgs). Each fold: scale on n-1, predict 1. Bootstrap: 2000 "
            "resamples of LOO predictions. Permutation: 1000 label shuffles × full LOO."
        ),
    },

    # =========================================================================
    # RULE-OUT DECISION TABLE
    # Computed from LOO-CV predicted probabilities
    # (file: GSE227666_loo_cv_probabilities.csv)
    # =========================================================================
    "rule_out_table": {
        "description": (
            "If model predicts p(NPr) < threshold, recommend against IO. "
            "FNR = fraction of true responders denied IO. "
            "NPV = among those ruled out, fraction correctly identified as non-responders."
        ),
        "thresholds": [
            {
                "threshold": 0.15,
                "n_ruled_out": 5,
                "true_responders_denied": 1,
                "fnr": 0.08,
                "npv": 0.80,
                "sensitivity": 0.92,
                "specificity": 0.25,
                "tradeoff": "Conservative: only 1 responder denied, 4 non-responders spared",
            },
            {
                "threshold": 0.25,
                "n_ruled_out": 8,
                "true_responders_denied": 1,
                "fnr": 0.08,
                "npv": 0.88,
                "sensitivity": 0.92,
                "specificity": 0.44,
                "tradeoff": "RECOMMENDED: Best NPV (0.88) while keeping FNR at 8%",
                "recommended": True,
            },
            {
                "threshold": 0.30,
                "n_ruled_out": 10,
                "true_responders_denied": 2,
                "fnr": 0.15,
                "npv": 0.80,
                "sensitivity": 0.85,
                "specificity": 0.50,
                "tradeoff": "Aggressive: spares 8 non-responders but denies 2 responders",
            },
        ],
    },

    # =========================================================================
    # EXTERNAL PLAUSIBILITY (NOT validation)
    # =========================================================================
    "external_plausibility": {
        "statement": (
            "External plausibility only; our locked numbers are internal to "
            "GSE227666 merged-complete cohort n=29."
        ),
        "source": "Le Saux et al., Nat Commun 2024, DOI:10.1038/s41467-024-47000-5",
        "anchor": (
            "The original NeoPembrOV immunomic profiling reports high AUC values "
            "for immune + myeloid + endothelial feature combinations. This supports "
            "the general signal direction but does not validate our specific AUC=0.822."
        ),
    },

    # =========================================================================
    # KNOWN GAPS (deferred)
    # =========================================================================
    "known_gaps": [
        {
            "gap": "No locked coefficient vector",
            "impact": "Engine treats NeoPembrOV predictor as external probability input "
                      "until coefficients/intercept/feature transforms are committed.",
        },
        {
            "gap": "No external validation cohort",
            "impact": "GSE206422 DCB/LCB labels still needed. Temporal split not possible "
                      "on single-arm n=29.",
        },
        {
            "gap": "Proliferation signal unconfirmed",
            "impact": "Nested CV selected Paper+Proliferation in 4/5 folds. "
                      "Needs n>100 to confirm. Not included in locked model.",
        },
        {
            "gap": "3 patients missing from merge",
            "impact": "29 of 32 NACT+P patients have complete data. Missing patients may "
                      "introduce selection bias.",
        },
        {
            "gap": "Regimen-specific toxicity rates not yet source-locked",
            "impact": "High grade ≥3 AE burden reported for chemo-IO regimens; "
                      "exact regimen toxicity parameter is versioned and must be sourced "
                      "from primary NeoPembrOV publication before hardcoding.",
        },
    ],
}
