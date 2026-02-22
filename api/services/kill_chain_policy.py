"""
Kill Chain Policy — Resistance State Machine (v1: 2-of-3 triggers)
====================================================================
Tracks CA-125 kinetics, HRD score shifts, and DNA repair capacity shifts.
Resistance is confirmed only when ≥2 of these 3 signals are active (2-of-3 rule).

Signal Flags (v1)
-----------------
    CA125_RISING    → 3 consecutive strictly-rising CA-125 values
    HRD_SHIFT       → hrd_score drops > 10 points from baseline
    REPAIR_SHIFT    → repair_capacity changes > 0.2 from baseline (any direction)

2-of-3 Rule
-----------
    ≥2 signals active AND CA125_RISING is one of them → RESISTANCE_DETECTED (HIGH)
    Only HRD_SHIFT or REPAIR_SHIFT (no CA125_RISING)  → stays MONITORING   (WATCH)
    Only CA125_RISING (no genomic signal)             → stays MONITORING   (WATCH)
      [note: v0 fired immediately; v1 requires confirmation — intentional regression
       for higher specificity. Override with min_signals=1 if v0 compat needed.]

State Transitions
-----------------
    BASELINE  →  MONITORING  (first CA-125 or HRD reading)
    MONITORING → RESISTANCE_DETECTED  (2-of-3 confirmed, HIGH)
    RESISTANCE_DETECTED → SWITCHING   (vector updated, re-rank triggered)

resistance_risk_score Convention (IMPORTANT — do not flip)
-----------------------------------------------------------
    Semantics: SAFETY score. 1.0 = safe/low-risk, 0.0 = high-risk.
    Role in holistic formula: additive (higher = better ranking).
    Before any trigger: 0.5 (neutral/RUO default — not patient-derived).
    After WATCH signal:  0.5 (unchanged; WATCH does NOT change the score).
    After HIGH confirm:  computed from severity (0.2–0.4), marked non-default.
    Never negative; never used as a risk multiplier — the formula already inverts
    by placing it in the weighted sum additively.

Path B contract (unchanged from v0)
------------------------------------
    combined_score        = holistic_score alias (4-component weighted sum)
    mechanism_rank_score  = 0.7×eligibility + 0.3×mechanism_fit
    holistic_weights      = {mechanism_fit:0.4, eligibility:0.3, pgx:0.15, resist:0.15}
    mechanism_rank_weights= {eligibility:0.70, mechanism_fit:0.30}

Research Use Only — Not for Clinical Decision Making
Owner: Zo (Execution Agent)
Date: 2026-02-19 (v1 extended)
"""

from dataclasses import dataclass, field
from datetime import datetime, UTC
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import logging

logger = logging.getLogger(__name__)

# ── State Enum ─────────────────────────────────────────────────────────────────

class KillChainState(str, Enum):
    BASELINE            = "baseline"
    STRIKE_ACTIVE       = "strike_active"
    MONITORING          = "monitoring"
    RESISTANCE_DETECTED = "resistance_detected"
    SWITCHING           = "switching"


# ── Resistance Classes ──────────────────────────────────────────────────────────

class ResistanceClass(str, Enum):
    BRCA_REVERSION        = "BRCA_REVERSION"
    CCNE1_AMPLIFICATION   = "CCNE1_AMPLIFICATION"
    PTEN_LOSS_BYPASS      = "PTEN_LOSS_BYPASS"
    UNKNOWN               = "UNKNOWN"


# ── CA-125 Entry ────────────────────────────────────────────────────────────────

@dataclass
class CA125Entry:
    value: float
    date: str   # ISO8601


# ── HRD / Repair Entry ───────────────────────────────────────────────────────────

@dataclass
class HRDEntry:
    hrd_score: float       # 0–100 (higher = more HRD; >42 = HRD-positive)
    repair_capacity: float # 0.0–1.0 (lower = less repair capacity)
    date: str              # ISO8601


# ── Active Signal Flags ──────────────────────────────────────────────────────────
# Used by 2-of-3 logic. Set True when threshold crossed.

