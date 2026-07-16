from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


PolicyDecision = str  # "ALLOW" | "WARN" | "DISALLOW"
ActionabilityTier = str  # "VALIDATED" | "HYPOTHESIS" | "PRECLINICAL_ONLY"


@dataclass
class PolicyOverlay:
    drug_name: str
    therapy_class: str
    policy_decision: PolicyDecision
    policy_flags: List[str] = field(default_factory=list)
    policy_rationale_short: Optional[str] = None
    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SLIndicatedDrug:
    drug_name: str
    moa: Optional[str] = None
    therapy_class: Optional[str] = None
    sl_rationale: Optional[str] = None
    vulnerability_gene: Optional[str] = None
    actionability_tier: ActionabilityTier = "HYPOTHESIS"
    policy_decision: PolicyDecision = "ALLOW"
    policy_flags: List[str] = field(default_factory=list)
    policy_rationale_short: Optional[str] = None


@dataclass
class GapSummary:
    top_fit_blocked_count: int = 0
    best_actionable_rank: Optional[int] = None  # 1-based rank into ranked_drugs
    route_around_targets: List[str] = field(default_factory=list)


@dataclass
class SLTherapyBridgeResult:
    sl_indicated_drugs: List[SLIndicatedDrug]
    policy_overlays: List[PolicyOverlay]
    gap_summary: GapSummary
    bridge_version: str
    provenance: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

