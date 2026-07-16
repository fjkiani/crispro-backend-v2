#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests


def _pick_col(cols: List[str], want: str) -> Optional[str]:
    want_u = want.upper()
    exact = [c for c in cols if c.upper() == want_u]
    if exact:
        return exact[0]
    contains = [c for c in cols if want_u in c.upper()]
    if contains:
        # Prefer shortest (usually "RNF144A" over "RNF144A (9781)" style)
        return sorted(contains, key=len)[0]
    return None


def _fetch_header_cols(url: str, timeout_s: int = 60) -> List[str]:
    with requests.get(url, stream=True, timeout=timeout_s) as r:
        r.raise_for_status()
        for raw in r.iter_lines(decode_unicode=True):
            if not raw:
                continue
            return next(csv.reader([raw]))
    raise RuntimeError("Failed to read header")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--url",
        type=str,
        default="https://depmap.org/portal/download/all/?file=OmicsExpressionProteinCodingGenesTPMLogp1.csv&release=DepMap+Public+24Q2",
    )
    ap.add_argument(
        "--out",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/data/literature_mbd4/out/axis_c_parpi_preclinical/depmap_expression_axis_genes.csv",
    )
    ap.add_argument("--timeout_s", type=int, default=60)
    args = ap.parse_args()

    url = args.url
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cols = _fetch_header_cols(url, timeout_s=int(args.timeout_s))

    model_col = _pick_col(cols, "ModelID") or _pick_col(cols, "DepMap_ID") or _pick_col(cols, "depmap_id")
    rnf_col = _pick_col(cols, "RNF144A")
    parp_col = _pick_col(cols, "PARP1")

    # Some DepMap matrices use an unnamed first column for ModelID.
    usecols: List[object]
    rename_map: Dict[str, str]
    if model_col and rnf_col and parp_col:
        usecols = [model_col, rnf_col, parp_col]
        rename_map = {model_col: "ModelID", rnf_col: "rnf144a_expr_tpm_log1p", parp_col: "parp1_expr_tpm_log1p"}
    else:
        if cols and cols[0] in {"", "Unnamed: 0"}:
            model_idx = 0
        else:
            model_idx = None
        rnf_idx = cols.index(rnf_col) if rnf_col in cols else None
        parp_idx = cols.index(parp_col) if parp_col in cols else None
        if model_idx is None or rnf_idx is None or parp_idx is None:
            raise RuntimeError(
                json.dumps(
                    {
                        "error": "missing_required_columns",
                        "model_col": model_col,
                        "rnf_col": rnf_col,
                        "parp_col": parp_col,
                        "model_idx": model_idx,
                        "rnf_idx": rnf_idx,
                        "parp_idx": parp_idx,
                        "header_preview": cols[:50],
                    },
                    indent=2,
                )
            )
        usecols = [model_idx, rnf_idx, parp_idx]
        rename_map = {
            cols[model_idx]: "ModelID",
            cols[rnf_idx]: "rnf144a_expr_tpm_log1p",
            cols[parp_idx]: "parp1_expr_tpm_log1p",
        }
    wrote_header = False
    n = 0
    for chunk in pd.read_csv(url, usecols=usecols, chunksize=5000, low_memory=False):
        # Normalize output columns to stable names
        chunk = chunk.rename(columns=rename_map)
        if "ModelID" not in chunk.columns and len(chunk.columns):
            # When the first header cell is blank, pandas may call it "Unnamed: 0"
            chunk = chunk.rename(columns={chunk.columns[0]: "ModelID"})
        chunk["ModelID"] = chunk["ModelID"].astype(str)
        for c in ["rnf144a_expr_tpm_log1p", "parp1_expr_tpm_log1p"]:
            chunk[c] = pd.to_numeric(chunk[c], errors="coerce")

        chunk.to_csv(out_path, index=False, mode="w" if not wrote_header else "a", header=not wrote_header)
        wrote_header = True
        n += len(chunk)

    meta = {
        "source_url": url,
        "resolved_columns": {"model_col": model_col, "rnf_col": rnf_col, "parp_col": parp_col},
        "usecols": usecols,
        "rows_written": n,
        "output_csv": str(out_path),
    }
    meta_path = out_path.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True))

    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

