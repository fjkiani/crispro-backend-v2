"""
Care Planning Router - Resistance Playbook, Monitoring, PGx

Endpoints for durable control strategy (Section 17 of ayesha_plan.mdc):
1. /api/care/resistance_playbook - Predict resistance and recommend strategies
2. /api/care/monitoring_plan - Generate MRD/imaging cadence (future)
3. /api/care/pharmacogene_detect - Detect PGx flags (future)
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional
import logging

from api.services.disease_normalization import validate_disease_type as validate_and_normalize_disease

from api.services.resistance_playbook_service import get_resistance_playbook_service

router = APIRouter(prefix="/api/care", tags=["care"])
logger = logging.getLogger(__name__)


# ============================================================================
# REQUEST/RESPONSE SCHEMAS
# ============================================================================

class ResistancePlaybookRequest(BaseModel):
    """Request for resistance playbook generation."""
    tumor_context: Dict[str, Any] = Field(
        ...,
        description="Tumor genomic context (somatic_mutations, CNAs, HRD, TMB, MSI)"
    )
    treatment_history: Dict[str, Any] = Field(
        ...,
        description="Treatment history (prior_therapies, platinum_response, current_line)"
    )
    pathway_disruption: Optional[Dict[str, Any]] = Field(
        None,
        description="Pathway burden scores (optional)"
    )
    sae_features: Optional[List[Dict[str, Any]]] = Field(
        None,
        description="SAE feature bundle (optional)"
    )
    insights: Optional[Dict[str, Any]] = Field(
        None,
        description="Insights bundle (Functionality, Chromatin, Essentiality, Regulatory)"
    )




class ResistancePlaybookRequestV2(ResistancePlaybookRequest):
    """V2 request: includes explicit disease for validation (no risky defaults)."""
    disease: str = Field(..., description="Canonical disease id (e.g., ovarian_cancer_hgs, multiple_myeloma)")
class ResistanceRiskResponse(BaseModel):
    """A detected resistance mechanism."""
    type: str
    confidence: float
    evidence: str
    triggers: List[str]
    source: str


class ComboStrategyResponse(BaseModel):
    """A recommended combination therapy."""
    drugs: List[str]
    moa: str
    indication: str
    evidence_tier: str
    trials: List[str]
    rank_score: float
    triggers: List[str]
    rationale: str


class NextLineSwitchResponse(BaseModel):
    """A recommended next-line switch."""
    drug: str
    drug_class: str
    indication: str
    evidence_tier: str
    trials: List[str]
    rank_score: float
    rationale: str


class ResistancePlaybookResponse(BaseModel):
    """Complete resistance playbook output."""
    risks: List[ResistanceRiskResponse]
    combo_strategies: List[ComboStrategyResponse]
    next_line_switches: List[NextLineSwitchResponse]
    trial_keywords: List[str]
    provenance: Dict[str, Any]




class ResistancePlaybookResponseV2(ResistancePlaybookResponse):
    """V2 response: adds disease + normalization metadata."""
    disease: str
    disease_is_valid: bool
    disease_original: str
# ============================================================================
# ENDPOINTS
# ============================================================================

@router.post("/resistance_playbook_v2", response_model=ResistancePlaybookResponseV2)
async def create_resistance_playbook_v2(request: ResistancePlaybookRequestV2):
    """
    V2: Generate resistance playbook with explicit disease validation.

    - If disease is unknown/unsupported: return 422 (no risky defaults).
    - Otherwise behaves like v1.
    """
    is_valid, normalized = validate_and_normalize_disease(request.disease)
    if not is_valid:
        raise HTTPException(status_code=422, detail=f"Unsupported disease: {request.disease}")
    # delegate to v1 logic (keep single implementation)
    payload = request.model_dump()
    payload.pop("disease", None)
    result = await create_resistance_playbook(ResistancePlaybookRequest(**payload))
    return ResistancePlaybookResponseV2(**result.model_dump(), disease=normalized, disease_is_valid=True, disease_original=request.disease)


@router.post("/resistance_playbook", response_model=ResistancePlaybookResponse)
async def create_resistance_playbook(request: ResistancePlaybookRequest):
    """
    Legacy endpoint (kept for compatibility).

    NOTE: This endpoint previously referenced non-existent symbols. It is now implemented
    as a thin wrapper around `ResistancePlaybookService.get_next_line_options()`.
    """
    try:
        tumor_context = request.tumor_context or {}
        
        # 1. Somatic Mutations
        mutations = tumor_context.get('somatic_mutations') or []
        detected_genes = {(m.get('gene') or '').upper() for m in mutations if m.get('gene')}
        
        # 2. Germline Variants (Critical for MBD4)
        germline = tumor_context.get('germline_variants') or []
        for g in germline:
            if g.get('gene'):
                detected_genes.add(g.get('gene').upper())
                
        # 3. Biomarker Inference (Inference as Weapon)
        biomarkers = tumor_context.get('biomarkers') or {}
        if biomarkers.get('p53_status') == 'MUTANT_TYPE':
            detected_genes.add('TP53')
            
        detected_genes = sorted(detected_genes)

        # Default disease routing for legacy endpoint: ovarian (caller should use v2 with explicit disease)
        svc = get_resistance_playbook_service()
        result = await svc.get_next_line_options(
            disease='ovarian',
            detected_resistance=detected_genes,
            current_regimen=None,
            current_drug_class=None,
            treatment_line=1,
            prior_therapies=None,
            cytogenetics=None,
            patient_id=None
        )

        # RES-PLAYBOOK-P0-001: Map PlaybookResult fields to response (was hardcoded empty lists)
        next_line_switches = [
            NextLineSwitchResponse(
                drug=alt.drug,
                drug_class=alt.drug_class,
                indication=alt.rationale,
                evidence_tier=alt.evidence_level.value if hasattr(alt.evidence_level, 'value') else str(alt.evidence_level),
                trials=[],
                rank_score=float(10 - alt.priority) / 10.0,
                rationale=alt.rationale,
            )
            for alt in sorted(result.alternatives, key=lambda a: a.priority)
        ]
        trial_keywords = result.escalation_triggers or []

        return ResistancePlaybookResponse(
            risks=[],
            combo_strategies=[],
            next_line_switches=next_line_switches,
            trial_keywords=trial_keywords,
            provenance={
                **(result.provenance or {}),
                'status': 'service_backed_legacy_upgraded',
                'detected_genes': detected_genes,
                'note': 'Actionable fields now populated from PlaybookResult.alternatives',
            }
        )

    except Exception as e:
        logger.error(f"Resistance playbook generation failed: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Resistance playbook generation failed: {str(e)}")


@router.post("/monitoring_plan")
async def create_monitoring_plan(request: Dict[str, Any]):
    """
    Generate longitudinal biomarker & MRD monitoring plan using CA-125 KELIM kinetics
    and universal tumor-marker kinetics contract.
    """
    from api.services.ca125_intelligence import get_ca125_service
    from api.services.tumor_marker_kinetics.serializer import serialize_axis_contract

    ca125_svc = get_ca125_service()
    ca125_value = request.get("ca125_value")
    ca125_series = request.get("ca125_series") or request.get("ca125_history") or []
    treatment_ongoing = bool(request.get("treatment_ongoing", True))

    ca125_analysis = None
    if ca125_value is not None or ca125_series:
        val = float(ca125_value) if ca125_value is not None else float(ca125_series[-1].get("value", 0.0))
        ca125_analysis = ca125_svc.analyze_ca125(
            current_value=val,
            baseline_value=request.get("baseline_value"),
            cycle=request.get("cycle"),
            treatment_ongoing=treatment_ongoing,
            ca125_series=ca125_series if ca125_series else None,
            chemo_dates=request.get("chemo_dates"),
            histotype=request.get("histotype", "HGSOC"),
        )

    return {
        "status": "operational",
        "ca125_monitoring": ca125_analysis,
        "tumor_marker_kinetics_contract": serialize_axis_contract(),
        "mrd_cadence": {
            "assay": "ctDNA / Guardant360 or Signatera (RUO)",
            "frequency": "every_3_weeks_on_therapy",
            "prognostic_only": True,
        },
        "provenance": {
            "service": "CA125IntelligenceService + TumorMarkerKinetics",
            "ruo": True,
        },
    }


@router.post("/pharmacogene_detect")
async def detect_pharmacogenes(request: Dict[str, Any]):
    """
    Detect actionable pharmacogene variants and screen candidate drugs via PGxScreeningService
    and DosingGuidanceService.
    """
    from api.services.pgx_screening_service import get_pgx_screening_service

    pgx_svc = get_pgx_screening_service()
    germline_variants = request.get("germline_variants") or request.get("variants") or []
    raw_drugs = request.get("drugs") or ["5-fluorouracil", "capecitabine", "irinotecan", "carboplatin", "olaparib"]
    drugs = [d if isinstance(d, dict) else {"name": str(d)} for d in raw_drugs]
    screening = await pgx_svc.screen_drugs(
        drugs=drugs,
        germline_variants=germline_variants,
        treatment_line=request.get("treatment_line"),
        prior_therapies=request.get("prior_therapies"),
        disease=request.get("disease"),
    )
    return {
        "status": "operational",
        "germline_variants_supplied": len(germline_variants),
        "drugs_screened": list(screening.keys()),
        "pgx_results": screening,
        "provenance": {
            "service": "PGxScreeningService + DosingGuidanceService (CPIC)",
            "ruo": True,
        },
    }


@router.get("/health")
async def health_check():
    """Health check for care planning endpoints."""
    return {
        "status": "healthy",
        "service": "care_planning",
        "endpoints": {
            "resistance_playbook": "operational",
            "monitoring_plan": "operational",
            "pharmacogene_detect": "operational"
        },
        "version": "1.1"
    }



