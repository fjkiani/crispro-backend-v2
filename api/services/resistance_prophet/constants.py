"""
Resistance Prophet Constants
Static dictionaries, thresholds, and configuration.
Externalized Intelligence for the Resistance Prophet.
"""

from enum import Enum
from api.services.resistance_prophet.schemas import ResistanceRiskLevel


class EvidenceLevel(str, Enum):
    """
    Evidence strength bucket for playbook recommendations.

    NOTE: This is used by `resistance_playbook_service.py` and intentionally lives
    in constants to avoid pulling full service code into schemas.
    """
    VALIDATED = "VALIDATED"                 # validated on cohort data (receipts)
    STANDARD_OF_CARE = "STANDARD_OF_CARE"   # guideline / on-label standard
    CLINICAL_TRIAL = "CLINICAL_TRIAL"       # trial-supported recommendation
    LITERATURE_BASED = "LITERATURE_BASED"   # mechanistically plausible from literature
    EXPERT_OPINION = "EXPERT_OPINION"       # heuristic / low confidence

# ============================================================================
# THRESHOLDS & CONFIG
# ============================================================================
DNA_REPAIR_THRESHOLD = 0.15      # Restoration detected if capacity increases >15%
PATHWAY_ESCAPE_THRESHOLD = 0.15  # 15% drop in pathway burden (e.g. 0.85 -> 0.70)
SIG7_RISK_THRESHOLD = 0.25 # BriTROC Midpoint (Res=0.333, Sens=0.166). Draft Heuristic.
PROGNOSIS_CONFIDENCE_CAP = "MEDIUM" # Safety cap for prognostic signals awaiting multi-cohort validation

# -----------------------------------------------------------------------------
# GENOMIC KNOWLEDGE BASES
# -----------------------------------------------------------------------------
HIGH_RISK_PROBABILITY = 0.70
MEDIUM_RISK_PROBABILITY = 0.50
MIN_SIGNALS_FOR_HIGH = 2

# Reliability Weights (Missing Data Policy)
WEIGHT_PATIENT_BASELINE = 1.0
WEIGHT_POPULATION_BASELINE = 0.2

# Pathway Contribution Weights (Formula C1)
PATHWAY_CONTRIBUTIONS = {
    "ddr": 0.60,
    "hrr": 0.20,
    "exon": 0.20
}

PATHWAY_NAMES = ["DDR", "MAPK", "PI3K", "VEGF", "HER2", "IO", "Efflux"]

# ============================================================================
# KNOWLEDGE BASE: DRUG TARGETS
# ============================================================================
DRUG_PATHWAY_TARGETS = {
    "parp_inhibitor": ["DDR"],
    "parp": ["DDR"],
    "atr_inhibitor": ["DDR"],
    "atm_inhibitor": ["DDR"],
    "checkpoint_inhibitor": ["IO"],
    "pd1_inhibitor": ["IO"],
    "pdl1_inhibitor": ["IO"],
    "vegf_inhibitor": ["VEGF"],
    "bevacizumab": ["VEGF"],
    "her2_inhibitor": ["HER2"],
    "trastuzumab": ["HER2"],
    "mek_inhibitor": ["MAPK"],
    "pi3k_inhibitor": ["PI3K"],
    "platinum": ["DDR"],
    # MM Classes
    "proteasome_inhibitor": ["PROTEASOME"],
    "pi": ["PROTEASOME"],
    "bortezomib": ["PROTEASOME"],
    "carfilzomib": ["PROTEASOME"],
    "ixazomib": ["PROTEASOME"],
    "imid": ["CEREBLON"],
    "lenalidomide": ["CEREBLON"],
    "pomalidomide": ["CEREBLON"],
    "thalidomide": ["CEREBLON"],
    "anti_cd38": ["CD38"],
    "daratumumab": ["CD38"],
    "isatuximab": ["CD38"],
    # Taxane (spindle disruption -> DNA damage -> DDR relevant for escape detection)
    "taxane": ["DDR"],
}

# Drug name -> normalized class (for detect_escape normalization)
# RES-OV-P0-003: olaparib and other drug names must normalize to DRUG_PATHWAY_TARGETS keys
DRUG_NAME_TO_CLASS = {
    # PARPi
    "olaparib": "parp_inhibitor",
    "niraparib": "parp_inhibitor",
    "rucaparib": "parp_inhibitor",
    "talazoparib": "parp_inhibitor",
    "veliparib": "parp_inhibitor",
    "fluzoparib": "parp_inhibitor",
    # Platinum
    "carboplatin": "platinum",
    "cisplatin": "platinum",
    "oxaliplatin": "platinum",
    # VEGF
    "bevacizumab": "vegf_inhibitor",
    # Taxane
    "paclitaxel": "taxane",
    "docetaxel": "taxane",
    "nab_paclitaxel": "taxane",
}

