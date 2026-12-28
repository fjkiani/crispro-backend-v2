"""
Efficacy Orchestrator: Main composition logic for efficacy prediction.
"""
import os
import uuid
import asyncio
import sys
import logging
from typing import Dict, Any, List, Optional

from .models import EfficacyRequest, EfficacyResponse
from .sequence_processor import SequenceProcessor
from .drug_scorer import DrugScorer
from .cohort_signals import compute_cohort_signals
from .calibration_snapshot import compute_calibration_snapshot
from .config import MIN_CONFIDENCE_THRESHOLD
from ..confidence import create_confidence_config
from api.config import get_feature_flags
from api.orchestrator_runtime import resolve_sl_api_base

# Import helper modules
from .helpers import (
    load_drug_panel,
    score_sequences_and_pathways,
    gather_evidence,
    bundle_insights_for_mutations,
    score_drugs_in_panel,
    assemble_response
)

logger = logging.getLogger(__name__)

# Phase 3: Treatment Line Integration
# Import treatment line services from Ayesha's treatment_lines module
ayesha_path = os.path.join(os.path.dirname(__file__), "../../../../.cursor/ayesha/treatment_lines")
if os.path.exists(ayesha_path) and ayesha_path not in sys.path:
    sys.path.insert(0, ayesha_path)

try:
    from backend.services.treatment_line_integration import (
        compute_treatment_line_features,
        modulate_confidence_with_treatment_line
    )
    from backend.schemas.treatment_history import TreatmentHistory
    TREATMENT_LINE_AVAILABLE = True
except ImportError:
    TREATMENT_LINE_AVAILABLE = False
    print("⚠️  Treatment line integration not available - skipping treatment line features")


# ─────────────────────────────────────────────────────────────────────────────
# CRC DUAL-STRATA ETS30 CONTROL BENCHMARK — request-side routing helpers
# ─────────────────────────────────────────────────────────────────────────────
# The 1L metastatic CRC control benchmark is two estimands, not one. See
# crc_ets_strata.py for the contract. These helpers only decide WHICH stratum a
# request is entitled to; they never compute or blend a rate.
#
# Hard rule encoded below: absence of KRAS from a mutation list is UNKNOWN, never
# WILD-TYPE. A panel that did not report KRAS and a panel that reported KRAS as
# wild-type are different states, and collapsing them would silently route
# un-genotyped patients into a genotype-matched benchmark.

_CRC_DISEASE_TOKENS = ("colorectal", "colon", "rectal", "rectum", "crc", "coadread")

# PRIME 309 genotyped exon 2 only: BMMTNM1 reads verbatim "KRAS exon 2 (c12/13)"
# for all 935 subjects. So GOLD is an exon-2 mutant stratum. A KRAS Q61 / A146
# patient would have been called WILD-TYPE by that assay and sits inside the PRIME
# wild-type group, not in the gold numerator. Such a patient is still routed to
# GOLD (they are KRAS-mutant) but the assay-scope mismatch is stamped, not hidden.
_KRAS_EXON2_CODONS = (12, 13)

_KRAS_GENE_TOKENS = ("KRAS", "K-RAS", "KRAS2")


def _norm_token(value: Any) -> str:
    return str(value or "").strip().upper().replace(" ", "_")


def _is_colorectal(panel_disease: Optional[str], request: EfficacyRequest) -> bool:
    """True when the request is a colorectal query and the CRC ETS benchmark applies."""
    try:
        blob = " ".join(
            str(x or "").lower()
            for x in (getattr(request, "disease", "") or "", panel_disease or "")
        )
        if any(tok in blob for tok in _CRC_DISEASE_TOKENS):
            return True
        tc = getattr(request, "tumor_context", None) or {}
        if isinstance(tc, dict):
            ctx = str(tc.get("cancer_type") or tc.get("disease") or "").lower()
            if any(tok in ctx for tok in _CRC_DISEASE_TOKENS):
                return True
    except Exception:
        return False
    return False


def _kras_codon(mutation: Dict[str, Any]) -> Optional[int]:
    """Best-effort codon number from an hgvs_p / protein_change string."""
    import re
    for key in ("hgvs_p", "protein_change", "aa_change", "variant", "hgvs"):
        raw = str(mutation.get(key) or "")
        if not raw:
            continue
        m = re.search(r"(?:p\.)?[A-Za-z]{1,3}(\d+)", raw)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                continue
    return None


