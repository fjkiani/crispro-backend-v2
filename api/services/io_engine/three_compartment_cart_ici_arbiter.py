"""
Three-compartment CAR-T / ICI composite scores (RUO).

Mirrors `scripts/publications/gse168204_three_compartment_cross_test.py` gene sets
and z-scored composite formulas for API use (no re-run of cohort benchmarks here).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

GENES_E_EFFECTOR: Tuple[str, ...] = ("ZNF683", "GNLY")
GENES_S_TRIAD_POS: Tuple[str, ...] = ("CD8A", "CD8B", "CD4", "IL7R", "TCF7")
GENES_S_TRIAD_NEG: Tuple[str, ...] = ("FOXP3", "IL2RA")
GENES_NAIVE: Tuple[str, ...] = ("TCF7", "TOX")
GENES_MYELOID: Tuple[str, ...] = ("TREM2", "SPP1", "CD163", "TGFB1")
GENE_SLC2A3 = "SLC2A3"

ALL_PANEL_GENES: Tuple[str, ...] = tuple(
    dict.fromkeys(
        list(GENES_E_EFFECTOR)
        + list(GENES_S_TRIAD_POS)
        + list(GENES_S_TRIAD_NEG)
        + list(GENES_NAIVE)
        + list(GENES_MYELOID)
        + [GENE_SLC2A3]
    )
)


def _norm_gene(gene: str) -> str:
    return str(gene).strip().upper()


def _norm_expr_map(expr: Mapping[str, Any]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for k, v in expr.items():
        try:
            out[_norm_gene(k)] = float(v)
        except (TypeError, ValueError):
            continue
    return out


def _cohort_z(
    expression_by_patient: Dict[str, Dict[str, float]], genes: Sequence[str]
) -> Tuple[Dict[str, Optional[np.ndarray]], List[str]]:
    """Per-gene z vectors aligned to patient iteration order (values list)."""
    patient_ids = list(expression_by_patient.keys())
    n = len(patient_ids)
    zmap: Dict[str, Optional[np.ndarray]] = {}
    for gene in genes:
        g = _norm_gene(gene)
        vals = np.array(
            [expression_by_patient[pid].get(g, np.nan) for pid in patient_ids],
            dtype=float,
        )
        if np.all(np.isnan(vals)):
            zmap[g] = None
            continue
        mu = np.nanmean(vals)
        sd = np.nanstd(vals)
        if sd == 0 or np.isnan(sd):
            zmap[g] = np.zeros(n, dtype=float)
        else:
            zmap[g] = (vals - mu) / sd
    return zmap, patient_ids


def _mean_z(zmap: Dict[str, Optional[np.ndarray]], genes: Sequence[str], n: int) -> np.ndarray:
    stacks = [zmap[_norm_gene(g)] for g in genes if zmap.get(_norm_gene(g)) is not None]
    if not stacks:
        return np.full(n, np.nan)
    return np.vstack(stacks).mean(axis=0)


def _score_metrics(y: np.ndarray, s: np.ndarray) -> Dict[str, Any]:
    try:
        from sklearn.metrics import roc_auc_score
    except ImportError:
        roc_auc_score = None  # type: ignore

    mask = ~(np.isnan(y) | np.isnan(s))
    y_f, s_f = y[mask], s[mask]
    n = int(len(y_f))
    if n < 5 or len(np.unique(y_f)) < 2:
        return {"n": n, "auroc": None, "reason": "insufficient_n_or_single_class"}
    auroc = float(roc_auc_score(y_f, s_f)) if roc_auc_score else None
    return {
        "n": n,
        "auroc": auroc,
        "responder_mean": float(np.mean(s_f[y_f == 1])) if np.any(y_f == 1) else None,
        "non_responder_mean": float(np.mean(s_f[y_f == 0])) if np.any(y_f == 0) else None,
    }


def compute_three_compartment_scores(
    expression_by_patient: Dict[str, Mapping[str, Any]],
) -> Dict[str, Any]:
    """
    Compute compartment composite scores for each patient (cohort z within request).
    """
    if not expression_by_patient:
        return {
            "ruo": True,
            "method": "three_compartment_cart_ici_v1",
            "patients": [],
            "cohort_metrics": None,
            "provenance": {"gene_panel": list(ALL_PANEL_GENES)},
        }

    normalized: Dict[str, Dict[str, float]] = {
        pid: _norm_expr_map(expr) for pid, expr in expression_by_patient.items()
    }
    zmap, patient_ids = _cohort_z(normalized, ALL_PANEL_GENES)
    n = len(patient_ids)

    e_eff = 0.5 * (_mean_z(zmap, ["ZNF683"], n) + _mean_z(zmap, ["GNLY"], n))
    s_triad = _mean_z(zmap, GENES_S_TRIAD_POS, n) - _mean_z(zmap, GENES_S_TRIAD_NEG, n)
    naive = _mean_z(zmap, ["TCF7"], n) - _mean_z(zmap, ["TOX"], n)
    myeloid = _mean_z(zmap, GENES_MYELOID, n)
    e_myeloid_gated = e_eff - 0.5 * myeloid
    slc2a3 = _mean_z(zmap, [GENE_SLC2A3], n)

    missing: List[str] = []
    for g in ALL_PANEL_GENES:
        if all(g not in normalized[pid] for pid in patient_ids):
            missing.append(g)

    patients_out = []
    for i, pid in enumerate(patient_ids):
        patients_out.append(
            {
                "patient_id": pid,
                "scores": {
                    "E_effector": float(e_eff[i]) if not np.isnan(e_eff[i]) else None,
                    "S_triad": float(s_triad[i]) if not np.isnan(s_triad[i]) else None,
                    "naive_bulk_TCF7_minus_TOX": float(naive[i]) if not np.isnan(naive[i]) else None,
                    "E_effector_myeloid_gated": float(e_myeloid_gated[i])
                    if not np.isnan(e_myeloid_gated[i])
                    else None,
                    "z_SLC2A3_GLUT3": float(slc2a3[i]) if not np.isnan(slc2a3[i]) else None,
                },
            }
        )

    return {
        "ruo": True,
        "method": "three_compartment_cart_ici_v1",
        "n_patients": len(patient_ids),
        "genes_missing_entirely": missing,
        "patients": patients_out,
        "provenance": {
            "receipt_anchor": "docs/proofs/gse168204_three_compartment_cross_test_receipt.json",
            "gene_panel": list(ALL_PANEL_GENES),
            "formula_notes": {
                "E_effector": "0.5*(z(ZNF683)+z(GNLY))",
                "S_triad": "mean(z pos CD8/IL7R/TCF7) - mean(z FOXP3/IL2RA)",
                "naive_bulk_TCF7_minus_TOX": "z(TCF7)-z(TOX)",
                "E_effector_myeloid_gated": "E_effector - 0.5*mean(z myeloid)",
                "z_SLC2A3_GLUT3": "z(SLC2A3)",
            },
        },
    }


def run_three_compartment_arbiter(
    expression_by_patient: Dict[str, Mapping[str, Any]],
    response_labels: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Full arbiter output; optional labels enable in-request AUROC (exploratory only)."""
    base = compute_three_compartment_scores(expression_by_patient)
    if not response_labels or not base.get("patients"):
        base["cohort_metrics"] = None
        return base

    patient_ids = [p["patient_id"] for p in base["patients"]]
    y = np.array([int(response_labels.get(pid, np.nan)) for pid in patient_ids], dtype=float)

    score_arrays = {}
    for key in (
        "E_effector",
        "S_triad",
        "naive_bulk_TCF7_minus_TOX",
        "E_effector_myeloid_gated",
        "z_SLC2A3_GLUT3",
    ):
        score_arrays[key] = np.array(
            [p["scores"].get(key) if p["scores"].get(key) is not None else np.nan for p in base["patients"]],
            dtype=float,
        )

    cohort_metrics = {
        name: _score_metrics(y, arr) for name, arr in score_arrays.items()
    }
    base["cohort_metrics"] = cohort_metrics
    return base