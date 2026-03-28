from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd


DRUG_ALIASES = {
    "gemcitabine": ["gemcitabine", "gem", "gemzar"],
    "cytarabine": ["cytarabine", "ara-c", "arac"],
    "pembrolizumab": ["pembrolizumab", "keytruda"],
    "nivolumab": ["nivolumab", "opdivo"],
    "ipilimumab": ["ipilimumab", "yervoy"],
    "atezolizumab": ["atezolizumab", "tecentriq"],
    "durvalumab": ["durvalumab", "imfinzi"],
    "olaparib": ["olaparib", "lynparza"],
    "niraparib": ["niraparib", "zejula"],
    "rucaparib": ["rucaparib", "rubraca"],
}


TUMOR_NORMALIZATION = {
    "um": "uveal_melanoma",
    "uveal melanoma": "uveal_melanoma",
    "uveal": "uveal_melanoma",
    "crc": "colorectal_cancer",
    "colon": "colorectal_cancer",
    "colorectal": "colorectal_cancer",
    "aml": "acute_myeloid_leukemia",
    "acute myeloid leukemia": "acute_myeloid_leukemia",
}


def _norm_str(x: Any) -> str:
    return str(x).strip()


def _norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _contains_any(text: str, needles: Iterable[str]) -> bool:
    t = text.lower()
    return any(n.lower() in t for n in needles)


def _detect_msi(value: str) -> Optional[str]:
    v = value.strip().lower()
    if not v or v in {"na", "n/a", "none", "unknown"}:
        return None
    if "msi-h" in v or "msi high" in v or "msih" in v or "dmmr" in v:
        return "MSI-H"
    if "mss" in v or "ms-stable" in v or "stable" == v:
        return "MSS"
    return None


def _detect_response(value: str) -> Optional[str]:
    v = value.strip().upper()
    for k in ("CR", "PR", "SD", "PD"):
        if v == k:
            return k
    # Sometimes "Complete response", etc.
    if "COMPLETE" in v:
        return "CR"
    if "PARTIAL" in v:
        return "PR"
    if "STABLE" in v:
        return "SD"
    if "PROGRESS" in v:
        return "PD"
    return None


def _detect_mbd4_status(row_text: str) -> Optional[str]:
    t = row_text.lower()
    if "mbd4" not in t:
        return None
    # Heuristics: look for LOF-ish words
    lof_words = ["frameshift", "nonsense", "stop", "splice", "trunc", "delet", "loss-of-function", "lof"]
    if any(w in t for w in lof_words):
        # Germline vs somatic hints
        if "germline" in t or "inherited" in t:
            return "germline_LOF"
        if "biallelic" in t:
            return "somatic_LOF"
        return "LOF"
    if "mutation" in t or "variant" in t or "missense" in t:
        return "missense_other"
    # Some tables list "WT" in same row
    if "wt" in t and "mbd4" in t:
        return "WT"
    return "NA"


def _normalize_tumor(value: str) -> Optional[str]:
    v = value.strip().lower()
    if not v or v in {"na", "n/a", "unknown"}:
        return None
    v = re.sub(r"\s+", " ", v)
    if v in TUMOR_NORMALIZATION:
        return TUMOR_NORMALIZATION[v]
    # try prefix mapping
    for k, normed in TUMOR_NORMALIZATION.items():
        if v == k:
            return normed
    return _norm_key(v)


def _extract_numeric(value: str) -> Optional[float]:
    v = value.strip()
    if not v:
        return None
    m = re.search(r"(-?\d+(?:\.\d+)?)", v)
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def _detect_drug_flags(row_text: str) -> Dict[str, bool]:
    flags: Dict[str, bool] = {}
    for canonical, aliases in DRUG_ALIASES.items():
        flags[canonical] = _contains_any(row_text, aliases)
    return flags


