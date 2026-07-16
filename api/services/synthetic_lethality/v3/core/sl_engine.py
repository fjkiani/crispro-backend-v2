"""
Synthetic Lethality computation engine.

Steps performed here:
  1. Pan-essential gene filter   (noisy universally-essential genes removed)
  2. Group stratification        (mutant vs WT cell lines)
  3. Statistical testing         (Wilcoxon rank-sum + optional t-test)
  4. Multiple-testing correction (Benjamini–Hochberg FDR)
  5. Effect size                 (Cohen's d, delta-dependency)
  6. Co-dependency analysis      (Pearson r of dependency profiles)
  7. Ranking & filtering
"""
from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

from .models import (
    AnalysisScope,
    FrameworkSupport,
    InputContext,
    MutationType,
    SLPartner,
    SLQueryInput,
)

logger = logging.getLogger(__name__)


# ── Pan-essential blacklist (common core fitness genes) ───────────────────────
# These genes are essential in nearly ALL cell lines and produce confounding hits.
PAN_ESSENTIAL_GENES = {
    "RPL5", "RPL11", "RPS14", "RPS19",
    "POLR2A", "POLR2B", "CDC42", "RAC1",
    "ACTB", "GAPDH", "PCNA", "MCM2", "MCM7",
    "SF3B1", "SRSF1", "U2AF1",
    "CDK1", "CDK2", "CDK4",
    "KPNB1", "XPO1",
    "VCP", "HSP90AA1",
    "RB1",  # often essential via CDK4/6 confound
}

# Minimum cell lines per group for a valid test
MIN_GROUP_SIZE = 5


# ── Main engine ───────────────────────────────────────────────────────────────

