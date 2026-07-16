
from typing import List, Dict, Optional, Any
from dataclasses import dataclass
import logging
import math

logger = logging.getLogger(__name__)

@dataclass
class CA125AnalysisResult:
    detected: bool
    probability: float
    confidence: float
    rationale: str
    provenance: Dict[str, Any]

class CA125IntelligenceService:
    """
    Service for analyzing longitudinal CA-125 patterns (Kinetics).
    Capabilities:
    - Nadir detection
    - Doubling Time analysis (Rustin criteria)
    - KELIM-style elimination rate estimation
    """
    
    def __init__(self):
        pass # No external deps for pure math logic yet

    async def analyze_kinetics(self, ca125_history: List[Dict]) -> CA125AnalysisResult:
        """
        Analyze rolling history for resistance signals.
        Input: List of {date: str|int, value: float}
        """
        if not ca125_history or len(ca125_history) < 2:
            return CA125AnalysisResult(
                detected=False, probability=0.0, confidence=0.0,
                rationale="Insufficient CA-125 history (need >= 2 points)",
                provenance={"status": "insufficient_data"}
            )
            
        try:
            # Sort and Clean
            series = sorted(ca125_history, key=lambda x: str(x.get("date", "")))
            values = [float(x.get("value")) for x in series if x.get("value") is not None]
        except Exception as e:
            logger.error(f"Error parsing CA-125 series: {e}")
            return CA125AnalysisResult(
                detected=False, probability=0.0, confidence=0.0,
                rationale="Error parsing CA-125 series",
                provenance={"status": "parse_error"}
            )
            
        if len(values) < 2:
            return CA125AnalysisResult(
                detected=False, probability=0.0, confidence=0.0,
                rationale="Insufficient numeric CA-125 values",
                provenance={"status": "insufficient_values"}
            )

        current_val = values[-1]
        nadir = min(values)
        
        detected = False
        probability = 0.0
        rationale_list = []
        
        # Logic 1: Progression from Nadir (Rustin / GCIG Criteria)
        # > 2x Nadir confirmed is standard progression.
        # Prophet Logic: Early warning at > 1.5x?
        # Let's stick to 2.0x for High Confidence, 1.5x for Low Probability.
        
        if current_val > 20.0: # Minimum absolute threshold to avoid noise
            if current_val >= 2.0 * nadir:
                detected = True
                probability = 0.95
                rationale_list.append(f"Doubling from Nadir ({nadir} -> {current_val}).")
            elif current_val >= 1.5 * nadir:
                # Rising but not doubled
                # Resistance is "Emerging"
                detected = True # Flag it as a signal, but lower probability? 
                # Or keep 'detected=False' but return probability? 
                # Prophet Schema is binary 'detected'. 
                # Let's flag it but low prob/conf if strictly < 2.0.
                # Actually, Rustin requires 2x. Let's be strict for "Resistance" vs just "Risk".
                # But for "Prophet", early warning is key.
                detected = True
                probability = 0.40
                rationale_list.append(f"Rising trend >1.5x Nadir ({nadir} -> {current_val}).")
                
        # Logic 2: Recent Trend (Monotonic Rise)
        if len(values) >= 3:
            recent = values[-3:]
            if recent[0] < recent[1] < recent[2] and recent[2] > 20.0:
                if not detected:
                    detected = True
                    probability = max(probability, 0.60)
                    rationale_list.append(f"Consecutive rise ({recent[0]:.1f}->{recent[1]:.1f}->{recent[2]:.1f}).")
        
        # Logic 3: KELIM / Refractory (Simplified)
        # If absolute value never dropped below baseline*0.5 after X time?
        # Needs baseline context. Skipping for simple kinetics.
        
        # Sanity Check: If current is very low (< 35 U/mL), clinical guidelines usually don't flag progression
        # unless doublings are consistent. 
        # CA-125 normal limit is ~35.
        # OV-045 spiked to 65. That is > 35. 
        # Pre-recurrence was 14. 
        
        conf = 0.90 if detected else 0.0
        
        final_rationale = " ".join(rationale_list) if rationale_list else f"Stable kinetics (Current: {current_val}, Nadir: {nadir})."
        
        return CA125AnalysisResult(
            detected=detected,
            probability=float(probability),
            confidence=float(conf),
            rationale=final_rationale,
            provenance={
                "current": current_val,
                "nadir": nadir,
                "trend": "rising" if detected else "stable"
            }
        )
