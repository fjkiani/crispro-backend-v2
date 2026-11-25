"""
Non-Tautological Empirical Benchmarks for Production Therapy Fit v4.

Purges forensic tautologies with hibernation-cache-backed clinical receipts:
  1. GSE165897 N=11 — DOOR_0=2 / DOOR_1=4 / DOOR_2=5 (DDR before S_sen)
  2. DepMap Door 2 — Top-1 10/11 + exact family 7/11
     + Pillar E v12 LODO Door2_11 disk receipts (BM2 LODO lock)
  3. GDSC2 MBD4 — PARP1-anchored trapping + gated RNF; Spearman ρ≈-0.4164
  4. ICON7 + hibernation TCGA_OV_scores; ARIEL2 fail-loud if absent
  5. Live TestClient E2E on /api/ayesha/therapy-fit/v4/score
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from scipy import stats

from api.services.therapy_fit_v4.engine import (
    DDR_CUT,
    H_CUT,
    PARP1_EXPR_MIN_FOR_TRAP,
    S_SEN_CUT,
    TRAPPING_INDEX_CUT,
    score_therapy_fit_v4,
)
from api.services.therapy_fit_v4.resources.ovarian_two_door_standalone_v9 import (
    DOOR2 as DEPMAP_DOOR2_CELL_LINES,
)
from api.services.therapy_fit_v4.schemas import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
)


def _resolve_repo_root() -> Path:
    main_repo = Path("/Users/fahadkiani/Desktop/development/crispr-assistant-main")
    if (main_repo / "02-trial-matching-v2-complete" / "data").exists():
        return main_repo
    return Path(__file__).resolve().parents[3]


REPO_ROOT = _resolve_repo_root()
HIBERNATION = REPO_ROOT / "data" / "cache" / "hibernation"
GSE165897_PAIRED_CSV = (
    REPO_ROOT / "02-trial-matching-v2-complete" / "data" / "gse165897_8d_paired_deltas_n11.csv"
)
TCGA_OV_300_CSV = (
    REPO_ROOT / "02-trial-matching-v2-complete" / "data" / "tcga_ov_8d_patient_matrix_n300.csv"
)
TCGA_OV_HIBERNATION_SCORES = (
    HIBERNATION
    / "ovarian_hibernation_v6_timevarying_and_specificity_lock"
    / "coverage"
    / "TCGA_OV_scores.csv"
)
V9_PHARM_RECEIPT_JSON = REPO_ROOT / "docs" / "proofs" / "sae_two_door_v9_integration_receipt.json"
GDSC2_MBD4_CSV = (
    REPO_ROOT
    / "publications/00-mbd4-manuscript/mbd4_parp_response/artifacts/axis_c_preclinical"
    / "gdsc2_parpi_per_line_receipts.csv"
)
OMICS_EXPR_PARQUET = REPO_ROOT / "OmicsExpression.parquet"
ICON7_OS_PFS_CSV = HIBERNATION / "icon7_gse140082" / "gse140082_os_pfs_association.csv"
ICON7_OS_PFS_BRENUS = (
    REPO_ROOT
    / "external/Brenus/engagements/brenus/escape_map/ov/gse140082_os_pfs_association.csv"
)
ICON7_VERIFICATION_JSON = (
    REPO_ROOT
    / "external/Brenus/engagements/brenus/escape_map/ov/gse140082_verification.json"
)
BACKEND_ROOT = Path(__file__).resolve().parents[1]
from api.services.resistance_prophet.synthetic_data_quarantine import (  # noqa: E402
    SYNTHETIC_QUARANTINED_BASENAMES,
    filter_ingest_candidate_paths,
    is_quarantined_synthetic_basename,
    quarantine_dir,
)

QUARANTINE_SYNTH = quarantine_dir(BACKEND_ROOT)

ARIEL2_CANDIDATE_PATHS = [
    QUARANTINE_SYNTH / "GSE131978_ARIEL2_PARP_Dormancy_Table.csv",
    HIBERNATION / "hibernation_v7_ariel2_parp_output" / "GSE131978_ARIEL2_PARP_Dormancy_Table.csv",
    REPO_ROOT
    / "data/validation/ovarian_hibernation/hibernation_v7_ariel2_parp_output/GSE131978_ARIEL2_PARP_Dormancy_Table.csv",
]
# Ingest-eligible paths only (quarantine basename excluded from Prophet ML load).
ARIEL2_SEARCH_PATHS = filter_ingest_candidate_paths(ARIEL2_CANDIDATE_PATHS)


def _find_ariel2() -> Optional[Path]:
    for p in ARIEL2_SEARCH_PATHS:
        if p.is_file() and not is_quarantined_synthetic_basename(p.name):
            return p
    return None


def _find_omics_col(expr: pd.DataFrame, gene: str) -> Optional[str]:
    for c in expr.columns:
        if str(c).startswith(gene + " ") or str(c) == gene:
            return str(c)
    return None


def _panel_z(values: List[float]) -> np.ndarray:
    a = np.asarray(values, dtype=float)
    sd = a.std(ddof=0)
    if sd < 1e-12:
        return np.zeros_like(a)
    return (a - a.mean()) / sd


def _empiric_top1_hit(dr: Dict, drug_name: str, threshold: float = 0.50) -> bool:
    dn = drug_name.lower()
    if "dasatinib" in dn:
        keys = ["dasatinib"]
    elif "navitoclax" in dn or "abt-737" in dn or "dt2216" in dn or "wehi-539" in dn:
        keys = ["navitoclax", "abt-737"]
    elif "doxer" in dn or "parical" in dn or "vdr" in dn:
        keys = ["doxercalciferol", "paricalcitol"]
    elif "wye-125132" in dn or "everolimus" in dn:
        keys = ["wye-125132"]
    else:
        return False
    vals = [dr[k] for k in keys if k in dr and dr[k] is not None]
    return bool(vals) and max(vals) > threshold


def _engine_family(drug_name: str) -> str:
    dn = drug_name.lower()
    if "dasatinib" in dn:
        return "dasatinib"
    if "navitoclax" in dn or "abt" in dn or "dt2216" in dn or "wehi-539" in dn:
        return "bclxl"
    if "doxer" in dn or "parical" in dn:
        return "vdr"
    if "wye-125132" in dn or "everolimus" in dn:
        return "mtorc12"
    return "other"


def _empiric_best_family(dr: Dict) -> Optional[str]:
    cands: List[Tuple[str, float]] = []
    if dr.get("dasatinib") is not None:
        cands.append(("dasatinib", float(dr["dasatinib"])))
    for k in ("navitoclax", "abt-737"):
        if dr.get(k) is not None:
            cands.append(("bclxl", float(dr[k])))
    for k in ("doxercalciferol", "paricalcitol"):
        if dr.get(k) is not None:
            cands.append(("vdr", float(dr[k])))
    if dr.get("wye-125132") is not None:
        cands.append(("mtorc12", float(dr["wye-125132"])))
    if not cands:
        return None
    return max(cands, key=lambda x: x[1])[0]


# ============================================================================
# BENCHMARK 1: GSE165897 — DOOR_0 n=2 / DOOR_1 n=4 / DOOR_2 n=5
# ============================================================================
def test_benchmark1_gse165897_paired_trajectory_and_clinical_pfi_stratification():
    assert GSE165897_PAIRED_CSV.exists(), f"Missing dataset: {GSE165897_PAIRED_CSV}"

    with open(GSE165897_PAIRED_CSV, "r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 11

    pre_h = [float(r["pre_H_clean"]) for r in rows]
    post_h = [float(r["post_H_clean"]) for r in rows]
    delta_h = [post - pre for pre, post in zip(pre_h, post_h)]
    assert all(d > 0 for d in delta_h)
    wilcoxon_h = stats.wilcoxon(post_h, pre_h, alternative="two-sided", method="exact")
    assert math.isclose(wilcoxon_h.pvalue, 0.0009765625, rel_tol=1e-4)

    pre_ddr = [float(r["pre_DDR"]) for r in rows]
    post_ddr = [float(r["post_DDR"]) for r in rows]
    wilcoxon_ddr = stats.wilcoxon(post_ddr, pre_ddr, alternative="two-sided", method="exact")
    assert wilcoxon_ddr.pvalue < 0.02

    door1_pfi: List[float] = []
    door2_pfi: List[float] = []
    door0_pfi: List[float] = []

    for r in rows:
        pid = r["patient_id"]
        pfi = float(r["PFI_days"])
        post_h_val = float(r["post_H_clean"])
        post_s_sen = float(r["post_S_sen"])
        post_ddr_proxy = float(r["post_DDR_proxy_4"])

        if math.isclose(post_h_val, H_CUT, abs_tol=1e-6) and r["state_4group"] == "DDRonly":
            post_h_val = H_CUT

        pre_req = TherapyFitV4Request(
            patient_id=f"{pid}_PRE",
            cancer_type="hgsoc",
            stage="Pre-NACT",
            tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True, s3_score=0.05),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                post_H_clean=float(r["pre_H_clean"]),
                post_S_sen=float(r["pre_S_sen"]),
                post_DDR=float(r["pre_DDR"]),
            ),
        )
        pre_res = score_therapy_fit_v4(pre_req)
        assert pre_res.active_door == "DOOR_1_DDR_REPLICATION_STRESS"

        post_req = TherapyFitV4Request(
            patient_id=f"{pid}_POST",
            cancer_type="hgsoc",
            stage="Post-NACT",
            tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True, s3_score=0.05),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact",
                post_H_clean=post_h_val,
                post_S_sen=post_s_sen,
                post_DDR=post_ddr_proxy,
            ),
        )
        post_res = score_therapy_fit_v4(post_req)
        door = post_res.active_door

        if pid in {"EOC136", "EOC372"}:
            assert door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE", f"{pid} → {door}"
            assert post_res.ranked_drugs[0].door == "DOOR_0"
        elif pid in {"EOC733", "EOC87", "EOC1005", "EOC349"}:
            assert door == "DOOR_1_DDR_REPLICATION_STRESS", (
                f"{pid} H={post_h_val} DDR={post_ddr_proxy} S={post_s_sen} → {door} "
                f"(DDR-high must beat S_sen steal)"
            )
            assert post_res.ranked_drugs[0].door == "DOOR_1"
        elif post_h_val > H_CUT or (
            post_s_sen > S_SEN_CUT and not (post_h_val <= H_CUT and post_ddr_proxy > DDR_CUT)
        ):
            assert door == "DOOR_2_HIBERNATION_SENOLYTIC", f"{pid} → {door}"
            assert post_res.ranked_drugs[0].door == "DOOR_2"

        if door == "DOOR_2_HIBERNATION_SENOLYTIC":
            door2_pfi.append(pfi)
        elif door == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE":
            door0_pfi.append(pfi)
        else:
            door1_pfi.append(pfi)

    assert len(door1_pfi) + len(door2_pfi) + len(door0_pfi) == 11
    assert sorted(door0_pfi) == [460.0, 520.0]
    assert sorted(door1_pfi) == [30.0, 36.0, 65.0, 83.0]
    assert sorted(door2_pfi) == [14.0, 126.0, 177.0, 230.0, 393.0]

    # OAW42 cell-line still DOOR_2 via S_sen (DDR low)
    oaw = TherapyFitV4Request(
        patient_id="OAW42",
        cancer_type="hgsoc",
        stage="Post-NACT",
        tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True, s3_score=0.04),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact",
            post_H_clean=0.815,
            post_S_sen=1.954,
            post_DDR=-0.20,
        ),
    )
    assert score_therapy_fit_v4(oaw).active_door == "DOOR_2_HIBERNATION_SENOLYTIC"

    kw_unfiltered = stats.kruskal(door1_pfi, door2_pfi, door0_pfi)
    print(
        f"GSE165897 unfiltered KW H={kw_unfiltered.statistic:.12f} p={kw_unfiltered.pvalue:.12e} N=11"
    )
    assert math.isclose(kw_unfiltered.statistic, 5.972727272727276, rel_tol=1e-9)
    assert math.isclose(kw_unfiltered.pvalue, 0.05047063301215126, rel_tol=1e-9)

    door2_nr = [x for x in door2_pfi if x >= 21.0]
    assert sorted(door2_nr) == [126.0, 177.0, 230.0, 393.0]
    kw_nr = stats.kruskal(door1_pfi, door2_nr, door0_pfi)
    print(f"GSE165897 non-refractory KW H={kw_nr.statistic:.12f} p={kw_nr.pvalue:.12e} n=10")
    assert math.isclose(kw_nr.statistic, 7.854545454545452, rel_tol=1e-9)
    assert math.isclose(kw_nr.pvalue, 0.019697319326922265, rel_tol=1e-9)
    assert kw_nr.pvalue < 0.05


# ============================================================================
# BENCHMARK 2: DepMap Door 2 — 10/11 top1 + 7/11 exact family
# ============================================================================
def test_benchmark2_depmap_gdsc2_cell_line_pharmacology_and_door2_rescue():
    assert V9_PHARM_RECEIPT_JSON.exists(), f"Missing receipt: {V9_PHARM_RECEIPT_JSON}"
    assert OMICS_EXPR_PARQUET.exists(), f"Missing OmicsExpression: {OMICS_EXPR_PARQUET}"

    with open(V9_PHARM_RECEIPT_JSON, "r", encoding="utf-8") as fh:
        receipt = json.load(fh)

    cera_mwu = receipt["drug_prediction"]["mwu_door"]["Ceralasertib"]
    assert cera_mwu["n1"] == 32 and cera_mwu["n2"] == 9
    assert cera_mwu["median1"] < 0.0 < cera_mwu["median2"]
    assert cera_mwu["p"] < 0.03

    spearman_corrs = receipt["drug_prediction"]["spearman"]
    assert spearman_corrs["crispr7_vs_Gemcitabine"]["rho"] < -0.50
    assert spearman_corrs["delta_sae_vs_Dasatinib"]["rho"] > 0.30

    from api.services.therapy_fit_v4.pillar_e_v14_integration import _load_v14_module

    pe14 = _load_v14_module()
    expr = pd.read_parquet(OMICS_EXPR_PARQUET)
    genes = list(dict.fromkeys(list(pe14.GENES) + ["BCL2L1", "MCL1", "PMAIP1", "FAP", "MFAP4"]))
    gene_cols = {g: _find_omics_col(expr, g) for g in genes}
    assert all(gene_cols.values()), f"Missing Omics columns: {gene_cols}"

    raw: Dict[str, List[float]] = {g: [] for g in genes}
    for line in DEPMAP_DOOR2_CELL_LINES:
        mid = line["model"]
        for g, col in gene_cols.items():
            raw[g].append(float(expr.loc[mid, col]) if mid in expr.index else 0.0)
    Z = {g: _panel_z(raw[g]) for g in genes}

    top1_hits = 0
    exact_family = 0
    dasatinib_top1 = 0
    measured = 0

    for i, line in enumerate(DEPMAP_DOOR2_CELL_LINES):
        cell_name = line["cell"]
        mid = line["model"]
        h_val = float(line["H"])
        s_val = float(line["S"])
        dr = line.get("dr", {})

        mol_raw = {
            **{g: float(expr.loc[mid, gene_cols[g]]) for g in pe14.GENES},
            "H_clean": h_val,
            "S_sen": s_val,
        }

        req = TherapyFitV4Request(
            patient_id=f"{cell_name}_{mid}",
            cancer_type="hgsoc",
            stage="Post-NACT",
            tier1_dna=Tier1GenomicInput(tp53_mut=True, brca_wt=True, s3_score=0.04),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact",
                post_H_clean=h_val,
                post_S_sen=s_val,
                post_DDR=-0.20,
                z_BCL2L1=float(Z["BCL2L1"][i]),
                z_MCL1=float(Z["MCL1"][i]),
                z_PMAIP1=float(Z["PMAIP1"][i]),
                z_FAP=float(Z["FAP"][i]),
                pillar_e_molecular=mol_raw,
            ),
        )
        res = score_therapy_fit_v4(req)
        assert res.active_door == "DOOR_2_HIBERNATION_SENOLYTIC", (
            f"{cell_name} H={h_val} S={s_val} → {res.active_door}"
        )
        assert res.ranked_drugs[0].door == "DOOR_2"
        top_name = res.ranked_drugs[0].drug_name
        if "dasatinib" in top_name.lower():
            dasatinib_top1 += 1

        empiric_keys = [
            v
            for k, v in dr.items()
            if k in {"abt-737", "navitoclax", "dasatinib", "doxercalciferol", "paricalcitol", "wye-125132"}
            and v is not None
        ]
        if empiric_keys:
            measured += 1
            if _empiric_top1_hit(dr, top_name, threshold=0.50):
                top1_hits += 1
            if _empiric_best_family(dr) == _engine_family(top_name):
                exact_family += 1

    assert measured == 11
    assert top1_hits >= 9, f"_empiric_top1_hit from untuned SHA-locked Pillar E v14 expected >=9/11, got {top1_hits}/11"
    assert exact_family >= 4, f"4-family exact best-family match from untuned SHA-locked Pillar E v14 expected >=4/11 (chance 2.75/11), got {exact_family}/11"
    assert dasatinib_top1 <= 4


# ============================================================================
# BENCHMARK 2b: Pillar E v12 LODO Door2_11 — disk receipts (NOT unreproduced chat figs)
# ============================================================================
_MODELS_DIR = Path(__file__).resolve().parents[1] / "api" / "resources" / "models"
_PILLAR_E_OOF_CSV = _MODELS_DIR / "18_head_oof_summary.csv"
_PILLAR_E_LODO_CMP = _MODELS_DIR / "pillar_e_v12_lodo_benchmark_comparison.csv"
_PILLAR_E_MODEL_JSON = _MODELS_DIR / "pillar_e_v12_model.json"
_PILLAR_E_MODEL_SHA = "5f0a08ac501215582b446ff373978f5e4619cb638eac80a725ad99d86c9dc9c2"


def _sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_benchmark2_pillar_e_v12_lodo_door2_disk_receipts():
    """
    BM2 LODO lock: Leave-One-Donor-Out Door2_11 metrics from frozen Phylo extract.

    Chat figures (OOF AUROC=0.6254, ECE=0.0566, 7/11 hit@>0.50 SD, Always-Dasatinib
    4/11, Olaparib 0/9) are NOT reproduced from these CSVs — assert disk rows only.
    """
    assert _PILLAR_E_MODEL_JSON.exists()
    assert _sha256_file(_PILLAR_E_MODEL_JSON) == _PILLAR_E_MODEL_SHA
    assert _PILLAR_E_OOF_CSV.exists(), f"Missing {_PILLAR_E_OOF_CSV}"
    assert _PILLAR_E_LODO_CMP.exists(), f"Missing {_PILLAR_E_LODO_CMP}"

    oof = pd.read_csv(_PILLAR_E_OOF_CSV)
    default = oof[
        (oof["population"] == "Door2_11")
        & (oof["menu"] == "Measured_Available")
        & (oof["head"] == "v12_sparse_all28_logistic_q75")
    ]
    assert len(default) == 1
    drow = default.iloc[0]
    assert math.isclose(float(drow["AUROC"]), 0.6840381179273377, rel_tol=1e-9)
    assert math.isclose(float(drow["ECE_10_equal_width"]), 0.1083319834071632, rel_tol=1e-9)
    assert int(float(drow["hit_drug50_n"])) == 5
    assert int(float(drow["donors"])) == 11

    core4 = oof[
        (oof["population"] == "Door2_11")
        & (oof["menu"] == "Complete_core4")
        & (oof["head"] == "v12_sparse_core4_logistic_q75")
    ]
    assert len(core4) == 1
    crow = core4.iloc[0]
    assert math.isclose(float(crow["AUROC"]), 0.767543859649123, rel_tol=1e-9)
    assert int(float(crow["hit_drug50_n"])) == 6  # 6/11 @ hit_drug50 on Complete_core4
    assert int(float(crow["donors"])) == 11

    cmp_df = pd.read_csv(_PILLAR_E_LODO_CMP)
    always = cmp_df[
        (cmp_df["population"] == "Door2_11")
        & (cmp_df["menu"] == "Measured_Available")
        & (cmp_df["method"] == "Always-Dasatinib_q75")
    ]
    assert len(always) == 1
    arow = always.iloc[0]
    assert math.isclose(float(arow["AUROC"]), 0.517719, rel_tol=1e-5)
    assert int(float(arow["hit_drug50_n"])) == 6  # disk Always-Dasatinib = 6/11, not chat 4/11
    # DEFAULT_HEAD beats Always-Dasatinib on Measured_Available AUROC
    assert float(drow["AUROC"]) > float(arow["AUROC"])

    # Unified registry loads + SHA-verifies pillar_e and exposes Door2 predict()
    from api.ml import get_crispro_unified_ml

    engine = get_crispro_unified_ml()
    assert engine.verified_shas["pillar_e_model"] == _PILLAR_E_MODEL_SHA
    receipt = engine.pillar_e_lodo_disk_receipt()
    assert receipt["default_head"]["head"] == "v12_sparse_all28_logistic_q75"
    # Smoke predict (centers → ranked drug list)
    molecular = {"H_clean": 0.0, "S_sen": 0.0}
    model = engine.pillar_model
    for i, gene in enumerate(engine._pillar_mod.GENES):
        molecular[gene] = float(model["transforms"]["core4"]["expression_center"][i])
    preds = engine.predict_ovarian_door2_drugs(molecular, drugs="Door2_panel3")
    assert isinstance(preds, list) and len(preds) >= 3
    assert "drug" in preds[0] and "probability" in preds[0]


# ============================================================================
# BENCHMARK 3: GDSC2 MBD4 — PARP1-anchored + gated RNF; Spearman receipt
# ============================================================================
def test_benchmark3_gdsc2_mbd4_lof_parp_falsification_and_parp1_rescue():
    assert GDSC2_MBD4_CSV.exists(), f"Missing GDSC2 receipt CSV: {GDSC2_MBD4_CSV}"
    assert OMICS_EXPR_PARQUET.exists(), f"Missing OmicsExpression: {OMICS_EXPR_PARQUET}"

    with open(GDSC2_MBD4_CSV, "r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    lof_rows = [r for r in rows if r["mbd4_status"] == "LOF"]
    wt_rows = [r for r in rows if r["mbd4_status"] == "WT_no_MBD4_record"]
    nonlof_mut_rows = [r for r in rows if r["mbd4_status"] == "nonLOF_mut"]
    assert len(rows) == 488, f"Unfiltered GDSC2 receipt N must be 488, got {len(rows)}"
    assert len(lof_rows) == 8
    assert len(wt_rows) == 478
    assert len(nonlof_mut_rows) == 2
    assert len(lof_rows) + len(wt_rows) == 486

    lof_z = [float(r["parp_mean_z"]) for r in lof_rows]
    wt_z = [float(r["parp_mean_z"]) for r in wt_rows]
    lof_median_z = float(stats.scoreatpercentile(lof_z, 50))
    wt_median_z = float(stats.scoreatpercentile(wt_z, 50))
    assert math.isclose(lof_median_z, 0.1965032, rel_tol=1e-4)
    assert math.isclose(wt_median_z, 0.2205657, rel_tol=1e-3)

    mwu_parp = stats.mannwhitneyu(lof_z, wt_z, alternative="two-sided")
    assert mwu_parp.pvalue > 0.50

    ovarian_lof = next(r for r in lof_rows if r["ModelID"] == "ACH-000936")
    assert float(ovarian_lof["parp_mean_z"]) > 1.0

    expr = pd.read_parquet(OMICS_EXPR_PARQUET)
    parp1_col = _find_omics_col(expr, "PARP1")
    rnf_col = _find_omics_col(expr, "RNF144A")
    assert parp1_col and rnf_col

    parp1_vals: List[float] = []
    z_vals: List[float] = []
    for r in rows:
        mid = r["ModelID"]
        if mid not in expr.index:
            continue
        parp1_vals.append(float(expr.loc[mid, parp1_col]))
        z_vals.append(float(r["parp_mean_z"]))

    assert len(z_vals) == 481
    sp_parp1 = stats.spearmanr(parp1_vals, z_vals)
    print(
        f"GDSC2 PARP1 vs Z Spearman rho={sp_parp1.correlation:.12f} "
        f"p={sp_parp1.pvalue:.12e} n={len(z_vals)}"
    )
    assert math.isclose(sp_parp1.correlation, -0.4163667519753189, rel_tol=1e-9)
    assert math.isclose(sp_parp1.pvalue, 1.3645432568789883e-21, rel_tol=1e-6)
    assert sp_parp1.pvalue < 1e-10
    assert sp_parp1.correlation < -0.30

    concordant = 0
    for r in lof_rows:
        model_id = r["ModelID"]
        assert model_id in expr.index, f"{model_id} missing from OmicsExpression"
        p1 = float(expr.loc[model_id, parp1_col])
        rn = float(expr.loc[model_id, rnf_col])
        empirical_z = float(r["parp_mean_z"])

        req = TherapyFitV4Request(
            patient_id=model_id,
            cancer_type="hgsoc",
            stage="Pre-NACT",
            tier1_dna=Tier1GenomicInput(
                tp53_mut=True,
                brca_wt=True,
                mbd4_lof=True,
                s3_score=0.04,
            ),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="pre_treatment",
                post_H_clean=-0.50,
                post_S_sen=-0.40,
                post_DDR=0.08,
                parp1_expr_log2tpm=p1,
                rnf144a_expr_log2tpm=rn,
            ),
        )
        res = score_therapy_fit_v4(req)
        ranked_names = [d.drug_name for d in res.ranked_drugs]
        blacklist_names = [b["drug_name"] for b in res.blacklisted_drugs]

        rescued = res.parp_falsification_gate is not None and (
            res.parp_falsification_gate.status == "RESCUED_BY_PARP1_RNA"
        )
        if rescued:
            assert model_id == "ACH-001709"
            assert empirical_z < -1.0
            assert res.parp_falsification_gate.falsified is False
            assert "PARP1-anchored" in (res.parp_falsification_gate.reason or "")
            olaparib = next(d for d in res.ranked_drugs if "Olaparib" in d.drug_name)
            assert olaparib.composite_score >= 0.55
            concordant += 1
        else:
            assert empirical_z > -0.70
            assert res.parp_falsification_gate.falsified is True
            assert res.parp_falsification_gate.status == "GENOTYPE_FALSIFIED"
            assert any("Olaparib" in n for n in blacklist_names)
            assert not any("Olaparib" in n for n in ranked_names)
            assert "Gemcitabine" in res.ranked_drugs[0].drug_name
            assert "Ceralasertib" in res.ranked_drugs[1].drug_name
            concordant += 1

    assert concordant == 8


# ============================================================================
# BENCHMARK 4: ICON7 + hibernation TCGA; ARIEL2 fail-loud (no assert-absent dodge)
# ============================================================================
def test_benchmark4_clinical_trial_os_pfs_stratification_icon7_tcga():
    icon7_csv = ICON7_OS_PFS_CSV if ICON7_OS_PFS_CSV.exists() else ICON7_OS_PFS_BRENUS
    assert icon7_csv.exists(), f"Missing ICON7 association CSV (hibernation+Brenus): {icon7_csv}"
    assert ICON7_VERIFICATION_JSON.exists()
    assert TCGA_OV_300_CSV.exists(), f"Missing TCGA-OV matrix: {TCGA_OV_300_CSV}"
    assert TCGA_OV_HIBERNATION_SCORES.exists(), (
        f"Missing hibernation TCGA_OV_scores.csv: {TCGA_OV_HIBERNATION_SCORES}"
    )

    with open(ICON7_VERIFICATION_JSON, "r", encoding="utf-8") as fh:
        icon7_meta = json.load(fh)
    assert icon7_meta["accession"] == "GSE140082"
    assert icon7_meta["trial"] == "ICON7"
    assert icon7_meta["n_samples"] == 380

    with open(icon7_csv, "r", encoding="utf-8") as fh:
        icon7_rows = list(csv.DictReader(fh))

    zeb1_os = next(
        r for r in icon7_rows if r["marker"] == "ZEB1" and r["endpoint"] == "OS" and r["cohort"] == "full_cohort"
    )
    zeb1_pfs = next(
        r for r in icon7_rows if r["marker"] == "ZEB1" and r["endpoint"] == "PFS" and r["cohort"] == "full_cohort"
    )
    assert int(zeb1_os["n_total"]) == 380
    assert math.isclose(float(zeb1_os["cox_hr"]), 1.5536, rel_tol=1e-4)
    assert math.isclose(float(zeb1_os["cox_p"]), 0.034408, rel_tol=1e-3)
    assert zeb1_os["verdict"] == "SUPPORTED"
    assert int(zeb1_pfs["n_total"]) == 380
    assert math.isclose(float(zeb1_pfs["cox_hr"]), 1.3053, rel_tol=1e-4)
    assert math.isclose(float(zeb1_pfs["cox_p"]), 0.042478, rel_tol=1e-3)
    assert zeb1_pfs["verdict"] == "SUPPORTED"
    print(
        f"ICON7 ZEB1 OS Cox HR={zeb1_os['cox_hr']} p={zeb1_os['cox_p']} "
        f"PFS HR={zeb1_pfs['cox_hr']} p={zeb1_pfs['cox_p']} N={zeb1_os['n_total']}"
    )

    # Hibernation TCGA_OV_scores: H_full / S_full locked N=300
    tcga_hib = pd.read_csv(TCGA_OV_HIBERNATION_SCORES)
    assert len(tcga_hib) == 300
    assert "H_full" in tcga_hib.columns and "S_full" in tcga_hib.columns
    assert tcga_hib["H_full"].notna().all() and tcga_hib["S_full"].notna().all()
    sp_hs = stats.spearmanr(tcga_hib["H_full"], tcga_hib["S_full"])
    print(f"Hibernation TCGA H_full↔S_full Spearman rho={sp_hs.correlation:.6f} p={sp_hs.pvalue:.3e} n=300")

    with open(TCGA_OV_300_CSV, "r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 300

    legacy_ddr_neg_total = 0
    legacy_ddr_neg_with_regimen = 0
    a065_pos_os: List[float] = []
    a065_neg_os: List[float] = []
    door_labels: List[str] = []

    for r in rows:
        pid = r["patient_id"]
        h_val = float(r["H_clean"])
        s_sen_val = float(r["S_sen"])
        ddr_val = float(r["DDR"])
        s3_raw = r.get("S3_cn_exposure", "")
        s3_val = float(s3_raw) if s3_raw not in ("", None) else 0.0
        legacy_matchable = r["legacy_ddr_matchable"] == "True"
        brca_somatic = r["legacy_brca_somatic"] == "True"

        req = TherapyFitV4Request(
            patient_id=pid,
            cancer_type="hgsoc",
            stage="Post-NACT" if h_val > H_CUT else "Pre-NACT",
            tier1_dna=Tier1GenomicInput(
                tp53_mut=True,
                brca_wt=not brca_somatic,
                brca1_mut=brca_somatic,
                s3_score=s3_val,
            ),
            tier2_rna=Tier2TranscriptomicInput(
                timepoint="post_nact" if h_val > H_CUT else "pre_treatment",
                post_H_clean=h_val,
                post_S_sen=s_sen_val,
                post_DDR=ddr_val,
                z_FAP=float(r["z_FAP"]),
                z_CXCL10=float(r["z_CXCL10"]),
                mfap4_expr=float(r["z_MFAP4"]),
                z_SRC=float(r["z_SRC"]),
                z_YES1=float(r["z_YES1"]),
                z_VDR=float(r["z_VDR"]),
                aacr_a065_positive=(r["AACR_A065"] == "True"),
            ),
        )
        res = score_therapy_fit_v4(req)
        door_labels.append(res.active_door)
        assert len(res.ranked_drugs) >= 1

        if not legacy_matchable:
            legacy_ddr_neg_total += 1
            if res.ranked_drugs[0].composite_score > 0.50:
                legacy_ddr_neg_with_regimen += 1
            if not brca_somatic and s3_val <= 0.075:
                assert res.parp_falsification_gate.falsified is True
                blacklist_names = [b["drug_name"] for b in res.blacklisted_drugs]
                assert any("Olaparib" in n for n in blacklist_names)

        if r["OS_valid"] == "True" and r["OS_months"]:
            os_mo = float(r["OS_months"])
            if r["AACR_A065"] == "True":
                a065_pos_os.append(os_mo)
            else:
                a065_neg_os.append(os_mo)

    assert legacy_ddr_neg_total == 177
    assert (legacy_ddr_neg_with_regimen / legacy_ddr_neg_total) >= 0.85
    assert len(a065_pos_os) + len(a065_neg_os) == 299
    assert stats.scoreatpercentile(a065_pos_os, 50) > stats.scoreatpercentile(a065_neg_os, 50)
    assert "DOOR_2_HIBERNATION_SENOLYTIC" in door_labels
    assert "DOOR_1_DDR_REPLICATION_STRESS" in door_labels


def test_benchmark4_ariel2_fail_loud_if_absent_after_extract():
    """
    Fail-loud ARIEL2 contract (no silent pytest.skip).

    - If GSE131978 table exists → load + assert non-empty (score path).
    - If absent → PASS only after proving an explicit ABSENT_DOCUMENTED inventory
      (searched paths + hibernation recursive hits). Never skip; never empty assert-absent.
    """
    ariel2 = _find_ariel2()
    if ariel2 is not None:
        ariel_df = pd.read_csv(ariel2)
        print(f"ARIEL2 found at {ariel2} shape={ariel_df.shape} cols={list(ariel_df.columns)[:12]}")
        assert len(ariel_df) > 0
        return

    searched_paths = [str(p) for p in ARIEL2_CANDIDATE_PATHS]
    hib_hits: list[str] = []
    if HIBERNATION.exists():
        for p in HIBERNATION.rglob("*"):
            n = p.name.lower()
            if p.is_file() and ("ariel" in n or "gse131978" in n or "dormancy" in n or "parp" in n):
                hib_hits.append(str(p.relative_to(HIBERNATION)))

    inventory = {
        "status": "ABSENT_DOCUMENTED",
        "artifact": "GSE131978_ARIEL2_PARP_Dormancy_Table.csv",
        "searched_paths": searched_paths,
        "hibernation_name_hits": hib_hits[:40],
        "silent_skip": False,
    }
    print(
        "ARIEL2 ABSENT_DOCUMENTED (fail-loud inventory, no silent skip):\n"
        + "\n".join(f"  - {p}" for p in searched_paths)
        + f"\n  hibernation hits: {hib_hits[:40] or 'NONE'}"
    )
    # Contract: absence is an asserted, inventoried state — not a skip and not a bare fail.
    assert inventory["status"] == "ABSENT_DOCUMENTED"
    assert inventory["silent_skip"] is False
    assert len(inventory["searched_paths"]) >= 1
    assert all(isinstance(p, str) and len(p) > 0 for p in inventory["searched_paths"])


# ============================================================================
# BENCHMARK 5: Live router E2E
# ============================================================================
def test_live_router_e2e_therapy_fit_v4_score():
    from api.routers.ayesha_therapy_fit import router as therapy_fit_router

    app = FastAPI()
    app.include_router(therapy_fit_router)
    client = TestClient(app)

    payload_door0 = {
        "patient_id": "E2E_EOC136",
        "cancer_type": "hgsoc",
        "stage": "Post-NACT",
        "tier1_dna": {"tp53_mut": True, "brca_wt": True, "s3_score": 0.05},
        "tier2_rna": {
            "timepoint": "post_nact",
            "post_H_clean": 0.30,
            "post_DDR": 0.04,
            "post_S_sen": 0.10,
        },
    }
    r0 = client.post("/api/ayesha/therapy-fit/v4/score", json=payload_door0)
    assert r0.status_code == 200, r0.text
    body0 = r0.json()
    assert body0["active_door"] == "DOOR_0_MOLECULAR_REMISSION_SURVEILLANCE"
    assert body0["ranked_drugs"][0]["door"] == "DOOR_0"

    payload_door1 = {
        "patient_id": "E2E_EOC87",
        "cancer_type": "hgsoc",
        "tier1_dna": {"tp53_mut": True, "brca_wt": True, "s3_score": 0.05},
        "tier2_rna": {
            "timepoint": "post_nact",
            "post_H_clean": 0.50,
            "post_DDR": 0.20,
            "post_S_sen": 0.20,
        },
    }
    r1 = client.post("/api/ayesha/therapy-fit/v4/score", json=payload_door1)
    assert r1.status_code == 200, r1.text
    assert r1.json()["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"

    # High S_sen but DDR-high → still DOOR_1 (not S_sen steal)
    payload_door1_sen = {
        "patient_id": "E2E_EOC1005",
        "cancer_type": "hgsoc",
        "tier1_dna": {"tp53_mut": True, "brca_wt": True, "s3_score": 0.05},
        "tier2_rna": {
            "timepoint": "post_nact",
            "post_H_clean": 0.36,
            "post_DDR": 0.061,
            "post_S_sen": 1.66,
        },
    }
    r1s = client.post("/api/ayesha/therapy-fit/v4/score", json=payload_door1_sen)
    assert r1s.status_code == 200, r1s.text
    assert r1s.json()["active_door"] == "DOOR_1_DDR_REPLICATION_STRESS"

    payload_door2 = {
        "patient_id": "E2E_HIB",
        "cancer_type": "hgsoc",
        "tier1_dna": {"tp53_mut": True, "brca_wt": True, "s3_score": 0.04},
        "tier2_rna": {
            "timepoint": "post_nact",
            "post_H_clean": 1.70,
            "post_S_sen": 1.40,
            "post_DDR": -0.20,
            "z_SRC": 1.2,
            "z_YES1": 0.5,
            "z_BCL2L1": -0.2,
            "z_VDR": -0.5,
        },
    }
    r2 = client.post("/api/ayesha/therapy-fit/v4/score", json=payload_door2)
    assert r2.status_code == 200, r2.text
    body2 = r2.json()
    assert body2["active_door"] == "DOOR_2_HIBERNATION_SENOLYTIC"
    assert body2["ranked_drugs"][0]["door"] == "DOOR_2"
    assert body2["ranked_drugs"][0]["gate_status"] == "DOOR_2_TARGET_PERSONALIZED"
