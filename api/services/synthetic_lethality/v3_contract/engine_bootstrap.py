"""Lazy v3 / sl_agent orchestrator wiring (thread-pool multimodal + matrix)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

logger = logging.getLogger(__name__)


def _prepare_gdsc_df_v3(sample_info):
    """Load GDSC1+2 with DepMap model_id join for pharmacologic stratification."""
    try:
        from ..v3.data.gdsc_biomarker_loader import prepare_gdsc_for_pharmacologic_analysis

        return prepare_gdsc_for_pharmacologic_analysis(sample_info)
    except Exception as e:
        logger.warning("GDSC multimodal (v3): prepare failed: %s", e)
        return None


def _prepare_gdsc_df_sl_agent(sample_info):
    try:
        from sl_agent.data.gdsc_biomarker_loader import prepare_gdsc_for_pharmacologic_analysis

        return prepare_gdsc_for_pharmacologic_analysis(sample_info)
    except Exception as e:
        logger.warning("GDSC multimodal (sl_agent): prepare failed: %s", e)
        return None

try:
    from ..v3.core.orchestrator import run_sl_analysis
    from ..v3.core.models import SLQueryInput

    class _V3Orchestrator:
        async def analyze(self, query: SLQueryInput, rs_features: Any = None):
            from concurrent.futures import ThreadPoolExecutor

            loop = asyncio.get_event_loop()

            def _run_with_matrix():
                from ..v3.core.orchestrator import run_sl_analysis, DataStore, get_mutant_wt_lines
                from ..v3.multimodal.matrix_builder import run_multimodal_analysis
                from ..v3.multimodal.models import MultiModalQueryInput

                result = run_sl_analysis(query)
                sp_list = list(result.sl_partners or [])
                pairs = list(result.gene_drug_pairs or [])
                core_empty = len(sp_list) == 0 and len(pairs) == 0

                mutant_ids, wt_ids = [], []
                try:
                    mutant_ids, wt_ids = get_mutant_wt_lines(
                        gene=query.gene,
                        mutation_df=DataStore.mutations()
                        if DataStore.mutations() is not None
                        else __import__("pandas").DataFrame(),
                        sample_info=DataStore.sample_info(),
                        cancer_type=query.cancer_type,
                        mutation_type=query.mutation_type.value,
                        cna_df=DataStore.cna(),
                    )
                except Exception:
                    pass

                gdsc_df = _prepare_gdsc_df_v3(DataStore.sample_info())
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
                    gdsc_df=gdsc_df,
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
                            mutation_df=DataStore.mutations()
                            if DataStore.mutations() is not None
                            else __import__("pandas").DataFrame(),
                            sample_info=DataStore.sample_info(),
                            cancer_type=query.cancer_type,
                            mutation_type=query.mutation_type.value,
                            cna_df=DataStore.cna(),
                        )
                    except Exception:
                        pass

                    gdsc_df = _prepare_gdsc_df_sl_agent(DataStore.sample_info())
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
                            gdsc_df=gdsc_df,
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
                            gdsc_df=gdsc_df,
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