class SLEngine:
    """
    Performs SL inference given pre-loaded DepMap matrices.
    All matrices must be indexed by ACH model IDs on rows.
    Gene effect matrix must have genes as columns.
    """

    def __init__(
        self,
        crispr_df: pd.DataFrame,
        sample_info_df: pd.DataFrame,
        mutation_df: Optional[pd.DataFrame] = None,
        cna_df: Optional[pd.DataFrame] = None,
        expression_df: Optional[pd.DataFrame] = None,
        depmap_release: str = "unknown",
    ):
        self.crispr = crispr_df
        self.sample_info = sample_info_df
        self.mutations = mutation_df
        self.cna = cna_df
        self.expression = expression_df
        self.release = depmap_release

        # Pre-compute pan-essential gene set from data (top 5% most essential)
        self._data_pan_essential: set = self._compute_pan_essential()

    # ── Pre-processing ─────────────────────────────────────────────────────

    def _compute_pan_essential(self, percentile: float = 1.0) -> set:
        """
        Genes where median Chronos score is in the bottom `percentile`
        across all lines → universally essential, exclude from SL.

        Uses mean of per-line medians to resist outlier-group pull.
        A gene qualifies only if its frequency of dependency
        (score < -0.5) exceeds 90% of all lines.
        """
        # Fraction of lines where gene is dependent (Chronos < -0.5)
        dep_freq = (self.crispr < -0.5).mean(axis=0)
        return set(dep_freq.index[dep_freq >= 0.90].tolist())

    def _all_pan_essential(self) -> set:
        return PAN_ESSENTIAL_GENES | self._data_pan_essential

    # ── Stratification ─────────────────────────────────────────────────────

    def _stratify(
        self,
        gene: str,
        mutant_ids: List[str],
        wt_ids: List[str],
        cancer_type: Optional[str],
        scope_override: Optional[AnalysisScope] = None,
    ) -> Tuple[pd.DataFrame, pd.DataFrame, AnalysisScope, str]:
        """
        Align mutant / WT IDs against available CRISPR lines.

        Cohort selection (disease-specific vs pan-cancer) is owned by the
        ORCHESTRATOR, which decides whether to expand to pan-cancer BEFORE
        calling the engine and passes the already-resolved ID lists plus an
        authoritative ``scope_override``. This method therefore only aligns IDs
        to the CRISPR matrix and reports the scope it was told — it never
        silently relabels a cohort as pan-cancer without the cohort actually
        having been broadened (that older behavior was a no-op mislabel bug:
        it re-filtered the same restricted IDs while claiming PAN_CANCER).

        The MIN_GROUP_SIZE hard floor is enforced downstream in
        ``compute_sl_partners`` (honest "insufficient data" -> empty partners).

        Returns: (mut_dep, wt_dep, scope, note)
        """
        available = set(self.crispr.index)
        mut_avail = [m for m in mutant_ids if m in available]
        wt_avail = [w for w in wt_ids if w in available]

        # Trust the orchestrator's resolved scope when provided; otherwise
        # default to cancer-specific iff a cancer_type was requested.
        if scope_override is not None:
            scope = scope_override
        else:
            scope = (
                AnalysisScope.CANCER_SPECIFIC
                if cancer_type
                else AnalysisScope.PAN_CANCER
            )

        note = ""
        return (
            self.crispr.loc[mut_avail],
            self.crispr.loc[wt_avail],
            scope,
            note,
        )

    def _input_context_and_empty_partners(
        self,
        query: SLQueryInput,
        mutant_ids: List[str],
        wt_ids: List[str],
        mut_dep: pd.DataFrame,
        wt_dep: pd.DataFrame,
        scope: AnalysisScope,
        note: str,
        warnings: List[str],
    ) -> Tuple[InputContext, List[SLPartner], str]:
        mut_freq = (
            round(len(mutant_ids) / (len(mutant_ids) + len(wt_ids)), 3)
            if (mutant_ids or wt_ids)
            else None
        )
        prov = getattr(self, "_provenance", {}) or {}
        ctx = InputContext(
            query_gene=query.gene,
            mutation_type=query.mutation_type,
            cancer_type=query.cancer_type,
            scope=scope,
            n_total_lines=len(mut_dep) + len(wt_dep),
            n_mut_lines=len(mut_dep),
            n_wt_lines=len(wt_dep),
            depmap_release=self.release,
            mutation_frequency_depmap=mut_freq,
            notes=note or None,
            fell_back_to_pan_cancer=bool(prov.get("fell_back_to_pan_cancer", False)),
            disease_n_mut_lines=prov.get("disease_n_mut_lines"),
            power_floor=prov.get("power_floor"),
        )
        return ctx, [], "\n".join(warnings)

    # ── Statistical tests ──────────────────────────────────────────────────

    @staticmethod
    def _cohend(a: np.ndarray, b: np.ndarray) -> float:
        """Pooled Cohen's d."""
        n1, n2 = len(a), len(b)
        if n1 < 2 or n2 < 2:
            return float("nan")
        pooled_sd = np.sqrt(
            ((n1 - 1) * a.std(ddof=1) ** 2 + (n2 - 1) * b.std(ddof=1) ** 2)
            / (n1 + n2 - 2)
        )
        if pooled_sd == 0:
            return 0.0
        return float((a.mean() - b.mean()) / pooled_sd)

    def _test_gene(
        self, gene: str, mut_dep: pd.Series, wt_dep: pd.Series
    ) -> Dict:
        """
        Run Wilcoxon rank-sum test + compute effect sizes for one partner gene.
        """
        mut_vals = mut_dep.dropna().values
        wt_vals = wt_dep.dropna().values

        if len(mut_vals) < MIN_GROUP_SIZE or len(wt_vals) < MIN_GROUP_SIZE:
            return None

        stat, pval = stats.mannwhitneyu(mut_vals, wt_vals, alternative="less")
        delta = float(mut_vals.mean() - wt_vals.mean())
        d = self._cohend(mut_vals, wt_vals)

        return {
            "gene": gene,
            "delta_dependency": round(delta, 4),
            "p_value": float(pval),
            "n_mut": len(mut_vals),
            "n_wt": len(wt_vals),
            "test_type": "wilcoxon_ranksum_one_sided",
            "effect_size_cohend": round(d, 4) if not np.isnan(d) else None,
        }

    def _compute_codependency(
        self,
        query_gene: str,
        partner_genes: List[str],
        all_lines: List[str],
    ) -> Dict[str, float]:
        """
        Pearson r between the dependency profile of query_gene and each partner
        across all available cell lines.
        """
        if query_gene not in self.crispr.columns:
            return {}
        q_profile = self.crispr.loc[all_lines, query_gene].dropna()
        shared = q_profile.index.tolist()
        codeps: Dict[str, float] = {}
        for pg in partner_genes:
            if pg not in self.crispr.columns:
                continue
            p_profile = self.crispr.loc[shared, pg].dropna()
            common = q_profile.index.intersection(p_profile.index)
            if len(common) < 10:
                continue
            r, _ = stats.pearsonr(q_profile.loc[common], p_profile.loc[common])
            codeps[pg] = round(float(r), 4)
        return codeps

    # ── Main run ───────────────────────────────────────────────────────────

    def compute_sl_partners(
        self,
        query: SLQueryInput,
        mutant_ids: List[str],
        wt_ids: List[str],
        scope_override: Optional[AnalysisScope] = None,
        provenance: Optional[dict] = None,
    ) -> Tuple[InputContext, List[SLPartner], str]:
        """
        Core SL computation. Returns (input_context, ranked_partners, warnings).

        ``scope_override`` / ``provenance`` are supplied by the orchestrator
        when it has already resolved cohort selection (tiered disease->pan-cancer
        fallback). ``provenance`` may carry: fell_back_to_pan_cancer (bool),
        disease_n_mut_lines (int), power_floor (int), and an optional human
        ``note``. They are attached to the returned InputContext so downstream
        consumers (e.g. match_patient) can surface the "honesty moat" label.
        """
        warnings: List[str] = []
        pan_essential = self._all_pan_essential()
        provenance = provenance or {}

        # Stratify (orchestrator owns cohort selection; scope_override is authoritative)
        mut_dep, wt_dep, scope, note = self._stratify(
            query.gene, mutant_ids, wt_ids, query.cancer_type, scope_override=scope_override
        )
        prov_note = provenance.get("note")
        if prov_note:
            note = prov_note
        if note:
            warnings.append(note)
        self._provenance = provenance  # stashed for InputContext builders

        if len(mut_dep) < MIN_GROUP_SIZE:
            warnings.append(
                f"Insufficient mutant DepMap lines ({len(mut_dep)}) for cohort SL statistics "
                f"(minimum {MIN_GROUP_SIZE}). Core SL partners omitted; multimodal evidence "
                "matrix still computed."
            )
            return self._input_context_and_empty_partners(
                query, mutant_ids, wt_ids, mut_dep, wt_dep, scope, note, warnings
            )

        # Candidate genes: columns present in CRISPR, not the query gene itself
        candidates = [
            g for g in self.crispr.columns
            if g != query.gene and g not in pan_essential
        ]

        # Run per-gene tests
        raw_results = []
        for gene in candidates:
            if gene not in mut_dep.columns:
                continue
            res = self._test_gene(gene, mut_dep[gene], wt_dep[gene])
            if res is not None:
                raw_results.append(res)

        if not raw_results:
            warnings.append(
                "No candidate genes passed minimum group-size threshold after statistical tests. "
                "Core SL partners omitted; multimodal evidence matrix still computed."
            )
            return self._input_context_and_empty_partners(
                query, mutant_ids, wt_ids, mut_dep, wt_dep, scope, note, warnings
            )

        # Multiple testing correction (BH)
        p_vals = [r["p_value"] for r in raw_results]
        _, fdr_vals, _, _ = multipletests(p_vals, method="fdr_bh")
        for r, fdr in zip(raw_results, fdr_vals):
            r["fdr"] = round(float(fdr), 6)

        # Apply filters
        filtered = [
            r for r in raw_results
            if r["fdr"] <= query.fdr_cutoff
            and abs(r["delta_dependency"]) >= query.delta_dep_cutoff
            and r["delta_dependency"] < 0   # mutant MORE dependent = SL signal
        ]

        # Sort by FDR, then by delta magnitude
        filtered.sort(key=lambda x: (x["fdr"], x["delta_dependency"]))

        # Limit
        top = filtered[: query.top_n_partners]
        top_genes = [r["gene"] for r in top]

        # Co-dependency (optional)
        codeps: Dict[str, float] = {}
        if query.include_codependency and top_genes:
            all_lines = list(set(mut_dep.index.tolist() + wt_dep.index.tolist()))
            codeps = self._compute_codependency(query.gene, top_genes, all_lines)

        # Build SLPartner objects
        partners: List[SLPartner] = []
        for r in top:
            is_essential = r["gene"] in PAN_ESSENTIAL_GENES
            partners.append(
                SLPartner(
                    gene=r["gene"],
                    delta_dependency=r["delta_dependency"],
                    p_value=r["p_value"],
                    fdr=r["fdr"],
                    n_mut=r["n_mut"],
                    n_wt=r["n_wt"],
                    test_type=r["test_type"],
                    effect_size_cohend=r.get("effect_size_cohend"),
                    codependency_r=codeps.get(r["gene"]),
                    pathway=None,  # enriched downstream
                    supporting_frameworks=FrameworkSupport(),
                    is_essential_in_wt=is_essential,
                )
            )

        # Build InputContext
        mut_freq = (
            round(len(mutant_ids) / (len(mutant_ids) + len(wt_ids)), 3)
            if (mutant_ids or wt_ids)
            else None
        )
        prov = getattr(self, "_provenance", {}) or {}
        ctx = InputContext(
            query_gene=query.gene,
            mutation_type=query.mutation_type,
            cancer_type=query.cancer_type,
            scope=scope,
            n_total_lines=len(mut_dep) + len(wt_dep),
            n_mut_lines=len(mut_dep),
            n_wt_lines=len(wt_dep),
            depmap_release=self.release,
            mutation_frequency_depmap=mut_freq,
            notes=note or None,
            fell_back_to_pan_cancer=bool(prov.get("fell_back_to_pan_cancer", False)),
            disease_n_mut_lines=prov.get("disease_n_mut_lines"),
            power_floor=prov.get("power_floor"),
        )

        return ctx, partners, "\n".join(warnings)
