"""
Core-HRD S-feature aggregation (AOCS Strike 1).

Kills the blunt patient-level ``max(sequence_disruption)`` across the full
30+ gene HRR panel. Passenger VUSs in peripheral Fanconi / ATM / CHEK2 genes
were hijacking AOCS scores (AUROC 0.595, inverted HRD axis).

Recipe ``core_hrd_weighted_max``:
  - Core drivers (BRCA1/2, PALB2, RAD51C/D): weight 1.0
  - Peripheral HRR genes: weight NON_CORE_HRR_WEIGHT (0.5)
  - Patient score = max(disruption × gene_weight) over scored variants
  - Direction for platinum biology: higher disruption → sensitivity signal
    (invert when scoring "resistant" labels if comparing to frozen wrong-axis)

RUO. Not auto-promoted. Must clear AOCS gates before replacing quarantine.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from api.services.sae.constants import (
    CORE_HRD_GENES,
    HRR_GENES,
    NON_CORE_HRR_WEIGHT,
    PERIPHERAL_HRR_GENES,
    S_FEATURE_CORE_HRD_WEIGHTED,
)

# Failed AOCS recipe keys (stay hard-masked in ovarian/platinum context).
FAILED_AOCS_S_FEATURES = frozenset({
    "aocs_max_hrr",
    "patient_max_hrr_sequence_disruption",
    "aocs_ov_platinum_01",
})

_HRR_MEMBERSHIP = frozenset(g.upper() for g in HRR_GENES) | CORE_HRD_GENES | PERIPHERAL_HRR_GENES


def gene_weight(gene: Optional[str]) -> float:
    """Return aggregation weight for a gene symbol (case-insensitive)."""
    g = str(gene or "").strip().upper()
    if not g:
        return 0.0
    if g in CORE_HRD_GENES:
        return 1.0
    if g in PERIPHERAL_HRR_GENES or g in _HRR_MEMBERSHIP:
        return float(NON_CORE_HRR_WEIGHT)
    return 0.0


def _variant_gene_and_disruption(row: Mapping[str, Any]) -> Tuple[str, float]:
    """Extract gene + sequence_disruption from a variant dict or SeqScore-like object."""
    if hasattr(row, "sequence_disruption"):
        gene = ""
        variant = getattr(row, "variant", None) or {}
        if isinstance(variant, dict):
            gene = str(variant.get("gene") or "")
        gene = gene or str(getattr(row, "gene", "") or "")
        disruption = float(getattr(row, "sequence_disruption", 0.0) or 0.0)
        return gene.strip().upper(), disruption

    gene = str(
        row.get("gene")
        or (row.get("variant") or {}).get("gene")
        or ""
    ).strip().upper()
    disruption = row.get("sequence_disruption")
    if disruption is None:
        disruption = row.get("abs_delta_ll")
    if disruption is None:
        delta = row.get("delta_ll")
        disruption = abs(float(delta)) if delta is not None else 0.0
    return gene, float(disruption or 0.0)


def weighted_disruption(gene: Optional[str], disruption: float) -> float:
    """Apply Core-HRD / peripheral weight to a raw disruption value."""
    return float(disruption) * gene_weight(gene)


def aggregate_core_hrd_patient_score(
    variants: Sequence[Any],
    *,
    include_non_hrr: bool = False,
) -> Dict[str, Any]:
    """
    Aggregate per-variant disruptions to a patient-level Core-HRD score.

    Returns provenance-rich dict:
      score, score_core_only, score_blunt_max, n_variants, n_core, n_peripheral,
      dominating_gene, dominating_weight, feature
    """
    weighted: List[Tuple[str, float, float, float]] = []  # gene, raw, weight, weighted
    for row in variants or []:
        try:
            gene, raw = _variant_gene_and_disruption(row if isinstance(row, Mapping) else row)
        except Exception:
            continue
        w = gene_weight(gene)
        if w <= 0.0 and not include_non_hrr:
            continue
        if w <= 0.0 and include_non_hrr:
            w = 0.0
        weighted.append((gene, raw, w, raw * w))

    if not weighted:
        return {
            "score": 0.0,
            "score_core_only": 0.0,
            "score_blunt_max": 0.0,
            "n_variants": 0,
            "n_core": 0,
            "n_peripheral": 0,
            "dominating_gene": None,
            "dominating_weight": None,
            "feature": S_FEATURE_CORE_HRD_WEIGHTED,
            "aggregation": "max(disruption * gene_weight)",
            "core_genes": sorted(CORE_HRD_GENES),
            "non_core_weight": NON_CORE_HRR_WEIGHT,
        }

    blunt = max(r for _, r, _, _ in weighted)
    core_only_vals = [r for g, r, _, _ in weighted if g in CORE_HRD_GENES]
    score_core_only = max(core_only_vals) if core_only_vals else 0.0
    best = max(weighted, key=lambda t: t[3])
    n_core = sum(1 for g, _, _, _ in weighted if g in CORE_HRD_GENES)
    n_periph = sum(1 for g, _, w, _ in weighted if g not in CORE_HRD_GENES and w > 0)

    return {
        "score": float(best[3]),
        "score_core_only": float(score_core_only),
        "score_blunt_max": float(blunt),
        "n_variants": len(weighted),
        "n_core": n_core,
        "n_peripheral": n_periph,
        "dominating_gene": best[0] or None,
        "dominating_weight": float(best[2]),
        "feature": S_FEATURE_CORE_HRD_WEIGHTED,
        "aggregation": "max(disruption * gene_weight)",
        "core_genes": sorted(CORE_HRD_GENES),
        "non_core_weight": NON_CORE_HRR_WEIGHT,
    }


def apply_core_hrd_weights_to_seq_scores(seq_scores: Optional[Iterable[Any]]) -> List[Any]:
    """
    Scale each SeqScore-like object's sequence_disruption by gene weight in-place
    when possible; otherwise return shallow copies as dicts.
    Used when options.s_feature == core_hrd_weighted_max on the live SPE path.
    """
    out: List[Any] = []
    for sc in seq_scores or []:
        gene, raw = _variant_gene_and_disruption(sc if isinstance(sc, Mapping) else sc)
        w = gene_weight(gene)
        scaled = raw * w
        if hasattr(sc, "sequence_disruption"):
            try:
                sc.sequence_disruption = scaled
                strat = getattr(sc, "scoring_strategy", None)
                if isinstance(strat, dict):
                    strat = dict(strat)
                    strat["s_feature"] = S_FEATURE_CORE_HRD_WEIGHTED
                    strat["gene_weight"] = w
                    strat["raw_sequence_disruption"] = raw
                    sc.scoring_strategy = strat
                out.append(sc)
                continue
            except Exception:
                pass
        if isinstance(sc, dict):
            row = dict(sc)
            row["sequence_disruption"] = scaled
            row["gene_weight"] = w
            row["raw_sequence_disruption"] = raw
            row["s_feature"] = S_FEATURE_CORE_HRD_WEIGHTED
            out.append(row)
        else:
            out.append(sc)
    return out


def is_core_hrd_s_feature(feature_name: Optional[str]) -> bool:
    feat = str(feature_name or "").strip().lower()
    return feat in {
        S_FEATURE_CORE_HRD_WEIGHTED,
        "core_hrd",
        "core_hrd_weighted",
        "core_hrd_max",
    }
