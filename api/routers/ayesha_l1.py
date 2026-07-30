"""
Ayesha L1 Therapy Fit - Production Endpoint

Returns validated S/P/E scores for L1 data (germline + IHC only).
Enforces L1 contract: no top drug if insufficient evidence.

Manager feedback addressed:
- Pydantic request/response models
- Dependency injection for services
- Concurrent orchestrator + SL execution
- L1 contract enforcement (NO_ACTIONABLE_EVIDENCE if gates not met)
- Gate provenance per drug
- Structured error handling
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional, Literal, Set, Tuple
from datetime import datetime
import logging
import asyncio
import os

from ..orchestrator_runtime import get_self_service_api_base

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ayesha", tags=["ayesha"])


# ============================================================================
# REQUEST MODELS
# ============================================================================

class MutationInput(BaseModel):
    """Single mutation input"""
    gene: str
    # L1 reality: HGVS and coords may be missing (IHC-only, germline report-only).
    hgvs_p: Optional[str] = None
    hgvs_c: Optional[str] = None
    chrom: Optional[str] = None
    pos: Optional[int] = None
    ref: Optional[str] = None
    alt: Optional[str] = None
    consequence: Optional[str] = None
    zygosity: Optional[str] = None
    classification: Optional[str] = None
    inheritance: Optional[Literal["germline", "somatic"]] = None


class TumorContextInput(BaseModel):
    """Tumor context for L1 (IHC biomarkers only)"""
    disease: str
    subtype: Optional[str] = None
    stage: Optional[str] = None
    biomarkers: Dict[str, Any] = Field(default_factory=dict)


class L1TherapyFitRequest(BaseModel):
    """L1 Therapy Fit Request - Explicit inputs"""
    patient_id: str = Field(description="Patient identifier")
    mutations: List[MutationInput] = Field(description="Germline + somatic mutations")
    tumor_context: TumorContextInput = Field(description="Tumor context (IHC only for L1)")
    drugs: Optional[List[str]] = Field(default=None, description="Drugs to analyze (optional)")
    drug_scope: Literal["requested_only", "requested_plus_related", "auto_expand"] = Field(
        default="requested_plus_related",
        description=(
            "Drug selection policy. "
            "requested_only: analyze only request.drugs (or defaults if request.drugs omitted). "
            "requested_plus_related: request.drugs (+SL/pathway-derived). "
            "auto_expand: request.drugs + defaults + SL/pathway-derived."
        ),
    )


# ============================================================================
# RESPONSE MODELS
# ============================================================================

class DrugGateProvenance(BaseModel):
    """Evidence gate provenance for a single drug"""
    meets_evidence_gate: bool = Field(description="Whether drug meets minimum evidence threshold")
    # IMPORTANT:
    # - Efficacy orchestrator tier values: supported|consider|insufficient
    # - SL tier values: I|II|III|Research|Computational
    # Do not mix systems in a single field; expose both system + raw value (+ normalized for FE determinism).
    evidence_tier_system: Literal["efficacy", "sl", "unknown"] = Field(
        default="unknown",
        description="Which tier system produced evidence_tier_value",
    )
    evidence_tier_value: Optional[str] = Field(
        default=None,
        description="Raw tier value emitted by the upstream system",
    )
    normalized_evidence_tier: Optional[Literal["SUPPORTED", "CONSIDER", "INSUFFICIENT", "COMPUTATIONAL"]] = Field(
        default=None,
        description="Normalized tier for deterministic FE comparisons",
    )
    display_status: Literal["unlocked", "locked_preview", "not_evaluated"] = Field(
        default="locked_preview",
        description='UI-friendly status derived from locked + NOT_IN_PANEL ("not_evaluated")',
    )
    citations_count: int = Field(default=0, description="Number of supporting citations")
    gate_reasons: List[str] = Field(default_factory=list, description="Reasons for gate decision")
    # Locked preview UX (L1/L2/L3 unlocking)
    locked: bool = Field(default=True, description="True if this drug is locked (preview-only) under L1 constraints")
    lock_reasons: List[str] = Field(default_factory=list, description="Machine-readable reasons this is locked")
    unlock_requirements: List[str] = Field(default_factory=list, description="What additional data/evidence unlocks this")
    source_tags: List[str] = Field(default_factory=list, description="Where this drug came from (requested/default/sl/pathway_map)")


class DrugRecommendation(BaseModel):
    """Single drug recommendation with L1 contract"""
    name: str
    confidence: float = Field(ge=0.0, le=1.0, description="Overall confidence score")
    efficacy_score: Optional[float] = Field(default=None, description="Efficacy score")
    
    # S/P/E breakdown
    sequence_score: Optional[float] = None
    pathway_score: Optional[float] = None
    evidence_score: Optional[float] = None
    
    # Gate provenance
    gate_provenance: DrugGateProvenance
    
    # Badges/flags
    badges: List[str] = Field(default_factory=list)
    
    # Rationale
    rationale: List[Dict[str, Any]] = Field(default_factory=list)


class SLDetectionResult(BaseModel):
    """Synthetic lethality detection result"""
    detected: bool
    suggested_therapy: Optional[str] = None
    genes_detected: List[str] = Field(default_factory=list)
    pathway_disruption: Dict[str, float] = Field(default_factory=dict)
    
    # Evidence provenance for SL
    sl_evidence_tier: Optional[str] = None
    sl_citations_count: int = 0
    sl_mechanism: Optional[str] = None


class DataCompleteness(BaseModel):
    """Data completeness for L1"""
    germline: bool = True
    somatic_ihc: bool = True
    ngs: bool = False
    hrd_score: bool = False
    expression: bool = False
    labs: bool = False


class L1TherapyFitResponse(BaseModel):
    """L1 Therapy Fit Response - Strongly typed"""
    level: Literal["L1"] = "L1"
    patient_id: str
    analysis_type: Literal["actual_data"] = "actual_data"
    
    # Data completeness
    data_completeness: DataCompleteness
    
    # Recommendation status
    recommendation_status: Literal["ACTIONABLE_EVIDENCE", "NO_ACTIONABLE_EVIDENCE"]
    
    # Drugs:
    # - We ALWAYS return the analyzed list (unlocked + locked previews), even when recommendation_status=NO_ACTIONABLE_EVIDENCE.
    # - UI should treat locked=true as preview-only and show unlock_requirements.
    drugs: List[DrugRecommendation]
    
    # Top drug (only if ACTIONABLE_EVIDENCE)
    top_drug: Optional[str] = None
    
    # SL detection
    sl_detection: Optional[SLDetectionResult] = None
    
    # Provenance
    provenance: Dict[str, Any]
    
    # Timestamp
    timestamp: datetime = Field(default_factory=datetime.utcnow)


# ============================================================================
# DEPENDENCY INJECTION
# ============================================================================

async def get_efficacy_orchestrator():
    """Dependency: EfficacyOrchestrator instance"""
    from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
    return EfficacyOrchestrator()


def _normalize_drug_token(s: str) -> str:
    return str(s or "").strip().lower()


def _drug_name_from_panel_token(token: str) -> str:
    # For display, keep original token if it already looks like a proper name;
    # otherwise capitalize simple tokens (e.g., "olaparib" -> "Olaparib").
    t = str(token or "").strip()
    if not t:
        return t
    if t[:1].isupper():
        return t
    return t.capitalize()


def _merge_unique_preserve_order(items: List[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for x in items:
        k = _normalize_drug_token(x)
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(x)
    return out


def _build_unlock_requirements(lock_reasons: List[str]) -> List[str]:
    reqs: List[str] = []
    if "NOT_IN_PANEL" in lock_reasons:
        reqs.append("Expand/enable the disease drug panel (or add a panel_id) to evaluate this drug")
    if "MISSING_CITATIONS" in lock_reasons:
        reqs.append("Provide PMIDs for clinical evidence (or enable evidence providers)")
    if "EVO2_NOT_USED" in lock_reasons or "MISSING_VARIANT_COORDS" in lock_reasons:
        reqs.append("Provide tumor NGS coords (chrom/pos/ref/alt) so Evo2 can be run")
    return _merge_unique_preserve_order(reqs)

def _normalize_evidence_tier(system: str, value: Optional[str]) -> Optional[str]:
    v = str(value or "").strip()
    if not v:
        return None
    vl = v.lower()
    if system == "efficacy":
        if vl == "supported":
            return "SUPPORTED"
        if vl == "consider":
            return "CONSIDER"
        if vl == "insufficient":
            return "INSUFFICIENT"
        if vl == "computational":
            return "COMPUTATIONAL"
        return None
    if system == "sl":
        # SL tiers can be normalized for FE comparisons if needed.
        # "Computational" is explicitly a lock/cap tier.
        if vl == "computational":
            return "COMPUTATIONAL"
        if vl in {"i", "ii"}:
            return "SUPPORTED"
        if vl in {"iii", "research"}:
            return "CONSIDER"
        return None
    return None


async def _run_sl_agent(disease: str, mutations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Run SL agent directly (no HTTP) and return JSON-like dict.
    NOTE: SL is annotate-only in L1; do not let it change actionability.
    """
    from api.services.synthetic_lethality import (
        DepMapDataUnavailableError,
        SyntheticLethalityAgent,
    )
    from api.services.synthetic_lethality.models import SyntheticLethalityRequest, MutationInput as SLMutationInput, SLOptions

    sl_mutations = [
        SLMutationInput(
            gene=(m.get("gene") or ""),
            hgvs_p=m.get("hgvs_p"),
            hgvs_c=m.get("hgvs_c"),
            consequence=m.get("consequence"),
            chrom=m.get("chrom"),
            pos=m.get("pos"),
            ref=m.get("ref"),
            alt=m.get("alt"),
        )
        for m in (mutations or [])
    ]
    req = SyntheticLethalityRequest(
        disease=disease or "ovarian_cancer",
        mutations=sl_mutations,
        options=SLOptions(model_id="evo2_7b", include_explanations=False, explanation_audience="clinician"),
    )
    _sl_api_base = get_self_service_api_base()
    agent = SyntheticLethalityAgent(api_base=_sl_api_base)
    try:
        res = await agent.analyze(req)
    except DepMapDataUnavailableError as e:
        return {
            "synthetic_lethality_detected": False,
            "double_hit_description": None,
            "broken_pathways": [],
            "essential_pathways": [],
            "recommended_drugs": [],
            "suggested_therapy": None,
            "evo2_used": False,
            "provenance": {
                "status": "data_not_hydrated",
                "code": getattr(e, "code", "data_not_hydrated"),
                "message": str(e),
            },
            "sl_lane_skipped": True,
        }

    # Minimal canonical dict for consumption
    return {
        "synthetic_lethality_detected": bool(res.synthetic_lethality_detected),
        "double_hit_description": res.double_hit_description,
        "broken_pathways": [
            {
                "pathway_id": p.pathway_id,
                "pathway_name": p.pathway_name,
                "status": p.status.value,
                "genes_affected": p.genes_affected,
                "disruption_score": p.disruption_score,
                "description": p.description,
            }
            for p in (res.broken_pathways or [])
        ],
        "essential_pathways": [
            {
                "pathway_id": p.pathway_id,
                "pathway_name": p.pathway_name,
                "status": p.status.value,
                "description": p.description,
            }
            for p in (res.essential_pathways or [])
        ],
        "recommended_drugs": [
            {
                "drug_name": d.drug_name,
                "drug_class": d.drug_class,
                "target_pathway": d.target_pathway,
                "confidence": d.confidence,
                "evidence_tier": d.evidence_tier,
                "rationale": d.rationale,
            }
            for d in (res.recommended_drugs or [])
        ],
        "suggested_therapy": res.suggested_therapy,
        "evo2_used": bool(res.evo2_used),
        "provenance": res.provenance or {},
    }