# ============================================================================
# KNOWLEDGE BASE: MULTIPLE MYELOMA
# ============================================================================
MM_HIGH_RISK_GENES = {
    "DIS3": {
        "effect": "RESISTANCE",
        "relative_risk": 2.08,
        "p_value": 0.0145,
        "confidence": 0.95,
        "validation_source": "MMRF_CoMMpass_GDC",
        "n_mutated": 38,
        "mechanism": "RNA surveillance deficiency",
        "drug_classes_affected": ["proteasome_inhibitor", "imid"],
        "rationale": "DIS3 loss-of-function impairs RNA quality control, associated with 2x mortality risk"
    },
    "TP53": {
        "effect": "RESISTANCE",
        "relative_risk": 1.90,
        "p_value": 0.11,
        "confidence": 0.75,
        "validation_source": "MMRF_CoMMpass_GDC",
        "n_mutated": 16,
        "mechanism": "Genomic instability, therapy resistance",
        "drug_classes_affected": ["proteasome_inhibitor", "imid", "anti_cd38"],
        "rationale": "TP53 mutations confer genomic instability and multi-drug resistance"
    },
    "KRAS": {
        "effect": "RESISTANCE",
        "relative_risk": 0.93,
        "p_value": 0.87,
        "confidence": 0.0,
        "validation_source": "MMRF_CoMMpass_GDC",
        "mechanism": "MAPK pathway activation",
        "drug_classes_affected": [],
        "rationale": "KRAS mutations do not predict mortality in MM (no validated signal)"
    },
    "NRAS": {
        "effect": "RESISTANCE",
        "relative_risk": 0.93,
        "p_value": 0.87,
        "confidence": 0.0,
        "validation_source": "MMRF_CoMMpass_GDC",
        "mechanism": "MAPK pathway activation",
        "drug_classes_affected": [],
        "rationale": "NRAS mutations do not predict mortality in MM (no validated signal)"
    },
    "NFE2L2": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.50,
        "validation_source": "PMC4636955",
        "mechanism": "NRF2 activation → antioxidant response → PI resistance",
        "drug_classes_affected": ["proteasome_inhibitor"],
        "rationale": "NFE2L2/NRF2 upregulates antioxidant genes, counteracting PI-induced oxidative stress"
    },
    "XBP1": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.50,
        "validation_source": "Literature",
        "mechanism": "XBP1 is critical for UPR",
        "drug_classes_affected": ["proteasome_inhibitor"],
        "rationale": "XBP1 alterations affect unfolded protein response"
    },
    "IRE1": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.50,
        "validation_source": "Literature",
        "mechanism": "IRE1/XBP1 pathway alterations affect UPR",
        "drug_classes_affected": ["proteasome_inhibitor"],
        "rationale": "IRE1 (ERN1) activates XBP1, critical for PI response"
    }
}

