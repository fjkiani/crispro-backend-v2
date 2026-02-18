"""
CoPilot Router - Endpoints for AI-assisted clinical workflows (OCR, Analysis)
"""
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form
from pydantic import BaseModel
from typing import Dict, Any, Optional

from ..services.clinical_parser import get_clinical_parser, ClinicalParserService
from ..routers.patient import PatientProfileUpdate, create_patient_profile

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

class AnalyzeReportRequest(BaseModel):
    text: str
    context: Optional[str] = "onboarding"

class AnalyzeReportResponse(BaseModel):
    profile_update: Dict[str, Any]
    reasoning: str
    suggested_actions: list = []

@router.post("/analyze_report")
async def analyze_report(request: AnalyzeReportRequest):
    """
    Analyze clinical text and return structured profile update suggestions.
    Does NOT auto-apply changes. Needs user confirmation.
    """
    try:
        parser = get_clinical_parser()
        # Use new parse_report API (backward compatible via parser logic)
        result = await parser.parse_report(request.text, filename="text_input.txt")
        
        return AnalyzeReportResponse(
            profile_update=result["profile_update"],
            reasoning=result["reasoning"],
            suggested_actions=_build_suggested_actions(result["profile_update"])
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/analyze_file")
async def analyze_file(
    file: UploadFile = File(...),
    context: Optional[str] = Form("onboarding")
):
    """
    Analyze uploaded clinical file (PDF/Image) using Vision/OCR.
    """
    try:
        content = await file.read()
        filename = file.filename
        
        parser = get_clinical_parser()
        result = await parser.parse_report(content, filename=filename)
        
        return AnalyzeReportResponse(
            profile_update=result["profile_update"],
            reasoning=result["reasoning"],
            suggested_actions=_build_suggested_actions(result["profile_update"])
        )
    except Exception as e:
        print(f"Error in analyze_file: {e}") # Debug log
        raise HTTPException(status_code=500, detail=str(e))

def _build_suggested_actions(profile_update: Dict[str, Any]) -> list:
    return [
        {
            "label": "Confirm Update",
            "action": "confirm_update",
            "endpoint": "/api/copilot/confirm_update",
            "payload": profile_update
        }
    ]

@router.post("/confirm_update")
async def confirm_update(update: PatientProfileUpdate):
    """
    Apply confirmed updates to the patient profile.
    This effectively wraps the patient router's update logic.
    """
    # Simulate user ID for now (Ayesha)
    user_id = "ayesha_11_17_25" 
    
    # Delegate to patient router logic
    return await create_patient_profile(user_id, update)
