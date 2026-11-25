"""Request body for POST /api/ayesha/therapy-fit/bundle."""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class BundleRequest(BaseModel):
    """Optional request body for /bundle — used to inject patient-supplied data."""

    ca125_history: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Serial CA-125 readings from the patient data entry panel.",
    )
    hrd_history: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Serial HRD events for 2-of-3 kill chain trigger.",
    )
    ca125_baseline_date: Optional[str] = Field(
        default=None,
        description="ISO date used as day=0 anchor when ca125_history uses {day, value} format.",
    )
    rss_inputs: Optional[Dict[str, Any]] = Field(
        default=None,
        description="NGS alteration flags for RSS (8th vector axis) computation.",
    )
    rs_features: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Replication Stress feature flags for SL engine tier modulation. "
            "Schema matches RSFeatureSet: ccne1_amplified, myc_amplified, arid1a_lof, "
            "tp53_lof, mbd4_lof, msi_h, high_ploidy."
        ),
    )
    ctdna_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="ctDNA detection: {detected: bool, tier: HIGH|LOW, trend: rising|stable|falling}",
    )
    variant_genes: Optional[List[Dict[str, str]]] = Field(
        default=None,
        description="List of {gene: str, variant_type: str} from NGS report.",
    )
    slfn11_methylation_beta: Optional[float] = Field(
        default=None,
        description="SLFN11 methylation β (0-1). >0.5 = silenced.",
    )
    expression_data: Optional[Dict[str, float]] = Field(
        default=None,
        description="Gene expression log2FC values: {SLC31A1: float, ...}",
    )
    expression_units: Optional[str] = Field(
        default=None,
        description=(
            "Units of expression_data values. "
            "Accepted: 'LOG2FC', 'TPM', 'LOG2_TPM_PLUS1', 'COUNTS'. "
            "SPE/IO consumers require LOG2_TPM_PLUS1 or TPM."
        ),
    )
    expression_transform: Optional[str] = Field(
        default=None,
        description="Transform applied: 'raw', 'log2p1', 'zscore'. Defaults to 'raw' if omitted.",
    )
    nrf2_pathway_active: Optional[bool] = Field(
        default=None,
        description="True if KEAP1/CUL3/RBX1 CN loss or NRF2 target overexpression detected.",
    )
    repair_capacity_history: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Serial repair capacity: [{value: float, date: str}]",
    )
    # Therapy Fit v4 Optional 3-Tier Inputs (Two-Door Arbiter + Signed 8D Bilinear Decoder)
    cancer_type: Optional[str] = Field(default="hgsoc", description="hgsoc | ovarian | crc | gbm | brm | nsclc | breast | melanoma")
    post_H_clean: Optional[float] = Field(default=None, description="Post-NACT / Ascites Hibernation score H_clean (>1.01654 = Door 2)")
    post_S_sen: Optional[float] = Field(default=None, description="Senolytic sensitivity index S_sen")
    post_DDR: Optional[float] = Field(default=None, description="Post-NACT DDR proliferation score")
    post_BCL2A1_z: Optional[float] = Field(default=None, description="EOC153 post-NACT BCL2A1 RNA z")
    delta_MCL1_z: Optional[float] = Field(default=None, description="EOC153 post-NACT delta MCL1 z")
    post_EMT_z: Optional[float] = Field(default=None, description="EOC153 post-NACT EMT z")
    s3_score: Optional[float] = Field(default=None, description="SBS3/S3 HRD DNA signature (>0.075 rescues PARPi)")
    parp1_rna_z: Optional[float] = Field(default=None, description="PARP1 RNA z-score (rho=-0.416 with Olaparib IC50)")
    kelim_k: Optional[float] = Field(default=None, description="CA-125 KELIM elimination rate constant K")
    hobit_gnly_score: Optional[float] = Field(default=None, description="CRC Gate-2 Hot HOBIT/GNLY effector score")
    ceacam5_expr: Optional[float] = Field(default=None, description="CEACAM5 expression z-score")
    top1_slfn11_score: Optional[float] = Field(default=None, description="TOP1/SLFN11 payload sensitivity score")
    z_BCL2L1: Optional[float] = Field(default=None, description="Tier-2 BCL2L1 RNA z-score")
    z_MCL1: Optional[float] = Field(default=None, description="Tier-2 MCL1 RNA z-score")
    z_PMAIP1: Optional[float] = Field(default=None, description="Tier-2 PMAIP1 (NOXA) RNA z-score")
    z_VDR: Optional[float] = Field(default=None, description="Tier-2 VDR RNA z-score")
    z_RXRA: Optional[float] = Field(default=None, description="Tier-2 RXRA RNA z-score")
    z_EPHA2: Optional[float] = Field(default=None, description="Tier-2 EPHA2 RNA z-score")
    z_SRC: Optional[float] = Field(default=None, description="Tier-2 SRC RNA z-score")
    z_FERMT2: Optional[float] = Field(default=None, description="Tier-2 FERMT2 RNA z-score")
    z_PTK2: Optional[float] = Field(default=None, description="Tier-2 PTK2 (FAK) RNA z-score")
    z_YES1: Optional[float] = Field(default=None, description="Tier-2 YES1 RNA z-score")
    z_WWTR1: Optional[float] = Field(default=None, description="Tier-2 WWTR1 (TAZ) RNA z-score")
    z_RICTOR: Optional[float] = Field(default=None, description="Tier-2 RICTOR RNA z-score")
    z_TUBB3: Optional[float] = Field(default=None, description="Tier-2 TUBB3 RNA z-score")
    z_FOLR1: Optional[float] = Field(default=None, description="Tier-2 FOLR1 RNA z-score")
    z_CDH6: Optional[float] = Field(default=None, description="Tier-2 CDH6 RNA z-score")
    z_TACSTD2: Optional[float] = Field(default=None, description="Tier-2 TACSTD2 (TROP2) RNA z-score")
    z_SLFN11: Optional[float] = Field(default=None, description="Tier-2 SLFN11 RNA z-score")
    z_TOP1: Optional[float] = Field(default=None, description="Tier-2 TOP1 RNA z-score")
    z_ABCB1: Optional[float] = Field(default=None, description="Tier-2 ABCB1 RNA z-score")
    z_FAP: Optional[float] = Field(default=None, description="Tier-2 FAP RNA z-score")
    z_CXCL10: Optional[float] = Field(default=None, description="Tier-2 CXCL10 RNA z-score")
    therapy_fit_v4_request: Optional[Dict[str, Any]] = Field(default=None, description="Full TherapyFitV4Request payload override")

  # Three-compartment CAR-T / ICI arbiter (C1 bag, C2 blood, C3 solid biopsy) — RUO
    include_three_compartment: bool = Field(
        default=False,
        description="Attach three_compartment arbiter block when payloads provided.",
    )
    three_compartment_c1_payload: Optional[Dict[str, Any]] = Field(
        default=None,
        description="C1 infusion bag payload for score_infusion_bag.",
    )
    three_compartment_c2_payload: Optional[Dict[str, Any]] = Field(
        default=None,
        description="C2 in-vivo blood Ridge payload for score_in_vivo_blood.",
    )
    three_compartment_c2_week4_case: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Week-4 pharmacodynamic gate fields (P8/P6).",
    )
    three_compartment_c3_biopsy_payload: Optional[Dict[str, Any]] = Field(
        default=None,
        description="C3 ICI biopsy contract payload for score_ici_biopsy.",
    )
    three_compartment_c3_bulk_expression_by_patient: Optional[Dict[str, Dict[str, float]]] = Field(
        default=None,
        description="C3 bulk cohort: patient_id -> gene expression.",
    )
    three_compartment_c3_response_labels: Optional[Dict[str, int]] = Field(
        default=None,
        description="Optional 1/0 responder labels keyed by patient_id for exploratory AUROC.",
    )
    cn_segments: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description=(
            "Copy-number segments for Macintyre S3 (Stage1): "
            "sample_id, chromosome, start, end, seg_value."
        ),
    )
    cn_specimen_timing: Optional[str] = Field(
        default="diagnosis",
        description="S3 specimen timing label (diagnosis | post_nact | recurrence).",
    )