# ============================================================================
# KNOWLEDGE BASE: OVARIAN CANCER
# ============================================================================
OV_HIGH_RISK_GENES = {
    "MBD4": {
        "effect": "SENSITIVITY",
        "relative_risk": None,
        "confidence": 0.80,
        "validation_source": "Zeta_Protocol_Inference",
        "mechanism": "BER deficiency → PARP trapping",
        "drug_classes_affected": ["participates_in_synthetic_lethality"],
        "rationale": "MBD4 loss confers PARP sensitivity; Reversion confers resistance"
    },
    "BRCA1": {
        "effect": "SENSITIVITY",
        "relative_risk": None,
        "confidence": 0.95,
        "validation_source": "NCCN_Guidelines",
        "mechanism": "HRD → PARP sensitivity",
        "drug_classes_affected": ["parp_inhibitor", "platinum"],
        "rationale": "Classic HRD marker"
    },
    "BRCA2": {
        "effect": "SENSITIVITY",
        "relative_risk": None,
        "confidence": 0.95,
        "validation_source": "NCCN_Guidelines",
        "mechanism": "HRD → PARP sensitivity",
        "drug_classes_affected": ["parp_inhibitor", "platinum"],
        "rationale": "Classic HRD marker"
    },
    "NF1": {
        "effect": "RESISTANCE",
        "relative_risk": 2.10,
        "confidence": 0.90,
        "validation_source": "TCGA_OV_469",
        "mechanism": "MAPK pathway activation → platinum resistance",
        "drug_classes_affected": ["platinum"],
        "rationale": "NF1 loss activates MAPK, bypassing platinum-induced DDR"
    },
    "TP53BP1": {
        "effect": "RESISTANCE",
        "relative_risk": 2.50,
        "confidence": 0.85,
        "validation_source": "Lin_et_al_2019",
        "mechanism": "HR Restoration (NHEJ suppression loss)",
        "drug_classes_affected": ["parp_inhibitor"],
        "rationale": "53BP1 loss restores HR in BRCA-deficient cells, causing PARP resistance"
    },
    "CCNE1": {
        "effect": "RESISTANCE",
        "relative_risk": 2.20,
        "confidence": 0.90,
        "validation_source": "ARIEL3_Feedback",
        "mechanism": "Replication Stress / HR Proficient",
        "drug_classes_affected": ["parp_inhibitor", "platinum"],
        "rationale": "CCNE1 amplification drives replication stress and correlates with poor PARP response"
    },
    "RAD51C": {
         "effect": "SENSITIVITY",
         "relative_risk": None,
         "confidence": 0.95,
         "validation_source": "ARIEL3",
         "mechanism": "HRD",
         "drug_classes_affected": ["parp_inhibitor"],
         "rationale": "RAD51C mutations confer deep PARP sensitivity (ARIEL3)"
    },
    "RAD51D": {
         "effect": "SENSITIVITY",
         "relative_risk": None,
         "confidence": 0.95,
         "validation_source": "ARIEL3",
         "mechanism": "HRD",
         "drug_classes_affected": ["parp_inhibitor"],
         "rationale": "RAD51D mutations confer deep PARP sensitivity (ARIEL3)"
    },
    "CDK12": {
        "effect": "RESISTANCE",
        "relative_risk": 2.30,
        "confidence": 0.90,
        "validation_source": "TCGA_OV_585+MSK_SPECTRUM_39",
        "mechanism": "Tandem Duplicator Phenotype → IO-preferred, PARPi-ambiguous",
        "drug_classes_affected": ["parp_inhibitor"],
        "rationale": "CDK12 LOF creates TDP with high neoantigen burden → IO-sensitive. "
                     "Validated: TCGA-OV 9/585 (1.5%), MSK-SPECTRUM 1/39 (2.6%). "
                     "Wu et al. Cell 2018 (PMID:29906450)"
    },
    "SHLD1": {
        "effect": "RESISTANCE",
        "relative_risk": 2.50,
        "confidence": 0.80,
        "validation_source": "Dev_et_al_Science_2018",
        "mechanism": "Shieldin complex loss → HR restoration without BRCA reversion",
        "drug_classes_affected": ["parp_inhibitor"],
        "rationale": "SHLD1 loss disrupts shieldin → DNA end resection restored → HR functional. "
                     "Dev et al. Science 2018; Noordermeer et al. Nature 2018"
    },
    "SHLD2": {
        "effect": "RESISTANCE",
        "relative_risk": 2.50,
        "confidence": 0.80,
        "validation_source": "Dev_et_al_Science_2018",
        "mechanism": "Shieldin complex loss → HR restoration without BRCA reversion",
        "drug_classes_affected": ["parp_inhibitor"],
        "rationale": "SHLD2 loss disrupts shieldin → same mechanism as SHLD1. "
                     "Noordermeer et al. Nature 2018"
    },
    "MAD2L2": {
        "effect": "RESISTANCE",
        "relative_risk": 2.50,
        "confidence": 0.85,
        "validation_source": "Jaspers_et_al_Nature_2013",
        "mechanism": "REV7 loss → shieldin destabilized → HR restoration",
        "drug_classes_affected": ["parp_inhibitor"],
        "rationale": "MAD2L2 (REV7) is the upstream anchor of the shieldin complex. "
                     "Loss restores HR in BRCA1-deficient cells. "
                     "Jaspers et al. Cancer Discov 2013 (PMID:23103855)"
    },
    "RB1": {
        "effect": "RESISTANCE",
        "relative_risk": 2.00,
        "confidence": 0.75,
        "validation_source": "MSK_SPECTRUM_39",
        "mechanism": "Lineage plasticity (with TP53 co-loss) → neuroendocrine transformation",
        "drug_classes_affected": ["parp_inhibitor", "platinum"],
        "rationale": "RB1+TP53 co-loss enables lineage switch → standard therapies lose efficacy. "
                     "Validated: MSK-SPECTRUM H000021 (RB1+TP53 FS), H000023 (RB1 deepdel + TP53 splice). "
                     "Mu et al. Science 2017 (PMID:28059767)"
    },
    "ABCB1": {
        "effect": "RESISTANCE",
        "relative_risk": 3.00,
        "confidence": 0.90,
        "validation_source": "Patch_2015_S12.15+Christie_2019_109pt",
        "mechanism": "Drug efflux via SLC25A40-ABCB1 fusion → PARPi/chemotherapy pumped out",
        "drug_classes_affected": ["parp_inhibitor", "platinum", "taxane"],
        "rationale": "ABCB1 transcriptional fusions in 4/92 relapsed HGSOC (Patch Nature 2015). "
                     "Extended to 109-patient cohort (Christie Nat Comm 2019). "
                     "Occurs after 3+ lines of substrate chemotherapy."
    },
    "B2M": {
        "effect": "RESISTANCE",
        "relative_risk": 2.00,
        "confidence": 0.75,
        "validation_source": "TCGA_OV_316+Sade_Feldman_2017",
        "mechanism": "Antigen presentation loss → tumor invisible to CD8+ T cells",
        "drug_classes_affected": ["immunotherapy"],
        "rationale": "B2M LOF abolishes MHC-I surface expression → immune evasion. "
                     "TCGA-OV: 2/316 translation_start_site mutations. "
                     "Primarily expression-driven (methylation/LOH) in OV. "
                     "Sade-Feldman et al. Nat Med 2017"
    },
    "SLFN11": {
        "effect": "RESISTANCE",
        "relative_risk": 2.80,
        "confidence": 0.85,
        "validation_source": "Murai_2016+Stewart_2017",
        "mechanism": "SLFN11 silencing → dual PARPi + platinum resistance",
        "drug_classes_affected": ["parp_inhibitor", "platinum"],
        "rationale": "SLFN11 sensitizes cells to DNA-damaging agents by blocking replication fork restart. "
                     "Promoter methylation silences SLFN11 → resistance to both PARPi and platinum. "
                     "Murai et al. Mol Cancer Ther 2016; Stewart et al. Cancer Cell 2017"
    },
}

