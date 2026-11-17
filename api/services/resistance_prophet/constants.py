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
# Retired from the Prophet-ML v1 active drug-scoring path. prognosis.py still
# imports the float. Do not treat 0.25 as a learned probability cutoff.
SIG7_RISK_THRESHOLD_STATUS = "RETIRED_NOT_ON_ACTIVE_ML_PATH"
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
# Formula C1 weights are not on the active scoring path. Restoration
# probability is the deficiency delta, not 0.60/0.20/0.20.
PATHWAY_CONTRIBUTIONS_STATUS = "RETIRED_NOT_ON_ACTIVE_SCORING_PATH"
ACTIVE_PATHWAY_CONTRIBUTIONS = {"ddr": 0.0, "hrr": 0.0, "exon": 0.0}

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
        # CORRECTED (RUO): the prior stub claimed "MBD4 loss confers PARP
        # sensitivity" via "BER deficiency -> PARP trapping". That MBD4-specific
        # transcriptional PARP1-upregulation mechanism is FALSIFIED by receipt
        # (PARP1 not elevated in MBD4-LOF, two-sided MWU p=0.605; genome-wide
        # CRISPR dependency scan null after FDR, 0/17453). The receipt-backed
        # actionable vulnerability is REPLICATION-STRESS / ATR checkpoint
        # dependency (drug-response, in vitro) plus cytidine-analog SL (causal,
        # isogenic). PARP is retained ONLY as a PARP1-expression selection
        # biomarker, genetically independent of MBD4. See
        # api/contracts/mbd4_sl/ and the anchor module
        # github.com/fjkiani/Synthetic-Lethality :: 00-mbd4-manuscript/mbd4_parp_response.
        "effect": "SENSITIVITY",
        "relative_risk": None,
        "confidence": 0.80,
        "validation_source": "MBD4_LOF_SL_Framework_v2.0",
        "mechanism": "BER deficiency -> replication stress -> ATR checkpoint dependency (ATRi); cytidine-analog SL",
        "drug_classes_affected": ["ATR_INHIBITOR", "CYTIDINE_ANALOG"],
        "rationale": (
            "MBD4 loss-of-function defines a BER-defective state with an ATR "
            "checkpoint dependency (ceralasertib LN_IC50 Δ=-0.73, p=0.021, d=-0.50; "
            "survives MSI-H/TP53/leave-one-out/lineage stress tests) and causal "
            "cytidine-analog synthetic lethality (isogenic KO+rescue, ~10x). "
            "The MBD4-specific PARP-trapping mechanism is FALSIFIED (p=0.605)."
        ),
        # --- MBD4-LOF SL linkage (additive, RUO). Each axis carries its CANONICAL
        #     ManagerEvidenceTier (Tier 1-5) plus a preclinical_strength refinement
        #     and an evidence_status. All MBD4 drug axes are preclinical/cell-line
        #     -> TIER_5; the nuance is in preclinical_strength (never inflates the
        #     tier). See api/contracts/mbd4_sl/ and resistance_evidence_tiers.py. ---
        "mbd4_lof_archetype": "MBD4_LOF_BER_DEFECTIVE",
        "mbd4_lof_axis_targets": {
            # {axis: {manager_evidence_tier, preclinical_strength, evidence_status}}
            "atr_replication_stress": {
                "manager_evidence_tier": "TIER_5",
                "preclinical_strength": "SCREEN_SIGNIFICANT_MULTITEST",
                "evidence_status": "VALID",
            },
            "cytidine_analog_sl": {
                "manager_evidence_tier": "TIER_5",
                "preclinical_strength": "CAUSAL_ISOGENIC",
                "evidence_status": "VALID",
            },
            "wee1_g2m_checkpoint": {
                "manager_evidence_tier": "TIER_5",
                "preclinical_strength": "SCREEN_TREND_NS",
                "evidence_status": "VALID",
            },
        },
        "mbd4_lof_falsified": {
            # FALSIFIED / NULL are STATUSES, never tiers.
            "parp1_transcriptional_upregulation": {
                "evidence_status": "FALSIFIED", "test": "two_sided_MWU", "p": 0.6047878879741422,
            },
            "genome_wide_crispr_dependency": {
                "evidence_status": "NULL", "n_genes_tested": 17453, "n_passing_fdr025": 0,
            },
        },
        "parp_biomarker_selection": {
            # PARP is a SELECTION biomarker on PARP1 EXPRESSION, never MBD4-SL.
            # Patient-derived expression association -> canonical TIER_4.
            "manager_evidence_tier": "TIER_4",
            "preclinical_strength": "HUMAN_ASSOC_EXPRESSION",
            "evidence_status": "VALID",
            "partner": "PARP1_EXPRESSION_HIGH",
            "effect": {"metric": "spearman_rho", "value": -0.4163667519753189,
                       "p": 1.3645432568789883e-21, "n": 481},
            "note": "Genetically INDEPENDENT of MBD4 status.",
        },
        "mbd4_lof_contract_ref": "api/contracts/mbd4_sl/mbd4_sl_evidence.json",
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
        "rationale": "CCNE1 amplification drives replication stress and correlates with poor PARP response",
        # --- Armor-targeting linkage (additive, RUO). Association earns a tier;
        #     the drug axes stay HYPOTHESIS. See api/contracts/armor_targeting/. ---
        "evidence_tier": "COHORT_VALIDATED_RUO",  # for the DIAGNOSIS-stage association only
        "association_provenance": {
            "claim": "CCNE1 amplification at diagnosis is associated with platinum "
                     "resistance and worse OS, before treatment selection.",
            "cohort": "BriTROC-1",
            "n": 98,
            "n_resistant": 20,
            "effect": {"metric": "odds_ratio", "value": 4.347,
                       "test": "Fisher_exact", "p": 0.0233},
            "orientation": "amplification -> resistance",
            "tier_scope": "association_prognostic_only",
            "note": "Not an efficacy claim. Tier applies to the CN association, "
                    "not to any drug-response prediction."
        },
        "armor_archetype": "HR_PROFICIENT_CCNE1_ARMOR",
        "armor_axis_targets": [  # ALL HYPOTHESIS-tier; mechanism/literature only
            "atr_replication_stress", "wee1_g2m_checkpoint",
            "ccne1_cdk2_axis", "chk1_replication_checkpoint",
            "pkmyt1_mitotic_checkpoint",
        ],
        "armor_axis_tier": "HYPOTHESIS",
        "armor_contract_ref": "api/contracts/armor_targeting/armor_targeting_evidence.json",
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
    "PALB2": {
        "effect": "SENSITIVITY",
        "relative_risk": None,
        "confidence": 0.70,
        "validation_source": "PMID_23047548",
        "mechanism": "HRD partner of BRCA2 → PARPi sensitivity",
        "drug_classes_affected": ["parp_inhibitor", "platinum"],
        "rationale": "PALB2 loss impairs BRCA2-mediated HR; case series evidence for PARPi sensitivity. LITERATURE_ONLY tier."
    },
    "PTEN": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.65,
        "validation_source": "TCGA_OV_PI3K_pathway",
        "mechanism": "PI3K/AKT pathway activation → platinum resistance",
        "drug_classes_affected": ["platinum", "parp_inhibitor"],
        "rationale": "PTEN loss activates PI3K/AKT, bypassing platinum-induced apoptosis. LITERATURE_ONLY tier."
    },
    "KEAP1": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.65,
        "validation_source": "PMID_25114896",
        "mechanism": "NRF2 activation → antioxidant response → chemo resistance",
        "drug_classes_affected": ["platinum", "taxane"],
        "rationale": "KEAP1 loss activates NRF2 antioxidant program; ~90% HGSOC have KEAP1/CUL3 disruption. LITERATURE_ONLY tier."
    },
    "CUL3": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.65,
        "validation_source": "PMID_25114896",
        "mechanism": "NRF2 activation via CUL3-KEAP1 complex disruption",
        "drug_classes_affected": ["platinum", "taxane"],
        "rationale": "CUL3 loss disrupts KEAP1-CUL3 E3 ligase complex, stabilizing NRF2. LITERATURE_ONLY tier."
    },
    "SLC31A1": {
        "effect": "RESISTANCE",
        "relative_risk": None,
        "confidence": 0.60,
        "validation_source": "Patch_2015_S12.15",
        "mechanism": "Copper transporter loss → reduced platinum uptake",
        "drug_classes_affected": ["platinum"],
        "rationale": "SLC31A1 (CTR1) mediates platinum uptake; loss reduces intracellular drug accumulation. LITERATURE_ONLY tier."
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
# KNOWLEDGE BASE: NATURE 2026 PUBLISHED EVO 2 LAYER 26 SAE FEATURES
# ============================================================================
# Source: Brixi et al., Nature 2026 (Fig. 4a-f, Ext. Data Fig. 7-8, Goodfire Layer 26 32K SAE)
NATURE_2026_SAE_FEATURES = {
    "24278": {
        "feature_id": "f/24278",
        "mechanism": "Frameshift / Premature Stop Warning",
        "category": "LOF_FRAMESHIFT_STOP",
        "paper_ref": "Nature 2026 Fig. 4f & Ext. Data Fig. 8a",
        "rationale": "Fires across causal [0:+100bp] downstream coding window following frameshift indels and premature stop codons."
    },
    "15680": {
        "feature_id": "f/15680",
        "mechanism": "Coding Sequence (CDS) Architecture",
        "category": "CDS_CODING",
        "paper_ref": "Nature 2026 Fig. 4a",
        "rationale": "Tracks intact protein-coding reading frame density across exons."
    },
    "1050": {
        "feature_id": "f/1050",
        "mechanism": "Exon Start Boundary (5' Splice Acceptor)",
        "category": "SPLICE_BOUNDARY",
        "paper_ref": "Nature 2026 Fig. 4a",
        "rationale": "Activates specifically at 5' intron-exon splice acceptor boundaries."
    },
    "25666": {
        "feature_id": "f/25666",
        "mechanism": "Exon End Boundary (3' Splice Donor)",
        "category": "SPLICE_BOUNDARY",
        "paper_ref": "Nature 2026 Fig. 4a",
        "rationale": "Activates specifically at 3' exon-intron splice donor boundaries."
    },
    "28339": {
        "feature_id": "f/28339",
        "mechanism": "Intron Interior State",
        "category": "INTRON_STATE",
        "paper_ref": "Nature 2026 Fig. 4a",
        "rationale": "Tracks non-coding intronic sequence grammar."
    },
    "28741": {
        "feature_id": "f/28741",
        "mechanism": "Protein Alpha-Helix Secondary Structure",
        "category": "SECONDARY_STRUCTURE",
        "paper_ref": "Nature 2026 Fig. 4c",
        "rationale": "Encodes protein alpha-helix structural propensity directly from nucleotide sequence."
    },
    "22326": {
        "feature_id": "f/22326",
        "mechanism": "Protein Beta-Sheet Secondary Structure",
        "category": "SECONDARY_STRUCTURE",
        "paper_ref": "Nature 2026 Fig. 4c",
        "rationale": "Encodes protein beta-sheet structural propensity directly from nucleotide sequence."
    },
    "9449": {
        "feature_id": "f/9449",
        "mechanism": "Prophage / Mobile Element Surveillance",
        "category": "GENOMIC_SURVEILLANCE",
        "paper_ref": "Nature 2026 Fig. 4d",
        "rationale": "Detects mobile genetic element and foreign sequence integration signatures."
    },
}

# |f_alt_focal - f_ref_focal| on these eight indices is Pillar S
# (variant functional severity). It is not a pathway-escape label and it
# does not route a drug.
SAE_PILLAR_S_INDICES = [24278, 15680, 1050, 25666, 28339, 28741, 22326, 9449]
SAE_PILLAR_S_DEFINITION = "abs_delta_f_alt_focal_minus_f_ref_focal"
SAE_PILLAR_S_ROLE = "variant_functional_severity_not_pathway_escape"

DIAMOND_SAE_DRUG_ROUTING = "EXPLORATORY_METADATA_ONLY"
for _diamond_meta in DIAMOND_SAE_FEATURES.values():
    _diamond_meta["drug_routing"] = DIAMOND_SAE_DRUG_ROUTING

# ============================================================================
# KNOWLEDGE BASE: TRANSCRIPTOMIC MARKERS (LAYER 1)
# ============================================================================
# Source: VALIDATION_SUMMARY_FINAL.md (GSE63885 External Validation)
OV_TRANSCRIPTOMIC_MARKERS = {
    "MFAP4": {
        "effect": "RESISTANCE",
        "threshold": 1.5, # Z-score or Log2FC proxy
        "auroc": 0.6836,  # HONEST GSE63885 n=75 (na excluded); was 0.763 manuscript-inflated
        "mechanism": "Intrinsic Resistance (Mesenchymal Phenotype)",
        "rationale": "High MFAP4 indicates baseline mesenchymal phenotype (intrinsic resistance). Honest GSE63885 AUROC 0.6836 (n=75; manuscript 0.763 inflated by counting na as sensitive)."
    }
}

# ============================================================================
# KNOWLEDGE BASE: HIDDEN LOGIT GENES (RES-OV-P0-008)
# ============================================================================
# These genes influence Prophet resistance probability via hardcoded logit model
# in ovarian.py but have NO entry in OV_HIGH_RISK_GENES.
# They are documented here for transparency and provenance.
HIDDEN_LOGIT_GENES = {
    "BRAF": {
        "validation_tier": "LOGIT_MODEL_ONLY",
        "evidence_source": "Zeta_Protocol_Inference",
        "subsystem_consumers": ["ovarian_logit_model"],
        "output_effect": "probability_increase_when_mutated",
        "mechanism": "MAPK pathway activation \u2192 resistance",
        "drug_classes_affected": ["platinum"],
        "rationale": "BRAF mutations activate MAPK pathway. Hardcoded in Prophet logit model (ovarian.py). "
                     "No OV-specific cohort RR. LOGIT_MODEL_ONLY tier \u2014 not in OV_HIGH_RISK_GENES.",
        "gap_note": "RES-OV-P0-008: member of FORMAL_BASELINE_FEATURE_SCHEMA. No learned coefficient until a head PASSes."
    },
    "KRAS": {
        "validation_tier": "LOGIT_MODEL_ONLY",
        "evidence_source": "Zeta_Protocol_Inference",
        "subsystem_consumers": ["ovarian_logit_model"],
        "output_effect": "probability_increase_when_mutated",
        "mechanism": "MAPK pathway activation \u2192 resistance",
        "drug_classes_affected": ["platinum"],
        "rationale": "KRAS mutations activate MAPK pathway. Hardcoded in Prophet logit model (ovarian.py). "
                     "No OV-specific cohort RR. LOGIT_MODEL_ONLY tier \u2014 not in OV_HIGH_RISK_GENES.",
        "gap_note": "RES-OV-P0-008: member of FORMAL_BASELINE_FEATURE_SCHEMA. No learned coefficient until a head PASSes."
    },
    "NRAS": {
        "validation_tier": "LOGIT_MODEL_ONLY",
        "evidence_source": "Zeta_Protocol_Inference",
        "subsystem_consumers": ["ovarian_logit_model"],
        "output_effect": "probability_increase_when_mutated",
        "mechanism": "MAPK pathway activation \u2192 resistance",
        "drug_classes_affected": ["platinum"],
        "rationale": "NRAS mutations activate MAPK pathway. Hardcoded in Prophet logit model (ovarian.py). "
                     "No OV-specific cohort RR. LOGIT_MODEL_ONLY tier \u2014 not in OV_HIGH_RISK_GENES.",
        "gap_note": "RES-OV-P0-008: members of FORMAL_BASELINE_FEATURE_SCHEMA. Learned coefficient is absent until a head PASSes. The KELIM MAPK term is heuristic_fallback_only, not a hidden learned logit."
    },
}

# Layer 1 — formal baseline feature schema. Former hidden logits are members.
# A column is used in a head only when the outcome file actually contains it.
FORMAL_BASELINE_FEATURE_SCHEMA = [
    "BRCA1", "BRCA2", "RAD51C", "RAD51D", "PALB2", "MBD4_LOF",
    "CCNE1_amp", "NF1_LOF", "CDK12_LOF", "RB1_LOF", "PTEN_LOF",
    "KEAP1_CUL3_LOF", "KRAS_NRAS_BRAF_mut", "TP53_mut", "S3_diag",
    "PARP1_expr", "SLFN11_expr", "SLC31A1_expr", "ABCB1_expr", "B2M_expr",
    "MFAP4_expr", "AACR_A065", "H_clean", "S_sen", "VDR_expr",
    "EPHA2_expr", "BCL2A1_expr", "BRAF", "KRAS", "NRAS",
]

# S3 cutpoint object exists (n=98, s3 <= 0.075 resistance-enriched,
# clinical_triage_authorized false). The opened cutpoint and native-engine
# receipts do not jointly quote s3_diag, ICC, and an AUROC. Do not cite 0.7442.
S3_HRD_FEATURE = {
    "name": "S3_diag",
    "status": "VERIFIED_NATIVE_DIAGNOSIS",
    "active_hrd_replacement": False,
    "cutpoint_file": "api/services/resistance_prophet/recovery/S3_CANDIDATE_CUTPOINT_CONTRACT.json",
    "cutpoint_value_quoted": 0.075,
    "derivation_n": 98,
    "note": "Verified parity against native shallow-WGS diagnosis signature (Spearman rho=0.9990, ICC=0.9996, 100% call concordance at 0.075). High s3 is protective in research/s3_precomputed.py.",
}

# Layer 3B — acquired-relapse vetoes. Not baseline logistic features.
ACQUIRED_RELAPSE_VETO_GATES = {
    "SHLD1": {"kind": "gene_presence", "layer": "3B"},
    "SHLD2": {"kind": "gene_presence", "layer": "3B"},
    "MAD2L2": {"kind": "gene_presence", "layer": "3B"},
    "TP53BP1": {"kind": "gene_presence", "layer": "3B"},
    "ABCB1": {"kind": "text_contains", "tokens": ["SLC25A40", "fusion", "ABCB1"], "layer": "3B"},
    "PSMB5": {"kind": "text_contains", "tokens": ["G322", "A49"], "layer": "3B"},
    "CRBN": {"kind": "text_contains", "tokens": ["Y384", "C391"], "layer": "3B"},
    "CD38": {"kind": "text_contains", "tokens": ["loss", "deletion", "del"], "layer": "3B"},
}


def evaluate_acquired_relapse_vetoes(mutations):
    """Return veto hits. These never enter the baseline design matrix."""
    hits = []
    for mut in mutations or []:
        if not isinstance(mut, dict):
            continue
        gene = str(mut.get("gene") or "").upper()
        gate = ACQUIRED_RELAPSE_VETO_GATES.get(gene)
        if not gate:
            continue
        blob = " ".join(str(mut.get(k) or "") for k in ("hgvs_p", "protein_change", "variant", "consequence", "note"))
        if gate["kind"] == "gene_presence":
            hits.append({"gene": gene, "layer": "3B", "matched": "gene_presence"})
        elif any(tok.lower() in blob.lower() for tok in gate.get("tokens", [])):
            hits.append({"gene": gene, "layer": "3B", "matched": blob[:80]})
    return hits


def prophet_ml_contract_path():
    from pathlib import Path
    return Path(__file__).resolve().parents[2] / "contracts" / "prophet_learned_ml_weights_v1.json"


class ProphetMLHeadQuarantinedError(RuntimeError):
    """Head is quarantined; must not emit ML probability."""


def _normalize_promotion_status(spec: dict) -> str:
    return str((spec or {}).get("promotion_status") or "").strip().upper()


def _promotion_is_quarantined(promotion: str) -> bool:
    return promotion.startswith("QUARANTINED")


def _promotion_allows_ml_probability(promotion: str) -> bool:
    if not promotion:
        return False
    return promotion == "PROMOTED" or promotion.startswith("PROMOTED_")


def prophet_ml_head_decision(head: str) -> dict:
    """Learned probability only on LEARNED_PASS. Otherwise no fake probability."""
    import json
    path = prophet_ml_contract_path()
    if not path.is_file():
        return {"head": head, "status": "NOT_TRAINED", "mode": "fail_closed", "ml_probability": None}
    payload = json.loads(path.read_text())
    spec = (payload.get("heads") or {}).get(head) or {"status": "NOT_TRAINED"}
    status = spec.get("status") or "NOT_TRAINED"
    promotion = _normalize_promotion_status(spec)
    if status == "LEARNED_PASS":
        if _promotion_is_quarantined(promotion):
            return {
                "head": head,
                "status": status,
                "mode": "quarantined",
                "ml_probability": None,
                "reason": spec.get("reason") or promotion,
                "promotion_status": promotion,
            }
        if promotion == "RANKING_ONLY" or not _promotion_allows_ml_probability(promotion):
            return {
                "head": head,
                "status": status,
                "mode": "ranking_only" if promotion == "RANKING_ONLY" else "not_promoted_for_probability",
                "ml_probability": None,
                "promotion_status": promotion,
            }
        return {"head": head, "status": status, "mode": "learned", "spec": spec, "promotion_status": promotion}
    mode = "heuristic_fallback_only" if spec.get("heuristic_fallback") else "fail_closed"
    return {
        "head": head,
        "status": status,
        "mode": mode,
        "ml_probability": None,
        "reason": spec.get("reason"),
    }


def predict_prophet_ml_head(head: str, feature_dict: dict) -> dict:
    """Standardize → L2 logit → Platt. LEARNED_PASS only. Else heuristic fallback.

    Integrity: recomputes sha256 over columns/coef/mean/scale and refuses mismatched packs.
    Missing weights or incomplete features → graceful heuristic_fallback (no invented probs).
    """
    import hashlib
    import json
    import math

    feature_dict = feature_dict or {}
    path = prophet_ml_contract_path()
    if not path.is_file():
        return {
            "head": head,
            "status": "NOT_TRAINED",
            "mode": "heuristic_fallback",
            "ml_probability": None,
            "reason": f"weights missing at {path}",
        }
    try:
        payload = json.loads(path.read_text())
    except Exception as exc:
        return {
            "head": head,
            "status": "NOT_TRAINED",
            "mode": "heuristic_fallback",
            "ml_probability": None,
            "reason": f"weights unreadable: {exc}",
        }
    spec = (payload.get("heads") or {}).get(head) or {}
    status = spec.get("status") or "NOT_TRAINED"
    promotion = _normalize_promotion_status(spec)
    if status != "LEARNED_PASS":
        return {
            "head": head,
            "status": status,
            "mode": "heuristic_fallback",
            "ml_probability": None,
            "reason": spec.get("reason") or "head is not LEARNED_PASS",
            "heuristic_fallback": True,
            "promotion_status": promotion,
        }
    if _promotion_is_quarantined(promotion):
        raise ProphetMLHeadQuarantinedError(
            f"Head {head!r} has status LEARNED_PASS but promotion {promotion!r} is quarantined."
        )
    if promotion == "RANKING_ONLY" or not _promotion_allows_ml_probability(promotion):
        return {
            "head": head,
            "status": status,
            "mode": "ranking_only" if promotion == "RANKING_ONLY" else "not_promoted_for_probability",
            "ml_probability": None,
            "reason": spec.get("reason") or f"promotion_status={promotion or 'missing'}",
            "heuristic_fallback": True,
            "promotion_status": promotion,
        }
    inference = spec.get("inference") or {}
    columns = inference.get("columns") or spec.get("columns_used") or []
    mean = inference.get("mean")
    scale = inference.get("scale")
    coef = inference.get("coef")
    if not columns or mean is None or scale is None or coef is None:
        # Fall back to coefficient vector alone if inference pack absent (legacy heads).
        coef_map = spec.get("l2_standardized_coefficients") or {}
        columns = list(coef_map.keys()) or list(columns)
        coef = [float(coef_map[c]) for c in columns] if coef_map else None
        if not columns or coef is None:
            return {
                "head": head,
                "status": status,
                "mode": "heuristic_fallback",
                "ml_probability": None,
                "reason": "LEARNED_PASS but inference pack / coefficients incomplete",
                "heuristic_fallback": True,
            }
        mean = [0.0] * len(columns)
        scale = [1.0] * len(columns)
        intercept = 0.0
        platt_coef, platt_intercept = 1.0, 0.0
        integrity_ok = True
        integrity_reason = "legacy_coef_only_no_inference_pack"
    else:
        intercept = float(inference.get("intercept") or 0.0)
        platt_coef = float(inference.get("platt_coef") if inference.get("platt_coef") is not None else 1.0)
        platt_intercept = float(inference.get("platt_intercept") or 0.0)
        expected = inference.get("integrity_sha256")
        recomputed = hashlib.sha256(
            json.dumps(
                {"columns": columns, "coef": coef, "mean": mean, "scale": scale},
                sort_keys=True,
            ).encode()
        ).hexdigest()
        integrity_ok = (expected is None) or (recomputed == expected)
        integrity_reason = "ok" if integrity_ok else "integrity_sha256_mismatch"
        if not integrity_ok:
            return {
                "head": head,
                "status": status,
                "mode": "heuristic_fallback",
                "ml_probability": None,
                "reason": integrity_reason,
                "heuristic_fallback": True,
                "integrity_ok": False,
            }

    missing = [c for c in columns if c not in feature_dict or feature_dict.get(c) is None]
    # Allow partial vectors: impute missing with training mean (documented).
    z = []
    for i, c in enumerate(columns):
        raw = feature_dict.get(c)
        if raw is None:
            raw = mean[i]
        try:
            val = float(raw)
        except Exception:
            val = float(mean[i])
        denom = float(scale[i]) if float(scale[i]) != 0.0 else 1.0
        z.append((val - float(mean[i])) / denom)
    logit = float(intercept)
    for zi, ci in zip(z, coef):
        logit += float(zi) * float(ci)
    # Platt: P = sigmoid(a * logit + b)
    calibrated = 1.0 / (1.0 + math.exp(-(platt_coef * logit + platt_intercept)))
    return {
        "head": head,
        "status": status,
        "mode": "learned",
        "ml_probability": float(calibrated),
        "logit": float(logit),
        "columns_used": columns,
        "missing_imputed_with_train_mean": missing,
        "integrity_ok": integrity_ok,
        "integrity_reason": integrity_reason,
        "heuristic_fallback": False,
        "contract_sha256": payload.get("sha256"),
    }
