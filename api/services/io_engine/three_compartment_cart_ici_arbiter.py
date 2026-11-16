"""Three-compartment CAR-T / ICI arbiter (C1 bag, C2 blood, C3 solid biopsy).

RUO — evidence locks cite zeta_immunotherapy_contract_v3.json; C3 bulk
imperative uses GSE168204 cross-test receipt on disk when labels supplied.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, MutableMapping, Optional, Tuple

import numpy as np

from api.services.immunotherapy.cart_ici_v3 import (
    score_ici_biopsy,
    score_infusion_bag,
    score_in_vivo_blood,
)

TRIAD_CD8 = ("CD8A", "CD8B", "CD4", "IL7R", "TCF7")
TRIAD_TREG = ("FOXP3", "IL2RA")
MYELOID_GATE = ("TREM2", "SPP1", "CD163", "TGFB1")
APCAF_TREG = ("HLA-DRA", "CD74", "FAP")
COSTIM = ("CD80", "CD86")

ALL_PANEL_GENES = (
    "ZNF683",
    "GNLY",
    "TCF7",
    "TOX",
    "CD8A",
    "CD8B",
    "CD4",
    "IL7R",
    "FOXP3",
    "IL2RA",
    "TREM2",
    "SPP1",
    "CD163",
    "TGFB1",
    "SLC2A3",
    "HLA-DRA",
    "CD74",
    "FAP",
    "CD80",
    "CD86",
)

_METRIC_LOCKS: Dict[str, Any] = {
    "contract_version": "zeta_immunotherapy_contract_v3",
    "c1_cart_infusion_bag": {
        "Bag_Index_3_primary_CR_auroc": 0.880952380952381,
        "Bag_Index_3_primary_CR_q": 0.008307831178192,
        "Bag_low_cyto_1_minus_f_cyto_marker_failure_rate": 0.81,
        "cohort": "Deng_GSE151511",
        "scorer": "score_infusion_bag",
    },
    "c2_cart_in_vivo_blood": {
        "pooled_oof_auroc": 0.782051282051282,
        "within_fold_mean_auroc": 0.8233333333333335,
        "loto_auroc_manuscript_reference": 0.8923,
        "loto_auroc_note": "Manuscript cite; not re-stored in contract v3 JSON — use within_fold_mean for API locks.",
        "coefficients_prose_reference": {
            "intercept": -0.223724,
            "load_ZNF683": 0.409429,
            "load_GNLY": 0.353096,
            "cyto_absent": -0.481209,
            "log1p_spd": -0.614876,
            "prior_regimens": -1.162078,
            "prior_auto_sct": 0.938110,
        },
        "scorer": "score_in_vivo_blood",
    },
    "c3_ici_tumor_biopsy": {
        "gse168204_receipt": "docs/proofs/gse168204_three_compartment_cross_test_receipt.json",
        "neopembrov_receipt": "publications/06-io-response-prediction/receipts/gse227666_neopembrov_loo_cv/",
        "scorer_bulk": "compute_three_compartment_scores",
        "scorer_ici_contract": "score_ici_biopsy",
    },
}


def get_metric_locks() -> Dict[str, Any]:
    return dict(_METRIC_LOCKS)


def _z_across(patients: Mapping[str, Mapping[str, float]], gene: str) -> Dict[str, float]:
    vals = []
    pids: List[str] = []
    for pid, expr in patients.items():
        v = expr.get(gene)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            continue
        pids.append(pid)
        vals.append(float(v))
    if len(vals) < 2:
        return {pid: float(vals[0]) if vals else float("nan") for pid in patients}
    arr = np.asarray(vals, dtype=float)
    mu = float(arr.mean())
    sd = float(arr.std(ddof=0))
    if sd < 1e-12:
        sd = 1.0
    return {pid: (float(patients[pid][gene]) - mu) / sd for pid in pids if gene in patients[pid]}


def _mean_z(patients: Mapping[str, Mapping[str, float]], genes: Tuple[str, ...]) -> Dict[str, float]:
    zmaps = [_z_across(patients, g) for g in genes]
    out: Dict[str, float] = {}
    for pid in patients:
        parts = []
        for zm in zmaps:
            if pid in zm and not math.isnan(zm[pid]):
                parts.append(zm[pid])
        out[pid] = float(np.mean(parts)) if parts else float("nan")
    return out


def _genes_present(expr: Mapping[str, float], genes: Tuple[str, ...]) -> Tuple[List[str], List[str]]:
    missing = [g for g in genes if g not in expr or expr[g] is None]
    present = [g for g in genes if g not in missing]
    return present, missing


def compute_three_compartment_scores(
    expression_by_patient: Mapping[str, Mapping[str, float]],
) -> Dict[str, Any]:
    """C3 bulk imperative scores (GSE168204 formulas)."""
    if not expression_by_patient:
        return {"ruo": True, "n_patients": 0, "patients": []}

    patients_out: List[Dict[str, Any]] = []
    z683 = _z_across(expression_by_patient, "ZNF683")
    zgnly = _z_across(expression_by_patient, "GNLY")
    z_tcf7 = _z_across(expression_by_patient, "TCF7")
    z_tox = _z_across(expression_by_patient, "TOX")
    z_triad_cd8 = _mean_z(expression_by_patient, TRIAD_CD8)
    z_triad_treg = _mean_z(expression_by_patient, TRIAD_TREG)
    z_myeloid = _mean_z(expression_by_patient, MYELOID_GATE)
    z_glut3 = _z_across(expression_by_patient, "SLC2A3")

    for pid, expr in expression_by_patient.items():
        present, missing = _genes_present(expr, ALL_PANEL_GENES)
        e_eff = float("nan")
        if pid in z683 and pid in zgnly:
            e_eff = 0.5 * (z683[pid] + zgnly[pid])
        s_triad = float("nan")
        if pid in z_triad_cd8 and pid in z_triad_treg:
            s_triad = z_triad_cd8[pid] - z_triad_treg[pid]
        naive = float("nan")
        if pid in z_tcf7 and pid in z_tox:
            naive = z_tcf7[pid] - z_tox[pid]
        e_myeloid = float("nan")
        if not math.isnan(e_eff) and pid in z_myeloid:
            e_myeloid = e_eff - 0.5 * z_myeloid[pid]
        glut3 = z_glut3.get(pid, float("nan"))
        patients_out.append(
            {
                "patient_id": pid,
                "scores": {
                    "E_effector": None if math.isnan(e_eff) else e_eff,
                    "S_triad": None if math.isnan(s_triad) else s_triad,
                    "naive_bulk_TCF7_minus_TOX": None if math.isnan(naive) else naive,
                    "E_effector_myeloid_gated": None if math.isnan(e_myeloid) else e_myeloid,
                    "z_SLC2A3_GLUT3": None if math.isnan(glut3) else glut3,
                },
                "genes_present_n": len(present),
                "genes_missing": missing,
            }
        )

    return {
        "ruo": True,
        "compartment": "C3_solid_tumor_biopsy_bulk",
        "n_patients": len(patients_out),
        "patients": patients_out,
        "method": "three_compartment_cart_ici_v1",
    }


def _auroc_mannwhitney(scores: List[float], labels: List[int]) -> Optional[float]:
    if len(scores) != len(labels) or len(scores) < 4:
        return None
    if len(set(labels)) < 2:
        return None
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    r1 = sum(ranks[i] for i, y in enumerate(labels) if y == 1)
    n1 = sum(1 for y in labels if y == 1)
    n0 = len(labels) - n1
    if n0 == 0 or n1 == 0:
        return None
    u = r1 - n1 * (n1 + 1) / 2.0
    return float(u / (n1 * n0))


def _bootstrap_auroc_ci(
    scores: List[float], labels: List[int], n_boot: int = 2000, seed: int = 42
) -> Tuple[Optional[float], Optional[float]]:
    rng = np.random.default_rng(seed)
    if len(scores) < 4 or len(set(labels)) < 2:
        return None, None
    boots: List[float] = []
    n = len(scores)
    for _ in range(n_boot):
        idx = rng.integers(0, n, size=n)
        s = [scores[i] for i in idx]
        y = [labels[i] for i in idx]
        if len(set(y)) < 2:
            continue
        a = _auroc_mannwhitney(s, y)
        if a is not None:
            boots.append(a)
    if len(boots) < 50:
        return None, None
    arr = np.asarray(boots)
    return float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))


def _cohort_metrics_from_scores(
    patients: List[Dict[str, Any]], score_key: str, response_labels: Mapping[str, int]
) -> Dict[str, Any]:
    rows = []
    for row in patients:
        pid = row["patient_id"]
        if pid not in response_labels:
            continue
        val = row["scores"].get(score_key)
        if val is None:
            continue
        rows.append((float(val), int(response_labels[pid])))
    if len(rows) < 4:
        return {"n": len(rows), "auroc": None, "reason": "insufficient_n_or_single_class"}
    scores = [r[0] for r in rows]
    labels = [r[1] for r in rows]
    auroc = _auroc_mannwhitney(scores, labels)
    ci_lo, ci_hi = _bootstrap_auroc_ci(scores, labels)
    return {
        "n": len(rows),
        "auroc": auroc,
        "bootstrap_95_ci_low": ci_lo,
        "bootstrap_95_ci_high": ci_hi,
        "score_key": score_key,
    }


def evaluate_week4_blood_gates(case: Mapping[str, Any]) -> Dict[str, Any]:
    """Week-4 pharmacodynamic gates (manuscript P8 / P6 illustrations).

    Expected optional fields on ``case``:
    - tgfb1_cxcr4_fakeout_fraction (0–1)
    - cytotoxic_fraction
    - top1_clone_pct
  """
    fakeout = case.get("tgfb1_cxcr4_fakeout_fraction")
    cyto = case.get("cytotoxic_fraction")
    top1 = case.get("top1_clone_pct")
    gate1_fail = None
    if fakeout is not None:
        gate1_fail = float(fakeout) >= 0.5
    gate2_polyclonal = None
    if top1 is not None:
        gate2_polyclonal = float(top1) < 5.0
    return {
        "gate1_tgfb1_cxcr4_fakeout_fail": gate1_fail,
        "gate2_polyclonal_top1_lt_5pct": gate2_polyclonal,
        "cytotoxic_fraction": cyto,
        "provenance": "week4_manuscript_gates_P8_P6",
    }


def evaluate_solid_tumor_microenvironment_gates(
    expression: Mapping[str, float],
    *,
    tam_z_threshold: float = 0.0,
    apcaf_min_expr: float = 0.0,
    costim_max_expr: float = 0.0,
) -> Dict[str, Any]:
    """TAM burden (TREM2/SPP1) + apCAF–Treg sink (HLA-DRA, CD74, FAP high; CD80/86 absent)."""
    tam_genes, tam_miss = _genes_present(expression, ("TREM2", "SPP1"))
    tam_vals = [float(expression[g]) for g in tam_genes]
    tam_high = bool(tam_vals and np.mean(tam_vals) > tam_z_threshold)

    apcaf_genes, apcaf_miss = _genes_present(expression, APCAF_TREG)
    apcaf_high = all(float(expression[g]) > apcaf_min_expr for g in apcaf_genes)
    costim_genes, costim_miss = _genes_present(expression, COSTIM)
    costim_absent = all(float(expression.get(g, 0.0)) <= costim_max_expr for g in COSTIM)

    apcaf_treg_sink = apcaf_high and costim_absent and len(apcaf_genes) == 3
    return {
        "tam_high_signal": tam_high,
        "apcaf_treg_sink": apcaf_treg_sink,
        "tam_genes_used": tam_genes,
        "tam_genes_missing": tam_miss,
        "apcaf_genes_missing": apcaf_miss,
        "costim_genes_missing": costim_miss,
        "ruo": True,
    }


def score_compartment_c1(payload: Dict[str, Any]) -> Dict[str, Any]:
    result = score_infusion_bag(payload)
    f_cyto = payload.get("f_cyto_marker")
    warnings: List[str] = []
    if f_cyto is not None and float(f_cyto) >= 0.5:
        warnings.append("AACR_TGFb_long_culture_ex_vivo_burnout_risk")
    return {
        "compartment": "C1_cart_infusion_bag",
        "result": result,
        "metric_locks": _METRIC_LOCKS["c1_cart_infusion_bag"],
        "warnings": warnings,
        "ruo": True,
    }


def score_compartment_c2(payload: Dict[str, Any], *, week4_case: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    result = score_in_vivo_blood(payload)
    week4 = evaluate_week4_blood_gates(week4_case or {})
    return {
        "compartment": "C2_cart_in_vivo_blood",
        "result": result,
        "week4_gates": week4,
        "metric_locks": _METRIC_LOCKS["c2_cart_in_vivo_blood"],
        "ruo": True,
    }


def score_compartment_c3(
    biopsy_payload: Optional[Dict[str, Any]] = None,
    bulk_expression_by_patient: Optional[Mapping[str, Mapping[str, float]]] = None,
    response_labels: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "compartment": "C3_solid_tumor_biopsy",
        "metric_locks": _METRIC_LOCKS["c3_ici_tumor_biopsy"],
        "ruo": True,
    }
    if biopsy_payload:
        out["ici_contract"] = score_ici_biopsy(biopsy_payload)
    if bulk_expression_by_patient:
        bulk = compute_three_compartment_scores(bulk_expression_by_patient)
        out["bulk_scores"] = bulk
        if response_labels:
            metrics = {}
            for key in (
                "E_effector",
                "S_triad",
                "naive_bulk_TCF7_minus_TOX",
                "E_effector_myeloid_gated",
                "z_SLC2A3_GLUT3",
            ):
                metrics[key] = _cohort_metrics_from_scores(bulk["patients"], key, response_labels)
            out["bulk_cohort_metrics"] = metrics
        gates_by_patient: Dict[str, Any] = {}
        for pid, expr in bulk_expression_by_patient.items():
            gates_by_patient[pid] = evaluate_solid_tumor_microenvironment_gates(expr)
        out["microenvironment_gates"] = gates_by_patient
    return out


def run_three_compartment_arbiter(
    expression_by_patient: Mapping[str, Mapping[str, float]],
    response_labels: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    """Legacy entry: C3 bulk only + optional cohort metrics."""
    bulk = compute_three_compartment_scores(expression_by_patient)
    out: Dict[str, Any] = {
        **bulk,
        "metric_locks": get_metric_locks(),
        "cohort_metrics": None,
    }
    if response_labels and bulk.get("patients"):
        metrics = {}
        for key in (
            "E_effector",
            "S_triad",
            "naive_bulk_TCF7_minus_TOX",
            "E_effector_myeloid_gated",
            "z_SLC2A3_GLUT3",
        ):
            metrics[key] = _cohort_metrics_from_scores(bulk["patients"], key, response_labels)
        out["cohort_metrics"] = metrics
    return out


def run_unified_three_compartment_arbiter(
    *,
    c1_payload: Optional[Dict[str, Any]] = None,
    c2_payload: Optional[Dict[str, Any]] = None,
    c2_week4_case: Optional[Dict[str, Any]] = None,
    c3_biopsy_payload: Optional[Dict[str, Any]] = None,
    c3_bulk_expression_by_patient: Optional[Mapping[str, Mapping[str, float]]] = None,
    c3_response_labels: Optional[Mapping[str, int]] = None,
) -> Dict[str, Any]:
    compartments: Dict[str, Any] = {}
    if c1_payload is not None:
        compartments["C1"] = score_compartment_c1(c1_payload)
    if c2_payload is not None:
        compartments["C2"] = score_compartment_c2(c2_payload, week4_case=c2_week4_case)
    if c3_biopsy_payload is not None or c3_bulk_expression_by_patient is not None:
        compartments["C3"] = score_compartment_c3(
            biopsy_payload=c3_biopsy_payload,
            bulk_expression_by_patient=c3_bulk_expression_by_patient,
            response_labels=c3_response_labels,
        )
    return {
        "ruo": True,
        "method": "three_compartment_unified_v1",
        "metric_locks": get_metric_locks(),
        "compartments": compartments,
    }


def load_gse168204_receipt_summary() -> Optional[Dict[str, Any]]:
    candidates = [
        Path(__file__).resolve().parents[5] / "docs" / "proofs" / "gse168204_three_compartment_cross_test_receipt.json",
        Path.cwd() / "docs" / "proofs" / "gse168204_three_compartment_cross_test_receipt.json",
    ]
    for p in candidates:
        if p.is_file():
            try:
                return json.loads(p.read_text())
            except Exception:
                return None
    return None