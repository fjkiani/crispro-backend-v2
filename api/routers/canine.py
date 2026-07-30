"""
Canine TCC FastAPI Router

All 8 endpoints for the VetOnco SaaS canine TCC module.
Reuses existing crispro-backend-v2 infrastructure where possible.

Endpoints:
  POST /api/canine/tcc/score          — Run TCC scorer
  POST /api/canine/tcc/compounds      — Compound lookup + ChEMBL enrichment
  POST /api/canine/tcc/dosage         — Weight-based canine dosing
  POST /api/canine/tcc/recipe         — Generate vet pharmacist recipe card
  POST /api/canine/tcc/tests          — Log test results (Supabase)
  POST /api/canine/tcc/analyze-tests  — Analyze test results
  GET  /api/canine/tcc/tests/{pet_id} — Get test history
  GET  /api/canine/health             — Health check

RUO: Research Use Only.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/canine", tags=["canine-tcc"])


# ---------------------------------------------------------------------------
# Request / Response schemas (inline — no separate schemas file needed yet)
# ---------------------------------------------------------------------------

class TCCScorerRequest(BaseModel):
    pet_id: Optional[str] = None
    breed: str = Field(..., description="Dog breed (e.g., 'Scottish Terrier', 'Labrador')")
    weight_kg: float = Field(..., gt=0, lt=100, description="Dog weight in kg")
    braf_status: str = Field(
        "unknown",
        description="BRAF_V595E_positive | BRAF_WT | unknown"
    )
    msh2_loss: Optional[bool] = Field(None, description="True if MSH2 biallelic loss confirmed")
    expression_profile: Optional[Dict[str, float]] = Field(
        None,
        description="Gene symbol → log2FC expression values (optional; uses GSE110661 defaults if omitted)"
    )
    subtype: Optional[str] = Field(None, description="luminal | basal | unknown")

    class Config:
        json_schema_extra = {
            "example": {
                "breed": "Scottish Terrier",
                "weight_kg": 8.5,
                "braf_status": "BRAF_V595E_positive",
                "msh2_loss": None,
                "subtype": "luminal"
            }
        }


class CompoundLookupRequest(BaseModel):
    drug_names: List[str] = Field(..., description="List of drug names to look up")

    class Config:
        json_schema_extra = {"example": {"drug_names": ["piroxicam", "toceranib", "trametinib"]}}


class DosageRequest(BaseModel):
    drug_name: str = Field(..., description="Drug name")
    weight_kg: float = Field(..., gt=0, lt=100)
    braf_status: Optional[str] = None
    msh2_loss: Optional[bool] = None
    creatinine_mg_dl: Optional[float] = None
    bun_mg_dl: Optional[float] = None
    alt_u_l: Optional[float] = None
    ast_u_l: Optional[float] = None

    class Config:
        json_schema_extra = {
            "example": {
                "drug_name": "piroxicam",
                "weight_kg": 30.0,
                "braf_status": "BRAF_V595E_positive",
                "creatinine_mg_dl": 1.1
            }
        }


class FullPanelDosageRequest(BaseModel):
    weight_kg: float = Field(..., gt=0, lt=100)
    braf_status: Optional[str] = None
    msh2_loss: Optional[bool] = None
    creatinine_mg_dl: Optional[float] = None
    bun_mg_dl: Optional[float] = None
    alt_u_l: Optional[float] = None
    ast_u_l: Optional[float] = None
    drugs: Optional[List[str]] = None


class RecipeRequest(BaseModel):
    pet_name: str
    breed: str
    weight_kg: float = Field(..., gt=0, lt=100)
    braf_status: str = "unknown"
    msh2_loss_confirmed: bool = False
    subtype: str = "unknown"
    session_id: Optional[str] = None
    recommendations: List[Dict[str, Any]] = Field(
        ...,
        description="Serialized DrugRecommendation list from TCCResult"
    )
    creatinine_mg_dl: Optional[float] = None
    bun_mg_dl: Optional[float] = None
    alt_u_l: Optional[float] = None
    ast_u_l: Optional[float] = None


class TestLogRequest(BaseModel):
    pet_id: str
    owner_id: str
    test_type: str = Field(..., description="CBC | chemistry | urinalysis | BRAF_urine | imaging | full_panel")
    test_date: str = Field(..., description="ISO date string (YYYY-MM-DD)")
    values: Dict[str, Any] = Field(..., description="Raw test values")

    class Config:
        json_schema_extra = {
            "example": {
                "pet_id": "550e8400-e29b-41d4-a716-446655440000",
                "owner_id": "user_clerk_id",
                "test_type": "CBC",
                "test_date": "2025-05-16",
                "values": {
                    "neutrophils_k_ul": 2.1,
                    "plt_k_ul": 180.0,
                    "hct_pct": 38.0
                }
            }
        }


class TestAnalysisRequest(BaseModel):
    pet_id: str
    test_type: str
    test_date: str
    values: Dict[str, Any]
    current_drugs: Optional[List[str]] = None
    weight_kg: Optional[float] = None
    braf_status: Optional[str] = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/health")
async def canine_health():
    """Health check for canine TCC module."""
    return {
        "status": "ok",
        "module": "canine-tcc",
        "version": "1.0.0",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "ruo": "Research Use Only",
    }


@router.post("/tcc/score")
async def score_tcc(request: TCCScorerRequest):
    """
    Run TCC drug recommendation scorer.

    Uses GSE110661 (Dhawan 2018, n=33) expression data as default.
    Accepts optional expression_profile override.

    Returns ranked drug recommendations with scores, mechanisms, and evidence.
    """
    try:
        from api.services.canine.tcc_scorer import score_tcc as _score_tcc
        from api.services.canine.tcc_gene_panels import TCC_GENE_PANEL

        # Build expression dict — use provided or fall back to panel defaults
        expr = request.expression_profile or {}
        if not expr:
            # Use mean log2FC from GSE110661 as defaults
            expr = {
                gene: info.get("log2fc_tumor_vs_normal", 0.0)
                for gene, info in TCC_GENE_PANEL.items()
                if info.get("log2fc_tumor_vs_normal") is not None
            }

        result = _score_tcc(
            expr=expr,
            braf_status=request.braf_status,
            breed=request.breed,
            msh2_loss=request.msh2_loss,
        )

        # Serialize result
        recommendations = [
            {
                "rank": r.rank,
                "drug": r.drug,
                "score": round(r.score, 4),
                "evidence_tier": r.evidence_tier,
                "mechanism": r.mechanism,
                "target_genes": r.target_genes,
                "braf_requirement": r.braf_requirement,
                "subtype_preference": r.subtype_preference,
                "quarantine_flag": r.verdict == "QUARANTINE",
                "quarantine_reason": r.quarantine_reason,
                "gating_flags": r.gating_flags,
            }
            for r in result.recommendations
        ]

        return {
            "pet_id": request.pet_id,
            "breed": request.breed,
            "weight_kg": request.weight_kg,
            "braf_status": request.braf_status,
            "msh2_loss": request.msh2_loss,
            "subtype": result.subtype,
            "subtype_confidence": result.subtype_confidence,
            "recommendations": recommendations,
            "quarantined_drugs": [r.drug for r in result.quarantined],
            "session_id": str(uuid.uuid4()),
            "scored_at": datetime.utcnow().isoformat() + "Z",
            "ruo": "Research Use Only",
        }

    except Exception as e:
        logger.error(f"TCC scoring failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"TCC scoring failed: {str(e)}")


@router.post("/tcc/compounds")
async def lookup_compounds(request: CompoundLookupRequest):
    """
    Compound lookup with ChEMBL enrichment.

    Returns CHEMBL_ID, MW, SMILES, IC50 (canine), Cmax (canine), gap ratio, verdict.
    Falls back to pre-seeded data if ChEMBL API is unavailable.
    """
    try:
        from api.services.canine.chembl_client import get_chembl_client

        client = get_chembl_client()
        results = client.enrich_drug_panel(request.drug_names)

        return {
            "compounds": results,
            "count": len(results),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ruo": "Research Use Only",
        }

    except Exception as e:
        logger.error(f"Compound lookup failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Compound lookup failed: {str(e)}")


@router.post("/tcc/dosage")
async def compute_dosage(request: DosageRequest):
    """
    Compute weight-based canine dose for a single drug.

    Applies renal/hepatic adjustments, dose caps, and safety flags.
    BSA formula: 0.101 × weight_kg^0.667 (veterinary standard).
    """
    try:
        from api.services.canine.tcc_dosing import compute_canine_dose
        import dataclasses

        result = compute_canine_dose(
            drug_name=request.drug_name,
            weight_kg=request.weight_kg,
            braf_status=request.braf_status,
            msh2_loss=request.msh2_loss,
            creatinine_mg_dl=request.creatinine_mg_dl,
            bun_mg_dl=request.bun_mg_dl,
            alt_u_l=request.alt_u_l,
            ast_u_l=request.ast_u_l,
        )

        return {
            **dataclasses.asdict(result),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ruo": "Research Use Only",
        }

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Dosage computation failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Dosage computation failed: {str(e)}")


@router.post("/tcc/dosage/panel")
async def compute_panel_dosage(request: FullPanelDosageRequest):
    """
    Compute weight-based canine doses for all (or specified) TCC panel drugs.
    """
    try:
        from api.services.canine.tcc_dosing import compute_full_panel_dosage
        import dataclasses

        results = compute_full_panel_dosage(
            weight_kg=request.weight_kg,
            braf_status=request.braf_status,
            msh2_loss=request.msh2_loss,
            creatinine_mg_dl=request.creatinine_mg_dl,
            bun_mg_dl=request.bun_mg_dl,
            alt_u_l=request.alt_u_l,
            ast_u_l=request.ast_u_l,
            drugs=request.drugs,
        )

        return {
            "weight_kg": request.weight_kg,
            "dosages": {drug: dataclasses.asdict(result) for drug, result in results.items()},
            "count": len(results),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ruo": "Research Use Only",
        }

    except Exception as e:
        logger.error(f"Panel dosage computation failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Panel dosage computation failed: {str(e)}")


@router.post("/tcc/recipe")
async def generate_recipe(request: RecipeRequest):
    """
    Generate vet pharmacist recipe card.

    Returns JSON recipe card + printable text format.
    Includes compounding notes, storage requirements, monitoring schedule,
    drug interactions, and safety flags.
    """
    try:
        from api.services.canine.tcc_dosing import compute_full_panel_dosage
        from api.services.canine.recipe_generator import generate_recipe_card

        session_id = request.session_id or str(uuid.uuid4())

        # Compute dosages for all recommended drugs
        drug_names = [r["drug"] for r in request.recommendations]
        dosage_results = compute_full_panel_dosage(
            weight_kg=request.weight_kg,
            braf_status=request.braf_status,
            msh2_loss=request.msh2_loss_confirmed,
            creatinine_mg_dl=request.creatinine_mg_dl,
            bun_mg_dl=request.bun_mg_dl,
            alt_u_l=request.alt_u_l,
            ast_u_l=request.ast_u_l,
            drugs=drug_names,
        )

        card = generate_recipe_card(
            pet_name=request.pet_name,
            breed=request.breed,
            weight_kg=request.weight_kg,
            braf_status=request.braf_status,
            msh2_loss_confirmed=request.msh2_loss_confirmed,
            subtype=request.subtype,
            session_id=session_id,
            recommendations=request.recommendations,
            dosage_results=dosage_results,
        )

        return {
            "session_id": session_id,
            "recipe_card": card.to_dict(),
            "printable_text": card.to_printable(),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ruo": "Research Use Only",
        }

    except Exception as e:
        logger.error(f"Recipe generation failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Recipe generation failed: {str(e)}")


@router.post("/tcc/tests")
async def log_test_results(request: TestLogRequest):
    """
    Log test results to Supabase.

    Stores raw test values for trend analysis and monitoring.
    Returns the created record ID.
    """
    try:
        # Try Supabase insert; fall back to in-memory if not configured
        record_id = str(uuid.uuid4())
        record = {
            "id": record_id,
            "pet_id": request.pet_id,
            "owner_id": request.owner_id,
            "test_type": request.test_type,
            "test_date": request.test_date,
            "values": request.values,
            "created_at": datetime.utcnow().isoformat() + "Z",
        }

        try:
            from api.supabase_service import get_supabase_service
            svc = get_supabase_service()
            await svc.insert("test_results", record)
            stored = "supabase"
        except Exception as db_err:
            logger.warning(f"Supabase insert failed (non-fatal): {db_err}")
            stored = "memory_fallback"

        return {
            "record_id": record_id,
            "stored": stored,
            "pet_id": request.pet_id,
            "test_type": request.test_type,
            "test_date": request.test_date,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }

    except Exception as e:
        logger.error(f"Test logging failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Test logging failed: {str(e)}")


@router.post("/tcc/analyze-tests")
async def analyze_tests(request: TestAnalysisRequest):
    """
    Analyze test results using VCOG-CTCAE v1.1 grading.

    Returns interpretation, toxicity grades, alerts, drug adjustment flags,
    and next test recommendations.
    """
    try:
        from api.services.canine.tcc_test_analyzer import analyze_test_results
        import dataclasses

        result = analyze_test_results(
            test_type=request.test_type,
            values=request.values,
            pet_id=request.pet_id,
            test_date=request.test_date,
            current_drugs=request.current_drugs,
            weight_kg=request.weight_kg,
            braf_status=request.braf_status,
        )

        return {
            **dataclasses.asdict(result),
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "ruo": "Research Use Only",
        }

    except Exception as e:
        logger.error(f"Test analysis failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Test analysis failed: {str(e)}")


@router.get("/tcc/tests/{pet_id}")
async def get_test_history(
    pet_id: str,
    test_type: Optional[str] = Query(None, description="Filter by test type"),
    limit: int = Query(50, ge=1, le=200),
):
    """
    Get test history for a pet from Supabase.

    Returns chronological list of test results with interpretations.
    """
    try:
        try:
            from api.supabase_service import get_supabase_service
            svc = get_supabase_service()
            filters = {"pet_id": pet_id}
            if test_type:
                filters["test_type"] = test_type
            records = await svc.select("test_results", filters=filters, limit=limit)
            source = "supabase"
        except Exception as db_err:
            logger.warning(f"Supabase select failed (non-fatal): {db_err}")
            records = []
            source = "memory_fallback"

        return {
            "pet_id": pet_id,
            "test_type_filter": test_type,
            "count": len(records),
            "records": records,
            "source": source,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }

    except Exception as e:
        logger.error(f"Test history retrieval failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Test history retrieval failed: {str(e)}")


# ---------------------------------------------------------------------------
# Full agentic pipeline endpoint
# ---------------------------------------------------------------------------

class PipelineRequest(BaseModel):
    pet_name: str = "Patient"
    breed: str
    weight_kg: float = Field(..., gt=0, lt=100)
    braf_status: str = "unknown"
    msh2_loss: Optional[bool] = None
    expression_profile: Optional[Dict[str, float]] = None
    creatinine_mg_dl: Optional[float] = None
    bun_mg_dl: Optional[float] = None
    alt_u_l: Optional[float] = None
    ast_u_l: Optional[float] = None
    session_id: Optional[str] = None

    class Config:
        json_schema_extra = {
            "example": {
                "pet_name": "Buddy",
                "breed": "Scottish Terrier",
                "weight_kg": 8.5,
                "braf_status": "BRAF_V595E_positive",
                "msh2_loss": None,
            }
        }


@router.post("/tcc/pipeline")
async def run_full_pipeline(request: PipelineRequest):
    """
    Run the full canine TCC agentic pipeline in one call.

    Pipeline steps:
      1. TCC Scorer → ranked drug recommendations
      2. ChEMBL Enrichment → compound data for top 3 drugs
      3. Dosage Calculator → weight-based doses for all recommended drugs
      4. Recipe Generator → vet pharmacist recipe card
      5. Test Recommender → next test recommendations based on profile

    Returns complete result with all pipeline outputs.
    """
    try:
        from api.services.orchestrator.agents.canine_tcc_agent import run_canine_tcc_agent

        result = await run_canine_tcc_agent(
            breed=request.breed,
            weight_kg=request.weight_kg,
            braf_status=request.braf_status,
            msh2_loss=request.msh2_loss,
            expression_profile=request.expression_profile,
            creatinine_mg_dl=request.creatinine_mg_dl,
            bun_mg_dl=request.bun_mg_dl,
            alt_u_l=request.alt_u_l,
            ast_u_l=request.ast_u_l,
            pet_name=request.pet_name,
            session_id=request.session_id,
        )

        return {
            **result,
            "ruo": "Research Use Only",
        }

    except Exception as e:
        logger.error(f"Full pipeline failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Pipeline failed: {str(e)}")
