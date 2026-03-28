from __future__ import annotations

import csv
import json
import re
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import requests
from bs4 import BeautifulSoup
from PyPDF2 import PdfReader
from lxml import etree

from .harvest import DEFAULT_EXTS, Source, load_sources
from .util import ensure_dir


def _read_text(path: Path, max_bytes: int = 2_000_000) -> str:
    b = path.read_bytes()
    if len(b) > max_bytes:
        b = b[:max_bytes]
    try:
        return b.decode("utf-8", errors="replace")
    except Exception:
        return b.decode(errors="replace")


def _safe_stem(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return s[:180] if len(s) > 180 else s


def _write_df_csv(df: pd.DataFrame, out_csv: Path) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_csv, index=False)


def _read_delimited(path: Path) -> pd.DataFrame:
    # Best-effort: sniff delimiter, fall back to comma/tab.
    text = _read_text(path)
    sample = text[:50_000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=[",", "\t", ";", "|"])
        delim = dialect.delimiter
    except Exception:
        delim = "\t" if path.suffix.lower() in {".tsv"} else ","
    return pd.read_csv(path, sep=delim, dtype=str, na_filter=False, engine="python")


def _extract_pdf_text(pdf_path: Path) -> str:
    reader = PdfReader(str(pdf_path))
    chunks: List[str] = []
    for i, page in enumerate(reader.pages):
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        if t:
            chunks.append(f"\n\n===== PAGE {i + 1} =====\n{t}")
    return "\n".join(chunks)


def _guess_table_like_rows_from_text(text: str) -> List[List[str]]:
    """
    Extremely conservative heuristic: find lines with multiple columns separated by 2+ spaces or tabs.
    This is only to create a *starting point* for manual inspection when PDFs are the only supplement.
    """
    rows: List[List[str]] = []
    for line in text.splitlines():
        if "\t" in line:
            parts = [p.strip() for p in line.split("\t") if p.strip()]
        else:
            if "  " not in line:
                continue
            parts = [p.strip() for p in re.split(r"\s{2,}", line) if p.strip()]
        if len(parts) >= 4 and not line.strip().startswith("http"):
            rows.append(parts)
    return rows[:5000]


def _extract_pmc_tables(pmc_url: str) -> List[pd.DataFrame]:
    r = requests.get(pmc_url, timeout=30, headers={"User-Agent": "crispro-literature-harvester/1.0"})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    dfs: List[pd.DataFrame] = []
    for idx, tbl in enumerate(soup.find_all("table")):
        # Extract header and rows; keep as strings.
        rows = []
        for tr in tbl.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            if cells:
                rows.append(cells)
        if not rows:
            continue
        # Normalize rectangular.
        width = max(len(r) for r in rows)
        rect = [r + [""] * (width - len(r)) for r in rows]
        df = pd.DataFrame(rect, dtype=str)
        # If first row looks like header (has any non-empty), set it.
        header = df.iloc[0].tolist()
        if any(h.strip() for h in header):
            df = df.iloc[1:].copy()
            df.columns = [h.strip() or f"col_{i}" for i, h in enumerate(header)]
        dfs.append(df)
    return dfs


def _extract_tables_from_nxml(nxml_text: str) -> List[pd.DataFrame]:
    """
    Best-effort extraction of NXML <table-wrap>/<table> content into DataFrames.
    This is useful for PMC OA packages where the HTML view is not fetched but NXML is available.
    """
    if not nxml_text.strip():
        return []
    try:
        root = etree.fromstring(nxml_text.encode("utf-8", errors="ignore"))
    except Exception:
        return []

    # NLM/JATS namespace handling: just match by local-name() to be robust.
    tables = root.xpath("//*[local-name()='table-wrap']//*[local-name()='table']")
    dfs: List[pd.DataFrame] = []
    for tbl in tables:
        rows: List[List[str]] = []
        for tr in tbl.xpath(".//*[local-name()='tr']"):
            cells = []
            for cell in tr.xpath("./*[local-name()='th' or local-name()='td']"):
                txt = " ".join(cell.itertext())
                txt = re.sub(r"\s+", " ", txt).strip()
                cells.append(txt)
            if cells:
                rows.append(cells)
        if not rows:
            continue
        width = max(len(r) for r in rows)
        rect = [r + [""] * (width - len(r)) for r in rows]
        df = pd.DataFrame(rect, dtype=str)
        header = df.iloc[0].tolist()
        if any(h.strip() for h in header):
            df = df.iloc[1:].copy()
            df.columns = [h.strip() or f"col_{i}" for i, h in enumerate(header)]
        dfs.append(df)
    return dfs


