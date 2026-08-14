"""
Ayesha Therapy Fit Router - Multi-Level Analysis
Modularized Jan 2026.
"""
from fastapi import APIRouter, HTTPException, Query, Body
from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional
from datetime import datetime
import logging
import time

from api.services.ayesha_fit.builder import build_profile_for_level, determine_required_tests
from api.services.ayesha_fit.service import run_therapy_fit_analysis, _run_sl_bundle
from api.services.ayesha_fit.scenarios import L2_SCENARIOS, L3_SCENARIOS, BASELINE_EXPR
from api.services.ayesha_fit.validation import validate_demo_scenarios, validate_scenario
from api.services.ayesha_fit.utils import _infer_effective_assembly
from api.services.ayesha_fit.precompute import compute_all_previews_async

# These imports are deferred to request-time to prevent boot failures from
# silencing the router in main.py's try/except block (Python 3.13 compat).
_TargetedTherapyService = None
_TargetedBriefV1 = None
_CandidateQuery = None
_KillChainPolicy = None
_normalize_ca125_series = None
_rss_service = None
_io_risk_benefit_gate = None
_io_profile_card = None
_io_pathway_safety = None
_spe_score_patient = None
_SPEContext = None

def _attach_kill_chain_fields(
    resistance_gate: Dict[str, Any],
    *,
    kc_state: str,
    kc_score: float,
    kc_is_default: bool,
    ca125_points: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Attach Kill Chain fields in a frontend-safe way.

    Semantics note: kill_chain_score is a *safety score* where 1.0 == safest.
    The semantics marker is required for FE to avoid polarity inversions.
    """
    resistance_gate["resistance_risk_policy_ran"] = True
    resistance_gate["resistance_risk_conclusion_is_default"] = kc_is_default
    resistance_gate["kill_chain_state"] = kc_state
    resistance_gate["kill_chain_score"] = round(float(kc_score), 4)
    resistance_gate["kill_chain_score_semantics"] = "safety_score_1_is_safe"
    resistance_gate["ca125_history"] = ca125_points
    return resistance_gate

def _lazy_load_services():
    """Lazy-load heavy service imports at first request, not at module import time."""
    global _TargetedTherapyService, _TargetedBriefV1, _CandidateQuery
    global _KillChainPolicy, _normalize_ca125_series, _rss_service
    global _io_risk_benefit_gate, _io_profile_card, _io_pathway_safety
    global _spe_score_patient, _SPEContext
    if _TargetedTherapyService is None:
        try:
            from api.services.therapy_fit.service import TargetedTherapyService as _T
            _TargetedTherapyService = _T
        except Exception as e:
            logger.warning(f"TargetedTherapyService not available: {e}")
    if _KillChainPolicy is None:
        try:
            from api.services.kill_chain_policy import KillChainPolicy as _K
            _KillChainPolicy = _K
        except Exception as e:
            logger.warning(f"KillChainPolicy not available: {e}")
    if _normalize_ca125_series is None:
        try:
            from api.services.ca125_normalizer import normalize_ca125_series as _N
            _normalize_ca125_series = _N
        except Exception as e:
            logger.warning(f"ca125_normalizer not available: {e}")
    if _rss_service is None:
        try:
            from api.services.rss_service import rss_service as _R
            _rss_service = _R
        except Exception as e:
            logger.warning(f"rss_service not available: {e}")
    if _io_risk_benefit_gate is None:
        try:
            from api.services.io_engine.io_risk_benefit_gate import evaluate_io_risk_benefit as _IO_RBG
            _io_risk_benefit_gate = _IO_RBG
        except Exception as e:
            logger.warning(f"IO risk_benefit_gate not available: {e}")
    if _io_profile_card is None:
        try:
            from api.services.io_engine.profile_card import generate_io_profile_card as _IO_PC
            _io_profile_card = _IO_PC
        except Exception as e:
            logger.warning(f"IO profile_card not available: {e}")
    if _io_pathway_safety is None:
        try:
            from api.services.efficacy_orchestrator.io_pathway_safety import (
                compute_io_pathway_confidence as _IO_PS,
            )
            _io_pathway_safety = _IO_PS
        except Exception as e:
            logger.warning(f"IO pathway_safety not available: {e}")
    if _spe_score_patient is None:
        try:
            from api.services.spe_engine.scorer import score_patient as _SPE_SP
            from api.services.io_engine.io_risk_benefit_gate import SPEContext as _SPE_CTX
            _spe_score_patient = _SPE_SP
            _SPEContext = _SPE_CTX
        except Exception as e:
            logger.warning(f"SPE engine not available: {e}")



class BundleRequest(BaseModel):
    """Optional request body for /bundle — used to inject patient-supplied data."""
    # CA-125 serial history from the data entry panel
    # Format: [{"value": float, "date": "YYYY-MM-DD", "cycle"?: str, "note"?: str}]
    ca125_history: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Serial CA-125 readings from the patient data entry panel.",
    )
    # HRD event history (optional — enables 2-of-3 kill chain trigger)
    # Format: [{"hrd_score": float, "repair_capacity": float, "date": "YYYY-MM-DD"}]
    hrd_history: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Serial HRD events for 2-of-3 kill chain trigger.",
    )
    # Baseline date anchor for ca125 series using {day, value} format
    ca125_baseline_date: Optional[str] = Field(
        default=None,
        description="ISO date used as day=0 anchor when ca125_history uses {day, value} format.",
    )
    # Replication Stress Score inputs from NGS panel
    # Used to compute rss axis value (8th axis) for trial ranking
    # Source: Konstantinopoulos 2021, PMID 34552099
    # Keys mirror RSSService.compute_rss() parameters:
    #   ccne1_copy_number, rb1_loss, cdkn2a_deleted, cdkn2b_deleted,
    #   myc_amplified, mycl1_amplified, kras_amplified, erbb2_amplified, nf1_loss
    rss_inputs: Optional[Dict[str, Any]] = Field(
        default=None,
        description="NGS alteration flags for RSS (8th vector axis) computation.",
    )
    # Replication Stress features for SL engine (RSFeatureSet schema)
    # Keys: ccne1_amplified, myc_amplified, arid1a_lof, tp53_lof, mbd4_lof,
    # msi_h, high_ploidy, tmb (optional), ploidy_score (optional)
    rs_features: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Replication Stress feature flags for SL engine tier modulation. "
            "Schema matches RSFeatureSet: ccne1_amplified, myc_amplified, arid1a_lof, "
            "tp53_lof, mbd4_lof, msi_h, high_ploidy. Used to promote ATR/WEE1 and "
            "PKMYT1 axes from Mechanistic to Strong when RS is high."
        ),
    )
    # ── Kill Chain Signal Inputs (Sprint 6 — Phase 6 Plumbing) ───────────
    # ctDNA / MRD monitoring data from liquid biopsy (Guardant360, etc.)
    ctdna_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="ctDNA detection: {detected: bool, tier: HIGH|LOW, trend: rising|stable|falling}",
    )
    # Somatic variant genes from NGS panel (Foundation/Tempus report)
    variant_genes: Optional[List[Dict[str, str]]] = Field(
        default=None,
        description="List of {gene: str, variant_type: str} from NGS report.",
    )
    # SLFN11 promoter methylation β value (0-1), from HM450K/EPIC array
    slfn11_methylation_beta: Optional[float] = Field(
        default=None,
        description="SLFN11 methylation β (0-1). >0.5 = silenced.",
    )
    # Gene expression log2FC values (from RNA-seq or expression panel)
    expression_data: Optional[Dict[str, float]] = Field(
        default=None,
        description="Gene expression log2FC values: {SLC31A1: float, ...}",
    )
    # ── Expression contract metadata (RNASEQ-P0-001) ─────────────────────────
    # Required for SPE/IO consumers to validate units before use.
    # If expression_data is provided without these fields, consumers will emit
    # PRESENT_UNUSABLE_UNITS rather than silently consuming mismatched data.
    expression_units: Optional[str] = Field(
        default=None,
        description=(
            "Units of expression_data values. "
            "Accepted: 'LOG2FC' (log2 fold-change vs reference), "
            "'TPM' (transcripts per million), "
            "'LOG2_TPM_PLUS1' (log2(TPM+1)), "
            "'COUNTS' (raw read counts). "
            "SPE/IO consumers require LOG2_TPM_PLUS1 or TPM. "
            "Kill-chain single-gene hooks (SLC31A1) accept LOG2FC."
        ),
    )
    expression_transform: Optional[str] = Field(
        default=None,
        description=(
            "Transform applied to expression values. "
            "Accepted: 'raw', 'log2p1', 'zscore'. "
            "Defaults to 'raw' if omitted."
        ),
    )
    # NRF2 pathway activation flag (from CNA or expression analysis)
    nrf2_pathway_active: Optional[bool] = Field(
        default=None,
        description="True if KEAP1/CUL3/RBX1 CN loss or NRF2 target overexpression detected.",
    )
    # Serial repair capacity observations (from functional assay or SAE)
    repair_capacity_history: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Serial repair capacity: [{value: float, date: str}]",
    )

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ayesha/therapy-fit", tags=["ayesha"])

# ---------------------------------------------------------------------------
# Canonical endpoint map (backend source of truth)
# ---------------------------------------------------------------------------
# Therapy-Fit (Tests page data):
# - Canonical: GET  /api/ayesha/therapy-fit/scenarios
# - Canonical: POST /api/ayesha/therapy-fit/analyze
#
# Compatibility notes:
# - /bundle is a richer, structured superset used by the Tests page hook.
# - Keep contracts additive: never encode unknown as 0.0 (use null + *_meta).

# Canonical 7-axis naming for pathway scores (lowercase for UI stability).
# Non-breaking contract policy:
# - We NEVER delete upstream keys.
# - We MAY add normalized aliases (these seven keys) to reduce frontend special-casing.
# - We DO NOT encode "unknown" as 0.0 (ambiguous with true low). Use null + meta.
_CANONICAL_AXIS_KEYS: List[str] = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]

_PATHWAY_SCORES_NORMALIZATION_VERSION = "v1-null-defaults"

def _normalize_pathway_scores_with_meta(scores: Any) -> Dict[str, Any]:
    """
    Return a dict with:
    - pathway_scores: dict that includes the eight canonical axis keys
      (values are float in [0,1] when known, else null)
    - pathway_scores_meta: machine-readable coverage/provenance

    This is intentionally conservative:
    - If upstream provides values under variant keys (DDR/ddr/IO/io/Efflux/efflux),
      we map them into lowercase canonical keys.
    - We keep all original keys.
    - If a value is missing or non-numeric, we set canonical key to null and record it in meta.
    """
    if not isinstance(scores, dict):
        upstream: Dict[str, Any] = {}
    else:
        upstream = dict(scores)

    upstream_keys_present = sorted([str(k) for k in upstream.keys()])
    defaulted_keys: List[str] = []

    def _pick(*candidates: str) -> Optional[float]:
        for k in candidates:
            if k in upstream:
                try:
                    v = upstream.get(k)
                    if v is None:
                        return None
                    return float(v)
                except Exception:
                    return None
        return None

    def _validate01(v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        try:
            vv = float(v)
            # These pathway scores are expected to be 0–1 when known.
            # Do NOT clamp (clamping re-encodes "unknown" sentinels like -1.0 as real signal).
            return vv if (0.0 <= vv <= 1.0) else None
        except Exception:
            return None

    # Start from upstream (preserve keys), then overlay canonical keys.
    out_scores: Dict[str, Any] = dict(upstream)
    canonical_map: Dict[str, Optional[float]] = {
        "ddr": _validate01(_pick("ddr", "DDR")),
        "mapk": _validate01(_pick("mapk", "MAPK")),
        "pi3k": _validate01(_pick("pi3k", "PI3K", "Pi3k")),
        "vegf": _validate01(_pick("vegf", "VEGF")),
        "her2": _validate01(_pick("her2", "HER2")),
        "io": _validate01(_pick("io", "IO")),
        "efflux": _validate01(_pick("efflux", "Efflux", "EFFLUX")),
        "rss": _validate01(_pick("rss", "RSS")),
    }

    for k in _CANONICAL_AXIS_KEYS:
        v = canonical_map.get(k, None)
        out_scores[k] = v
        if v is None:
            defaulted_keys.append(k)

    meta = {
        "normalized": True,
        "defaulted": bool(defaulted_keys),
        "defaulted_keys": defaulted_keys,
        "upstream_keys_present": upstream_keys_present,
        "normalization_version": _PATHWAY_SCORES_NORMALIZATION_VERSION,
    }

    return {"pathway_scores": out_scores, "pathway_scores_meta": meta}

@router.post("/targeted-brief")
async def generate_targeted_brief(query: dict):
    """
    Generate a hardened V1 Targeted Therapy Brief.
    Uses: WIWFM (Impact), SafetyService (Tox), MoA Trials (Access), ResearchIntel (Evidence).
    Strict Doctrine Compliance.
    """
    _lazy_load_services()
    if _TargetedTherapyService is None:
        raise HTTPException(status_code=503, detail="TargetedTherapyService not available")
    from api.schemas.ayesha_target import CandidateQuery
    parsed = CandidateQuery(**query)
    service = _TargetedTherapyService()
    brief = await service.generate_brief(parsed)
    return brief

@router.post("/bundle")
async def ayesha_analysis_bundle(
    level: Optional[str] = Query("all", description="Level to analyze: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
    include_synthetic_lethality: bool = Query(True, description="Include SL panel"),
    ctdna_status_override: Optional[str] = Query(None, description="Force ctDNA status (e.g. RISING) for validation"),
    efficacy_mode: Optional[str] = Query(
        "fast",
        description="Efficacy compute mode: 'fast' (default) or 'comprehensive' (citations enabled, fast=false).",
    ),
    body: BundleRequest = Body(default=BundleRequest()),
):
    """Canonical end-to-end bundle for Ayesha Therapy Fit."""
    _lazy_load_services()
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid level: {level}")

    mode = str(efficacy_mode or "fast").strip().lower()
    if mode not in ("fast", "comprehensive"):
        raise HTTPException(status_code=400, detail=f"Invalid efficacy_mode: {efficacy_mode}")
    efficacy_options_override: Dict[str, Any] = {}
    if mode == "comprehensive":
        efficacy_options_override = {"fast": False, "include_evidence": True, "include_insights": True}

    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]
    out = {}

    for lk in levels:
        try:
            profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
            
            # Validation Hook: Override ctDNA status if requested
            if ctdna_status_override and profile.get("tumor_context"):
                profile["tumor_context"]["ctdna_status"] = ctdna_status_override
                

            # ── RNASEQ-P0-001: Wire expression_data into canonical profile keys ──
            # Single wiring point. SPE, IO profile card, and completeness all read
            # from profile["expression_data"] and profile["tumor_context"]["expression"].
            # Kill-chain SLC31A1 hook reads body.expression_data directly (preserved).
            _expression_contract = None
            if body and body.expression_data:
                _units = (body.expression_units or "").upper().strip() or None
                _transform = (body.expression_transform or "raw").lower().strip()
                _SPE_IO_COMPATIBLE_UNITS = {"TPM", "LOG2_TPM_PLUS1"}
                _units_ok_for_spe_io = _units in _SPE_IO_COMPATIBLE_UNITS if _units else False
                # Wire into profile regardless of units — consumers gate themselves
                profile["expression_data"] = body.expression_data
                profile["expression_units"] = _units
                profile["expression_transform"] = _transform
                if profile.get("tumor_context") is not None:
                    profile["tumor_context"]["expression"] = body.expression_data
                    profile["tumor_context"]["expression_units"] = _units
                # Build contract marker for response
                if _units is None:
                    _expr_status = "PRESENT_UNITS_UNKNOWN"
                elif _units_ok_for_spe_io:
                    _expr_status = "OK"
                else:
                    _expr_status = "PRESENT_UNUSABLE_UNITS"
                _expression_contract = {
                    "status": _expr_status,
                    "units": _units,
                    "transform": _transform,
                    "gene_count": len(body.expression_data),
                    "intended_consumers": ["kill_chain_slc31a1"],
                    "spe_io_eligible": _units_ok_for_spe_io,
                    "note": (
                        "SPE and IO profile card require TPM or LOG2_TPM_PLUS1. "
                        "Kill-chain single-gene hooks (SLC31A1) accept LOG2FC. "
                        "Provide expression_units to enable SPE/IO consumers."
                    ) if not _units_ok_for_spe_io else (
                        "Expression wired into SPE and IO profile card consumers."
                    ),
                }
                logger.info(
                    f"[Bundle/Expression] status={_expr_status} units={_units} "
                    f"transform={_transform} genes={len(body.expression_data)}"
                )
            efficacy = await run_therapy_fit_analysis(
                profile,
                lk.upper(),
                is_preview=(lk != "l1"),
                efficacy_options_override=efficacy_options_override,
            )
            
            sl_payload = None
            if include_synthetic_lethality:
                try:
                    sl_payload = await _run_sl_bundle(
                        profile,
                        include_explanations=False,
                        rs_features=(body.rs_features if body else None),
                    )
                except Exception as e:
                    sl_payload = {"error": str(e), "provenance": {"status": "failed"}}

            # ARSENAL: Resistance Gate — calls Prophet on profile's sae_features
            # RES-OV-P0-001: pass ca125_history so Prophet receives timing context
            _ca125_for_gate = (body.ca125_history or []) if body else []
            resistance_gate = await _compute_resistance_gate(profile, ca125_history=_ca125_for_gate)

            # ── Kill Chain: build from body.ca125_history when present ──────────
            # Guardrail: follows exact pattern from ayesha_trials/routes.py:260-293
            # — only L1 runs kill chain (others are previews)
            if lk == "l1" and body and body.ca125_history:
                _raw_series = body.ca125_history or []
                _normalised = (_normalize_ca125_series(
                    _raw_series,
                    baseline_date=body.ca125_baseline_date or "2024-01-01",
                ) if _normalize_ca125_series else []) if _raw_series else []
                if _normalised:
                    kill_chain = _KillChainPolicy(patient_id="AK") if _KillChainPolicy else None
                    if not kill_chain:
                        logger.warning("[Bundle/KillChain] KillChainPolicy not available, skipping")
                    if kill_chain:
                        for _pt in _normalised:
                            kill_chain.add_ca125(value=_pt["value"], date=_pt["date"])

                        for _hrd in (body.hrd_history or []):
                            if not isinstance(_hrd, dict):
                                continue
                            try:
                                kill_chain.add_hrd_event(
                                    hrd_score=float(_hrd["hrd_score"]),
                                    repair_capacity=float(_hrd["repair_capacity"]),
                                    date=str(_hrd["date"])[:10],
                                )
                            except (KeyError, TypeError, ValueError) as _e:
                                logger.warning(f"[Bundle/KillChain] hrd_history item skipped: {_e}")

                        # ── SLFN11: patient methylation β OR population prior ──
                        if body.slfn11_methylation_beta is not None:
                            kill_chain.set_slfn11_prior(
                                methylation_beta=body.slfn11_methylation_beta,
                            )
                        else:
                            # Auto-apply 33.6% population prior for all OV patients
                            # Source: GSE65820 cg18608055
                            kill_chain.set_slfn11_prior(use_population_prior=True)

                        # ── ctDNA / MRD signal ──
                        if body.ctdna_data and isinstance(body.ctdna_data, dict):
                            kill_chain.add_ctdna_signal(
                                detected=body.ctdna_data.get("detected", False),
                                tier=str(body.ctdna_data.get("tier", "LOW")),
                                trend=str(body.ctdna_data.get("trend", "stable")),
                            )

                        # ── Variant genes → resistance classification ──
                        if body.variant_genes:
                            _rc = kill_chain.get_resistance_class(body.variant_genes)
                            if _rc != "UNKNOWN":
                                logger.info(f"[Bundle/KillChain] resistance_class={_rc}")

                        # ── NRF2 pathway activation ──
                        if body.nrf2_pathway_active is not None:
                            kill_chain.add_nrf2_signal(triggered=body.nrf2_pathway_active)

                        # ── SLC31A1 expression (drug uptake loss) ──
                        if body.expression_data and "SLC31A1" in body.expression_data:
                            try:
                                kill_chain.add_slc31a1_signal(
                                    log2fc=float(body.expression_data["SLC31A1"]),
                                )
                            except (TypeError, ValueError) as _e:
                                logger.warning(f"[Bundle/KillChain] SLC31A1 expression skipped: {_e}")

                        # ── Repair capacity history ──
                        for _rc_entry in (body.repair_capacity_history or []):
                            if not isinstance(_rc_entry, dict):
                                continue
                            try:
                                kill_chain.add_repair_shift(
                                    repair_capacity=float(_rc_entry["value"]),
                                    date=str(_rc_entry["date"])[:10],
                                )
                            except (KeyError, TypeError, ValueError) as _e:
                                logger.warning(f"[Bundle/KillChain] repair_capacity item skipped: {_e}")

                        _kc_state = kill_chain.state.value
                        _kc_score, _kc_is_default, _ = kill_chain.get_resistance_risk_score()
                        logger.info(
                            f"[Bundle/KillChain] attached — "
                            f"ca125_points={len(_normalised)} "
                            f"state={_kc_state} "
                            f"conclusion_is_default={_kc_is_default}"
                        )
                        # Merge kill chain fields into resistance_gate
                        # (frontend KillChainStatusWidget reads these keys)
                        _attach_kill_chain_fields(
                            resistance_gate,
                            kc_state=_kc_state,
                            kc_score=_kc_score,
                            kc_is_default=_kc_is_default,
                            ca125_points=[{"value": pt["value"], "date": pt["date"]} for pt in _normalised],
                        )
                else:
                    # Series normalised to empty — mark as awaiting
                    resistance_gate.setdefault("resistance_risk_policy_ran", False)
                    resistance_gate.setdefault("kill_chain_state", "awaiting")

            else:
                # No ca125_history provided — widget shows awaiting state
                resistance_gate.setdefault("resistance_risk_policy_ran", False)
                resistance_gate.setdefault("kill_chain_state", "awaiting")

            # ── RSS Axis: compute from rss_inputs if provided ──────────────
            # Only runs when the frontend sends NGS alteration data.
            # Injects rss float into profile.sae_mechanism_vector so that
            # any downstream trial scoring (mechanism_fit) uses the 8th axis.
            _rss_result = None
            if body and body.rss_inputs:
                try:
                    _rss_result = _rss_service.compute_rss(**body.rss_inputs) if _rss_service else None
                    if _rss_result.rss is not None:
                        # Inject into mechanism vector
                        mech_vec = profile.get("sae_mechanism_vector") or {}
                        mech_vec["rss"] = _rss_result.rss
                        profile["sae_mechanism_vector"] = mech_vec
                        logger.info(
                            f"[Bundle/RSS] rss={_rss_result.rss} rs_high={_rss_result.rs_high} "
                            f"triggers={_rss_result.triggers}"
                        )
                except TypeError as _e:
                    logger.warning(f"[Bundle/RSS] compute_rss failed (bad inputs): {_e}")

            # ── IO Harm Prevention: compute gate decision for L1 ──────────
            _io_harm_data = None
            if lk == "l1":
                try:
                    _io_harm_data = _compute_io_harm_prevention(profile, efficacy)
                    if _io_harm_data:
                        logger.info(
                            f"[Bundle/IO] decision={_io_harm_data.get('decision_result', {}).get('decision', 'N/A')}"
                        )
                except Exception as _io_e:
                    logger.warning(f"[Bundle/IO] io_harm_prevention failed: {_io_e}")

            # REAL TWIN: Apply resistance modifier to drug scores
            raw_drugs = efficacy.get("drugs", [])
            drugs_with_fit = _apply_therapy_fit_adjustment(raw_drugs, resistance_gate)

            # ── v3: SL → Therapy Bridge (additive only) ───────────────────────
            sl_bridge_payload = None
            if include_synthetic_lethality and isinstance(sl_payload, dict) and not sl_payload.get("error"):
                try:
                    from api.services.sl_therapy_bridge.bridge import SLTherapyBridge

                    bridge = SLTherapyBridge()
                    sl_bridge_payload = bridge.compute(
                        sl_bundle=sl_payload,
                        ranked_drugs=drugs_with_fit,
                        profile=profile,
                    )
                except Exception as e:
                    sl_bridge_payload = {"error": str(e), "bridge_version": "v3.0"}

            mutations_used = efficacy.get("mutations_used") or []
            tumor_context_used = efficacy.get("tumor_context_used") or {}
            
            _level_out = {
                "is_preview": bool(lk != "l1"),
                "effective_assembly": _infer_effective_assembly(profile, mutations_used, tumor_context_used),
                "inputs_used": {"mutations": mutations_used, "tumor_context": tumor_context_used},
                "efficacy": {
                    "drugs": drugs_with_fit,
                    **_normalize_pathway_scores_with_meta(efficacy.get("pathway_scores", {})),
                    "provenance": efficacy.get("provenance", {}),
                    # TF2-SLOP-001: honesty labels surfaced in bundle response
                    "honesty": efficacy.get("honesty"),
                },
                "resistance_gate": resistance_gate,
                "synthetic_lethality": sl_payload,
                "sl_therapy_bridge": sl_bridge_payload,
                "completeness": efficacy.get("completeness"),
                # RNASEQ-P0-001: explicit expression contract in every response
                "expression_contract": _expression_contract,
                "rss": {
                    "rss": _rss_result.rss if _rss_result else None,
                    "rs_high": _rss_result.rs_high if _rss_result else None,
                    "confidence": _rss_result.confidence if _rss_result else "NONE",
                    "triggers": _rss_result.triggers if _rss_result else [],
                } if lk == "l1" else None,
            }
            # Attach IO Harm Prevention if computed
            if _io_harm_data is not None:
                _level_out["io_harm_prevention"] = _io_harm_data
            out[lk.upper()] = _level_out
        except Exception as e:
            logger.error(f"Bundle level {lk} failed: {e}")
            continue

    # Adapter: Expose L1 context at top level for legacy frontend compatibility
    l1_data = out.get("L1", {})
    patient_context = l1_data.get("inputs_used", {}).get("tumor_context", {})
    # Ensure completeness is in patient_context if missing (it should be there from builder)
    if "completeness_score" not in patient_context:
         comp_obj = l1_data.get("completeness")
         if comp_obj:
             patient_context["completeness_score"] = comp_obj.get("completeness_score")

    # ZETA-CORE v4 (ADDITIVE): attach the universal tumor-marker kinetics contract.
    # `contract_version` is deliberately left at "v2.0" — the bundle envelope is
    # unchanged. The kinetics block carries its own independent version.
    from api.services.tumor_marker_kinetics.models import (
        TUMOR_MARKER_KINETICS_CONTRACT_VERSION as _TMK_VERSION,
    )
    from api.services.tumor_marker_kinetics.serializer import (
        serialize_axis_contract as _tmk_serialize_axis_contract,
    )

    return {
        "contract_version": "v2.0",
        "tumor_marker_kinetics": _tmk_serialize_axis_contract(),
        "tumor_marker_kinetics_contract_version": _TMK_VERSION,
        "patient_id": "AK",
        "requested_levels": [k.upper() for k in levels],
        "generated_at": datetime.now().isoformat(),
        "levels": out,
        "tests_needed": determine_required_tests(build_profile_for_level("l1")),
        # Legacy/Top-Level Fields
        "patient_context": patient_context,
        "synthetic_lethality": l1_data.get("synthetic_lethality"),
        # sl_status honesty field — based on the include_synthetic_lethality flag,
        # not just whether the field is null. States:
        #   computed   → SL was requested and returned data without error
        #   deferred   → include_synthetic_lethality=False (first-paint lite call)
        #   error      → SL was requested but _run_sl_bundle raised or returned error
        #   unavailable → SL was requested but returned no data (DepMap unavailable etc.)
        "sl_status": (
            "deferred" if not include_synthetic_lethality
            else "error" if isinstance(l1_data.get("synthetic_lethality"), dict) and l1_data["synthetic_lethality"].get("error")
            else "computed" if l1_data.get("synthetic_lethality")
            else "unavailable"
        ),
    }


@router.post("/analyze")
async def ayesha_therapy_fit_analyze(
    level: Optional[str] = Query("all", description="Level to analyze: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
    ctdna_status_override: Optional[str] = Query(None, description="Force ctDNA status (e.g. RISING) for validation"),
    efficacy_mode: Optional[str] = Query(
        "comprehensive",
        description="Efficacy compute mode: 'fast' or 'comprehensive' (citations enabled, fast=false).",
    ),
):
    """
    Ayesha MVP contract endpoint.

    Definition of Done contract:
    - POST /api/ayesha/therapy-fit/analyze?level=all returns L1/L2/L3
    - Each level has drugs length >= 3
    - Top-3 is deterministic ordering: first 3 in `drugs`
    """
    bundle = await ayesha_analysis_bundle(
        level=level,
        scenario_id=scenario_id,
        l3_scenario_id=l3_scenario_id,
        include_synthetic_lethality=False,
        ctdna_status_override=ctdna_status_override,
        efficacy_mode=efficacy_mode,
        body=BundleRequest(),  # Explicit default — Body() descriptor doesn't resolve when called as Python fn
    )

    levels_obj = bundle.get("levels") or {}
    requested = bundle.get("requested_levels") or []
    out: Dict[str, Any] = {}

    for lk in requested:
        level_payload = levels_obj.get(lk) or {}
        efficacy = (level_payload.get("efficacy") or {}) if isinstance(level_payload, dict) else {}
        drugs = efficacy.get("drugs") or []
        if not isinstance(drugs, list):
            drugs = []

        # Acceptance criterion: drugs length >= 3 per returned level.
        # If not met, still return available data (pathway_scores, inputs_used)
        # with a warning — the Tests page doesn't use drugs at all.
        contract_warning = None
        if len(drugs) < 3:
            contract_warning = f"expected >=3 drugs, got {len(drugs)}"

        ts_now = datetime.now().isoformat()
        out[lk] = {
            "analysis_date": ts_now,       # Canonical snake_case (new)
            "analysisdate": ts_now,        # Legacy alias (backward compat)
            "drugs": drugs,
            **_normalize_pathway_scores_with_meta(efficacy.get("pathway_scores", {})),
            "inputs_used": level_payload.get("inputs_used", {}),
            "provenance": efficacy.get("provenance", {}),
            "completeness": level_payload.get("completeness", {}),
        }
        if contract_warning:
            out[lk]["contract_warning"] = contract_warning

    # Return top-level L1/L2/L3 keys (no indirection), per acceptance wording.
    return out


def _norm_drug_name(name: str) -> str:
    return "".join(ch.lower() for ch in (name or "").strip() if ch.isalnum())

def _norm_label_status(value: Any) -> str:
    """
    Normalize label_status to the only allowed enum values.
    This is a display tag only (RUO framing) and must never be inferred by the UI.
    """
    allowed = {"ON_LABEL", "OFF_LABEL", "UNKNOWN"}
    v = str(value or "UNKNOWN").strip().upper()
    return v if v in allowed else "UNKNOWN"


@router.get("/drug/{drugname}")
async def ayesha_therapy_fit_drug_query(
    drugname: str,
    level: Optional[str] = Query("all", description="Level to evaluate against: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
    ctdna_status_override: Optional[str] = Query(None, description="Force ctDNA status (e.g. RISING) for validation"),
    efficacy_mode: Optional[str] = Query(
        "comprehensive",
        description="Efficacy: 'fast' (no PubMed) or 'comprehensive' (literature / citations). Drug detail defaults to comprehensive.",
    ),
):
    """
    Strict "is drug X a fit?" endpoint.

    Contract:
    - GET /api/ayesha/therapy-fit/drug/{drugname}?level=all returns per-level objects with `found` boolean
    - If found=false, UI must say: "not evaluated / not in panel" (and never speculate)
    """
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid level: {level}")

    mode = str(efficacy_mode or "comprehensive").strip().lower()
    if mode not in ("fast", "comprehensive"):
        raise HTTPException(status_code=400, detail=f"Invalid efficacy_mode: {efficacy_mode}")
    efficacy_options_override: Dict[str, Any] = {}
    if mode == "comprehensive":
        efficacy_options_override = {"fast": False, "include_evidence": True, "include_insights": True}

    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]
    query_norm = _norm_drug_name(drugname)
    out: Dict[str, Any] = {"drug_query": drugname}

    for lk in levels:
        profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
        if ctdna_status_override and profile.get("tumor_context"):
            profile["tumor_context"]["ctdna_status"] = ctdna_status_override

        efficacy = await run_therapy_fit_analysis(
            profile,
            lk.upper(),
            is_preview=(lk != "l1"),
            efficacy_options_override=efficacy_options_override if efficacy_options_override else None,
        )
        drugs = efficacy.get("drugs") or []
        if not isinstance(drugs, list):
            drugs = []

        match = None
        for d in drugs:
            if not isinstance(d, dict):
                continue
            cand_name = d.get("name") or d.get("drug") or ""
            if _norm_drug_name(cand_name) == query_norm:
                match = d
                break

        if match is None:
            out[lk.upper()] = {
                "found": False,
                "message": "not found in drug panel",
            }
        else:
            if isinstance(match, dict):
                match["label_status"] = _norm_label_status(match.get("label_status"))
            out[lk.upper()] = {
                "found": True,
                "drug": match,
            }

    return out


@router.get("/panel_catalog")
async def ayesha_therapy_fit_panel_catalog(
    level: Optional[str] = Query("all", description="Level to dump: 'l1', 'l2', 'l3', or 'all'"),
    scenario_id: Optional[str] = Query(None, description="L2 scenario ID"),
    l3_scenario_id: Optional[str] = Query(None, description="L3 scenario ID"),
):
    """
    Panel visibility endpoint.

    Dumps the current panel catalog from one canonical run per level, because the panel
    is whatever `response.drugs` returns.

    Output per level: unique drugs[].name + evidence_tier/badges/citations_count.
    """
    lvl = (level or "all").lower()
    if lvl not in ("l1", "l2", "l3", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid level: {level}")
    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]

    out: Dict[str, Any] = {"generated_at": datetime.now().isoformat()}
    for lk in levels:
        profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)
        efficacy = await run_therapy_fit_analysis(profile, lk.upper(), is_preview=(lk != "l1"))
        drugs = efficacy.get("drugs") or []
        if not isinstance(drugs, list):
            drugs = []

        seen = set()
        catalog: List[Dict[str, Any]] = []
        for d in drugs:
            if not isinstance(d, dict):
                continue
            name = d.get("name") or d.get("drug") or "unknown"
            key = _norm_drug_name(name)
            if key in seen:
                continue
            seen.add(key)
            catalog.append(
                {
                    "name": name,
                    "evidence_tier": d.get("evidence_tier", "unknown"),
                    "badges": d.get("badges", []),
                    "citations_count": d.get("citations_count", 0),
                    "label_status": _norm_label_status(d.get("label_status")),
                }
            )

        out[lk.upper()] = {"drugs": catalog}

    return out

@router.get("/scenarios")
async def list_scenarios():
    """Catalog of L2/L3 scenarios for UI."""
    cache = await compute_all_previews_async(force=False)

    l2_cards = []
    for sid, scn in L2_SCENARIOS.items():
        preview_entry = (cache.get("l2") or {}).get(sid)
        l2_cards.append({
            "id": sid,
            "name": scn.get("description", sid),
            "locked": True,
            "requires": ["NGS somatic mutations", "HRD score", "TMB score"],
            "meta": scn,
            "preview": (preview_entry or {}).get("preview"),
            "mechanism_panel": (preview_entry or {}).get("mechanism_panel"),
            "expected_mechanism": (preview_entry or {}).get("expected_mechanism"),
            "preview_status": (preview_entry or {}).get("status", cache.get("status")),
        })
    
    l3_cards = []
    for sid, scn in L3_SCENARIOS.items():
        # For L3 cards, surface a matrix preview under each L2 (locked preview grid)
        matrix_by_l2 = {}
        l2xl3 = cache.get("l2xl3") or {}
        for l2_id in list(L2_SCENARIOS.keys()):
            matrix_by_l2[l2_id] = (l2xl3.get(l2_id) or {}).get(sid)
        l3_cards.append({
            "id": sid,
            "name": scn.get("description", sid),
            "locked": True,
            "requires": ["RNA expression data", "CA-125 lab values"],
            "meta": scn,
            "preview_matrix": {"by_l2": matrix_by_l2},
        })
        
    return {
        "l2_scenarios": l2_cards,
        "l3_scenarios": l3_cards,
        "preview_cache": {
            "status": cache.get("status"),
            "generated_at": cache.get("generated_at"),
            "ttl_seconds": cache.get("ttl_seconds"),
            "scenario_version_hash": cache.get("scenario_version_hash"),
            "pipeline_version_hash": cache.get("pipeline_version_hash"),
            "errors": cache.get("errors", []),
            "progress": cache.get("progress") or {},
            "persisted": bool(cache.get("persisted")),
            "scope": cache.get("scope"),
        },
    }


@router.get("/health")
async def therapy_fit_health() -> Dict[str, Any]:
    """
    Lightweight health endpoint for deterministic integration debugging.

    Returns preview-cache metadata only (no heavy recomputation forced):
    - status, generated_at, ttl_seconds
    - scenario_version_hash, pipeline_version_hash
    - persisted, scope
    """
    cache = await compute_all_previews_async(force=False)
    return {
        "status": "ok",
        "preview_cache": {
            "status": cache.get("status"),
            "generated_at": cache.get("generated_at"),
            "ttl_seconds": cache.get("ttl_seconds"),
            "scenario_version_hash": cache.get("scenario_version_hash"),
            "pipeline_version_hash": cache.get("pipeline_version_hash"),
            "errors": cache.get("errors", []),
            "progress": cache.get("progress") or {},
            "persisted": bool(cache.get("persisted")),
            "scope": cache.get("scope"),
        },
    }

@router.get("/completeness")
async def get_completeness():
    """Mock completeness for Ayesha."""
    from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE
    from api.services.ayesha_fit.builder import calculate_completeness_level
    return calculate_completeness_level(AYESHA_BASE_PROFILE)


# =============================================================================
# ZETA-CORE v4: Universal tumor-marker kinetics (ADDITIVE)
#
# These endpoints extend the existing Therapy-Fit router in place. They share
# the same `/api/ayesha/therapy-fit` prefix, the same tags, and the same RUO
# discipline. No parallel API is created and no existing route, field or
# `contract_version` value is changed.
#
# Fail-closed guarantee: every response is produced by
# api.services.tumor_marker_kinetics.serializer, which forces `score` and every
# probability key to null for any axis whose status is not in the (currently
# empty) CALIBRATED_AXIS_STATUSES set. Raw `k_day` is released alongside its
# model family, observation count, early window, canonical unit, eligibility,
# QC counters, evidence-receipt checksums and RUO scope.
# =============================================================================

class MarkerObservationIn(BaseModel):
    """One raw marker measurement. No patient identifier is accepted or echoed."""

    time: float = Field(..., description="Elapsed time in the declared time_kind unit")
    value: float = Field(..., description="Raw marker value in the declared unit")
    unit: str = Field(..., description="Raw unit label, e.g. 'ug/L' or 'ng/mL'")
    analyte: Optional[str] = Field(
        None, description="Raw analyte label; validated by exact alias match"
    )


class MarkerKineticsFitRequest(BaseModel):
    """Fit one de-identified marker series with the universal first-order model."""

    axis_id: str = Field(..., description="Registered Therapy-Fit kinetics axis id")
    marker_id: str = Field(..., description="Canonical marker id, e.g. CEA or PSA")
    canonical_unit: str = Field(..., description="Target canonical unit")
    unit_factors_to_canonical: Dict[str, float] = Field(
        ..., description="Explicit unit -> canonical multiplicative factors"
    )
    early_window_end_day: float = Field(..., description="Inclusive early-window end, days")
    observations: List[MarkerObservationIn] = Field(default_factory=list)
    time_kind: str = Field("day", description="'day' or 'week'")
    early_window_start_day: float = Field(0.0)
    positive_floor: float = Field(0.0, description="Values at or below this are rejected")
    analyte_column_present: bool = Field(
        True, description="Set False when the payload carries no analyte label"
    )
    # ZETA-CORE v4 (ADDITIVE): explicit week-15 survival attestation. Required for
    # the prostate PSA relative prognostic index, ignored by every other axis.
    # Both fields must be supplied and agree. Missing, False or inconsistent ->
    # OUTSIDE_VALIDATED_LANDMARK_SCOPE. Silence is never treated as eligibility.
    landmark_confirmed: Optional[bool] = Field(
        None,
        description=(
            "Explicit attestation that this series comes from a patient who "
            "survived beyond the validated week-15 landmark. Never inferred."
        ),
    )
    survived_through_landmark_day: Optional[float] = Field(
        None,
        description=(
            "Day through which survival is attested. Must be strictly greater "
            "than 105.0 (week 15) to be inside the validated population."
        ),
    )
    # ZETA-CORE v4 (ADDITIVE): preferred landmark provenance. When both dates are
    # supplied the service computes the interval itself and reports
    # landmark_scope_source='DERIVED_FROM_DATES' with landmark_scope_verified=True.
    # The computed interval governs and overrides a contradicting caller boolean.
    # Without both dates the response is explicitly CALLER_ATTESTED and
    # landmark_scope_verified=False. Dates are calendar dates only; no patient
    # identifier is accepted or emitted.
    treatment_start_date: Optional[str] = Field(
        None,
        description=(
            "ISO-8601 date of treatment start (time zero for the landmark). "
            "Supplied with last_known_alive_or_event_date so the service can "
            "verify week-15 scope instead of trusting a boolean."
        ),
    )
    last_known_alive_or_event_date: Optional[str] = Field(
        None,
        description=(
            "ISO-8601 date of last known alive or of the death event. With "
            "treatment_start_date this yields a service-computed landmark "
            "interval."
        ),
    )


@router.get("/marker-kinetics/contract")
async def tumor_marker_kinetics_contract() -> Dict[str, Any]:
    """Return the four-axis universal tumor-marker kinetics contract (fail-closed)."""
    from api.services.tumor_marker_kinetics.serializer import serialize_axis_contract

    return serialize_axis_contract()


@router.post("/marker-kinetics/fit")
async def tumor_marker_kinetics_fit(
    payload: MarkerKineticsFitRequest = Body(...),
) -> Dict[str, Any]:
    """Normalize and fit one marker series; emit k_day + QC with a null score."""
    from api.services.tumor_marker_kinetics.fit_precision import (
        bootstrap_fit_precision as _tmk_bootstrap_fit_precision,
    )
    from api.services.tumor_marker_kinetics.prognostic_index import (
        PROSTATE_AXIS_ID as _PROSTATE_AXIS_ID,
        compute_relative_prognostic_index as _tmk_compute_prognostic_index,
        landmark_attestation as _tmk_landmark_attestation,
    )
    from api.services.tumor_marker_kinetics.registry import AXIS_CONTRACTS
    from api.services.tumor_marker_kinetics.serializer import (
        assert_no_forbidden_prognostic_labels as _tmk_assert_no_forbidden_prognostic_labels,
        assert_no_identifier_keys as _tmk_assert_no_identifier_keys,
        assert_no_prohibited_claims as _tmk_assert_no_prohibited_claims,
        serialize_fit,
    )
    from api.services.tumor_marker_kinetics.universal_decay_fitter import (
        fit_first_order_decay,
    )
    from api.services.tumor_marker_kinetics.universal_kinetics_parser import (
        CohortParserSpec,
        normalize_marker_frame,
    )

    if payload.axis_id not in AXIS_CONTRACTS:
        raise HTTPException(
            status_code=404,
            detail=f"unknown tumor-marker kinetics axis: {payload.axis_id}",
        )

    _SERIES = "series"
    rows = [
        {
            _SERIES: "s",
            "time": obs.time,
            "value": obs.value,
            "unit": obs.unit,
            "analyte": obs.analyte,
        }
        for obs in payload.observations
    ]

    try:
        spec = CohortParserSpec(
            marker_id=payload.marker_id,
            patient_column=_SERIES,
            value_column="value",
            unit_column="unit",
            time_column="time",
            time_kind=payload.time_kind,
            canonical_unit=payload.canonical_unit,
            unit_factors_to_canonical=payload.unit_factors_to_canonical,
            positive_floor=payload.positive_floor,
            analyte_column="analyte" if payload.analyte_column_present else None,
        )
        series = normalize_marker_frame(rows, spec)
        fit = fit_first_order_decay(
            [o.elapsed_day for o in series.observations],
            [o.marker_value for o in series.observations],
            early_window_start_day=payload.early_window_start_day,
            early_window_end_day=payload.early_window_end_day,
            positive_floor=payload.positive_floor,
        )
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    # ZETA-CORE v4 (ADDITIVE): the prostate PSA axis, and only that axis, also
    # carries the externally OS-associated RELATIVE prognostic index. Every other
    # axis takes the unchanged code path below, so CRC, breast and lung responses
    # keep exactly the values they had before this block existed.
    if payload.axis_id != _PROSTATE_AXIS_ID:
        return serialize_fit(
            fit, axis_id=payload.axis_id, qc_receipt=series.qc_receipt()
        )

    attestation = _tmk_landmark_attestation(
        landmark_confirmed=payload.landmark_confirmed,
        survived_through_landmark_day=payload.survived_through_landmark_day,
        treatment_start_date=payload.treatment_start_date,
        last_known_alive_or_event_date=payload.last_known_alive_or_event_date,
    )
    fit_dict = fit.to_dict()
    # ZETA-CORE v4 (ADDITIVE): individual-rate resampling for this series. This is
    # uncertainty component C, which the shipped coefficient interval never
    # covered. It is computed from the same normalized series the point fit used,
    # in the same locked early window, so the two cannot disagree about inputs.
    precision = _tmk_bootstrap_fit_precision(
        time_days=[o.elapsed_day for o in series.observations],
        marker_values=[o.marker_value for o in series.observations],
        k_day=fit_dict["k_day"],
        early_window_start_day=payload.early_window_start_day,
        early_window_end_day=payload.early_window_end_day,
        positive_floor=payload.positive_floor,
    )
    prognostic = _tmk_compute_prognostic_index(
        k_day=fit_dict["k_day"],
        axis_id=payload.axis_id,
        marker_id=payload.marker_id,
        rate_unit=fit_dict["k_day_unit"],
        fit_status=fit_dict["status"],
        landmark_confirmed=attestation["attested"],
        fit_precision=precision,
        landmark_scope_source=attestation["landmark_scope_source"],
        landmark_scope_verified=attestation["landmark_scope_verified"],
    )
    # The attestation and the resampling receipt are handed to the serializer
    # rather than attached afterwards. Attaching them here put them outside the
    # fail-closed pass, and a refused index then still shipped the percentile,
    # z_rank and multiplier bootstrap intervals whose midpoints reproduce the
    # refused point values.
    response = serialize_fit(
        fit,
        axis_id=payload.axis_id,
        qc_receipt=series.qc_receipt(),
        prognostic=prognostic,
        fit_precision=precision,
        landmark_attestation=attestation,
    )
    # Belt and braces: the serializer already ran these three scans over the
    # assembled body, including the two blocks above. Re-running them here costs
    # microseconds and keeps the router honest if the call above ever changes.
    _tmk_assert_no_identifier_keys(response)
    _tmk_assert_no_prohibited_claims(response)
    _tmk_assert_no_forbidden_prognostic_labels(response)
    return response


# =============================================================================
# REAL TWIN: Therapy Fit Adjustment
# Computes final_score per drug using resistance gate modifier.
# Contract: efficacy_score and confidence are NEVER mutated.
# =============================================================================

def _apply_therapy_fit_adjustment(
    drugs: List[Dict[str, Any]],
    resistance_gate: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Compute final_score for each drug using resistance gate output.

    Contract:
    - efficacy_score and confidence are NEVER overwritten
    - New field: drug["final_score"] = efficacy_score * therapy_fit_modifier
    - New field: drug["therapy_fit_adjustment"] = {modifier, risk_level, reason}
    - If resistance not evaluated: final_score == raw efficacy_score (passthrough)
    - Returns a NEW list (original list is not mutated)
    """
    import copy
    out = [copy.deepcopy(d) for d in drugs]  # never mutate original

    if resistance_gate.get("status") != "EVALUATED":
        # Passthrough: final_score == raw score
        for d in out:
            raw = d.get("efficacy_score", 0.0)
            d["final_score"] = raw
        return out

    modifier = resistance_gate.get("therapy_fit_modifier", 1.0)
    risk_level = resistance_gate.get("risk_level", "LOW")
    # Normalize enum to string if needed
    if hasattr(risk_level, 'value'):
        risk_level = risk_level.value
    risk_level = str(risk_level)

    for drug in out:
        raw = drug.get("efficacy_score", 0.0)
        drug_name = (drug.get("name") or drug.get("drug") or "").upper()
        moa = (drug.get("moa") or "").upper()

        # Apply modifier only to resistance-sensitive drug classes
        is_parp = any(
            tag in moa or tag in drug_name
            for tag in ["PARP", "OLAPARIB", "NIRAPARIB", "RUCAPARIB"]
        )

        if is_parp and modifier < 1.0:
            drug["final_score"] = round(raw * modifier, 4)
            drug["therapy_fit_adjustment"] = {
                "modifier": modifier,
                "risk_level": risk_level,
                "reason": f"Resistance gate: {risk_level} risk ({modifier:.2f}x)",
            }
        else:
            drug["final_score"] = raw

    # Re-sort by final_score (descending)
    out.sort(key=lambda d: d.get("final_score", 0), reverse=True)
    return out


# =============================================================================
# IO HARM PREVENTION: Compute gate decision for therapy fit bundle
# Reads patient expression data and tumor context from the profile,
# calls the IO engine's risk-benefit gate + profile card generator.
# Returns the data structure consumed by IOHarmPreventionPanel.jsx
# =============================================================================

def _compute_io_harm_prevention(
    profile: Dict[str, Any],
    efficacy: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Compute IO harm prevention data for the therapy fit bundle.

    Frontend reads: bundle.io_harm_prevention with keys:
      - decision_result: {decision, p_resp, rationale, regimen_name, ...}
      - biomarker_drivers: {cd8b_foxp3: {...}, monocytes: {...}, endothelial: {...}}
      - checkpoint_expression: {pd_l1: {...}, ...}
      - io_profile_card: {overall_classification, pathway_profiles, ...}
      - safety_gate: {active: bool, tmb_h: bool, msi_h: bool}

    Returns None if IO engine modules are not loaded or if insufficient data.
    """
    if not _io_risk_benefit_gate:
        return None

    tumor_ctx = profile.get("tumor_context") or {}
    cancer_type = tumor_ctx.get("cancer_type", "").lower()
    tmb = tumor_ctx.get("tmb")
    msi_status = tumor_ctx.get("msi_status")

    # Determine if IO should even be considered (conservative gating)
    tmb_h = tmb is not None and float(tmb) >= 20
    msi_h = msi_status and str(msi_status).upper() in ("MSI-H", "MSI-HIGH")

    # IO pathway scores from the efficacy computation
    pathway_scores = efficacy.get("pathway_scores") or {}
    io_score = pathway_scores.get("io") or pathway_scores.get("IO")

    # Default p_resp from IO pathway score (simple mapping for now)
    # If we have RNA expression data in the profile, the io_pathway_safety module
    # will have already contributed to the io_score.
    # For the risk-benefit gate, we use the io_score directly as p_resp (0-1 scale).
    p_resp = float(io_score) if io_score is not None else None

    # Pick regimen based on cancer type
    regimen_key = "neopembrov_nactp"  # default for HGSOC
    if "melanoma" in cancer_type:
        regimen_key = "nivo_monotherapy_melanoma"
    elif "ovarian" in cancer_type or "hgsoc" in cancer_type:
        regimen_key = "pembro_monotherapy_ovarian"

    # If no p_resp available, return a minimal "awaiting data" result
    if p_resp is None:
        return {
            "decision_result": {
                "decision": "AWAITING_DATA",
                "p_resp": None,
                # TF2-SLOP-003: semantics labels present even in AWAITING_DATA path
                "p_resp_source": "io_pathway_score",
                "p_resp_semantics": "proxy_probability",
                "p_resp_note": (
                    "p_resp is derived from the IO pathway composite score (0–1 scale). "
                    "No IO pathway score available — awaiting RNA-seq data."
                ),
                "rationale": "Insufficient data for IO response prediction. RNA sequencing data required.",
                "regimen_name": None,
            },
            "biomarker_drivers": None,
            "checkpoint_expression": None,
            "io_profile_card": None,
            "safety_gate": {
                "active": True,
                "tmb_h": tmb_h,
                "msi_h": msi_h,
                "io_boost_allowed": tmb_h or msi_h,
                "reason": "Conservative gating active — IO boost requires TMB-H (≥20 mut/Mb) or MSI-H.",
            },
        }

    # Run the risk-benefit gate
    try:
        # ── SPE enrichment: construct context from patient profile ──
        spe_ctx = None
        if _spe_score_patient and _SPEContext:
            try:
                # For Ayesha: no expression data, but MBD4 germline is known
                germline = profile.get("germline") or {}
                germline_mutations = germline.get("mutations") or []
                mbd4_silent = any(
                    m.get("gene", "").upper() == "MBD4"
                    and m.get("classification", "").lower() == "pathogenic"
                    for m in germline_mutations
                )
                # Check for CCNE1 amplification in tumor context
                ccne1_amp = False  # Not available without CNA data

                # Expression data for SPE scoring
                # RNASEQ-P0-001: only pass expression if units are SPE-compatible
                expr_data = profile.get("expression_data")
                _expr_units_for_spe = (profile.get("expression_units") or "").upper()
                _spe_io_units = {"TPM", "LOG2_TPM_PLUS1"}
                _expr_ok_for_spe = (
                    expr_data
                    and isinstance(expr_data, dict)
                    and (not _expr_units_for_spe or _expr_units_for_spe in _spe_io_units)
                )
                if expr_data and not _expr_ok_for_spe and _expr_units_for_spe:
                    logger.warning(
                        f"[IO/SPE] expression_units={_expr_units_for_spe!r} incompatible "
                        f"with SPE (requires TPM or LOG2_TPM_PLUS1); running SPE without expression"
                    )
                if _expr_ok_for_spe:
                    spe_result = _spe_score_patient(
                        expr=expr_data,
                        ccne1_amp=ccne1_amp,
                        mbd4_silent=mbd4_silent,
                    )
                else:
                    spe_result = _spe_score_patient(
                        expr=None,
                        ccne1_amp=ccne1_amp,
                        mbd4_silent=mbd4_silent,
                    )

                spe_ctx = _SPEContext(
                    spe_tier=spe_result.tier,
                    spe_composite=spe_result.spe_composite,
                    m2_risk_score=spe_result.m2_risk_score,
                    metformin_score=spe_result.metformin_score,
                    mbd4_silent=spe_result.mbd4_silent,
                    ccne1_amp=spe_result.ccne1_amp,
                    gate_status=spe_result.gate_status,
                )
                logger.info(
                    f"[IO/SPE] tier={spe_result.tier} "
                    f"composite={spe_result.spe_composite:.3f} "
                    f"gate={spe_result.gate_status}"
                )
            except Exception as spe_e:
                logger.warning(f"[IO/SPE] SPE scoring failed: {spe_e}")

        decision = _io_risk_benefit_gate(
            p_resp=p_resp,
            regimen_key=regimen_key,
            spe_context=spe_ctx,
        )
        decision_dict = {
            "decision": decision.decision,
            "p_resp": decision.p_resp,
            "p_resp_ci": decision.p_resp_ci,
            # TF2-SLOP-003: explicit semantics labels so UI/consumers never guess polarity
            "p_resp_source": "io_pathway_score",
            "p_resp_semantics": "proxy_probability",
            "p_resp_note": (
                "p_resp is derived directly from the IO pathway composite score "
                "(0–1 scale). It is a proxy for response probability, not a "
                "model-calibrated probability. Treat as indicative only."
            ),
            "ncb_score": decision.ncb_score,
            "regimen_name": decision.regimen,
            "thresholds_used": decision.thresholds_used,
            "rationale": decision.rationale,
            "provenance": decision.provenance,
            # SPE enrichment (v1.1)
            "spe_tier": decision.spe_tier,
            "spe_gate_status": decision.spe_gate_status,
            "tme_explanation": decision.tme_explanation,
            "combination_hypothesis": decision.combination_hypothesis,
        }
    except Exception as e:
        logger.warning(f"[IO/Gate] evaluate_io_risk_benefit failed: {e}")
        decision_dict = {
            "decision": "ERROR",
            "p_resp": p_resp,
            "rationale": f"Gate computation failed: {str(e)}",
            "regimen_name": regimen_key,
        }

    # Generate IO profile card if profile_card module is loaded
    # RNASEQ-P0-001: only run if units are IO-compatible (TPM or LOG2_TPM_PLUS1)
    io_profile = None
    expression_data = profile.get("expression_data")
    _io_expr_units = (profile.get("expression_units") or "").upper()
    _io_units_ok = not _io_expr_units or _io_expr_units in {"TPM", "LOG2_TPM_PLUS1"}
    if _io_profile_card and expression_data and isinstance(expression_data, dict) and _io_units_ok:
        try:
            ct_label = tumor_ctx.get("cancer_type", "Unknown")
            io_profile = _io_profile_card(
                expr_data=expression_data,
                cancer_type=ct_label,
            )
        except Exception as e:
            logger.warning(f"[IO/ProfileCard] generate_io_profile_card failed: {e}")

    # Build biomarker drivers stub (populated when RNA data available)
    biomarker_drivers = None
    if p_resp is not None:
        biomarker_drivers = {
            "io_pathway_score": {
                "value": p_resp,
                "label": "IO Pathway Composite",
                "description": "Composite score from tumor immune microenvironment profiling",
            },
        }

    return {
        "decision_result": decision_dict,
        "biomarker_drivers": biomarker_drivers,
        "checkpoint_expression": None,  # Populated when specific checkpoint genes available
        "io_profile_card": io_profile,
        "safety_gate": {
            "active": True,
            "tmb_h": tmb_h,
            "msi_h": msi_h,
            "io_boost_allowed": tmb_h or msi_h,
            "reason": (
                "IO boost unlocked — TMB-H detected." if tmb_h
                else "IO boost unlocked — MSI-H detected." if msi_h
                else "Conservative gating active — IO boost requires TMB-H (≥20 mut/Mb) or MSI-H."
            ),
        },
    }


# =============================================================================
# ARSENAL: Resistance Gate — Tumor Board Readiness
# Calls Resistance Prophet on the profile's sae_features and frames the result
# as a boardroom-ready Outcome A (go-forward) or Outcome B (veto/redirect).
# See: .cursor/ayesha/THE_ARSENAL.mdc
# =============================================================================

async def _compute_resistance_gate(
    profile: Dict[str, Any],
    ca125_history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Compute resistance gating for the bundle. Returns boardroom-ready result.

    RES-OV-P0-001 fix:
    - current_drug_class is derived from profile (not hardcoded to 'parp_inhibitor')
    - ca125_history is passed as timing_context to Prophet when available
    """
    sae_features = profile.get("sae_features")
    if not sae_features:
        return {
            "status": "NOT_EVALUATED",
            "reason": "No SAE features available in profile",
            "boardroom_outcome": {
                "outcome": "INCONCLUSIVE",
                "label": "Data Missing",
                "summary": "Cannot evaluate resistance: SAE features (Diamond model + transcriptomic expression) not available. Order RNA-seq and genomic profiling.",
                "action": "Order missing tests to enable resistance gating.",
            },
        }

    try:
        from api.services.resistance_prophet_service import get_resistance_prophet_service

        service = get_resistance_prophet_service()

        # RES-OV-P0-001: derive drug_class from profile; never hardcode
        _drug_class = (
            profile.get("current_drug_class")
            or profile.get("tumor_context", {}).get("current_drug_class")
            or profile.get("treatment_context", {}).get("drug_class")
            or "unknown"
        )
        logger.info(f"[ResistanceGate] current_drug_class={_drug_class!r} (derived from profile)")

        # RES-OV-P0-001: build timing_context from ca125_history when available
        _timing_context: Optional[Dict[str, Any]] = None
        if ca125_history:
            try:
                _timing_context = {
                    "ca125_series": [
                        {"value": pt.get("value"), "date": pt.get("date")}
                        for pt in ca125_history
                        if pt.get("value") is not None
                    ],
                    "source": "bundle_ca125_history",
                }
                logger.info(
                    f"[ResistanceGate] passing ca125_history ({len(ca125_history)} pts) "
                    f"as timing_context to Prophet"
                )
            except Exception as _tc_e:
                logger.warning(f"[ResistanceGate] failed to build timing_context: {_tc_e}")

        prediction = await service.predict_resistance(
            patient_id=profile.get("patient_id", "AK"),
            disease_type=profile.get("disease", "ovarian_cancer"),
            current_sae_features=sae_features,
            baseline_sae_features={},
            treatment_history=[],
            current_drug_class=_drug_class,
            mutations=profile.get("somatic_mutations", []),
            return_object=True,
            mode="heuristic",
            timing_context=_timing_context,
        )

        # Serialize safely (Pydantic v1/v2 AND dataclass compat)
        import dataclasses
        if hasattr(prediction, "model_dump"):
            data = prediction.model_dump()
        elif hasattr(prediction, "dict"):
            data = prediction.dict()
        elif dataclasses.is_dataclass(prediction):
            data = dataclasses.asdict(prediction)
        elif hasattr(prediction, "__dict__"):
            data = prediction.__dict__
        else:
            data = prediction if isinstance(prediction, dict) else {}

        risk_level = data.get("risk_level", "LOW")
        # Normalize enum to string (dataclasses.asdict doesn't convert enums)
        if hasattr(risk_level, 'value'):
            risk_level = risk_level.value
        elif hasattr(risk_level, 'name'):
            risk_level = risk_level.name
        risk_level = str(risk_level)
        probability = data.get("probability", 0.0)
        signals_detected = data.get("signals_detected", [])
        active_signals = [s for s in signals_detected if s.get("detected")]

        return {
            "status": "EVALUATED",
            "risk_level": risk_level,
            "resistance_probability": round(probability, 4),
            "therapy_fit_modifier": round(max(0.0, min(1.0, 1.0 - probability)), 3),
            "signals_detected_count": len(active_signals),
            "signals": active_signals,
            "boardroom_outcome": _frame_boardroom_outcome(risk_level, probability, signals_detected),
            # RES-OV-P0-001: provenance markers — no hardcoded drug class
            "drug_class_used": _drug_class,
            "ca125_context_passed": _timing_context is not None,
        }

    except Exception as e:
        logger.warning(f"Resistance gate computation failed: {e}")
        return {
            "status": "ERROR",
            "reason": str(e),
            "boardroom_outcome": {
                "outcome": "INCONCLUSIVE",
                "label": "Evaluation Failed",
                "summary": f"Resistance gating could not be computed: {e}",
                "action": "Investigate error; resistance gating skipped for this bundle.",
            },
        }


def _frame_boardroom_outcome(
    risk_level: str,
    probability: float,
    signals: list,
) -> Dict[str, Any]:
    """Translate raw resistance signals into clinician-language Outcome A or B."""
    diamond_detected = any(
        s.get("detected") and "Diamond" in (s.get("rationale") or "")
        for s in signals
    )
    mfap4_detected = any(
        s.get("detected") and "MFAP4" in (s.get("rationale") or "")
        for s in signals
    )

    # Outcome A: Convergent evidence — no intrinsic resistance flagged
    if probability < 0.3 and not mfap4_detected:
        return {
            "outcome": "A",
            "label": "Convergent Evidence (Go-Forward)",
            "summary": (
                "Mechanistic vulnerability signal (SL) plus independent model-derived "
                "resistance screen did not flag intrinsic resistance. "
                "Mechanism-driven therapy/trial selection is more defensible."
            ),
            "evidence": {
                "diamond_corroboration": diamond_detected,
                "mfap4_intrinsic_risk": False,
                "resistance_probability": round(probability, 3),
            },
            "action": "Proceed with SL-guided therapy/trial selection.",
        }

    # Outcome B: Resistance veto — intrinsic resistance flagged
    if mfap4_detected or probability >= 0.5:
        return {
            "outcome": "B",
            "label": "Resistance Veto (Slow Down / Redirect)",
            "summary": (
                "Resistance screen flags baseline non-responsiveness risk. "
                "SL hypothesis should be treated as hypothesis-generating, not action-driving. "
                "Validate further before committing to mechanism-driven selection."
            ),
            "evidence": {
                "diamond_corroboration": diamond_detected,
                "mfap4_intrinsic_risk": mfap4_detected,
                "resistance_probability": round(probability, 3),
            },
            "action": (
                "Validate further: RNA-seq (intrinsic resistance confirmation), "
                "CA-125 baseline/kinetics (monitoring). Consider trials that "
                "account for intrinsic resistance."
            ),
        }

    # Inconclusive — moderate signal, need more data
    return {
        "outcome": "INCONCLUSIVE",
        "label": "Insufficient Signal",
        "summary": (
            f"Resistance probability ({probability:.0%}) is moderate. "
            "Additional data needed for definitive gating."
        ),
        "evidence": {
            "diamond_corroboration": diamond_detected,
            "mfap4_intrinsic_risk": mfap4_detected,
            "resistance_probability": round(probability, 3),
        },
        "action": "Order missing tests (RNA-seq, CA-125) to resolve.",
    }
