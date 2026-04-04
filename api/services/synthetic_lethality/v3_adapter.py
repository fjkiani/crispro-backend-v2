"""
v3_adapter.py — Translates v3 sl_agent output → v2 SyntheticLethalityResult contract.

Single-gene v3 run + evidence-matrix gating: recommended_drugs, suggested_therapy,
synthetic_lethality_detected, and explanations must align with matrix tiers.

RESEARCH USE ONLY. Not validated for clinical decision-making.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from .models import (
    SyntheticLethalityRequest,
    SyntheticLethalityResult,
    GeneEssentialityScore,
    PathwayAnalysis,
    DrugRecommendation,
    AIExplanation,
    EssentialityLevel,
    PathwayStatus,
    SLOptions,
)

# ── v3 engine import ──────────
try:
    from .v3.core.orchestrator import run_sl_analysis
    from .v3.core.models import SLQueryInput

    class _V3Orchestrator:
        async def analyze(self, query: SLQueryInput, rs_features: Any = None):
            from concurrent.futures import ThreadPoolExecutor
            import asyncio

            loop = asyncio.get_event_loop()

            def _run_with_matrix():
                from .v3.core.orchestrator import run_sl_analysis, DataStore, get_mutant_wt_lines
                from .v3.multimodal.matrix_builder import run_multimodal_analysis
                from .v3.multimodal.models import MultiModalQueryInput

                result = run_sl_analysis(query)
                sp_list = list(result.sl_partners or [])
                pairs = list(result.gene_drug_pairs or [])
                core_empty = len(sp_list) == 0 and len(pairs) == 0

                mutant_ids, wt_ids = [], []
                try:
                    mutant_ids, wt_ids = get_mutant_wt_lines(
                        gene=query.gene,
                        mutation_df=DataStore.mutations() if DataStore.mutations() is not None else __import__("pandas").DataFrame(),
                        sample_info=DataStore.sample_info(),
                        cancer_type=query.cancer_type,
                        mutation_type="loss_of_function",
                        cna_df=DataStore.cna(),
                    )
                except Exception:
                    pass

                multi_query = MultiModalQueryInput(
                    gene=query.gene,
                    cancer_type=query.cancer_type,
                    rs_features=rs_features,
                )
                mm = run_multimodal_analysis(
                    query=multi_query,
                    sl_partners=sp_list,
                    mutant_ids=mutant_ids,
                    wt_ids=wt_ids,
                    prism_df=DataStore.prism(),
                    prism_meta=DataStore.prism_meta(),
                    gdsc_df=None,
                    sample_info=DataStore.sample_info(),
                )
                matrix = mm.evidence_matrix

                r_dict = result.model_dump() if hasattr(result, "model_dump") else result.dict()
                r_dict["evidence_matrix"] = matrix.model_dump() if hasattr(matrix, "model_dump") else matrix.dict()
                r_dict["core_sl_empty"] = core_empty
                r_dict["multimodal_fallback_reason"] = (
                    "empty_core_no_sl_partners_no_gene_drug_pairs" if core_empty else None
                )
                r_dict["multimodal_entrypoint"] = "run_multimodal_analysis"
                return r_dict

            return await loop.run_in_executor(ThreadPoolExecutor(max_workers=4), _run_with_matrix)

    V3_AVAILABLE = True
except ImportError:
    try:
        from sl_agent.core.orchestrator import run_sl_analysis
        from sl_agent.core.models import SLQueryInput

        class _V3Orchestrator:
            async def analyze(self, query: SLQueryInput, rs_features: Any = None):
                from concurrent.futures import ThreadPoolExecutor
                import asyncio

                loop = asyncio.get_event_loop()

                def _run_with_matrix():
                    from sl_agent.core.orchestrator import run_sl_analysis, DataStore, get_mutant_wt_lines
                    from sl_agent.multimodal.models import MultiModalQueryInput

                    result = run_sl_analysis(query)
                    sp_list = list(result.sl_partners or [])
                    pairs = list(result.gene_drug_pairs or [])
                    core_empty = len(sp_list) == 0 and len(pairs) == 0

                    mutant_ids, wt_ids = [], []
                    try:
                        mutant_ids, wt_ids = get_mutant_wt_lines(
                            gene=query.gene,
                            mutation_df=DataStore.mutations() if DataStore.mutations() is not None else __import__("pandas").DataFrame(),
                            sample_info=DataStore.sample_info(),
                            cancer_type=query.cancer_type,
                            mutation_type="loss_of_function",
                            cna_df=DataStore.cna(),
                        )
                    except Exception:
                        pass

                    multi_query = MultiModalQueryInput(
                        gene=query.gene,
                        cancer_type=query.cancer_type,
                        rs_features=rs_features,
                    )
                    try:
                        from sl_agent.multimodal.matrix_builder import run_multimodal_analysis as _rma

                        mm = _rma(
                            query=multi_query,
                            sl_partners=sp_list,
                            mutant_ids=mutant_ids,
                            wt_ids=wt_ids,
                            prism_df=DataStore.prism(),
                            prism_meta=DataStore.prism_meta(),
                            gdsc_df=None,
                            sample_info=DataStore.sample_info(),
                        )
                        matrix = mm.evidence_matrix
                        entry = "run_multimodal_analysis"
                    except Exception:
                        from sl_agent.multimodal.matrix_builder import build_evidence_matrix

                        matrix = build_evidence_matrix(
                            query=multi_query,
                            sl_partners=sp_list,
                            mutant_ids=mutant_ids,
                            wt_ids=wt_ids,
                            prism_df=DataStore.prism(),
                            prism_meta=DataStore.prism_meta(),
                            sample_info=DataStore.sample_info(),
                        )
                        entry = "build_evidence_matrix"

                    r_dict = result.model_dump() if hasattr(result, "model_dump") else result.dict()
                    r_dict["evidence_matrix"] = matrix.model_dump() if hasattr(matrix, "model_dump") else matrix.dict()
                    r_dict["core_sl_empty"] = core_empty
                    r_dict["multimodal_fallback_reason"] = (
                        "empty_core_no_sl_partners_no_gene_drug_pairs" if core_empty else None
                    )
                    r_dict["multimodal_entrypoint"] = entry
                    return r_dict

                return await loop.run_in_executor(ThreadPoolExecutor(max_workers=4), _run_with_matrix)

        V3_AVAILABLE = True
    except ImportError:
        V3_AVAILABLE = False
        _V3Orchestrator = None
        SLQueryInput = None

logger = logging.getLogger(__name__)

NEGATIVE_TIER = "Not supported / negative"

# Matrix tiers that may surface as gated positive drug hypotheses (authority: modality_fuser).
MATRIX_POSITIVE_TIERS = frozenset(
    {
        "Validated SL therapeutic lever",
        "Strong candidate dependency axis",
        "Mechanistic candidate only",
    }
)

# Fixed translation: multimodal recommendation_tier → (confidence, v2 evidence_tier string).
# Unknown / negative tiers map to (0.0, "") and must not emit DrugRecommendations.
_MULTIMODAL_TIER_TO_V2: Dict[str, Tuple[float, str]] = {
    "Validated SL therapeutic lever": (0.88, "Supported"),
    "Strong candidate dependency axis": (0.74, "Consider"),
    "Mechanistic candidate only": (0.56, "Mechanistic"),
}


def _multimodal_tier_to_v2(tier: Optional[str]) -> Tuple[float, str]:
    if not tier:
        return (0.0, "")
    return _MULTIMODAL_TIER_TO_V2.get(tier, (0.0, ""))


def _parse_rs_features_for_multimodal(raw: Optional[Dict[str, Any]]) -> Any:
    """Build RSFeatureSet for MultiModalQueryInput; warn and return None on failure."""
    if not raw:
        return None
    try:
        from .v3.multimodal.replication_stress import RSFeatureSet

        return RSFeatureSet.model_validate(raw)
    except Exception:
        try:
            from sl_agent.multimodal.replication_stress import RSFeatureSet

            return RSFeatureSet.model_validate(raw)
        except Exception as exc:
            logger.warning("SL v3 rs_features could not be validated; continuing without RS: %s", exc)
            return None

# Prefer DDR / common SL drivers when no explicit primary_sl_gene
_DDR_PRIORITY = (
    "BRCA1", "BRCA2", "PALB2", "RAD51C", "RAD51D", "MBD4", "ATM", "ATR", "CHEK2",
    "ARID1A", "TP53", "PTEN", "BAP1", "BRIP1", "BARD1",
)


def _normalize_cancer_type(disease: str) -> str:
    raw = (disease or "ovary").lower()
    if "ovarian" in raw:
        return "ovary"
    if "breast" in raw:
        return "breast"
    if "lung" in raw:
        return "lung"
    if "colon" in raw or "colorectal" in raw or "bowel" in raw:
        return "bowel"
    if "melanoma" in raw or "skin" in raw:
        return "skin"
    if "prostate" in raw:
        return "prostate"
    return raw.replace("_cancer", "").replace("_tumor", "").strip() or "ovary"


def _disease_from_cancer_type(cancer_type: str, request_disease: str) -> str:
    if (request_disease or "").strip():
        return request_disease.strip()
    ct = (cancer_type or "").lower()
    if ct == "ovary":
        return "ovarian_cancer"
    if ct == "breast":
        return "breast_cancer"
    if ct == "lung":
        return "lung_cancer"
    if ct == "bowel":
        return "colorectal_cancer"
    if ct == "skin":
        return "melanoma"
    if ct == "prostate":
        return "prostate_cancer"
    return ct or "unknown"


def _resolve_primary_gene(request: SyntheticLethalityRequest) -> str:
    genes = [m.gene for m in request.mutations if m.gene]
    if not genes:
        return ""
    opts = request.options or SLOptions()
    if getattr(opts, "primary_sl_gene", None):
        g = opts.primary_sl_gene.strip().upper()
        if g in {x.upper() for x in genes}:
            return next(x for x in genes if x.upper() == g)
    upper_set = {g.upper(): g for g in genes}
    for pref in _DDR_PRIORITY:
        if pref.upper() in upper_set:
            return upper_set[pref.upper()]
    return genes[0]


def _row_axis_key(row: Dict[str, Any]) -> str:
    ax = row.get("axis")
    if isinstance(ax, dict):
        return str(ax.get("value", ax.get("axis", "")))
    return str(ax) if ax is not None else ""


def _matrix_axis_tiers(evidence_matrix: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for row in evidence_matrix.get("rows") or []:
        k = _row_axis_key(row)
        if k:
            out[k] = row.get("recommendation_tier") or "Unknown"
    return out


def _drug_class_string(dc_raw: Any) -> str:
    if hasattr(dc_raw, "value"):
        return str(dc_raw.value)
    return str(dc_raw or "")


def _axis_from_drug_class(dc_raw: Any) -> Optional[str]:
    """Map v3 DrugClass enum / string → matrix CandidateAxis key."""
    dc_l = _drug_class_string(dc_raw).lower()
    if "parp" in dc_l:
        return "parp_inhibitors"
    if "immunotherapy" in dc_l:
        return "immunotherapy"
    if "antimetabolite" in dc_l:
        return "cytidine_analogs"
    if any(x in dc_l for x in ("atr inhibitor", "wee1 inhibitor", "chk1 inhibitor", "atm inhibitor")):
        return "atr_wee1"
    if "kinase inhibitor" in dc_l:
        return None  # disambiguate via targets / name
    return None


def _pair_candidate_axis(pair: Dict[str, Any]) -> str:
    """Map gene–drug pair → evidence-matrix CandidateAxis value (str)."""
    ext = pair.get("external_evidence") or {}
    dc_raw = pair.get("drug_class")
    mapped = _axis_from_drug_class(dc_raw)
    if mapped:
        return mapped

    dc_l = _drug_class_string(dc_raw).lower()
    targets = " ".join(ext.get("primary_targets") or []).lower()
    drug_name = (pair.get("drug_name") or "").lower()
    moa = (ext.get("mechanism_of_action") or "").lower()
    blob = f"{dc_l} {targets} {drug_name} {moa}"

    if "parp" in blob:
        return "parp_inhibitors"
    if "wrn" in blob or "werner" in blob:
        return "wrn"
    if "pkmyt1" in blob:
        return "pkmyt1"
    if any(x in blob for x in ("atr", "wee1", "chk1", "atm")):
        return "atr_wee1"
    if any(x in blob for x in ("immuno", "pd-1", "pd-l1", "ctla", "checkpoint")):
        return "immunotherapy"
    if any(
        x in blob
        for x in (
            "gemcitabine",
            "cytarabine",
            "decitabine",
            "azacitidine",
            "antimetabolite",
            "cytidine",
            "capecitabine",
            "fluorouracil",
            "5-fu",
            "pemetrexed",
        )
    ):
        return "cytidine_analogs"
    return "custom"


def _pair_target_tokens(pair: Dict[str, Any]) -> Set[str]:
    ext = pair.get("external_evidence") or {}
    toks: Set[str] = set()
    for t in ext.get("primary_targets") or []:
        toks.add(str(t).upper())
    moa = (ext.get("mechanism_of_action") or "").upper()
    for w in ("ATR", "WEE1", "CHK1", "PARP", "WRN", "PKMYT1", "PD-1", "PDL1", "PD-L1", "CTLA4"):
        if w.replace("-", "") in moa.replace("-", ""):
            toks.add(w.replace("-", ""))
    dc = str(pair.get("drug_class") or "").upper()
    if "PARP" in dc:
        toks.add("PARP")
    if "ATR" in dc:
        toks.add("ATR")
    if "WEE1" in dc:
        toks.add("WEE1")
    return toks


def _combinatorial_override(
    axis_key: str,
    tier: str,
    combo_vulns: List[Dict[str, Any]],
    pair: Dict[str, Any],
) -> Optional[Tuple[str, str]]:
    """If negative axis tier is overridden by matrix combinatorial vulnerability, return (rationale, combined_tier)."""
    if tier != NEGATIVE_TIER:
        return None
    tokens = _pair_target_tokens(pair)
    for cv in combo_vulns or []:
        ct = cv.get("combined_tier") or ""
        if ct not in MATRIX_POSITIVE_TIERS:
            continue
        b_targets = {str(t).upper() for t in (cv.get("pathway_b_targets") or [])}
        if not b_targets:
            continue
        rationale = cv.get("rationale") or (
            "Combinatorial vulnerability (matrix): auditable override of negative axis tier."
        )
        if tokens & b_targets:
            return (rationale, ct)
        if axis_key == "atr_wee1" and b_targets & {"ATR", "WEE1", "CHK1", "CHK2"}:
            return (rationale, ct)
    return None


def _tier_allows_drug_recommendation(tier: str) -> bool:
    return tier in MATRIX_POSITIVE_TIERS


def _format_matrix_verdict_lines(evidence_matrix: Dict[str, Any]) -> str:
    lines = []
    for row in evidence_matrix.get("rows") or []:
        label = row.get("axis_label") or _row_axis_key(row)
        tier = row.get("recommendation_tier") or "Unknown"
        lines.append(f"- {label}: {tier}")
    return "\n".join(lines) if lines else "(no matrix rows)"


def _translate_to_v2_single(
    r_dict: Dict[str, Any],
    request: SyntheticLethalityRequest,
    primary_gene: str,
    cancer_type: str,
    elapsed_ms: int,
) -> SyntheticLethalityResult:
    opts = request.options or SLOptions()
    core_sl_empty = bool(r_dict.get("core_sl_empty"))
    mm_fallback = r_dict.get("multimodal_fallback_reason")
    mm_entry = r_dict.get("multimodal_entrypoint")

    provenance: Dict[str, Any] = {
        "engine": "sl_agent_v4.3.1_sprint4s",
        "source": "multimodal" if core_sl_empty else "core",
        "ruo": True,
        "disclaimer": "Research use only. Not validated for clinical decision-making.",
        "status": "success",
        "primary_sl_gene": primary_gene,
        "cancer_type": cancer_type,
        "evo2": {
            "evo2_used": False,
            "reason": "v3_synthetic_lethality_engine_does_not_call_Evo2_variant_scoring",
            "v2_style_evo2_receipt": "not_emitted",
            "note": "essentiality_scores_reflect_DepMap_Chronos_and_matrix_gating_not_Evo2_deltas",
        },
    }
    if mm_fallback:
        provenance["fallback_reason"] = mm_fallback
    if mm_entry:
        provenance["multimodal_entrypoint"] = mm_entry

    em = r_dict.get("evidence_matrix") or {}
    if em:
        provenance["evidence_matrix"] = em

    axis_tiers = _matrix_axis_tiers(em)
    combo_vulns = list(em.get("combination_vulnerabilities") or [])

    essentiality_scores: List[GeneEssentialityScore] = []
    essential_pathways_dict: Dict[str, PathwayAnalysis] = {}
    for partner in r_dict.get("sl_partners") or []:
        gene = partner.get("gene", "")
        score = abs(float(partner.get("delta_dependency", 0.0)))
        pathway = " / ".join(partner.get("pathway", [])) if partner.get("pathway") else ""
        if pathway:
            if pathway not in essential_pathways_dict:
                essential_pathways_dict[pathway] = PathwayAnalysis(
                    pathway_name=pathway,
                    pathway_id=pathway.upper().replace(" ", "_"),
                    status=PathwayStatus.FUNCTIONAL,
                    genes_affected=[],
                    disruption_score=0.8,
                    description="Identified as synthetic lethal dependency (v3 partner).",
                )
            if gene and gene not in essential_pathways_dict[pathway].genes_affected:
                essential_pathways_dict[pathway].genes_affected.append(gene)

        essentiality_scores.append(
            GeneEssentialityScore(
                gene=gene,
                essentiality_score=min(1.0, score + 0.35),
                essentiality_level=(
                    EssentialityLevel.HIGH if score > 0.3 else EssentialityLevel.MODERATE
                ),
                sequence_disruption=0.0,
                pathway_impact=pathway,
                functional_consequence=f"Mutation-specific delta dep: {score:.2f}",
                flags={
                    "v3_engine": True,
                    "ruo": True,
                    "evo2_used": False,
                },
            )
        )

    recommended_drugs: List[DrugRecommendation] = []
    axes_from_pairs: Set[str] = set()

    for pair in r_dict.get("gene_drug_pairs") or []:
        axis_key = _pair_candidate_axis(pair)
        tier = axis_tiers.get(axis_key) or axis_tiers.get("custom") or "Unknown"
        override = _combinatorial_override(axis_key, tier, combo_vulns, pair)

        eff_tier = tier
        override_rationale: Optional[str] = None
        if override:
            override_rationale, eff_tier = override

        if not _tier_allows_drug_recommendation(eff_tier):
            continue

        conf_mm, ev_tier_str = _multimodal_tier_to_v2(eff_tier)
        if conf_mm <= 0 or not ev_tier_str:
            continue

        drug_name = pair.get("drug_name", "")
        drug_class_raw = pair.get("drug_class", "")
        drug_class = drug_class_raw.value if hasattr(drug_class_raw, "value") else str(drug_class_raw or "")
        ext = pair.get("external_evidence") or {}
        moa = ext.get("mechanism_of_action", "")
        target_pathway = " / ".join(ext.get("primary_targets", []) or [])

        rationale = [
            f"Matrix axis `{axis_key}` recommendation_tier: {eff_tier} "
            f"(mapped to v2 evidence_tier={ev_tier_str}).",
        ]
        if override_rationale:
            rationale.append(f"Combinatorial override: {override_rationale}")

        recommended_drugs.append(
            DrugRecommendation(
                drug_name=drug_name,
                drug_class=drug_class,
                target_pathway=target_pathway,
                confidence=conf_mm,
                evidence_tier=ev_tier_str,
                fda_approved=(ext.get("max_phase", 0) == 4),
                mechanism=moa,
                rationale=rationale + [f"Partner context: {pair.get('partner_gene', '')}"],
                clinical_context="Gated by evidence matrix (RUO)",
                approval_status="Approved" if ext.get("max_phase", 0) == 4 else "Investigational",
                matrix_axis=axis_key,
                override_reason=override_rationale,
            )
        )
        axes_from_pairs.add(axis_key)

    matrix_only_added = False
    for row in em.get("rows") or []:
        axis_key = _row_axis_key(row)
        if not axis_key or axis_key in axes_from_pairs:
            continue
        tier = row.get("recommendation_tier") or "Unknown"
        if tier not in MATRIX_POSITIVE_TIERS:
            continue
        conf_mm, ev_tier_str = _multimodal_tier_to_v2(tier)
        if conf_mm <= 0 or not ev_tier_str:
            continue
        label = row.get("axis_label") or axis_key
        mech = row.get("mechanism") or ""
        recommended_drugs.append(
            DrugRecommendation(
                drug_name=label,
                drug_class=axis_key,
                target_pathway=mech[:200] if mech else "",
                confidence=conf_mm,
                evidence_tier=ev_tier_str,
                fda_approved=False,
                mechanism=mech,
                rationale=[
                    f"Matrix row only (no core gene_drug_pairs for this axis): "
                    f"`{axis_key}` tier={tier}.",
                ],
                clinical_context="Evidence matrix axis supplement (RUO); core pairs did not cover this axis.",
                approval_status="Investigational",
                matrix_axis=axis_key,
                override_reason=None,
            )
        )
        matrix_only_added = True

    if matrix_only_added and not core_sl_empty:
        provenance["multimodal_axis_supplement"] = True

    essentiality_scores.sort(key=lambda x: x.essentiality_score, reverse=True)
    recommended_drugs.sort(key=lambda d: d.confidence, reverse=True)

    sl_detected = len(recommended_drugs) > 0

    suggested = None
    if recommended_drugs:
        top = recommended_drugs[0]
        suggested = f"{top.drug_name} ({top.drug_class})"

    disease_out = _disease_from_cancer_type(cancer_type, request.disease)

    gating: Dict[str, Any] = {
        "primary_sl_gene": primary_gene,
        "request_genes": [m.gene for m in request.mutations if m.gene],
        "matrix_axis_tiers": axis_tiers,
        "negative_tier_literal": NEGATIVE_TIER,
        "combinatorial_vulnerabilities_n": len(combo_vulns),
        "core_sl_empty": core_sl_empty,
        "multimodal_fallback_reason": mm_fallback,
        "multimodal_entrypoint": mm_entry,
    }

    matrix_block = _format_matrix_verdict_lines(em)
    narrative = (
        f"Query gene {primary_gene} ({cancer_type}). Evidence matrix tiers (authority for drug gating):\n"
        f"{matrix_block}\n"
    )
    if sl_detected:
        narrative += f"Gated therapeutic hypotheses (n={len(recommended_drugs)}): aligned with non-negative matrix tiers or documented combinatorial override.\n"
    else:
        narrative += (
            "No gated drug recommendations: all mapped drug axes are "
            f"`{NEGATIVE_TIER}` without auditable combinatorial override.\n"
        )

    template_explanation = None
    if opts.include_explanations:
        template_explanation = AIExplanation(
            audience="clinician",
            summary=narrative[:500] + ("…" if len(narrative) > 500 else ""),
            full_explanation=narrative,
            key_points=[],
            provider="template",
        )

    return SyntheticLethalityResult(
        patient_id=request.patient_id,
        disease=disease_out,
        synthetic_lethality_detected=sl_detected,
        double_hit_description=(
            f"{primary_gene} + top dependency context (matrix-gated)"
            if sl_detected
            else None
        ),
        essentiality_scores=essentiality_scores[:10],
        broken_pathways=[],
        essential_pathways=list(essential_pathways_dict.values()),
        recommended_drugs=recommended_drugs[:10],
        suggested_therapy=suggested,
        explanation=template_explanation,
        calculation_time_ms=elapsed_ms,
        evo2_used=False,
        provenance=provenance,
        gating=gating,
    )


class SyntheticLethalityAgent:
    """
    Drop-in replacement for v2 SyntheticLethalityAgent.
    Delegates to v3; one primary gene per request; matrix-gated drugs.
    """

    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
        self._v3 = None
        self._legacy = None

        if V3_AVAILABLE:
            self._v3 = _V3Orchestrator()
            logger.info("✅ SL v3 engine loaded (Sprint 4S hardened)")
        else:
            logger.warning("⚠️ v3 SL engine not available — falling back to legacy v2 engine")
            try:
                from .sl_agent_legacy import SyntheticLethalityAgent as _LegacyAgent
                self._legacy = _LegacyAgent(api_base=api_base)
            except ImportError:
                logger.error("❌ Legacy SL engine also unavailable — sl_agent_legacy.py missing")

    async def analyze(self, request: SyntheticLethalityRequest) -> SyntheticLethalityResult:
        if self._v3 is None:
            if self._legacy:
                return await self._legacy.analyze(request)
            return _error_result("Neither v3 nor legacy SL engine available")

        from .v3.data.depmap_loader import DepMapDataUnavailableError

        start = time.time()
        try:
            primary_gene = _resolve_primary_gene(request)
            if not primary_gene:
                return _error_result("No gene symbols in mutations[]")

            cancer_type = _normalize_cancer_type(request.disease)

            query = SLQueryInput(
                gene=primary_gene,
                cancer_type=cancer_type,
                fdr_cutoff=0.99,
            )
            rs_parsed = _parse_rs_features_for_multimodal(request.rs_features)
            r = await self._v3.analyze(query, rs_features=rs_parsed)
            r_dict = r if isinstance(r, dict) else (r.dict() if hasattr(r, "dict") else {})

            elapsed_ms = int((time.time() - start) * 1000)
            result = _translate_to_v2_single(r_dict, request, primary_gene, cancer_type, elapsed_ms)

            opts = request.options or SLOptions()
            if opts.include_explanations:
                from .explanation_generator import ExplanationGenerator

                em = (result.provenance or {}).get("evidence_matrix") or {}
                matrix_summary = _format_matrix_verdict_lines(em)
                gen = ExplanationGenerator(self.api_base)
                try:
                    llm_expl = await gen.generate(
                        essentiality_scores=result.essentiality_scores,
                        broken_pathways=result.broken_pathways,
                        essential_pathways=result.essential_pathways,
                        recommended_drugs=result.recommended_drugs,
                        audience=opts.explanation_audience,
                        provider=opts.explanation_provider,
                        matrix_verdict_summary=matrix_summary,
                        evo2_used_on_wire=result.evo2_used,
                    )
                    if llm_expl is not None:
                        result.explanation = llm_expl
                except Exception as exc:
                    logger.warning("SL v3 explanation LLM overlay failed: %s", exc)
            return result

        except DepMapDataUnavailableError:
            raise
        except Exception as e:
            logger.error("v3_adapter.analyze error: %s", e, exc_info=True)
            return _error_result(str(e))


class HeuristicController:
    """Shim — v3 engine applies Sprint 4S HC internally. No-op here."""

    def apply(self, result: SyntheticLethalityResult) -> SyntheticLethalityResult:
        return result


def _error_result(error_msg: str) -> SyntheticLethalityResult:
    return SyntheticLethalityResult(
        synthetic_lethality_detected=False,
        essentiality_scores=[],
        broken_pathways=[],
        essential_pathways=[],
        recommended_drugs=[],
        suggested_therapy=None,
        explanation=None,
        calculation_time_ms=0,
        evo2_used=False,
        provenance={
            "status": "error",
            "error": error_msg,
            "ruo": True,
            "disclaimer": "Research use only. Not validated for clinical decision-making.",
            "evo2": {
                "evo2_used": False,
                "reason": "error_short_circuit",
            },
        },
        gating={"error": error_msg},
    )
