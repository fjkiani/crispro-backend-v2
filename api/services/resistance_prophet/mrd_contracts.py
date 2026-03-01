"""
MRD (Minimal Residual Disease) Contracts
=========================================
Enforces modality-level constraints for ctDNA MRD signals.

Design principle: make invalid states UNREPRESENTABLE.
- panel_proxy modality → TF / PF fields cannot exist
- sWGS modality → TF is required, PF and CNV_events are allowed

Ground Truth Constraints (Alpha-Locked, 2026-03-01):
  1. TF (Tumor Fraction) is ichorCNA-from-sWGS. NOT interchangeable with panel VAF.
  2. PF = short[100-150bp] / mono[100-220bp]. Requires BAM/FASTQ fragment lengths.
  3. 19q12 (CCNE1) ≠ 19q13.42 (ZNF/miR-515). Never conflate.

Reference: Leandersson et al. 2026; CTDNA_MRD_AUDIT.mdc
"""

from __future__ import annotations
from pydantic import BaseModel, Field, model_validator
from typing import List, Literal, Optional, Union, Dict
from enum import Enum
from datetime import datetime


# ──────────────────────────────────────────────────────────────────────
# Enums
# ──────────────────────────────────────────────────────────────────────

class MRDDataModality(str, Enum):
    """Assay modality — gates which fields can exist."""
    PANEL_PROXY = "panel_proxy"   # Targeted panel (e.g., MSK-IMPACT) → VAF-scale
    SWGS = "sWGS"                # Shallow whole-genome sequencing → ichorCNA TF + PF


class MRDTier(str, Enum):
    """Risk tier for clinical presentation."""
    LOW = "LOW"                   # Group 0: low TF + low PF
    INTERMEDIATE = "INTERMEDIATE" # Group 1: discordant
    HIGH = "HIGH"                 # Group 2: high TF + high PF


class MRDTimepoint(str, Enum):
    """Clinical sampling timepoints aligned to Leandersson et al. 2026."""
    B1 = "B1"  # Post-surgery, pre-chemotherapy (HIGH-LEVERAGE MRD SNAPSHOT)
    B2 = "B2"  # Post-chemotherapy / pre-maintenance
    B3 = "B3"  # During maintenance / end-of-maintenance / relapse


class MRDActionability(str, Enum):
    """Gated actionability levels — enforced by release version."""
    V1_PROGNOSTIC = "v1_prognostic"         # Monitoring / risk stratification only
    V2_MULTIMODAL = "v2_multimodal"         # TF+PF grouping, monitoring intensity
    V3_DECISION = "v3_decision_triggering"  # Can alter treatment recommendations


# ──────────────────────────────────────────────────────────────────────
# CNV Conflation Guard
# ──────────────────────────────────────────────────────────────────────

class CNVEvent(BaseModel):
    """
    A single copy-number event keyed by CYTOBAND (not gene name).
    
    Enforces the Alpha-locked locus rule:
      19q12 → CCNE1 (platinum resistance driver)
      19q13.42 → ZNF/miR-515 cluster (treatment-pressure remodeling)
    These are SEPARATE cytogenetic events. Never conflate.
    """
    cytoband: str = Field(..., description="Cytogenetic band, e.g., '19q12' or '19q13.42'")
    copy_state: str = Field(..., description="'amplification' or 'deletion'")
    genes: List[str] = Field(default_factory=list, description="Genes/miRNAs in the region")
    timepoint: Optional[MRDTimepoint] = None
    is_recurrent: bool = Field(False, description="Observed across multiple timepoints")

    @model_validator(mode="after")
    def enforce_cytoband_integrity(self) -> "CNVEvent":
        """
        Unit test in schema form:
        - If cytoband == 19q12 → gene_list MUST include CCNE1
        - If cytoband == 19q13.42 → gene_list MUST NOT include CCNE1
        """
        if self.cytoband == "19q12":
            if "CCNE1" not in self.genes:
                raise ValueError(
                    "CNV at 19q12 MUST include CCNE1 in gene list. "
                    "This is a ground-truth constraint (Alpha-locked)."
                )
        if self.cytoband == "19q13.42":
            if "CCNE1" in self.genes:
                raise ValueError(
                    "CNV at 19q13.42 MUST NOT include CCNE1. CCNE1 belongs to 19q12. "
                    "These are separate cytogenetic events (Alpha-locked)."
                )
        return self


# ──────────────────────────────────────────────────────────────────────
# CNV Annotation Dictionary (Reference)
# ──────────────────────────────────────────────────────────────────────

