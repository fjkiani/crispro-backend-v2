"""
Resistance Prophet Contracts
Public API contracts and data exchange schemas.

Bridge between the Timing Chemosensitivity Engine and the Resistance Prophet.
"""

from pydantic import BaseModel, Field, validator
from typing import List, Optional, Dict, Any, Union
from enum import Enum
from datetime import date, datetime

# Pydantic v1/v2 compatibility helper
try:
    from pydantic import field_validator
    def compat_validator(field_name, **kwargs):
        return field_validator(field_name, **kwargs)
except ImportError:
    from pydantic import validator
    def compat_validator(field_name, **kwargs):
        return validator(field_name, **kwargs)


class TimingContextSource(str, Enum):
    PRECOMPUTED = "precomputed_ca125_features"
    RAW_MEASUREMENTS = "raw_ca125_measurements"
    NONE = "none"


class KelimCa125(BaseModel):
    """KELIM (Kinetics of ELIMination) features"""
    k: Optional[float] = Field(None, description="Elimination-rate constant")
    kelim: Optional[float] = Field(None, description="Normalized KELIM-like value")
    category: Optional[str] = Field(None, description="Favorable / Intermediate / Unfavorable")
    modeling_approach: Optional[str] = Field(None, description="e.g., 'loglinear'")
    time_window_days: Optional[int] = Field(None, ge=0)


class ChemosensitivityFeatures(BaseModel):
    """Chemosensitivity features wrapper"""
    kelim_ca125: Optional[KelimCa125] = None
    ca125_measurements_used: Optional[int] = Field(None, ge=0)


class TimingFeatures(BaseModel):
    """Engine-derived timing metrics"""
    pfi_months: Optional[float] = Field(None, ge=0, description="Platinum-Free Interval")
    ptpi_months: Optional[float] = Field(None, ge=0, description="Platinum-to-PARPi Interval")
    tfi_months: Optional[float] = Field(None, ge=0, description="Treatment-Free Interval")
    pfs_months: Optional[float] = Field(None, ge=0)
    os_months: Optional[float] = Field(None, ge=0)
    platinum_sensitivity_category: Optional[str] = Field(None, description="Engine-derived category")


class TimingDataQuality(BaseModel):
    """Data quality flags"""
    has_regimen_history: bool
    has_ca125_data: bool
    warnings: List[str] = Field(default_factory=list)


class RegimenFeatureRow(BaseModel):
    """Features for a single regimen window"""
    regimen_id: str
    regimen_name: Optional[str] = None
    regimen_class: Optional[str] = None
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    is_ongoing: Optional[bool] = None
    
    timing_features: TimingFeatures
    chemosensitivity_features: ChemosensitivityFeatures
    data_quality: TimingDataQuality
    
    source_refs: List[str] = Field(default_factory=list)
    

class TimingContextInputsUsed(BaseModel):
    source: TimingContextSource
    ca125_measurements_schema_hint: Optional[str] = None


class TimingContextProvenance(BaseModel):
    computed_at: datetime
    engine: str = "timing_chemosensitivity_engine"
    engine_version: Optional[str] = None
    ruo_disclaimer: str
    inputs_used: TimingContextInputsUsed


class PatientRegimenFeatureTable(BaseModel):
    """
    Contract: Serialized output of the Timing/Chemo engine.
    Used as input 'timing_context' for Resistance Prophet.
    """
    schema_version: str = "patient_regimen_feature_table.v1"
    patient_id: str
    disease_type: str
    regimens: List[RegimenFeatureRow]
    provenance: TimingContextProvenance
