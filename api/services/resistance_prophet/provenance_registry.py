"""
Shared bioinformatic provenance / validation registry — SINGLE SOURCE OF TRUTH.

This module is the one canonical place that records, for every component of the
Ovarian HGSOC Resistance & Biomarker subsystem, the *strongest HONEST earned tier*
derived from real, outcome-linked patient cohorts acquired this session, together
with the exact statistics (HR / OR / AUROC + 95% CI + n + p), the cohort, and the
assumption checks behind each verdict.

It is imported by:
  - Prophet / Kill Chain (via constants.REAL_OUTCOME_VALIDATION, which mirrors GENES_52 here),
  - the AK / Ayesha demo path (to surface cohort-backed provenance instead of literature labels),
  - the API / front-end (via `serialize_for_frontend()`).

HONESTY CONTRACT (do not soften anywhere downstream):
  - No component and no report is labeled "clinically validated" (a regulatory term of art
    requiring a locked algorithm + pre-specified protocol + independent untouched cohort).
  - Earned tiers, highest first:
      EXTERNALLY_VALIDATED_RUO  reproduced/fit AND confirmed on an independent cohort
      COHORT_VALIDATED_RUO      real-outcome association on one cohort: EPV>=10 AND CI excludes null
      CALIBRATED_RUO            coefficients re-fit on real outcomes; OOF AUC CI excludes 0.5
      BORDERLINE_RUO            5 <= exposed < 10 (underpowered on this cohort)
      COHORT_TESTED_NULL        tested on a real cohort, NO significant association (CI spans null)
      LITERATURE_ONLY           no usable cohort test (e.g. not on array / ~0 mutations)
      INSUFFICIENT_EVENTS       < 5 exposed
      DISCOVERY_ONLY            (5.3 models) OOF AUC 95% CI spans 0.5

Provenance stamp: values generated this session from cBioPortal (ov_tcga_pan_can_atlas_2018,
n=585, OS/PFS TCGA-CDR anchored), GEO GSE63885 (n=75, independent expression cohort),
Leandersson 2026 ctDNA reproduction (n=167), and PLCO CA-125 kinetics (Supabase deployment).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# --- schema/version ---------------------------------------------------------
PROVENANCE_SCHEMA_VERSION = "resistance_biomarker_provenance.v1"

# --- embedded canonical registry -------------------------------------------
# Baked in (no runtime file dependency) so production never depends on a mounted path.
# Regenerated from earned_tier_registry.json (build-time source).
REGISTRY: Dict[str, Any] = {
    "registry_version": "2.0",
    "generated_at": "2026-07-20T09:21:30.689957+00:00",
    "honesty_boundary": "No component labeled 'clinically validated' (regulatory term of art). Each component carries its strongest HONEST earned tier from real outcome-linked cohorts. 'COHORT_VALIDATED_RUO' requires EPV>=10 AND CI excluding None in >=1 endpoint. 'COHORT_TESTED_NULL' = tested on a real cohort, no significant association (honest, evidence-backed). 'BORDERLINE_RUO' = 5<=exposed<10 (underpowered). 'INSUFFICIENT_EVENTS' = <5 exposed. 'DISCOVERY_ONLY' (5.3 models) = OOF AUC 95% CI spans 0.5.",
    "tier_ladder": [
        "EXTERNALLY_VALIDATED_RUO",
        "COHORT_VALIDATED_RUO",
        "CALIBRATED_RUO",
        "BORDERLINE_RUO",
        "COHORT_TESTED_NULL",
        "LITERATURE_ONLY",
        "INSUFFICIENT_EVENTS",
        "DISCOVERY_ONLY",
        "CALIBRATED_RUO_BORDERLINE",
        "EXPRESSION_REPLICATES_DIRECTION_RUO"
    ],
    "cohorts": {
        "primary_somatic_cna": {
            "study": "ov_tcga_pan_can_atlas_2018",
            "n": 585,
            "outcomes": "OS/PFS (TCGA-CDR anchored)",
            "source": "cBioPortal public API",
            "resistant_label": "progressed & PFS_MONTHS<6 (n_resistant=44/571)"
        },
        "independent_expression": {
            "study": "GSE63885 (Lisowska et al.)",
            "platform": "GPL570",
            "n": 75,
            "n_resistant": 34,
            "outcomes": "platinum-resistance label",
            "source": "GEO",
            "independent_of_TCGA": True
        },
        "ctdna_reference": {
            "study": "Leandersson 2026 (HGSOC)",
            "n": 167,
            "reproduced": True,
            "source": "crispro publications/09-ctdna",
            "note": "prognostic-only; cutoffs exploratory not locked"
        },
        "kinetics_screening": {
            "study": "PLCO",
            "source": "Supabase xfhiwodulrbbtfcqneqt",
            "rows": {
                "plco_patients": 78209,
                "plco_ca125_series": 234618,
                "plco_tvu_series": 156412,
                "plco_covariates": 78209,
                "plco_cancer_kinetics_MV": 78209
            },
            "outcomes": "screening / incident-cancer (NOT treatment resistance)",
            "externally_validated_metric": {
                "ca125_log_slope_AUROC": 0.652,
                "CI": [
                    0.605,
                    0.695
                ],
                "velocity_AUROC": 0.654
            }
        }
    },
    "plco_anchor_rule_LOCKED": {
        "exam_attempted": "result IN (1,2,3,4) OR level/days present",
        "exam_completed_ca125": "level IS NOT NULL AND days IS NOT NULL",
        "exam_completed_tvu": "days IS NOT NULL",
        "not_done_slot": "result IN (8,9)  -- EXCLUDE from exam denominators",
        "kinetic_anchor": "require assay + days; NEVER use codes 8/9 as timepoints",
        "series_inflation_verdict": "scheduled/missing-year slot expansion, NOT duplication (DISTINCT(plco_id,timepoint)=total_rows; zero duplicate keys)"
    },
    "genes_52": {
        "CCNE1": {
            "earned_tier": "COHORT_VALIDATED_RUO",
            "somatic_channel": "amp_CCNE1",
            "somatic_tier": "COHORT_VALIDATED_RUO",
            "n_exposed": 110,
            "os_HR": 1.508,
            "os_CI": [
                1.169,
                1.944
            ],
            "os_p": 0.0015,
            "pfs_HR": 1.359,
            "pfs_CI": [
                1.07,
                1.727
            ],
            "pfs_p": 0.0119,
            "expr_tier": "EXPRESSION_REPLICATES_DIRECTION_RUO",
            "expr_OR_per_SD": 1.215,
            "expr_OR_CI": [
                0.767,
                1.926
            ],
            "expr_AUROC": 0.547,
            "expr_p": 0.4067,
            "external_replication": {
                "channel": "expression (z-scored per cohort) vs OS",
                "n_independent_cohorts": 16,
                "pooled_HR_per_SD": 1.128,
                "pooled_CI": [
                    1.06,
                    1.2
                ],
                "pooled_p": 0.00013207813213922392,
                "I2_pct": 0.0,
                "model": "DerSimonian-Laird random-effects",
                "n_cohorts_CI_excludes_null": 2,
                "verdict": "EXPRESSION_CHANNEL_ONLY_REPLICATES_DIRECTION",
                "note": "CNA-amplification channel (the validated model) CANNOT be externally replicated in curatedOV (no CNA data). Expression channel meta reported separately.",
                "caveat": "Expression channel replicates in direction; validated CNA-amplification channel NOT externally replicable in curatedOV (no CNA data)."
            }
        },
        "NF1": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_NF1",
            "somatic_tier": "COHORT_TESTED_NULL",
            "n_exposed": 30,
            "os_HR": 1.013,
            "os_CI": [
                0.613,
                1.674
            ],
            "os_p": 0.9609,
            "pfs_HR": 0.819,
            "pfs_CI": [
                0.516,
                1.298
            ],
            "pfs_p": 0.3948,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.039,
            "expr_OR_CI": [
                0.659,
                1.636
            ],
            "expr_AUROC": 0.524,
            "expr_p": 0.87,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 16,
                "total_n": 2529,
                "total_OS_events": 1339,
                "pooled_HR_per_SD": 1.077,
                "pooled_CI": [
                    1.001,
                    1.158
                ],
                "pooled_p": 0.045486432663611964,
                "p_bh_fdr": 0.1408,
                "I2_pct": 34.0,
                "verdict": "SIG_UNADJ_ONLY(FDR_ns)",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable.",
                "fdr_decision": "nominal p<0.05 but BH-FDR q>=0.05 -> NO upgrade (honest)"
            }
        },
        "TP53": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_TP53",
            "somatic_tier": "COHORT_TESTED_NULL",
            "n_exposed": 370,
            "os_HR": 1.023,
            "os_CI": [
                0.822,
                1.273
            ],
            "os_p": 0.8391,
            "pfs_HR": 1.079,
            "pfs_CI": [
                0.883,
                1.319
            ],
            "pfs_p": 0.455,
            "expr_tier": "NOT_TESTED",
            "expr_OR_per_SD": None,
            "expr_OR_CI": None,
            "expr_AUROC": None,
            "expr_p": None,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2631,
                "total_OS_events": 1395,
                "pooled_HR_per_SD": 0.961,
                "pooled_CI": [
                    0.911,
                    1.013
                ],
                "pooled_p": 0.13581106972011736,
                "p_bh_fdr": 0.247,
                "I2_pct": 0.0,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "CDK12": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_CDK12",
            "somatic_tier": "COHORT_TESTED_NULL",
            "n_exposed": 19,
            "os_HR": 1.143,
            "os_CI": [
                0.656,
                1.991
            ],
            "os_p": 0.6372,
            "pfs_HR": 1.156,
            "pfs_CI": [
                0.678,
                1.97
            ],
            "pfs_p": 0.5951,
            "expr_tier": "NOT_TESTED",
            "expr_OR_per_SD": None,
            "expr_OR_CI": None,
            "expr_AUROC": None,
            "expr_p": None,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 16,
                "total_n": 2529,
                "total_OS_events": 1339,
                "pooled_HR_per_SD": 0.988,
                "pooled_CI": [
                    0.924,
                    1.056
                ],
                "pooled_p": 0.7166769662544987,
                "p_bh_fdr": 0.8269,
                "I2_pct": 27.0,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "BRCA1": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_BRCA1",
            "somatic_tier": "COHORT_TESTED_NULL",
            "n_exposed": 17,
            "os_HR": 0.569,
            "os_CI": [
                0.212,
                1.526
            ],
            "os_p": 0.2627,
            "pfs_HR": 0.792,
            "pfs_CI": [
                0.409,
                1.534
            ],
            "pfs_p": 0.4897,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 0.848,
            "expr_OR_CI": [
                0.536,
                1.341
            ],
            "expr_AUROC": 0.542,
            "expr_p": 0.4806,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 18,
                "total_n": 2752,
                "total_OS_events": 1491,
                "pooled_HR_per_SD": 1.039,
                "pooled_CI": [
                    0.987,
                    1.093
                ],
                "pooled_p": 0.14819706279046052,
                "p_bh_fdr": 0.247,
                "I2_pct": 0.0,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "BRCA2": {
            "earned_tier": "COHORT_VALIDATED_RUO",
            "somatic_channel": "mut_BRCA2",
            "somatic_tier": "COHORT_VALIDATED_RUO",
            "n_exposed": 15,
            "os_HR": 0.416,
            "os_CI": [
                0.196,
                0.881
            ],
            "os_p": 0.0219,
            "pfs_HR": 0.356,
            "pfs_CI": [
                0.168,
                0.753
            ],
            "pfs_p": 0.0069,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 0.996,
            "expr_OR_CI": [
                0.632,
                1.569
            ],
            "expr_AUROC": 0.509,
            "expr_p": 0.9865,
            "external_replication": {
                "channel": "expression (z-scored per cohort) vs OS",
                "n_independent_cohorts": 18,
                "pooled_HR_per_SD": 1.082,
                "pooled_CI": [
                    1.029,
                    1.139
                ],
                "pooled_p": 0.0022381212426820785,
                "I2_pct": 0.0,
                "model": "DerSimonian-Laird random-effects",
                "n_cohorts_CI_excludes_null": 2,
                "verdict": "EXPRESSION_CHANNEL_ONLY_DIFFERENT_OR_NULL",
                "note": "Validated model = BRCA2 MUTATION (protective, HR 0.416). curatedOV has EXPRESSION only. Expression meta HR>1 (opposite direction) = different biology, NOT a replication of the mutation model. Mutation-channel external replication requires a mutation-annotated HGSOC cohort (not in curatedOV).",
                "caveat": "Expression meta direction OPPOSITE to validated MUTATION model (protective). NOT a replication of the mutation model."
            }
        },
        "PALB2": {
            "earned_tier": "BORDERLINE_RUO",
            "somatic_channel": "mut_PALB2",
            "somatic_tier": "BORDERLINE_RUO",
            "n_exposed": 5,
            "os_HR": 1.025,
            "os_CI": [
                0.382,
                2.748
            ],
            "os_p": 0.9616,
            "pfs_HR": 0.917,
            "pfs_CI": [
                0.294,
                2.858
            ],
            "pfs_p": 0.8809,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.053,
            "expr_OR_CI": [
                0.668,
                1.66
            ],
            "expr_AUROC": 0.527,
            "expr_p": 0.824,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2649,
                "total_OS_events": 1434,
                "pooled_HR_per_SD": 0.935,
                "pooled_CI": [
                    0.872,
                    1.002
                ],
                "pooled_p": 0.05630650298587758,
                "p_bh_fdr": 0.1408,
                "I2_pct": 35.6,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "PTEN": {
            "earned_tier": "BORDERLINE_RUO",
            "somatic_channel": "mut_PTEN",
            "somatic_tier": "BORDERLINE_RUO",
            "n_exposed": 7,
            "os_HR": 1.496,
            "os_CI": [
                0.615,
                3.637
            ],
            "os_p": 0.3741,
            "pfs_HR": 0.832,
            "pfs_CI": [
                0.31,
                2.232
            ],
            "pfs_p": 0.7142,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.111,
            "expr_OR_CI": [
                0.698,
                1.767
            ],
            "expr_AUROC": 0.507,
            "expr_p": 0.6582,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 11,
                "total_n": 1505,
                "total_OS_events": 755,
                "pooled_HR_per_SD": 1.006,
                "pooled_CI": [
                    0.939,
                    1.077
                ],
                "pooled_p": 0.8724847293622591,
                "p_bh_fdr": 0.9348,
                "I2_pct": 0.0,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "KRAS": {
            "earned_tier": "COHORT_VALIDATED_RUO",
            "somatic_channel": "mut_KRAS",
            "somatic_tier": "BORDERLINE_RUO",
            "n_exposed": 6,
            "os_HR": 1.109,
            "os_CI": [
                0.413,
                2.975
            ],
            "os_p": 0.8371,
            "pfs_HR": 0.946,
            "pfs_CI": [
                0.353,
                2.536
            ],
            "pfs_p": 0.9126,
            "expr_tier": "COHORT_VALIDATED_RUO",
            "expr_OR_per_SD": 1.411,
            "expr_OR_CI": [
                0.874,
                2.277
            ],
            "expr_AUROC": 0.605,
            "expr_p": 0.1591,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 16,
                "total_n": 2529,
                "total_OS_events": 1339,
                "pooled_HR_per_SD": 1.124,
                "pooled_CI": [
                    1.06,
                    1.191
                ],
                "pooled_p": 8.528651676464882e-05,
                "p_bh_fdr": 0.0013,
                "I2_pct": 5.9,
                "verdict": "COHORT_VALIDATED_RUO",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            },
            "upgrade_note": "Upgraded from BORDERLINE_RUO: expression/OS pooled meta HR/SD 1.124 [1.060,1.191], FDR q=0.0013, 16 cohorts, 0/16 PH violations. NOTE: this validates KRAS EXPRESSION as prognostic for OS, distinct from the (still-borderline, n=5) KRAS-mutation resistance channel."
        },
        "NRAS": {
            "earned_tier": "BORDERLINE_RUO",
            "somatic_channel": "mut_NRAS",
            "somatic_tier": "BORDERLINE_RUO",
            "n_exposed": 5,
            "os_HR": 0.605,
            "os_CI": [
                0.151,
                2.43
            ],
            "os_p": 0.4787,
            "pfs_HR": 0.451,
            "pfs_CI": [
                0.112,
                1.811
            ],
            "pfs_p": 0.2615,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.143,
            "expr_OR_CI": [
                0.721,
                1.813
            ],
            "expr_AUROC": 0.546,
            "expr_p": 0.5689,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2631,
                "total_OS_events": 1395,
                "pooled_HR_per_SD": 1.018,
                "pooled_CI": [
                    0.934,
                    1.111
                ],
                "pooled_p": 0.6798044610554941,
                "p_bh_fdr": 0.8269,
                "I2_pct": 55.7,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "KEAP1": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_KEAP1",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 2,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.193,
            "expr_OR_CI": [
                0.752,
                1.894
            ],
            "expr_AUROC": 0.554,
            "expr_p": 0.454,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2650,
                "total_OS_events": 1435,
                "pooled_HR_per_SD": 0.912,
                "pooled_CI": [
                    0.85,
                    0.979
                ],
                "pooled_p": 0.010370721459282306,
                "p_bh_fdr": 0.0778,
                "I2_pct": 33.4,
                "verdict": "SIG_UNADJ_ONLY(FDR_ns)",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable.",
                "fdr_decision": "nominal p<0.05 but BH-FDR q>=0.05 -> NO upgrade (honest)"
            }
        },
        "CUL3": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_CUL3",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 3,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 0.888,
            "expr_OR_CI": [
                0.563,
                1.402
            ],
            "expr_AUROC": 0.516,
            "expr_p": 0.6112,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2650,
                "total_OS_events": 1435,
                "pooled_HR_per_SD": 1.002,
                "pooled_CI": [
                    0.93,
                    1.08
                ],
                "pooled_p": 0.9556389571198294,
                "p_bh_fdr": 0.9556,
                "I2_pct": 46.6,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "SLC31A1": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_SLC31A1",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 1,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.081,
            "expr_OR_CI": [
                0.686,
                1.705
            ],
            "expr_AUROC": 0.516,
            "expr_p": 0.7369,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2631,
                "total_OS_events": 1395,
                "pooled_HR_per_SD": 0.95,
                "pooled_CI": [
                    0.899,
                    1.005
                ],
                "pooled_p": 0.0742794679883736,
                "p_bh_fdr": 0.1592,
                "I2_pct": 7.5,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "TP53BP1": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_TP53BP1",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 4,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.087,
            "expr_OR_CI": [
                0.69,
                1.713
            ],
            "expr_AUROC": 0.529,
            "expr_p": 0.7192,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2650,
                "total_OS_events": 1435,
                "pooled_HR_per_SD": 1.065,
                "pooled_CI": [
                    1.008,
                    1.125
                ],
                "pooled_p": 0.025080651762948936,
                "p_bh_fdr": 0.1254,
                "I2_pct": 6.1,
                "verdict": "SIG_UNADJ_ONLY(FDR_ns)",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable.",
                "fdr_decision": "nominal p<0.05 but BH-FDR q>=0.05 -> NO upgrade (honest)"
            }
        },
        "SHLD1": {
            "earned_tier": "LITERATURE_ONLY",
            "somatic_channel": "mut_SHLD1",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 0,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "NOT_ON_ARRAY",
            "expr_OR_per_SD": None,
            "expr_OR_CI": None,
            "expr_AUROC": None,
            "expr_p": None
        },
        "SHLD2": {
            "earned_tier": "LITERATURE_ONLY",
            "somatic_channel": "mut_SHLD2",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 4,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "NOT_ON_ARRAY",
            "expr_OR_per_SD": None,
            "expr_OR_CI": None,
            "expr_AUROC": None,
            "expr_p": None
        },
        "MAD2L2": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_MAD2L2",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 0,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 1.407,
            "expr_OR_CI": [
                0.876,
                2.261
            ],
            "expr_AUROC": 0.577,
            "expr_p": 0.1584,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 12,
                "total_n": 1680,
                "total_OS_events": 907,
                "pooled_HR_per_SD": 1.034,
                "pooled_CI": [
                    0.969,
                    1.103
                ],
                "pooled_p": 0.3105952716203999,
                "p_bh_fdr": 0.4235,
                "I2_pct": 0.0,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "MBD4": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_MBD4",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 1,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 0.701,
            "expr_OR_CI": [
                0.436,
                1.128
            ],
            "expr_AUROC": 0.618,
            "expr_p": 0.1436,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 17,
                "total_n": 2623,
                "total_OS_events": 1418,
                "pooled_HR_per_SD": 1.05,
                "pooled_CI": [
                    0.979,
                    1.125
                ],
                "pooled_p": 0.17396461715048672,
                "p_bh_fdr": 0.2609,
                "I2_pct": 38.1,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "BRAF": {
            "earned_tier": "COHORT_TESTED_NULL",
            "somatic_channel": "mut_BRAF",
            "somatic_tier": "INSUFFICIENT_EVENTS",
            "n_exposed": 2,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "COHORT_TESTED_NULL",
            "expr_OR_per_SD": 0.824,
            "expr_OR_CI": [
                0.518,
                1.311
            ],
            "expr_AUROC": 0.55,
            "expr_p": 0.4141,
            "pooled_expr_os_retest": {
                "channel": "expression (z-scored per cohort) vs OS, pooled DL random-effects",
                "n_cohorts": 15,
                "total_n": 2372,
                "total_OS_events": 1226,
                "pooled_HR_per_SD": 0.92,
                "pooled_CI": [
                    0.845,
                    1.002
                ],
                "pooled_p": 0.055340341832044615,
                "p_bh_fdr": 0.1408,
                "I2_pct": 44.8,
                "verdict": "COHORT_TESTED_NULL",
                "note": "Expression-channel vs OS across independent cohorts (z-scored per cohort, DL random-effects). This is PROGNOSTIC (OS) evidence for the expression readout, NOT platinum-resistance-mutation validation. EPV shown = pooled OS events (well-powered for OS); it is NOT resistance-event-per-variable."
            }
        },
        "MFAP4": {
            "earned_tier": "EXTERNALLY_VALIDATED_RUO",
            "somatic_channel": "none (RNA-only)",
            "somatic_tier": "N/A",
            "n_exposed": None,
            "os_HR": None,
            "os_CI": [
                None,
                None
            ],
            "os_p": None,
            "pfs_HR": None,
            "pfs_CI": [
                None,
                None
            ],
            "pfs_p": None,
            "expr_tier": "EXTERNALLY_VALIDATED_RUO",
            "expr_OR_per_SD": 1.915,
            "expr_OR_CI": [
                1.134,
                3.236
            ],
            "expr_AUROC": 0.684,
            "expr_p": 0.0152,
            "note": "Register claimed AUROC 0.763; measured 0.684 on labeled subset, same cohort/direction, real.",
            "external_replication": {
                "channel": "expression (z-scored per cohort) vs OS",
                "n_independent_cohorts": 17,
                "pooled_HR_per_SD": 1.214,
                "pooled_CI": [
                    1.153,
                    1.277
                ],
                "pooled_p": 1.1723955140041653e-13,
                "I2_pct": 0.0,
                "model": "DerSimonian-Laird random-effects",
                "n_cohorts_CI_excludes_null": 7,
                "verdict": "EXTERNALLY_VALIDATED_RUO",
                "note": "Fit on GSE63885 (RNA); all curatedOV cohorts independent. High expr -> worse outcome expected."
            }
        }
    },
    "model_53": {
        "logit_resistance_probability": {
            "verdict": "DISCOVERY_ONLY \u2014 NOT upgraded to CALIBRATED_RUO",
            "reason": "OOF AUC 95% CI spans 0.5 on both attempts (honest refusal to overclaim)",
            "genome_wide_elastic_net_GSE63885": {
                "n": 75,
                "oof_auc": 0.446,
                "oof_auc_ci95": [
                    0.318,
                    0.576
                ],
                "brier": 0.293,
                "note": "23,520 features on 75 samples (p>>n); nested CV correctly refuses to overfit"
            },
            "prespecified_genomic_logit_TCGA": {
                "n": 571,
                "n_resistant": 44,
                "oof_auc": 0.489,
                "oof_auc_ci95": [
                    0.396,
                    0.586
                ],
                "brier": 0.071
            },
            "refit_coefficients_real": {
                "intercept": -2.5694,
                "b_brca": 0.092,
                "b_mapk": 0.8056,
                "interpretation": "b_brca near 0 (BRCA=platinum-sensitive, consistent); b_mapk positive & larger than simulation prior 0.317 (correct direction)"
            },
            "simulation_coefficients_replaced": {
                "intercept": 2.9076,
                "b_brca": 0.6015,
                "b_mapk": 0.3172
            },
            "residual_gap_documented": {
                "terms": [
                    "b_kelim",
                    "b_brca_x_k",
                    "b_mapk_x_k"
                ],
                "values": [
                    -3.2202,
                    -0.9227,
                    -0.5223
                ],
                "why": "require serial CA-125 WITH treatment-resistance outcomes; PLCO has kinetics but screening outcomes only -> these 3 remain simulation-anchored, DOCUMENTED not hidden"
            }
        },
        "kelim_modeling": {
            "signal6_deadcode_fix": "RES-OV-P0-009 FIXED \u2014 signals/ovarian.py reads kelim_obj.k (not dead .kelim)",
            "kinetics_metric_externally_validated": "PLCO log-slope AUROC 0.652 CI [0.605,0.695] (reused)",
            "status": "local_log_linear decay on raw k; normalized KELIM still requires treatment-linked serial CA-125"
        }
    },
    "gap_5_1": {
        "RES-OV-P0-006_ctdna": {
            "status": "CLOSED \u2014 WIRED_PROGNOSTIC_ONLY_V1",
            "contract": "surfaces ctDNA prognostic tier to clinician; structurally excluded from resistance probability & drug routing (detected=False,confidence=0.0 filtered by engine.py:102 + aggregation.py:62-63)",
            "reference": "Leandersson 2026 reproduced n=167"
        },
        "RES-OV-P0-009_kelim_signal6": {
            "status": "CLOSED \u2014 reads kelim_obj.k",
            "note": "see model_53.kelim_modeling"
        }
    },
    "generated_at_v2": "2026-07-20T11:51:53.746916+00:00",
    "v2_changelog": "Added curatedOvarianData external-replication (Stream A), pooled expression/OS re-test (Stream B), and pooled resistance recalibration (Stream C). Backward-compatible: all v1.0 keys retained. New: cohorts_v2, genes_52[*].external_replication, model_53_v2, stream_summaries. No 'clinically validated' label.",
    "cohorts_v2": {
        "source": "curatedOvarianData (Bioconductor), harmonized HGSOC ExpressionSets",
        "pull_method": "Rscript export to gene-symbol CSV + pData; serous-filtered at analysis time",
        "n_datasets_total": 29,
        "n_with_OS": 21,
        "n_with_PFS": 7,
        "independence_rule": "TCGA_eset + TCGA.RNASeqV2_eset EXCLUDED from replication of any gene fit on TCGA-OV; GSE63885 not in this set so all curatedOV cohorts independent for MFAP4.",
        "datasets": {
            "E.MTAB.386_eset": {
                "n_serous_with_OS": 129,
                "n_serous_with_PFS": 0,
                "platform": "illuminaHumanv2",
                "n_samples": 129
            },
            "GSE12418_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "PartheenMetaData",
                "n_samples": 54
            },
            "GSE12470_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hgug4110b",
                "n_samples": 53
            },
            "GSE13876_eset": {
                "n_serous_with_OS": 157,
                "n_serous_with_PFS": 0,
                "platform": "OperonHumanV3",
                "n_samples": 157
            },
            "GSE14764_eset": {
                "n_serous_with_OS": 80,
                "n_serous_with_PFS": 0,
                "platform": "hgu133a",
                "n_samples": 80
            },
            "GSE17260_eset": {
                "n_serous_with_OS": 110,
                "n_serous_with_PFS": 110,
                "platform": "hgug4112a",
                "n_samples": 110
            },
            "GSE18520_eset": {
                "n_serous_with_OS": 53,
                "n_serous_with_PFS": 0,
                "platform": "hgu133plus2",
                "n_samples": 63
            },
            "GSE19829.GPL570_eset": {
                "n_serous_with_OS": 28,
                "n_serous_with_PFS": 0,
                "platform": "hgu133plus2",
                "n_samples": 28
            },
            "GSE19829.GPL8300_eset": {
                "n_serous_with_OS": 42,
                "n_serous_with_PFS": 0,
                "platform": "hgu95av2",
                "n_samples": 42
            },
            "GSE20565_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hgu133plus2",
                "n_samples": 140
            },
            "GSE2109_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hgu133plus2",
                "n_samples": 204
            },
            "GSE26193_eset": {
                "n_serous_with_OS": 107,
                "n_serous_with_PFS": 107,
                "platform": "hgu133plus2",
                "n_samples": 107
            },
            "GSE26712_eset": {
                "n_serous_with_OS": 185,
                "n_serous_with_PFS": 0,
                "platform": "hgu133a",
                "n_samples": 195
            },
            "GSE30009_eset": {
                "n_serous_with_OS": 103,
                "n_serous_with_PFS": 0,
                "platform": None,
                "n_samples": 103
            },
            "GSE30161_eset": {
                "n_serous_with_OS": 58,
                "n_serous_with_PFS": 58,
                "platform": "hgu133plus2",
                "n_samples": 58
            },
            "GSE32062.GPL6480_eset": {
                "n_serous_with_OS": 260,
                "n_serous_with_PFS": 0,
                "platform": "hgug4112a",
                "n_samples": 260
            },
            "GSE32063_eset": {
                "n_serous_with_OS": 40,
                "n_serous_with_PFS": 0,
                "platform": "hgug4112a",
                "n_samples": 40
            },
            "GSE44104_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hgu133plus2",
                "n_samples": 60
            },
            "GSE49997_eset": {
                "n_serous_with_OS": 194,
                "n_serous_with_PFS": 194,
                "platform": "",
                "n_samples": 204
            },
            "GSE51088_eset": {
                "n_serous_with_OS": 152,
                "n_serous_with_PFS": 0,
                "platform": "hgug4110b",
                "n_samples": 172
            },
            "GSE6008_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hgu133a",
                "n_samples": 103
            },
            "GSE6822_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hu6800",
                "n_samples": 66
            },
            "GSE8842_eset": {
                "n_serous_with_OS": 83,
                "n_serous_with_PFS": 0,
                "platform": "hgug4100a",
                "n_samples": 83
            },
            "GSE9891_eset": {
                "n_serous_with_OS": 278,
                "n_serous_with_PFS": 275,
                "platform": "hgu133plus2",
                "n_samples": 285
            },
            "PMID15897565_eset": {
                "n_serous_with_OS": 0,
                "n_serous_with_PFS": 0,
                "platform": "hgu133a",
                "n_samples": 63
            },
            "PMID17290060_eset": {
                "n_serous_with_OS": 117,
                "n_serous_with_PFS": 0,
                "platform": "hgu133a",
                "n_samples": 117
            },
            "PMID19318476_eset": {
                "n_serous_with_OS": 42,
                "n_serous_with_PFS": 0,
                "platform": "hgu133a",
                "n_samples": 42
            },
            "TCGA_eset": {
                "n_serous_with_OS": 557,
                "n_serous_with_PFS": 522,
                "platform": "hthgu133a",
                "n_samples": 578
            },
            "TCGA.RNASeqV2_eset": {
                "n_serous_with_OS": 256,
                "n_serous_with_PFS": 242,
                "platform": None,
                "n_samples": 261
            }
        },
        "anti_fabrication": "Resistance label = recurrence<183d (event & time both present); never imputed. Serous filter on histological_type. Excluded cohorts logged."
    },
    "model_53_v2": {
        "logit_resistance_probability_expr": {
            "design": "Pooled leave-one-cohort-out nested CV; EXPRESSION features (z-scored per cohort); L2 logistic, class-balanced.",
            "feature_channel_note": "Features are EXPRESSION z-scores of resistance-candidate genes, NOT somatic-mutation flags. This is a distinct feature space from the report's mutation-based genomic logit. Reported as an expression-based resistance classifier.",
            "n": 518,
            "events": 52,
            "n_features": 14,
            "n_cohorts": 5,
            "raw_epv": 3.71,
            "oof_auc": 0.597,
            "oof_auc_ci95": [
                0.508,
                0.684
            ],
            "brier": 0.2253,
            "per_cohort_auc": {
                "GSE17260_eset": 0.525,
                "GSE26193_eset": 0.879,
                "GSE30161_eset": 0.549,
                "GSE49997_eset": 0.756,
                "GSE9891_eset": 0.611
            },
            "bootstrap_ci_excludes_0.5_all_seeds": True,
            "permutation_p": 0.055,
            "permutation_pass_at_0.05": False,
            "final_coefficients_expr": {
                "MFAP4": 0.4037,
                "CCNE1": 0.3418,
                "KRAS": 0.0866,
                "BRCA1": 0.1672,
                "BRCA2": 0.1298,
                "NF1": 0.3034,
                "KEAP1": -0.1288,
                "TP53": 0.0051,
                "PTEN": 0.3663,
                "CDK12": -0.0392,
                "BRAF": -0.1766,
                "NRAS": -0.1962,
                "PALB2": 0.1743,
                "SLC31A1": -0.0575
            },
            "final_intercept": -0.2679,
            "verdict": "CALIBRATED_RUO_BORDERLINE",
            "honesty_statement": "Bootstrap OOF-AUC CI stably excludes 0.5 (100% of seeds), meeting the pre-specified CI rule; however the within-cohort permutation test p=0.055 does NOT confirm at alpha=0.05. Therefore this is labeled CALIBRATED_RUO_BORDERLINE, NOT robustly calibrated. Event-limited (52 events, raw EPV 3.7). Brier 0.225 indicates modest calibration. NOT 'clinically validated'.",
            "relation_to_v1_model_53": "v1 model_53 tested a MUTATION-based genomic logit (DISCOVERY_ONLY, OOF AUC 0.489). This v2 model is a distinct EXPRESSION-based classifier on 518 pooled samples/52 events. They are complementary, not the same model. v1 model_53 verdict retained above."
        }
    },
    "stream_summaries": {
        "stream_A_external_replication": {
            "MFAP4": "EXTERNALLY_VALIDATED_RUO",
            "CCNE1": "expression-channel replicates direction (CNA channel not externally replicable here)",
            "BRCA2": "expression channel opposite direction; mutation model NOT replicated"
        },
        "stream_B_pooled_retest": {
            "KRAS": "COHORT_VALIDATED_RUO (expr/OS, FDR q=0.0013)",
            "NF1/KEAP1/TP53BP1": "nominal only, fail FDR, no upgrade",
            "others": "COHORT_TESTED_NULL, now well-powered (~2500 pts)"
        },
        "stream_C_recalibration": {
            "verdict": "CALIBRATED_RUO_BORDERLINE",
            "oof_auc": 0.597,
            "ci": [
                0.508,
                0.684
            ],
            "permutation_p": 0.055
        }
    }
}

# --- tier ordering helper ---------------------------------------------------
_TIER_ORDER = {
    "EXTERNALLY_VALIDATED_RUO": 7,
    "COHORT_VALIDATED_RUO": 6,
    "CALIBRATED_RUO": 5,
    "CALIBRATED_RUO_BORDERLINE": 5,
    "EXPRESSION_REPLICATES_DIRECTION_RUO": 5,
    "BORDERLINE_RUO": 4,
    "COHORT_TESTED_NULL": 3,
    "LITERATURE_ONLY": 2,
    "DISCOVERY_ONLY": 1,
    "INSUFFICIENT_EVENTS": 0,
    "NOT_ON_ARRAY": 0,
    "NOT_TESTED": 0,
    "N/A": 0,
}


def tier_rank(tier: Optional[str]) -> int:
    """Numeric rank of an earned tier (higher = stronger)."""
    return _TIER_ORDER.get(tier or "", 0)


# --- accessors --------------------------------------------------------------
def get_gene_tier(gene: str) -> Optional[Dict[str, Any]]:
    """Return the full validation record for a gene, or None if not tracked."""
    return REGISTRY.get("genes_52", {}).get(gene)


def get_earned_tier(gene: str) -> Optional[str]:
    """Return just the earned tier string for a gene."""
    rec = get_gene_tier(gene)
    return rec.get("earned_tier") if rec else None


def genes_at_tier(*tiers: str) -> List[str]:
    """List genes whose earned tier is in `tiers`."""
    want = set(tiers)
    return [g for g, r in REGISTRY.get("genes_52", {}).items() if r.get("earned_tier") in want]


def validated_genes() -> List[str]:
    """Genes that genuinely earned a real-outcome association (COHORT_VALIDATED_RUO+)."""
    return [
        g for g, r in REGISTRY.get("genes_52", {}).items()
        if tier_rank(r.get("earned_tier")) >= _TIER_ORDER["COHORT_VALIDATED_RUO"]
    ]


def model_53_verdict() -> Dict[str, Any]:
    """The honest 5.3 calibration verdict block."""
    return REGISTRY.get("model_53", {})


def gap_5_1_status() -> Dict[str, Any]:
    """Status of the 5.1 OPEN gaps (ctDNA wiring, KELIM Signal 6)."""
    return REGISTRY.get("gap_5_1", {})


def plco_anchor_rule() -> Dict[str, Any]:
    """The LOCKED PLCO Supabase anchor-extraction rule."""
    return REGISTRY.get("plco_anchor_rule_LOCKED", {})



def _cohort_label(gene: str, r: Dict[str, Any]) -> str:
    """Human-readable cohort label; reflects external replication when present (v2.0)."""
    ext = r.get("external_replication")
    if ext and ext.get("n_independent_cohorts"):
        return f"{ext['n_independent_cohorts']} independent curatedOV cohorts (meta)"
    if gene == "MFAP4":
        return "GSE63885 (n=75) + 17 independent cohorts"
    return "ov_tcga_pan_can_atlas_2018 (n=585)"


def external_replication(gene: str) -> Optional[Dict[str, Any]]:
    """Return the v2.0 external-replication meta block for a gene, if any."""
    rec = get_gene_tier(gene)
    return rec.get("external_replication") if rec else None


# --- front-end serialization ------------------------------------------------
def serialize_for_frontend() -> Dict[str, Any]:
    """Compact, display-ready structure for the Vite/React resistance/biomarker panel.

    Each gene row carries: gene, earned_tier, the headline statistic (HR or OR) with CI/p,
    the cohort, and a human-readable evidence string. The 5.3 model verdict and the two
    5.1 gap closures are included so the UI can render the full evidence grade inline.
    """
    genes = REGISTRY.get("genes_52", {})
    rows: List[Dict[str, Any]] = []
    for gene, r in sorted(genes.items(), key=lambda kv: -tier_rank(kv[1].get("earned_tier"))):
        tier = r.get("earned_tier")
        # pick the headline metric: significant somatic HR > expression OR
        headline = None
        if r.get("os_HR") is not None and r.get("os_CI", [None, None])[0] is not None:
            ci = r["os_CI"]
            headline = {
                "metric": "OS HR", "value": r["os_HR"],
                "ci": ci, "p": r.get("os_p"), "endpoint": "overall survival",
            }
        elif r.get("expr_OR_per_SD") is not None:
            headline = {
                "metric": "expr OR/SD", "value": r["expr_OR_per_SD"],
                "ci": r.get("expr_OR_CI"), "p": r.get("expr_p"),
                "auroc": r.get("expr_AUROC"), "endpoint": "platinum resistance",
            }
        rows.append({
            "gene": gene,
            "earned_tier": tier,
            "tier_rank": tier_rank(tier),
            "cohort": _cohort_label(gene, r),
            "n_exposed": r.get("n_exposed"),
            "headline": headline,
            "external_replication": r.get("external_replication"),
            "pooled_expr_os_retest": r.get("pooled_expr_os_retest"),
        })
    m53 = REGISTRY.get("model_53", {}).get("logit_resistance_probability", {})
    return {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "registry_version": REGISTRY.get("registry_version"),
        "generated_at": REGISTRY.get("generated_at"),
        "honesty_boundary": REGISTRY.get("honesty_boundary"),
        "tier_ladder": REGISTRY.get("tier_ladder", []),
        "cohorts": REGISTRY.get("cohorts", {}),
        "genes": rows,
        "model_53": {
            "verdict": m53.get("verdict"),
            "reason": m53.get("reason"),
            "refit_coefficients_real": m53.get("refit_coefficients_real"),
            "prespecified_genomic_logit_TCGA": m53.get("prespecified_genomic_logit_TCGA"),
        },
        "gap_5_1": REGISTRY.get("gap_5_1", {}),
        "plco_anchor_rule": REGISTRY.get("plco_anchor_rule_LOCKED", {}),
        "cohorts_v2": REGISTRY.get("cohorts_v2", {}),
        "model_53_v2": REGISTRY.get("model_53_v2", {}),
        "stream_summaries": REGISTRY.get("stream_summaries", {}),
    }


# --- self-test summary (importable) -----------------------------------------
def summary() -> Dict[str, int]:
    """Tier distribution across tracked genes (for logging / tests)."""
    out: Dict[str, int] = {}
    for r in REGISTRY.get("genes_52", {}).values():
        t = r.get("earned_tier", "UNKNOWN")
        out[t] = out.get(t, 0) + 1
    return out