SIGNAL_CA125_RISING = "CA125_RISING"     # 3 consecutive rises
SIGNAL_HRD_SHIFT    = "HRD_SHIFT"        # HRD score drop > 10 pts from baseline
SIGNAL_REPAIR_SHIFT = "REPAIR_SHIFT"     # repair_capacity change > 0.2 from baseline

# Thresholds
HRD_SHIFT_THRESHOLD    = 10.0   # points drop in hrd_score
REPAIR_SHIFT_THRESHOLD = 0.2    # absolute change in repair_capacity (any direction)

# Confidence levels emitted by 2-of-3 logic
CONFIDENCE_HIGH  = "HIGH"   # ≥2 signals, CA-125 is one of them
CONFIDENCE_WATCH = "WATCH"  # 1 signal only — continue monitoring


# ── Resistance Scoring Socket ───────────────────────────────────────────────────

# DEFAULT (neutral, RUO) — used before trigger
RESISTANCE_RISK_DEFAULT    = 0.5
RESISTANCE_RISK_DEFAULT_RUO = True

# Post-trigger values (1.0 = safe/low-risk, 0.0 = high-risk)
RESISTANCE_RISK_SEVERE     = 0.2   # high resistance probability → low safety score
RESISTANCE_RISK_MODERATE   = 0.4


# ── Baseline 7D SAE Vector Per Resistance Class ─────────────────────────────────
# Deterministic update rules: shift pathway weights toward known bypass pathway.

_BASE_STRIKE_VECTOR: Dict[str, float] = {
    "ddr": 0.8, "mapk": 0.1, "pi3k": 0.1,
    "vegf": 0.0, "her2": 0.0, "io": 0.3, "efflux": 0.0
}

_RESISTANCE_VECTOR_DELTAS: Dict[ResistanceClass, Dict[str, float]] = {
    ResistanceClass.BRCA_REVERSION: {
        # BRCA reversion → DDR pathway restored, shift to PI3K + IO
        "ddr": 0.3, "mapk": 0.1, "pi3k": 0.5,
        "vegf": 0.0, "her2": 0.0, "io": 0.5, "efflux": 0.1
    },
    ResistanceClass.CCNE1_AMPLIFICATION: {
        # Cyclin E1 → CDK2-driven, shift away from DDR to MAPK + vegf
        "ddr": 0.2, "mapk": 0.4, "pi3k": 0.2,
        "vegf": 0.3, "her2": 0.0, "io": 0.2, "efflux": 0.0
    },
    ResistanceClass.PTEN_LOSS_BYPASS: {
        # PTEN loss → PI3K/AKT hyperactivation
        "ddr": 0.3, "mapk": 0.2, "pi3k": 0.8,
        "vegf": 0.1, "her2": 0.0, "io": 0.2, "efflux": 0.0
    },
    ResistanceClass.UNKNOWN: {
        # Unknown → broad, slightly deprioritize DDR
        "ddr": 0.4, "mapk": 0.2, "pi3k": 0.3,
        "vegf": 0.1, "her2": 0.0, "io": 0.4, "efflux": 0.1
    }
}


# ── Gene → Resistance Class Heuristic ──────────────────────────────────────────

_GENE_TO_RESISTANCE_CLASS: Dict[str, ResistanceClass] = {
    "BRCA1":  ResistanceClass.BRCA_REVERSION,
    "BRCA2":  ResistanceClass.BRCA_REVERSION,
    "CCNE1":  ResistanceClass.CCNE1_AMPLIFICATION,
    "CDK2":   ResistanceClass.CCNE1_AMPLIFICATION,
    "PTEN":   ResistanceClass.PTEN_LOSS_BYPASS,
    "AKT1":   ResistanceClass.PTEN_LOSS_BYPASS,
    "PIK3CA": ResistanceClass.PTEN_LOSS_BYPASS,
}


# ── Kill Chain Policy ───────────────────────────────────────────────────────────

