from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, Any, List, Optional
from enum import Enum

class GateStatus(Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"   # Usually 0.5 score
    SKIP = "SKIP"   # Not applicable
    INFO = "INFO"   # Just for display

class GateSeverity(Enum):
    HARD = "HARD"   # Failure -> 0.0 Holistic Score
    SOFT = "SOFT"   # Failure -> Penalty but rankable
    INFO = "INFO"   # No impact on score

@dataclass
class GateResult:
    """Result of a single gate evaluation."""
    gate_name: str
    status: GateStatus
    severity: GateSeverity
    score: float       # Component score (1.0, 0.5, 0.0)
    message: str       # Human-readable explanation (e.g., "✅ Age match")
    details: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "gate": self.gate_name,
            "status": self.status.value,
            "severity": self.severity.value,
            "score": self.score,
            "message": self.message,
            "details": self.details or {}
        }

class AbstractGate(ABC):
    """
    Protocol for an Eligibility Gate.
    Input: Patient Profile + Trial Data
    Output: GateResult
    """
    
    @property
    @abstractmethod
    def name(self) -> str:
        """Name of the gate (e.g., 'Recruiting', 'FOLR1')."""
        pass

    @abstractmethod
    def evaluate(self, patient: Dict[str, Any], trial: Dict[str, Any]) -> GateResult:
        """Run the gate logic."""
        pass
