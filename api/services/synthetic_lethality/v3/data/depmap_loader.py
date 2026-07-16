"""
DepMap data loader — downloads and caches all required matrices.

Strategy:
  1. Check disk cache first (parquet); validate file size + dataframe shape.
  2. On corrupt/empty cache: delete and re-download from Figshare / DepMap portal.
  3. Required tables raise DepMapDataUnavailableError instead of returning empty frames.

Cell-line ID convention: DepMap uses "ACH-XXXXXX" model IDs.
"""
from __future__ import annotations

import io
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import pandas as pd

from ..core.config import get_settings

logger = logging.getLogger(__name__)

# Minimum (rows, cols) after full load/transform for each named cache.
_MIN_SHAPES: Dict[str, Tuple[int, int]] = {
    "crispr_gene_effect": (80, 80),
    "mutations": (10_000, 4),
    "sample_info": (400, 2),
    "cna": (40, 40),
    "expression": (40, 40),
    "prism_viability": (5, 3),
    "prism_meta": (3, 2),
}

_MIN_PARQUET_BYTES = 64

# Written by scripts/hydrate_depmap_cache.py after successful full hydration
DEPMAP_HYDRATION_META_FILENAME = ".depmap_hydration.json"

# Strict SL v3 DataStore loads these before optional CNA/PRISM
SL_CORE_PARQUET_NAMES: Tuple[str, ...] = ("crispr_gene_effect", "mutations", "sample_info")


class DepMapDataUnavailableError(RuntimeError):
    """DepMap cache missing, corrupt, or failed validation — SL cannot run."""

    def __init__(self, message: str, *, code: str = "data_not_hydrated"):
        super().__init__(message)
        self.code = code


def clear_depmap_cache_files() -> int:
    """
    Remove all *.parquet under the configured DepMap cache directory.
    Use with SL_DEPMAP_FORCE_REFRESH=1 on deploy or run scripts/hydrate_depmap_cache.py.
    """
    cache_dir = get_settings().depmap_cache_dir
    n = 0
    if not cache_dir.is_dir():
        return 0
    for p in cache_dir.glob("*.parquet"):
        try:
            p.unlink(missing_ok=True)
            n += 1
        except OSError as e:
            logger.warning("Could not remove DepMap cache file %s: %s", p, e)
    return n


def _cache_path(name: str) -> Path:
    return get_settings().depmap_cache_dir / f"{name}.parquet"


def _validate_depmap_table(name: str, df: pd.DataFrame) -> None:
    if df is None:
        raise DepMapDataUnavailableError(f"{name}: dataframe is None")
    if df.empty:
        raise DepMapDataUnavailableError(f"{name}: empty dataframe (no rows)")
    rows, cols = df.shape
    min_r, min_c = _MIN_SHAPES.get(name, (1, 1))
    if rows < min_r or cols < min_c:
        raise DepMapDataUnavailableError(
            f"{name}: shape ({rows},{cols}) below minimum ({min_r},{min_c}); "
            "cache may be corrupt, truncated, or wrong file"
        )


def _validate_mutations_columns(df: pd.DataFrame) -> None:
    gene_col = next(
        (c for c in df.columns if c in ("HugoSymbol", "gene", "Gene_Symbol")),
        None,
    )
    model_col = next(
        (c for c in df.columns if c in ("ModelID", "DepMap_ID", "model_id")),
        None,
    )
    if gene_col is None or model_col is None:
        raise DepMapDataUnavailableError(
            "mutations: missing required columns (need HugoSymbol/gene and ModelID/DepMap_ID)"
        )


def _read_parquet_validated(cache: Path, name: str) -> pd.DataFrame:
    if not cache.exists():
        raise FileNotFoundError(str(cache))
    sz = cache.stat().st_size
    if sz < _MIN_PARQUET_BYTES:
        raise DepMapDataUnavailableError(
            f"{name}: parquet too small ({sz} bytes); likely empty or corrupt"
        )
    try:
        df = pd.read_parquet(cache)
    except Exception as e:
        raise DepMapDataUnavailableError(
            f"{name}: cannot read parquet ({e!s}); delete cache and re-download"
        ) from e
    _validate_depmap_table(name, df)
    return df


