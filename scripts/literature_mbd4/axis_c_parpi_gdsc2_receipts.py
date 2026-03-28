#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


PARP_DRUGS = {"Olaparib", "Niraparib", "Talazoparib", "Rucaparib", "Veliparib"}
CN_COL_RNF144A = "RNF144A (9781)"
CN_COL_PARP1 = "PARP1 (142)"


def _norm_cosmic(x) -> Optional[str]:
    try:
        if pd.isna(x):
            return None
        return str(int(float(x)))
    except Exception:
        return None


def _is_lof_variant(v: str) -> bool:
    v = (v or "").lower()
    return any(k in v for k in ["frameshift", "stop_gained", "nonsense", "splice", "start_lost", "stop_lost"])


def _bootstrap_delta(a: np.ndarray, b: np.ndarray, iters: int = 2000, seed: int = 42) -> Tuple[float, float]:
    rng = np.random.default_rng(seed)
    if len(a) == 0 or len(b) == 0:
        return (float("nan"), float("nan"))
    deltas = []
    for _ in range(int(iters)):
        aa = rng.choice(a, size=len(a), replace=True)
        bb = rng.choice(b, size=len(b), replace=True)
        deltas.append(float(np.nanmedian(aa) - np.nanmedian(bb)))
    lo, hi = np.nanpercentile(np.array(deltas, dtype=float), [2.5, 97.5]).tolist()
    return float(lo), float(hi)

def _summary_delta(*, a: np.ndarray, b: np.ndarray, iters: int) -> Dict[str, object]:
    if len(a) == 0 or len(b) == 0:
        return {"point_estimate": None, "bootstrap_95ci": [float("nan"), float("nan")]}
    lo_ci, hi_ci = _bootstrap_delta(a=a, b=b, iters=int(iters))
    return {
        "point_estimate": float(np.nanmedian(a) - np.nanmedian(b)),
        "bootstrap_95ci": [float(lo_ci), float(hi_ci)],
    }


def _load_cn_proxy(*, cn_path: Path, model_ids: List[str]) -> pd.DataFrame:
    cn = pd.read_csv(
        cn_path,
        usecols=["ModelID", CN_COL_RNF144A, CN_COL_PARP1],
        low_memory=False,
    )
    cn["ModelID"] = cn["ModelID"].astype(str)
    cn = cn[cn["ModelID"].isin(set(model_ids))].copy()
    cn = cn.rename(columns={CN_COL_RNF144A: "rnf144a_cn", CN_COL_PARP1: "parp1_cn"})
    for c in ["rnf144a_cn", "parp1_cn"]:
        cn[c] = pd.to_numeric(cn[c], errors="coerce")
    return cn


