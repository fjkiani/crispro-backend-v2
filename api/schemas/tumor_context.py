"""
Tumor Context Schema for Sporadic Cancer Strategy

Supports Level 0 (no report), Level 1 (partial data), Level 2 (full NGS report)
for germline-negative patients requiring tumor-centric analysis.
"""

from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator
from typing import Optional, List, Dict, Any, Literal
from datetime import datetime

from api.services.tmb_guard import cap_biological_tmb, resolve_assay_provenance


class SomaticMutation(BaseModel):
    """Individual somatic mutation from tumor NGS"""
    gene: str
    hgvs_p: Optional[str] = None
    hgvs_c: Optional[str] = None
    variant_class: Optional[Literal["missense", "nonsense", "frameshift", "splice", "inframe_indel"]] = None
    vaf: Optional[float] = Field(None, ge=0.0, le=1.0, description="Variant allele frequency")
    zygosity: Optional[Literal["heterozygous", "homozygous", "hemizygous"]] = None
    pathogenicity: Optional[Literal["pathogenic", "likely_pathogenic", "VUS", "likely_benign", "benign"]] = None
    hotspot: Optional[bool] = None
    domain: Optional[str] = None


class CopyNumberAlteration(BaseModel):
    """Copy number alteration (amplification/deletion)"""
    gene: str
    type: Literal["amplification", "deletion"]
    copy_number_estimate: Optional[int] = Field(None, ge=0)
    log2_ratio: Optional[float] = None
    focality: Optional[Literal["focal", "broad"]] = None


class GeneFusion(BaseModel):
    """Gene fusion/structural variant"""
    gene_5p: str
    gene_3p: str
    breakpoints: Optional[str] = None
    exon_junctions: Optional[str] = None
    inframe: Optional[bool] = None
    read_support: Optional[int] = Field(None, ge=0)


class TMBMetrics(BaseModel):
    """Tumor mutational burden metrics"""
    value: float = Field(..., ge=0.0, description="TMB in mutations/Mb")
    panel_size_mb: Optional[float] = Field(None, gt=0.0)
    method: Optional[Literal["DNA", "RNA", "WES", "WGS"]] = None
    category: Optional[Literal["low", "intermediate", "high"]] = None


class MSIMetrics(BaseModel):
    """Microsatellite instability metrics"""
    status: Literal["MSI-H", "MSS", "indeterminate"]
    method: Optional[Literal["PCR", "IHC", "NGS"]] = None
    instability_fraction: Optional[float] = Field(None, ge=0.0, le=1.0)


class HRDMetrics(BaseModel):
    """Homologous recombination deficiency metrics"""
    score: float = Field(..., ge=0.0, le=100.0, description="HRD score (GIS)")
    loh_score: Optional[float] = Field(None, ge=0.0)
    lst_score: Optional[float] = Field(None, ge=0.0)
    tai_score: Optional[float] = Field(None, ge=0.0)
    category: Optional[Literal["high", "low", "unknown"]] = None
    brca_biallelic_loss: Optional[bool] = Field(None, description="Biallelic BRCA1/2 inactivation")


class QCMetrics(BaseModel):
    """Sample quality control metrics"""
    tumor_purity: Optional[float] = Field(None, ge=0.0, le=1.0, description="Tumor purity fraction")
    ploidy: Optional[float] = Field(None, gt=0.0)
    mean_coverage: Optional[int] = Field(None, ge=0)
    uniformity: Optional[float] = Field(None, ge=0.0, le=1.0)


class IHCMetrics(BaseModel):
    """Immunohistochemistry metrics"""
    pdl1_assay: Optional[str] = None
    pdl1_score_type: Optional[Literal["TPS", "CPS", "IC"]] = None
    pdl1_score_value: Optional[float] = Field(None, ge=0.0, le=100.0)
    mmr_mlh1: Optional[Literal["intact", "lost"]] = None
    mmr_msh2: Optional[Literal["intact", "lost"]] = None
    mmr_msh6: Optional[Literal["intact", "lost"]] = None
    mmr_pms2: Optional[Literal["intact", "lost"]] = None


