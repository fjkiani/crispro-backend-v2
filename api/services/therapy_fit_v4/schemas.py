"""Unified 3-Tier Input & Output Contracts for Therapy Fit v4."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator


class PGxProfile(BaseModel):
    dpyd: Optional[str] = Field(default=None, description="DPYD genotype/phenotype (e.g. WT, *2A, PM)")
    ugt1a1: Optional[str] = Field(default=None, description="UGT1A1 genotype/phenotype (e.g. *1/*1, *28/*28)")
    cyp2d6: Optional[str] = Field(default=None, description="CYP2D6 phenotype")
    tpmt: Optional[str] = Field(default=None, description="TPMT phenotype")
    nudt15: Optional[str] = Field(default=None, description="NUDT15 phenotype")
    alerts: List[str] = Field(default_factory=list)


class Tier1GenomicInput(BaseModel):
    """Tier 1: DNA Mutations / CNA / S3 signature + PGx + Live Evo2/SAE Sequence Disruption."""
    mutations: List[Dict[str, Any]] = Field(default_factory=list, description="Somatic/germline mutations")
    seq_scores: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Live Evo2/Layer-26 SAE per-variant sequence disruption telemetry forwarded from efficacy orchestrator",
    )
    cna: Dict[str, Any] = Field(default_factory=dict, description="Copy number alterations")
    mbd4_lof: bool = False
    mbd4_hgvs_c: Optional[str] = None
    mbd4_hgvs_p: Optional[str] = None
    mbd4_peak_sae: Optional[float] = Field(
        default=None,
        description=(
            "H100 peak |ΔSAE| (composite_peak_delta_sum). "
            "Door1 BER missense requires catalytic glycosylase aa425–580 + peak>=1.20 + nature>=1.40; "
            "peak<0.50 = BENIGN_PASSENGER (never domain-overridden)."
        ),
    )
    mbd4_nature_sae_sum: Optional[float] = Field(
        default=None,
        description="Nature-2026 peak |ΔSAE| sum (4 neurons); catalytic Door1 gate uses >=1.40",
    )
    mbd4_aa_pos: Optional[int] = Field(
        default=None,
        description="MBD4 amino-acid position for domain gate (MBD 82–147 / linker 148–424 / glycosylase 425–580)",
    )
    upstream_ber_glycosylase_lof: bool = Field(
        default=False,
        description="True if MUTYH/TDG/UNG (or other upstream glycosylase) LOF present",
    )
    b2m_mut: bool = Field(default=False, description="B2M co-mutation (immunoediting escape; DepMap p=0.0039)")
    cgas_mut: bool = Field(default=False, description="CGAS co-mutation (immunoediting escape; DepMap p=0.0029)")
    jak1_mut: bool = False
    jak2_mut: bool = False
    tp53_mut: bool = False
    tp53_variant: Optional[str] = None
    brca_wt: bool = True
    brca1_mut: bool = False
    brca2_mut: bool = False
    hrd_score: Optional[float] = None
    s3_score: Optional[float] = Field(default=None, description="SBS3/S3 homologous recombination signature (>0.075 threshold)")
    ccne1_amp: bool = False
    ccne1_cn: Optional[float] = Field(default=None, description="Continuous CCNE1 copy number (e.g. CN=8)")
    myc_amp: bool = False
    kras_mut: bool = False
    kras_variant: Optional[str] = None
    nras_mut: bool = False
    braf_mut: bool = False
    braf_variant: Optional[str] = None
    egfr_activating_mut: bool = False
    egfr_variant: Optional[str] = None
    alk_fusion: bool = False
    ros1_fusion: bool = False
    met_amp_or_ex14: bool = False
    erbb2_amp_or_mut: bool = False
    pik3ca_mut: bool = False
    pten_loss: bool = False
    nf1_loss: bool = False
    arid1a_lof: bool = False
    smarca4_lof: bool = False
    smad4_lof: bool = False
    crebbp_lof: bool = Field(
        default=False,
        description="CREBBP loss-of-function (chromatin acetyltransferase; AACR six-cross EP300 SL)",
    )
    mtap_9p21_codel: bool = Field(
        default=False,
        description="9p21 co-deletion MTAP+CDKN2A+CAAP1 (PRMT5/MAT2A synthetic lethality)",
    )
    msi_status: Literal["MSS", "MSI-H", "MSI-L", "Unknown"] = "MSS"
    tmb_score: Optional[float] = None
    pgx: PGxProfile = Field(default_factory=PGxProfile)
    folr1_ihc_status: Optional[str] = None
    folr1_ihc_pct: Optional[float] = None
    bevacizumab_contraindicated_reason: Optional[str] = None
    germline_homozygous_mans: bool = False
    pdl1_status: Optional[str] = None
    pdl1_cps: Optional[float] = None


class Tier2TranscriptomicInput(BaseModel):
    """Tier 2: Tumor RNA Two-Door & Pan-Cancer Expression Signatures."""
    timepoint: Literal["pre_treatment", "post_nact", "surgical_ascites", "relapse"] = "pre_treatment"
    post_H_clean: Optional[float] = Field(default=None, description="Hibernation/Dormancy score H_clean (>1.01654 = Door 2)")
    post_S_sen: Optional[float] = Field(default=None, description="Senolytic sensitivity index S_sen")
    post_DDR: Optional[float] = Field(
        default=None,
        description=(
            "Full 10-gene post-NACT DDR proliferation score (GSE165897 policy). "
            "When set, takes precedence over post_DDR_proxy_4 for Door 0/1 routing; "
            "receipt cutpoint FULL_POST_DDR_CUT (0.22866), not proxy DDR_CUT."
        ),
    )
    post_DDR_proxy_4: Optional[float] = Field(
        default=None,
        description=(
            "Optional calibrated 4-probe DDR proxy; used only when post_DDR is missing "
            "(engine coalescence at runtime, not schema default)."
        ),
    )
    post_BCL2A1_z: Optional[float] = None
    delta_MCL1_z: Optional[float] = None
    post_EMT_z: Optional[float] = None
    z_stress_34_clean: Optional[float] = None
    z_proliferation_106: Optional[float] = None
    buffer: Optional[float] = Field(default=None, description="Explicit v14 buffer B = S_sen - H_clean (or BCL2L1+NOXA-MCL1)")
    z_BCL2L1: Optional[float] = None
    z_PMAIP1: Optional[float] = None
    z_MCL1: Optional[float] = None
    z_SRC: Optional[float] = Field(default=None, description="SRC expression/dependency z for Dasatinib Door 2 ranking")
    z_YES1: Optional[float] = Field(default=None, description="YES1 expression/dependency z for Dasatinib Door 2 ranking")
    z_VDR: Optional[float] = Field(default=None, description="VDR expression z for Doxercalciferol/Paricalcitol Door 2 ranking")
    z_RXRA: Optional[float] = None
    z_EPHA2: Optional[float] = None
    z_FERMT2: Optional[float] = None
    z_PTK2: Optional[float] = None
    z_WWTR1: Optional[float] = None
    z_YAP1: Optional[float] = None
    z_RICTOR: Optional[float] = None
    z_SLFN11: Optional[float] = None
    z_TOP1: Optional[float] = None
    z_ABCB1: Optional[float] = None
    z_TUBB3: Optional[float] = None
    z_CCNE1: Optional[float] = None
    z_MYC: Optional[float] = None
    z_FOXM1: Optional[float] = None
    z_KIF18A: Optional[float] = None
    z_CHEK1: Optional[float] = None
    z_RAD51C: Optional[float] = None
    z_RAD51: Optional[float] = None
    z_FANCI: Optional[float] = None
    z_PCNA: Optional[float] = None
    z_SLC31A1: Optional[float] = None
    z_FOLR1: Optional[float] = None
    z_CDH6: Optional[float] = None
    z_TACSTD2: Optional[float] = None
    z_CEACAM5: Optional[float] = None
    z_ERBB2: Optional[float] = None
    z_MUC16: Optional[float] = None
    z_VTCN1: Optional[float] = None
    z_FAP: Optional[float] = None
    z_TGFB1: Optional[float] = None
    z_CXCL10: Optional[float] = None
    z_VEGFA: Optional[float] = None
    z_KDR: Optional[float] = None
    z_FLT1: Optional[float] = None
    z_ANGPT2: Optional[float] = None
    z_ESM1: Optional[float] = None
    z_ZEB1: Optional[float] = None
    z_HIF1A: Optional[float] = None
    z_LRRC15: Optional[float] = None
    angio_vegf_index: Optional[float] = Field(default=None, description="ICON7 5-gene Angio_VEGF_Index = mean_z(VEGFA, KDR, FLT1, ANGPT2, ESM1)")
    z_ERCC1: Optional[float] = None
    z_XRCC1: Optional[float] = None
    z_TYMS: Optional[float] = None
    z_NFE2L2: Optional[float] = None
    z_ABCG2: Optional[float] = None
    z_TEAD1: Optional[float] = None
    z_STAT3: Optional[float] = None
    folfox_index_z: Optional[float] = Field(default=None, description="Optional cohort-z-scored FOLFOX_Oxaliplatin_5FU_Index")
    folfiri_index_z: Optional[float] = Field(default=None, description="Optional cohort-z-scored FOLFIRI_Irinotecan_TOP1_Index")
    suboptimal_debulking_or_ascites: Optional[bool] = Field(default=None, description="ICON7 High-Risk clinical criterion (Stage IV, suboptimal >1cm residual, or malignant ascites)")
    tcga_subtype: Optional[Literal["proliferative", "mesenchymal", "immunoreactive", "differentiated"]] = Field(
        default=None,
        description="Optional TCGA/Tothill 4-class HGSOC molecular subtype (e.g. ICON7 t1_cluster_name)",
    )
    delta_sae: Optional[float] = Field(default=None, description="Door 2 delta_SAE mesenchymal/hibernation SAE feature")
    mfap4_expr: Optional[float] = Field(default=None, description="MFAP4 stroma expression")
    aacr_a065_positive: Optional[bool] = Field(default=None, description="AACR A065 z(FAP)<0 & z(CXCL10)>0")
    hobit_gnly_score: Optional[float] = Field(default=None, description="HOBIT/ZNF683 + GNLY effector score (CRC Gate-2)")
    ceacam5_expr: Optional[float] = Field(default=None, description="CEACAM5 surface expression z-score")
    top1_slfn11_score: Optional[float] = Field(default=None, description="TOP1/SLFN11 payload sensitivity z-score")
    ceacam5_top1_high: Optional[bool] = Field(default=None, description="Combined CEACAM5-Hi + TOP1/SLFN11+")
    parp1_rna_z: Optional[float] = Field(default=None, description="PARP1 RNA z-score")
    parp1_expr_log2tpm: Optional[float] = Field(
        default=None,
        description="Continuous PARP1 expression (log1p TPM / log2 TPM) for trapping-index rescue (not boolean proxy)",
    )
    rnf144a_expr_log2tpm: Optional[float] = Field(
        default=None,
        description="Continuous RNF144A expression (log1p TPM / log2 TPM); low values favor PARP trapping retention",
    )
    trapping_index: Optional[float] = Field(
        default=None,
        description="Optional precomputed PARP1-anchored trapping score; else derived from PARP1 expr + gated RNF144A",
    )
    vdr_expr: Optional[float] = None
    epha2_expr: Optional[float] = None
    bace1_tmem119_high: Optional[bool] = Field(default=None, description="BrM/GBM BACE1 + TMEM119 myeloid lock")
    fak1_ptk2_high: Optional[bool] = Field(default=None, description="PTK2/FAK1 brain adaptation")
    mtor_pi3k_brain_high: Optional[bool] = Field(default=None, description="PI3K/mTOR brain met addiction")
    pillar_e_molecular: Optional[Dict[str, float]] = Field(
        default=None,
        description="Optional per-gene expression overrides for Pillar E v12 (12-gene panel)",
    )

class Tier3KineticsInput(BaseModel):
    """Tier 3: CA-125 KELIM Kinetics."""
    ca125_baseline: Optional[float] = None
    kelim_k: Optional[float] = Field(default=None, description="Standardized KELIM elimination rate constant K")
    kelim_category: Literal["favorable", "unfavorable", "unknown"] = "unknown"
    kinetics_score: Optional[float] = None
    platinum_sensitivity: Literal["sensitive", "intermediate", "resistant", "refractory", "unknown"] = "unknown"
    ca125_series: List[Dict[str, Any]] = Field(default_factory=list)
    folr1_ihc_status: Optional[str] = None
    folr1_ihc_pct: Optional[float] = None
    bevacizumab_contraindicated_reason: Optional[str] = None
    prior_platinum_cycles: Optional[int] = Field(
        default=None,
        description="Documented platinum exposure cycles. >=4 suppresses the 2-drug combo gamma that would otherwise outrank ATR monotherapy.",
    )
    germline_homozygous_mans: bool = False
    kill_chain_signals: Optional[Dict[str, Any]] = None


class TherapyFitV4Request(BaseModel):
    """Unified 3-Tier Input Contract for Therapy Fit v4."""
    patient_id: str = "AK"
    cancer_type: str = Field(default="hgsoc", description="hgsoc | ovarian | crc | gbm | brm | nsclc | breast | melanoma")
    stage: str = "IVB"
    tier1_dna: Tier1GenomicInput = Field(default_factory=Tier1GenomicInput)
    tier2_rna: Tier2TranscriptomicInput = Field(default_factory=Tier2TranscriptomicInput)
    tier3_kinetics: Tier3KineticsInput = Field(default_factory=Tier3KineticsInput)
    kill_chain_signals: Optional[Dict[str, Any]] = None
    patient_country: Optional[str] = Field(default=None, description="e.g. 'United States'; trials with no site in this country go to international_only_trials")
    patient_location: Optional[str] = Field(default=None, description="Region alias from trial_eligibility_geography_vocab_v1.json, e.g. 'NYC Metro, NY'")
    breast_subtype: Optional[str] = Field(default=None, description="TNBC | HR_POSITIVE_HER2_NEGATIVE | HER2_POSITIVE (breast only)")


class RankedDrugV4(BaseModel):
    rank: int
    drug_name: str
    drug_class: str
    door: Literal[
        "DOOR_0",
        "DOOR_1",
        "DOOR_2",
        "GATE_2_IO",
        "GATE_2_KRAS",
        "GATE_2_ADC",
        "PAN_CANCER",
        "CONTRAINDICATED",
        "NOT_ASSESSABLE_MISSING_INPUT",
    ]
    fda_approved: bool = False
    bilinear_8d_score: float
    composite_score: float
    evidence_summary: str
    statistical_receipts: Dict[str, Any] = Field(default_factory=dict)
    gate_status: str = "ELIGIBLE"
    pgx_status: str = "SAFE"
    calibrated_response_prob: Optional[float] = None
    oof_head_auroc: Optional[float] = None
    scoring_engine_source: Optional[str] = None
    prescription_access_tier: Optional[str] = None
    evidence_hop_tier: Optional[str] = None
    matched_trial_ncts: List[str] = Field(default_factory=list)


class PillarEV12DrugScore(BaseModel):
    drug: str
    score: float
    probability: float
    probability_target: str  # Calibration label from artifact (e.g. q75, positive), not numeric


class PillarEV12HeadReceipt(BaseModel):
    head_id: str
    head_alias: str
    menu: str
    predictions: List[PillarEV12DrugScore] = Field(default_factory=list)


class GSE165897CompartmentShift(BaseModel):
    compartment: str
    gene: str
    n_pairs: int
    n_up: int
    n_down: int
    n_zero: int
    median_delta: float
    p_exact: float
    bh_q: float
    note: str = ""


class PillarEV12Receipt(BaseModel):
    enabled: bool = False
    skip_reason: Optional[str] = None
    model_sha256: str = ""
    standalone_sha256: str = ""
    heads: List[PillarEV12HeadReceipt] = Field(default_factory=list)
    gse165897_compartment_shifts: List[GSE165897CompartmentShift] = Field(default_factory=list)
    molecular_summary: Dict[str, float] = Field(default_factory=dict)
    ruo_note: str = ""


class PillarEV14DrugPrediction(BaseModel):
    drug: str
    score: float
    probability: float
    probability_target: str = ""
    active_mechanistic_gate: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    feature_contributions: Optional[Dict[str, Any]] = None
    adc_surface_payload_recommendations: Optional[List[Dict[str, Any]]] = None


class PillarEV14HeadReceipt(BaseModel):
    head_id: str
    menu: str
    explain: bool = False
    production_weight: float = 1.0
    quarantined: bool = False
    predictions: List[PillarEV14DrugPrediction] = Field(default_factory=list)


class PillarEV14PanelRow(BaseModel):
    drug: str
    q_value: float
    bh_method: str
    passes_q05: bool
    passes_q10: bool
    assay: Optional[str] = None
    target_gene: Optional[str] = None


class PillarEV14Receipt(BaseModel):
    enabled: bool = False
    skip_reason: Optional[str] = None
    model_sha256: str = ""
    standalone_sha256: str = ""
    transforms_sha256: str = ""
    heads: List[PillarEV14HeadReceipt] = Field(default_factory=list)
    molecular_summary: Dict[str, float] = Field(default_factory=dict)
    door2_pharmacogenomic_panel: List[PillarEV14PanelRow] = Field(default_factory=list)
    door1_pharmacogenomic_panel: List[PillarEV14PanelRow] = Field(default_factory=list)
    door2_panel_summary: Dict[str, Any] = Field(default_factory=dict)
    door1_panel_summary: Dict[str, Any] = Field(default_factory=dict)
    selective_bh_receipt: Dict[str, Any] = Field(default_factory=dict)
    adc_2gate_flags: List[Dict[str, Any]] = Field(default_factory=list)
    biomni_selective_claim_refuted: Dict[str, Any] = Field(default_factory=dict)
    ruo_note: str = ""
    imputed_missing_genes: List[str] = Field(default_factory=list)


class PARP1FalsificationReceipt(BaseModel):
    drug_names: List[str] = Field(default_factory=lambda: ["Olaparib", "Niraparib", "Rucaparib"])
    status: Literal[
        "GENOTYPE_FALSIFIED",
        "RESCUED_BY_PARP1_RNA",
        "RESCUED_BY_S3_DNA",
        "BRCA_MUT_ELIGIBLE",
        "HRD_ELIGIBLE",
        "EVO2_READING_FRAME_REVERSION_DETECTED",
    ]
    falsified: bool
    reason: str
    s3_oof_auroc_n98: float = 0.7285
    clinical_plus_s3_oof_auroc_n98: float = 0.7442
    gdsc2_mbd4_status: str = "UNTESTABLE_IN_GDSC2"
    # PanCanAtlas 2018 PARP1 mRNA test denominator is the MBD4-LOF expression cohort (n=14),
    # NOT the somatic-biallelic-MSS subset (n=3). Both are reported separately on purpose.
    parp1_lof_n: int = 14
    parp1_wt_n: int = 10057
    parp1_mwu_p: float = 0.0582
    parp1_direction: str = "UP"
    parp1_tost_p: float = 0.665
    parp1_median_lof: float = 0.633
    parp1_median_wt: float = 0.114
    mbd4_lof_unique_patients_n: int = 15
    biallelic_mss_n: int = 3
    # Zombie `parp1_rna_rho = -0.416` purged: no in-repo receipt computed a PARP1-RNA-vs-Olaparib-IC50
    # trapping rho. The only real -0.4163667519753189 receipt is PARP1 *expression* vs GDSC2 PARP
    # sensitivity Z (n=481) — exposed under its true name below.
    parp1_rna_rho: Optional[float] = None
    parp1_expr_vs_gdsc2_parp_z_spearman_rho: Optional[float] = -0.4163667519753189
    parp1_rho_provenance: str = (
        "tests/test_therapy_fit_v4_empirical_benchmarks.py:532-540 "
        "(PARP1 OmicsExpression.parquet vs GDSC2 parp_mean_z, n=481, p=1.3645432568789883e-21)"
    )
    s3_threshold: float = 0.075
    patient_s3_score: Optional[float] = None
    patient_parp1_rna_z: Optional[float] = None


class TherapyFitV4Response(BaseModel):
    contract_version: str = "therapy_fit_v4.0"
    ruo_disclaimer: str = "RESEARCH USE ONLY (RUO). Preclinical & translational prioritization engine; not an FDA-cleared diagnostic."
    patient_id: str
    cancer_type: str
    active_door: str
    door_rationale: str
    patient_8d_vector: Dict[str, float]
    two_door_arbiter_receipt: Dict[str, Any]
    bilinear_decoder_receipt: Dict[str, Any]
    parp_falsification_gate: Optional[PARP1FalsificationReceipt] = None
    ranked_drugs: List[RankedDrugV4]
    bedside_clinical_drugs: List[RankedDrugV4] = Field(
        default_factory=list,
        description="Human clinical candidates (max_clinical_phase >= 1 or active_human_nct_count > 0 or FDA-approved), strictly partitioned from preclinical probes.",
    )
    preclinical_mechanistic_probes: List[RankedDrugV4] = Field(
        default_factory=list,
        description="Preclinical mechanistic probes (max_clinical_phase == 0 and active_human_nct_count == 0 and not FDA-approved).",
    )
    exploratory_fdr_failed_drugs: List[RankedDrugV4] = Field(
        default_factory=list,
        description="Phase >= 1 candidates whose prespecified Family FDR failed. Labeled, not bedside.",
    )
    ranked_trials_8d: List[Dict[str, Any]] = Field(default_factory=list)
    blacklisted_drugs: List[Dict[str, Any]]
    not_assessable_drugs: List[RankedDrugV4] = Field(
        default_factory=list,
        description="Candidates withheld from ranking because a required input is missing (NOT_ASSESSABLE_*); not contraindicated.",
    )
    pan_cancer_routing: Optional[Dict[str, Any]] = None
    tier_completeness: Dict[str, Any]
    artifact_locks: Dict[str, str]
    pillar_e_v12: Optional[PillarEV12Receipt] = None
    pillar_e_v14: Optional[PillarEV14Receipt] = None
    sae_next_hit_trajectory: Optional[Dict[str, Any]] = None
    hammer_and_anvil_protocol: Optional[Dict[str, Any]] = None
    clinical_readiness_summary: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Bedside actionability: missing assays and monitoring required before full Door-2 / potency claims.",
    )
    ranked_monotherapies: List[RankedDrugV4] = Field(default_factory=list)
    ranked_combinations: List[RankedDrugV4] = Field(default_factory=list)
    kill_chain_bridge: Optional[Dict[str, Any]] = None
