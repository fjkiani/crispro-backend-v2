from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import pandas as pd


def build_predisposition_table(*, data_root: Path) -> Dict[str, str]:
    out_dir = data_root / "out" / "predisposition"
    out_dir.mkdir(parents=True, exist_ok=True)

    cohort_path = data_root / "out" / "mbd4_literature_cohort_clean.csv"
    if not cohort_path.exists():
        raise FileNotFoundError(str(cohort_path))

    df = pd.read_csv(cohort_path, dtype=str, na_filter=False)
    df["mbd4_status"] = df.get("mbd4_status", "").astype(str)
    df["source_table"] = df.get("source_table", "").astype(str)

    # AJHG 2022 germline MBD4 multi-tumor predisposition (patient-level tables)
    predis = df[
        (df["mbd4_status"].str.lower() == "germline_lof")
        & (df["source_table"].str.contains("ajhg_2022_germline_mbd4_multitumor_predisposition", case=False))
    ].copy()

    if predis.empty:
        # Emit empty but valid artifacts
        out_csv = out_dir / "mbd4_predisposition_patient_level_clean.csv"
        out_csv.write_text("paper_key,patient_id,tumor_type,mbd4_status,msi_status,tmb,source_table\n")
        out_json = out_dir / "mbd4_predisposition_summary.json"
        out_json.write_text(json.dumps({"n_rows": 0, "by_tumor_type": {}}, indent=2, sort_keys=True))
        return {"predisposition_clean_csv": str(out_csv), "predisposition_summary_json": str(out_json)}

    out = pd.DataFrame(
        {
            "paper_key": "ajhg_2022_germline_mbd4_multitumor_predisposition",
            "patient_id": predis["row_id"].astype(str),
            "tumor_type": predis["tumor_type"].astype(str),
            "mbd4_status": predis["mbd4_status"].astype(str),
            "msi_status": predis.get("msi_status", "").astype(str),
            "tmb": predis.get("tmb", "").astype(str),
            "source_table": predis["source_table"].astype(str),
        }
    )

    out_csv = out_dir / "mbd4_predisposition_patient_level_clean.csv"
    out.to_csv(out_csv, index=False)

    summary = {
        "paper_key": "ajhg_2022_germline_mbd4_multitumor_predisposition",
        "n_rows": int(len(out)),
        "by_tumor_type": out["tumor_type"].value_counts(dropna=False).to_dict(),
        "note": "Patient-level predisposition table (tumor types + germline_LOF tagging) extracted from AJHG 2022 tables already normalized into mbd4_literature_cohort_clean.csv. RUO; descriptive only.",
    }
    out_json = out_dir / "mbd4_predisposition_summary.json"
    out_json.write_text(json.dumps(summary, indent=2, sort_keys=True))

    return {"predisposition_clean_csv": str(out_csv), "predisposition_summary_json": str(out_json)}


if __name__ == "__main__":
    root = Path("data/literature_mbd4")
    out = build_predisposition_table(data_root=root)
    print(json.dumps(out, indent=2, sort_keys=True))