class TumorContext(BaseModel):
    """
    Tumor genomic context for sporadic cancer analysis.
    
    Supports three intake levels:
    - Level 0 (L0): Disease priors + platinum proxy (no report)
    - Level 1 (L1): Manually entered metrics (partial data)
    - Level 2 (L2): Full NGS report parsing (Foundation/Tempus)
    """
    
    # Core biomarkers
    somatic_mutations: List[SomaticMutation] = Field(default_factory=list)
    copy_number_alterations: List[CopyNumberAlteration] = Field(default_factory=list)
    fusions: List[GeneFusion] = Field(default_factory=list)
    
    # Simplified biomarker fields (for Level 0/1)
    tmb: Optional[float] = Field(None, ge=0.0, description="TMB value (mutations/Mb)")
    msi_status: Optional[Literal["MSI-H", "MSS"]] = Field(None, description="MSI status (null = unknown)")
    hrd_score: Optional[float] = Field(None, ge=0.0, le=100.0, description="HRD score (GIS)")
    
    # Detailed metrics (for Level 2)
    tmb_metrics: Optional[TMBMetrics] = None
    msi_metrics: Optional[MSIMetrics] = None
    hrd_metrics: Optional[HRDMetrics] = None
    qc: Optional[QCMetrics] = None
    ihc: Optional[IHCMetrics] = None
    
    # Mutational signatures
    signatures: Optional[Dict[str, float]] = Field(None, description="SBS signature weights (e.g., SBS3 for HRD)")
    
    # Metadata
    level: Literal["L0", "L1", "L2"] = Field(..., description="Data completeness level")
    priors_used: bool = Field(default=False, description="Whether disease priors were used")
    completeness_score: float = Field(..., ge=0.0, le=1.0, description="Fraction of tracked fields populated")
    
    # Provenance
    tumor_context_source: Optional[Literal["Foundation", "Tempus", "Manual", "Quick Intake"]] = None
    specimen_type: Optional[Literal["primary", "metastasis", "ascites", "biopsy"]] = None
    report_date: Optional[str] = None
    panel_name: Optional[str] = None
    panel_version: Optional[str] = None

    # ---------------------------------------------------------------- assay
    # Why these are new fields rather than reuse of the existing ones:
    #   tumor_context_source is a closed Literal of Foundation / Tempus /
    #     Manual / Quick Intake and cannot name a liquid-biopsy vendor.
    #   specimen_type is an ANATOMIC site Literal (primary / metastasis /
    #     ascites / biopsy) with no plasma value. It describes where the
    #     disease is, not what medium the assay ran on. Feeding it into a
    #     plasma-vs-tissue resolver would manufacture contradictions for every
    #     plasma assay drawn from a patient with metastatic disease, so it is
    #     deliberately NOT passed to resolve_assay_provenance().
    # All fields below are additive and optional; no existing Literal changes.
    assay_name: Optional[str] = Field(
        None,
        description="Vendor assay name exactly as reported, e.g. "
                    "'Guardant360 TissueNext'")
    assay_product: Optional[str] = Field(
        None,
        description="Explicit structured product name. Takes precedence over "
                    "name matching. This is the supported route for records "
                    "that carry only a bare vendor string such as "
                    "'Guardant360', which is intentionally not name-matchable")
    assay_product_version: Optional[str] = Field(
        None,
        description="Explicit product version, e.g. 'v2_498gene'. Required to "
                    "disambiguate products whose contract changed between "
                    "versions")
    assay_specimen_text: Optional[str] = Field(
        None,
        description="Specimen medium as reported by the laboratory, e.g. "
                    "'plasma EDTA', 'FFPE block'. Distinct from specimen_type, "
                    "which is anatomic")
    metadata_is_guardant: Optional[StrictBool] = Field(
        None,
        description="Vendor flag carried by the source system. StrictBool on "
                    "purpose: a plain bool field would let Pydantic coerce the "
                    "string 'false' to False, which is the exact silent "
                    "coercion the provenance resolver refuses")
    specimen_class: Optional[Literal["PLASMA", "TISSUE", "UNRESOLVED"]] = Field(
        None,
        description="Resolved specimen class. Output of the provenance "
                    "resolver; not an input")
    assay_provenance: Optional[Dict[str, Any]] = Field(
        None,
        description="Full resolver record. Retains name-derived and "
                    "metadata-derived candidates separately so a contradiction "
                    "is auditable")

    # TMB plausibility guard record: flag, classification, thresholds, whether
    # the record is excluded, and the original value. Populated automatically.
    tmb_guard: Optional[Dict[str, Any]] = Field(
        None, description="cap_biological_tmb record for the tmb field")

    @field_validator('tmb')
    @classmethod
    def validate_tmb(cls, v):
        """Ensure TMB is non-negative"""
        if v is not None and v < 0:
            raise ValueError("TMB must be >= 0")
        return v

    @model_validator(mode="after")
    def apply_tmb_guard_and_provenance(self):
        """Wire the TMB plausibility guard and the assay provenance resolver.

        THE GUARD IS NON-DESTRUCTIVE HERE. strict_cap is False, so self.tmb is
        never rewritten. A prior revision ran this path with strict_cap=True:
        a 5000 mut/Mb input came back as 1000.0 with excluded=True, and 1000.0
        still cleared the `tmb >= 20` comparison in
        api/services/efficacy_orchestrator/io_pathway_gates.py, so an excluded
        value silently bought an immunotherapy boost. The value now survives
        untouched and the record carries excluded=True; downstream consumers
        must read tmb_guard['excluded'], never the number alone.

        Values between 100 and 1000 mut/Mb pass through as
        ULTRAMUTATED_PLAUSIBLE. In the two cohort files committed under
        biomarker_enriched_cohorts/data, 63 of 1051 samples exceed 100 mut/Mb
        and 36 of those are MSS: the POLE proofreading-deficient tail that is
        mismatch-repair proficient and immunotherapy-responsive because of the
        burden. Zero samples exceed 1000. Excluding above 100 would delete that
        subgroup, which in an MSS-anchored programme is the single subgroup
        where TMB carries treatment-relevant information.

        Provenance resolution never infers a specimen from a vendor. Guardant
        sells plasma assays and Guardant360 TissueNext, and both report TMB in
        mut/Mb, so a vendor substring cannot license a plasma-TMB claim.
        Explicit assay_product / assay_product_version take precedence over
        assay-name matching.
        """
        panel_mb = self.tmb_metrics.panel_size_mb if self.tmb_metrics else None

        if self.tmb is not None:
            rec = cap_biological_tmb(
                self.tmb, panel_size_mb=panel_mb, strict_cap=False)
            self.tmb_guard = rec
            # Belt and braces: strict_cap=False cannot set capped, but if a
            # future edit flips the default this assertion fails loudly in the
            # test suite rather than silently rewriting patient data.
            assert rec["capped"] is False, (
                "production TumorContext path must never cap the TMB value")

        if (self.assay_name or self.assay_product
                or self.assay_specimen_text
                or self.metadata_is_guardant is not None):
            prov = resolve_assay_provenance(
                self.assay_name,
                metadata_is_guardant=self.metadata_is_guardant,
                specimen_type=self.assay_specimen_text,
                product=self.assay_product,
                product_version=self.assay_product_version)
            self.assay_provenance = prov
            self.specimen_class = prov.get("specimen")

        return self

    
    @field_validator('hrd_score')
    @classmethod
    def validate_hrd(cls, v):
        """Ensure HRD score is within 0-100 range"""
        if v is not None and (v < 0 or v > 100):
            raise ValueError("HRD score must be between 0 and 100")
        return v
    
    @classmethod
    def calculate_completeness(cls, data: Dict[str, Any]) -> float:
        """
        Calculate completeness score based on tracked fields.
        
        Tracked fields: tmb, msi_status, hrd_score, somatic_mutations
        """
        tracked_fields = ["tmb", "msi_status", "hrd_score", "somatic_mutations"]
        non_null_count = sum(1 for field in tracked_fields if data.get(field) is not None and data.get(field) != [])
        return non_null_count / len(tracked_fields)


