
from fastapi import APIRouter, HTTPException, Body
from typing import Dict, Any, List, Optional
import logging

from api.services.ayesha_care_plan.workflow_store import get_workflow_store

router = APIRouter(prefix="/api/workflow", tags=["workflow"])
logger = logging.getLogger(__name__)

@router.get("/state")
async def get_workflow_state():
    """Get the current Kanban board state"""
    store = get_workflow_store()
    return store.get_state()

@router.post("/save")
async def save_trial(payload: Dict[str, Any] = Body(...)):
    """
    Save a trial to the workflow (default: review_required).
    Payload expects: { "trial": Object, "status": "review_required" }
    """
    try:
        store = get_workflow_store()
        trial = payload.get("trial")
        status = payload.get("status", "review_required")
        
        if not trial or not trial.get("nct_id"):
             raise HTTPException(status_code=400, detail="Invalid trial data")
             
        success = store.save_trial(trial, status)
        return {"success": success, "nct_id": trial.get("nct_id")}
    except Exception as e:
        logger.error(f"Save trial failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/move")
async def move_trial(payload: Dict[str, Any] = Body(...)):
    """
    Move a trial between columns.
    Payload: { "nct_id": "NCT...", "to_status": "applied" }
    """
    try:
        store = get_workflow_store()
        nct_id = payload.get("nct_id")
        to_status = payload.get("to_status")
        
        if not nct_id or not to_status:
            raise HTTPException(status_code=400, detail="Missing nct_id or to_status")
            
        success = store.move_trial(nct_id, to_status)
        return {"success": success}
    except Exception as e:
        logger.error(f"Move trial failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/{nct_id}")
async def delete_trial(nct_id: str):
    """Remove a trial from the board"""
    store = get_workflow_store()
    success = store.delete_trial(nct_id)
    return {"success": success}
