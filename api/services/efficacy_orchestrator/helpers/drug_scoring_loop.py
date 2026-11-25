"""
Drug Scoring Loop Helper
Extracts drug scoring loop with gates and lifts.
"""
import os
import sys
import logging
from typing import List, Dict, Optional, Any
from ..models import EfficacyRequest
from ..drug_scorer import DrugScorer
from ..cohort_signals import apply_cohort_lifts
from ..sporadic_gates import apply_sporadic_gates
from ...confidence import create_confidence_config

logger = logging.getLogger(__name__)

# Phase 3: Treatment Line Integration
# Import treatment line services from Ayesha's treatment_lines module
ayesha_path = os.path.join(os.path.dirname(__file__), "../../../../../.cursor/ayesha/treatment_lines")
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

# ─────────────────────────────────────────────────────────────────────────────
# AOCS OV-PLATINUM-01 SEQUENCE (S) QUARANTINE  (RUO integrity gate)
# ─────────────────────────────────────────────────────────────────────────────
# The frozen OV-PLATINUM-01 sequence candidate — patient-level max(sequence_disruption)
# over HRR SNVs, scored with evo2_1b_base / conditional_ll — was tested against an
# INDEPENDENT external cohort (AOCS, n=77 HGSOC) and FAILED all four frozen promotion
# thresholds (AUROC 0.595, CI-low 0.460, calibration slope 0.731, ECE 0.109; HRD axis
# inverted at 0.353). See docs/audits/aocs_ov_platinum_01_S_quarantine.md.
#
# Consequence (product): the FAILED FEATURE cannot be promoted as an externally validated
# platinum predictor. That is NOT the same as ablating the entire Sequence channel for
# ovarian/HGSOC — Therapy Fit efficacy must still run on P+E (+ research S when present).
#
# Hard mask (weight 0) applies ONLY to the failed recipe (conditional_ll / AOCS max-HRR
# feature), or when the caller explicitly opts into that feature. Default multi-window /
# Fusion S may still contribute to research SPE rankings, but is stamped NOT promoted
# for platinum outcome claims. P/E/SL remain the efficacy backbone.
AOCS_S_QUARANTINE_ACTIVE = os.getenv("AOCS_S_QUARANTINE_ACTIVE", "true").lower() in ("true", "1", "yes")
# Legacy blunt kill-switch (whole S channel off for ovarian). Default OFF — efficacy must live.
AOCS_S_BLANKET_MASK = os.getenv("AOCS_S_BLANKET_MASK", "false").lower() in ("true", "1", "yes")

# Disease strings that denote the platinum/ovarian stamp context.
_AOCS_QUARANTINE_DISEASE_TOKENS = ("ovarian", "hgsoc", "hgs", "ov-platinum", "ov_platinum")

# Explicit request options / scoring modes that identify the failed AOCS recipe.
# NOTE: core_hrd_weighted_max is NOT in this set — it is the Strike-1 research
# candidate (passenger-discounted). It still stamps NOT_PROMOTED until AOCS gates clear.
_AOCS_FAILED_FEATURE_KEYS = (
    "aocs_max_hrr",
    "patient_max_hrr_sequence_disruption",
    "aocs_ov_platinum_01",
)
_AOCS_FAILED_SCORING_TOKENS = ("conditional_ll", "conditional-ll", "evo2_1b_base")

# Human-readable status stamped into provenance (NOT a validation claim).
AOCS_S_QUARANTINE_STATUS = "EXTERNALLY_TESTED_NOT_PROMOTED"


def _mutation_high_disruption_for_lof(
    m: Dict[str, Any], seq_scores: Optional[List] = None
) -> bool:
    """LOF gate for SL matrix E: truncating/frameshift or calibrated_seq_percentile >= 0.50."""
    gene = str(m.get("gene") or "").upper()
    if not gene:
        return False
    pct_inline = float(m.get("calibrated_seq_percentile") or 0.0)
    if pct_inline >= 0.50:
        return True
    for sc in seq_scores or []:
        v = getattr(sc, "variant", None) or {}
        if str(v.get("gene") or "").upper() != gene:
            continue
        pct = float(getattr(sc, "calibrated_seq_percentile", 0.0) or 0.0)
        if pct >= 0.50:
            return True
    hgvs = " ".join(
        str(x or "") for x in (m.get("hgvs_p"), m.get("hgvs_c"), m.get("protein_change"))
    )
    hgvs_l = hgvs.lower()
    if "*" in hgvs or "fs" in hgvs_l or "del" in hgvs_l:
        return True
    cons = str(m.get("consequence") or "").lower()
    if any(tok in cons for tok in ("frame", "stop_gained", "stop_lost", "splice_donor", "splice_acceptor")):
        return True
    return False