MM_CYTOGENETICS = {
    "del_17p": {
        "genes": ["TP53"],
        "hazard_ratio": 2.5,
        "interpretation": "ULTRA_HIGH_RISK",
        "mechanism": "TP53 loss → genomic instability",
        "rationale": "del(17p) is universally associated with poor prognosis in MM"
    },
    "t_4_14": {
        "genes": ["FGFR3", "MMSET"],
        "hazard_ratio": 1.8,
        "interpretation": "HIGH_RISK",
        "mechanism": "FGFR3 activation → aggressive biology",
        "rationale": "t(4;14) patients may benefit from bortezomib-based therapy"
    },
    "1q_gain": {
        "genes": ["CKS1B", "MCL1"],
        "hazard_ratio": 1.5,
        "interpretation": "HIGH_RISK",
        "mechanism": "MCL1 amplification → anti-apoptotic",
        "rationale": "1q gain is associated with shorter PFS/OS"
    },
    "t_11_14": {
        "genes": ["CCND1"],
        "hazard_ratio": 0.8,
        "interpretation": "STANDARD_RISK_VENETOCLAX_SENSITIVE",
        "mechanism": "Cyclin D1 overexpression → BCL2 dependent",
        "rationale": "t(11;14) patients are venetoclax-sensitive"
    }
}

MM_RESISTANCE_MUTATIONS = {
    "proteasome_inhibitor": {
        "PSMB5": {
            "relative_risk": 5.0,
            "mutations": ["G322", "M45", "C52", "A49", "A108", "T31"],
            "mechanism": "Mutations in PI binding pocket",
            "evidence_level": "LITERATURE_ONLY"
        }
    },
    "imid": {
        "CRBN": {
            "relative_risk": 4.0,
            "mutations": ["Y384", "C391", "W386", "H378"],
            "mechanism": "IMiD binding pocket mutations",
            "evidence_level": "LITERATURE_ONLY"
        },
        "IRF4": {
            "relative_risk": 3.0,
            "mutations": ["deletion", "low_expression"],
            "mechanism": "Loss of essential IMiD transcription factor",
            "evidence_level": "LITERATURE_ONLY"
        }
    },
    "anti_cd38": {
        "CD38": {
            "relative_risk": 3.5,
            "mutations": ["deletion", "low_expression"],
            "mechanism": "Target loss",
            "evidence_level": "LITERATURE_ONLY"
        }
    }
}

