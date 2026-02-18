
import json
import os
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

DATA_FILE = "data/ayesha_workflow.json"

class WorkflowStore:
    """
    Simple file-based persistence for Ayesha's Trial Workflow.
    'Mars Rules' Architecture: No DB config needed, just a JSON file.
    """
    
    def __init__(self):
        # Ensure data directory exists
        os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        if not os.path.exists(DATA_FILE):
             initial_state = {
                 "workflow": {
                     "review_required": [],
                     "contacting_site": [],
                     "applied": [],
                     "discarded": []
                 },
                 "updated_at": datetime.now().isoformat()
             }
             self._write_file(initial_state)

    def _read_file(self) -> Dict[str, Any]:
        try:
            with open(DATA_FILE, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            return {"workflow": {"review_required": [], "contacting_site": [], "applied": [], "discarded": []}}

    def _write_file(self, data: Dict[str, Any]):
        with open(DATA_FILE, 'w') as f:
            json.dump(data, f, indent=2)

    def get_state(self) -> Dict[str, Any]:
        """Get current workflow state"""
        data = self._read_file()
        return data.get("workflow", {})

    def save_trial(self, trial: Dict[str, Any], status: str = "review_required") -> bool:
        """
        Save a new trial to the workflow.
        Idempotent: Updates if exists, appends if new.
        """
        data = self._read_file()
        workflow = data.get("workflow", {})
        
        # Validate status bucket
        if status not in workflow:
            status = "review_required" # specific fallback
            if status not in workflow:
                workflow[status] = [] # Auto-create bucket if missing
        
        target_list = workflow[status]
        nct_id = trial.get("nct_id")
        
        # Check existence in ANY list to prevent duplicates or stale states
        existing_status = None
        for key, items in workflow.items():
            for idx, item in enumerate(items):
                if item.get("nct_id") == nct_id:
                     existing_status = key
                     # If ID exists, remove it first (move semantics)? 
                     # Or update in place? 
                     # "Save" implies "Add to Board". If it's already there, we might just update data.
                     # Let's simple insert/update.
        
        # Strategy: Remove from all other lists, add to target list.
        # This acts as both "Add" and "Move".
        for key in workflow:
            workflow[key] = [t for t in workflow[key] if t.get("nct_id") != nct_id]
            
        # Add timestamp
        trial["saved_at"] = datetime.now().isoformat()
        workflow[status].insert(0, trial) # Add to top
        
        data["workflow"] = workflow
        data["updated_at"] = datetime.now().isoformat()
        self._write_file(data)
        return True

    def move_trial(self, nct_id: str, to_status: str) -> bool:
        """Move a trial between columns"""
        data = self._read_file()
        workflow = data.get("workflow", {})
        
        if to_status not in workflow:
            logger.error(f"Invalid target status: {to_status}")
            return False
            
        # Find item
        item = None
        for key in workflow:
            for t in workflow[key]:
                if t.get("nct_id") == nct_id:
                    item = t
                    break
            if item:
                # Remove from source
                workflow[key] = [t for t in workflow[key] if t.get("nct_id") != nct_id]
                break
        
        if not item:
            logger.warning(f"Trial {nct_id} not found in workflow")
            return False
            
        # Add to target
        item["moved_at"] = datetime.now().isoformat()
        workflow[to_status].insert(0, item)
        
        data["workflow"] = workflow
        data["updated_at"] = datetime.now().isoformat()
        self._write_file(data)
        return True
        
    def delete_trial(self, nct_id: str) -> bool:
        """Remove trial from workflow completely"""
        data = self._read_file()
        workflow = data.get("workflow", {})
        
        found = False
        for key in workflow:
            original_len = len(workflow[key])
            workflow[key] = [t for t in workflow[key] if t.get("nct_id") != nct_id]
            if len(workflow[key]) < original_len:
                found = True
                
        if found:
            data["workflow"] = workflow
            self._write_file(data)
            
        return found

_store_instance = None
def get_workflow_store() -> WorkflowStore:
    global _store_instance
    if _store_instance is None:
        _store_instance = WorkflowStore()
    return _store_instance