def _sl_lof_matrix_evidence_enabled(
    sl_result: Optional[Dict[str, Any]],
    mutations: Optional[List],
    seq_scores: Optional[List],
) -> bool:
    """Apply positive matrix E only when primary SL driver has high-disruption LOF on the patient."""
    if not sl_result or not isinstance(sl_result, dict):
        return False
    primary = (
        sl_result.get("primary_sl_gene")
        or sl_result.get("primary_gene")
        or (sl_result.get("provenance") or {}).get("primary_sl_gene")
    )
    if not primary:
        return False
    primary_u = str(primary).upper()
    muts = [m for m in (mutations or []) if isinstance(m, dict)]
    for m in muts:
        if str(m.get("gene") or "").upper() == primary_u and _mutation_high_disruption_for_lof(m, seq_scores):
            return True
    return False


def _matrix_row_positive_strength(row: Dict[str, Any]) -> float:
    from api.services.synthetic_lethality.v3_contract.matrix import (
        multimodal_tier_to_v2,
        tier_is_negative,
    )

    tier = row.get("recommendation_tier")
    if tier_is_negative(tier):
        return 0.0
    strength, _ = multimodal_tier_to_v2(tier)
    n_pos = row.get("n_positive_modalities")
    if n_pos is None:
        modalities = row.get("modalities") or row.get("modality_cells") or {}
        if isinstance(modalities, dict):
            n_pos = sum(
                1
                for cell in modalities.values()
                if str((cell or {}).get("status", "")).lower() == "positive"
            )
        else:
            n_pos = 0
    try:
        n_pos_i = int(n_pos or 0)
    except (TypeError, ValueError):
        n_pos_i = 0
    modality_boost = min(0.25, 0.08 * max(0, n_pos_i - 1))
    return min(1.0, max(0.0, float(strength) + modality_boost))


def _build_matrix_axis_evidence_strengths(
    sl_result: Optional[Dict[str, Any]],
    mutations: Optional[List],
    seq_scores: Optional[List],
) -> Dict[str, float]:
    if not _sl_lof_matrix_evidence_enabled(sl_result, mutations, seq_scores):
        return {}
    _em = (
        sl_result.get("evidence_matrix")
        or (sl_result.get("provenance") or {}).get("evidence_matrix")
    )
    if not _em or not isinstance(_em, dict) or not _em.get("rows"):
        return {}
    try:
        from api.services.synthetic_lethality.v3_contract.matrix import (
            matrix_rows_by_axis,
            row_axis_key,
        )

        out: Dict[str, float] = {}
        for row in _em.get("rows") or []:
            if not isinstance(row, dict):
                continue
            axis = row_axis_key(row)
            if not axis:
                continue
            strength = _matrix_row_positive_strength(row)
            if strength > 0.0:
                out[axis] = strength
        return out
    except Exception as exc:
        logger.debug("matrix_axis_evidence_strengths skipped: %s", exc)
        return {}


def _aocs_s_quarantine_applies(request: "EfficacyRequest", panel_disease: str) -> bool:
    """
    True when ovarian/platinum context requires AOCS honesty stamps.

    This does NOT by itself zero the Sequence channel. Hard masking is decided
    separately by ``_aocs_failed_feature_hard_mask``.
    """
    if not AOCS_S_QUARANTINE_ACTIVE:
        return False
    try:
        disease_str = " ".join(
            str(x or "").lower()
            for x in (getattr(request, "disease", "") or "", panel_disease or "")
        )
        if any(tok in disease_str for tok in _AOCS_QUARANTINE_DISEASE_TOKENS):
            return True
        tc = getattr(request, "tumor_context", None) or {}
        if isinstance(tc, dict):
            if str(tc.get("cancer_type") or tc.get("disease") or "").lower().find("ovarian") >= 0:
                return True
            if tc.get("platinum_context") is True or str(tc.get("regimen") or "").lower().find("platinum") >= 0:
                return True
    except Exception:
        # Fail safe: if context can't be read, do NOT silently expand quarantine scope.
        return False
    return False