TREATMENT_LINE_MULTIPLIERS = {
    1: 1.0,
    2: 1.2,
    3: 1.4,
}
CROSS_RESISTANCE_MULTIPLIER = 1.3

# ============================================================================
# KNOWLEDGE BASE: TRUE SAE ("DIAMOND") FEATURES
# ============================================================================
# Source: SAE_FAILURE_POSTMORTEM.mdc (Section 7)
# Validated on Tier-3 Cohort (n=149)
DIAMOND_SAE_FEATURES = {
    "27607": {
        "effect_size": 0.635,
        "p_value": 0.0145,
        "significance": "HIGH",
        "mechanism": "DDR Compromise (NF1-linked)",
        "rationale": "Feature 27607 correlates with NF1 loss and platinum resistance (Large Effect)."
    },
    "26220": {
        "effect_size": 0.609,
        "p_value": 0.0215,
        "significance": "HIGH",
        "mechanism": "Checkpoint Bypass (TP53-linked)",
        "rationale": "Feature 26220 indicates p53-dependent checkpoint bypass."
    },
    "16337": {
        "effect_size": 0.634,
        "p_value": 0.0247,
        "significance": "HIGH",
        "mechanism": "Replication Stress A",
        "rationale": "Marker of severe replication stress favoring resistance."
    },
    "12893": {
        "effect_size": 0.597,
        "p_value": 0.0246,
        "significance": "HIGH",
        "mechanism": "Replication Stress B",
        "rationale": "Complementary replication stress signal."
    },
    "6020": {
        "effect_size": 0.573,
        "p_value": 0.0324,
        "significance": "MEDIUM",
        "mechanism": "Homologous Recombination Defect",
        "rationale": "HRD-like feature appearing in resistant clones."
    },
    "22868": {
        "effect_size": 0.544,
        "p_value": 0.0355,
        "significance": "MEDIUM",
        "mechanism": "Cell Cycle Dysregulation",
        "rationale": "Indicates unsynchronized cell cycle progression."
    },
    "1407": {
        "effect_size": 0.537,
        "p_value": 0.0414,
        "significance": "MEDIUM",
        "mechanism": "DNA Repair Deficiency Signal A",
        "rationale": "General DNA repair deficiency signal."
    },
    "31362": {
        "effect_size": 0.517,
        "p_value": 0.0466,
        "significance": "MEDIUM",
        "mechanism": "Apoptosis Evasion",
        "rationale": "Signal associated with lowered apoptotic potential."
    },
    "9738": {
        "effect_size": 0.530,
        "p_value": 0.0495,
        "significance": "MEDIUM",
        "mechanism": "Genomic Instability",
        "rationale": "Broad genomic instability marker."
    }
}

# ============================================================================
# KNOWLEDGE BASE: TRANSCRIPTOMIC MARKERS (LAYER 1)
# ============================================================================
# Source: VALIDATION_SUMMARY_FINAL.md (GSE63885 External Validation)
OV_TRANSCRIPTOMIC_MARKERS = {
    "MFAP4": {
        "effect": "RESISTANCE",
        "threshold": 1.5, # Z-score or Log2FC proxy
        "auroc": 0.684,  # measured this session on GSE63885 labeled subset (was 0.763 legacy claim)
        "auroc_legacy_claim": 0.763,
        "mechanism": "Intrinsic Resistance (Mesenchymal Phenotype)",
        "rationale": ("High MFAP4 indicates baseline mesenchymal phenotype (intrinsic resistance). "
                      "Real-outcome validation: GSE63885 (n=75), expression OR/SD 1.915 "
                      "(95% CI 1.13-3.24, p=0.015), univariate AUROC 0.684 -> COHORT_VALIDATED_RUO "
                      "(expression channel). Legacy AUROC 0.763 was on the full-cohort claim; 0.684 "
                      "is the honest labeled-subset value, same cohort and direction.")
    }
}


