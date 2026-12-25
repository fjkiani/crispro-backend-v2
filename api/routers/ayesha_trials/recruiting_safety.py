"""Recruitment status + hematologic safety gates for Ayesha trial search (RUO)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def normalize_trial_status(status: Any) -> str:
    return (str(status or "")).upper().replace(" ", "_").strip()


def is_open_recruiting_status(status: Any, *, include_closed: bool = False) -> bool:
    """Default: only actively recruiting. include_closed adds closed-to-accrual but not dead studies."""
    norm = normalize_trial_status(status)
    if not norm:
        return False
    if any(tok in norm for tok in ("SUSPENDED", "TERMINATED", "WITHDRAWN", "COMPLETED")):
        return False
    if include_closed:
        return norm in (
            "RECRUITING",
            "ENROLLING_BY_INVITATION",
            "ACTIVE_NOT_RECRUITING",
            "NOT_YET_RECRUITING",
        )
    return norm in ("RECRUITING", "ENROLLING_BY_INVITATION")


def hematologic_safety_hold_active(
    *,
    blasts_pct: Optional[float] = None,
    anc: Optional[float] = None,
    platelets: Optional[float] = None,
    safety_hold: Optional[bool] = None,
) -> bool:
    if safety_hold is True:
        return True
    if blasts_pct is not None and float(blasts_pct) >= 5.0:
        return True
    if anc is not None and float(anc) < 1.0:
        return True
    if platelets is not None and float(platelets) < 75.0:
        return True
    return False


_CYTOTOXIC_OR_PARP_TOKENS = (
    "olaparib",
    "niraparib",
    "rucaparib",
    "talazoparib",
    "veliparib",
    "carboplatin",
    "cisplatin",
    "paclitaxel",
    "docetaxel",
    "gemcitabine",
    "topotecan",
    "doxorubicin",
    "liposomal",
    "platinum",
    "parp",
    "atr",
    "wee1",
    "chk1",
)


def trial_blocked_under_hematologic_hold(trial: Dict[str, Any]) -> bool:
    """Block interventional cytotoxic / PARPi-class trials when hematologic hold is active."""
    moa = trial.get("moa_vector") or {}
    if isinstance(moa, dict):
        try:
            if float(moa.get("ddr", 0) or 0) >= 0.5:
                return True
        except (TypeError, ValueError):
            pass

    text_parts: List[str] = [
        str(trial.get("title", "")),
        str(trial.get("interventions", "")),
    ]
    drugs = trial.get("drug_names") or []
    if isinstance(drugs, list):
        text_parts.extend(str(d) for d in drugs)
    hay = " ".join(text_parts).lower()
    return any(tok in hay for tok in _CYTOTOXIC_OR_PARP_TOKENS)


HEMATOLOGY_CLEARANCE_BANNER = {
    "code": "HOLD_FOR_HEMATOLOGY_CLEARANCE",
    "message": (
        "Hematologic safety hold active — interventional cytotoxic and PARPi-class trial routing "
        "is blocked pending hematology clearance (RUO)."
    ),
    "ruo": True,
}