def _aocs_failed_feature_hard_mask(request: "EfficacyRequest", seq_scores: Optional[List]) -> bool:
    """
    True only when the live Sequence input is the failed AOCS recipe (or explicitly opted in).

    Feature-scoped — does not blanket-kill Fusion / multi-window research S for HGSOC.
    """
    if not AOCS_S_QUARANTINE_ACTIVE:
        return False
    if AOCS_S_BLANKET_MASK:
        return True
    try:
        opts = getattr(request, "options", None) or {}
        if isinstance(opts, dict):
            feat = str(opts.get("s_feature") or opts.get("sequence_feature") or "").lower()
            if feat in _AOCS_FAILED_FEATURE_KEYS:
                return True
            if opts.get("aocs_hard_mask_s") is True:
                return True
        for sc in (seq_scores or []):
            mode = str(getattr(sc, "scoring_mode", "") or "").lower()
            model = str(getattr(sc, "best_model", "") or "").lower()
            strat = getattr(sc, "scoring_strategy", None) or {}
            strat_blob = " ".join(str(v).lower() for v in (strat.values() if isinstance(strat, dict) else []))
            blob = f"{mode} {model} {strat_blob}"
            if any(tok in blob for tok in _AOCS_FAILED_SCORING_TOKENS):
                return True
            if "patient_max" in blob or "aocs_max" in blob:
                return True
    except Exception:
        return False
    return False


def _aocs_s_quarantine_provenance(
    *,
    hard_masked: bool,
    receipt_path: str = "docs/audits/aocs_ov_platinum_01_S_quarantine.md",
) -> Dict[str, Any]:
    """Provenance: failed AOCS feature not promoted; efficacy mode explicit."""
    return {
        "status": AOCS_S_QUARANTINE_STATUS,
        "candidate": "patient_max_hrr_sequence_disruption",
        "scorer": "evo2_1b_base/conditional_ll",
        "external_cohort": "AOCS_n77_HGSOC",
        "auroc": 0.595,
        "auroc_ci95": [0.460, 0.722],
        "thresholds_failed": ["AUROC>=0.70", "CI_lower>0.60", "cal_slope in [0.8,1.2]", "ECE<=0.10"],
        # Hard mask only for the failed recipe; otherwise research S may still score.
        "hard_masked": hard_masked,
        "sequence_contribution": "unavailable" if hard_masked else "research_unpromoted",
        "weight": 0.0 if hard_masked else None,
        "heuristic_substituted": False,
        "efficacy_mode": "PE_PLUS_OPTIONAL_RESEARCH_S" if not hard_masked else "PE_S_FEATURE_MASKED",
        "note": (
            "RUO. AOCS-failed S feature is NOT an externally promoted platinum predictor. "
            "Therapy Fit efficacy continues on P (pathway) + E (evidence) (+ SL/sporadic gates). "
            "Hard S mask applies only to the failed conditional_ll / max-HRR recipe "
            "(or AOCS_S_BLANKET_MASK=true). Not a clinical claim."
        ),
        "receipt": receipt_path,
    }

