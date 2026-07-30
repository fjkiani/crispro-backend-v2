from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List


def _read_text(p: Path) -> str:
    return p.read_text(errors="ignore")


def extract_axis_b_ici_receipts(*, data_root: Path) -> Dict[str, str]:
    """
    Create a minimal, machine-readable patient-level ICI response table from the Nat Comms 2018 UM MBD4 paper.

    IMPORTANT:
    - This is not (yet) a cohort response-rate analysis.
    - It is a receipt-backed case-level extraction (UVM_IC) suitable for mechanistic + limited-outcomes narration.
    """
    out_dir = data_root / "out" / "axis_b_ici"
    out_dir.mkdir(parents=True, exist_ok=True)

    base = data_root / "parsed" / "nature_communications_2018_um_mbd4_hypermutator"
    moesm2 = base / "41467_2018_4322_MOESM2_ESM.pdf.txt"  # reviewer responses include explicit "complete clinical response"
    moesm1 = base / "41467_2018_4322_MOESM1_ESM.pdf.txt"  # supplement figs include "after 10 months of pembrolizumab"

    if not moesm2.exists():
        raise FileNotFoundError(str(moesm2))

    t2 = _read_text(moesm2)
    t1 = _read_text(moesm1) if moesm1.exists() else ""

    rows: List[dict] = []

    # Receipt 1: explicit complete clinical response to pembrolizumab in UVM_IC (from MOESM2 reviewer text)
    if re.search(r"complete\s+clinical\s+response\s+to\s+the\s+PD\s*-?1\s+inhibitor\s+pembrolizumab", t2, flags=re.IGNORECASE):
        rows.append(
            {
                "paper_key": "nature_communications_2018_um_mbd4_hypermutator",
                "patient_id": "UVM_IC",
                "tumor_type": "uveal_melanoma",
                "therapy_class": "ICI",
                "therapy_regimen": "pembrolizumab",
                "response_category": "CR",
                "response_receipt_source": str(moesm2),
                "response_receipt_text": "complete clinical response to the PD-1 inhibitor pembrolizumab",
                "duration_months_on_therapy": "",
                "notes": "Receipt extracted from supplement peer-review response PDF text (MOESM2). RUO; case-level only.",
            }
        )

    # Receipt 2: CT-scan evolution before vs after 10 months of pembrolizumab (duration support; response magnitude not quantified here)
    m = re.search(r"Before\s*initiation\s*of\s*Pembrolizumab\s*After\s*([0-9]+)\s*months?\s*of\s*Pembrolizumab", t1, flags=re.IGNORECASE)
    if m:
        months = m.group(1)
        rows.append(
            {
                "paper_key": "nature_communications_2018_um_mbd4_hypermutator",
                "patient_id": "UVM_IC",
                "tumor_type": "uveal_melanoma",
                "therapy_class": "ICI",
                "therapy_regimen": "pembrolizumab",
                "response_category": "",
                "response_receipt_source": str(moesm1),
                "response_receipt_text": f"CT-scan evolution before initiation vs after {months} months of pembrolizumab infusions",
                "duration_months_on_therapy": months,
                "notes": "Duration receipt extracted from supplementary figures PDF text (MOESM1).",
            }
        )

    out_csv = out_dir / "axis_b_ici_patient_level_receipts.csv"
    if rows:
        import pandas as pd

        pd.DataFrame(rows).to_csv(out_csv, index=False)
    else:
        out_csv.write_text("paper_key,patient_id,tumor_type,therapy_class,therapy_regimen,response_category\n")

    out_json = out_dir / "axis_b_ici_extraction_summary.json"
    out_json.write_text(
        json.dumps(
            {
                "n_rows_emitted": len(rows),
                "paper_key": "nature_communications_2018_um_mbd4_hypermutator",
                "sources": {"moesm2": str(moesm2), "moesm1": str(moesm1)},
                "note": "This is a case-level receipt table; not yet sufficient for response-rate claims across MBD4-mutant vs WT cohorts.",
            },
            indent=2,
            sort_keys=True,
        )
    )

    return {
        "axis_b_ici_patient_level_receipts_csv": str(out_csv),
        "axis_b_ici_extraction_summary_json": str(out_json),
    }


if __name__ == "__main__":
    root = Path("data/literature_mbd4")
    out = extract_axis_b_ici_receipts(data_root=root)
    print(json.dumps(out, indent=2, sort_keys=True))

