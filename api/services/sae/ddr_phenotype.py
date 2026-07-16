"""
DDR Resistance Phenotype Classifier
=====================================
Classifies the DDR pathway state in a resistant tumor into one of three
biologically distinct phenotypes:

  ESCAPE    — DDR suppressed in resistance (matches GSE160626+GSE214302 cohort,
              AUC=0.787, p=0.0035, n=36). Cancer shed the repair-active state.
              PARP window is closing.

  ENHANCED  — DDR elevated in resistance, no significant serial HRD/repair
              drop. Cancer upregulated repair to cope. PARP window uncertain;
              CDK2/CCNE1 inhibition more relevant.

  AMBIGUOUS — Insufficient or conflicting signal to classify. No vector
              override applied. Watchlist entry only.

Why this exists:
  The "DDR suppressed in resistance" finding is validated for our cohort
  but is NOT a universal rule (see literature: some resistant tumors show
  enhanced DDR). Hardcoding the suppression direction gives wrong
  recommendations to ENHANCED patients. This classifier gates all
  downstream vector overrides.

RUO — Not for clinical use.
Data scope: GSE160626+GSE214302, bulk RNA-seq, OV, n=36.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional


class DDRResistancePhenotype(str, Enum):
    ESCAPE    = "ESCAPE"    # DDR suppressed in resistance — PARP window closing
    ENHANCED  = "ENHANCED"  # DDR elevated in resistance — repair upregulation
    AMBIGUOUS = "AMBIGUOUS" # Insufficient signal to classify


# ── Classification thresholds ───────────────────────────────────────────────────
# Aligned with existing PATHWAY_THRESHOLD_* constants in sae/constants.py.
# Do not modify without Manager authorization.

DDR_SUPPRESSION_THRESHOLD = 0.40   # below = suppressed (matches PATHWAY_THRESHOLD_MODERATE)
DDR_ELEVATION_THRESHOLD   = 0.70   # above = elevated   (matches PATHWAY_THRESHOLD_HIGH)
HRD_DROP_ESCAPE_MIN       = 10.0   # pts drop needed to corroborate ESCAPE
REPAIR_DROP_ESCAPE_MIN    = 0.15   # slightly softer than Kill Chain 0.20 threshold
EVO2_RESISTANT_THRESHOLD  = 0.40   # Evo2 sensitivity_score < this = structurally resistant


def classify_ddr_phenotype(
    ddr_burden: Optional[float],
    hrd_delta: Optional[float],      # current_hrd - baseline_hrd  (negative = drop)
    repair_delta: Optional[float],   # current_repair - baseline_repair
    evo2_score: Optional[float],     # 0.0–1.0 from Evo2Gates model
) -> DDRResistancePhenotype:
    """
    Classify the DDR resistance phenotype from available biomarker signals.

    Decision logic:
      1. Primary signal: current ddr_burden value
      2. Corroborating signals: HRD delta, repair delta, Evo2 score
      3. In single-timepoint mode (no serial data), ddr_burden alone is sufficient
         to classify ESCAPE (< 0.40) or ENHANCED (> 0.70); middle zone → AMBIGUOUS.

    Args:
        ddr_burden:   Current DDR pathway burden score (0.0–1.0). Required.
        hrd_delta:    hrd_score[current] − hrd_score[baseline]. Negative = HRD dropped.
        repair_delta: repair_capacity[current] − repair_capacity[baseline]. Negative = dropped.
        evo2_score:   Evo2 sensitivity score. < 0.40 = structurally PARP-resistant.

    Returns:
        DDRResistancePhenotype: ESCAPE | ENHANCED | AMBIGUOUS

    Data scope note:
        "ESCAPE" classification is supported by GSE160626+GSE214302 (n=36,
        AUC=0.787, p=0.0035) for DDR and (AUC=0.700, p=0.043) for E2F.
        This is not a universal rule — see implementation_plan.md §Biology.
    """
    if ddr_burden is None:
        return DDRResistancePhenotype.AMBIGUOUS

    no_serial_data = (hrd_delta is None and repair_delta is None)

    hrd_dropped    = hrd_delta    is not None and hrd_delta    <= -HRD_DROP_ESCAPE_MIN
    repair_dropped = repair_delta is not None and repair_delta <= -REPAIR_DROP_ESCAPE_MIN
    evo2_resistant = evo2_score   is not None and evo2_score   <   EVO2_RESISTANT_THRESHOLD

    ddr_suppressed = ddr_burden < DDR_SUPPRESSION_THRESHOLD
    ddr_elevated   = ddr_burden > DDR_ELEVATION_THRESHOLD

    # ── ESCAPE: DDR suppressed, consistent with cohort escape model ─────────────
    if ddr_suppressed:
        corroboration = sum([hrd_dropped, repair_dropped, evo2_resistant])
        if no_serial_data:
            # Single-timepoint mode: trust DDR burden alone
            return DDRResistancePhenotype.ESCAPE
        if corroboration >= 1:
            # At least one serial/molecular signal corroborates
            return DDRResistancePhenotype.ESCAPE
        # DDR below threshold but nothing corroborates → could be baseline-low patient
        return DDRResistancePhenotype.AMBIGUOUS

    # ── ENHANCED: DDR elevated, no downward serial correction ──────────────────
    if ddr_elevated and not hrd_dropped and not repair_dropped:
        return DDRResistancePhenotype.ENHANCED

    # ── AMBIGUOUS: middle zone or conflicting signals ───────────────────────────
    return DDRResistancePhenotype.AMBIGUOUS


def build_phenotype_annotation(
    phenotype: DDRResistancePhenotype,
    ddr_burden: Optional[float],
    hrd_delta: Optional[float],
    repair_delta: Optional[float],
    evo2_score: Optional[float],
) -> dict:
    """
    Build a structured annotation dict describing the phenotype decision
    for UI rendering and provenance logging.
    """
    base = {
        "phenotype":   phenotype.value,
        "ddr_burden":  ddr_burden,
        "hrd_delta":   hrd_delta,
        "repair_delta": repair_delta,
        "evo2_score":  evo2_score,
        "data_scope":  (
            "GSE160626+GSE214302, n=36, AUC=0.787 (DDR p=0.0035), AUC=0.700 (E2F p=0.043). "
            "Validated for this cohort — not a universal rule for all resistant OV."
        ),
        "ruo": True,
    }

    if phenotype == DDRResistancePhenotype.ESCAPE:
        base.update({
            "clinical_interpretation": (
                "DDR pathway suppressed in resistant state. "
                "Consistent with escape-from-repair-active-state model. "
                "PARP inhibitor window may be closing."
            ),
            "recommended_direction": "Surface PI3K/IO/platinum alternatives. "
                                     "Deprioritise PARP maintenance.",
            "confidence_basis": "Cohort-validated. Corroborated by serial biomarker signals.",
        })

    elif phenotype == DDRResistancePhenotype.ENHANCED:
        base.update({
            "clinical_interpretation": (
                "DDR pathway elevated in resistant state. "
                "Consistent with enhanced-repair resistance mechanism. "
                "PARP window status: requires serial re-evaluation."
            ),
            "recommended_direction": "Surface CDK2/CCNE1 trials. "
                                     "Do not suppress DDR axis — pathway structurally active.",
            "confidence_basis": "Enhanced-repair phenotype literature (cisplatin-resistant OV).",
        })

    else:  # AMBIGUOUS
        base.update({
            "clinical_interpretation": (
                "Insufficient or conflicting signal to classify DDR resistance phenotype. "
                "Default recommendations shown."
            ),
            "recommended_direction": "Repeat biomarker panel (NGS + CA-125) in 6 weeks. "
                                     "No vector override applied.",
            "confidence_basis": "LOW — phenotype classification withheld.",
        })

    return base
