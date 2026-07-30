from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Dict, List

import pandas as pd


def _safe_float(x: object) -> float | None:
    try:
        if x is None:
            return None
        s = str(x).strip()
        if not s:
            return None
        return float(s)
    except Exception:
        return None


def _log2(x: float) -> float:
    return math.log(x, 2)


def build_axis_a_receipts(*, data_root: Path) -> Dict[str, str]:
    out_dir = data_root / "out" / "axis_a"
    out_dir.mkdir(parents=True, exist_ok=True)

    cohort_path = data_root / "out" / "mbd4_literature_cohort_clean.csv"
    if not cohort_path.exists():
        raise FileNotFoundError(str(cohort_path))

    df = pd.read_csv(cohort_path, dtype=str, na_filter=False)
    receipts = df[df["row_id"].astype(str).str.startswith("receipt::")].copy()
    receipts = receipts[receipts.get("receipt_ic50_value", "").astype(str) != ""].copy()

    if receipts.empty:
        raise RuntimeError("No Axis A receipt rows found in mbd4_literature_cohort_clean.csv")

    # Canonical schema for Axis A decision-rule receipts (frozen)
    rows: List[dict] = []
    for _, r in receipts.iterrows():
        drug = str(r.get("receipt_drug", "")).strip().lower()
        model = str(r.get("receipt_model_id", "")).strip()
        condition = str(r.get("receipt_condition", "")).strip()
        ic50_a = _safe_float(r.get("receipt_ic50_value", ""))
        ic50_b = _safe_float(r.get("receipt_comparator_ic50_value", ""))
        unit = str(r.get("receipt_ic50_unit", "")).strip()
        comp_unit = str(r.get("receipt_comparator_ic50_unit", "")).strip()
        a_status = str(r.get("mbd4_status", "")).strip()
        b_status = str(r.get("receipt_comparator_mbd4_status", "")).strip()

        if ic50_a is None or ic50_b is None:
            continue

        # Fold-change definition:
        # - baseline_KO_vs_WT: sensitization FC = WT / KO  (higher => more sensitive when KO)
        # - without_vs_with_cytidine: rescue FC = with_cytidine / without  (higher => stronger rescue)
        fold_change = None
        fold_change_kind = "NA"
        if condition == "baseline_KO_vs_WT":
            fold_change_kind = "sensitization_WT_over_KO"
            fold_change = ic50_b / ic50_a if ic50_a != 0 else None
        elif condition == "without_vs_with_cytidine":
            fold_change_kind = "cytidine_rescue_with_over_without"
            fold_change = ic50_b / ic50_a if ic50_a != 0 else None

        rows.append(
            {
                "source_table": r.get("source_table", ""),
                "paper_key": "npj_precision_oncology_2022_mbd4_cytidine_sl",
                "model_id": model,
                "drug": drug,
                "condition": condition,
                "genotype_a": a_status,
                "genotype_b": b_status,
                "ic50_a": ic50_a,
                "ic50_b": ic50_b,
                "unit_a": unit,
                "unit_b": comp_unit,
                "fold_change_kind": fold_change_kind,
                "fold_change": fold_change if fold_change is not None else "",
                "log2_fold_change": _log2(fold_change) if fold_change and fold_change > 0 else "",
            }
        )

    receipts_df = pd.DataFrame(rows)
    receipts_out = out_dir / "axis_a_ic50_receipts_frozen.csv"
    receipts_df.to_csv(receipts_out, index=False)

    # Summary stats (small-N, so keep it descriptive and transparent)
    summary = (
        receipts_df[receipts_df["fold_change"].astype(str) != ""]
        .groupby(["drug", "condition", "fold_change_kind"], dropna=False)
        .agg(
            n=("fold_change", "count"),
            median_fold_change=("fold_change", lambda s: float(pd.to_numeric(s).median())),
            min_fold_change=("fold_change", lambda s: float(pd.to_numeric(s).min())),
            max_fold_change=("fold_change", lambda s: float(pd.to_numeric(s).max())),
            median_log2_fc=("log2_fold_change", lambda s: float(pd.to_numeric(s).median())),
        )
        .reset_index()
        .sort_values(["drug", "condition"])
    )
    summary_out = out_dir / "axis_a_ic50_fold_change_summary.csv"
    summary.to_csv(summary_out, index=False)

    # Plots (drop-in)
    import matplotlib.pyplot as plt

    plot_df = receipts_df[receipts_df["fold_change"].astype(str) != ""].copy()
    plot_df["fold_change"] = pd.to_numeric(plot_df["fold_change"])
    plot_df["log2_fold_change"] = pd.to_numeric(plot_df["log2_fold_change"])

    # Bar plot: log2 FC by model/drug, split by condition
    fig, ax = plt.subplots(figsize=(10, 4.5), dpi=180)
    plot_df = plot_df.sort_values(["condition", "drug", "model_id"])
    labels = [f"{row.model_id}\n{row.drug}\n{row.condition}" for row in plot_df.itertuples()]
    ax.bar(range(len(plot_df)), plot_df["log2_fold_change"].tolist())
    ax.set_xticks(range(len(plot_df)))
    ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=8)
    ax.set_ylabel("log2(fold-change)")
    ax.set_title("MBD4 KO cytidine-analog synthetic lethality receipts (NPJ 2022)\nlog2(WT/KO) or log2(with/without cytidine)")
    ax.axhline(0.0, color="#444", linewidth=0.8)
    fig.tight_layout()
    plot_path = out_dir / "axis_a_ic50_log2fc.png"
    fig.savefig(plot_path)
    plt.close(fig)

    # PDX + patient receipts plot (very small: render as annotated text panel)
    npj_json = data_root / "out" / "npj_2022_mbd4_cytidine_sl_receipts.json"
    if npj_json.exists():
        j = json.loads(npj_json.read_text())
        fig, ax = plt.subplots(figsize=(8.5, 3.0), dpi=180)
        ax.axis("off")
        lines = [
            "NPJ Precision Oncology 2022 (PMCID: PMC9630501) co-clinical receipts",
            f"PDX tumor growth inhibition (%): dacarbazine={j['pdx_growth_inhibition_percent'].get('dacarbazine')}, gemcitabine={j['pdx_growth_inhibition_percent'].get('gemcitabine')}",
            f"Patient lesion sum diameters (mm): pre-gemcitabine={j['patient_response_receipts']['sum_diameters_mm_pre_gemcitabine']}, during gemcitabine stable range={j['patient_response_receipts']['sum_diameters_mm_during_gemcitabine_stable_range']}",
        ]
        ax.text(0.01, 0.95, "\n".join(lines), va="top", ha="left", fontsize=10)
        fig.tight_layout()
        pdx_plot = out_dir / "axis_a_pdx_patient_receipts.png"
        fig.savefig(pdx_plot)
        plt.close(fig)

    return {
        "axis_a_ic50_receipts_frozen_csv": str(receipts_out),
        "axis_a_ic50_fold_change_summary_csv": str(summary_out),
        "axis_a_ic50_log2fc_png": str(plot_path),
        "axis_a_pdx_patient_receipts_png": str(out_dir / "axis_a_pdx_patient_receipts.png"),
    }


if __name__ == "__main__":
    root = Path("data/literature_mbd4")
    out = build_axis_a_receipts(data_root=root)
    print(json.dumps(out, indent=2, sort_keys=True))

