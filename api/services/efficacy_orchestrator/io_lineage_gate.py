"""
Lineage-Gated PD-L1 -> IO Base Pathway Routing (safety layer).

WHY THIS EXISTS
    PD-L1 CPS/TPS is NOT a lineage-portable predictor of single-agent anti-PD-(L)1
    benefit. A CPS of 10 licenses first-line single-agent pembrolizumab in NSCLC
    (companion-diagnostic; KEYNOTE-024/042) but predicts only modest, non-durable
    single-agent activity in ovarian cancer:

        KEYNOTE-100 (recurrent ovarian, single-agent pembrolizumab):
          ORR 7.4% (cohort A) / 9.9% (cohort B), 8.0% combined; at CPS>=10 ORR was
          16.7% (cohort A) / 18.2% (cohort B), 17.1% in the combined CPS>=10 subgroup
          (n=82); median PFS 2.1 months in both cohorts. HRD/BRCA status NOT associated
          with response. (Matulonis et al., Ann Oncol 2019; final results JCO 2020.)

    Therefore a flat CPS -> io base score (the prior implementation) would over-credit
    single-agent IO in tumor types where it is known to underperform. This module gates
    the CPS-derived io base by a lineage-specific PREDICTIVE WEIGHT, and applies an
    MSI-H / dMMR rescue (tissue-agnostic pembrolizumab approval) so a genuinely
    IO-responsive biology is not suppressed by lineage alone.

SCOPE
    This scales the S.P.E pathway `io` BASE score only. It is orthogonal to:
      - io_pathway_gates.apply_io_boost (a >=1.0 MULTIPLIER applied downstream), and
      - io_pathway_safety.compute_io_pathway_confidence (the CONFIDENCE axis).
    Base score (here) x downstream multiplier -> mechanism signal; confidence is separate.

DESIGN PRINCIPLE (inherited from disease_normalization.py)
    "No risky defaults." Unknown / unmapped lineage does NOT get the benefit of the
    doubt: it receives the conservative (heavily penalized) weight, not a permissive one.
"""
from typing import Dict, Any, Optional, Tuple

try:
    # Canonicalize lineage so matrix keys are stable across aliases (ov/hgsoc/... -> ovarian_cancer_hgs)
    from api.services.disease_normalization import normalize_disease_string, validate_disease_type
except Exception:  # pragma: no cover - keep module importable in reduced envs
    def normalize_disease_string(disease: str) -> str:
        return (disease or "").strip().lower().replace(" ", "_").replace("-", "_")

    def validate_disease_type(disease: str) -> Tuple[bool, str]:
        key = normalize_disease_string(disease)
        return (bool(key), key or "unknown")


# ============================================================================
# PD-L1 PREDICTIVE WEIGHT MATRIX (lineage -> scalar on the CPS-derived io base)
# ============================================================================
# Values are RELATIVE predictive credibility of PD-L1 CPS for SINGLE-AGENT anti-PD-(L)1
# benefit in that lineage. 1.0 = PD-L1 is an established single-agent predictor;
# small values = PD-L1 present but single-agent benefit is weak/inconsistent.
#
# Rationale per lineage:
#   lung_cancer   1.00  PD-L1 TPS/CPS is an FDA companion Dx for 1L single-agent pembro.
#   melanoma      0.90  Highly IO-responsive; PD-L1 informative but not strictly gating.
#   breast_cancer 0.60  PD-L1 (CPS>=10) gates IO+chemo in TNBC (KEYNOTE-355) — but that is
#                       COMBINATION, not single-agent; discount single-agent credit.
#   colorectal    0.20  IO benefit is essentially confined to MSI-H/dMMR (rescued below),
#                       NOT PD-L1; MSS CRC does not respond -> low base credit.
#   pancreatic    0.10  No meaningful single-agent IO benefit outside MSI-H.
#   ovarian_..    0.15  KEYNOTE-100: modest, non-durable single-agent activity even CPS>=10.
#   prostate      0.10  Single-agent IO benefit largely limited to MSI-H/CDK12 subsets.
#   multiple_mye  0.10  Single-agent PD-1 blockade not effective; combos flagged for harm.
PD_L1_PREDICTIVE_WEIGHT: Dict[str, float] = {
    "lung_cancer": 1.00,
    "melanoma": 0.90,
    "breast_cancer": 0.60,
    "colorectal_cancer": 0.20,
    "ovarian_cancer_hgs": 0.15,
    "pancreatic_cancer": 0.10,
    "prostate_cancer": 0.10,
    "multiple_myeloma": 0.10,
}

# Conservative weight for any lineage NOT in the matrix (incl. "unknown"/unmapped).
# Deliberately low: PD-L1 is not a lineage-agnostic single-agent predictor.
UNKNOWN_LINEAGE_WEIGHT: float = 0.10

