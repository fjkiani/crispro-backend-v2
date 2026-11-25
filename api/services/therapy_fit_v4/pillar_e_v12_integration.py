"""Pillar E v12 mechanistic overlay for Therapy Fit v4 (RUO; locked artifacts)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .resources import pillar_e_v12_standalone as pillar_e
from .schemas import (
    GSE165897CompartmentShift,
    PillarEV12DrugScore,
    PillarEV12HeadReceipt,
    PillarEV12Receipt,
    Tier2TranscriptomicInput,
)

_RESOURCES_DIR = Path(__file__).resolve().parent / "resources"
_MODEL_JSON_PATH = _RESOURCES_DIR / "pillar_e_v12_model.json"

HEAD_ALIAS = {
    "v12_sparse_core4_logistic_q75": "v12_sparse_core4_q75",
    "v12_sparse_core8_logistic_q75": "v12_sparse_core8_q75",
}

DOOR2_DRUG_MENU = "Door2_panel3"

_OVARIAN_CANCERS = frozenset(
    {"hgsoc", "ovarian", "ovarian_cancer", "ovarian_cancer_hgs"}
)

# Locked descriptive GSE165897 paired shifts (from pillar_e v12 report; not causal claims).
GSE165897_STROMAL_CAF_SHIFTS: Tuple[GSE165897CompartmentShift, ...] = (
    GSE165897CompartmentShift(
        compartment="stromal_CAF",
        gene="LEPR",
        n_pairs=11,
        n_up=10,
        n_down=0,
        n_zero=1,
        median_delta=0.339829,
        p_exact=0.001953,
        bh_q=0.043945,
        note="Exact paired signed-rank; method-sensitive vs asymptotic Wilcoxon (RUO).",
    ),
    GSE165897CompartmentShift(
        compartment="stromal_CAF",
        gene="PI16",
        n_pairs=11,
        n_up=10,
        n_down=0,
        n_zero=1,
        median_delta=0.339260,
        p_exact=0.001953,
        bh_q=0.043945,
        note="Exact paired signed-rank; method-sensitive vs asymptotic Wilcoxon (RUO).",
    ),
)

_MODEL_CACHE: Optional[Dict[str, Any]] = None


def _load_pillar_model() -> Dict[str, Any]:
    global _MODEL_CACHE
    if _MODEL_CACHE is None:
        _MODEL_CACHE = pillar_e.load_model(_MODEL_JSON_PATH)
    return _MODEL_CACHE


def _impute_gene_expression(
    gene: str,
    idx: int,
    tier2: Tier2TranscriptomicInput,
    transforms: Dict[str, Any],
    overrides: Optional[Dict[str, float]],
) -> float:
    if overrides and gene in overrides:
        return float(overrides[gene])
    center = transforms["expression_center"][idx]
    scale = transforms["expression_scale"][idx]

    if gene == "VDR":
        if tier2.vdr_expr is not None:
            return float(tier2.vdr_expr)
        if tier2.z_VDR is not None:
            return center + float(tier2.z_VDR) * scale
    elif gene == "MFAP4" and tier2.mfap4_expr is not None:
        return float(tier2.mfap4_expr)
    elif gene == "EPHA2":
        if tier2.epha2_expr is not None:
            return float(tier2.epha2_expr)
        if tier2.z_EPHA2 is not None:
            return center + float(tier2.z_EPHA2) * scale
    elif gene == "PARP1":
        if tier2.parp1_expr_log2tpm is not None:
            return float(tier2.parp1_expr_log2tpm)
        if tier2.parp1_rna_z is not None:
            return center + float(tier2.parp1_rna_z) * scale
    z_attr = getattr(tier2, f"z_{gene}", None)
    if z_attr is not None:
        return center + float(z_attr) * scale
    return float(center)


def build_molecular_inputs(
    tier2: Tier2TranscriptomicInput,
    post_h_clean: float,
    post_s_sen: float,
    menu: str = "core4",
) -> Dict[str, float]:
    model = _load_pillar_model()
    if menu not in model["transforms"]:
        raise ValueError(f"Unknown Pillar E transform menu: {menu}")
    transforms = model["transforms"][menu]
    overrides = tier2.pillar_e_molecular

    molecular: Dict[str, float] = {
        "H_clean": float(post_h_clean),
        "S_sen": float(post_s_sen),
    }
    for idx, gene in enumerate(pillar_e.GENES):
        molecular[gene] = _impute_gene_expression(gene, idx, tier2, transforms, overrides)
    return molecular


def _head_predictions(
    molecular: Dict[str, float],
    head: str,
    model: Dict[str, Any],
    drugs: str = DOOR2_DRUG_MENU,
) -> PillarEV12HeadReceipt:
    # Prefer CrisPROUnifiedMLEngine when registry is loadable (SHA-locked Stage-2B).
    rows: List[Dict[str, Any]]
    try:
        from api.ml import get_crispro_unified_ml

        rows = get_crispro_unified_ml().predict_ovarian_door2_drugs(
            molecular, drugs=drugs, head=head
        )
    except Exception:
        rows = pillar_e.predict(molecular, drugs=drugs, head=head, model=model)
    preds = [
        PillarEV12DrugScore(
            drug=r["drug"],
            score=float(r["score"]),
            probability=float(r["probability"]),
            probability_target=str(r["probability_target"]),
        )
        for r in rows
    ]
    return PillarEV12HeadReceipt(
        head_id=head,
        head_alias=HEAD_ALIAS.get(head, head),
        menu=drugs,
        predictions=preds,
    )


def build_pillar_e_v12_receipt(
    cancer_type: str,
    tier2: Tier2TranscriptomicInput,
    post_h_clean: Optional[float],
    post_s_sen: Optional[float],
    model_sha256: str,
    standalone_sha256: str,
) -> PillarEV12Receipt:
    base = PillarEV12Receipt(
        enabled=False,
        model_sha256=model_sha256,
        standalone_sha256=standalone_sha256,
        gse165897_compartment_shifts=list(GSE165897_STROMAL_CAF_SHIFTS),
        ruo_note=(
            "Pillar E v12 mechanistic drug ranking overlay (non-clinical_use). "
            "GSE165897 shifts are descriptive audit evidence only."
        ),
    )
    cancer = (cancer_type or "").strip().lower()
    if cancer not in _OVARIAN_CANCERS:
        base.skip_reason = f"cancer_type={cancer_type!r} outside ovarian/HGSOC scope"
        return base
    if post_h_clean is None or post_s_sen is None:
        base.skip_reason = "post_H_clean and post_S_sen required for Pillar E v12"
        return base

    try:
        model = _load_pillar_model()
        heads: List[PillarEV12HeadReceipt] = []
        for head in ("v12_sparse_core4_logistic_q75", "v12_sparse_core8_logistic_q75"):
            if head not in model.get("models", {}):
                continue
            head_menu = model["models"][head].get("menu", "core4")
            molecular = build_molecular_inputs(
                tier2, float(post_h_clean), float(post_s_sen), menu=head_menu
            )
            heads.append(_head_predictions(molecular, head, model))
        return PillarEV12Receipt(
            enabled=True,
            model_sha256=model_sha256,
            standalone_sha256=standalone_sha256,
            heads=heads,
            gse165897_compartment_shifts=list(GSE165897_STROMAL_CAF_SHIFTS),
            molecular_summary={
                "H_clean": molecular["H_clean"],
                "S_sen": molecular["S_sen"],
                "buffer": molecular["S_sen"] - molecular["H_clean"],
            },
            ruo_note=base.ruo_note,
        )
    except Exception as exc:
        base.skip_reason = f"Pillar E v12 inference error: {exc}"
        return base