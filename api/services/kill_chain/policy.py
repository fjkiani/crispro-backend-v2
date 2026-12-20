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
    HRD_SUM_THRESHOLD,
    HRD_SUM_HIGH_CONFIDENCE,
    KillChainState,
    PFI_REVERSION_CURVE,
    REPAIR_SHIFT_THRESHOLD,
    ResistanceClass,
    RESISTANCE_RISK_DEFAULT,
    RESISTANCE_RISK_DEFAULT_RUO,
    RESISTANCE_RISK_MODERATE,
    RESISTANCE_RISK_SEVERE,
    BRIDGE_CALIBRATION_STATUS,
    BRIDGE_DELTA_D1_DDR_RS_CTDNA,
    BRIDGE_DELTA_D1_DDR_RS_REPAIR_OR_HRD,
    BRIDGE_DELTA_D1_DDR_RS_SLC31A1,
    BRIDGE_DELTA_D5_IO_CTDNA,
    BRIDGE_DELTA_D8_ANGIO_CA125_RISING,
    BRIDGE_DELTA_D8_ANGIO_NRF2,
    BRIDGE_G_CONTRA_DEFAULT_MAX,
    BRIDGE_G_CONTRA_DEFAULT_NRF2_MIN,
    BRIDGE_G_CONTRA_PARP_MIN,
    BRIDGE_G_CONTRA_PLATINUM_MIN,
    BRIDGE_PFI_PARP_FLOOR_MIN,
    BRIDGE_PFI_REVERSION_PROB_THRESHOLD,
    SIGNAL_CA125_RISING,
    SIGNAL_CTDNA_MRD,
    SIGNAL_HRD_BASELINE,
    SIGNAL_HRD_SHIFT,
    SIGNAL_REPAIR_SHIFT,
    SIGNAL_SLFN11_PRIOR,
    SLFN11_METHYLATION_THRESHOLD,
    SLFN11_POPULATION_SILENCING_RATE,
    SIGNAL_NRF2_ACTIVATION,
    SIGNAL_SLC31A1_LOSS,
    SIGNAL_EVO2_C_PHENOCOPY,
    SIGNAL_EVO2_D_RESISTANT,
    SLC31A1_LOG2FC_THRESHOLD,
    BASELINE_SIGNALS,
    ACTIVE_SIGNALS,
    CONFIDENCE_INTAKE_RISK,
    SIGNAL_DIRECTION,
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
        CA125_RISING    → set when last 3 values strictly rise
        HRD_SHIFT       → hrd_score drops > 10 from baseline
        REPAIR_SHIFT    → repair_capacity changes > 0.2 from baseline
        CTDNA_MRD       → ctDNA/MRD rising or detected at concerning level
        HRD_BASELINE    → HRD_sum < 42 at intake (HR-proficient, PARPi-resistant)
        SLFN11_PRIOR    → SLFN11 silenced (methylation data or population prior)

    2-of-N rule:
        Any 2 of {CA125_RISING, HRD_SHIFT, REPAIR_SHIFT, CTDNA_MRD,
                  HRD_BASELINE, SLFN11_PRIOR}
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
            SIGNAL_CA125_RISING:  False,
            SIGNAL_HRD_SHIFT:    False,
            SIGNAL_REPAIR_SHIFT: False,
            SIGNAL_CTDNA_MRD:    False,
            SIGNAL_HRD_BASELINE: False,
            SIGNAL_SLFN11_PRIOR: False,
            SIGNAL_NRF2_ACTIVATION: False,
            SIGNAL_SLC31A1_LOSS: False,
            SIGNAL_EVO2_C_PHENOCOPY: False,
            SIGNAL_EVO2_D_RESISTANT: False,
        }
        self._evo2_gate: Optional[Dict[str, Any]] = None
        self._baseline_hrd:    Optional[float] = None
        self._baseline_repair: Optional[float] = None
        self._hrd_sum:         Optional[float] = None
        self._slfn11_beta:     Optional[float] = None
        self._pfi_months:      Optional[float] = None

        self._resistance_risk_score        = RESISTANCE_RISK_DEFAULT
        self._resistance_risk_is_default   = True
        self._intake_risk_flag             = False
        self.all_resistance_classes: list   = []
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

        if self._baseline_repair is None:
            self._baseline_repair = repair_capacity
            baseline_set = True

        if hrd_score is not None:
            if self._baseline_hrd is None:
                self._baseline_hrd = hrd_score
            else:
                hrd_delta = round(hrd_score - self._baseline_hrd, 2)
                if hrd_delta <= -HRD_SHIFT_THRESHOLD:
                    self._active_signals[SIGNAL_HRD_SHIFT] = True
                    hrd_flag = True
                    logger.info(
                        f"[KillChain] HRD_SHIFT flagged — "
                        f"drop={hrd_delta:.1f}pts (baseline={self._baseline_hrd})"
                    )

        if self._baseline_repair is not None:
            repair_delta = round(repair_capacity - self._baseline_repair, 3)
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
            "resistance_risk_provenance":  self._resistance_risk_provenance,
        }

    def add_repair_shift(
        self, repair_capacity: float, date: str
    ) -> Dict[str, Any]:
        """Record a standalone repair-capacity observation; set REPAIR_SHIFT flag if delta > 0.2."""
        self.hrd_history.append(
            HRDEntry(hrd_score=None, repair_capacity=repair_capacity, date=date)
        )
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        baseline_set = False
        repair_delta: Optional[float] = None
        repair_flag = False

        if self._baseline_repair is None:
            self._baseline_repair = repair_capacity
            baseline_set = True
        else:
            repair_delta = round(repair_capacity - self._baseline_repair, 3)
            if abs(repair_delta) > REPAIR_SHIFT_THRESHOLD:
                self._active_signals[SIGNAL_REPAIR_SHIFT] = True
                repair_flag = True
                logger.info(
                    f"[KillChain] REPAIR_SHIFT flagged (standalone) — "
                    f"delta={repair_delta:.3f} (baseline={self._baseline_repair})"
                )

        event, confidence = self._check_2of3()
        watch_only = repair_flag and confidence != CONFIDENCE_HIGH

        return {
            "state":                       self.state.value,
            "repair_event":                {"repair_capacity": repair_capacity, "date": date},
            "baseline_set":                baseline_set,
            "repair_delta":                repair_delta,
            "repair_flag":                 repair_flag,
            "active_signals":              dict(self._active_signals),
            "watch_only":                  watch_only,
            "resistance_event":            event,
            "confidence":                  confidence,
            "resistance_risk_score":       self._resistance_risk_score,
            "resistance_risk_provenance":  self._resistance_risk_provenance,
        }

    def get_resistance_risk_score(self) -> Tuple[float, bool, Dict[str, Any]]:
        """Return (score, is_default, provenance).  Score: 1.0 = safe, 0.0 = high risk."""
        return (
            self._resistance_risk_score,
            self._resistance_risk_is_default,
            self._resistance_risk_provenance,
        )

    def set_hrd_baseline(self, hrd_sum: float) -> Dict[str, Any]:
        """
        Set HRD composite score at patient intake.
        If HRD_sum < 42, patient is HR-proficient → predicted PARPi-resistant.
        Sets SIGNAL_HRD_BASELINE flag and triggers 2-of-N check.

        Args:
            hrd_sum: NtAI + LST + HRD-LOH composite score
                     (Marquard 2015, Myriad MyChoice convention)

        Returns:
            Event dict with baseline classification.
        """
        self._hrd_sum = hrd_sum
        hr_proficient = hrd_sum < HRD_SUM_THRESHOLD  # < 42

        if hr_proficient:
            self._active_signals[SIGNAL_HRD_BASELINE] = True
            logger.info(
                f"[KillChain] HRD_BASELINE flag SET — HRD_sum={hrd_sum:.1f} "
                f"< {HRD_SUM_THRESHOLD} (HR-proficient, predicted PARPi-resistant)"
            )
        else:
            logger.info(
                f"[KillChain] HRD_sum={hrd_sum:.1f} ≥ {HRD_SUM_THRESHOLD} "
                f"(HRD+, PARPi-sensitive baseline)"
            )

        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        event, confidence = self._check_2of3()

        return {
            "state":            self.state.value,
            "hrd_sum":          hrd_sum,
            "hr_proficient":    hr_proficient,
            "hrd_baseline_flag": self._active_signals[SIGNAL_HRD_BASELINE],
            "active_signals":   dict(self._active_signals),
            "resistance_event": event,
            "confidence":       confidence,
        }

    def set_slfn11_prior(
        self,
        methylation_beta: Optional[float] = None,
        use_population_prior: bool = False,
    ) -> Dict[str, Any]:
        """
        Set SLFN11 silencing signal.

        If methylation data is available, use the actual beta value.
        If not, optionally apply population prior (33.6% of OV patients
        have SLFN11 silenced, per GEO GSE65820 cg18608055).

        Args:
            methylation_beta: SLFN11 promoter methylation beta value (0-1).
                              If > 0.5, SLFN11 is considered silenced.
            use_population_prior: If True and no beta provided, apply
                                  33.6% population base rate as a soft signal.

        Returns:
            Event dict with SLFN11 classification.
        """
        silenced = False
        signal_source = "none"

        if methylation_beta is not None:
            self._slfn11_beta = methylation_beta
            silenced = methylation_beta > SLFN11_METHYLATION_THRESHOLD
            signal_source = "patient_methylation"
            logger.info(
                f"[KillChain] SLFN11 β={methylation_beta:.3f} "
                f"{'SILENCED' if silenced else 'EXPRESSED'}"
            )
        elif use_population_prior:
            signal_source = "population_prior"
            # Don't auto-flag from population prior alone — it's probabilistic
            # Instead, store the probability for downstream scoring
            logger.info(
                f"[KillChain] SLFN11 population prior applied: "
                f"{SLFN11_POPULATION_SILENCING_RATE:.1%} silencing rate"
            )

        if silenced:
            self._active_signals[SIGNAL_SLFN11_PRIOR] = True
            # Also auto-classify as SLFN11_SILENCING if no other class set
            if self.current_resistance_class is None:
                self.current_resistance_class = ResistanceClass.SLFN11_SILENCING

        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        event, confidence = self._check_2of3()

        return {
            "state":              self.state.value,
            "slfn11_silenced":    silenced,
            "methylation_beta":   methylation_beta,
            "signal_source":      signal_source,
            "population_prior":   SLFN11_POPULATION_SILENCING_RATE if use_population_prior else None,
            "slfn11_flag":        self._active_signals[SIGNAL_SLFN11_PRIOR],
            "active_signals":     dict(self._active_signals),
            "resistance_event":   event,
            "confidence":         confidence,
        }

    def get_pfi_reversion_risk(self, pfi_months: float) -> Dict[str, Any]:
        """
        Estimate reversion probability from platinum-free interval.

        Uses the ARIEL2-derived PFI→reversion curve (Lin KK 2019):
        shorter PFI → higher probability of acquiring BRCA reversion
        on subsequent PARPi therapy.

        Args:
            pfi_months: Platinum-free interval in months.

        Returns:
            Dict with reversion probability and risk tier.
        """
        self._pfi_months = pfi_months

        # Lookup: find the first threshold the PFI falls into
        reversion_prob = 0.05  # default (highly sensitive)
        for threshold_months in sorted(PFI_REVERSION_CURVE.keys()):
            if pfi_months <= threshold_months:
                reversion_prob = PFI_REVERSION_CURVE[threshold_months]
                break

        risk_tier = (
            "VERY_HIGH" if reversion_prob >= 0.50 else
            "HIGH"      if reversion_prob >= 0.30 else
            "MODERATE"  if reversion_prob >= 0.15 else
            "LOW"
        )

        logger.info(
            f"[KillChain] PFI={pfi_months:.1f}m → reversion_prob={reversion_prob:.0%} "
            f"(tier={risk_tier})"
        )

        return {
            "pfi_months":       pfi_months,
            "reversion_prob":   reversion_prob,
            "risk_tier":        risk_tier,
            "curve_source":     "ARIEL2 (Lin KK 2019, PMID:30425037)",
            "note":             "Empirical mapping — not a validated clinical calculator",
        }

    def add_nrf2_signal(self, triggered: bool) -> Dict[str, Any]:
        """Set NRF2_ACTIVATION flag and trigger 2-of-N check."""
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        if triggered:
            self._active_signals[SIGNAL_NRF2_ACTIVATION] = True
            logger.info("[KillChain] NRF2_ACTIVATION flag set")
        
        event, confidence = self._check_2of3()
        return {
            "state": self.state.value,
            "active_signals": dict(self._active_signals),
            "resistance_event": event,
            "confidence": confidence,
            "resistance_risk_score":      self._resistance_risk_score,
            "resistance_risk_provenance": self._resistance_risk_provenance,
        }

    def export_therapy_fit_bridge(self) -> Dict[str, Any]:
        """Deterministic Therapy Fit v4 bridge: 8D deltas, G_contra flags, provenance (RUO)."""
        fired = {k: v for k, v in self._active_signals.items() if v}
        delta: Dict[str, float] = {}
        g_contra: Dict[str, float] = {"default": BRIDGE_G_CONTRA_DEFAULT_MAX}
        parp_resistance = False
        platinum_resistance = False

        if fired.get(SIGNAL_REPAIR_SHIFT) or fired.get(SIGNAL_HRD_SHIFT):
            delta["d1_ddr_rs"] = (
                delta.get("d1_ddr_rs", 0.0) + BRIDGE_DELTA_D1_DDR_RS_REPAIR_OR_HRD
            )
            parp_resistance = True
            g_contra["PARP_Inhibitor"] = min(
                g_contra.get("PARP_Inhibitor", BRIDGE_G_CONTRA_DEFAULT_MAX),
                BRIDGE_G_CONTRA_PARP_MIN,
            )

        if fired.get(SIGNAL_EVO2_D_RESISTANT):
            parp_resistance = True
            g_contra["PARP_Inhibitor"] = min(
                g_contra.get("PARP_Inhibitor", BRIDGE_G_CONTRA_DEFAULT_MAX),
                BRIDGE_G_CONTRA_PARP_MIN,
            )

        if fired.get(SIGNAL_CA125_RISING):
            delta["d8_angio_metabolic_safety"] = (
                delta.get("d8_angio_metabolic_safety", 0.0) + BRIDGE_DELTA_D8_ANGIO_CA125_RISING
            )

        if fired.get(SIGNAL_CTDNA_MRD):
            delta["d5_io_effector"] = (
                delta.get("d5_io_effector", 0.0) + BRIDGE_DELTA_D5_IO_CTDNA
            )
            delta["d1_ddr_rs"] = delta.get("d1_ddr_rs", 0.0) + BRIDGE_DELTA_D1_DDR_RS_CTDNA

        if fired.get(SIGNAL_NRF2_ACTIVATION):
            delta["d8_angio_metabolic_safety"] = (
                delta.get("d8_angio_metabolic_safety", 0.0) + BRIDGE_DELTA_D8_ANGIO_NRF2
            )
            g_contra["default"] = min(
                g_contra["default"], BRIDGE_G_CONTRA_DEFAULT_NRF2_MIN
            )

        if fired.get(SIGNAL_SLC31A1_LOSS):
            delta["d1_ddr_rs"] = delta.get("d1_ddr_rs", 0.0) + BRIDGE_DELTA_D1_DDR_RS_SLC31A1
            platinum_resistance = True
            g_contra["Platinum_Carbo_Cis"] = min(
                g_contra.get("Platinum_Carbo_Cis", BRIDGE_G_CONTRA_DEFAULT_MAX),
                BRIDGE_G_CONTRA_PLATINUM_MIN,
            )
            g_contra["FOLFOX_Oxaliplatin"] = min(
                g_contra.get("FOLFOX_Oxaliplatin", BRIDGE_G_CONTRA_DEFAULT_MAX),
                BRIDGE_G_CONTRA_PLATINUM_MIN,
            )

        pfi_block: Optional[Dict[str, Any]] = None
        if self._pfi_months is not None:
            pfi_block = self.get_pfi_reversion_risk(self._pfi_months)
            rev_prob = float(pfi_block.get("reversion_prob") or 0.0)
            if rev_prob >= BRIDGE_PFI_REVERSION_PROB_THRESHOLD:
                parp_resistance = True
                g_contra["PARP_Inhibitor"] = min(
                    g_contra.get("PARP_Inhibitor", BRIDGE_G_CONTRA_DEFAULT_MAX),
                    max(BRIDGE_PFI_PARP_FLOOR_MIN, 1.0 - rev_prob),
                )

        return {
            "source": "kill_chain_policy_v1",
            "ruo": True,
            "calibration_status": BRIDGE_CALIBRATION_STATUS,
            "active_signals": fired,
            "patient_8d_delta": {k: round(v, 4) for k, v in delta.items()},
            "g_contra": {k: round(v, 4) for k, v in g_contra.items()},
            "parp_resistance_flag": parp_resistance,
            "platinum_resistance_flag": platinum_resistance,
            "pfi_reversion": pfi_block,
            "provenance": {
                "patient_id": self.patient_id,
                "state": self.state.value,
                "resistance_risk_score": self._resistance_risk_score,
                "timestamp": datetime.now(_UTC).isoformat(),
            },
        }

    def add_slc31a1_signal(self, log2fc: float) -> Dict[str, Any]:
        """Set SIGNAL_SLC31A1_LOSS if log2fc < SLC31A1_LOG2FC_THRESHOLD."""
        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        flagged = False
        if log2fc <= SLC31A1_LOG2FC_THRESHOLD:
            self._active_signals[SIGNAL_SLC31A1_LOSS] = True
            flagged = True
            logger.info(f"[KillChain] SLC31A1_LOSS flagged — log2fc={log2fc}")
            
        event, confidence = self._check_2of3()
        return {
            "state": self.state.value,
            "slc31a1_flagged": flagged,
            "log2fc": log2fc,
            "active_signals": dict(self._active_signals),
            "resistance_event": event,
            "confidence": confidence,
            "resistance_risk_score":      self._resistance_risk_score,
            "resistance_risk_provenance": self._resistance_risk_provenance,
        }


    # Severity priority ordering: higher index = higher severity.
    # Used to pick the primary class when a patient has multiple resistance mechanisms.
    RESISTANCE_CLASS_PRIORITY = [
        ResistanceClass.UNKNOWN,
        ResistanceClass.SLFN11_SILENCING,
        ResistanceClass.ANTIGEN_PRESENTATION_LOSS,
        ResistanceClass.DRUG_EFFLUX,
        ResistanceClass.DRUG_UPTAKE_LOSS,
        ResistanceClass.NRF2_ACTIVATION,
        ResistanceClass.LINEAGE_PLASTICITY,
        ResistanceClass.PTEN_LOSS_BYPASS,
        ResistanceClass.HR_RESTORATION_NON_REVERSION,
        ResistanceClass.CCNE1_AMPLIFICATION,
        ResistanceClass.CDK12_TDP,
        ResistanceClass.BRCA_REVERSION,
    ]

    def apply_evo2_gate(
        self,
        ddr_mutations: Optional[List[str]] = None,
        hrd_sum: Optional[float] = None,
        *,
        scenario_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Feed Evo2+Gates C_PHENOCOPY / D_RESISTANT into the 2-of-N signal set.

        Imports validated scenario codes from ``evo2_gates_service`` so genomic
        pathogenicity participates in Kill Chain evaluation (not gene-name
        heuristics alone).
        """
        from api.services.evo2_gates_service import (
            SCENARIO_C,
            SCENARIO_D,
            get_evo2_gates_service,
        )

        code_c = SCENARIO_C["code"]  # C_PHENOCOPY
        code_d = SCENARIO_D["code"]  # D_RESISTANT

        if scenario_code:
            gate = {
                "scenario_code": scenario_code,
                "source": "explicit_scenario_code",
            }
        elif hrd_sum is None:
            gate = {
                "scenario_code": "NOT_ASSESSABLE_MISSING_HRD",
                "source": "fail_closed_missing_hrd",
            }
            logger.info(
                "[KillChain] Evo2 gate fail-closed — HRD missing, not assessable"
            )
            # Do not mutate _evo2_gate or Evo2 signal flags when HRD is absent.
            return {
                "state": self.state.value,
                "confidence": None,
                "evo2_gate": gate,
                "active_signals": dict(self._active_signals),
                "resistance_event": None,
                "resistance_risk_score": self._resistance_risk_score,
            }
        else:
            gate = get_evo2_gates_service().score_patient(
                ddr_mutations_found=list(ddr_mutations or []),
                hrd_sum=hrd_sum,
            )

        sc = str(gate.get("scenario_code") or "")
        self._evo2_gate = gate

        # Reset both before applying the active scenario
        self._active_signals[SIGNAL_EVO2_C_PHENOCOPY] = False
        self._active_signals[SIGNAL_EVO2_D_RESISTANT] = False

        if self.state == KillChainState.BASELINE:
            self.state = KillChainState.MONITORING

        if sc == code_c:
            logger.info(
                "[KillChain] Evo2 gate %s — BRCAness phenocopy recorded on gate "
                "(PARPi sensitivity, not resistance counting)",
                code_c,
            )
        elif sc == code_d:
            self._active_signals[SIGNAL_EVO2_D_RESISTANT] = True
            logger.info(
                "[KillChain] Evo2 gate %s fired — HR-proficient / PARPi-resistant counts toward 2-of-N",
                code_d,
            )
        else:
            logger.info(
                "[KillChain] Evo2 gate %s — no C/D pathogenicity signal for 2-of-N",
                sc or "UNKNOWN",
            )

        event, confidence = self._check_2of3()

        return {
            "state": self.state.value,
            "confidence": confidence,
            "evo2_gate": gate,
            "active_signals": dict(self._active_signals),
            "resistance_event": event,
            "resistance_risk_score": self._resistance_risk_score,
        }

    def get_resistance_class(self, new_variants: List[Dict[str, str]]) -> str:
        """Classify resistance mechanism(s) from somatic/germline variant gene names.

        Collects ALL matching resistance classes from the variant list,
        stores them in self.all_resistance_classes, and returns the
        highest-severity class as the primary classification.

        Previously this returned only the first match (silently dropping
        secondary mechanisms in multi-gene patients). Fixed 2026-03-04.
        """
        found_classes = []
        for variant in new_variants:
            gene = variant.get("gene", "").upper()
            if gene in GENE_TO_RESISTANCE_CLASS:
                rc = GENE_TO_RESISTANCE_CLASS[gene]
                if rc not in found_classes:
                    found_classes.append(rc)
                    logger.info(f"[KillChain] Resistance class found: {rc.value} (gene: {gene})")

        if not found_classes:
            self.current_resistance_class = ResistanceClass.UNKNOWN
            self.all_resistance_classes = [ResistanceClass.UNKNOWN]
            logger.info("[KillChain] Resistance class: UNKNOWN (no known genes in variants)")
            return ResistanceClass.UNKNOWN.value

        # Pick highest severity as primary; expose all for downstream
        primary = max(found_classes, key=lambda rc: self.RESISTANCE_CLASS_PRIORITY.index(rc))
        self.current_resistance_class = primary
        self.all_resistance_classes = found_classes

        if len(found_classes) > 1:
            logger.warning(
                f"[KillChain] MULTI-MECHANISM patient — {len(found_classes)} classes: "
                f"{[rc.value for rc in found_classes]}. Primary (highest severity): {primary.value}"
            )
        return primary.value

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
        """
        2-of-N resistance detection with BASELINE vs ACTIVE separation.

        Rules:
            ≥2 signals fired AND ≥1 is ACTIVE → RESISTANCE_DETECTED (HIGH)
            ≥2 signals fired but ALL are BASELINE → MONITORING + intake_risk_flag
            1 signal only → MONITORING (WATCH)
            0 signals → no action

        This prevents false alarms from static intake data (HRD_BASELINE +
        SLFN11_PRIOR) before the patient has even started treatment.
        """
        sigs = self._active_signals
        fired_signals = [k for k, v in sigs.items() if v]

        if self.state == KillChainState.RESISTANCE_DETECTED:
            last3 = (
                [e.value for e in self.ca125_history[-3:]]
                if len(self.ca125_history) >= 3
                else []
            )
            rise_magnitude = 0.0
            if last3:
                rise_magnitude = (last3[-1] - last3[0]) / max(last3[0], 1.0)
            dynamic_fired = [s for s in fired_signals if s not in BASELINE_SIGNALS]
            if (
                self._resistance_risk_score > RESISTANCE_RISK_SEVERE
                and (
                    (sigs.get(SIGNAL_CA125_RISING) and rise_magnitude >= 0.5)
                    or len(dynamic_fired) >= 3
                )
            ):
                self._resistance_risk_score = RESISTANCE_RISK_SEVERE
                self._resistance_risk_is_default = False
                base_prov = dict(self._resistance_risk_provenance or {})
                base_prov.update({
                    "source": "kill_chain_v1",
                    "confidence": CONFIDENCE_HIGH,
                    "triggers": fired_signals,
                    "escalated": True,
                    "rise_magnitude": round(rise_magnitude, 3),
                    "ca125_values": last3 or None,
                })
                self._resistance_risk_provenance = base_prov
                event = {
                    "state": KillChainState.RESISTANCE_DETECTED.value,
                    "confidence": CONFIDENCE_HIGH,
                    "triggers": fired_signals,
                    "action": "escalate_to_severe",
                    "resistance_risk_score": RESISTANCE_RISK_SEVERE,
                }
                self.resistance_events.append(event)
                logger.warning(
                    "[KillChain] Escalated resistance_risk_score to SEVERE — "
                    "patient=%s signals=%s rise=%.3f",
                    self.patient_id,
                    fired_signals,
                    rise_magnitude,
                )
                return event, CONFIDENCE_HIGH
            return None, None
        total_fired = len(fired_signals)

        if total_fired < 1:
            return None, None

        # Classify fired signals
        active_fired = [s for s in fired_signals if s in ACTIVE_SIGNALS]
        baseline_fired = [s for s in fired_signals if s in BASELINE_SIGNALS]
        active_count = len(active_fired)
        baseline_count = len(baseline_fired)

        if total_fired >= 2 and active_count >= 1:
            # REAL resistance detection: at least 1 temporal/active signal
            concordance = self._resolve_conflicts()
            return self._fire_resistance_high(fired_signals, concordance)

        if total_fired >= 2 and active_count == 0:
            # Pure baseline signals — intake risk stratification, NOT resistance
            logger.info(
                f"[KillChain] INTAKE_RISK — {baseline_count} baseline signals "
                f"({baseline_fired}) but 0 active signals. "
                f"Not triggering resistance detection."
            )
            self._intake_risk_flag = True
            return {
                "state":          self.state.value,
                "intake_risk":    True,
                "baseline_signals": baseline_fired,
                "note": (
                    "Multiple intake risk factors detected but no temporal "
                    "resistance signal yet. Patient should be monitored closely."
                ),
            }, CONFIDENCE_INTAKE_RISK

        if total_fired == 1:
            logger.info(
                f"[KillChain] WATCH — single signal ({fired_signals}); "
                "waiting for 2-of-N confirmation"
            )
            return None, CONFIDENCE_WATCH

        return None, None

    def _resolve_conflicts(self) -> str:
        """
        Check if active signals are concordant or discordant.

        Returns 'CONCORDANT' if all signals agree on resistance direction,
        'DISCORDANT' if some signals suggest improvement while others suggest
        worsening. Discordance doesn't prevent detection but is flagged for
        clinical review.
        """
        fired = {k for k, v in self._active_signals.items() if v}
        directions = set()
        for sig in fired:
            direction = SIGNAL_DIRECTION.get(sig, "unknown")
            if direction not in ("static", "unknown"):
                directions.add(direction)

        if "rising" in directions and "improving" in directions:
            logger.warning(
                f"[KillChain] ⚠️ DISCORDANT signals detected — "
                f"both rising and improving signals present"
            )
            return "DISCORDANT"
        return "CONCORDANT"

    def _fire_resistance_high(
        self, active_signals: List[str], concordance: str = "CONCORDANT"
    ) -> Tuple[Dict[str, Any], str]:
        self.state = KillChainState.RESISTANCE_DETECTED

        last3 = [e.value for e in self.ca125_history[-3:]] if len(self.ca125_history) >= 3 else []
        rise_magnitude = 0.0
        if last3:
            rise_magnitude = (last3[-1] - last3[0]) / max(last3[0], 1.0)

        new_score = (
            RESISTANCE_RISK_SEVERE    # 0.2 — worst case
            if rise_magnitude >= 0.5 or len(active_signals) >= 3
            else RESISTANCE_RISK_MODERATE  # 0.4
        )

        self._resistance_risk_score      = new_score
        self._resistance_risk_is_default = False
        self._resistance_risk_provenance = {
            "source":           "kill_chain_v1",
            "confidence":       CONFIDENCE_HIGH,
            "triggers":         active_signals,
            "concordance":      concordance,
            "ca125_values":     last3 or None,
            "rise_magnitude":   round(rise_magnitude, 3),
            "hrd_delta":        (
                round(float(self.hrd_history[-1].hrd_score) - self._baseline_hrd, 2)
                if (
                    self.hrd_history
                    and self._baseline_hrd is not None
                    and self.hrd_history[-1].hrd_score is not None
                )
                else None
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
            "concordance":                concordance,
            "action":                     "rerank_trials",
            "resistance_risk_score":      new_score,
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
    e = trial.get("eligibility_score")
    if e is None:
        e = 0.0
    else:
        e = float(e)
    m = trial.get("mechanism_fit_score")
    if m is None:
        m = 0.0
    else:
        m = float(m)
    trial["mechanism_rank_score"] = round(0.7 * e + 0.3 * m, 3)

    if kill_chain is None:
        rr_raw = trial.get("resistance_risk_score")
        rr = RESISTANCE_RISK_DEFAULT if rr_raw is None else float(rr_raw)
        if trial.get("resistance_risk_score") is None:
            trial["resistance_risk_score"] = rr
        trial.setdefault("resistance_risk_provenance", {
            "source": "default", "ruo": True,
            "note":   "Neutral placeholder; kill chain not attached",
        })
        if trial.get("holistic_score") is None:
            pgx_raw = trial.get("pgx_safety_score")
            pgx = 1.0 if pgx_raw is None else float(pgx_raw)
            trial["holistic_score"]  = round(0.4*m + 0.3*e + 0.15*pgx + 0.15*rr, 3)
            trial["combined_score"]  = trial["holistic_score"]
            trial["match_score"]     = trial["holistic_score"]
        return trial

    rr, rr_is_default, rr_prov = kill_chain.get_resistance_risk_score()
    trial["resistance_risk_score"]      = rr
    trial["resistance_risk_provenance"] = rr_prov

    pgx_raw = trial.get("pgx_safety_score")
    pgx = 1.0 if pgx_raw is None else float(pgx_raw)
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