class QuickIntakeRequest(BaseModel):
    """
    Request for Level 0 Quick Intake (no NGS report).
    
    Uses disease priors + platinum response proxy to estimate
    tumor biomarkers for sporadic cancer analysis.
    """
    cancer_type: str = Field(..., description="Disease key (e.g., 'ovarian_hgs')")
    stage: Optional[str] = None
    line: Optional[int] = Field(None, ge=1, description="Treatment line")
    platinum_response: Optional[Literal["sensitive", "resistant", "unknown"]] = None
    
    # Optional manually entered fields (elevates to Level 1)
    tmb: Optional[float] = Field(None, ge=0.0)
    msi_status: Optional[Literal["MSI-H", "MSS"]] = None
    hrd_score: Optional[float] = Field(None, ge=0.0, le=100.0)
    somatic_mutations: List[SomaticMutation] = Field(default_factory=list)


class QuickIntakeResponse(BaseModel):
    """Response from Quick Intake with estimated TumorContext"""
    tumor_context: TumorContext
    provenance: Dict[str, Any] = Field(
        default_factory=lambda: {
            "no_report_mode": True,
            "disease_priors_used": False,
            "disease_priors_version": None,
            "priors_refresh_date": None,
            "platinum_proxy_used": False,
            "confidence_version": "v1.0"
        }
    )
    confidence_cap: float = Field(..., ge=0.0, le=1.0, description="Confidence ceiling for Level 0/1")
    recommendations: Optional[List[str]] = Field(
        default_factory=lambda: ["Tumor NGS recommended for refined analysis"]
    )