# ─────────────────────────────────────────────────────────────────────────────
# READ-LEVEL CONCORDANCE DENYLIST  (CRC / PACCE 64.5% deprecation)
# ─────────────────────────────────────────────────────────────────────────────
# Mandate: drop the PACCE 64.5% central-vs-local concordance artifact from the
# drug scoring loop.
#
# Finding: the metric is not here. A repo-wide search of api/ for "64.5" and for
# "PACCE" returns zero pre-existing occurrences, and it is absent from every CRC
# workstream artifact. There is nothing to remove. What is implemented instead is
# a standing guard: if any upstream source ever attaches a denied concordance key
# to a drug payload, it is stripped before serialization and the removal is
# recorded. This is defence in depth, not a deletion that already happened.
#
# Why the PACCE figure is denied rather than corrected: the underlying respeval
# RSTYPE split is not a reader pair. In PACCE 262 the Local arm has 4,199 rows
# with ZERO response days populated, 943 blank responses and 308 complete
# responses against Central's 7. A "concordance" computed across that split is
# comparing a populated read against a largely empty one.
#
# Why the PRIME replacement is NOT wired in as verified: the Central 47.8% /
# Investigator 49.3% / kappa 0.717 figures come from a tasking brief, not from a
# reproduction against the deposit by this service. They are also PRIME 264, while
# the ETS benchmarks served alongside them come from PRIME 309 — mutually
# exclusive deposits. They are carried as quarantined-pending-reproduction with
# their provenance, and are not presented as validated.
try:
    from ..crc_ets_strata import CONCORDANCE_DENYLIST, read_level_concordance
    _CRC_CONCORDANCE_GUARD_AVAILABLE = True
except Exception:  # pragma: no cover - module or data artifact absent
    CONCORDANCE_DENYLIST = frozenset()
    read_level_concordance = None
    _CRC_CONCORDANCE_GUARD_AVAILABLE = False


def _scrub_denied_concordance(payload: Dict[str, Any]) -> List[str]:
    """
    Remove denied read-level concordance keys from a drug payload, in place.

    Returns the list of dotted key paths removed. Empty list is the expected and
    overwhelmingly common result: the metric is not produced anywhere upstream.
    """
    removed: List[str] = []
    if not CONCORDANCE_DENYLIST:
        return removed

    def _walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key in [k for k in list(node.keys()) if str(k) in CONCORDANCE_DENYLIST]:
                node.pop(key, None)
                removed.append(f"{path}.{key}" if path else str(key))
            for key, val in list(node.items()):
                _walk(val, f"{path}.{key}" if path else str(key))
        elif isinstance(node, list):
            for idx, val in enumerate(node):
                _walk(val, f"{path}[{idx}]")

    _walk(payload, "")
    return removed


def _crc_concordance_provenance(removed_total: int) -> Dict[str, Any]:
    """Provenance stamp for the concordance guard. Not a validation claim."""
    block: Dict[str, Any] = {
        "guard": "READ_LEVEL_CONCORDANCE_DENYLIST",
        "active": _CRC_CONCORDANCE_GUARD_AVAILABLE,
        "denied_keys": sorted(CONCORDANCE_DENYLIST),
        "keys_removed_this_request": removed_total,
        "pacce_64_5_pct_status": "NOT_PRESENT_IN_BACKEND",
        "pacce_64_5_pct_note": (
            "searched api/ for '64.5' and 'PACCE'; zero pre-existing occurrences. "
            "Nothing was deleted. The denylist is a standing guard against future "
            "reintroduction."
        ),
        "prime_264_replacement_status": "QUARANTINED_PENDING_REPRODUCTION",
        "prime_264_replacement_note": (
            "Central 47.81 / Investigator 49.30 / kappa 0.717 originate from a "
            "tasking brief, not from a reproduction against deposit 264 by this "
            "service, and 264 is mutually exclusive with the 309 deposit supplying "
            "the ETS benchmark. Not served as validated."
        ),
    }
    if _CRC_CONCORDANCE_GUARD_AVAILABLE and read_level_concordance is not None:
        try:
            block["disposition"] = read_level_concordance()
        except Exception as e:
            block["disposition_error"] = str(e)
    return block


