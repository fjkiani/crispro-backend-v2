"""
Resistance Detection Service (SAE Phase 2 - Task 7) - CIC v1

Enhanced resistance detection with 2-of-3 trigger logic and HR restoration patterns.
UPDATED for Clinical Intelligence Contract v1 (Honest UI).

Policy Source: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (C7, R2) & CIC v1
Owner: Zo (Lead Commander)
Date: February 10, 2026 (CIC v1 Update)
"""

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Any, Union
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

# Manager's Policy Constants
RESISTANCE_HRD_DROP_THRESHOLD = 15  # Points (C7)
RESISTANCE_DNA_REPAIR_DROP_THRESHOLD = 0.20  # 0-1 scale (C7)
RESISTANCE_CA125_DROP_CYCLE3_THRESHOLD = 0.50  # <50% drop by cycle 3 (C7)

# HR Restoration Pattern Detection
HR_RESTORATION_HRD_DROP_MIN = 10  # Minimum HRD drop to suspect HR restoration
HR_RESTORATION_DNA_REPAIR_DROP_MIN = 0.15  # Minimum DNA repair drop


@dataclass
class ResistanceSignal:
    """CIC v1: Single resistance signal"""
    name: str # hrd_drop | dna_repair_drop | ca125_inadequate | hr_restoration
    met: Optional[bool] # True | False | None (missing data)
    missing_inputs: List[str]
    details: Dict[str, Any]

@dataclass
class ResistanceAlert:
    """
    CIC v1 Matching Schema for Resistance Detection.
    """
    status: str # "active" | "clear" | "awaiting_baseline"
    rule: str # "2_of_3_triggers" or "hr_restoration"
    signals: List[ResistanceSignal]
    provenance: Dict[str, Any]
    
    # Legacy fields for backward compatibility/ease of use if needed, 
    # but the primary contract is above.
    # We'll stick to the strict contract for the API response.


class ResistanceDetectionService:
    """
    Enhanced resistance detection with SAE integration (CIC v1).
    """
    
    def __init__(self):
        self.logger = logger
    
    def detect_resistance(
        self,
        current_hrd: Optional[float],
        previous_hrd: Optional[float],
        current_dna_repair_capacity: Optional[float],
        previous_dna_repair_capacity: Optional[float],
        ca125_intelligence: Optional[Dict],
        treatment_on_parp: bool = False
    ) -> ResistanceAlert:
        """
        Detect resistance with 2-of-3 trigger rule, strictly adhering to honest reporting.
        """
        signals: List[ResistanceSignal] = []
        
        # ============================================================
        # TRIGGER 1: HRD Drop >= 15 Points (C7)
        # ============================================================
        hrd_signal = ResistanceSignal(
            name="hrd_drop",
            met=None,
            missing_inputs=[],
            details={}
        )
        
        if current_hrd is not None and previous_hrd is not None:
            hrd_drop = previous_hrd - current_hrd
            is_met = hrd_drop >= RESISTANCE_HRD_DROP_THRESHOLD
            hrd_signal.met = is_met
            hrd_signal.details = {
                "current": current_hrd,
                "previous": previous_hrd,
                "diff": hrd_drop,
                "threshold": RESISTANCE_HRD_DROP_THRESHOLD,
                "message": f"HRD dropped {hrd_drop:.0f} points" if is_met else "HRD stable"
            }
        else:
            hrd_signal.met = None # Explicitly unknown
            if current_hrd is None: hrd_signal.missing_inputs.append("current_hrd")
            if previous_hrd is None: hrd_signal.missing_inputs.append("previous_hrd")
            hrd_signal.details = {"message": "Requires baseline and current HRD"}
            
        signals.append(hrd_signal)
        
        # ============================================================
        # TRIGGER 2: DNA Repair Capacity Drop >= 0.20 (C7)
        # ============================================================
        dna_signal = ResistanceSignal(
            name="dna_repair_drop",
            met=None,
            missing_inputs=[],
            details={}
        )
        
        if current_dna_repair_capacity is not None and previous_dna_repair_capacity is not None:
            dna_drop = previous_dna_repair_capacity - current_dna_repair_capacity
            is_met = dna_drop >= RESISTANCE_DNA_REPAIR_DROP_THRESHOLD
            dna_signal.met = is_met
            dna_signal.details = {
                "current": current_dna_repair_capacity,
                "previous": previous_dna_repair_capacity,
                "diff": dna_drop,
                "threshold": RESISTANCE_DNA_REPAIR_DROP_THRESHOLD,
                "message": f"Repair capacity dropped {dna_drop:.2f}" if is_met else "Repair capacity stable"
            }
        else:
            dna_signal.met = None
            if current_dna_repair_capacity is None: dna_signal.missing_inputs.append("current_dna_repair")
            if previous_dna_repair_capacity is None: dna_signal.missing_inputs.append("previous_dna_repair")
            dna_signal.details = {"message": "Requires baseline and current DNA repair capacity"}
            
        signals.append(dna_signal)
        
        # ============================================================
        # TRIGGER 3: CA-125 Inadequate Response (C7)
        # ============================================================
        ca125_signal = ResistanceSignal(
            name="ca125_inadequate",
            met=None, 
            missing_inputs=[], 
            details={}
        )
        
        if ca125_intelligence:
            # Assumes ca125_intelligence structure from service
            resistance_rule = ca125_intelligence.get("resistance_rule", {})
            is_met = resistance_rule.get("triggered", False)
            ca125_signal.met = is_met
            ca125_signal.details = resistance_rule
        else:
            ca125_signal.met = None
            ca125_signal.missing_inputs.append("ca125_series")
            ca125_signal.details = {"message": "No CA-125 data available"}
            
        signals.append(ca125_signal)
        
        # ============================================================
        # 2-OF-3 RULE EVALUATION
        # ============================================================
        met_count = sum(1 for s in signals if s.met is True)
        unknown_count = sum(1 for s in signals if s.met is None)
        
        status = "clear"
        
        if met_count >= 2:
            status = "active"
        elif (met_count + unknown_count) >= 2:
            # If we have enough unknowns that *could* make it active
            status = "awaiting_baseline" # or awaiting_data
        else:
            status = "clear" # Even if unknowns turned true, wouldn't reach 2 (e.g. 1 true, 0 unknown, 2 false -> wait, 1 true, 0 unknown, 2 false is clear. 1 true, 2 unknown -> awaiting.)
            
        # ============================================================
        # HR RESTORATION CHECK (Immediate Alert)
        # ============================================================
        # Only check if we have data for HRD and DNA repair
        hr_restoration_signal = ResistanceSignal(
            name="hr_restoration",
            met=False,
            missing_inputs=[],
            details={}
        )
        
        if treatment_on_parp:
            if hrd_signal.met is not None and dna_signal.met is not None:
                # We have data. Check logic.
                # Logic: HRD drop > 10 AND DNA drop > 0.15
                # We need the raw diffs
                hrd_diff = hrd_signal.details.get("diff", 0)
                dna_diff = dna_signal.details.get("diff", 0)
                
                if hrd_diff >= HR_RESTORATION_HRD_DROP_MIN and dna_diff >= HR_RESTORATION_DNA_REPAIR_DROP_MIN:
                    hr_restoration_signal.met = True
                    hr_restoration_signal.details = {
                        "message": "Coherent drop in HRD and Repair Capacity suggesting functional restoration",
                        "action": "Immediate Alert"
                    }
                    status = "active" # Override status
        
        signals.append(hr_restoration_signal)
        
        # ============================================================
        # CONSTRUCT ALERT
        # ============================================================
        
        return ResistanceAlert(
            status=status,
            rule="2_of_3" if not hr_restoration_signal.met else "hr_restoration_pattern",
            signals=signals,
            provenance={
                "policy": "Manager C7 + CIC v1",
                "timestamp": datetime.now().isoformat(),
                "met_count": met_count,
                "unknown_count": unknown_count
            }
        )