def _extract_kras_status(request: EfficacyRequest) -> Dict[str, Any]:
    """
    Resolve KRAS status from the request.

    EfficacyRequest has no KRAS field, so status is read in this priority order:
      1. tumor_context.kras_status / tumor_context.biomarkers.KRAS  (explicit)
      2. options.kras_status                                        (explicit)
      3. a KRAS entry in request.mutations                          (inferred MUTANT)
      4. nothing                                                    -> UNKNOWN

    Step 3 is one-directional on purpose: a KRAS variant in the list proves MUTANT,
    but no KRAS variant in the list does NOT prove wild-type. Unreported is UNKNOWN.
    """
    out: Dict[str, Any] = {
        "kras_status": "UNKNOWN",
        "source": "absent_from_request",
        "explicit": False,
        "exon2_concordant": None,
        "observed_codon": None,
    }

    tc = getattr(request, "tumor_context", None) or {}
    if isinstance(tc, dict):
        for key in ("kras_status", "KRAS_status", "kras", "KRAS"):
            if tc.get(key) is not None:
                out.update({"kras_status": _norm_token(tc.get(key)),
                            "source": f"tumor_context.{key}", "explicit": True})
                return out
        bios = tc.get("biomarkers")
        if isinstance(bios, dict):
            for key in ("KRAS", "kras", "KRAS_status"):
                if bios.get(key) is not None:
                    out.update({"kras_status": _norm_token(bios.get(key)),
                                "source": f"tumor_context.biomarkers.{key}", "explicit": True})
                    return out

    opts = getattr(request, "options", None) or {}
    if isinstance(opts, dict):
        for key in ("kras_status", "kras"):
            if opts.get(key) is not None:
                out.update({"kras_status": _norm_token(opts.get(key)),
                            "source": f"options.{key}", "explicit": True})
                return out

    for mut in (getattr(request, "mutations", None) or []):
        if not isinstance(mut, dict):
            continue
        gene = _norm_token(mut.get("gene") or mut.get("symbol"))
        if gene in {_norm_token(g) for g in _KRAS_GENE_TOKENS}:
            codon = _kras_codon(mut)
            out.update({
                "kras_status": "MUTANT",
                "source": "mutations[].gene==KRAS",
                "explicit": False,
                "observed_codon": codon,
                "exon2_concordant": (codon in _KRAS_EXON2_CODONS) if codon is not None else None,
            })
            return out

    return out


_NRAS_GENE_TOKENS = ("NRAS",)
_BRAF_GENE_TOKENS = ("BRAF",)
_BRAF_V600E_PATTERNS = ("V600E", "P.V600E", "VAL600GLU", "P.VAL600GLU")


def _extract_crc_biomarker_status(request: EfficacyRequest) -> Dict[str, Any]:
    """
    Resolve the biomarker tokens the colorectal panel gates on: KRAS, NRAS and
    BRAF_V600E.

    Three-valued on purpose. MUTANT requires an observed variant or an explicit
    declaration. WILD_TYPE requires an explicit declaration that an assay was
    performed and was negative. Everything else is UNKNOWN. Absence of a gene
    from request.mutations is UNKNOWN, never WILD_TYPE - the same one-directional
    rule already applied to KRAS in _extract_kras_status().

    BRAF_V600E is deliberately narrower than "BRAF mutant". Only V600E (class 1)
    is the encorafenib indication; class 2 and class 3 BRAF alterations are not,
    so a non-V600E BRAF variant leaves BRAF_V600E at UNKNOWN and additionally
    records observed_braf_non_v600e for the audit trail.
    """
    status: Dict[str, str] = {
        "KRAS": "UNKNOWN",
        "NRAS": "UNKNOWN",
        "BRAF_V600E": "UNKNOWN",
    }
    sources: Dict[str, str] = {
        "KRAS": "absent_from_request",
        "NRAS": "absent_from_request",
        "BRAF_V600E": "absent_from_request",
    }
    observed_braf_non_v600e: List[str] = []

    # 1. KRAS reuses the existing resolver so there is exactly one KRAS rule.
    kras = _extract_kras_status(request)
    status["KRAS"] = str(kras.get("kras_status") or "UNKNOWN")
    sources["KRAS"] = str(kras.get("source") or "absent_from_request")

    # 2. Explicit declarations for NRAS / BRAF from tumor_context or options.
    def _explicit(keys):
        tc = getattr(request, "tumor_context", None) or {}
        if isinstance(tc, dict):
            for key in keys:
                if tc.get(key) is not None:
                    return _norm_token(tc.get(key)), "tumor_context.%s" % key
            bios = tc.get("biomarkers")
            if isinstance(bios, dict):
                for key in keys:
                    if bios.get(key) is not None:
                        return _norm_token(bios.get(key)), "tumor_context.biomarkers.%s" % key
        opts = getattr(request, "options", None) or {}
        if isinstance(opts, dict):
            for key in keys:
                if opts.get(key) is not None:
                    return _norm_token(opts.get(key)), "options.%s" % key
        return None, None

    nras_val, nras_src = _explicit(("nras_status", "NRAS_status", "nras", "NRAS"))
    if nras_val is not None:
        status["NRAS"] = nras_val
        sources["NRAS"] = nras_src

    braf_val, braf_src = _explicit(
        ("braf_v600e_status", "BRAF_V600E", "braf_status", "BRAF_status", "braf", "BRAF")
    )
    if braf_val is not None:
        status["BRAF_V600E"] = braf_val
        sources["BRAF_V600E"] = braf_src

    # 3. Observed variants. One-directional: proves MUTANT, never WILD_TYPE.
    for mut in (getattr(request, "mutations", None) or []):
        if not isinstance(mut, dict):
            continue
        gene = _norm_token(mut.get("gene") or mut.get("symbol"))
        prot = _norm_token(
            mut.get("hgvs_p") or mut.get("protein_change") or mut.get("aa_change") or ""
        ).replace(" ", "")
        if gene in {_norm_token(g) for g in _NRAS_GENE_TOKENS} and status["NRAS"] != "MUTANT":
            status["NRAS"] = "MUTANT"
            sources["NRAS"] = "mutations[].gene==NRAS"
        if gene in {_norm_token(g) for g in _BRAF_GENE_TOKENS}:
            if any(p in prot for p in _BRAF_V600E_PATTERNS):
                status["BRAF_V600E"] = "MUTANT"
                sources["BRAF_V600E"] = "mutations[].gene==BRAF and hgvs_p==V600E"
            else:
                observed_braf_non_v600e.append(prot or "unspecified")

    return {
        "status": status,
        "sources": sources,
        "observed_braf_non_v600e": observed_braf_non_v600e,
        "rule": (
            "MUTANT requires an observed variant or an explicit declaration; "
            "WILD_TYPE requires an explicit negative assay declaration; "
            "absence is UNKNOWN and UNKNOWN is not eligibility"
        ),
    }


