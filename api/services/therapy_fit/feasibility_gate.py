"""
Feasibility Gate — Exposure Mismatch Detection
================================================
Deterministic computation: compares in-vitro IC50 to achievable human
free-drug Cmax.  If the gap exceeds a configurable threshold (default 10×),
the drug is quarantined with verdict FAIL_EXPOSURE_MISMATCH.

This is a hard gate: no narrative debate, no override.  The engine
downgrades (or quarantines) based on a measurable, replayable rule.

Usage:
    from api.services.therapy_fit.feasibility_gate import compute_feasibility
    result = compute_feasibility(candidate_dict)
    # result["verdict"] ∈ {"PASS", "FAIL_EXPOSURE_MISMATCH", "INSUFFICIENT_DATA"}
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# Default thresholds:
# - gap < CONDITIONAL → PASS (exposure achievable at standard dosing)
# - CONDITIONAL ≤ gap ≤ FAIL → CONDITIONAL_PASS (gap closeable with formulation/high-dose)
# - gap > FAIL → FAIL_EXPOSURE_MISMATCH (structural impossibility)
_DEFAULT_CONDITIONAL_THRESHOLD = 5.0
_DEFAULT_FAIL_THRESHOLD = 50.0


def compute_feasibility(
    candidate: Dict[str, Any],
    conditional_threshold: float = _DEFAULT_CONDITIONAL_THRESHOLD,
    fail_threshold: float = _DEFAULT_FAIL_THRESHOLD,
) -> Dict[str, Any]:
    """
    Compute exposure-mismatch feasibility for a drug candidate.

    Reads ``candidate["feasibility_gate"]`` which should contain:
        ic50_um          – in-vitro IC50 in micromolar (µM)
        cmax_um          – total human plasma Cmax in µM at max studied dose
        plasma_protein_binding – fraction bound (0–1, e.g. 0.93)
        free_cmax_um     – (optional, computed if missing) unbound Cmax

    Returns a dict with:
        verdict          – PASS | CONDITIONAL_PASS | FAIL_EXPOSURE_MISMATCH | INSUFFICIENT_DATA
        gap_ratio        – IC50 / free_Cmax (only if computable)
        reason           – human-readable explanation
        computed         – whether the gate actually ran
        gate_data        – echo of input parameters for auditability

    Three-band system:
        PASS                    gap < 5×   (achievable at standard dosing)
        CONDITIONAL_PASS        5× ≤ gap ≤ 50×  (closeable via formulation, high-dose, or co-admin)
        FAIL_EXPOSURE_MISMATCH  gap > 50×  (structural impossibility — no dosing fix)
    """
    gate = candidate.get("feasibility_gate")
    if not gate or not isinstance(gate, dict):
        return {
            "verdict": "INSUFFICIENT_DATA",
            "reason": "No feasibility_gate data provided on candidate",
            "computed": False,
        }

    ic50 = _to_float(gate.get("ic50_um"))
    cmax = _to_float(gate.get("cmax_um"))
    ppb = _to_float(gate.get("plasma_protein_binding"))
    free_cmax = _to_float(gate.get("free_cmax_um"))

    # Auto-compute free_cmax if not explicitly provided
    if free_cmax is None and cmax is not None and ppb is not None:
        free_cmax = cmax * (1.0 - ppb)

    # Cannot compute without both sides of the comparison
    if ic50 is None or free_cmax is None or free_cmax <= 0:
        return {
            "verdict": "INSUFFICIENT_DATA",
            "reason": (
                f"Cannot compute gap: ic50_um={ic50}, free_cmax_um={free_cmax}. "
                "Need both ic50_um and free_cmax_um (or cmax_um + plasma_protein_binding)."
            ),
            "computed": False,
            "gate_data": {
                "ic50_um": ic50,
                "cmax_um": cmax,
                "plasma_protein_binding": ppb,
                "free_cmax_um": free_cmax,
            },
        }

    gap = ic50 / free_cmax
    base = {
        "gap_ratio": round(gap, 1),
        "ic50_um": ic50,
        "free_cmax_um": round(free_cmax, 4),
        "cmax_um": cmax,
        "plasma_protein_binding": ppb,
        "conditional_threshold": conditional_threshold,
        "fail_threshold": fail_threshold,
        "computed": True,
    }

    if gap > fail_threshold:
        return {
            **base,
            "verdict": "FAIL_EXPOSURE_MISMATCH",
            "reason": (
                f"Structural exposure mismatch: IC50 {ic50} µM vs "
                f"free Cmax {free_cmax:.4f} µM = {gap:.0f}× gap "
                f"(fail threshold: {fail_threshold}×)"
            ),
        }

    if gap >= conditional_threshold:
        return {
            **base,
            "verdict": "CONDITIONAL_PASS",
            "reason": (
                f"Borderline exposure: IC50 {ic50} µM vs "
                f"free Cmax {free_cmax:.4f} µM = {gap:.1f}× gap. "
                f"Gap may be closeable via formulation, high-dose, or co-administration."
            ),
        }

    return {
        **base,
        "verdict": "PASS",
        "reason": f"Exposure feasible: {gap:.1f}× gap (within {conditional_threshold}× threshold)",
    }


def _to_float(v: Any) -> Optional[float]:
    """Safely coerce to float, returning None on failure."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ═══════════════════════════════════════════════════════════════════
