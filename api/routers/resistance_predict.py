"""
Resistance Prediction Router - Disease-Agnostic API (restoreable module)

Endpoint: POST /api/resistance/predict

Note:
- This router is intentionally separated from `api/routers/resistance.py`, which currently
  also hosts the Ayesha-facing simulation endpoint (`/api/ayesha/resistance/simulate`).
- Keeping them separate prevents accidental overwrites when iterating on the simulation UX.
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
import logging

from api.services.disease_normalization import validate_disease_type as validate_and_normalize_disease
from api.services.resistance_evidence_tiers import map_resistance_evidence_to_manager_tier
from api.contracts.resistance_contract import ResistanceContract
from api.contracts.resistance_builders import contract_from_playbook_result

from api.services.resistance_prophet_service import get_resistance_prophet_service
from api.services.resistance_prophet.research import shadow as research_shadow
from api.services.resistance_playbook_service import get_resistance_playbook_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/resistance", tags=["Resistance Prediction"])


class MutationInput(BaseModel):
    """Single mutation input"""

    gene: str = Field(..., description="Gene symbol (e.g., 'DIS3', 'TP53', 'NF1')")
    hgvs_p: Optional[str] = Field(None, description="Protein change (e.g., 'p.R175H')")
    hgvs_c: Optional[str] = Field(None, description="Coding change")
    consequence: Optional[str] = Field(None, description="Variant consequence")
    vaf: Optional[float] = Field(None, description="Variant allele frequency")


class ResistancePredictRequest(BaseModel):
    """Request for resistance prediction - disease-agnostic"""

    disease: str = Field(..., description="Disease type: 'myeloma', 'ovarian', 'mm', 'ov'")
    mutations: List[MutationInput] = Field(default=[], description="List of patient mutations")

    patient_id: Optional[str] = Field(None, description="Patient identifier")

    current_drug_class: Optional[str] = Field(
        None, description="Current drug class (e.g., 'proteasome_inhibitor', 'platinum')"
    )
    current_regimen: Optional[str] = Field(
        None, description="Current treatment regimen (e.g., 'VRd', 'carboplatin/paclitaxel')"
    )
    treatment_line: int = Field(1, description="Treatment line (1, 2, 3+)")
    prior_therapies: Optional[List[str]] = Field(None, description="List of prior drug classes")

    cytogenetics: Optional[Dict[str, bool]] = Field(
        None,
        description="MM cytogenetics: {'del_17p': True, 't_4_14': False, '1q_gain': True}",
    )

    sae_features: Optional[Dict[str, Any]] = Field(
        None, description="SAE mechanism features for OV pathway analysis"
    )
    baseline_sae_features: Optional[Dict[str, Any]] = Field(
        None, description="Baseline SAE features for comparison"
    )

    # ---- RESEARCH SHADOW INPUTS (RUO) --------------------------------------
    # Consumed only by the research shadow scorers behind ZETA_S3_RESEARCH_ENABLED
    # (disabled by default). They are not read by the clinical heuristic engine,
    # signal aggregation, risk stratification, treatment ranking or routing.
    expression_features: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "RESEARCH ONLY. Track B v3 expression inputs, keys MFAP4, KRAS, CCNE1, "
            "NF1, PTEN. Shadow telemetry only; never affects the returned "
            "probability or recommendations."
        ),
    )
    precomputed_s3: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "RESEARCH ONLY. Provenance-verified precomputed s3_diag copy-number "
            "signature exposure. s3 cannot be computed from a BAM here. Requires "
            "schema_version, value, units, specimen_timing, calculation_method and "
            "source artifact SHA-256; anything else is rejected with a typed status."
        ),
    )


class DrugAlternativeResponse(BaseModel):
    drug: str
    drug_class: str
    rationale: str
    evidence_level: str
    evidence_tier: str
    priority: int
    source_gene: str
    requires: Optional[List[str]] = None


class RegimenChangeResponse(BaseModel):
    from_regimen: str
    to_regimen: str
    rationale: str
    evidence_level: str
    evidence_tier: str


class MonitoringChangesResponse(BaseModel):
    mrd_frequency: Optional[str] = None
    ctdna_targets: Optional[List[str]] = None
    imaging_frequency: Optional[str] = None
    biomarker_frequency: Optional[str] = None
    bone_marrow_frequency: Optional[str] = None


class DownstreamHandoffResponse(BaseModel):
    agent: str
    action: str
    payload: Dict[str, Any]


class SignalResponse(BaseModel):
    signal_type: str
    detected: bool
    probability: float
    confidence: float
    rationale: str


class ResistancePredictResponse(BaseModel):
    patient_id: Optional[str] = None
    disease: str

    risk_level: str
    probability: float
    confidence: float
    urgency: str

    signals_detected: List[SignalResponse]
    signal_count: int

    alternatives: List[DrugAlternativeResponse]
    regimen_changes: List[RegimenChangeResponse]
    monitoring_changes: MonitoringChangesResponse
    escalation_triggers: List[str]

    downstream_handoffs: Dict[str, DownstreamHandoffResponse]

    rationale: List[str]
    recommended_actions: List[Dict[str, Any]]

    provenance: Dict[str, Any]
    warnings: List[str]
    contract: Optional[ResistanceContract] = None

    # ---- RESEARCH SHADOW OUTPUT (RUO, additive) -----------------------------
    # Present only when the ovarian SAE path runs. Absent/None otherwise. When
    # ZETA_S3_RESEARCH_ENABLED is unset the block reports DISABLED_BY_DEFAULT and
    # no research scorer is computed. Nothing in it may be used clinically.
    research_shadow: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "RESEARCH USE ONLY shadow scorer telemetry (Track B v3, S3). "
            "influences_routing is always false. Contains no absolute risk."
        ),
    )
    legacy_compatibility: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "Clearly labeled mirror of the authoritative legacy clinical score, so a "
            "research shadow score can never be mistaken for the operative one."
        ),
    )


@router.post("/predict", response_model=ResistancePredictResponse)
async def predict_resistance(request: ResistancePredictRequest):
    logger.info(
        f"Resistance predict request: disease={request.disease}, mutations={len(request.mutations)}"
    )

    try:
        playbook_service = get_resistance_playbook_service()
        prophet_service = get_resistance_prophet_service()

        mutations_list = [
            {
                "gene": m.gene,
                "hgvs_p": m.hgvs_p,
                "hgvs_c": m.hgvs_c,
                "consequence": m.consequence,
                "vaf": m.vaf,
            }
            for m in request.mutations
        ]

        is_valid, normalized_disease = validate_and_normalize_disease(request.disease)
        if not is_valid:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Unsupported disease: {request.disease}. Supported: "
                    "ovarian_cancer_hgs, multiple_myeloma, melanoma, breast_cancer, colorectal_cancer, "
                    "pancreatic_cancer, lung_cancer, prostate_cancer"
                ),
            )

        # Canonical disease id (returned in contract)
        request.disease = normalized_disease
        playbook_disease = "myeloma" if normalized_disease == "multiple_myeloma" else "ovarian"

        if normalized_disease == "multiple_myeloma":
            prediction = await prophet_service.predict_mm_resistance(
                mutations=mutations_list,
                drug_class=request.current_drug_class,
                treatment_line=request.treatment_line,
                prior_therapies=request.prior_therapies,
                cytogenetics=request.cytogenetics,
            )
        elif normalized_disease == "ovarian_cancer_hgs":
            if request.sae_features:
                treatment_history = [
                    {
                        "drug_class": request.current_drug_class,
                        "regimen": request.current_regimen,
                        "treatment_line": request.treatment_line,
                        "prior_therapies": request.prior_therapies or [],
                    }
                ]
                prediction = await prophet_service.predict_resistance(
                    patient_id=request.patient_id or "anonymous",
                    disease_type=normalized_disease,
                    current_sae_features=request.sae_features,
                    baseline_sae_features=request.baseline_sae_features,
                    treatment_history=treatment_history,
                    current_drug_class=request.current_drug_class or "platinum",
                    mutations=mutations_list,
                    return_object=True,
                    # Research shadow inputs are evaluated separately below and
                    # never merged into clinical heuristic inputs.
                    expression_features=request.expression_features,
                    precomputed_s3=request.precomputed_s3,
                )
            else:
                detected_genes = [m.gene.upper() for m in request.mutations]
                playbook_result = await playbook_service.get_next_line_options(
                    disease=playbook_disease,
                    detected_resistance=detected_genes,
                    current_regimen=request.current_regimen,
                    current_drug_class=request.current_drug_class,
                    treatment_line=request.treatment_line,
                    prior_therapies=request.prior_therapies,
                    patient_id=request.patient_id,
                )
                return _build_ov_simple_response(
                    request=request, detected_genes=detected_genes, playbook_result=playbook_result
                )
        else:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported disease: {request.disease}. Supported: ovarian_cancer_hgs, multiple_myeloma",
            )

        detected_genes: List[str] = []
        for sig in prediction.signals_detected:
            if sig.provenance.get("detected_genes"):
                detected_genes.extend([g["gene"] for g in sig.provenance["detected_genes"]])
            if sig.provenance.get("detected_abnormalities"):
                detected_genes.extend(
                    [a["abnormality"] for a in sig.provenance["detected_abnormalities"]]
                )

        playbook_result = await playbook_service.get_next_line_options(
            disease=playbook_disease,
            detected_resistance=detected_genes,
            current_regimen=request.current_regimen,
            current_drug_class=request.current_drug_class,
            treatment_line=request.treatment_line,
            prior_therapies=request.prior_therapies,
            cytogenetics=request.cytogenetics,
            patient_id=request.patient_id,
        )

        response = ResistancePredictResponse(
            patient_id=request.patient_id,
            disease=playbook_disease,
            risk_level=prediction.risk_level.value,
            probability=prediction.probability,
            confidence=prediction.confidence,
            urgency=prediction.urgency.value,
            signals_detected=[
                SignalResponse(
                    signal_type=sig.signal_type.value,
                    detected=sig.detected,
                    probability=sig.probability,
                    confidence=sig.confidence,
                    rationale=sig.rationale,
                )
                for sig in prediction.signals_detected
            ],
            signal_count=prediction.signal_count,
            alternatives=[
                DrugAlternativeResponse(
                    drug=alt.drug,
                    drug_class=alt.drug_class,
                    rationale=alt.rationale,
                    evidence_level=alt.evidence_level.value
                    if hasattr(alt.evidence_level, "value")
                    else str(alt.evidence_level),
                    evidence_tier=map_resistance_evidence_to_manager_tier(alt.evidence_level).value,
                    priority=alt.priority,
                    source_gene=alt.source_gene,
                    requires=alt.requires,
                )
                for alt in playbook_result.alternatives
            ],
            regimen_changes=[
                RegimenChangeResponse(
                    from_regimen=rc.from_regimen,
                    to_regimen=rc.to_regimen,
                    rationale=rc.rationale,
                    evidence_level=rc.evidence_level.value
                    if hasattr(rc.evidence_level, "value")
                    else str(rc.evidence_level),
                    evidence_tier=map_resistance_evidence_to_manager_tier(rc.evidence_level).value,
                )
                for rc in playbook_result.regimen_changes
            ],
            monitoring_changes=MonitoringChangesResponse(
                mrd_frequency=playbook_result.monitoring_changes.mrd_frequency,
                ctdna_targets=playbook_result.monitoring_changes.ctdna_targets,
                imaging_frequency=playbook_result.monitoring_changes.imaging_frequency,
                biomarker_frequency=playbook_result.monitoring_changes.biomarker_frequency,
                bone_marrow_frequency=playbook_result.monitoring_changes.bone_marrow_frequency,
            ),
            escalation_triggers=playbook_result.escalation_triggers,
            downstream_handoffs={
                agent: DownstreamHandoffResponse(
                    agent=handoff.agent, action=handoff.action, payload=handoff.payload
                )
                for agent, handoff in playbook_result.downstream_handoffs.items()
            },
            rationale=prediction.rationale,
            recommended_actions=prediction.recommended_actions,
            provenance={**prediction.provenance, **playbook_result.provenance},
            warnings=prediction.warnings,
            research_shadow=research_shadow.build_research_shadow(
                expression=request.expression_features,
                precomputed_s3=request.precomputed_s3,
            ),
            legacy_compatibility={
                "label": "LEGACY_CLINICAL_SCORE__AUTHORITATIVE_FOR_THIS_ENDPOINT",
                "engine": "ClinicalHeuristicEngine",
                "probability": prediction.probability,
                "risk_level": prediction.risk_level.value,
                "confidence": prediction.confidence,
                "influences_routing": True,
            },
        )

        # Canonical contract (non-breaking additive field)
        try:
            response.contract = contract_from_playbook_result(
                endpoint="resistance_predict",
                disease_canonical=request.disease,
                tumor_context={"somatic_mutations": mutations_list},
                playbook_disease_key=playbook_disease,
                playbook_result=playbook_result,
                warnings=list(response.warnings or []),
            )
        except Exception:
            pass

        return response

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Resistance prediction failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


def _build_ov_simple_response(request: ResistancePredictRequest, detected_genes: List[str], playbook_result):
    """Build simplified response for OV when SAE features not provided."""

    if any(g in ["NF1", "KRAS", "NRAS", "BRAF"] for g in detected_genes):
        risk_level = "MEDIUM"
        probability = 0.60
        urgency = "ELEVATED"
    elif any(g in ["PIK3CA", "PTEN", "AKT1"] for g in detected_genes):
        risk_level = "MEDIUM"
        probability = 0.55
        urgency = "ELEVATED"
    else:
        risk_level = "LOW"
        probability = 0.30
        urgency = "ROUTINE"

    return ResistancePredictResponse(
        patient_id=request.patient_id,
        disease=request.disease,
        risk_level=risk_level,
        probability=probability,
        confidence=0.70,
        urgency=urgency,
        signals_detected=[
            SignalResponse(
                signal_type="OV_PATHWAY_GENE",
                detected=len(detected_genes) > 0,
                probability=probability,
                confidence=0.70,
                rationale=f"Detected resistance genes: {', '.join(detected_genes) if detected_genes else 'none'}",
            )
        ],
        signal_count=1 if detected_genes else 0,
        alternatives=[
            DrugAlternativeResponse(
                drug=alt.drug,
                drug_class=alt.drug_class,
                rationale=alt.rationale,
                evidence_level=alt.evidence_level.value
                if hasattr(alt.evidence_level, "value")
                else str(alt.evidence_level),
                evidence_tier=map_resistance_evidence_to_manager_tier(alt.evidence_level).value,
                priority=alt.priority,
                source_gene=alt.source_gene,
                requires=alt.requires,
            )
            for alt in playbook_result.alternatives
        ],
        regimen_changes=[
            RegimenChangeResponse(
                from_regimen=rc.from_regimen,
                to_regimen=rc.to_regimen,
                rationale=rc.rationale,
                evidence_level=rc.evidence_level.value
                if hasattr(rc.evidence_level, "value")
                else str(rc.evidence_level),
                evidence_tier=map_resistance_evidence_to_manager_tier(rc.evidence_level).value,
            )
            for rc in playbook_result.regimen_changes
        ],
        monitoring_changes=MonitoringChangesResponse(
            mrd_frequency=playbook_result.monitoring_changes.mrd_frequency,
            ctdna_targets=playbook_result.monitoring_changes.ctdna_targets,
            imaging_frequency=playbook_result.monitoring_changes.imaging_frequency,
            biomarker_frequency=playbook_result.monitoring_changes.biomarker_frequency,
        ),
        escalation_triggers=playbook_result.escalation_triggers,
        downstream_handoffs={
            agent: DownstreamHandoffResponse(agent=handoff.agent, action=handoff.action, payload=handoff.payload)
            for agent, handoff in playbook_result.downstream_handoffs.items()
        },
        rationale=[
            "OV resistance assessment based on gene-level analysis",
            f"Detected genes: {', '.join(detected_genes) if detected_genes else 'none'}",
            "Note: For full mechanism-based prediction, provide SAE features",
        ],
        recommended_actions=[
            {"action": "MONITOR_CA125" if risk_level == "MEDIUM" else "ROUTINE_MONITORING", "timeframe": "per standard of care", "rationale": f"Risk level: {risk_level}"}
        ],
        provenance={**playbook_result.provenance, "method": "gene_level_simple", "note": "SAE features not provided - using simplified gene-level assessment"},
        warnings=["SAE_FEATURES_NOT_PROVIDED"],
    )