# ============================================================================
# L1 ENDPOINT
# ============================================================================

@router.post("/therapy-fit/l1", response_model=L1TherapyFitResponse)
async def get_l1_therapy_fit(
    request: L1TherapyFitRequest,
    orchestrator: Any = Depends(get_efficacy_orchestrator),
):
    """
    Get L1 therapy fit with validated S/P/E scores.
    
    L1 Contract:
    - Uses germline + IHC biomarkers only (no NGS, HRD, expression)
    - Returns NO_ACTIONABLE_EVIDENCE if no drug meets evidence gates
    - Includes gate provenance per drug
    - Concurrent orchestrator + SL execution
    """
    
    try:
        # Prepare mutations for services
        # Pydantic v2 compatibility: prefer model_dump()
        mutations = [m.model_dump() for m in request.mutations]
        tumor_context = request.tumor_context.model_dump()
        
        # Default L1 list (minimum set when request.drugs not provided)
        default_l1_drugs = [
            "olaparib",
            "niraparib",
            "pembrolizumab",
            "bevacizumab",
            "carboplatin"
        ]
        
        disease = tumor_context.get("disease", "ovarian_cancer")

        # Run SL annotate lane (no effect on actionability in L1)
        sl_task = _run_sl_agent(disease=disease, mutations=mutations)

        # Efficacy prediction (explicitly disable SL boosting inside efficacy for L1)
        from api.services.efficacy_orchestrator.models import EfficacyRequest
        eff_req = EfficacyRequest(
            mutations=mutations,
            disease=disease,
            model_id="evo2_1b",
            options={
                # Always return full computed set, even if low confidence (we will lock via gate_provenance).
                "include_low_confidence": True,
                # L1 rule: SL annotate-only; do NOT apply SL boosts inside efficacy scoring.
                "include_synthetic_lethality": False,
                # Keep full S/P/E in RUO mode
                "include_evidence": True,
                "include_insights": True,
                "fast": False,
            },
            germline_status="unknown",
            tumor_context=tumor_context,
        )

        efficacy_task = orchestrator.predict(eff_req)

        efficacy_resp, sl_result = await asyncio.gather(efficacy_task, sl_task)
        efficacy_result: Dict[str, Any] = {
            "drugs": efficacy_resp.drugs or [],
            "evidence_tier": efficacy_resp.evidence_tier,
            "provenance": efficacy_resp.provenance or {},
            "run_signature": getattr(efficacy_resp, "run_signature", None),
        }

        # Build SL-derived drug candidates and pathway-map expansion
        from api.services.synthetic_lethality.constants import PATHWAY_DRUG_MAP
        sl_drug_names = [
            d.get("drug_name") for d in (sl_result.get("recommended_drugs") or []) if d.get("drug_name")
        ]
        # Index SL recs by normalized drug name so we can surface SL tiers for not-evaluated drugs.
        sl_by_name: Dict[str, Dict[str, Any]] = {}
        for rec in (sl_result.get("recommended_drugs") or []):
            nm = _normalize_drug_token(rec.get("drug_name"))
            if nm:
                sl_by_name[nm] = rec
        sl_pathway_ids = [
            p.get("pathway_id") for p in (sl_result.get("essential_pathways") or []) if p.get("pathway_id")
        ]
        pathway_expanded_tokens: List[str] = []
        for pid in sl_pathway_ids:
            for tok in (PATHWAY_DRUG_MAP.get(pid) or []):
                pathway_expanded_tokens.append(tok)

        requested_drugs = request.drugs or []

        # Drug scope policy
        if request.drug_scope == "requested_only":
            base = requested_drugs if requested_drugs else default_l1_drugs
            drugs_to_analyze = list(base)
        elif request.drug_scope == "auto_expand":
            drugs_to_analyze = list(requested_drugs) + list(default_l1_drugs) + list(sl_drug_names) + list(pathway_expanded_tokens)
        else:
            # requested_plus_related (default): minimum = request.drugs if provided else defaults,
            # plus SL/pathway-derived candidates.
            base = requested_drugs if requested_drugs else default_l1_drugs
            drugs_to_analyze = list(base) + list(sl_drug_names) + list(pathway_expanded_tokens)

        drugs_to_analyze = _merge_unique_preserve_order(drugs_to_analyze)
        
        # Transform drugs to L1 contract
        drug_recommendations = []

        # Index efficacy results by normalized name
        efficacy_by_name: Dict[str, Dict[str, Any]] = {}
        for d in (efficacy_result.get("drugs") or []):
            nm = _normalize_drug_token(d.get("name") or d.get("drug_name"))
            if nm:
                efficacy_by_name[nm] = d

        # Global context for lock reasons
        coords_available = any(
            bool(m.get("chrom") and m.get("pos") and m.get("ref") and m.get("alt"))
            for m in (mutations or [])
        )
        evidence_enabled = bool(((efficacy_result.get("provenance") or {}).get("flags") or {}).get("evidence_enabled", True))

        actionable_count = 0
        unlocked_drugs: List[DrugRecommendation] = []
        locked_drugs: List[DrugRecommendation] = []
        
        for token in drugs_to_analyze:
            key = _normalize_drug_token(token)
            src_tags: List[str] = []
            if any(_normalize_drug_token(x) == key for x in (requested_drugs or [])):
                src_tags.append("requested")
            if any(_normalize_drug_token(x) == key for x in (default_l1_drugs or [])):
                src_tags.append("default_l1")
            if any(_normalize_drug_token(x) == key for x in (sl_drug_names or [])):
                src_tags.append("sl_suggested")
            if any(_normalize_drug_token(x) == key for x in (pathway_expanded_tokens or [])):
                src_tags.append("pathway_map_expand")

            d = efficacy_by_name.get(key)
            sl_rec = sl_by_name.get(key)
            if d is None:
                # Not present in panel output — return locked placeholder
                # If SL recommended this drug, expose SL tier rather than inventing an efficacy tier.
                if sl_rec is not None:
                    evidence_tier_system = "sl"
                    evidence_tier_value = sl_rec.get("evidence_tier") or "Computational"
                else:
                    evidence_tier_system = "efficacy"
                    evidence_tier_value = "insufficient"
                citations_count = 0
                confidence = 0.0
                meets_gate = False
                badges = []
                rationale = [{"type": "locked_preview", "message": "Drug not present in panel output for this disease/panel_id"}]
                lock_reasons = ["NOT_IN_PANEL"]
            else:
                evidence_tier_system = "efficacy"
                evidence_tier_value = d.get("evidence_tier", "insufficient")
                citations_count = int(d.get("citations_count", 0) or 0)
                confidence = float(d.get("confidence", 0.0) or 0.0)
                meets_gate = bool(d.get("meets_evidence_gate", False))
                badges = d.get("badges", []) or []
                rationale = d.get("rationale", []) or []

                lock_reasons = []
                # Evidence gating: missing citations only matters when evidence is enabled.
                if evidence_enabled and citations_count == 0:
                    lock_reasons.append("MISSING_CITATIONS")
                # Coordinates are an unlock requirement only if no allele-complete variants exist (common in L1).
                if not coords_available:
                    lock_reasons.append("MISSING_VARIANT_COORDS")

            normalized_tier = _normalize_evidence_tier(evidence_tier_system, evidence_tier_value)

            # Canonical L1 lock rule:
            # - "Computational" is always locked (policy cap)
            # - Otherwise locked if efficacy evidence gate did not pass
            is_computational = (normalized_tier == "COMPUTATIONAL")
            locked = bool(is_computational) or (not bool(meets_gate))
            if is_computational:
                lock_reasons.append("COMPUTATIONAL_POLICY_LOCK")
            if not meets_gate:
                lock_reasons.append("INSUFFICIENT_EVIDENCE_GATE")
            # UI-friendly status
            if "NOT_IN_PANEL" in lock_reasons:
                display_status = "not_evaluated"
            elif locked:
                display_status = "locked_preview"
            else:
                display_status = "unlocked"

            gate_reasons: List[str] = []
            if meets_gate:
                gate_reasons.append("Meets efficacy evidence gate")
            else:
                gate_reasons.append("Does not meet efficacy evidence gate")
            if is_computational:
                gate_reasons.append('Tier "Computational" is locked by policy in L1')

            unlock_requirements = _build_unlock_requirements(lock_reasons)
            
            drug_rec = DrugRecommendation(
                name=(d.get("name") if d else _drug_name_from_panel_token(token)) or "Unknown",
                confidence=confidence,
                efficacy_score=(d.get("efficacy_score") if d else None),
                sequence_score=(d.get("sequence_score") if d else None),
                pathway_score=(d.get("pathway_score") if d else None),
                evidence_score=((d.get("evidence_strength") or d.get("evidence_score")) if d else None),
                gate_provenance=DrugGateProvenance(
                    meets_evidence_gate=bool(meets_gate) and not bool(is_computational),
                    evidence_tier_system=evidence_tier_system,
                    evidence_tier_value=str(evidence_tier_value) if evidence_tier_value is not None else None,
                    normalized_evidence_tier=normalized_tier,  # type: ignore[arg-type]
                    display_status=display_status,
                    citations_count=citations_count,
                    gate_reasons=gate_reasons,
                    locked=bool(locked),
                    lock_reasons=_merge_unique_preserve_order(lock_reasons),
                    unlock_requirements=unlock_requirements,
                    source_tags=_merge_unique_preserve_order(src_tags),
                ),
                badges=badges,
                rationale=rationale,
            )

            if not drug_rec.gate_provenance.locked:
                unlocked_drugs.append(drug_rec)
                actionable_count += 1
            else:
                locked_drugs.append(drug_rec)
        
        # Sorting: unlocked first; then locked by confidence, then by unlockability (#requirements ascending)
        unlocked_drugs.sort(key=lambda d: d.confidence, reverse=True)
        locked_drugs.sort(key=lambda d: (-(d.confidence or 0.0), len(d.gate_provenance.unlock_requirements or [])))
        drug_recommendations = unlocked_drugs + locked_drugs
        
        # Determine recommendation status
        recommendation_status = "ACTIONABLE_EVIDENCE" if actionable_count > 0 else "NO_ACTIONABLE_EVIDENCE"
        
        # Top drug only if actionable
        top_drug = unlocked_drugs[0].name if unlocked_drugs else None
        
        # SL detection result
        sl_detection = None
        if sl_result.get("synthetic_lethality_detected"):
            # Derive genes_detected from broken pathways genes_affected
            genes_detected: List[str] = []
            for p in (sl_result.get("broken_pathways") or []):
                genes_detected.extend(p.get("genes_affected") or [])
            genes_detected = _merge_unique_preserve_order([g for g in genes_detected if g])
            # Derive pathway disruption from broken pathways disruption_score
            pathway_disruption = {}
            for p in (sl_result.get("broken_pathways") or []):
                pid = p.get("pathway_id")
                if pid:
                    pathway_disruption[pid] = float(p.get("disruption_score", 0.0) or 0.0)

            sl_detection = SLDetectionResult(
                detected=True,
                suggested_therapy=sl_result.get("suggested_therapy"),
                genes_detected=genes_detected,
                pathway_disruption=pathway_disruption,
                # Respect SL agent's own tiering (do NOT re-derive from evo2_used here).
                # Use the "worst-case" (most conservative) tier among recommended drugs if present.
                sl_evidence_tier=(lambda recs: (
                    "Computational"
                    if any(str((r or {}).get("evidence_tier") or "").strip().lower() == "computational" for r in recs)
                    else (recs[0].get("evidence_tier") if recs else None)
                ))(sl_result.get("recommended_drugs") or []),
                sl_citations_count=0,
                sl_mechanism=sl_result.get("double_hit_description") or "synthetic_lethality_dependency"
            )
        
        # Build response
        return L1TherapyFitResponse(
            patient_id=request.patient_id,
            data_completeness=DataCompleteness(),
            recommendation_status=recommendation_status,
            drugs=drug_recommendations,
            top_drug=top_drug,
            sl_detection=sl_detection,
            provenance={
                "method": "ayesha_l1_therapy_fit_v1",
                "efficacy_tier_values": ["supported", "consider", "insufficient"],
                "sl_tier_values": ["I", "II", "III", "Research", "Computational"],
                "data_source": "germline + IHC biomarkers",
                "timestamp": datetime.utcnow().isoformat(),
                "drug_scope": request.drug_scope,
                "drugs_requested": [d for d in (request.drugs or [])],
                "drugs_analyzed": len(drug_recommendations),
                "drugs_actionable": actionable_count,
                "sl_annotate_only": True,
                "sl_provenance": sl_result.get("provenance", {}),
                "efficacy_provenance": efficacy_result.get("provenance", {}),
            }
        )
        
    except Exception as e:
        logger.error(f"L1 therapy fit analysis failed for patient {request.patient_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={
                "error": "L1_ANALYSIS_FAILED",
                "message": str(e),
                "patient_id": request.patient_id
            }
        )