# Singleton instance
_resistance_detection_service = None

def get_resistance_detection_service() -> ResistanceDetectionService:
    """Get singleton Resistance Detection Service instance"""
    global _resistance_detection_service
    if _resistance_detection_service is None:
        _resistance_detection_service = ResistanceDetectionService()
    return _resistance_detection_service


def detect_resistance(
    current_hrd: Optional[float],
    previous_hrd: Optional[float],
    current_dna_repair_capacity: Optional[float],
    previous_dna_repair_capacity: Optional[float],
    ca125_intelligence: Optional[Dict],
    treatment_on_parp: bool = False
) -> Dict[str, Any]:
    """
    Convenience function for resistance detection.
    Returns dict adhering to CIC v1 schema.
    """
    service = get_resistance_detection_service()
    alert = service.detect_resistance(
        current_hrd=current_hrd,
        previous_hrd=previous_hrd,
        current_dna_repair_capacity=current_dna_repair_capacity,
        previous_dna_repair_capacity=previous_dna_repair_capacity,
        ca125_intelligence=ca125_intelligence,
        treatment_on_parp=treatment_on_parp
    )
    return asdict(alert)

if __name__ == "__main__":
    # SELF-TEST: Verify CIC v1 logic
    print("[INFO] Running CIC v1 Self-Test for Resistance Detection Service")
    service = ResistanceDetectionService()

    # Test Case 1: Missing Baseline (Awaiting NGS)
    print("\n--- Test Case 1: Missing Baseline ---")
    alert_1 = service.detect_resistance(
        current_hrd=45.0,
        previous_hrd=None,
        current_dna_repair_capacity=0.3,
        previous_dna_repair_capacity=None,
        treatment_on_parp=True,
        ca125_intelligence=None
    )
    print(f"Status: {alert_1.status}")
    # print(f"Signals: {[s.name for s in alert_1.signals if s.met is None]}")
    assert alert_1.status == 'awaiting_baseline', "Should be awaiting_baseline"
    
    # Test Case 2: HR Restoration (Critical)
    print("\n--- Test Case 2: HR Restoration ---")
    alert_2 = service.detect_resistance(
        current_hrd=10.0, # Low = HR Proficient
        previous_hrd=65.0, # High = HR Deficient
        treatment_on_parp=True,
        current_dna_repair_capacity=0.2, # Low (Simulating Drop per existing logic)
        previous_dna_repair_capacity=0.8, # High
        ca125_intelligence=None
    )
    print(f"Status: {alert_2.status}")
    hr_signal = next(s for s in alert_2.signals if s.name == 'hr_restoration')
    print(f"HR Restoration Met: {hr_signal.met}")
    assert hr_signal.met is True, "HR Restoration should be detected"
    assert alert_2.status == 'active', "Should be active alert"

    print("\n✅ CIC v1 Resistance Logic Verified")