def _pick_id(row: pd.Series, cols: List[str]) -> Optional[str]:
    # prioritize likely id columns
    id_keys = [
        "patient",
        "patient_id",
        "patientid",
        "subject",
        "sample",
        "sample_id",
        "tumor_id",
        "case",
        "id",
    ]
    lowered = {c.lower(): c for c in cols}
    for k in id_keys:
        for c in cols:
            if k == c.lower() or k in c.lower():
                val = _norm_str(row.get(c, "")).strip()
                if val and val.lower() not in {"na", "n/a", "unknown"}:
                    return val
    return None


def _find_col(cols: List[str], patterns: Iterable[str]) -> Optional[str]:
    for c in cols:
        cl = c.lower()
        for p in patterns:
            if p in cl:
                return c
    return None


def normalize_all(
    *,
    data_root: Path,
) -> Dict[str, Any]:
    parsed_root = data_root / "parsed"
    out_root = (data_root / "out")
    out_root.mkdir(parents=True, exist_ok=True)

    mbd4_rows: List[Dict[str, Any]] = []
    rnf_rows: List[Dict[str, Any]] = []
    mbd4_cols = [
        "source_table",
        "row_id",
        "tumor_type",
        "mbd4_status",
        "msi_status",
        "tmb",
        "response_category",
        "therapy_gemcitabine",
        "therapy_cytarabine",
        "therapy_pd1_pdl1",
        "therapy_parpi",
        "parp1_expression",
        "rnf144a_expression",
    ]
    # RNF144A/PARP1 axis schema (frozen, but may have missing IC50 if only fixed-dose assays are available)
    rnf_cols = [
        "source_table",
        "cell_line",
        "rnf144a_status",
        "parp1_level",
        "parpi",
        "parpi_ic50",
        "assay",
        "parpi_concentration_uM",
        "parpi_dose_mg_per_kg",
        "duration",
        "sensitivity_direction",
        "notes",
    ]

    # Determine per-source behavior (some cohorts are "all rows are MBD4" even if the word isn't repeated)
    # Resolve backend root relative to this module, not data_root (which lives under data/).
    backend_root = Path(__file__).resolve().parents[2]
    seed_yaml = backend_root / "scripts" / "literature_mbd4" / "seed_sources.yaml"
    include_all_rows_by_key: Dict[str, bool] = {}
    try:
        # Import lazily to avoid circulars
        from .harvest import load_sources  # type: ignore

        if seed_yaml.exists():
            for s in load_sources(seed_yaml):
                include_all_rows_by_key[s.key] = bool(s.include_all_rows)
    except Exception:
        include_all_rows_by_key = {}

    parsed_files = sorted(parsed_root.glob("**/*.csv"))
    for csv_path in parsed_files:
        # PDF table "guesses" are intentionally noisy; prefer structured XLSX/CSV whenever possible.
        if ".pdf_table_guess" in csv_path.name.lower():
            continue
        try:
            df = pd.read_csv(csv_path, dtype=str, na_filter=False)
        except Exception:
            continue
        cols = list(df.columns)
        if not cols:
            continue
        # Infer source_key from path: parsed/<source_key>/...
        try:
            source_key = csv_path.relative_to(parsed_root).parts[0]
        except Exception:
            source_key = "unknown"
        include_all = bool(include_all_rows_by_key.get(source_key, False))
        # Guard: only treat "include all rows" as safe for clearly patient-level tables.
        # Otherwise we accidentally ingest large technical spreadsheets (coverage tables, etc.).
        if include_all:
            filename_lc = csv_path.name.lower()
            has_variantish_cols = any(
                ("cdna" in c.lower()) or ("amino acid" in c.lower()) or ("genbank" in c.lower())
                for c in cols
            )
            if not (filename_lc.startswith("pmc_table_") or has_variantish_cols):
                include_all = False

        # Precompute likely columns
        tumor_col = _find_col(cols, ["tumor", "diagnosis", "primary site", "cancer", "histology"])
        msi_col = _find_col(cols, ["msi", "mmr", "dmmr"])
        tmb_col = _find_col(cols, ["tmb", "mut/mb", "mutations per mb", "mut_per_mb"])
        response_col = _find_col(cols, ["response", "best response", "recist"])
        gene_col = _find_col(cols, ["gene"])
        variant_col = _find_col(cols, ["variant", "mutation", "hgvs", "c.", "p."])

        for _, row in df.iterrows():
            row_text = " | ".join([_norm_str(row.get(c, "")) for c in cols if _norm_str(row.get(c, ""))])
            if not row_text:
                continue

            has_mbd4 = include_all or ("mbd4" in row_text.lower()) or (gene_col and str(row.get(gene_col, "")).strip().upper() == "MBD4")
            has_rnf = "rnf144a" in row_text.lower() or (gene_col and str(row.get(gene_col, "")).strip().upper() == "RNF144A")
            has_parp1 = "parp1" in row_text.lower() or (gene_col and str(row.get(gene_col, "")).strip().upper() == "PARP1")
            has_olap = "olaparib" in row_text.lower()

            # MBD4 cohort mapping
            if has_mbd4:
                pid = _pick_id(row, cols) or f"{csv_path.name}::row{_}"
                tumor = _normalize_tumor(_norm_str(row.get(tumor_col, ""))) if tumor_col else None
                # Some germline syndrome tables store malignancies as free text under "Malignancies"
                if (not tumor or tumor == "NA") and any("malign" in c.lower() for c in cols):
                    mal_col = _find_col(cols, ["malign"])
                    mal = _norm_str(row.get(mal_col, "")) if mal_col else ""
                    # Take the first token before "(" or ";" as the primary tumor hint.
                    mal0 = re.split(r"[;(]", mal)[0].strip()
                    tumor = _normalize_tumor(mal0) if mal0 else tumor
                msi = _detect_msi(_norm_str(row.get(msi_col, ""))) if msi_col else None
                tmb = _extract_numeric(_norm_str(row.get(tmb_col, ""))) if tmb_col else None
                resp = _detect_response(_norm_str(row.get(response_col, ""))) if response_col else None
                mbd4_status = _detect_mbd4_status(row_text) or "NA"
                # If this is an include_all_rows source and we see clear LOF frameshift/stop patterns, prefer germline_LOF.
                if include_all and mbd4_status in {"NA", "WT"}:
                    if any(k in row_text.lower() for k in ["fs", "frameshift", "splice", "stop", "∗", "*", "del", "dup"]):
                        mbd4_status = "germline_LOF"
                # Avoid polluting with speculative PDF table guesses that have no biology in-row.
                if include_all and mbd4_status == "NA":
                    low_signal = True
                    for hint in ["mbd4", "c.", "p.", "frameshift", "splice", "stop"]:
                        if hint in row_text.lower():
                            low_signal = False
                            break
                    if low_signal:
                        continue

                drug_flags = _detect_drug_flags(row_text)

                mbd4_rows.append(
                    {
                        "source_table": str(csv_path),
                        "row_id": pid,
                        "tumor_type": tumor or "NA",
                        "mbd4_status": mbd4_status,
                        "msi_status": msi or "NA",
                        "tmb": tmb if tmb is not None else "",
                        "response_category": resp or "NA",
                        "therapy_gemcitabine": drug_flags["gemcitabine"],
                        "therapy_cytarabine": drug_flags["cytarabine"],
                        "therapy_pd1_pdl1": any(
                            drug_flags[d] for d in ["pembrolizumab", "nivolumab", "atezolizumab", "durvalumab"]
                        ),
                        "therapy_parpi": any(drug_flags[d] for d in ["olaparib", "niraparib", "rucaparib"]),
                        "parp1_expression": "NA",
                        "rnf144a_expression": "NA",
                    }
                )

            # RNF144A/PARP1 cell line mapping (keep permissive)
            if has_rnf or (has_parp1 and has_olap):
                cell_line_col = _find_col(cols, ["cell", "cell line", "cellline"])
                cell_line = _norm_str(row.get(cell_line_col, "")) if cell_line_col else ""
                if not cell_line:
                    # fallback to id
                    cell_line = _pick_id(row, cols) or f"{csv_path.name}::row{_}"

                ic50_col = _find_col(cols, ["ic50", "ec50"])
                ic50 = _extract_numeric(_norm_str(row.get(ic50_col, ""))) if ic50_col else None

                # very light status heuristics
                status = "NA"
                if "knockdown" in row_text.lower() or "kd" in row_text.lower():
                    status = "knockdown"
                if "overexpression" in row_text.lower() or "oe" in row_text.lower():
                    status = "overexpression"
                if "ko" in row_text.lower() or "knockout" in row_text.lower():
                    status = "knockout"

                rnf_rows.append(
                    {
                        "source_table": str(csv_path),
                        "cell_line": cell_line,
                        "rnf144a_status": status,
                        "parp1_level": "NA",
                        "parpi": "olaparib" if has_olap else "NA",
                        "parpi_ic50": ic50 if ic50 is not None else "",
                        "assay": "NA",
                        "parpi_concentration_uM": "",
                        "parpi_dose_mg_per_kg": "",
                        "duration": "",
                        "sensitivity_direction": "NA",
                        "notes": "",
                    }
                )

    # ---------------------------------------------------------------------
    # Targeted receipt extraction: Oncotarget 2017 RNF144A→PARP1→olaparib
    # This paper's supplement package may not include a clean IC50 table, but it DOES include fixed-dose assays
    # (colony formation at 1 uM / 2.5 uM, and xenograft dosing 50 mg/kg). We capture those receipts explicitly.
    # ---------------------------------------------------------------------
    onco_key = "oncotarget_2017_rnf144a_targets_parp1"
    onco_pdf_txt = parsed_root / onco_key / "oncotarget-08-94505.pdf.txt"
    if onco_pdf_txt.exists():
        try:
            s = onco_pdf_txt.read_text(errors="ignore")
        except Exception:
            s = ""

        # Colony formation fixed-dose receipts (explicit in figure legend text)
        # "shNC and shRNF144A ... treated with DMSO or 1 μM of olaparib for 7 days"
        if re.search(r"shRNF144A[^.]{0,400}?treated with DMSO or\s*1\s*[μu]M\s*of\s*olaparib\s*for\s*7\s*days", s, flags=re.IGNORECASE):
            rnf_rows.append(
                {
                    "source_table": str(onco_pdf_txt),
                    "cell_line": "MDA-MB-231",
                    "rnf144a_status": "knockdown",
                    "parp1_level": "increased",
                    "parpi": "olaparib",
                    "parpi_ic50": "",
                    "assay": "colony_formation",
                    "parpi_concentration_uM": 1.0,
                    "parpi_dose_mg_per_kg": "",
                    "duration": "7d",
                    "sensitivity_direction": "more_sensitive",
                    "notes": "Fixed-dose colony assay (receipt). IC50 not present in extracted supplements.",
                }
            )

        # "pCDH and Flag-RNF144A ... treated with DMSO or 2.5 μM of olaparib for 7 days"
        # (Text extraction can drop punctuation; match the dose phrase first, then assume this block refers to OE arm.)
        if re.search(r"2\.5\s*[μu]M\s*of\s*olaparib\s*for\s*7\s*days", s, flags=re.IGNORECASE):
            rnf_rows.append(
                {
                    "source_table": str(onco_pdf_txt),
                    "cell_line": "MDA-MB-231",
                    "rnf144a_status": "overexpression",
                    "parp1_level": "decreased",
                    "parpi": "olaparib",
                    "parpi_ic50": "",
                    "assay": "colony_formation",
                    "parpi_concentration_uM": 2.5,
                    "parpi_dose_mg_per_kg": "",
                    "duration": "7d",
                    "sensitivity_direction": "more_resistant",
                    "notes": "Fixed-dose colony assay (receipt). IC50 not present in extracted supplements.",
                }
            )

        # Xenograft dosing receipt: "50 mg/kg olaparib"
        m = re.search(r"olaparib\s*\(\s*([0-9.]+)\s*mg/kg\s*\)", s, flags=re.IGNORECASE)
        if m:
            dose = _extract_numeric(m.group(1))
            if dose is not None:
                rnf_rows.append(
                    {
                        "source_table": str(onco_pdf_txt),
                        "cell_line": "MDA-MB-231",
                        "rnf144a_status": "overexpression",
                        "parp1_level": "decreased",
                        "parpi": "olaparib",
                        "parpi_ic50": "",
                        "assay": "xenograft",
                        "parpi_concentration_uM": "",
                        "parpi_dose_mg_per_kg": dose,
                        "duration": "",
                        "sensitivity_direction": "more_resistant",
                        "notes": "Xenograft dosing receipt. Response is qualitative in extracted text; no IC50.",
                    }
                )

    mbd4_raw = pd.DataFrame(mbd4_rows, columns=mbd4_cols)
    rnf_raw = pd.DataFrame(rnf_rows, columns=rnf_cols)

    mbd4_raw_path = out_root / "mbd4_literature_cohort_raw.csv"
    rnf_raw_path = out_root / "rnf144a_parp1_cell_lines_raw.csv"
    mbd4_raw.to_csv(mbd4_raw_path, index=False)
    rnf_raw.to_csv(rnf_raw_path, index=False)

    # ---------------------------------------------------------------------
    # NPJ Precision Oncology 2022 (MBD4 cytidine analog SL) "receipt extraction"
    # We do not rely on PDF table guessing here; the NXML contains the numeric IC50s
    # and the co-clinical (PDX + patient) response quantification.
    # ---------------------------------------------------------------------
    def _xmlish_text(path: Path) -> str:
        try:
            txt = path.read_text(errors="ignore")
        except Exception:
            return ""
        # Normalize common XML entities into parseable plain text
        txt = txt.replace("&#x000b5;", "u")  # µ
        txt = txt.replace("&#x02009;", " ")  # thin space
        txt = re.sub(r"&#x0*0d7;", "x", txt, flags=re.IGNORECASE)  # ×
        txt = re.sub(r"&#x[0-9a-fA-F]+;", " ", txt)  # any remaining hex entities
        txt = re.sub(r"\s+", " ", txt).strip()
        return txt

    def _mk_ic50_row(
        *,
        model_id: str,
        mbd4_status: str,
        drug: str,
        ic50_value: float,
        ic50_unit: str,
        condition: str,
        comparator_model_id: str,
        comparator_mbd4_status: str,
        comparator_ic50_value: float,
        comparator_ic50_unit: str,
        source_table: str,
    ) -> Dict[str, Any]:
        # These "receipt rows" live in the same mbd4 schema so downstream logic can see therapy flags.
        row_text = f"{model_id} {mbd4_status} {drug} IC50 {ic50_value}{ic50_unit} condition={condition} comparator={comparator_model_id} {comparator_mbd4_status} IC50 {comparator_ic50_value}{comparator_ic50_unit}"
        drug_flags = _detect_drug_flags(row_text)
        return {
            "source_table": source_table,
            "row_id": f"receipt::{model_id}::{drug}::{condition}",
            "tumor_type": "NA",
            "mbd4_status": mbd4_status,
            "msi_status": "NA",
            "tmb": "",
            "response_category": "NA",
            "therapy_gemcitabine": bool(drug_flags["gemcitabine"]),
            "therapy_cytarabine": bool(drug_flags["cytarabine"]),
            "therapy_pd1_pdl1": False,
            "therapy_parpi": False,
            "parp1_expression": "NA",
            "rnf144a_expression": "NA",
            # Extra receipt columns (kept as string fields by CSV)
            "receipt_model_id": model_id,
            "receipt_condition": condition,
            "receipt_drug": drug,
            "receipt_ic50_value": ic50_value,
            "receipt_ic50_unit": ic50_unit,
            "receipt_comparator_model_id": comparator_model_id,
            "receipt_comparator_mbd4_status": comparator_mbd4_status,
            "receipt_comparator_ic50_value": comparator_ic50_value,
            "receipt_comparator_ic50_unit": comparator_ic50_unit,
        }

    npj_receipts: List[Dict[str, Any]] = []
    npj_source_key = "npj_precision_oncology_2022_mbd4_cytidine_sl"
    npj_nxml = parsed_root / npj_source_key / "41698_2022_Article_326.nxml.txt"
    if npj_nxml.exists():
        s = _xmlish_text(npj_nxml)

        # Extract IC50 pairs and infer context by nearby text.
        ic50_pat = r"IC<sub>50</sub>:\s*([0-9.]+)\s*(nM|uM)[^;]{0,800}?versus\s*(?:IC<sub>50</sub>:|IC<sub>50:</sub>:)?\s*([0-9.]+)\s*(nM|uM)"
        ic50_pairs = [(m.groups(), m.start()) for m in re.finditer(ic50_pat, s, flags=re.IGNORECASE)]

        def _pair(i: int) -> Optional[Tuple[float, str, float, str]]:
            if i < 0 or i >= len(ic50_pairs):
                return None
            (a_val, a_unit, b_val, b_unit), _pos = ic50_pairs[i]
            try:
                return float(a_val), a_unit, float(b_val), b_unit
            except Exception:
                return None

        # The NXML contains multiple IC50 comparisons (baseline KO vs WT, +/- cytidine, plus MTT assay pairs).
        # We extract only the critical, decision-rule receipts deterministically by position order.
        #
        # Observed order (stable as of PMCID PMC9630501):
        # 0 HAP1 gemcitabine KO vs WT (2.3 vs 20.1 nM)
        # 1 HAP1 cytarabine KO vs WT (0.19 vs 0.76 uM)
        # 3 HAP1 gemcitabine KO without vs with cytidine (2.3 vs 13.5 nM)
        # 4 HAP1 cytarabine KO without vs with cytidine (0.19 vs 0.75 uM)
        # 6 MEL202 gemcitabine KO vs WT (1.4 vs 3.2 nM)
        # 7 MEL202 cytarabine KO vs WT (0.29 vs 0.73 uM)
        # 8 MEL202 gemcitabine KO without vs with cytidine (1.4 vs 4.3 nM)
        # 9 MEL202 cytarabine KO without vs with cytidine (0.29 vs 0.99 uM)
        mapping = [
            (0, "HAP1", "gemcitabine", "baseline_KO_vs_WT"),
            (1, "HAP1", "cytarabine", "baseline_KO_vs_WT"),
            (3, "HAP1", "gemcitabine", "without_vs_with_cytidine"),
            (4, "HAP1", "cytarabine", "without_vs_with_cytidine"),
            (6, "MEL202", "gemcitabine", "baseline_KO_vs_WT"),
            (7, "MEL202", "cytarabine", "baseline_KO_vs_WT"),
            (8, "MEL202", "gemcitabine", "without_vs_with_cytidine"),
            (9, "MEL202", "cytarabine", "without_vs_with_cytidine"),
        ]
        for idx, model, drug, condition in mapping:
            p = _pair(idx)
            if not p:
                continue
            a, a_unit, b, b_unit = p
            npj_receipts.append(
                _mk_ic50_row(
                    model_id=model,
                    mbd4_status="KO",
                    drug=drug,
                    ic50_value=a,
                    ic50_unit=a_unit,
                    condition=condition,
                    comparator_model_id=model,
                    comparator_mbd4_status="WT" if condition == "baseline_KO_vs_WT" else "KO",
                    comparator_ic50_value=b,
                    comparator_ic50_unit=b_unit,
                    source_table=str(npj_nxml),
                )
            )

        # PDX & patient quantified responses (store as lightweight receipt rows in a dedicated CSV)
        # We'll write these to a separate file to avoid breaking the mbd4 cohort schema expectations.
        def _num(pattern: str) -> Optional[float]:
            m = re.search(pattern, s, flags=re.IGNORECASE)
            if not m:
                return None
            try:
                return float(m.group(1))
            except Exception:
                return None

        # PDX: capture both percent inhibitions in order (dacarbazine then gemcitabine).
        pdx_pair = re.search(
            r"Treatment either with dacarbazine or gemcitabine[^)]*\(\s*[-–]?([0-9.]+)\s*%[^)]*?and\s*[-–]?([0-9.]+)\s*%[^)]*respectively\)",
            s,
            flags=re.IGNORECASE,
        )
        pdx_dac = float(pdx_pair.group(1)) if pdx_pair else None
        pdx_gem = float(pdx_pair.group(2)) if pdx_pair else None

        # Patient: sum of diameters change before gemcitabine.
        pat_pair = re.search(
            r"sum of their diameters increasing from\s*([0-9.]+)\s*to\s*([0-9.]+)\s*mm",
            s,
            flags=re.IGNORECASE,
        )
        pat_sum_32 = float(pat_pair.group(1)) if pat_pair else None
        pat_sum_69 = float(pat_pair.group(2)) if pat_pair else None
        pat_stable_lo = _num(r"oscillating between\s*([0-9.]+)\s*and\s*71\s*mm")
        pat_stable_hi = _num(r"oscillating between\s*62\s*and\s*([0-9.]+)\s*mm")
        if any(v is not None for v in [pdx_dac, pdx_gem, pat_sum_32, pat_sum_69, pat_stable_lo, pat_stable_hi]):
            (out_root / "npj_2022_mbd4_cytidine_sl_receipts.json").write_text(
                json.dumps(
                    {
                        "source_key": npj_source_key,
                        "pmid": "36323843",
                        "pmcid": "PMC9630501",
                        "in_vitro_ic50_rows_emitted": int(len(npj_receipts)),
                        "pdx_growth_inhibition_percent": {
                            "dacarbazine": abs(pdx_dac) if pdx_dac is not None else None,
                            "gemcitabine": abs(pdx_gem) if pdx_gem is not None else None,
                        },
                        "patient_response_receipts": {
                            "sum_diameters_mm_pre_gemcitabine": [pat_sum_32, pat_sum_69],
                            "sum_diameters_mm_during_gemcitabine_stable_range": [pat_stable_lo, pat_stable_hi],
                        },
                        "note": "Receipt extraction from NXML. RUO. Best-effort regex; verify against manuscript for exact formatting.",
                        "source_path": str(npj_nxml),
                    },
                    indent=2,
                    sort_keys=True,
                )
            )

    # Append receipt rows into the same mbd4_rows list (keeps a single downstream cohort artifact).
    # Extend columns dynamically without breaking existing readers: extra columns will just be present in CSV.
    if npj_receipts:
        mbd4_rows.extend(npj_receipts)
        # Ensure extra receipt columns appear in output if any receipts exist.
        for extra_col in [
            "receipt_model_id",
            "receipt_condition",
            "receipt_drug",
            "receipt_ic50_value",
            "receipt_ic50_unit",
            "receipt_comparator_model_id",
            "receipt_comparator_mbd4_status",
            "receipt_comparator_ic50_value",
            "receipt_comparator_ic50_unit",
        ]:
            if extra_col not in mbd4_cols:
                mbd4_cols.append(extra_col)

        # Rebuild mbd4_raw to include receipt rows and overwrite the raw CSV.
        mbd4_raw = pd.DataFrame(mbd4_rows, columns=mbd4_cols)
        mbd4_raw.to_csv(mbd4_raw_path, index=False)

    # Minimal cleaning: dedupe and normalize categorical fields
    if len(mbd4_raw):
        mbd4_clean = mbd4_raw.drop_duplicates(subset=["source_table", "row_id"]).copy()
    else:
        mbd4_clean = mbd4_raw.copy()

    mbd4_clean["tumor_type"] = mbd4_clean.get("tumor_type", pd.Series(dtype=str)).fillna("NA").astype(str)
    mbd4_clean["mbd4_status"] = mbd4_clean.get("mbd4_status", pd.Series(dtype=str)).fillna("NA").astype(str)

    if len(rnf_raw):
        # Keep multiple assay receipts per cell line (colony vs xenograft, KD vs OE, etc.).
        rnf_clean = rnf_raw.drop_duplicates(
            subset=[
                "source_table",
                "cell_line",
                "rnf144a_status",
                "assay",
                "parpi",
                "parpi_concentration_uM",
                "parpi_dose_mg_per_kg",
                "duration",
            ]
        ).copy()
    else:
        rnf_clean = rnf_raw.copy()

    mbd4_clean_path = out_root / "mbd4_literature_cohort_clean.csv"
    rnf_clean_path = out_root / "rnf144a_parp1_cell_lines_clean.csv"
    mbd4_clean.to_csv(mbd4_clean_path, index=False)
    rnf_clean.to_csv(rnf_clean_path, index=False)

    # Summaries
    def _count_bool(df: pd.DataFrame, col: str) -> int:
        if col not in df.columns:
            return 0
        return int(df[col].astype(str).str.lower().isin(["true", "1", "yes"]).sum())

    mbd4_summary = {
        "n_rows_raw": int(len(mbd4_raw)),
        "n_rows_clean": int(len(mbd4_clean)),
        "by_tumor_type": mbd4_clean["tumor_type"].value_counts(dropna=False).to_dict() if len(mbd4_clean) else {},
        "by_mbd4_status": mbd4_clean["mbd4_status"].value_counts(dropna=False).to_dict() if len(mbd4_clean) else {},
        "n_with_gemcitabine_flag": _count_bool(mbd4_clean, "therapy_gemcitabine"),
        "n_with_cytarabine_flag": _count_bool(mbd4_clean, "therapy_cytarabine"),
        "n_with_pd1_pdl1_flag": _count_bool(mbd4_clean, "therapy_pd1_pdl1"),
        "n_with_parpi_flag": _count_bool(mbd4_clean, "therapy_parpi"),
        "npj_2022_receipt_rows": int(len(npj_receipts)),
        "response_breakdown": mbd4_clean["response_category"].value_counts(dropna=False).to_dict()
        if "response_category" in mbd4_clean.columns and len(mbd4_clean)
        else {},
        "note": "This is a permissive first-pass mapper. Expect to refine column mapping for specific tables (e.g., IC50 sheets) once downloads land.",
    }

    rnf_summary = {
        "n_rows_raw": int(len(rnf_raw)),
        "n_rows_clean": int(len(rnf_clean)),
        "n_with_ic50": int((rnf_clean.get("parpi_ic50", "") != "").sum()) if len(rnf_clean) else 0,
        "by_rnf144a_status": rnf_clean["rnf144a_status"].value_counts(dropna=False).to_dict() if len(rnf_clean) else {},
        "note": "Cell-line mapping is best-effort until we identify the exact supplement table(s) containing RNF144A/PARP1/IC50 triplets.",
    }

    (out_root / "mbd4_literature_summary.json").write_text(json.dumps(mbd4_summary, indent=2, sort_keys=True))
    (out_root / "rnf144a_parp1_summary.json").write_text(json.dumps(rnf_summary, indent=2, sort_keys=True))

    return {
        "mbd4_raw": str(mbd4_raw_path),
        "mbd4_clean": str(mbd4_clean_path),
        "mbd4_summary": str(out_root / "mbd4_literature_summary.json"),
        "rnf_raw": str(rnf_raw_path),
        "rnf_clean": str(rnf_clean_path),
        "rnf_summary": str(out_root / "rnf144a_parp1_summary.json"),
        "n_parsed_tables_scanned": int(len(parsed_files)),
    }