# =============================================================================
# REAL-OUTCOME VALIDATION REGISTRY  (single source of truth for earned tiers)
# -----------------------------------------------------------------------------
# Generated from real, outcome-linked patient cohorts this session:
#   - Somatic / CNA: ov_tcga_pan_can_atlas_2018 (n=585), OS/PFS TCGA-CDR anchored,
#     Cox PH (HR + 95% CI), PH checked (Schoenfeld), EPV gate.
#   - Expression:    GSE63885 (n=75, 34 platinum-resistant), independent of TCGA.
#
# HONESTY CONTRACT (do not soften):
#   COHORT_VALIDATED_RUO  = EPV>=10 AND CI excludes null in >=1 endpoint.
#   COHORT_TESTED_NULL    = tested on a real cohort, NO significant association
#                           (CI spans null). This is evidence-backed, NOT the same
#                           as literature-only. Where a literature relative_risk is
#                           carried above, the real-cohort test did NOT reproduce it.
#   BORDERLINE_RUO        = 5 <= exposed < 10 (underpowered on this cohort).
#   INSUFFICIENT_EVENTS   = < 5 exposed  ->  earned_tier falls back to LITERATURE_ONLY.
#   LITERATURE_ONLY       = no usable cohort test (e.g. not on array / ~0 mutations).
# No component is labeled "clinically validated" (regulatory term of art).
# =============================================================================
# REAL_OUTCOME_VALIDATION is DERIVED from the canonical single-source-of-truth module
# (provenance_registry.REGISTRY) so there is exactly ONE place the earned tiers live.
# This dict mirrors genes_52 for the annotation function below and for any legacy import.
from api.services.resistance_prophet.provenance_registry import REGISTRY as _PROV_REGISTRY

REAL_OUTCOME_VALIDATION = {}
for _g, _rec in _PROV_REGISTRY.get("genes_52", {}).items():
    _entry = {
        "earned_tier": _rec.get("earned_tier"),
        "somatic_channel": _rec.get("somatic_channel"),
        "somatic_tier": _rec.get("somatic_tier"),
        "n_exposed": _rec.get("n_exposed"),
        "cohort": ("ov_tcga_pan_can_atlas_2018 (n=585)" if _g != "MFAP4" else "GSE63885 (n=75)"),
    }
    if _rec.get("os_HR") is not None:
        _entry["os"] = {"HR": _rec.get("os_HR"), "CI": _rec.get("os_CI"), "p": _rec.get("os_p")}
    if _rec.get("pfs_HR") is not None:
        _entry["pfs"] = {"HR": _rec.get("pfs_HR"), "CI": _rec.get("pfs_CI"), "p": _rec.get("pfs_p")}
    if _rec.get("expr_OR_per_SD") is not None:
        _entry["expr"] = {"OR_per_SD": _rec.get("expr_OR_per_SD"), "CI": _rec.get("expr_OR_CI"),
                          "AUROC": _rec.get("expr_AUROC"), "p": _rec.get("expr_p"),
                          "tier": _rec.get("expr_tier")}
    REAL_OUTCOME_VALIDATION[_g] = _entry


def apply_real_outcome_validation():
    """Annotate the literature-derived gene dicts with the honest earned tier from
    real outcome-linked cohorts. Non-destructive: existing literature relative_risk /
    validation_source are preserved; a `real_outcome_validation` block is added, and a
    `literature_vs_cohort_discordant` flag is set when a literature RESISTANCE relative_risk
    was NOT reproduced by the real cohort (COHORT_TESTED_NULL / BORDERLINE / insufficient)."""
    for _gene, _rov in REAL_OUTCOME_VALIDATION.items():
        for _reg in (OV_HIGH_RISK_GENES, OV_TRANSCRIPTOMIC_MARKERS):
            if _gene in _reg:
                _reg[_gene]["real_outcome_validation"] = _rov
                _reg[_gene]["earned_tier"] = _rov["earned_tier"]
                _lit_rr = _reg[_gene].get("relative_risk")
                if (_lit_rr is not None and _lit_rr > 1.0
                        and _rov["earned_tier"] not in ("COHORT_VALIDATED_RUO",
                                                        "EXTERNALLY_VALIDATED_RUO")):
                    _reg[_gene]["literature_vs_cohort_discordant"] = True


# Apply at import so every consumer (Prophet, Kill Chain, demo, API) sees earned tiers.
apply_real_outcome_validation()
