from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import pandas as pd


def _read_moesm4_sheet(path: Path) -> pd.DataFrame:
    """
    The parsed MOESM4 sheet is a CSV-like file that can have preamble rows.
    We detect the header row by looking for a line starting with 'TYPE,'.
    """
    txt = path.read_text(errors="ignore").splitlines()
    header_idx = None
    for i, line in enumerate(txt[:200]):
        if line.strip().startswith("TYPE,") or line.strip().startswith("TYPE\t"):
            header_idx = i
            break
    if header_idx is None:
        # Fall back: try first line as header.
        header_idx = 0
    df = pd.read_csv(path, skiprows=header_idx, dtype=str, na_filter=False)
    return df


def build_hypermutator_artifacts(*, data_root: Path) -> Dict[str, str]:
    out_dir = data_root / "out" / "hypermutator"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Source: Nat Comms 2018 UM MBD4 hypermutator paper supplement (sheet1_2)
    src = data_root / "parsed" / "nature_communications_2018_um_mbd4_hypermutator" / "41467_2018_4322_MOESM4_ESM__Sheet1_2.csv"
    if not src.exists():
        raise FileNotFoundError(str(src))

    df = _read_moesm4_sheet(src)

    # Minimal clean schema (do not over-interpret: signature support only, not outcomes)
    # Columns in this sheet include "C>T_CpG" and ratio columns with spaces.
    def _pick(*candidates: str) -> str | None:
        existing = {c.strip(): c for c in df.columns}
        for cand in candidates:
            if cand in existing:
                return existing[cand]
        # Fuzzy contains match (case-insensitive)
        low = {c.lower(): c for c in df.columns}
        for cand in candidates:
            for k, v in low.items():
                if cand.lower() in k:
                    return v
        return None

    col_type = _pick("TYPE", "type")
    col_id = _pick("ID", "id")
    col_all = _pick("ALL_mutations", "ALL-mutations", "all_mutations")
    col_ct_cpg = _pick("C>T_CpG", "CpG_TpG", "c>t_cpg")
    col_ct_other = _pick("C>T_OTHER", "c>t_other")
    col_ratio_cpg = _pick("C>T_CpG/  ALL_mutations", "C>T_CpG/ALL_mutations")
    col_ratio_other = _pick("C>T_OTHER/  ALL_mutations", "C>T_OTHER/ALL_mutations")

    if not col_type or not col_id or not col_all:
        raise RuntimeError(f"Unexpected MOESM4 columns: {list(df.columns)[:30]}")

    keep_map = {
        "type": col_type,
        "id": col_id,
        "all_mutations": col_all,
        "c_t_cpg": col_ct_cpg,
        "c_t_other": col_ct_other,
        "c_t_cpg_over_all": col_ratio_cpg,
        "c_t_other_over_all": col_ratio_other,
    }
    keep_cols = [v for v in keep_map.values() if v]
    out = df[keep_cols].copy()
    out = out.rename(columns={v: k for k, v in keep_map.items() if v})

    for num_col in ["all_mutations", "c_t_cpg", "c_t_other", "c_t_cpg_over_all", "c_t_other_over_all"]:
        if num_col in out.columns:
            out[num_col] = pd.to_numeric(out[num_col], errors="coerce")

    # Derived metrics (keep simple)
    if "c_t_cpg_over_all" not in out.columns and "all_mutations" in out.columns and "c_t_cpg" in out.columns:
        out["c_t_cpg_over_all"] = out["c_t_cpg"] / out["all_mutations"]
    if "c_t_other_over_all" not in out.columns and "all_mutations" in out.columns and "c_t_other" in out.columns:
        out["c_t_other_over_all"] = out["c_t_other"] / out["all_mutations"]

    clean_csv = out_dir / "hypermutator_signature_moesm4_clean.csv"
    out.to_csv(clean_csv, index=False)

    # Summary JSON for manuscript "mechanism" section
    summary = {
        "source_key": "nature_communications_2018_um_mbd4_hypermutator",
        "source_path": str(src),
        "n_rows": int(len(out)),
        "n_types": int(out["type"].nunique()) if "type" in out.columns else None,
        "top20_by_c_t_cpg_fraction_of_all": [],
    }

    if "c_t_cpg_over_all" in out.columns:
        top = (
            out.dropna(subset=["c_t_cpg_over_all"])
            .sort_values("c_t_cpg_over_all", ascending=False)
            .head(20)
        )
        summary["top20_by_c_t_cpg_fraction_of_all"] = top[["type", "id", "all_mutations", "c_t_cpg", "c_t_cpg_over_all"]].to_dict(
            orient="records"
        )

    summary_path = out_dir / "hypermutator_signature_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True))

    return {
        "hypermutator_signature_moesm4_clean_csv": str(clean_csv),
        "hypermutator_signature_summary_json": str(summary_path),
    }


if __name__ == "__main__":
    root = Path("data/literature_mbd4")
    out = build_hypermutator_artifacts(data_root=root)
    print(json.dumps(out, indent=2, sort_keys=True))

