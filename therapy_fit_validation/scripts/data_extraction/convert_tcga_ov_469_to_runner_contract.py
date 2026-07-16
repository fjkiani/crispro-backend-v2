#!/usr/bin/env python3
"""
Convert `data/validation/tcga_ov_469_with_hrd.json` into the cohort runner contract
expected by `validate_therapy_fit_tcga_ov_platinum.py`.

Runner contract per patient:
  {
    "patient_id": "...",
    "platinum_response": "sensitive|resistant|refractory|unknown",
    "mutations": [{"gene": "...", "chromosome": "...", "position": ..., "ref_allele": "...", "alt_allele": "...", ...}]
  }

Notes:
- We preserve mutation dicts as-is (they already include gene + GRCh38-ish coords).
- We map outcome fields conservatively:
  - If we find an explicit platinum response label, use it.
  - Else if we find a nested treatment response category, map to sensitive/non-sensitive.
  - Else set "unknown" (and optionally drop unknowns via --drop-unknown).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _norm_label(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    v = str(s).strip().lower()
    if not v:
        return None
    return v


def _map_platinum_response(raw: Dict[str, Any]) -> str:
    """
    Best-effort extraction across known label shapes.
    """
    # Prefer explicit label stored during dataset standardization
    om = raw.get("original_metadata") or {}
    if isinstance(om, dict):
        of = om.get("original_fields") or {}
        if isinstance(of, dict):
            v = _norm_label(of.get("platinum_response"))
            if v:
                return v

    # Common direct keys
    for k in ("platinum_response", "platinum_status", "response_category", "treatment_response"):
        if k in raw:
            val = raw.get(k)
            if isinstance(val, str):
                v = _norm_label(val)
                if v:
                    return v
            if isinstance(val, dict):
                # try nested category
                for kk in ("response_category", "category", "platinum_response", "platinum_status"):
                    vv = _norm_label(val.get(kk))
                    if vv:
                        return vv

    # Some cohorts use `outcome_platinum` or `outcome`
    for k in ("outcome_platinum", "outcome"):
        v = _norm_label(raw.get(k))
        if v:
            return v

    return "unknown"


def _canon_platinum_response(label: str) -> str:
    """
    Normalize to one of: sensitive, resistant, refractory, unknown
    """
    v = _norm_label(label) or "unknown"

    # Explicit
    if v in {"sensitive", "resistant", "refractory", "unknown"}:
        return v

    # Common variants
    if "sens" in v:
        return "sensitive"
    if "refract" in v:
        return "refractory"
    if "resist" in v or "non" in v:
        return "resistant"

    return "unknown"


def convert(
    in_path: Path,
    out_path: Path,
    drop_unknown: bool,
    drop_zero_mutations: bool,
) -> Dict[str, Any]:
    data = json.loads(in_path.read_text())
    if not isinstance(data, list):
        raise ValueError(f"Expected list in {in_path}, got {type(data)}")

    converted: List[Dict[str, Any]] = []
    n_unknown = 0
    n_missing_pid = 0
    n_zero_mut = 0
    n_dropped_zero_mut = 0

    for idx, row in enumerate(data):
        if not isinstance(row, dict):
            continue

        pid = row.get("patient_id") or row.get("case_id") or row.get("submitter_id")
        pid = str(pid).strip() if pid is not None else ""
        if not pid:
            # The standardized 469 file intentionally dropped identifiers.
            # For validation we only need a stable unique ID per row.
            n_missing_pid += 1
            pid = f"TCGAOV_ROW_{idx:04d}"

        label = _canon_platinum_response(_map_platinum_response(row))
        if label == "unknown":
            n_unknown += 1
            if drop_unknown:
                continue

        muts = row.get("mutations") or []
        if not isinstance(muts, list):
            muts = []

        # Normalize mutation dict keys for Evo2 compatibility.
        # Evo2 expects: chrom, pos, ref, alt (+ optional build, consequence).
        # Our TCGA-derived fixtures commonly provide: chromosome, position, ref_allele, alt_allele, variant_classification.
        norm_muts: List[Dict[str, Any]] = []
        for m in muts:
            if not isinstance(m, dict):
                continue
            mm = dict(m)  # shallow copy
            # Normalize chromosome naming for downstream Evo2/Ensembl:
            # - strip "chr" prefix
            # - map 23->X, 24->Y, 25->MT (common numeric encodings)
            def _norm_chrom(v: Any) -> Any:
                try:
                    s = str(v or "").strip()
                except Exception:
                    return v
                if not s:
                    return s
                s2 = s[3:] if s.lower().startswith("chr") else s
                up = s2.upper()
                if up in ("23", "X"):
                    return "X"
                if up in ("24", "Y"):
                    return "Y"
                if up in ("25", "MT", "M", "MITO", "MITOCHONDRIA"):
                    return "MT"
                if up.isdigit():
                    try:
                        return str(int(up))
                    except Exception:
                        return up
                return up
            # Promote allele fields if present
            if "chrom" not in mm and "chromosome" in mm:
                mm["chrom"] = _norm_chrom(mm.get("chromosome"))
            if "pos" not in mm and "position" in mm:
                try:
                    mm["pos"] = int(mm.get("position"))
                except Exception:
                    mm["pos"] = mm.get("position")
            if "ref" not in mm and "ref_allele" in mm:
                mm["ref"] = mm.get("ref_allele")
            if "alt" not in mm and "alt_allele" in mm:
                mm["alt"] = mm.get("alt_allele")
            # Default genome build (fixtures are GRCh38-ish; Evo2 defaults to GRCh38 if omitted)
            if "build" not in mm:
                mm["build"] = "GRCh38"
            # Best-effort consequence mapping for transparency (not required for Evo2 if alleles exist)
            if "consequence" not in mm and "variant_classification" in mm:
                try:
                    vc = str(mm.get("variant_classification") or "").strip().lower()
                except Exception:
                    vc = ""
                mm["consequence"] = vc
            norm_muts.append(mm)

        muts = norm_muts
        if len(muts) == 0:
            n_zero_mut += 1
            # NOTE: downstream WIWFM runs are meaningless without any mutations.
            if drop_zero_mutations:
                n_dropped_zero_mut += 1
                continue

        converted.append(
            {
                "patient_id": pid,
                "platinum_response": label,
                # Preserve biomarker context (used by ovarian/platinum gates)
                # e.g., biomarkers.hrd_score is consumed by ovarian pathway gates when provided.
                "biomarkers": (row.get("biomarkers") or {}),
                "mutations": muts,
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(converted, indent=2))

    return {
        "input": str(in_path),
        "output": str(out_path),
        "n_in": len(data),
        "n_out": len(converted),
        "n_unknown_labels": n_unknown,
        "n_missing_patient_id": n_missing_pid,
        "n_zero_mutations": n_zero_mut,
        "n_dropped_zero_mutations": n_dropped_zero_mut,
        "drop_unknown": drop_unknown,
        "drop_zero_mutations": drop_zero_mutations,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--in",
        dest="in_path",
        required=True,
        help="Path to `tcga_ov_469_with_hrd.json`",
    )
    ap.add_argument(
        "--out",
        dest="out_path",
        required=True,
        help="Output path for cohort runner contract JSON",
    )
    ap.add_argument(
        "--drop-unknown",
        action="store_true",
        help="Drop patients with unknown platinum labels",
    )
    ap.add_argument(
        "--drop-zero-mutations",
        action="store_true",
        help="Drop patients with 0 mutations (recommended for WIWFM cohort runs).",
    )
    args = ap.parse_args()

    meta = convert(
        Path(args.in_path),
        Path(args.out_path),
        drop_unknown=bool(args.drop_unknown),
        drop_zero_mutations=bool(args.drop_zero_mutations),
    )
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()