CNV_ANNOTATION_DICT: Dict[str, Dict] = {
    "19q12": {
        "key_genes": ["CCNE1"],
        "biology": "Cyclin E1 amplification — established platinum resistance driver in HGSOC",
        "resistance_relevance": "direct",
    },
    "19q13.42": {
        "key_genes": ["ZNF331", "ZNF544", "ZNF528"],
        "key_mirnas": ["miR-515", "miR-516a", "miR-516b", "miR-517a"],
        "biology": "ZNF gene family + miR-515 cluster — recurrent amplification under treatment pressure",
        "resistance_relevance": "treatment_remodeling",
        "DO_NOT_CONFLATE_WITH": "19q12",
    },
    "3q26.2": {
        "key_genes": ["MECOM", "ECT2"],
        "biology": "MECOM (EVI1) amplification — poor prognosis in HGSOC",
        "resistance_relevance": "prognostic",
    },
}


# ──────────────────────────────────────────────────────────────────────
# Modality-Gated MRD Records (Discriminated Unions)
# ──────────────────────────────────────────────────────────────────────

class PanelProxyMRD(BaseModel):
    """
    Panel-derived ctDNA proxy (e.g., MSK-IMPACT VAF).
    
    INVARIANT: tumor_fraction_pct and proportion_fragments MUST NOT EXIST.
    These fields are sWGS-specific and carry different biological meaning.
    """
    data_modality: Literal[MRDDataModality.PANEL_PROXY] = MRDDataModality.PANEL_PROXY
    patient_id: str
    timepoint: MRDTimepoint
    sample_date: Optional[datetime] = None

    # Panel-only fields
    panel_proxy_value: Optional[float] = Field(
        None, ge=0.0, le=1.0,
        description="Max VAF or mean VAF from targeted panel (0-1 scale)"
    )
    variant_count: Optional[int] = Field(None, ge=0, description="Number of detected variants")
    trend: Optional[str] = Field(None, description="'rising', 'stable', 'declining'")

    # Provenance (mandatory)
    provenance_assay: str = Field("targeted_panel", description="e.g., MSK-IMPACT")
    provenance_label: str = Field(
        "Panel ctDNA Proxy (VAF)",
        description="Human-readable label for UI provenance toggle"
    )

    # Actionability gate
    actionability: MRDActionability = MRDActionability.V1_PROGNOSTIC


class SWGSFullMRD(BaseModel):
    """
    sWGS-derived MRD with full TF + PF + CNV capability.
    
    INVARIANT: tumor_fraction_pct is REQUIRED (ichorCNA from sWGS).
    proportion_fragments is ALLOWED (computed from fragment lengths).
    """
    data_modality: Literal[MRDDataModality.SWGS] = MRDDataModality.SWGS
    patient_id: str
    timepoint: MRDTimepoint
    sample_date: Optional[datetime] = None

    # sWGS-specific fields (these CANNOT exist in PanelProxyMRD)
    tumor_fraction_pct: float = Field(
        ..., ge=0.0, le=100.0,
        description="ichorCNA tumor fraction (0-100%). NOT interchangeable with VAF."
    )
    proportion_fragments: Optional[float] = Field(
        None, ge=0.0, le=1.0,
        description="PF = short[100-150bp] / mono[100-220bp]. Requires BAM fragment lengths."
    )

    # Multimodal grouping (only available with sWGS)
    MRD_group: Optional[int] = Field(None, ge=0, le=2, description="0=low/low, 1=discordant, 2=high/high")
    MRD_tier: Optional[MRDTier] = None

    # CNV events (longitudinal, from same sWGS workflow)
    CNV_events: List[CNVEvent] = Field(default_factory=list)

    # Provenance
    provenance_assay: str = Field("sWGS_ichorCNA", description="Shallow WGS + ichorCNA")
    provenance_label: str = Field(
        "sWGS MRD (TF/PF/CNV)",
        description="Human-readable label for UI provenance toggle"
    )

    # Actionability gate
    actionability: MRDActionability = MRDActionability.V2_MULTIMODAL


# Discriminated union: one or the other, never hybrid
MRDSignal = Union[PanelProxyMRD, SWGSFullMRD]


# ──────────────────────────────────────────────────────────────────────
# MRD Signal Output (returned by detect_mrd_signal)
# ──────────────────────────────────────────────────────────────────────

class MRDSignalResult(BaseModel):
    """Output of detect_mrd_signal() for the Resistance Prophet pipeline."""
    signal_type: str = "MRD_CTDNA"
    detected: bool = False
    severity: str = "INFO"  # INFO, WARNING, CRITICAL
    tier: Optional[MRDTier] = None
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    rationale: str = ""
    mrd_record: Optional[MRDSignal] = None
    provenance: Dict = Field(default_factory=dict)


# ──────────────────────────────────────────────────────────────────────
# Cutoff Constants (Exploratory — NOT locked clinical thresholds)
# ──────────────────────────────────────────────────────────────────────

TF_CUTOFF_EXPLORATORY = 15.08   # Leandersson et al. 2026 B1 cutoff
PF_CUTOFF_EXPLORATORY = 0.1659  # Leandersson et al. 2026 B1 cutoff