async def score_drugs_in_panel(
    drug_scorer: DrugScorer,
    panel: List[Dict],
    seq_scores: List,
    pathway_scores: Dict,
    evidence_results: List,
    clinvar_result: Optional,
    insights: Any,
    confidence_config: Dict,
    panel_disease: str,
    request: EfficacyRequest,
    sl_result: Optional[Dict],
    cohort_signals: Optional,
    fast_mode: bool
) -> List[Dict]:
    """
    Score all drugs in panel with gates and lifts.
    
    Args:
        drug_scorer: Drug scorer instance
        panel: Drug panel list
        seq_scores: Sequence scores
        pathway_scores: Pathway scores dict
        evidence_results: Evidence results list
        clinvar_result: ClinVar result
        insights: Insights bundle
        confidence_config: Confidence config
        panel_disease: Panel disease string
        request: Efficacy request
        sl_result: Synthetic lethality result
        cohort_signals: Cohort signals
        fast_mode: Whether fast mode is enabled
        
    Returns:
        List of drug result dicts
    """
    drugs_out = []

    # AOCS Strike 1: when caller opts into core_hrd_weighted_max, discount peripheral
    # Fanconi/ATM/CHEK2 so passenger VUSs cannot hijack patient-level disruption.
    # Research candidate — NOT auto-promoted; failed max-HRR recipe stays hard-masked.
    try:
        from api.services.efficacy_orchestrator.s_feature_core_hrd import (
            apply_core_hrd_weights_to_seq_scores,
            is_core_hrd_s_feature,
        )
        from api.services.sae.constants import S_FEATURE_CORE_HRD_WEIGHTED

        _opts = getattr(request, "options", None) or {}
        _feat = str((_opts.get("s_feature") if isinstance(_opts, dict) else "") or "")
        if is_core_hrd_s_feature(_feat) and seq_scores:
            seq_scores = apply_core_hrd_weights_to_seq_scores(seq_scores)
            logger.info(
                "AOCS_CORE_HRD applied s_feature=%s n_variants=%s (research; not promoted)",
                S_FEATURE_CORE_HRD_WEIGHTED,
                len(seq_scores),
            )
    except Exception as _core_hrd_err:
        logger.warning("AOCS_CORE_HRD weight apply skipped: %s", _core_hrd_err)

    # AOCS OV-PLATINUM-01: stamp honesty in ovarian/platinum context; hard-mask S only
    # for the failed feature recipe (not blanket channel ablation).
    _s_stamp = _aocs_s_quarantine_applies(request, panel_disease)
    _s_hard_mask = _s_stamp and _aocs_failed_feature_hard_mask(request, seq_scores)
    _s_quarantine_block = (
        _aocs_s_quarantine_provenance(hard_masked=_s_hard_mask) if _s_stamp else None
    )
    if _s_stamp:
        logger.info(
            "AOCS_S_QUARANTINE stamp for disease=%r hard_mask=%s "
            "(EXTERNALLY_TESTED_NOT_PROMOTED); efficacy continues on P/E (+ research S if not masked).",
            getattr(request, "disease", None) or panel_disease,
            _s_hard_mask,
        )

    # Read-level concordance denylist: decide ONCE per request, count removals
    # across the whole panel, stamp the outcome on every drug payload.
    _concordance_removed_total = 0
    _concordance_removed_paths: List[str] = []

    # Attach active request context onto drug_scorer for MM-SPE-ML v2 (preserving exact score_drug call signature for test doubles)
    try:
        setattr(drug_scorer, "_active_request", request)
        setattr(drug_scorer, "_active_full_seq_scores", seq_scores)
        setattr(drug_scorer, "_active_full_pathway_scores", pathway_scores)
    except Exception:
        pass

    _matrix_axis_evidence = _build_matrix_axis_evidence_strengths(
        sl_result,
        getattr(request, "mutations", None),
        seq_scores,
    )

    for i, drug in enumerate(panel):
        # Apply ablation mode by masking components
        # Default to SP in fast mode to avoid evidence influence
        ablation = (request.ablation_mode or ("SP" if fast_mode else "SPE")).upper()
        use_S = "S" in ablation
        use_P = "P" in ablation
        use_E = "E" in ablation

        # Feature-scoped hard mask only (failed AOCS recipe / explicit opt-in / blanket env).
        # Default ovarian SPE keeps research S so Therapy Fit still ranks on SPE/PE.
        if _s_hard_mask:
            use_S = False

        # Shallow copies/masks
        masked_seq_scores = seq_scores if use_S else []
        masked_pathway_scores = pathway_scores if use_P else {}
        masked_evidence = (evidence_results[i] if (use_E and i < len(evidence_results)) else None)

        _matrix_ev_strength = None
        _matrix_ev_note = None
        if use_E and _matrix_axis_evidence:
            try:
                from api.services.synthetic_lethality.v3.multimodal.pharmacologic_analyzer import (
                    _DRUG_TO_AXIS,
                )
                from api.services.synthetic_lethality.v3_contract.matrix import matrix_rows_by_axis

                _dn = (drug.get("name") or "").lower()
                _axis = _DRUG_TO_AXIS.get(_dn) or (drug.get("matrix_axis") or "")
                if _axis:
                    _axis = str(_axis).lower().replace(" ", "_")
                if _axis and _axis in _matrix_axis_evidence:
                    _matrix_ev_strength = _matrix_axis_evidence[_axis]
                    _em = sl_result.get("evidence_matrix") or (sl_result.get("provenance") or {}).get("evidence_matrix")
                    _row = matrix_rows_by_axis(_em).get(_axis, {})
                    _tier = _row.get("recommendation_tier") or "unknown"
                    _n_pos = _row.get("n_positive_modalities", "?")
                    _matrix_ev_note = (
                        f"SL evidence_matrix axis={_axis} tier={_tier} n_positive={_n_pos} "
                        f"strength={_matrix_ev_strength:.3f} (LOF-gated primary driver)"
                    )
            except Exception as _me_exc:
                logger.debug("matrix E wiring skipped for %s: %s", drug.get("name"), _me_exc)

        import inspect

        _extra_kwargs: Dict[str, Any] = {}
        try:
            _sig = inspect.signature(drug_scorer.score_drug)
            _params = _sig.parameters
            _accepts_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in _params.values())
            for _k, _v in (
                ("tumor_context", getattr(request, "tumor_context", None)),
                ("all_variants", getattr(request, "mutations", None)),
                ("matrix_evidence_strength", _matrix_ev_strength),
                ("matrix_evidence_note", _matrix_ev_note),
            ):
                if _accepts_varkw or _k in _params:
                    _extra_kwargs[_k] = _v
        except Exception:
            _extra_kwargs = {
                "tumor_context": getattr(request, "tumor_context", None),
                "all_variants": getattr(request, "mutations", None),
                "matrix_evidence_strength": _matrix_ev_strength,
                "matrix_evidence_note": _matrix_ev_note,
            }

        drug_result = await drug_scorer.score_drug(
            drug, masked_seq_scores, masked_pathway_scores,
            masked_evidence, clinvar_result if use_E else None,
            insights, confidence_config, panel_disease,
            include_fda_badges=bool((request.options or {}).get("include_fda_badges", False)),
            sl_result=sl_result,
            **_extra_kwargs,
        )

        # ── Matrix-negative suppression (GAP-04 fix) ──────────────────────────
        # System 2 (SL engine) gates recommended_drugs by the Evidence Matrix.
        # System 1 (efficacy panel) is a static panel that scores drugs regardless
        # of mutation profile. This block enforces the same matrix authority:
        # if the SL engine's evidence_matrix says an axis is Not supported / negative,
        # the drug is DROPPED from the panel entirely — not zeroed and serialized
        # as a ghost payload. The matrix is the sole sovereign over therapy display.
        _matrix_suppressed = False
        if sl_result and isinstance(sl_result, dict):
            _em = (
                sl_result.get("evidence_matrix")
                or (sl_result.get("provenance") or {}).get("evidence_matrix")
            )
            if _em and isinstance(_em, dict) and _em.get("rows"):
                try:
                    from api.services.synthetic_lethality.v3.multimodal.pharmacologic_analyzer import (
                        _DRUG_TO_AXIS,
                    )
                    from api.services.synthetic_lethality.v3_contract.matrix import (
                        matrix_axis_tiers,
                        tier_allows_drug_recommendation,
                    )
                    _drug_name_lower = (drug.get("name") or "").lower()
                    _drug_axis = _DRUG_TO_AXIS.get(_drug_name_lower)
                    if _drug_axis:
                        _axis_tiers = matrix_axis_tiers(_em)
                        _drug_tier = _axis_tiers.get(_drug_axis)
                        if _drug_tier and not tier_allows_drug_recommendation(_drug_tier):
                            logger.debug(
                                "matrix_negative_suppression: dropping %s (axis=%s tier=%s)",
                                drug.get("name"), _drug_axis, _drug_tier,
                            )
                            _matrix_suppressed = True
                except Exception as _sup_exc:
                    logger.debug(
                        "matrix_negative_suppression skipped for %s: %s",
                        drug.get("name"), _sup_exc,
                    )
        if _matrix_suppressed:
            continue  # Drop the drug entirely — do not serialize a ghost payload
        # ── End matrix-negative suppression ───────────────────────────────────
        
        # Apply cohort lifts if enabled
        if cohort_signals:
            original_confidence = drug_result.confidence
            drug_result.confidence = apply_cohort_lifts(
                original_confidence, cohort_signals, drug["name"]
            )
        
        # Apply sporadic cancer gates
        sporadic_gates_provenance = None
        germline_status = getattr(request, 'germline_status', 'unknown')
        tumor_context_data = getattr(request, 'tumor_context', None)
        
        should_apply_sporadic_gates = (
            (tumor_context_data is not None and tumor_context_data) or
            (germline_status and germline_status != "unknown")
        )
        
        if should_apply_sporadic_gates:
            try:
                # Convert TumorContext object to dict if needed
                tumor_context_dict = None
                if tumor_context_data:
                    if hasattr(tumor_context_data, '__dict__'):
                        tumor_context_dict = tumor_context_data.__dict__
                    elif isinstance(tumor_context_data, dict):
                        tumor_context_dict = tumor_context_data
                
                # Derive germline_mutations for gene-aware PARP HRR check & BER/MMR IO hypermutator gates
                req_germline = getattr(request, "germline_mutations", None)
                if req_germline is None and isinstance(getattr(request, "mutations", None), list) and request.mutations:
                    explicit_germline = [
                        m for m in request.mutations
                        if isinstance(m, dict) and str(m.get("origin") or "").strip().lower() == "germline"
                    ]
                    if explicit_germline:
                        req_germline = explicit_germline
                    elif germline_status == "positive" and not any(
                        isinstance(m, dict) and m.get("origin") for m in request.mutations
                    ):
                        # Caller supplied untyped mutations with germline_status="positive": inspect mutation list
                        req_germline = [m for m in request.mutations if isinstance(m, dict)]

                # Apply sporadic gates
                original_efficacy = drug_result.efficacy_score
                original_confidence = drug_result.confidence
                
                adjusted_efficacy, adjusted_confidence, sporadic_rationale = apply_sporadic_gates(
                    drug_name=drug["name"],
                    drug_class=drug.get("class", ""),
                    moa=drug.get("moa", ""),
                    efficacy_score=drug_result.efficacy_score,
                    confidence=drug_result.confidence,
                    germline_status=germline_status,
                    tumor_context=tumor_context_dict,
                    germline_mutations=req_germline,
                    cancer_type=getattr(request, "disease", None),
                )
                
                # Update drug result if gates changed anything
                if adjusted_efficacy != original_efficacy or adjusted_confidence != original_confidence:
                    drug_result.efficacy_score = adjusted_efficacy
                    drug_result.confidence = adjusted_confidence
                
                # Track provenance
                if sporadic_rationale:
                    sporadic_gates_provenance = {
                        "germline_status": germline_status,
                        "level": sporadic_rationale[-1].get("level", "L0") if sporadic_rationale else "L0",
                        "gates_applied": [r["gate"] for r in sporadic_rationale if "gate" in r],
                        "efficacy_delta": adjusted_efficacy - original_efficacy,
                        "confidence_delta": adjusted_confidence - original_confidence,
                        "rationale": sporadic_rationale
                    }
            except Exception as e:
                logger.warning(f"⚠️  Sporadic gates computation failed for {drug['name']}: {e}")
                sporadic_gates_provenance = {"error": str(e)}
        
        # Apply treatment line modulation if enabled
        treatment_line_provenance = None
        if TREATMENT_LINE_AVAILABLE and request.treatment_history:
            try:
                treatment_hist = TreatmentHistory(**request.treatment_history)
                treatment_line_features = compute_treatment_line_features(
                    drug_name=drug["name"],
                    disease=request.disease or "unknown",
                    treatment_history=treatment_hist
                )
                original_confidence = drug_result.confidence
                modulated_confidence, rationale = modulate_confidence_with_treatment_line(
                    base_confidence=original_confidence,
                    treatment_line_features=treatment_line_features
                )
                drug_result.confidence = modulated_confidence
                treatment_line_provenance = {
                    "current_line": treatment_line_features["current_line"],
                    "prior_therapies": treatment_line_features["prior_therapies"],
                    "line_appropriateness": treatment_line_features["line_appropriateness"],
                    "cross_resistance_risk": treatment_line_features["cross_resistance_risk"],
                    "sequencing_fitness": treatment_line_features["sequencing_fitness"],
                    "nccn_category": treatment_line_features["nccn_category"],
                    "confidence_penalty": original_confidence - modulated_confidence,
                    "rationale": rationale
                }
            except Exception as e:
                logger.warning(f"⚠️  Treatment line computation failed for {drug['name']}: {e}")
                treatment_line_provenance = {"error": str(e)}
        
        # Convert to dict and add provenance
        drug_dict = drug_result.__dict__

        # -----------------------------------------------------------------
        # Feasibility Gate (RUO) — DEPRECATED: Agent 2's evidence_artifacts
        # injection ran AFTER the orchestrator call, wasting compute on
        # structurally impossible drugs. Now using feasibility_gate.py which
        # runs gate-first in therapy_fit/scoring.py.
        #
        # This block surfaces the evidence manifest + RUO flags from the
        # canonical therapy_fit candidates panel for /api/efficacy/predict
        # compatibility. The actual quarantine logic lives in scoring.py.
        # -----------------------------------------------------------------
        try:
            from api.services.therapy_fit.feasibility_gate import compute_feasibility

            # Check if this drug has feasibility data from the panel
            feasibility_data = drug.get("feasibility_gate")
            if feasibility_data:
                feasibility_result = compute_feasibility(drug)
                drug_dict["feasibility_result"] = feasibility_result

                # Surface evidence manifest and RUO flags
                if drug.get("evidence_manifest"):
                    drug_dict["evidence_manifest"] = drug["evidence_manifest"]
                if drug.get("ruo_reasons"):
                    drug_dict["ruo_reasons"] = drug["ruo_reasons"]

                # Quarantine: if feasibility FAILS, cap confidence and suppress efficacy
                if feasibility_result.get("verdict") == "FAIL_EXPOSURE_MISMATCH":
                    try:
                        drug_dict["confidence"] = min(float(drug_dict.get("confidence") or 0.0), 0.15)
                    except Exception:
                        drug_dict["confidence"] = 0.0
                    drug_dict["efficacy_score"] = 0.0
        except Exception as e:
            logger.debug(f"feasibility_gate check skipped: {e}")

        if treatment_line_provenance:
            drug_dict["treatment_line_provenance"] = treatment_line_provenance
        if sporadic_gates_provenance:
            drug_dict["sporadic_gates_provenance"] = sporadic_gates_provenance
        # AOCS OV-PLATINUM-01 S quarantine provenance (additive; RUO, not a claim)
        if _s_quarantine_block is not None:
            drug_dict["s_quarantine"] = _s_quarantine_block

        # Read-level concordance denylist. Strips any denied concordance key that
        # reached this payload from an upstream source, before serialization.
        _removed = _scrub_denied_concordance(drug_dict)
        if _removed:
            _concordance_removed_total += len(_removed)
            _concordance_removed_paths.extend(f"{drug.get('name')}:{p}" for p in _removed)
            logger.warning(
                "READ_LEVEL_CONCORDANCE_DENYLIST stripped %d denied key(s) from drug %r: %s",
                len(_removed), drug.get("name"), _removed,
            )

        drugs_out.append(drug_dict)

    # Stamp the concordance guard outcome on every payload (once-per-request value).
    _concordance_block = _crc_concordance_provenance(_concordance_removed_total)
    if _concordance_removed_paths:
        _concordance_block["removed_paths"] = _concordance_removed_paths
    for _d in drugs_out:
        _d["read_level_concordance_guard"] = _concordance_block

    # Sort by confidence
    drugs_out.sort(key=lambda d: d["confidence"], reverse=True)
    
    return drugs_out