class IngestNGSRequest(BaseModel):
    """
    Request for Level 2 NGS report ingestion.

    Preferred: `report_json` (Foundation/Tempus-style envelope or flat tumor_context).
    Also accepts a flat variant-list payload (somatic_mutations, CNAs, TMB/MSI/HRD).
    PDF (`report_file`) is accepted but not parsed in v1 — send JSON instead.
    """
    report_file: Optional[str] = Field(None, description="Base64-encoded PDF (not parsed in v1)")
    report_json: Optional[Dict[str, Any]] = Field(None, description="Pre-parsed JSON (preferred)")
    report_source: Literal["Foundation", "Tempus"] = Field(
        "Foundation", description="NGS platform"
    )

    @field_validator("report_source", mode="before")
    @classmethod
    def _normalize_report_source(cls, v):
        if v is None or v == "":
            return "Foundation"
        s = str(v).strip().lower()
        if "tempus" in s:
            return "Tempus"
        if "foundation" in s or "foundationone" in s or "f1cdx" in s:
            return "Foundation"
        if v in ("Foundation", "Tempus"):
            return v
        return "Foundation"
    # Flat Therapy Fit v4 / TumorContext fields (optional when report_json present)
    somatic_mutations: Optional[List[Dict[str, Any]]] = Field(
        None, description="[{gene, hgvs_p, chrom, pos, ref, alt, vaf, consequence}, ...]"
    )
    copy_number_alterations: Optional[Any] = Field(
        None, description="CNA list or flag map (CCNE1_amp, ERBB2_amp, del_17p, ...)"
    )
    tmb: Optional[float] = Field(None, ge=0.0)
    msi_status: Optional[Literal["MSI-H", "MSS"]] = None
    hrd_score: Optional[float] = Field(None, ge=0.0, le=100.0)
    expression_data: Optional[Dict[str, Any]] = None
    ca125_history: Optional[List[Any]] = None


class IngestNGSResponse(BaseModel):
    """Response from NGS report ingestion"""
    tumor_context: TumorContext
    provenance: Dict[str, Any] = Field(
        default_factory=lambda: {
            "source": None,
            "report_hash": None,
            "parsed_at": None,
            "parser_version": "v1.0",
            "confidence_version": "v1.0"
        }
    )
    therapy_fit_v4_payload: Optional[Dict[str, Any]] = Field(
        None, description="Canonical tumor_context dict ready for Therapy Fit v4"
    )



