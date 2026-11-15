"""
Tumor Context Router for Sporadic Cancer Strategy

Endpoints:
- POST /api/tumor/quick_intake: Level 0 intake (no NGS report)
- POST /api/tumor/ingest_ngs: Level 2 NGS report parsing (Foundation/Tempus / variant list)
"""

from fastapi import APIRouter, HTTPException

from ..schemas.tumor_context import (
    QuickIntakeRequest,
    QuickIntakeResponse,
    IngestNGSRequest,
    IngestNGSResponse,
)
from ..services.tumor_quick_intake import generate_level0_tumor_context
from ..services.tumor_ngs_ingest import NGSIngestError, normalize_ngs_payload

router = APIRouter(prefix="/api/tumor", tags=["tumor"])


@router.post("/quick_intake", response_model=QuickIntakeResponse)
async def quick_intake(request: QuickIntakeRequest) -> QuickIntakeResponse:
    """
    Level 0/1 Quick Intake (no NGS report required).

    Uses disease priors + platinum response proxy to estimate tumor biomarkers
    for sporadic cancer patients without NGS reports.
    """
    try:
        tumor_context, provenance, confidence_cap, recommendations = await generate_level0_tumor_context(
            cancer_type=request.cancer_type,
            stage=request.stage,
            line=request.line,
            platinum_response=request.platinum_response,
            manual_tmb=request.tmb,
            manual_msi=request.msi_status,
            manual_hrd=request.hrd_score,
            manual_mutations=request.somatic_mutations,
        )
        return QuickIntakeResponse(
            tumor_context=tumor_context,
            provenance=provenance,
            confidence_cap=confidence_cap,
            recommendations=recommendations,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Quick intake failed: {str(e)}")


@router.post("/ingest_ngs", response_model=IngestNGSResponse)
async def ingest_ngs(request: IngestNGSRequest) -> IngestNGSResponse:
    """
    Level 2 NGS JSON / variant-list ingestion → TumorContext (Therapy Fit v4 ready).

    Accepts `report_json` and/or flat somatic_mutations / CNAs / tmb / msi / hrd.
    Fail-closed HTTP 422 on empty or malformed payloads.
    PDF (`report_file`) alone is rejected in v1 — send structured JSON.
    """
    if not request.report_json and not any(
        [
            request.somatic_mutations,
            request.copy_number_alterations,
            request.tmb is not None,
            request.msi_status is not None,
            request.hrd_score is not None,
        ]
    ):
        if request.report_file:
            raise HTTPException(
                status_code=422,
                detail="PDF report_file is not parsed in v1. Provide report_json or flat variant fields.",
            )
        raise HTTPException(
            status_code=422,
            detail="Empty NGS payload: provide report_json or somatic_mutations/CNAs/tmb/msi_status/hrd_score",
        )

    try:
        tumor_context, provenance = normalize_ngs_payload(
            request.report_json,
            request.report_source,
            somatic_mutations=request.somatic_mutations,
            copy_number_alterations=request.copy_number_alterations,
            tmb=request.tmb,
            msi_status=request.msi_status,
            hrd_score=request.hrd_score,
            expression_data=request.expression_data,
            ca125_history=request.ca125_history,
        )
        payload = (
            tumor_context.model_dump()
            if hasattr(tumor_context, "model_dump")
            else tumor_context.dict()
        )
        return IngestNGSResponse(
            tumor_context=tumor_context,
            provenance=provenance,
            therapy_fit_v4_payload=payload,
        )
    except NGSIngestError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"NGS ingestion failed: {str(e)}")
