"""
Locked SAE patient aggregate for platinum sensitivity.

PRE-REGISTERED (do not fit a label from the variant itself):
  LABEL: platinum response. sensitive=1, resistant/refractory=0.
  BANNED labels: LikelyLoF, pathogenic vs synonymous, ClinVar class.
  SCORE: sum across a patient's scored missense/truncating drivers of
         sum over Nature-8 of coding-strand [0:+100] |Δ|.
  DIRECTION: higher score predicts platinum sensitivity (resistant=0).
  HR/BRCA loss-of-function is the allele set this score is allowed to use.
  WT ref==alt is forced to |Δ|==0 and does not enter the positive class.
  Patients with zero scored drivers are unscored and excluded from the mean.
  Resistance verdict number on the success path IS this aggregate.
  ClinicalHeuristicEngine is not this function.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

NATURE8_INDICES: tuple[int, ...] = (
    24278,
    15680,
    1050,
    25666,
    28339,
    28741,
    22326,
    9449,
)

# Coding strand. Minus-strand genes must be sent as strand=-1 or the
# [0:+100] window is the wrong direction.
CODING_STRAND: Dict[str, int] = {
    "MBD4": -1,
    "TP53": -1,
    "BRCA1": -1,
    "CHEK2": -1,
    "PALB2": -1,
    "RAD51D": -1,
    "BRCA2": 1,
    "ATM": 1,
    "PDGFRA": 1,
    "RAD51C": 1,
}

HR_GENES = frozenset({
    "BRCA1",
    "BRCA2",
    "PALB2",
    "RAD51C",
    "RAD51D",
    "BRIP1",
    "BARD1",
    "ATM",
})

GRCH38_ASSEMBLIES = frozenset({"GRCH38", "HG38"})
SAE_VERDICT_SOURCE = "true_goodfire_32k_nested_formula"
ZERO_EPS = 1e-12


def strand_for(gene: Optional[str]) -> Optional[int]:
    if not gene:
        return None
    return CODING_STRAND.get(str(gene).upper())


def _as_float(raw: Any) -> float:
    try:
        return abs(float(raw or 0.0))
    except (TypeError, ValueError):
        return 0.0


def nature8_downstream_abs_sum(payload: Mapping[str, Any]) -> Optional[float]:
    """Sum of Nature-8 coding-strand [0:+100] |Δ|. None if that readout is absent."""
    block = payload.get("nature_features_downstream_100bp_abs_delta")
    if not isinstance(block, dict) or len(block) == 0:
        return None
    total = 0.0
    for idx in NATURE8_INDICES:
        if str(idx) in block:
            total += _as_float(block.get(str(idx)))
        elif idx in block:
            total += _as_float(block.get(idx))
        else:
            total += 0.0
    return float(total)


def variant_is_wt(ref: Any, alt: Any) -> bool:
    return str(ref or "").strip().upper() == str(alt or "").strip().upper() and bool(str(ref or "").strip())


def patient_aggregate_from_variant_rows(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """
    One patient. WT rows contribute 0 and are not scored drivers.
    A row with a present readout of exactly 0 is not a scored driver.
    Missing readout => that allele is unscored, not a zero imputed into the sum.
    """
    scored: List[float] = []
    wt_excluded = 0
    zero_delta_excluded = 0
    missing_readout = 0
    for row in rows:
        if row.get("wt_identity") or variant_is_wt(row.get("ref"), row.get("alt")):
            wt_excluded += 1
            continue
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else row
        value = nature8_downstream_abs_sum(payload)
        if value is None:
            missing_readout += 1
            continue
        if value <= ZERO_EPS:
            zero_delta_excluded += 1
            continue
        scored.append(float(value))
    aggregate = float(sum(scored)) if scored else 0.0
    status = "scored" if scored else "unscored"
    return {
        "aggregate": aggregate,
        "n_scored_drivers": len(scored),
        "status": status,
        "wt_excluded": wt_excluded,
        "zero_delta_excluded": zero_delta_excluded,
        "missing_readout": missing_readout,
        "feature_set": "nature8_downstream_100bp_abs_delta",
        "feature_indices": list(NATURE8_INDICES),
        "formula": "sum_over_scored_drivers(sum_nature8(|delta|[0:+100]_coding_strand))",
        "direction": "higher_aggregate_predicts_platinum_sensitive",
    }


def explicit_grch38(variants: Iterable[Mapping[str, Any]]) -> bool:
    for variant in variants:
        assembly = str(variant.get("assembly") or variant.get("build") or "").upper()
        if variant.get("assembly_explicit") and assembly in GRCH38_ASSEMBLIES:
            return True
    return False