def _load_expr_proxy(*, expr_path: Path, model_ids: List[str]) -> pd.DataFrame:
    expr = pd.read_csv(
        expr_path,
        usecols=["ModelID", "rnf144a_expr_tpm_log1p", "parp1_expr_tpm_log1p"],
        low_memory=False,
    )
    expr["ModelID"] = expr["ModelID"].astype(str)
    expr = expr[expr["ModelID"].isin(set(model_ids))].copy()
    for c in ["rnf144a_expr_tpm_log1p", "parp1_expr_tpm_log1p"]:
        expr[c] = pd.to_numeric(expr[c], errors="coerce")
    return expr

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--gdsc",
        type=str,
        default="publications/synthetic_lethality/data/GDSC2_fitted_dose_response_27Oct23.xlsx",
    )
    ap.add_argument(
        "--omics",
        type=str,
        default="publications/synthetic_lethality/data/OmicsSomaticMutations.csv",
    )
    ap.add_argument(
        "--cn",
        type=str,
        default="publications/synthetic_lethality/data/OmicsCNGeneWGS.csv",
        help="Wide CN matrix; used as RNF144A/PARP1 proxy when available.",
    )
    ap.add_argument(
        "--expr",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/data/literature_mbd4/out/axis_c_parpi_preclinical/depmap_expression_axis_genes.csv",
        help="Extracted DepMap expression for RNF144A/PARP1 (TPM log1p).",
    )
    ap.add_argument("--model", type=str, default="data/depmap/Model.csv")
    ap.add_argument("--out_dir", type=str, default="oncology-coPilot/oncology-backend-minimal/data/literature_mbd4/out/axis_c_parpi_preclinical")
    ap.add_argument("--max_lines", type=int, default=20000, help="Cap ModelIDs analyzed (runtime control).")
    ap.add_argument("--bootstrap_iters", type=int, default=2000)
    args = ap.parse_args()

    gdsc_path = Path(args.gdsc)
    omics_path = Path(args.omics)
    cn_path = Path(args.cn)
    expr_path = Path(args.expr)
    model_path = Path(args.model)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for p in (gdsc_path, omics_path, cn_path, expr_path, model_path):
        if not p.exists():
            raise FileNotFoundError(str(p))

    model_df = pd.read_csv(model_path, usecols=["ModelID", "COSMICID", "OncotreeLineage"], low_memory=False)
    model_df["COSMIC_ID"] = model_df["COSMICID"].apply(_norm_cosmic)
    model_df = model_df.dropna(subset=["COSMIC_ID", "ModelID"]).copy()
    model_df["ModelID"] = model_df["ModelID"].astype(str)
    model_df["OncotreeLineage"] = model_df["OncotreeLineage"].astype(str)
    model_df = model_df[["ModelID", "COSMIC_ID", "OncotreeLineage"]].drop_duplicates()

    gdsc = pd.read_excel(
        gdsc_path,
        engine="openpyxl",
        usecols=["COSMIC_ID", "DRUG_NAME", "AUC", "Z_SCORE"],
    )
    gdsc["COSMIC_ID"] = gdsc["COSMIC_ID"].apply(_norm_cosmic)
    gdsc = gdsc.dropna(subset=["COSMIC_ID", "DRUG_NAME"]).copy()
    gdsc = gdsc[gdsc["DRUG_NAME"].isin(PARP_DRUGS)].copy()
    gdsc = gdsc.merge(model_df, on="COSMIC_ID", how="inner")

    # Cap model ids for practicality
    candidate_ids = (
        gdsc.groupby("ModelID")["DRUG_NAME"].nunique().sort_values(ascending=False).index.astype(str).tolist()
    )
    candidate_ids = candidate_ids[: max(1, int(args.max_lines))]
    gdsc = gdsc[gdsc["ModelID"].astype(str).isin(set(candidate_ids))].copy()

    # Build MBD4 LOF labels from OmicsSomaticMutations
    mbd4_status: Dict[str, str] = {mid: "WT_or_unknown" for mid in candidate_ids}
    mbd4_any_record: Dict[str, bool] = {mid: False for mid in candidate_ids}
    omics_mbd4_rows = []

    # OmicsSomaticMutations.csv is not a MAF; it uses VEP-style fields.
    # We use MolecularConsequence + LikelyLoF/TranscriptLikelyLof when present.
    usecols = ["ModelID", "HugoSymbol", "MolecularConsequence", "LikelyLoF", "TranscriptLikelyLof", "VariantInfo"]
    for chunk in pd.read_csv(omics_path, usecols=usecols, chunksize=400000, low_memory=False):
        chunk["ModelID"] = chunk["ModelID"].astype(str)
        hit = chunk[chunk["ModelID"].isin(set(candidate_ids)) & (chunk["HugoSymbol"].astype(str) == "MBD4")]
        if hit.empty:
            continue
        for mid, g in hit.groupby("ModelID"):
            mbd4_any_record[str(mid)] = True
            mcon = " ".join(g["MolecularConsequence"].astype(str).tolist())
            vinf = " ".join(g.get("VariantInfo", pd.Series([], dtype=str)).astype(str).tolist())
            lof_flags = " ".join(
                [
                    " ".join(g.get("LikelyLoF", pd.Series([], dtype=str)).astype(str).tolist()),
                    " ".join(g.get("TranscriptLikelyLof", pd.Series([], dtype=str)).astype(str).tolist()),
                ]
            )

            combined = " ".join([mcon, vinf, lof_flags])
            lof_by_flag = "true" in (lof_flags or "").lower()

            if lof_by_flag or _is_lof_variant(combined) or "lof" in (combined or "").lower():
                mbd4_status[str(mid)] = "LOF"
            else:
                # Non-LOF mutation observed
                if mbd4_status.get(str(mid)) != "LOF":
                    mbd4_status[str(mid)] = "nonLOF_mut"
        # keep minimal excerpt rows for provenance
        omics_mbd4_rows.append(hit.copy())

    # Upgrade WT tier: distinguish "no MBD4 record observed" vs "unknown/missing"
    for mid in list(mbd4_status.keys()):
        if mbd4_status[mid] == "WT_or_unknown" and mbd4_any_record.get(mid) is False:
            mbd4_status[mid] = "WT_no_MBD4_record"

    gdsc["mbd4_status"] = gdsc["ModelID"].astype(str).map(mbd4_status).fillna("WT_or_unknown")

    # Add CN proxy (RNF144A low + PARP1 high) if available
    cn = _load_cn_proxy(cn_path=cn_path, model_ids=candidate_ids)
    if len(cn):
        rnf_q25 = float(np.nanpercentile(cn["rnf144a_cn"].to_numpy(dtype=float), 25))
        parp_q75 = float(np.nanpercentile(cn["parp1_cn"].to_numpy(dtype=float), 75))
        cn["rnf144a_cn_bin"] = np.where(cn["rnf144a_cn"] <= rnf_q25, "LOW", "NOT_LOW")
        cn["parp1_cn_bin"] = np.where(cn["parp1_cn"] >= parp_q75, "HIGH", "NOT_HIGH")
        cn["rnf_low_parp_high_proxy"] = (cn["rnf144a_cn_bin"] == "LOW") & (cn["parp1_cn_bin"] == "HIGH")
        gdsc = gdsc.merge(cn[["ModelID", "rnf144a_cn", "parp1_cn", "rnf_low_parp_high_proxy"]], on="ModelID", how="left")
    else:
        rnf_q25, parp_q75 = None, None
        gdsc["rnf_low_parp_high_proxy"] = False

    # Add expression proxy (RNF144A low + PARP1 high) if available
    expr = _load_expr_proxy(expr_path=expr_path, model_ids=candidate_ids)
    if len(expr):
        rnf_expr_q25 = float(np.nanpercentile(expr["rnf144a_expr_tpm_log1p"].to_numpy(dtype=float), 25))
        parp_expr_q75 = float(np.nanpercentile(expr["parp1_expr_tpm_log1p"].to_numpy(dtype=float), 75))
        expr["rnf144a_expr_bin"] = np.where(expr["rnf144a_expr_tpm_log1p"] <= rnf_expr_q25, "LOW", "NOT_LOW")
        expr["parp1_expr_bin"] = np.where(expr["parp1_expr_tpm_log1p"] >= parp_expr_q75, "HIGH", "NOT_HIGH")
        expr["rnf_low_parp_high_expr_proxy"] = (expr["rnf144a_expr_bin"] == "LOW") & (expr["parp1_expr_bin"] == "HIGH")
        gdsc = gdsc.merge(
            expr[
                [
                    "ModelID",
                    "rnf144a_expr_tpm_log1p",
                    "parp1_expr_tpm_log1p",
                    "rnf_low_parp_high_expr_proxy",
                ]
            ],
            on="ModelID",
            how="left",
        )
    else:
        rnf_expr_q25, parp_expr_q75 = None, None
        gdsc["rnf_low_parp_high_expr_proxy"] = False

    # Per-line aggregated sensitivity for PARP drugs (lower Z = more sensitive)
    per_line = (
        gdsc.groupby(
            ["ModelID", "OncotreeLineage", "mbd4_status", "rnf_low_parp_high_expr_proxy", "rnf_low_parp_high_proxy"],
            as_index=False,
        )
        .agg(
            parp_mean_z=("Z_SCORE", "mean"),
            parp_median_z=("Z_SCORE", "median"),
            parp_mean_auc=("AUC", "mean"),
            parp_n=("Z_SCORE", "count"),
        )
        .sort_values(["mbd4_status", "parp_mean_z"])
    )

    out_per_line = out_dir / "gdsc2_parpi_per_line_receipts.csv"
    per_line.to_csv(out_per_line, index=False)

    per_drug = (
        gdsc.groupby(
            [
                "ModelID",
                "OncotreeLineage",
                "mbd4_status",
                "DRUG_NAME",
                "rnf_low_parp_high_expr_proxy",
                "rnf_low_parp_high_proxy",
            ],
            as_index=False,
        )
        .agg(z=("Z_SCORE", "mean"), auc=("AUC", "mean"), n=("Z_SCORE", "count"))
        .sort_values(["mbd4_status", "DRUG_NAME", "z"])
    )
    out_per_drug = out_dir / "gdsc2_parpi_per_drug_per_line_receipts.csv"
    per_drug.to_csv(out_per_drug, index=False)

    # Raw excerpt outputs (for provenance)
    lof_ids = per_line[per_line["mbd4_status"] == "LOF"]["ModelID"].astype(str).unique().tolist()
    raw_gdsc = gdsc[gdsc["ModelID"].astype(str).isin(set(lof_ids))][
        [
            "COSMIC_ID",
            "ModelID",
            "OncotreeLineage",
            "DRUG_NAME",
            "AUC",
            "Z_SCORE",
            "rnf_low_parp_high_expr_proxy",
            "rnf_low_parp_high_proxy",
            "rnf144a_expr_tpm_log1p",
            "parp1_expr_tpm_log1p",
        ]
    ].copy()
    out_raw_gdsc = out_dir / "raw_excerpt_gdsc2_parpi_rows_mbd4_lof.csv"
    raw_gdsc.to_csv(out_raw_gdsc, index=False)

    if omics_mbd4_rows:
        raw_omics = pd.concat(omics_mbd4_rows, ignore_index=True)
        raw_omics = raw_omics[raw_omics["ModelID"].astype(str).isin(set(lof_ids))].copy()
        out_raw_omics = out_dir / "raw_excerpt_omics_mbd4_rows_lof.csv"
        raw_omics.to_csv(out_raw_omics, index=False)
    else:
        out_raw_omics = None

    if len(cn):
        out_raw_cn = out_dir / "raw_excerpt_cn_proxy_mbd4_lof.csv"
        cn[cn["ModelID"].astype(str).isin(set(lof_ids))].to_csv(out_raw_cn, index=False)
    else:
        out_raw_cn = None

    if len(expr):
        out_raw_expr = out_dir / "raw_excerpt_expr_proxy_mbd4_lof.csv"
        expr[expr["ModelID"].astype(str).isin(set(lof_ids))].to_csv(out_raw_expr, index=False)
    else:
        out_raw_expr = None

    # Group-level summary
    def _summ(g: pd.DataFrame) -> Dict[str, float]:
        z = g["parp_mean_z"].astype(float).to_numpy()
        auc = g["parp_mean_auc"].astype(float).to_numpy()
        return {
            "n_lines": float(len(g)),
            "median_parp_mean_z": float(np.nanmedian(z)) if len(z) else float("nan"),
            "median_parp_mean_auc": float(np.nanmedian(auc)) if len(auc) else float("nan"),
        }

    g_lof = per_line[per_line["mbd4_status"] == "LOF"].copy()
    g_wt = per_line[per_line["mbd4_status"] == "WT_no_MBD4_record"].copy()
    g_any_nonlof = per_line[per_line["mbd4_status"] == "nonLOF_mut"].copy()

    lo = _summ(g_lof)
    wt = _summ(g_wt)
    nonlof = _summ(g_any_nonlof)

    # Bootstrap CI for delta in medians (LOF - WT); negative delta suggests more sensitivity in LOF.
    a = g_lof["parp_mean_z"].astype(float).to_numpy()
    b = g_wt["parp_mean_z"].astype(float).to_numpy()

    delta_lof_minus_wt = _summary_delta(a=a, b=b, iters=int(args.bootstrap_iters))

    # Lineage-controlled summaries
    lineage_summaries = {}
    for lineage, sub in per_line.groupby("OncotreeLineage"):
        sub_lof = sub[sub["mbd4_status"] == "LOF"]
        sub_wt = sub[sub["mbd4_status"] == "WT_no_MBD4_record"]
        if len(sub_lof) < 3 or len(sub_wt) < 20:
            continue
        lineage_summaries[str(lineage)] = {
            "n_lof": int(len(sub_lof)),
            "n_wt": int(len(sub_wt)),
            "median_lof_parp_mean_z": float(np.nanmedian(sub_lof["parp_mean_z"].astype(float).to_numpy())),
            "median_wt_parp_mean_z": float(np.nanmedian(sub_wt["parp_mean_z"].astype(float).to_numpy())),
            "delta_median_z_lof_minus_wt": _summary_delta(
                a=sub_lof["parp_mean_z"].astype(float).to_numpy(),
                b=sub_wt["parp_mean_z"].astype(float).to_numpy(),
                iters=int(args.bootstrap_iters),
            ),
        }

    # CN-proxy signature within LOF
    cn_proxy_summary = None
    if "rnf_low_parp_high_proxy" in g_lof.columns and g_lof["rnf_low_parp_high_proxy"].notna().any():
        lof_sig = g_lof[g_lof["rnf_low_parp_high_proxy"] == True]
        lof_nosig = g_lof[g_lof["rnf_low_parp_high_proxy"] == False]
        if len(lof_sig) and len(lof_nosig):
            cn_proxy_summary = {
                "thresholds": {"rnf144a_cn_q25": rnf_q25, "parp1_cn_q75": parp_q75},
                "n_lof_sig": int(len(lof_sig)),
                "n_lof_no_sig": int(len(lof_nosig)),
                "median_sig_parp_mean_z": float(np.nanmedian(lof_sig["parp_mean_z"].astype(float).to_numpy())),
                "median_no_sig_parp_mean_z": float(np.nanmedian(lof_nosig["parp_mean_z"].astype(float).to_numpy())),
                "delta_median_z_sig_minus_no_sig": _summary_delta(
                    a=lof_sig["parp_mean_z"].astype(float).to_numpy(),
                    b=lof_nosig["parp_mean_z"].astype(float).to_numpy(),
                    iters=int(args.bootstrap_iters),
                ),
                "interpretation": "Negative suggests greater PARPi sensitivity in the RNF144A-low/PARP1-high CN proxy subset (more negative Z).",
            }

    # Expression-proxy signature within LOF
    expr_proxy_summary = None
    if "rnf_low_parp_high_expr_proxy" in g_lof.columns and g_lof["rnf_low_parp_high_expr_proxy"].notna().any():
        lof_sig = g_lof[g_lof["rnf_low_parp_high_expr_proxy"] == True]
        lof_nosig = g_lof[g_lof["rnf_low_parp_high_expr_proxy"] == False]
        if len(lof_sig) and len(lof_nosig):
            expr_proxy_summary = {
                "thresholds": {"rnf144a_expr_q25": rnf_expr_q25, "parp1_expr_q75": parp_expr_q75},
                "n_lof_sig": int(len(lof_sig)),
                "n_lof_no_sig": int(len(lof_nosig)),
                "median_sig_parp_mean_z": float(np.nanmedian(lof_sig["parp_mean_z"].astype(float).to_numpy())),
                "median_no_sig_parp_mean_z": float(np.nanmedian(lof_nosig["parp_mean_z"].astype(float).to_numpy())),
                "delta_median_z_sig_minus_no_sig": _summary_delta(
                    a=lof_sig["parp_mean_z"].astype(float).to_numpy(),
                    b=lof_nosig["parp_mean_z"].astype(float).to_numpy(),
                    iters=int(args.bootstrap_iters),
                ),
                "interpretation": "Negative suggests greater PARPi sensitivity in the RNF144A-low/PARP1-high expression proxy subset (more negative Z).",
            }

    summary = {
        "inputs": {
            "gdsc": str(gdsc_path),
            "omics": str(omics_path),
            "cn": str(cn_path),
            "expr": str(expr_path),
            "model": str(model_path),
        },
        "outputs": {
            "per_line_receipts_csv": str(out_per_line),
            "per_drug_receipts_csv": str(out_per_drug),
            "raw_excerpt_gdsc2_lof_csv": str(out_raw_gdsc),
            "raw_excerpt_omics_lof_csv": str(out_raw_omics) if out_raw_omics else None,
            "raw_excerpt_cn_proxy_lof_csv": str(out_raw_cn) if out_raw_cn else None,
            "raw_excerpt_expr_proxy_lof_csv": str(out_raw_expr) if out_raw_expr else None,
        },
        "group_summary": {"MBD4_LOF": lo, "WT_no_MBD4_record": wt, "MBD4_nonLOF_mut": nonlof},
        "delta_median_parp_mean_z_LOF_minus_WT_no_MBD4_record": {
            **delta_lof_minus_wt,
            "interpretation": "Negative suggests greater PARPi sensitivity in MBD4_LOF (more negative Z).",
        },
        "lineage_controlled_deltas": lineage_summaries,
        "cn_proxy_signature_within_lof": cn_proxy_summary,
        "expr_proxy_signature_within_lof": expr_proxy_summary,
        "notes": [
            "This is preclinical: PARPi sensitivity derived from GDSC2 Z_SCORE/AUC.",
            "MBD4 status derived from OmicsSomaticMutations VEP-style fields + LikelyLoF flags (heuristic).",
            "WT_no_MBD4_record is a stricter comparator than WT_or_unknown: no MBD4 row observed in OmicsSomaticMutations for that line.",
            "RNF144A/PARP1 axis includes an EXPRESSION proxy (DepMap TPM log1p) and a COPY-NUMBER proxy (OmicsCNGeneWGS). Treat both as exploratory.",
        ],
    }

    out_json = out_dir / "gdsc2_parpi_mbd4_summary.json"
    out_json.write_text(json.dumps(summary, indent=2, sort_keys=True))

    print(json.dumps({"per_line": str(out_per_line), "summary": str(out_json)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