@dataclass(frozen=True)
class ExtractionIndexItem:
    source_key: str
    kind: str  # file|pmc_table|pdf_text|pdf_table_guess
    input_path: str
    output_path: str


def extract_all(
    *,
    backend_root: Path,
    seed_yaml_path: Path,
    data_root: Path,
) -> Dict[str, Any]:
    raw_root = data_root / "raw"
    parsed_root = ensure_dir(data_root / "parsed")
    out_root = ensure_dir(data_root / "out")

    sources = load_sources(seed_yaml_path)
    index: List[Dict[str, Any]] = []

    for src in sources:
        src_raw_dir = raw_root / src.key
        src_parsed_dir = ensure_dir(parsed_root / src.key)

        # 1) Extract PMC main-text tables (patient/family tables often live here)
        if src.pmc_url:
            try:
                dfs = _extract_pmc_tables(src.pmc_url)
                for i, df in enumerate(dfs):
                    out_csv = src_parsed_dir / f"pmc_table_{i+1}.csv"
                    _write_df_csv(df, out_csv)
                    index.append(
                        {
                            "source_key": src.key,
                            "kind": "pmc_table",
                            "input_path": src.pmc_url,
                            "output_path": str(out_csv),
                        }
                    )
            except Exception as e:
                (src_parsed_dir / "pmc_table_extraction_error.txt").write_text(f"{src.pmc_url}\n{e}\n")

        # 2) Parse downloaded files (supplements)
        if not src_raw_dir.exists():
            continue

        to_process: List[Path] = []
        for p in sorted(src_raw_dir.glob("*")):
            if p.is_dir():
                # Include already-extracted OA members from prior runs.
                if p.name.startswith("_oa_extracted_"):
                    for m in sorted(p.glob("*")):
                        if m.is_file():
                            to_process.append(m)
                continue
            if p.name in {"manifest.json"} or p.name.endswith(".partial"):
                continue
            # Include tarballs by name (oa.fcgi returns .tar.gz).
            ext = p.suffix.lower().lstrip(".")
            if (p.name.lower().endswith(".tar.gz") or p.name.lower().endswith(".tgz")):
                to_process.append(p)
                continue
            if ext not in set(DEFAULT_EXTS):
                continue
            to_process.append(p)

        # Expand OA tarballs into a local folder and parse extracted members.
        expanded_members: List[Path] = []
        for p in list(to_process):
            if not (p.name.lower().endswith(".tar.gz") or p.name.lower().endswith(".tgz")):
                continue
            stem = _safe_stem(p.name.replace(".tar.gz", "").replace(".tgz", ""))
            extract_dir = ensure_dir(src_raw_dir / f"_oa_extracted_{stem}")
            try:
                with tarfile.open(p, mode="r:*") as tf:
                    for m in tf.getmembers():
                        if not m.isfile():
                            continue
                        name_lc = (m.name or "").lower()
                        # Only extract likely-useful assets.
                        if not any(
                            name_lc.endswith(s)
                            for s in (
                                ".xlsx",
                                ".xls",
                                ".csv",
                                ".tsv",
                                ".txt",
                                ".pdf",
                                ".xml",
                                ".nxml",
                            )
                        ):
                            continue
                        # Flatten nested paths safely.
                        out_name = _safe_stem(Path(m.name).name)
                        if not out_name:
                            continue
                        out_path = extract_dir / out_name
                        if not out_path.exists():
                            with tf.extractfile(m) as fh:  # type: ignore[arg-type]
                                if fh is None:
                                    continue
                                out_path.write_bytes(fh.read())
                        # Whether newly extracted or pre-existing from earlier runs, include for parsing.
                        expanded_members.append(out_path)
            except Exception as e:
                (src_parsed_dir / f"{stem}.tar.error.txt").write_text(f"FAILED to extract tarball: {p}\n{e}\n")

        # Add extracted members to the processing list (but don't re-process tarballs as tables).
        for m in expanded_members:
            to_process.append(m)

        for p in sorted(to_process):
            if p.is_dir():
                continue
            # Recompute extension per file (includes OA-extracted members).
            ext = p.suffix.lower().lstrip(".")
            if p.name.lower().endswith(".tar.gz"):
                ext = "tar.gz"
            if p.name.lower().endswith(".tgz"):
                ext = "tgz"

            stem = _safe_stem(p.stem)

            if ext in {"csv", "tsv", "txt"}:
                try:
                    df = _read_delimited(p)
                    out_csv = src_parsed_dir / f"{stem}.csv"
                    _write_df_csv(df, out_csv)
                    index.append(
                        {
                            "source_key": src.key,
                            "kind": "file_table",
                            "input_path": str(p),
                            "output_path": str(out_csv),
                        }
                    )
                except Exception as e:
                    (src_parsed_dir / f"{stem}.error.txt").write_text(f"FAILED to parse delimited: {p}\n{e}\n")

            elif ext in {"xlsx", "xls"}:
                try:
                    xls = pd.ExcelFile(p)
                    for sheet_name in xls.sheet_names:
                        try:
                            df = xls.parse(sheet_name=sheet_name, dtype=str, na_filter=False)
                        except Exception:
                            # some sheets are weird; skip cleanly
                            continue
                        sheet_stem = _safe_stem(f"{stem}__{sheet_name}")
                        out_csv = src_parsed_dir / f"{sheet_stem}.csv"
                        _write_df_csv(df, out_csv)
                        index.append(
                            {
                                "source_key": src.key,
                                "kind": "file_table",
                                "input_path": str(p),
                                "output_path": str(out_csv),
                                "sheet": sheet_name,
                            }
                        )
                except Exception as e:
                    (src_parsed_dir / f"{stem}.error.txt").write_text(f"FAILED to parse excel: {p}\n{e}\n")

            elif ext == "pdf":
                # Always dump text; optionally dump guessed rows.
                try:
                    text = _extract_pdf_text(p)
                    out_txt = src_parsed_dir / f"{stem}.pdf.txt"
                    out_txt.write_text(text)
                    index.append(
                        {
                            "source_key": src.key,
                            "kind": "pdf_text",
                            "input_path": str(p),
                            "output_path": str(out_txt),
                        }
                    )

                    guessed = _guess_table_like_rows_from_text(text)
                    if guessed:
                        max_cols = max(len(r) for r in guessed)
                        rect = [r + [""] * (max_cols - len(r)) for r in guessed]
                        df_guess = pd.DataFrame(rect, dtype=str)
                        out_csv = src_parsed_dir / f"{stem}.pdf_table_guess.csv"
                        _write_df_csv(df_guess, out_csv)
                        index.append(
                            {
                                "source_key": src.key,
                                "kind": "pdf_table_guess",
                                "input_path": str(p),
                                "output_path": str(out_csv),
                            }
                        )
                except Exception as e:
                    (src_parsed_dir / f"{stem}.pdf.error.txt").write_text(f"FAILED to extract pdf: {p}\n{e}\n")

            elif ext in {"nxml", "xml"}:
                # Store raw text for downstream manual/targeted parsing, and best-effort extract tables.
                try:
                    txt = _read_text(p)
                    out_txt = src_parsed_dir / f"{stem}.{ext}.txt"
                    out_txt.write_text(txt)
                    index.append(
                        {
                            "source_key": src.key,
                            "kind": "xml_text",
                            "input_path": str(p),
                            "output_path": str(out_txt),
                        }
                    )

                    # Best-effort: pull table data from NXML when present.
                    for i, df in enumerate(_extract_tables_from_nxml(txt)):
                        out_csv = src_parsed_dir / f"{stem}.{ext}.table_{i+1}.csv"
                        _write_df_csv(df, out_csv)
                        index.append(
                            {
                                "source_key": src.key,
                                "kind": "nxml_table",
                                "input_path": str(p),
                                "output_path": str(out_csv),
                            }
                        )
                except Exception as e:
                    (src_parsed_dir / f"{stem}.{ext}.error.txt").write_text(f"FAILED to extract xml text: {p}\n{e}\n")

            elif ext == "zip":
                # Zip extraction is intentionally deferred to keep this deterministic/minimal.
                (src_parsed_dir / f"{stem}.zip.notice.txt").write_text(
                    f"ZIP file downloaded but not unpacked automatically: {p}\n"
                    "Unpack manually if needed; then re-run normalization pointing to unpacked tables.\n"
                )

    payload = {
        "parsed_root": str(parsed_root),
        "table_count": len(index),
        "index": index,
    }
    (out_root / "extraction_index.json").write_text(json.dumps(payload, indent=2, sort_keys=True))
    return payload