def _parquet_file_info(
    path: Path,
) -> Tuple[Optional[int], Optional[int], Optional[List[str]], Optional[str]]:
    """Fast shape + column names via PyArrow (no full table load)."""
    try:
        import pyarrow.parquet as pq

        pf = pq.ParquetFile(path)
        md = pf.metadata
        names = list(pf.schema_arrow.names)
        return md.num_rows, len(names), names, None
    except Exception as e:
        return None, None, None, str(e)


def _mutations_schema_ok(column_names: List[str]) -> Tuple[bool, Optional[str]]:
    gene_ok = any(
        c in ("HugoSymbol", "gene", "Gene_Symbol") for c in column_names
    )
    model_ok = any(c in ("ModelID", "DepMap_ID", "model_id") for c in column_names)
    if not gene_ok or not model_ok:
        return False, "missing HugoSymbol/gene and/or ModelID/DepMap_ID column"
    return True, None


def read_depmap_hydration_meta() -> Optional[Dict[str, Any]]:
    """Last recorded full hydration (see write_depmap_hydration_meta)."""
    meta_path = get_settings().depmap_cache_dir / DEPMAP_HYDRATION_META_FILENAME
    if not meta_path.is_file():
        return None
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_depmap_hydration_meta(
    *,
    trigger: str,
    files_summary: Optional[List[Dict[str, Any]]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Record a hydration run (typically scripts/hydrate_depmap_cache.py).
    Creates depmap_cache_dir if needed.
    """
    cache_dir = get_settings().depmap_cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "trigger": trigger,
        "version": 1,
    }
    if files_summary is not None:
        payload["files"] = files_summary
    if extra:
        payload.update(extra)
    meta_path = cache_dir / DEPMAP_HYDRATION_META_FILENAME
    meta_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    logger.info("Wrote DepMap hydration meta → %s", meta_path)


def collect_depmap_cache_status() -> Dict[str, Any]:
    """
    Inspect on-disk DepMap parquet cache for ops / Render debugging.

    Returns per-file size, row/col counts (from parquet metadata), shape vs minimums,
    overall VALID when SL core trio passes.
    """
    cache_dir = get_settings().depmap_cache_dir
    expected_names = list(_MIN_SHAPES.keys())
    files_out: List[Dict[str, Any]] = []
    latest_mtime: Optional[float] = None

    for name in sorted(expected_names, key=lambda n: (0, n) if n in SL_CORE_PARQUET_NAMES else (1, n)):
        path = _cache_path(name)
        min_r, min_c = _MIN_SHAPES.get(name, (1, 1))
        entry: Dict[str, Any] = {
            "name": name,
            "path": str(path),
            "required_for_sl_core": name in SL_CORE_PARQUET_NAMES,
            "exists": False,
            "size_bytes": None,
            "rows": None,
            "columns": None,
            "min_shape": [min_r, min_c],
            "shape_meets_minimum": False,
            "mutations_columns_ok": None,
            "read_error": None,
        }
        if path.is_file():
            entry["exists"] = True
            st = path.stat()
            entry["size_bytes"] = st.st_size
            mtime = st.st_mtime
            if latest_mtime is None or mtime > latest_mtime:
                latest_mtime = mtime
            if st.st_size < _MIN_PARQUET_BYTES:
                entry["read_error"] = f"file too small ({st.st_size} < {_MIN_PARQUET_BYTES} bytes)"
            else:
                rows, ncols, colnames, err = _parquet_file_info(path)
                entry["rows"] = rows
                entry["columns"] = ncols
                if err:
                    entry["read_error"] = err
                elif rows is not None and ncols is not None:
                    entry["shape_meets_minimum"] = rows >= min_r and ncols >= min_c
                    if name == "mutations" and colnames:
                        ok, why = _mutations_schema_ok(colnames)
                        entry["mutations_columns_ok"] = ok
                        if not ok:
                            entry["read_error"] = (entry.get("read_error") or why)
                if name == "mutations" and entry["mutations_columns_ok"] is None and not err:
                    entry["mutations_columns_ok"] = False
                    entry["read_error"] = entry.get("read_error") or "could not read column names"

        files_out.append(entry)

    extras: List[str] = []
    if cache_dir.is_dir():
        known = {f"{n}.parquet" for n in expected_names}
        for p in cache_dir.glob("*.parquet"):
            if p.name not in known:
                extras.append(p.name)

    core_ok = True
    for e in files_out:
        if not e["required_for_sl_core"]:
            continue
        if not e["exists"] or e.get("read_error"):
            core_ok = False
            break
        if not e.get("shape_meets_minimum"):
            core_ok = False
            break
        if e["name"] == "mutations" and e.get("mutations_columns_ok") is not True:
            core_ok = False
            break

    overall = "VALID" if core_ok else "INVALID"

    return {
        "overall_status": overall,
        "depmap_cache_dir": str(cache_dir),
        "last_hydration": read_depmap_hydration_meta(),
        "latest_parquet_mtime_utc": (
            datetime.fromtimestamp(latest_mtime, tz=timezone.utc).isoformat()
            if latest_mtime is not None
            else None
        ),
        "files": files_out,
        "unknown_parquet_files": sorted(extras),
        "ruo": True,
    }


def _parse_csv_raw(content: bytes, name: str) -> pd.DataFrame:
    bio = io.BytesIO(content)
    try:
        df = pd.read_csv(bio, index_col=0, low_memory=False)
    except Exception:
        bio.seek(0)
        try:
            df = pd.read_csv(bio, low_memory=False)
        except Exception as e:
            raise DepMapDataUnavailableError(
                f"{name}: CSV parse failed ({e!s}); URL may serve HTML/error page"
            ) from e
    if df.empty:
        raise DepMapDataUnavailableError(f"{name}: downloaded CSV is empty")
    return df


def _load_or_download(
    name: str,
    url: str,
    index_col: Optional[str] = None,
    transpose: bool = False,
) -> pd.DataFrame:
    """
    Return a validated DataFrame using disk cache when valid.
    Raises DepMapDataUnavailableError if data cannot be loaded.
    """
    cache = _cache_path(name)

    if cache.exists():
        try:
            df = _read_parquet_validated(cache, name)
            logger.info("Cache hit: %s (%d rows)", name, len(df))
            return df
        except DepMapDataUnavailableError as e:
            logger.warning("DepMap cache invalid for %s: %s — refetching", name, e)
        except FileNotFoundError:
            pass
        except Exception as e:
            logger.warning("DepMap cache read failed for %s: %s — refetching", name, e)
        try:
            cache.unlink(missing_ok=True)
        except OSError:
            pass

    cfg = get_settings()
    logger.info("Downloading %s from %s …", name, url)
    response = httpx.get(url, follow_redirects=True, timeout=300)
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise DepMapDataUnavailableError(f"{name}: HTTP download failed ({e!s})") from e

    df = _parse_csv_raw(response.content, name)

    if transpose:
        df = df.T
    if index_col and index_col in df.columns:
        df = df.set_index(index_col)

    _validate_depmap_table(name, df)

    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(cache, index=True)
        logger.info("Saved %s → %s", name, cache)
    except Exception as e:
        logger.warning("Could not write parquet cache for %s: %s", name, e)

    return df


# ── Public loaders ────────────────────────────────────────────────────────────


def load_crispr_gene_effect() -> pd.DataFrame:
    """
    Returns: DataFrame shape (n_cell_lines, n_genes).
    Rows = ACH model IDs, Columns = gene symbols.
    """
    cfg = get_settings()
    df = _load_or_download("crispr_gene_effect", cfg.depmap_crispr_url)
    df.columns = [c.split(" (")[0] if " (" in str(c) else c for c in df.columns]
    return df


def load_mutations() -> pd.DataFrame:
    """
    Long-format MAF-style DataFrame (ModelID, HugoSymbol, …).
    """
    cfg = get_settings()
    df = _load_or_download("mutations", cfg.depmap_mutation_url)
    _validate_mutations_columns(df)
    return df


def load_cna() -> pd.DataFrame:
    """Copy-number matrix: cell lines × genes."""
    cfg = get_settings()
    df = _load_or_download("cna", cfg.depmap_cna_url)
    df.columns = [c.split(" (")[0] if " (" in str(c) else c for c in df.columns]
    return df


def load_expression() -> pd.DataFrame:
    """Expression matrix: log2(TPM+1)."""
    cfg = get_settings()
    df = _load_or_download("expression", cfg.depmap_expression_url)
    df.columns = [c.split(" (")[0] if " (" in str(c) else c for c in df.columns]
    return df


def load_sample_info() -> pd.DataFrame:
    """Sample metadata; indexed by ModelID."""
    cfg = get_settings()
    df = _load_or_download("sample_info", cfg.depmap_sample_info_url)
    if "ModelID" in df.columns:
        df = df.set_index("ModelID")
    _validate_depmap_table("sample_info", df)
    return df


def load_prism_viability() -> pd.DataFrame:
    """PRISM log2 fold-change viability."""
    cfg = get_settings()
    return _load_or_download("prism_viability", cfg.depmap_prism_url)


def load_prism_meta() -> pd.DataFrame:
    """PRISM compound metadata."""
    cfg = get_settings()
    return _load_or_download("prism_meta", cfg.depmap_prism_meta_url)


# ── Stratification helpers ────────────────────────────────────────────────────


def get_mutant_wt_lines(
    gene: str,
    mutation_df: pd.DataFrame,
    sample_info: pd.DataFrame,
    cancer_type: Optional[str] = None,
    mutation_type: str = "any_mutation",
    cna_df: Optional[pd.DataFrame] = None,
    homdel_threshold: float = 0.30,
    amp_threshold: float = 1.75,
) -> Tuple[list, list]:
    """
    Split cell lines into mutant vs WT groups for a query gene.

    mutation_type options:
        'loss_of_function', 'gain_of_function', 'homozygous_deletion',
        'amplification', 'any_mutation'
    """
    if cancer_type:
        lineage_cols = [
            c
            for c in sample_info.columns
            if c
            in (
                "OncotreeLineage",
                "OncotreePrimaryDisease",
                "OncotreeSubtype",
                "lineage",
                "primary_disease",
                "Subtype",
            )
        ]
        mask = pd.Series(False, index=sample_info.index)
        for col in lineage_cols:
            mask |= sample_info[col].str.contains(cancer_type, case=False, na=False)
        subset_lines = sample_info.index[mask].tolist()
    else:
        subset_lines = sample_info.index.tolist()

    if not subset_lines:
        raise ValueError(f"No cell lines found for cancer_type='{cancer_type}'")

    if mutation_type in ("any_mutation", "loss_of_function", "gain_of_function"):
        gene_col = next(
            (c for c in mutation_df.columns if c in ("HugoSymbol", "gene", "Gene_Symbol")),
            None,
        )
        model_col = next(
            (c for c in mutation_df.columns if c in ("ModelID", "DepMap_ID", "model_id")),
            None,
        )
        if gene_col is None or model_col is None:
            raise ValueError("Mutation table missing expected gene/model columns")

        gene_muts = mutation_df[mutation_df[gene_col] == gene]

        if mutation_type == "loss_of_function":
            # LOF stratification is schema-aware across DepMap releases. Priority:
            #   1. Curated boolean `LikelyLoF` (DepMap's own VEP/LOFTEE-based call) — authoritative.
            #   2. VEP consequence terms in `VariantInfo` (25Q2+ schema).
            #   3. Legacy MAF `VariantClassification` (pre-Q2 / external MAF).
            # If NONE of these columns are present we RAISE rather than silently
            # degrade to "all mutations" (that silent fall-through was a real bug:
            # 25Q2 has no VariantClassification column, so LOF filtering was a no-op).
            n_before = len(gene_muts)
            lof_terms = (
                "frameshift_variant",
                "stop_gained",
                "splice_acceptor_variant",
                "splice_donor_variant",
                "start_lost",
                "stop_lost",
                "transcript_ablation",
                "exon_loss_variant",
            )
            lof_classes = {
                "Nonsense_Mutation",
                "Frame_Shift_Del",
                "Frame_Shift_Ins",
                "Splice_Site",
                "Translation_Start_Site",
                "Nonstop_Mutation",
            }
            likely_col = next(
                (c for c in mutation_df.columns if c in ("LikelyLoF", "likely_lof")), None
            )
            vep_col = next(
                (c for c in mutation_df.columns if c in ("VariantInfo", "variant_info")), None
            )
            vc_col = next(
                (
                    c
                    for c in mutation_df.columns
                    if c
                    in ("VariantClassification", "variant_classification", "Variant_Classification")
                ),
                None,
            )
            if likely_col is not None:
                flag = gene_muts[likely_col]
                # Accept bool True or common truthy string encodings.
                mask = flag.astype(str).str.lower().isin(("true", "1", "yes", "y"))
                if flag.dtype == bool:
                    mask = flag.fillna(False)
                gene_muts = gene_muts[mask]
                logger.info(
                    "LOF stratify %s via LikelyLoF: %d -> %d variant rows",
                    gene, n_before, len(gene_muts),
                )
            elif vep_col is not None:
                v = gene_muts[vep_col].astype(str)
                mask = pd.Series(False, index=gene_muts.index)
                for t in lof_terms:
                    mask |= v.str.contains(t, case=False, na=False, regex=False)
                gene_muts = gene_muts[mask]
                logger.info(
                    "LOF stratify %s via VariantInfo VEP terms: %d -> %d variant rows",
                    gene, n_before, len(gene_muts),
                )
            elif vc_col is not None:
                gene_muts = gene_muts[gene_muts[vc_col].isin(lof_classes)]
                logger.info(
                    "LOF stratify %s via legacy VariantClassification: %d -> %d variant rows",
                    gene, n_before, len(gene_muts),
                )
            else:
                raise ValueError(
                    "loss_of_function requested but mutation table has no LOF-classifying "
                    "column (LikelyLoF / VariantInfo / VariantClassification). "
                    f"Available columns: {list(mutation_df.columns)[:20]}..."
                )
        elif mutation_type == "gain_of_function":
            gene_muts = gene_muts[
                gene_muts.get("VariantAnnotation", pd.Series(dtype=str)).str.contains(
                    "gain.of.function|activating", case=False, na=False
                )
            ]

        mutant_ids = gene_muts[model_col].unique().tolist()

    elif mutation_type == "homozygous_deletion":
        if cna_df is None:
            raise ValueError("CNA matrix required for homozygous_deletion stratification")
        if gene not in cna_df.columns:
            raise ValueError(f"Gene {gene} not found in CNA matrix")
        mutant_ids = cna_df.index[cna_df[gene] < homdel_threshold].tolist()

    elif mutation_type == "amplification":
        if cna_df is None:
            raise ValueError("CNA matrix required for amplification stratification")
        if gene not in cna_df.columns:
            raise ValueError(f"Gene {gene} not found in CNA matrix")
        mutant_ids = cna_df.index[cna_df[gene] > amp_threshold].tolist()

    else:
        raise ValueError(f"Unknown mutation_type: {mutation_type}")

    mutant_ids = [m for m in mutant_ids if m in subset_lines]
    wt_ids = [l for l in subset_lines if l not in mutant_ids]

    return mutant_ids, wt_ids


# ── Stratified Result model ───────────────────────────────────────────────────


class StratifiedResult:
    """Stratified CRISPR dependency result for one checkpoint gene."""

    __slots__ = [
        "checkpoint_gene",
        "context_gene",
        "mean_dep_mutant",
        "mean_dep_wt",
        "delta_dep",
        "p_value",
        "effect_size_cohend",
        "n_mutant",
        "n_wt",
        "is_more_essential_in_mutant",
        "notes",
    ]

    def __init__(
        self,
        checkpoint_gene: str,
        context_gene: str,
        mean_dep_mutant: float,
        mean_dep_wt: float,
        delta_dep: float,
        p_value: float,
        effect_size_cohend: float,
        n_mutant: int,
        n_wt: int,
        is_more_essential_in_mutant: bool,
        notes: str = "",
    ):
        self.checkpoint_gene = checkpoint_gene
        self.context_gene = context_gene
        self.mean_dep_mutant = mean_dep_mutant
        self.mean_dep_wt = mean_dep_wt
        self.delta_dep = delta_dep
        self.p_value = p_value
        self.effect_size_cohend = effect_size_cohend
        self.n_mutant = n_mutant
        self.n_wt = n_wt
        self.is_more_essential_in_mutant = is_more_essential_in_mutant
        self.notes = notes

    def __repr__(self) -> str:
        return (
            f"StratifiedResult({self.checkpoint_gene} in {self.context_gene}-LOF: "
            f"Δdep={self.delta_dep:+.3f}, p={self.p_value:.4f}, "
            f"d={self.effect_size_cohend:.3f}, n_mut={self.n_mutant})"
        )


def get_checkpoint_dependency_in_context(
    context_gene: str,
    checkpoint_genes: List[str],
    mutation_type: str = "loss_of_function",
    cancer_type: Optional[str] = None,
) -> Dict[str, StratifiedResult]:
    """
    Per-checkpoint Chronos dependency stratified by context_gene status.
    On DepMap load failure returns {} (optional helper; main SL API uses strict loader).
    """
    results: Dict[str, StratifiedResult] = {}

    try:
        crispr_df = load_crispr_gene_effect()
        mut_df = load_mutations()
        sample_df = load_sample_info()
    except DepMapDataUnavailableError as e:
        logger.warning("get_checkpoint_dependency_in_context: DepMap unavailable: %s", e)
        return results
    except Exception as e:
        logger.warning("get_checkpoint_dependency_in_context: data load failed: %s", e)
        return results

    try:
        mutant_ids, wt_ids = get_mutant_wt_lines(
            gene=context_gene,
            mutation_df=mut_df,
            sample_info=sample_df,
            cancer_type=cancer_type,
            mutation_type=mutation_type,
        )
    except Exception as e:
        logger.warning("get_checkpoint_dependency_in_context: stratification failed: %s", e)
        return results

    if len(mutant_ids) < 3 or len(wt_ids) < 3:
        logger.warning(
            "get_checkpoint_dependency_in_context: insufficient lines (n_mut=%d, n_wt=%d) for %s",
            len(mutant_ids),
            len(wt_ids),
            context_gene,
        )
        return results

    mut_lines_in_crispr = [m for m in mutant_ids if m in crispr_df.index]
    wt_lines_in_crispr = [w for w in wt_ids if w in crispr_df.index]

    if len(mut_lines_in_crispr) < 3 or len(wt_lines_in_crispr) < 3:
        logger.warning(
            "get_checkpoint_dependency_in_context: insufficient CRISPR-matched lines (n_mut=%d, n_wt=%d)",
            len(mut_lines_in_crispr),
            len(wt_lines_in_crispr),
        )
        return results

    for chk_gene in checkpoint_genes:
        chk_gene_upper = chk_gene.upper()
        if chk_gene_upper not in crispr_df.columns:
            logger.debug("Checkpoint gene %s not in CRISPR matrix", chk_gene_upper)
            continue

        mut_deps = crispr_df.loc[mut_lines_in_crispr, chk_gene_upper].dropna().values
        wt_deps = crispr_df.loc[wt_lines_in_crispr, chk_gene_upper].dropna().values

        if len(mut_deps) < 3 or len(wt_deps) < 3:
            continue

        mean_mut = float(mut_deps.mean())
        mean_wt = float(wt_deps.mean())
        delta = mean_mut - mean_wt

        try:
            import scipy.stats as stats

            _t_stat, p_val = stats.ttest_ind(mut_deps, wt_deps, equal_var=False)
        except ImportError:
            p_val = float("nan")

        pooled_std = float(
            (
                ((len(mut_deps) - 1) * mut_deps.std() ** 2 + (len(wt_deps) - 1) * wt_deps.std() ** 2)
                / (len(mut_deps) + len(wt_deps) - 2)
            )
            ** 0.5
        )
        cohend = (mean_mut - mean_wt) / pooled_std if pooled_std > 0 else 0.0

        results[chk_gene_upper] = StratifiedResult(
            checkpoint_gene=chk_gene_upper,
            context_gene=context_gene.upper(),
            mean_dep_mutant=round(mean_mut, 4),
            mean_dep_wt=round(mean_wt, 4),
            delta_dep=round(delta, 4),
            p_value=round(float(p_val), 6) if not _is_nan(p_val) else float("nan"),
            effect_size_cohend=round(cohend, 3),
            n_mutant=len(mut_deps),
            n_wt=len(wt_deps),
            is_more_essential_in_mutant=delta < -0.15,
            notes=(
                f"Δdep threshold for combinatorial unlock: < -0.15 (current: {delta:+.3f})"
            ),
        )

    return results


def _is_nan(v) -> bool:
    try:
        import math

        return math.isnan(v)
    except (TypeError, ValueError):
        return False