class KillChainPolicy:
    """
    State machine for 2-of-3 resistance detection.

    Signal flags:
        CA125_RISING  → set by _evaluate_ca125_flag() when last 3 values strictly rise
        HRD_SHIFT     → set by add_hrd_event() when hrd_score drops >10 from baseline
        REPAIR_SHIFT  → set by add_hrd_event() when repair_capacity changes >0.2 from baseline

    2-of-3 rule: CA125_RISING + (HRD_SHIFT | REPAIR_SHIFT) → RESISTANCE_DETECTED (HIGH)
    Single genomic signal alone → MONITORING (WATCH)

    resistance_risk_score: SAFETY score (1.0=safe, 0.0=high risk).
    Default = 0.5 (RUO). Changed to computed value ONLY on HIGH confirmation.
    WATCH signal alone does NOT change resistance_risk_score.
    """

    def __init__(self, patient_id: str = "ANON"):
        self.patient_id             = patient_id
        self.state                  = KillChainState.BASELINE
        self.ca125_history: List[CA125Entry] = []
        self.hrd_history:   List[HRDEntry]   = []
        self.resistance_events: List[Dict[str, Any]] = []
        self.current_resistance_class: Optional[ResistanceClass] = None

        # 2-of-3 signal flags
        self._active_signals: Dict[str, bool] = {
            SIGNAL_CA125_RISING: False,
            SIGNAL_HRD_SHIFT:    False,
            SIGNAL_REPAIR_SHIFT: False,
        }
        # HRD baseline (set on first reading)
        self._baseline_hrd: Optional[float]            = None
        self._baseline_repair: Optional[float]         = None

        # Resistance scoring socket
        self._resistance_risk_score = RESISTANCE_RISK_DEFAULT
        self._resistance_risk_is_default = True
        self._resistance_risk_provenance: Dict[str, Any] = {
            "source": "default",
            "ruo": True,
            "note": "Neutral placeholder; not patient-derived until trigger fires"
        }

    # ── Public API ──────────────────────────────────────────────────────────────

    def add_ca125(self, value: float, date: str) -> Dict[str, Any]:
        """
        Append a CA-125 reading, update CA125_RISING flag, and check 2-of-3.

        Returns structured event dict:
        {
            "state": <current state>,
            "ca125_added": {"value": float, "date": str},
            "active_signals": dict,
            "resistance_event": <event dict or None>,
            "confidence": "HIGH" | "WATCH" | None,
            "resistance_risk_score": float,
            "resistance_risk_is_default": bool,
            "resistance_risk_provenance": dict
        }
        """
        self.ca125_history.append(CA125Entry(value=value, date=date))
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        # Update CA125_RISING flag
        self._evaluate_ca125_flag()
        event, confidence = self._check_2of3()

        return {
            "state": self.state.value,
            "ca125_added": {"value": value, "date": date},
            "active_signals": dict(self._active_signals),
            "resistance_event": event,
            "confidence": confidence,
            "resistance_risk_score": self._resistance_risk_score,
            "resistance_risk_is_default": self._resistance_risk_is_default,
            "resistance_risk_provenance": self._resistance_risk_provenance,
        }

    def add_hrd_event(self, hrd_score: float, repair_capacity: float, date: str) -> Dict[str, Any]:
        """
        Record an HRD + repair capacity observation and evaluate 2-of-3.

        Baseline is set on first call. Subsequent calls compute deltas.

        Thresholds:
            HRD_SHIFT:    hrd_score drops > 10 pts from baseline
            REPAIR_SHIFT: |repair_capacity - baseline| > 0.2

        Returns structured event dict:
        {
            "state": <current state>,
            "hrd_event": {"hrd_score": float, "repair_capacity": float, "date": str},
            "baseline_set": bool,
            "hrd_delta": float | None,
            "repair_delta": float | None,
            "hrd_flag": bool,
            "repair_flag": bool,
            "active_signals": dict,
            "watch_only": bool,
            "resistance_event": <event dict or None>,
            "confidence": "HIGH" | "WATCH" | None,
            "resistance_risk_score": float,
            "resistance_risk_is_default": bool,
            "resistance_risk_provenance": dict
        }
        """
        self.hrd_history.append(HRDEntry(hrd_score=hrd_score, repair_capacity=repair_capacity, date=date))
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        baseline_set = False
        hrd_delta: Optional[float] = None
        repair_delta: Optional[float] = None
        hrd_flag = False
        repair_flag = False

        if self._baseline_hrd is None:
            # First reading → set baseline, no flags yet
            self._baseline_hrd     = hrd_score
            self._baseline_repair  = repair_capacity
            baseline_set = True
        else:
            hrd_delta    = round(hrd_score - self._baseline_hrd, 2)
            repair_delta = round(repair_capacity - (self._baseline_repair or 0.0), 3)

            # HRD_SHIFT: score dropped more than threshold
            if hrd_delta <= -HRD_SHIFT_THRESHOLD:
                self._active_signals[SIGNAL_HRD_SHIFT] = True
                hrd_flag = True
                logger.info(
                    f"[KillChain] HRD_SHIFT flagged — drop={hrd_delta:.1f}pts "
                    f"(baseline={self._baseline_hrd}, current={hrd_score})"
                )

            # REPAIR_SHIFT: absolute change exceeds threshold (any direction)
            if abs(repair_delta) > REPAIR_SHIFT_THRESHOLD:
                self._active_signals[SIGNAL_REPAIR_SHIFT] = True
                repair_flag = True
                logger.info(
                    f"[KillChain] REPAIR_SHIFT flagged — delta={repair_delta:.3f} "
                    f"(baseline={self._baseline_repair}, current={repair_capacity})"
                )

        event, confidence = self._check_2of3()

        # WATCH notice: genomic signal present but not yet enough for HIGH
        watch_only = (hrd_flag or repair_flag) and confidence != CONFIDENCE_HIGH

        return {
            "state": self.state.value,
            "hrd_event": {"hrd_score": hrd_score, "repair_capacity": repair_capacity, "date": date},
            "baseline_set": baseline_set,
            "hrd_delta": hrd_delta,
            "repair_delta": repair_delta,
            "hrd_flag": hrd_flag,
            "repair_flag": repair_flag,
            "active_signals": dict(self._active_signals),
            "watch_only": watch_only,
            "resistance_event": event,
            "confidence": confidence,
            "resistance_risk_score": self._resistance_risk_score,
            "resistance_risk_is_default": self._resistance_risk_is_default,
            "resistance_risk_provenance": self._resistance_risk_provenance,
        }

    def get_resistance_risk_score(self) -> Tuple[float, bool, Dict[str, Any]]:
        """
        Returns (score, is_default, provenance).

        Score semantics: 1.0 = safe/low risk, 0.0 = high risk.
        is_default = True means score is RUO neutral (0.5), not patient-derived.
        """
        return (
            self._resistance_risk_score,
            self._resistance_risk_is_default,
            self._resistance_risk_provenance
        )

    def get_resistance_class(self, new_variants: List[Dict[str, str]]) -> str:
        """
        Classify resistance mechanism from new somatic/germline variants.

        Args:
            new_variants: list of {"gene": str, ...} dicts

        Returns:
            ResistanceClass string (e.g., "BRCA_REVERSION")
        """
        for variant in new_variants:
            gene = variant.get("gene", "").upper()
            if gene in _GENE_TO_RESISTANCE_CLASS:
                rc = _GENE_TO_RESISTANCE_CLASS[gene]
                self.current_resistance_class = rc
                logger.info(f"[KillChain] Resistance class: {rc.value} (gene: {gene})")
                return rc.value

        self.current_resistance_class = ResistanceClass.UNKNOWN
        logger.info(f"[KillChain] Resistance class: UNKNOWN (no known genes in variants)")
        return ResistanceClass.UNKNOWN.value

    def get_next_strike_vector(self, resistance_class: str) -> Dict[str, Any]:
        """
        Derive updated 7D SAE vector for trial re-ranking after resistance.

        Returns:
        {
            "sae_mechanism_vector": {ddr, mapk, pi3k, vegf, her2, io, efflux},
            "resistance_class": str,
            "delta_from_baseline": dict,
            "provenance": dict
        }
        """
        rc = ResistanceClass(resistance_class) if resistance_class in ResistanceClass._value2member_map_ else ResistanceClass.UNKNOWN
        next_vector = _RESISTANCE_VECTOR_DELTAS.get(rc, _RESISTANCE_VECTOR_DELTAS[ResistanceClass.UNKNOWN]).copy()

        delta = {
            axis: round(next_vector[axis] - _BASE_STRIKE_VECTOR.get(axis, 0.0), 3)
            for axis in next_vector
        }

        return {
            "sae_mechanism_vector": next_vector,
            "resistance_class": rc.value,
            "delta_from_baseline": delta,
            "provenance": {
                "source": "kill_chain_v0",
                "method": "deterministic_resistance_delta",
                "ruo": True
            }
        }

    # ── Internal ────────────────────────────────────────────────────────────────

    def _evaluate_ca125_flag(self) -> None:
        """
        Update CA125_RISING flag based on last 3 history entries.
        Does NOT directly transition state — that is _check_2of3()'s job.
        """
        history = self.ca125_history
        if len(history) < 3:
            return
        last3 = [e.value for e in history[-3:]]
        if last3[0] < last3[1] < last3[2]:
            self._active_signals[SIGNAL_CA125_RISING] = True
            logger.info(f"[KillChain] CA125_RISING flag set — values={last3}")

    def _check_2of3(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        2-of-3 evaluation. Only fires when already MONITORING (not already DETECTED).

        Rules:
            CA125_RISING + (HRD_SHIFT | REPAIR_SHIFT) → HIGH → RESISTANCE_DETECTED
            Only genomic (no CA125) → WATCH → stay MONITORING
            Only CA125 (no genomic)  → WATCH → stay MONITORING

        Returns (event_dict | None, confidence | None).
        """
        if self.state == KillChainState.RESISTANCE_DETECTED:
            # Already fired — do not re-fire
            return None, None

        sigs = self._active_signals
        ca125_up = sigs[SIGNAL_CA125_RISING]
        genomic   = sigs[SIGNAL_HRD_SHIFT] or sigs[SIGNAL_REPAIR_SHIFT]
        active_names = [k for k, v in sigs.items() if v]

        # HIGH: CA-125 + at least one genomic signal
        if ca125_up and genomic:
            return self._fire_resistance_high(active_names)

        # WATCH: single signal (either type)
        if ca125_up or genomic:
            logger.info(
                f"[KillChain] WATCH — insufficient signals ({active_names}); "
                f"waiting for 2-of-3 confirmation"
            )
            return None, CONFIDENCE_WATCH

        return None, None

    def _fire_resistance_high(self, active_signals: List[str]) -> Tuple[Dict[str, Any], str]:
        """
        Confirms RESISTANCE_DETECTED with HIGH confidence.
        Updates resistance_risk_score to computed (non-default) value.
        """
        self.state = KillChainState.RESISTANCE_DETECTED

        # CA-125 rise magnitude for severity
        last3 = [e.value for e in self.ca125_history[-3:]] if len(self.ca125_history) >= 3 else []
        rise_magnitude = 0.0
        if last3:
            rise_magnitude = (last3[-1] - last3[0]) / max(last3[0], 1.0)

        # Severity → resistance_risk_score (safety convention: lower = worse)
        if rise_magnitude >= 0.5 or len(active_signals) == 3:  # all 3 firing = worst case
            new_score = RESISTANCE_RISK_SEVERE    # 0.2
        else:
            new_score = RESISTANCE_RISK_MODERATE  # 0.4

        self._resistance_risk_score       = new_score
        self._resistance_risk_is_default  = False
        self._resistance_risk_provenance  = {
            "source":     "kill_chain_v0",
            "confidence": CONFIDENCE_HIGH,
            "triggers":   active_signals,
            "ca125_values": last3 if last3 else None,
            "rise_magnitude": round(rise_magnitude, 3),
            "hrd_delta":    round(self.hrd_history[-1].hrd_score - (self._baseline_hrd or 0), 2)
                            if self.hrd_history and self._baseline_hrd is not None else None,
            "repair_delta": round(self.hrd_history[-1].repair_capacity - (self._baseline_repair or 0), 3)
                            if self.hrd_history and self._baseline_repair is not None else None,
            "ruo":        True,
            "timestamp":  datetime.now(UTC).isoformat(),
        }

        event = {
            "state":                KillChainState.RESISTANCE_DETECTED.value,
            "confidence":           CONFIDENCE_HIGH,
            "triggers":             active_signals,
            "action":               "rerank_trials",
            "resistance_risk_score": new_score,
            "resistance_risk_is_default": False,
        }
        self.resistance_events.append(event)
        logger.warning(
            f"[KillChain] ⚠️ RESISTANCE DETECTED (HIGH) — patient={self.patient_id} "
            f"signals={active_signals} → resistance_risk_score={new_score}"
        )
        return event, CONFIDENCE_HIGH


# ── Scoring Socket ──────────────────────────────────────────────────────────────

def compute_resistance_aware_score(
    trial: Dict[str, Any],
    kill_chain: Optional[KillChainPolicy],
) -> Dict[str, Any]:
    """
    Inject kill-chain resistance_risk_score into trial before holistic re-scoring.

    Designed to be called inside routes.py final assembly instead of relying
    on the HolisticScoreService default 0.5.

    Returns the trial dict mutated with:
    - resistance_risk_score: float (computed or default)
    - resistance_risk_is_default: bool
    - resistance_risk_provenance: dict
    - holistic_score: recomputed if resistance_risk_score changed
    - mechanism_rank_score: 0.7×eligibility + 0.3×mechanism_fit (Path B field)
    """
    # Path B: expose mechanism_rank_score separately
    e = trial.get("eligibility_score") or 0.0
    m = trial.get("mechanism_fit_score") or 0.0
    mechanism_rank_score = round(0.7 * e + 0.3 * m, 3)
    trial["mechanism_rank_score"] = mechanism_rank_score

    if kill_chain is None:
        rr_score = trial.get("resistance_risk_score") or RESISTANCE_RISK_DEFAULT
        trial.setdefault("resistance_risk_score", rr_score)
        trial.setdefault("resistance_risk_is_default", True)
        trial.setdefault("resistance_risk_provenance", {
            "source": "default", "ruo": True,
            "note": "Neutral placeholder; kill chain not attached"
        })
        # Compute holistic even in null mode so return value is usable
        if trial.get("holistic_score") is None:
            pgx = trial.get("pgx_safety_score") or 1.0
            holistic = round(0.4 * m + 0.3 * e + 0.15 * pgx + 0.15 * rr_score, 3)
            trial["holistic_score"] = holistic
            trial["combined_score"] = holistic
            trial["match_score"] = holistic
        return trial

    rr_score, rr_is_default, rr_prov = kill_chain.get_resistance_risk_score()
    trial["resistance_risk_score"] = rr_score
    trial["resistance_risk_is_default"] = rr_is_default
    trial["resistance_risk_provenance"] = rr_prov

    # Recompute holistic_score with real resistance component
    # Formula: (0.4 × mech) + (0.3 × elig) + (0.15 × pgx) + (0.15 × resist)
    pgx = trial.get("pgx_safety_score") or 1.0
    holistic = round(
        0.4 * m + 0.3 * e + 0.15 * pgx + 0.15 * rr_score,
        3
    )
    trial["holistic_score"] = holistic
    # Path B: combined_score stays as holistic alias
    trial["combined_score"] = holistic
    trial["match_score"] = holistic

    # Update scoring_breakdown to stay consistent
    if "scoring_breakdown" in trial:
        trial["scoring_breakdown"].update({
            "holistic_score": holistic,
            "combined_score": holistic,
            "resistance_risk_score": rr_score,
            "mechanism_rank_score": mechanism_rank_score,
        })

    return trial