def _extract_msi_status(request: EfficacyRequest) -> Optional[str]:
    tc = getattr(request, "tumor_context", None) or {}
    if isinstance(tc, dict):
        for key in ("msi_status", "MSI_status", "msi", "MSI", "mmr_status", "MMR"):
            if tc.get(key) is not None:
                return _norm_token(tc.get(key))
    opts = getattr(request, "options", None) or {}
    if isinstance(opts, dict):
        for key in ("msi_status", "msi"):
            if opts.get(key) is not None:
                return _norm_token(opts.get(key))
    return None


def _extract_target_trial(request: EfficacyRequest) -> Optional[str]:
    for container_name in ("options", "tumor_context"):
        container = getattr(request, container_name, None) or {}
        if isinstance(container, dict):
            for key in ("target_trial", "trial", "trial_id", "nct_id", "protocol"):
                if container.get(key):
                    return str(container.get(key))
    return None


class EfficacyOrchestrator:
    """Main orchestrator for efficacy prediction."""
    
    def __init__(self, sequence_processor: SequenceProcessor = None,
                 drug_scorer: DrugScorer = None):
        self.sequence_processor = sequence_processor or SequenceProcessor()
        self.drug_scorer = drug_scorer or DrugScorer()
    
    async def predict(self, request: EfficacyRequest) -> EfficacyResponse:
        """
        Predict drug efficacy for given mutations.
        
        Args:
            request: Efficacy prediction request
            
        Returns:
            Efficacy prediction response
        """
        run_id = str(uuid.uuid4())
        feature_flags = get_feature_flags()
        
        # Initialize response
        response = EfficacyResponse(
            drugs=[],
            run_signature=run_id,
            scoring_strategy={},
            evidence_tier="insufficient",
            schema_version="v1",  # Add schema version
            provenance={
                "run_id": run_id,
                "profile": "baseline",
                "cache": "miss",
                "flags": {  # Add feature flags to provenance
                    "fusion_active": bool(os.getenv("FUSION_AM_URL")),
                    "evo_use_delta_only": bool(os.getenv("EVO_USE_DELTA_ONLY", "1")),
                    "evidence_enabled": bool(os.getenv("EVIDENCE_ENABLED", "1")),
                    "confidence_v2": bool(os.getenv("CONFIDENCE_V2", "0") == "1")
                }
            }
        )
        
        try:
            # Load drug panel
            panel_disease, panel = load_drug_panel(request)

            # CRC dual-strata ETS30 control benchmark.
            # Resolved ONCE per request. MUTANT routes to the biomarker-matched
            # GOLD_KRAS_STRATUM (PRIME 309 control, measured genotype, n = 80);
            # UNKNOWN falls back to the ALL_COMERS_BACKBONE_STRATUM (HORIZON III 78
            # + EFC5505 136 + PRIME 309 control reference). The two strata are
            # different estimands and are never pooled. Genotype is never imputed:
            # the imputation bridge failed at AUC 0.5329 vs a 0.4991 permutation
            # null, and inside PRIME the imputed mutant subgroup reproduced the
            # all-comers rate instead of the mutant rate.
            #
            # PLACEMENT IS DELIBERATE. This runs BEFORE sequence scoring and
            # therefore before the `if not seq_scores: return response` early exit.
            # The benchmark is a static, deposit-derived control rate; it has no
            # dependency on Evo2, on the panel scores, or on any model output. When
            # it sat after the early return, an unreachable Evo2 endpoint silently
            # produced a response with no benchmark at all — a missing control arm
            # presented as a normal empty result. It must attach whenever the
            # disease is colorectal, independent of model availability.
            # Panel-disease resolution guard. Stamped for EVERY request, not just
            # colorectal, and stamped here so it is above the seq_scores early
            # return for the same reason the benchmark is. get_panel_for_disease()
            # silently falls back to DEFAULT_MM_PANEL for any disease it has no
            # branch for, including colorectal, while panel_disease continues to
            # echo the request. Without this stamp a myeloma panel can be read as
            # a colorectal ranking.
            from .crc_ets_strata import resolve_panel_disease_guard as _panel_guard

            is_crc_request = _is_colorectal(panel_disease, request)

            # Colorectal biomarker gating. Runs BEFORE scoring, so a
            # contraindicated agent is never scored and therefore can never
            # appear anywhere in a ranked list. Down-weighting is not a
            # substitute: a ranked contraindicated drug is still a ranked
            # contraindicated drug.
            crc_withheld: List[Dict[str, Any]] = []
            if is_crc_request:
                try:
                    from ..pathway.panel_config import (
                        apply_crc_biomarker_gates,
                        DEFAULT_CRC_PANEL,
                    )
                    crc_bio = _extract_crc_biomarker_status(request)

                    # options.limit_panel truncates in load_drug_panel(), i.e.
                    # BEFORE this gate. Truncation can remove the anti-EGFR
                    # partner and make encorafenib look
                    # COMBINATION_PARTNER_UNAVAILABLE when the partner was simply
                    # cut off. The direction is safe (it withholds) but the stated
                    # reason would be wrong, so the truncation is recorded.
                    _full_n = len(DEFAULT_CRC_PANEL)
                    _truncated = len(panel) < _full_n

                    _allowed, crc_withheld = apply_crc_biomarker_gates(
                        panel, crc_bio.get("status") or {}
                    )
                    panel = _allowed
                    response.provenance["crc_biomarker_gating"] = {
                        "applied": True,
                        "panel_truncated_before_gating": {
                            "applied": bool(_truncated),
                            "full_branch_panel_n": _full_n,
                            "panel_received_n": _full_n if not _truncated else len(_allowed) + len(crc_withheld),
                            "note": (
                                "options.limit_panel truncated the panel before gating; "
                                "withheld reasons that depend on other panel members "
                                "(combination partners) may reflect truncation, not biology"
                            ) if _truncated else None,
                        },
                        "biomarker_status": crc_bio.get("status"),
                        "biomarker_sources": crc_bio.get("sources"),
                        "observed_braf_non_v600e": crc_bio.get("observed_braf_non_v600e"),
                        "status_rule": crc_bio.get("rule"),
                        "scored": [str((d or {}).get("name") or "") for d in _allowed],
                        "withheld": [
                            {
                                "name": str((d or {}).get("name") or ""),
                                "drug_class": (d or {}).get("drug_class"),
                                "withheld_reason": (d or {}).get("withheld_reason"),
                            }
                            for d in crc_withheld
                        ],
                        "withheld_are_not_scored_and_not_ranked": True,
                    }
                except Exception as exc:
                    # FAIL CLOSED. A biomarker gate that cannot run must not
                    # degrade into "no gate". The first version of this handler
                    # swallowed an ImportError and served panitumumab and
                    # cetuximab as the top two ranked drugs for a KRAS-mutant
                    # patient, while panel_disease_resolution still reported the
                    # ranking as interpretable. Every drug that declares a
                    # biomarker_gate is withheld when the gate is unavailable.
                    _gated = [d for d in (panel or []) if (d or {}).get("biomarker_gate")]
                    _ungated = [d for d in (panel or []) if not (d or {}).get("biomarker_gate")]
                    crc_withheld = [
                        dict(d, withheld_reason={
                            "code": "GATE_UNAVAILABLE_FAIL_CLOSED",
                            "trigger": "crc_biomarker_gate",
                            "detail": "the biomarker gate could not be evaluated, so gated agents are withheld rather than ranked ungated",
                        })
                        for d in _gated
                    ]
                    panel = _ungated
                    response.provenance["crc_biomarker_gating"] = {
                        "applied": False,
                        "failed_closed": True,
                        "gating_error": "%s: %s" % (type(exc).__name__, exc),
                        "scored": [str((d or {}).get("name") or "") for d in _ungated],
                        "withheld": [
                            {"name": str((d or {}).get("name") or ""),
                             "drug_class": (d or {}).get("drug_class"),
                             "withheld_reason": (d or {}).get("withheld_reason")}
                            for d in crc_withheld
                        ],
                        "withheld_are_not_scored_and_not_ranked": True,
                        "drug_ranking_is_not_biomarker_qualified": True,
                    }

            _gate_ok = None
            if is_crc_request:
                _gate_ok = bool(
                    (response.provenance.get("crc_biomarker_gating") or {}).get("applied")
                )
            response.provenance["panel_disease_resolution"] = _panel_guard(
                request.disease, panel, crc_withheld, _gate_ok
            )

            crc_ets_context = None
            if is_crc_request:
                crc_ets_context = self._resolve_crc_ets_context(request)
                response.provenance["crc_ets_benchmark"] = crc_ets_context

            # Score sequences and aggregate pathways
            seq_scores, pathway_scores, seq_provenance = await score_sequences_and_pathways(
                self.sequence_processor,
                self.drug_scorer,
                request,
                feature_flags
            )
            response.provenance.update(seq_provenance)
            
            if not seq_scores:
                return response

            # Extract primary gene and variant
            primary_gene = seq_scores[0].variant.get("gene", "")
            primary_variant = seq_scores[0].variant
            hgvs_p = primary_variant.get("hgvs_p", "")
            
            # Gather evidence
            fast_mode = bool((request.options or {}).get("fast", False))
            evidence_enabled_flag = bool(feature_flags.get("evidence_enabled", True))
            evidence_results, clinvar_result, evidence_provenance = await gather_evidence(
                request, panel, primary_gene, primary_variant, fast_mode, evidence_enabled_flag
            )
            response.provenance.update(evidence_provenance)
            
            # Bundle insights
            insights, insights_provenance = await bundle_insights_for_mutations(
                request, request.mutations, fast_mode
            )
            response.provenance.update(insights_provenance)
            
            # Cohort signals and calibration snapshot — skip in fast mode unless explicitly requested
            cohort_signals = None
            calibration_snapshot = None
            if not fast_mode and request.include_cohort_overlays:
                cohort_signals = compute_cohort_signals(
                    request.mutations,
                    request.disease or "",
                    request.include_cohort_overlays
                )
            if not fast_mode and request.include_calibration_snapshot:
                calibration_snapshot = compute_calibration_snapshot(
                    [self.drug_scorer.seq_score_to_dict(score) for score in seq_scores],
                    pathway_scores,
                    request.include_calibration_snapshot
                )
            
            # Synthetic Lethality Analysis (Dynamic, Evo2-based)
            sl_result = None
            if not fast_mode and (request.options or {}).get("include_synthetic_lethality", True):
                try:
                    sl_result = await self._run_synthetic_lethality_analysis(request)
                    if sl_result:
                        sl_prov = {
                            "detected": sl_result.get("synthetic_lethality_detected", False),
                            "double_hit": sl_result.get("double_hit_description"),
                            "essential_pathways": [p.get("pathway_id") for p in sl_result.get("essential_pathways", [])],
                            "recommended_drugs": [d.get("drug_name") for d in sl_result.get("recommended_drugs", [])],
                            "calculation_time_ms": sl_result.get("calculation_time_ms", 0),
                        }
                        inner = sl_result.get("provenance") or {}
                        if inner.get("status") == "data_not_hydrated":
                            sl_prov["status"] = "data_not_hydrated"
                            sl_prov["code"] = inner.get("code", "data_not_hydrated")
                            sl_prov["message"] = inner.get("message")
                        response.provenance["synthetic_lethality"] = sl_prov
                except Exception as e:
                    logger.warning(f"Synthetic lethality analysis failed: {e}")
                    sl_result = None
                    response.provenance["synthetic_lethality"] = {"error": str(e)}
            
            # Score drugs in panel
            allow_insuff_eff = bool((request.options or {}).get("allow_insufficient_efficacy", False)) or bool(
                (request.options or {}).get("include_low_confidence", False)
            )
            confidence_config = create_confidence_config(
                fusion_active=bool(os.getenv("FUSION_AM_URL")),
                allow_insufficient_efficacy=allow_insuff_eff,
            )
            
            drugs_out = await score_drugs_in_panel(
                self.drug_scorer,
                panel,
                seq_scores,
                pathway_scores,
                evidence_results,
                clinvar_result,
                insights,
                confidence_config,
                panel_disease,
                request,
                sl_result,
                cohort_signals,
                fast_mode
            )
            
            # Assemble final response
            response = assemble_response(
                response,
                drugs_out,
                seq_scores,
                pathway_scores,
                cohort_signals,
                calibration_snapshot,
                request,
                sl_result,
                insights,
                clinvar_result
            )
            
        except Exception as e:
            response.provenance["error"] = str(e)
            # Return empty response with error in provenance
        
        return response
    
    async def _run_synthetic_lethality_analysis(self, request: EfficacyRequest) -> Optional[Dict[str, Any]]:
        """
        Run synthetic lethality analysis on patient mutations.
        
        Extracts mutations from request (germline + somatic) and runs SL analysis
        to identify pathway dependencies and drug opportunities.
        
        Returns:
            SL result dict or None if analysis fails
        """
        try:
            from ..synthetic_lethality import (
                DepMapDataUnavailableError,
                SyntheticLethalityAgent,
            )
            from ..synthetic_lethality.models import SyntheticLethalityRequest, MutationInput, SLOptions
            
            # Extract mutations from request (germline + somatic)
            # request.mutations should already contain both germline and somatic
            # But also check nested structures (germline.mutations, tumor_context.somatic_mutations)
            mutations = []
            
            # First, use request.mutations (already extracted by build_mutations_for_api)
            mutation_list = request.mutations or []
            
            # Also check nested structures if mutations list is empty
            if not mutation_list and request.tumor_context:
                # Try to extract from nested structures
                # Check tumor_context.somatic_mutations
                somatic_muts = request.tumor_context.get("somatic_mutations", [])
                mutation_list.extend(somatic_muts)
            
            # Build MutationInput list
            for mut in mutation_list:
                # Infer consequence if not provided
                consequence = mut.get("consequence")
                if not consequence:
                    hgvs_p = mut.get("hgvs_p", "")
                    if "fs" in hgvs_p.lower() or "frameshift" in hgvs_p.lower():
                        consequence = "frameshift_variant"
                    elif "*" in hgvs_p or "Ter" in hgvs_p or "stop" in hgvs_p.lower():
                        consequence = "stop_gained"
                    elif "splice" in hgvs_p.lower():
                        consequence = "splice_donor_variant"
                    else:
                        consequence = "missense_variant"  # Default
                
                sl_mutation = MutationInput(
                    gene=mut.get("gene", ""),
                    hgvs_p=mut.get("hgvs_p"),
                    hgvs_c=mut.get("hgvs_c"),
                    consequence=consequence,
                    chrom=mut.get("chrom"),
                    pos=mut.get("pos"),
                    ref=mut.get("ref"),
                    alt=mut.get("alt")
                )
                mutations.append(sl_mutation)
            
            if not mutations:
                logger.info("No mutations available for SL analysis")
                return None
            
            # Build SL request
            sl_request = SyntheticLethalityRequest(
                disease=request.disease or "ovarian_cancer",
                mutations=mutations,
                patient_id=getattr(request, "patient_id", None),
                options=SLOptions(
                    model_id=request.model_id or "evo2_1b",
                    include_explanations=False,  # Skip LLM for speed
                    explanation_audience="clinician"
                ),
                rs_features=(request.options or {}).get("rs_features") or None,
            )
            
            # Run SL agent
            agent = SyntheticLethalityAgent(api_base=resolve_sl_api_base(request.api_base))
            sl_result = await agent.analyze(sl_request)
            
            # Convert to dict for passing to drug scorer
            return self._convert_sl_result_to_dict(sl_result)

        except DepMapDataUnavailableError as e:
            logger.error("Synthetic lethality: DepMap data not hydrated: %s", e)
            return {
                "patient_id": getattr(request, "patient_id", None),
                "disease": request.disease or "ovarian_cancer",
                "gating": {},
                "evidence_matrix": None,
                "synthetic_lethality_detected": False,
                "double_hit_description": None,
                "essentiality_scores": [],
                "broken_pathways": [],
                "essential_pathways": [],
                "recommended_drugs": [],
                "suggested_therapy": None,
                "calculation_time_ms": 0,
                "evo2_used": False,
                "provenance": {
                    "status": "data_not_hydrated",
                    "code": getattr(e, "code", "data_not_hydrated"),
                    "message": str(e),
                },
            }

        except Exception as e:
            logger.error(f"Synthetic lethality analysis failed: {e}", exc_info=True)
            return None
    
    def _convert_sl_result_to_dict(self, sl_result) -> Dict[str, Any]:
        """Convert SyntheticLethalityResult dataclass to dict."""
        prov = sl_result.provenance or {}
        return {
            "patient_id": sl_result.patient_id,
            "disease": sl_result.disease,
            "gating": getattr(sl_result, "gating", None) or {},
            "evidence_matrix": prov.get("evidence_matrix"),
            "synthetic_lethality_detected": sl_result.synthetic_lethality_detected,
            "double_hit_description": sl_result.double_hit_description,
            "essentiality_scores": [
                {
                    "gene": s.gene,
                    "essentiality_score": s.essentiality_score,
                    "essentiality_level": s.essentiality_level.value,
                    "pathway_impact": s.pathway_impact,
                    "functional_consequence": s.functional_consequence,
                    "flags": s.flags,
                    "confidence": s.confidence
                }
                for s in sl_result.essentiality_scores
            ],
            "broken_pathways": [
                {
                    "pathway_name": p.pathway_name,
                    "pathway_id": p.pathway_id,
                    "status": p.status.value,
                    "genes_affected": p.genes_affected,
                    "disruption_score": p.disruption_score,
                    "description": p.description
                }
                for p in sl_result.broken_pathways
            ],
            "essential_pathways": [
                {
                    "pathway_name": p.pathway_name,
                    "pathway_id": p.pathway_id,
                    "status": p.status.value,
                    "disruption_score": p.disruption_score,
                    "description": p.description
                }
                for p in sl_result.essential_pathways
            ],
            "recommended_drugs": [
                {
                    "drug_name": d.drug_name,
                    "drug_class": d.drug_class,
                    "target_pathway": d.target_pathway,
                    "confidence": d.confidence,
                    "mechanism": d.mechanism,
                    "fda_approved": d.fda_approved,
                    "evidence_tier": d.evidence_tier,
                    "rationale": d.rationale,
                    "matrix_axis": getattr(d, "matrix_axis", None),
                    "override_reason": getattr(d, "override_reason", None),
                }
                for d in sl_result.recommended_drugs
            ],
            "suggested_therapy": sl_result.suggested_therapy,
            "calculation_time_ms": sl_result.calculation_time_ms,
            "evo2_used": sl_result.evo2_used,
            "provenance": sl_result.provenance
        }
    
    async def explain(self, request: EfficacyRequest) -> Dict[str, Any]:
        """
        Explain efficacy prediction (simplified version).
        
        Args:
            request: Efficacy prediction request
            
        Returns:
            Explanation dictionary
        """
        # For now, return basic explanation
        # This can be expanded with more detailed explanations
        return {
            "explanation": "Efficacy prediction based on sequence disruption, pathway alignment, and evidence strength",
            "method": "Multi-modal scoring with confidence modulation",
            "run_signature": str(uuid.uuid4())
        }

    def _resolve_crc_ets_context(self, request: EfficacyRequest) -> Dict[str, Any]:
        """
        Resolve the CRC ETS30 control benchmark for this request.

        Routing:
            KRAS MUTANT   -> GOLD_KRAS_STRATUM (PRIME 309 control, measured
                             exon-2 genotype, FOLFOX alone, Week-8 ETS30, n = 80)
            KRAS UNKNOWN  -> ALL_COMERS_BACKBONE_STRATUM (HORIZON III 78 +
                             EFC5505 136 + PRIME 309 control reference)
            KRAS WILDTYPE -> out of scope, with the reason stated

        The two strata are different estimands and are never pooled. Genotype is
        never imputed. This method is additive: it writes to provenance and does
        not modify any drug score, so a failure here degrades to a recorded error
        rather than a failed prediction.

        MSI note: no admitted deposit carries a mismatch-repair or microsatellite
        variable. Every MSI/MMR token found across the deposit codebooks was a
        substring coincidence (TIMMRESP, SUMMRY, TMMSITE, HEMSIG). An MSS query is
        therefore answered with a benchmark that is NOT MSI-matched, and the
        payload says so rather than implying a match that does not exist.
        """
        try:
            from .crc_ets_strata import (
                bevacizumab_null_signal,
                read_level_concordance,
                resolve_ets_benchmark,
                scan_for_denied_metric_keys,
                scan_for_imputation_leakage,
            )
        except Exception as e:  # module or data artifact missing
            return {"status": "unavailable", "error": str(e)}

        try:
            kras = _extract_kras_status(request)
            msi = _extract_msi_status(request)
            target_trial = _extract_target_trial(request)

            ctx = resolve_ets_benchmark(
                kras_status=kras["kras_status"],
                msi_status=msi,
                disease=getattr(request, "disease", None),
            )

            ctx["kras_resolution"] = kras
            if kras["kras_status"] == "MUTANT" and kras["exon2_concordant"] is False:
                ctx["assay_scope_mismatch"] = (
                    "the request reports a KRAS mutation at codon "
                    f"{kras['observed_codon']}, outside exon 2. PRIME 309 genotyped "
                    "exon 2 codons 12/13 only, so a patient like this would have been "
                    "classified WILD-TYPE by that assay and is not represented in the "
                    "gold stratum numerator. The benchmark is served, the mismatch is "
                    "declared."
                )

            ctx["msi_matching"] = {
                "msi_status_received": msi,
                "msi_matched": False,
                "reason": (
                    "no admitted deposit (PRIME 309, HORIZON III 78, EFC5505 136) "
                    "carries an MSI or MMR variable. The benchmark is unselected for "
                    "mismatch-repair status and cannot be described as MSS-matched."
                ),
            }

            # Bevacizumab null-signal. Served only for the target trial and only
            # with its interval. The point difference is small; the interval is
            # wide enough to contain a clinically meaningful bevacizumab effect, so
            # the block is explicitly NOT a licence to pool the +/- bev arms.
            bev = bevacizumab_null_signal(target_trial)
            ctx["target_trial"] = target_trial
            if bev is not None:
                ctx["bevacizumab_null_signal"] = bev
                # The frontend Evidence Matrix reads an "overall_evidence_level"
                # block. It is scoped INSIDE crc_ets_benchmark on purpose: a
                # top-level key of that name already belongs to the synthetic
                # lethality multimodal schema and must not be shadowed.
                ctx["overall_evidence_level"] = {
                    "domain": "crc_ets30_control_benchmark",
                    "grade": bev.get("evidence_grade"),
                    "bevacizumab_null_signal": bev,
                    "pooling_licence": False,
                    "statement": (
                        "Day-56/Week-8 ETS30 differs by "
                        f"{bev.get('diff_pp')} pp between a FOLFOX + bevacizumab "
                        "deposit and a FOLFOX-alone control arm, 95% CI "
                        f"{bev.get('diff_ci95_pp')}. The interval is wide, so this "
                        "does not establish bevacizumab equivalence and does not "
                        "license pooling the +/- bevacizumab arms. It supports "
                        "bevacizumab use as a stratification factor and prespecified "
                        "covariate."
                    ),
                }

            ctx["read_level_concordance"] = read_level_concordance()

            leaks = scan_for_imputation_leakage(ctx) + scan_for_denied_metric_keys(ctx)
            if leaks:
                return {
                    "status": "blocked",
                    "reason": "imputation or denied-metric markers present",
                    "markers": sorted(set(leaks)),
                }
            ctx["status"] = "ok"
            return ctx
        except Exception as e:
            logger.warning(f"CRC ETS benchmark resolution failed: {e}")
            return {"status": "error", "error": str(e)}

    def get_adjuvant_reference_strata(self) -> Dict[str, Any]:
        """
        Surface labeled ADJUVANT reference strata (e.g. N0147 / Alliance-161).

        This is a *reference-only* accessor. It is intentionally NOT called by
        ``predict()`` and its output is NEVER merged into a metastatic efficacy
        prediction. Adjuvant anti-EGFR effects reverse sign relative to the
        metastatic setting, so the engine treats a non-metastatic setting as
        out-of-scope (Gate-1 fail) for metastatic prediction. This method lets a
        caller read the adjuvant evidence on its own, with explicit
        ``setting="ADJUVANT"`` and ``pooled_into_metastatic=False`` labels.

        Returns:
            The labeled, non-pooled adjuvant reference strata payload.
        """
        from .adjuvant_strata import load_adjuvant_reference_strata
        return load_adjuvant_reference_strata()


# Factory function for creating orchestrator
def create_efficacy_orchestrator(api_base: str = "http://127.0.0.1:8000") -> EfficacyOrchestrator:
    """
    Create efficacy orchestrator with default components.
    
    Args:
        api_base: Base API URL
        
    Returns:
        Configured EfficacyOrchestrator
    """
    from ..sequence_scorers import FusionAMScorer, Evo2Scorer, MassiveOracleScorer
    
    fusion_scorer = FusionAMScorer()
    evo_scorer = Evo2Scorer(api_base)
    massive_scorer = MassiveOracleScorer()
    
    sequence_processor = SequenceProcessor(fusion_scorer, evo_scorer, massive_scorer)
    drug_scorer = DrugScorer()
    
    return EfficacyOrchestrator(sequence_processor, drug_scorer)