# Gap 2: UI Display Contract
# ═══════════════════════════════════════════════════════════════════

# Evidence tier → human-readable display label
_TIER_DISPLAY = {
    "phase2_human": "Phase II Human Trial",
    "phase1_adjacent_strong_preclinical": "Phase I (Adjacent) + Strong Preclinical",
    "phase1_safety_only": "Phase I Safety Only (0 ORR)",
    "preclinical_formulation_in_progress": "Preclinical — Formulation In Progress",
    "epidemiologic_signal_only": "Epidemiologic Signal Only",
    "preclinical_mechanistic": "Preclinical Mechanistic Only",
    "insufficient": "Insufficient Evidence",
}

_TIER_BADGE = {
    "phase2_human": "🟢 Phase II",
    "phase1_adjacent_strong_preclinical": "🟡 Phase I+",
    "phase1_safety_only": "🟠 Safety Only",
    "preclinical_formulation_in_progress": "🟠 Preclinical",
    "epidemiologic_signal_only": "🔴 Epidemiologic",
    "preclinical_mechanistic": "🔴 Preclinical",
    "insufficient": "⛔ Insufficient",
}


def build_display_card(candidate: Dict[str, Any], feasibility_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a UI display contract for a drug card.

    Returns a dict with human-readable display fields:
        display_badge          – emoji + short tier label
        evidence_tier_label    – human-readable evidence description
        feasibility_label      – gap description with verdict
        show_combined_score    – whether to show the score (False if quarantined)
        show_mechanism_fit     – whether to show pathway alignment (False if quarantined)
        quarantine_reason      – why this drug is quarantined (None if not)
        kill_chain_action      – QUARANTINE | WATCH | CLEAR
        ruo_badge              – "⚠️ RUO — {reason}" or None
    """
    tier = candidate.get("evidence_tier", "")
    action = candidate.get("kill_chain_action", "WATCH")
    ruo = candidate.get("ruo_reasons", [])
    score_floor = candidate.get("score_floor")
    verdict = feasibility_result.get("verdict", "")
    gap = feasibility_result.get("gap_ratio")

    is_quarantined = (
        action in ("QUARANTINE", "WATCH_HISTORICAL")
        or score_floor == 0
        or verdict == "FAIL_EXPOSURE_MISMATCH"
    )

    # Feasibility label
    if verdict == "FAIL_EXPOSURE_MISMATCH" and gap:
        feasibility_label = f"Exposure Gap: {gap}× — Structurally Impossible"
    elif verdict == "CONDITIONAL_PASS" and gap:
        feasibility_label = f"Exposure Gap: {gap}× — Borderline (Closeable)"
    elif verdict == "PASS" and gap:
        feasibility_label = f"Exposure Gap: {gap}× — Feasible"
    elif verdict == "INSUFFICIENT_DATA":
        feasibility_label = "No Human PK Data — Cannot Compute"
    else:
        feasibility_label = "Not Assessed"

    # RUO badge
    ruo_badge = None
    if ruo:
        primary = ruo[0].replace("_", " ").title()
        ruo_badge = f"⚠️ RUO — {primary}"

    # Quarantine reason
    quarantine_reason = None
    if is_quarantined:
        reasons = []
        if verdict == "FAIL_EXPOSURE_MISMATCH":
            reasons.append(f"Exposure gap {gap}× exceeds threshold")
        if score_floor == 0:
            reasons.append("Score floor = 0 (structural)")
        if "no_human_pk_data" in ruo:
            reasons.append("No human PK data exists")
        quarantine_reason = "; ".join(reasons) if reasons else "Quarantined by kill chain policy"

    return {
        "display_badge": _TIER_BADGE.get(tier, "❓ Unknown"),
        "evidence_tier_label": _TIER_DISPLAY.get(tier, tier),
        "feasibility_label": feasibility_label,
        "show_combined_score": not is_quarantined,
        "show_mechanism_fit": not is_quarantined,
        "quarantine_reason": quarantine_reason,
        "kill_chain_action": action,
        "ruo_badge": ruo_badge,
    }


# ═══════════════════════════════════════════════════════════════════
# Gap 3: Override Enforcement
# ═══════════════════════════════════════════════════════════════════

class QuarantineOverrideException(Exception):
    """Raised when a quarantined drug is requested without proper authorization."""
    pass


def enforce_quarantine_override(
    candidate: Dict[str, Any],
    override_requested: bool = False,
    ind_number: Optional[str] = None,
    irb_approval: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Enforce quarantine override policy.

    A quarantined drug (score_floor=0, kill_chain_action=QUARANTINE)
    CANNOT be overridden unless:
    1. An IND number is provided (FDA Investigational New Drug application), OR
    2. An IRB approval number is documented (Institutional Review Board)

    Returns:
        Dict with override_granted (bool), authorization_type, and reason.

    Raises:
        QuarantineOverrideException if override is requested without authorization.
    """
    action = candidate.get("kill_chain_action", "WATCH")
    score_floor = candidate.get("score_floor")
    override_allowed = candidate.get("override_allowed", True)

    # Not quarantined — no enforcement needed
    if action != "QUARANTINE" and score_floor != 0:
        return {
            "override_granted": True,
            "authorization_type": "not_required",
            "reason": "Drug is not quarantined — no override needed",
        }

    # No override requested — return current state
    if not override_requested:
        return {
            "override_granted": False,
            "authorization_type": None,
            "reason": "Drug is quarantined. Override requires IND number or IRB approval.",
        }

    # Override explicitly disallowed by policy
    if override_allowed is False:
        raise QuarantineOverrideException(
            f"Override BLOCKED: {candidate.get('drug_name', 'unknown')} has override_allowed=False. "
            "This drug cannot be overridden under any circumstance."
        )

    # Check for proper authorization
    if ind_number:
        return {
            "override_granted": True,
            "authorization_type": "IND",
            "authorization_id": ind_number,
            "reason": f"Override granted under IND {ind_number}. Clinical justification documented.",
        }

    if irb_approval:
        return {
            "override_granted": True,
            "authorization_type": "IRB",
            "authorization_id": irb_approval,
            "reason": f"Override granted under IRB {irb_approval}. Compassionate use documented.",
        }

    # Override requested but no authorization
    raise QuarantineOverrideException(
        f"Clinical justification required for {candidate.get('drug_name', 'unknown')}. "
        "Provide IND number or IRB approval to override quarantine."
    )

