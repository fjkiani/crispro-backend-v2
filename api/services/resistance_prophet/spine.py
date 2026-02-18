
from pydantic import BaseModel, Field
from typing import List, Optional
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

class ResistanceDataSpine(BaseModel):
    """
    Canonical Data Spine for the Timing Engine & Resistance Prophet.
    Represents the Single Source of Truth for a patient's longitudinal history.
    """
    patient_id: str
    regimen_history: List[SpineRegimenEntry] = Field(default_factory=list)
    ca125_series: List[SpineCA125Entry] = Field(default_factory=list)
    imaging_history: List[SpineImagingEntry] = Field(default_factory=list)
    last_updated: datetime = Field(default_factory=datetime.now)
