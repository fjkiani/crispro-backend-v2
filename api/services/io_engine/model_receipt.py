"""
IO Engine Model Receipt v0.3.0
==============================
Computed from REAL data on disk. Every number is traceable.

Sources:
- Melanoma: scripts/data_acquisition/IO/gse91061_analysis_with_composites.csv (n=105)
- Ovarian:  Pooled GSE206422 + GSE227666 + GSE271757 (n=168 baseline)
- Ovarian Predictor: GSE227666 NACT+P arm (n=29 w/ complete biomarkers), crosswalk-matched (Spearman ρ=0.9997)
"""

MODEL_RECEIPT = {
    "version": "0.3.0",
    "last_updated": "2026-03-04",
    "computed_by": "Zo + Air Support — from real data, not hallucination",
    "domains": {
        "melanoma": {
            "source_dataset": "GSE91061",
            "source_file": "scripts/data_acquisition/IO/gse91061_analysis_with_composites.csv",
            "n_total": 105,
            "n_responders": 23,
            "n_non_responders": 82,
            "status": "DIRECTIONAL",
            "response_separation": {
                "TIL_INFILTRATION": {"r_mean": 3.816, "nr_mean": 2.870, "delta": 0.946, "p": 0.0109},
                "T_EFFECTOR":       {"r_mean": 5.291, "nr_mean": 4.726, "delta": 0.565, "p": 0.0997},
                "EXHAUSTION":       {"r_mean": 2.967, "nr_mean": 2.249, "delta": 0.718, "p": 0.0091},
            },
            "composite_lr": {
                "r_mean": 0.3560, "r_median": 0.3676,
                "nr_mean": 0.1807, "nr_median": 0.1440,
                "separation_p": 0.0000,
            },
            "bands": {
                "TIL_INFILTRATION": {
                    "mean": 3.0774, "median": 2.9976, "std": 1.4478,
                    "q10": 1.3236, "q25": 1.9116, "q75": 4.1207, "q90": 4.8895,
                },
                "T_EFFECTOR": {
                    "mean": 4.8501, "median": 4.8407, "std": 1.4221,
                    "q10": 3.0298, "q25": 3.7286, "q75": 5.9542, "q90": 6.5815,
                },
                "EXHAUSTION": {
                    "mean": 2.4060, "median": 2.3276, "std": 1.0944,
                    "q10": 1.0975, "q25": 1.6120, "q75": 3.0358, "q90": 3.8701,
                },
            },
        },
        "ovarian": {
            "source_dataset": "Pooled (GSE206422 n=73, GSE227666 n=53pre, GSE271757 n=42pre)",
            "n_baseline": 168,
            "status": "DIRECTIONAL",  # Internally evaluated on GSE227666; small-n; rule-out oriented; RUO
            "predictor": {
                # LOCKED MODEL: 3 deconvolution biomarkers, independently computed
                # See io_ovarian_model_card.py for full model card
                "model": "Paper 3 biomarkers (CD8B/FOXP3, Monocyte, Endothelial)",
                "features": ["CD8B_FOXP3_ratio", "Monocyte_score", "Endothelial_score"],
                "n_samples": 29,  # NACT+P pembro arm, complete biomarker data after merge
                "n_responders": 13,  # NPr (non-progressors at 24mo)
                "n_non_responders": 16,  # Pr (progressors at 24mo)
                # LOCKED METRICS (independently verified from source data Excel)
                "loo_cv_auc": 0.822,
                "bootstrap_95ci": [0.644, 0.960],
                "permutation_p": 0.003,  # ✅ REAL SIGNAL (n=1000 permutations)
                "epv": 4.3,  # 13 events / 3 features — under EPV≥10
                # RULE-OUT METRICS (primary clinical use case)
                "recommended_threshold": 0.25,
                "at_threshold_025": {
                    "n_ruled_out": 8,
                    "true_responders_denied": 1,
                    "fnr": 0.08,
                    "npv": 0.88,
                    "sensitivity": 0.92,
                },
                # METADATA
                "dataset": "GSE227666 (NeoPembrOV) NACT+P arm",
                "crosswalk_method": "CD8B/FOXP3 rank-order fingerprint (Spearman ρ=0.9997)",
                "paper_ref": "Le Saux et al., Nat Commun 2024, DOI:10.1038/s41467-024-47000-5",
                "model_card_ref": "io_ovarian_model_card.py v1.0.0",
                "risk_benefit_gate_ref": "io_risk_benefit_gate.py v1.0.0",
                "audit_date": "2026-03-04",
                "evaluation_statement": (
                    "Internally evaluated on GSE227666 NeoPembrOV NACT+P arm; "
                    "small-n (n=29); rule-out oriented. Not a validated clinical predictor. RUO."
                ),
                "remaining_caveats": [
                    "Small sample (n=29, 3 patients missing biomarker data in merge)",
                    "No external validation cohort yet (GSE206422 labels pending)",
                    "Crosswalk is rank-order based, not explicit mapping",
                    "No locked coefficient vector — engine treats as external probability input",
                    "Regimen-specific toxicity rates not yet source-locked",
                ],
            },
            "pharmacodynamic_signal": {
                "pathway": "EXHAUSTION",
                "dataset": "GSE227666 (NeoPembrOV)",
                "comparison": "Pembro arm Pre vs Post (32/32)",
                "delta": 0.6427,
                "p": 0.0344,
                "interpretation": "Pembro engages the TME (Exhaustion increases). Drug is active but insufficient for clinical response.",
            },
            "bands": {
                "TIL_INFILTRATION": {
                    "mean": 5.0767, "median": 5.1688, "std": 2.4040,
                    "q10": 1.6798, "q25": 3.0148, "q75": 7.0890, "q90": 8.1495,
                },
                "T_EFFECTOR": {
                    "mean": 7.2629, "median": 7.9394, "std": 2.6957,
                    "q10": 3.1067, "q25": 4.9694, "q75": 9.3155, "q90": 10.3722,
                },
                "EXHAUSTION": {
                    "mean": 5.2509, "median": 5.6506, "std": 2.4163,
                    "q10": 1.5657, "q25": 3.0309, "q75": 7.1422, "q90": 8.1485,
                },
            },
        },
    },
}
