
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from datetime import date, datetime

class SpineProvenance(BaseModel):
    """
    Source of truth metadata for a data point.
    """
    source: str = Field(..., description="e.g. 'EHR', 'Patient Portal', 'Manual Entry'")
    recorded_at: datetime
    verified_by: Optional[str] = Field(None, description="User or System that verified this data")

class SpineRegimenEntry(BaseModel):
    """
    Core regimen timeline entry.
    """
    drug_names: List[str]
    start_date: date
    end_date: Optional[date] = Field(None, description="None indicates ongoing treatment")
    cycles: Optional[int] = None
    provenance: SpineProvenance

class SpineCA125Entry(BaseModel):
    """
    Longitudinal CA-125 measurement.
    """
    value: float
    date: date
    assay_method: Optional[str] = None
    provenance: SpineProvenance

class SpineImagingEntry(BaseModel):
    """
    Imaging anchor for progression/response.
    """
    scan_date: date
    conclusion: str = Field(..., description="'Stable', 'Progression', 'Partial Response', 'Complete Response', 'Clean'")
    report_text: Optional[str] = None
    provenance: SpineProvenance

class SpineGenomicEvent(BaseModel):
    """
    RES-E2E-G5: a genomic alteration anchored to the longitudinal spine.

    Carries copy-number provenance so CNA survives alongside the regimen/CA-125
    timeline (previously the Spine had no genomic field at all).
    """
    gene: str
    alteration_type: Optional[str] = None      # "CNA" | "SNV" | "INDEL" | ...
    copy_state: Optional[str] = None           # "amplification" | "deletion"
    copy_number_gain: Optional[bool] = None
    variant: Optional[str] = None              # e.g. hgvs_p for sequence variants
    vaf: Optional[float] = None
    cytoband: Optional[str] = None             # e.g. "19q12" (CCNE1) — never conflate with 19q13.42
    event_date: Optional[date] = None
    provenance: Optional[SpineProvenance] = None


class SpineCtDNAEntry(BaseModel):
    """
    RES-E2E-G5: a longitudinal ctDNA/MRD measurement on the spine.

    Modality-gated (mirrors mrd_contracts): sWGS carries tumor_fraction_pct
    (ichorCNA, 0-100); panel carries panel_vaf (0-1) and must NOT carry TF.
    """
    modality: str                               # "swgs" | "panel"
    tumor_fraction_pct: Optional[float] = None  # sWGS only
    panel_vaf: Optional[float] = None           # panel only
    proportion_fragments: Optional[float] = None
    sample_date: Optional[date] = None
    timepoint: Optional[str] = None             # B1 | B2 | B3
    cnv_events: List[Dict[str, Any]] = Field(default_factory=list)  # cytoband-keyed
    assay: Optional[str] = None
    provenance: Optional[SpineProvenance] = None


class ResistanceDataSpine(BaseModel):
    """
    Canonical Data Spine for the Timing Engine & Resistance Prophet.
    Represents the Single Source of Truth for a patient's longitudinal history.
    """
    patient_id: str
    regimen_history: List[SpineRegimenEntry] = Field(default_factory=list)
    ca125_series: List[SpineCA125Entry] = Field(default_factory=list)
    imaging_history: List[SpineImagingEntry] = Field(default_factory=list)
    # RES-E2E-G5: genomic + ctDNA longitudinal tracks (optional; default empty so
    # existing constructors and the TimingChemosensitivityEngine remain valid).
    genomic_events: List[SpineGenomicEvent] = Field(default_factory=list)
    ctdna_series: List[SpineCtDNAEntry] = Field(default_factory=list)
    last_updated: datetime = Field(default_factory=datetime.now)
