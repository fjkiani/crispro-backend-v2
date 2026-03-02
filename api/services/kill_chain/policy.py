"""
Kill Chain — State Machine (Policy)
=====================================
KillChainPolicy: implements the 2-of-3 resistance detection state machine.
compute_resistance_aware_score: trial-level scoring socket.

All signal thresholds, resistance vectors, and gene mappings live in
models.py and vectors.py — never in this file.
Adding a new signal type: add a constant in models.py, register evaluation
logic in _check_2of3 here.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone as _tz
from typing import Any, Dict, List, Optional, Tuple

from .models import (
    CA125Entry,
    CONFIDENCE_HIGH,
    CONFIDENCE_WATCH,
    HRDEntry,
    HRD_SHIFT_THRESHOLD,
    KillChainState,
    REPAIR_SHIFT_THRESHOLD,
    ResistanceClass,
    RESISTANCE_RISK_DEFAULT,
    RESISTANCE_RISK_DEFAULT_RUO,
    RESISTANCE_RISK_MODERATE,
    RESISTANCE_RISK_SEVERE,
    SIGNAL_CA125_RISING,
    SIGNAL_CTDNA_MRD,
    SIGNAL_HRD_SHIFT,
    SIGNAL_REPAIR_SHIFT,
)
from .vectors import (
    BASE_STRIKE_VECTOR,
    GENE_TO_RESISTANCE_CLASS,
    RESISTANCE_VECTOR_DELTAS,
)

logger = logging.getLogger(__name__)
_UTC = _tz.utc


class KillChainPolicy:
    """
    2-of-3 resistance detection state machine.

    Signal flags:
        CA125_RISING  → set when last 3 values strictly rise
        HRD_SHIFT     → hrd_score drops > 10 from baseline
        REPAIR_SHIFT  → repair_capacity changes > 0.2 from baseline
        CTDNA_MRD     → ctDNA/MRD rising or detected at concerning level

    2-of-4 rule:
        Any 2 of {CA125_RISING, HRD_SHIFT, REPAIR_SHIFT, CTDNA_MRD}
        → RESISTANCE_DETECTED (HIGH)
        Single signal alone → MONITORING (WATCH)

    resistance_risk_score: SAFETY score (1.0 = safe, 0.0 = high risk).
    Default = 0.5 (RUO). Changed ONLY on HIGH confirmation.
    """

    def __init__(self, patient_id: str = "ANON") -> None:
        self.patient_id                  = patient_id
        self.state                       = KillChainState.BASELINE
        self.ca125_history: List[CA125Entry] = []
        self.hrd_history:   List[HRDEntry]   = []
        self.resistance_events: List[Dict[str, Any]] = []
        self.current_resistance_class: Optional[ResistanceClass] = None

        self._active_signals: Dict[str, bool] = {
            SIGNAL_CA125_RISING: False,
            SIGNAL_HRD_SHIFT:    False,
            SIGNAL_REPAIR_SHIFT: False,
            SIGNAL_CTDNA_MRD:    False,
        }
        self._baseline_hrd:    Optional[float] = None
        self._baseline_repair: Optional[float] = None

        self._resistance_risk_score        = RESISTANCE_RISK_DEFAULT
        self._resistance_risk_is_default   = True
        self._resistance_risk_provenance: Dict[str, Any] = {
            "source": "default",
            "ruo":    True,
            "note":   "Neutral placeholder; not patient-derived until trigger fires",
        }

    # ── Public API ──────────────────────────────────────────────────────────────

    def add_ca125(self, value: float, date: str) -> Dict[str, Any]:
        """Append a CA-125 reading, update CA125_RISING flag, check 2-of-3."""
        self.ca125_history.append(CA125Entry(value=value, date=date))
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        self._evaluate_ca125_flag()
        event, confidence = self._check_2of3()

        return {
            "state":                        self.state.value,
            "ca125_added":                  {"value": value, "date": date},
            "active_signals":               dict(self._active_signals),
            "resistance_event":             event,
            "confidence":                   confidence,
            "resistance_risk_score":        self._resistance_risk_score,
            "resistance_risk_is_default":   self._resistance_risk_is_default,
            "resistance_risk_provenance":   self._resistance_risk_provenance,
        }

    def add_ctdna_signal(
        self, detected: bool, tier: str = "LOW", trend: str = "stable"
    ) -> Dict[str, Any]:
        """Record a ctDNA/MRD observation. Sets CTDNA_MRD flag if rising or high tier."""
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        ctdna_flagged = False
        if detected and (tier in ("HIGH", "INTERMEDIATE") or trend == "rising"):
            self._active_signals[SIGNAL_CTDNA_MRD] = True
            ctdna_flagged = True
            logger.info(
                f"[KillChain] CTDNA_MRD flag set — "
                f"tier={tier}, trend={trend}"
            )

        event, confidence = self._check_2of3()

        return {
            "state":                        self.state.value,
            "ctdna_signal":                 {"detected": detected, "tier": tier, "trend": trend},
            "ctdna_flagged":                ctdna_flagged,
            "active_signals":               dict(self._active_signals),
            "resistance_event":             event,
            "confidence":                   confidence,
            "resistance_risk_score":        self._resistance_risk_score,
            "resistance_risk_is_default":   self._resistance_risk_is_default,
            "resistance_risk_provenance":   self._resistance_risk_provenance,
        }

    def add_hrd_event(
        self, hrd_score: float, repair_capacity: float, date: str
    ) -> Dict[str, Any]:
        """Record an HRD + repair observation; set HRD_SHIFT / REPAIR_SHIFT flags."""
        self.hrd_history.append(
            HRDEntry(hrd_score=hrd_score, repair_capacity=repair_capacity, date=date)
        )
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        baseline_set = False
        hrd_delta:    Optional[float] = None
        repair_delta: Optional[float] = None
        hrd_flag   = False
        repair_flag = False

        if self._baseline_hrd is None:
            self._baseline_hrd    = hrd_score
            self._baseline_repair = repair_capacity
            baseline_set = True
        else:
            hrd_delta    = round(hrd_score    - self._baseline_hrd,          2)
            repair_delta = round(repair_capacity - (self._baseline_repair or 0.0), 3)

            if hrd_delta <= -HRD_SHIFT_THRESHOLD:
                self._active_signals[SIGNAL_HRD_SHIFT] = True
                hrd_flag = True
                logger.info(
                    f"[KillChain] HRD_SHIFT flagged — "
                    f"drop={hrd_delta:.1f}pts (baseline={self._baseline_hrd})"
                )

            if abs(repair_delta) > REPAIR_SHIFT_THRESHOLD:
                self._active_signals[SIGNAL_REPAIR_SHIFT] = True
                repair_flag = True
                logger.info(
                    f"[KillChain] REPAIR_SHIFT flagged — "
                    f"delta={repair_delta:.3f} (baseline={self._baseline_repair})"
                )

        event, confidence = self._check_2of3()
        watch_only = (hrd_flag or repair_flag) and confidence != CONFIDENCE_HIGH

        return {
            "state":                       self.state.value,
            "hrd_event":                   {"hrd_score": hrd_score, "repair_capacity": repair_capacity, "date": date},
            "baseline_set":                baseline_set,
            "hrd_delta":                   hrd_delta,
            "repair_delta":                repair_delta,
            "hrd_flag":                    hrd_flag,
            "repair_flag":                 repair_flag,
            "active_signals":              dict(self._active_signals),
            "watch_only":                  watch_only,
            "resistance_event":            event,
            "confidence":                  confidence,
            "resistance_risk_score":       self._resistance_risk_score,
            "resistance_risk_is_default":  self._resistance_risk_is_default,
            "resistance_risk_provenance":  self._resistance_risk_provenance,
        }

    def get_resistance_risk_score(self) -> Tuple[float, bool, Dict[str, Any]]:
        """Return (score, is_default, provenance).  Score: 1.0 = safe, 0.0 = high risk."""
        return (
            self._resistance_risk_score,
            self._resistance_risk_is_default,
            self._resistance_risk_provenance,
        )

    def get_resistance_class(self, new_variants: List[Dict[str, str]]) -> str:
        """Classify resistance mechanism from somatic/germline variant gene names."""
        for variant in new_variants:
            gene = variant.get("gene", "").upper()
            if gene in GENE_TO_RESISTANCE_CLASS:
                rc = GENE_TO_RESISTANCE_CLASS[gene]
                self.current_resistance_class = rc
                logger.info(f"[KillChain] Resistance class: {rc.value} (gene: {gene})")
                return rc.value
        self.current_resistance_class = ResistanceClass.UNKNOWN
        logger.info("[KillChain] Resistance class: UNKNOWN (no known genes in variants)")
        return ResistanceClass.UNKNOWN.value

    def get_next_strike_vector(self, resistance_class: str) -> Dict[str, Any]:
        """
        Derive the updated 7D SAE mechanism vector for trial re-ranking after resistance.

        Returns:
            {
                "sae_mechanism_vector": {ddr, mapk, pi3k, vegf, her2, io, efflux},
                "resistance_class": str,
                "delta_from_baseline": dict,
                "provenance": dict,
            }
        """
        rc = (
            ResistanceClass(resistance_class)
            if resistance_class in ResistanceClass._value2member_map_
            else ResistanceClass.UNKNOWN
        )
        next_vector = RESISTANCE_VECTOR_DELTAS.get(
            rc, RESISTANCE_VECTOR_DELTAS[ResistanceClass.UNKNOWN]
        ).copy()

        delta = {
            axis: round(next_vector[axis] - BASE_STRIKE_VECTOR.get(axis, 0.0), 3)
            for axis in next_vector
        }

        return {
            "sae_mechanism_vector": next_vector,
            "resistance_class":     rc.value,
            "delta_from_baseline":  delta,
            "provenance": {
                "source": "kill_chain_v1",
                "method": "deterministic_resistance_delta",
                "ruo":    True,
            },
        }

    # ── Internal ────────────────────────────────────────────────────────────────

    def _evaluate_ca125_flag(self) -> None:
        history = self.ca125_history
        if len(history) < 3:
            return
        last3 = [e.value for e in history[-3:]]
        if last3[0] < last3[1] < last3[2]:
            self._active_signals[SIGNAL_CA125_RISING] = True
            logger.info(f"[KillChain] CA125_RISING flag set — values={last3}")

    def _check_2of3(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """2-of-4 resistance detection: any 2 active signals → RESISTANCE_DETECTED."""
        if self.state == KillChainState.RESISTANCE_DETECTED:
            return None, None

        sigs = self._active_signals
        active_names = [k for k, v in sigs.items() if v]
        active_count = len(active_names)

        if active_count >= 2:
            return self._fire_resistance_high(active_names)

        if active_count == 1:
            logger.info(
                f"[KillChain] WATCH — insufficient signals ({active_names}); "
                "waiting for 2-of-4 confirmation"
            )
            return None, CONFIDENCE_WATCH

        return None, None

    def _fire_resistance_high(
        self, active_signals: List[str]
    ) -> Tuple[Dict[str, Any], str]:
        self.state = KillChainState.RESISTANCE_DETECTED

        last3 = [e.value for e in self.ca125_history[-3:]] if len(self.ca125_history) >= 3 else []
        rise_magnitude = 0.0
        if last3:
            rise_magnitude = (last3[-1] - last3[0]) / max(last3[0], 1.0)

        new_score = (
            RESISTANCE_RISK_SEVERE    # 0.2 — worst case
            if rise_magnitude >= 0.5 or len(active_signals) == 3
            else RESISTANCE_RISK_MODERATE  # 0.4
        )

        self._resistance_risk_score      = new_score
        self._resistance_risk_is_default = False
        self._resistance_risk_provenance = {
            "source":           "kill_chain_v1",
            "confidence":       CONFIDENCE_HIGH,
            "triggers":         active_signals,
            "ca125_values":     last3 or None,
            "rise_magnitude":   round(rise_magnitude, 3),
            "hrd_delta":        (
                round(self.hrd_history[-1].hrd_score - (self._baseline_hrd or 0), 2)
                if self.hrd_history and self._baseline_hrd is not None else None
            ),
            "repair_delta":     (
                round(self.hrd_history[-1].repair_capacity - (self._baseline_repair or 0), 3)
                if self.hrd_history and self._baseline_repair is not None else None
            ),
            "ruo":              True,
            "timestamp":        datetime.now(_UTC).isoformat(),
        }

        event = {
            "state":                      KillChainState.RESISTANCE_DETECTED.value,
            "confidence":                 CONFIDENCE_HIGH,
            "triggers":                   active_signals,
            "action":                     "rerank_trials",
            "resistance_risk_score":      new_score,
            "resistance_risk_is_default": False,
        }
        self.resistance_events.append(event)
        logger.warning(
            f"[KillChain] ⚠️ RESISTANCE DETECTED (HIGH) — "
            f"patient={self.patient_id} signals={active_signals} "
            f"→ resistance_risk_score={new_score}"
        )
        return event, CONFIDENCE_HIGH


# ── Trial Scoring Socket ────────────────────────────────────────────────────────

def compute_resistance_aware_score(
    trial: Dict[str, Any],
    kill_chain: Optional[KillChainPolicy],
) -> Dict[str, Any]:
    """
    Inject kill-chain resistance_risk_score into a trial and recompute holistic score.

    Designed to be called in routes.py final assembly instead of relying on the
    HolisticScoreService default 0.5.

    Returns the trial dict mutated with:
      - resistance_risk_score, resistance_risk_is_default, resistance_risk_provenance
      - holistic_score (recomputed: 0.4×mech + 0.3×elig + 0.15×pgx + 0.15×resist)
      - mechanism_rank_score (0.7×eligibility + 0.3×mechanism_fit)
    """
    e = trial.get("eligibility_score")  or 0.0
    m = trial.get("mechanism_fit_score") or 0.0
    trial["mechanism_rank_score"] = round(0.7 * e + 0.3 * m, 3)

    if kill_chain is None:
        rr = trial.get("resistance_risk_score") or RESISTANCE_RISK_DEFAULT
        trial.setdefault("resistance_risk_score",       rr)
        trial.setdefault("resistance_risk_is_default",  True)
        trial.setdefault("resistance_risk_provenance", {
            "source": "default", "ruo": True,
            "note":   "Neutral placeholder; kill chain not attached",
        })
        if trial.get("holistic_score") is None:
            pgx = trial.get("pgx_safety_score") or 1.0
            trial["holistic_score"]  = round(0.4*m + 0.3*e + 0.15*pgx + 0.15*rr, 3)
            trial["combined_score"]  = trial["holistic_score"]
            trial["match_score"]     = trial["holistic_score"]
        return trial

    rr, rr_is_default, rr_prov = kill_chain.get_resistance_risk_score()
    trial["resistance_risk_score"]      = rr
    trial["resistance_risk_is_default"] = rr_is_default
    trial["resistance_risk_provenance"] = rr_prov

    pgx      = trial.get("pgx_safety_score") or 1.0
    holistic = round(0.4*m + 0.3*e + 0.15*pgx + 0.15*rr, 3)
    trial["holistic_score"] = holistic
    trial["combined_score"] = holistic
    trial["match_score"]    = holistic

    if "scoring_breakdown" in trial:
        trial["scoring_breakdown"].update({
            "holistic_score":        holistic,
            "combined_score":        holistic,
            "resistance_risk_score": rr,
            "mechanism_rank_score":  trial["mechanism_rank_score"],
        })

    return trial