# MSI-H / dMMR rescue: tissue-agnostic pembrolizumab approval (KEYNOTE-158). If the tumor
# is MSI-H/dMMR, PD-L1-driven IO credit should not be suppressed by lineage alone. We floor
# the effective lineage weight to this value so an MSI-H ovarian/CRC tumor still routes IO.
MSI_H_RESCUE_FLOOR: float = 0.80

# Base CPS -> io magnitudes BEFORE the lineage weight is applied. Kept in the small
# biomarker band (drug-side path_pct clips at s_path/0.005). These match the values the
# convergence tests pin.
IO_BASE_CPS_HIGH: float = 0.004   # CPS >= 10
IO_BASE_CPS_LOW: float = 0.002    # CPS 1-9 or POSITIVE without a CPS value
CPS_HIGH_THRESHOLD: int = 10
CPS_MIN_THRESHOLD: int = 1


def _is_msi_high(tumor_context: Dict[str, Any]) -> bool:
    msi = str(tumor_context.get("msi_status") or tumor_context.get("mmr_status") or "").upper()
    return any(tok in msi for tok in ("HIGH", "MSI-H", "DMMR", "DEFICIENT"))


def lineage_predictive_weight(disease: Optional[str], msi_high: bool) -> Tuple[float, Dict[str, Any]]:
    """Return (weight, rationale) for the PD-L1 -> io base scaling for this lineage.

    weight in [0, 1]. MSI-H floors the weight to MSI_H_RESCUE_FLOOR (tissue-agnostic).
    """
    canonical = normalize_disease_string(disease or "")
    ok, resolved = validate_disease_type(disease or "")
    key = resolved if ok else canonical
    base_weight = PD_L1_PREDICTIVE_WEIGHT.get(key, UNKNOWN_LINEAGE_WEIGHT)
    in_matrix = key in PD_L1_PREDICTIVE_WEIGHT

    rationale: Dict[str, Any] = {
        "disease_input": disease,
        "lineage_key": key,
        "in_matrix": in_matrix,
        "lineage_base_weight": base_weight,
        "msi_high": msi_high,
        "msi_rescue_applied": False,
    }

    effective = base_weight
    if msi_high and base_weight < MSI_H_RESCUE_FLOOR:
        effective = MSI_H_RESCUE_FLOOR
        rationale["msi_rescue_applied"] = True
        rationale["note"] = (
            "MSI-H/dMMR tissue-agnostic rescue: lineage weight floored to "
            f"{MSI_H_RESCUE_FLOOR} (was {base_weight})."
        )
    elif not in_matrix:
        rationale["note"] = (
            f"Lineage {key!r} not in PD-L1 predictive matrix; conservative weight "
            f"{UNKNOWN_LINEAGE_WEIGHT} applied (no risky defaults)."
        )
    else:
        rationale["note"] = f"Lineage {key!r} PD-L1 predictive weight {base_weight}."

    rationale["effective_weight"] = effective
    return effective, rationale


def compute_lineage_gated_io_base(
    tumor_context: Dict[str, Any],
    disease: Optional[str],
) -> Tuple[float, Dict[str, Any]]:
    """Compute the lineage-gated PD-L1 -> io BASE pathway score.

    Returns (io_base_delta, rationale). io_base_delta is what should be ADDED to
    pathway_scores['io']. Returns 0.0 when PD-L1 is not positive.

    Math:  io_base_delta = cps_magnitude(CPS) * lineage_weight(disease, MSI-H)
    """
    tc = tumor_context or {}
    pd_l1_status = str(tc.get("pd_l1_status") or "").upper()
    pd_l1_cps = tc.get("pd_l1_cps")
    cps_num = pd_l1_cps if isinstance(pd_l1_cps, (int, float)) else None

    rationale: Dict[str, Any] = {
        "pd_l1_status": pd_l1_status or None,
        "pd_l1_cps": pd_l1_cps,
        "cps_magnitude": 0.0,
        "io_base_delta": 0.0,
    }

    pd_l1_positive = (pd_l1_status == "POSITIVE") or (cps_num is not None and cps_num >= CPS_MIN_THRESHOLD)
    if not pd_l1_positive:
        rationale["note"] = "PD-L1 not positive; no io base credit."
        return 0.0, rationale

    cps_magnitude = IO_BASE_CPS_HIGH if (cps_num is not None and cps_num >= CPS_HIGH_THRESHOLD) else IO_BASE_CPS_LOW
    rationale["cps_magnitude"] = cps_magnitude

    msi_high = _is_msi_high(tc)
    weight, lin_rationale = lineage_predictive_weight(disease, msi_high)
    rationale["lineage"] = lin_rationale

    io_base_delta = round(cps_magnitude * weight, 8)
    rationale["io_base_delta"] = io_base_delta
    rationale["formula"] = f"{cps_magnitude} (CPS magnitude) * {weight} (lineage weight) = {io_base_delta}"
    return io_base_delta, rationale
