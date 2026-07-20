"""
Core service for Ayesha Therapy Fit analysis and SL.
"""
from typing import Dict, Any, List, Optional
from datetime import datetime
import os
import logging
import asyncio
import time
import sys

from api.orchestrator_runtime import get_self_service_api_base
from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
from api.services.synthetic_lethality import SyntheticLethalityAgent
from api.services.synthetic_lethality.models import SyntheticLethalityRequest, MutationInput, SLOptions

from .builder import build_profile_for_level, build_mutations_for_api, build_tumor_context_for_api, calculate_completeness_level
from .utils import _as_dict, _env_str, _env_int, _format_confidence
from .scenarios import L2_SCENARIOS, L3_SCENARIOS, SCENARIO_VERSION_HASH

logger = logging.getLogger(__name__)

# Label status is an explicit RUO framing tag (never inferred in UI).
_LABEL_STATUS_ALLOWED = {"ON_LABEL", "OFF_LABEL", "UNKNOWN"}

def _norm_drug_name(name: str) -> str:
    """
    Deterministic drug-name normalizer (used for de-duplication / merging).
    Kept local to avoid router imports / circular dependencies.
    """
    return "".join(ch.lower() for ch in (name or "").strip() if ch.isalnum())

# ============================================================================
# Scenario preview cache
# ============================================================================
_SCENARIO_PREVIEW_CACHE: Dict[str, Any] = {
    "generated_at": None,
    "ttl_seconds": None,
    "version_hash": None, # Added Version Hash
    "l2": {},
    "l3": {},
    "errors": [],
}


def enrich_with_earned_tier_provenance(mutations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Given the patient's mutation list, return the real-outcome earned-tier evidence
    (from the canonical provenance_registry) for every tracked gene the patient carries.

    This surfaces cohort-backed evidence grades in the AK / Ayesha demo (always on, not
    debug-gated) so a clinician sees e.g. "CCNE1 amp: COHORT_VALIDATED_RUO (OS HR 1.51,
    95% CI 1.17-1.94, p=0.0015; ov_tcga_pan_can_atlas_2018 n=585)" instead of a bare label.
    HONESTY: earned tiers come straight from the registry; null/underpowered genes are shown
    as such, and no component is labeled "clinically validated"."""
    try:
        from api.services.resistance_prophet.provenance_registry import (
            get_gene_tier, PROVENANCE_SCHEMA_VERSION,
        )
    except Exception:
        return {}

    patient_genes = sorted({
        str(m.get("gene") or "").strip().upper()
        for m in (mutations or []) if isinstance(m, dict) and m.get("gene")
    })
    rows: List[Dict[str, Any]] = []
    for g in patient_genes:
        rec = get_gene_tier(g)
        if not rec:
            continue
        # v1 single-cohort headline (default).
        headline = None
        cohort = "ov_tcga_pan_can_atlas_2018 (n=585)" if g != "MFAP4" else "GSE63885 (n=75)"
        if rec.get("os_HR") is not None and (rec.get("os_CI") or [None])[0] is not None:
            headline = (f"OS HR {rec['os_HR']} (95% CI {rec['os_CI'][0]}-{rec['os_CI'][1]}, "
                        f"p={rec.get('os_p')})")
        elif rec.get("expr_OR_per_SD") is not None:
            ci = rec.get("expr_OR_CI") or [None, None]
            headline = (f"expr OR/SD {rec['expr_OR_per_SD']} (95% CI {ci[0]}-{ci[1]}, "
                        f"AUROC {rec.get('expr_AUROC')}, p={rec.get('expr_p')})")
        # v2 (registry_version 2.0): when a gene's earned tier was upgraded via external
        # replication (MFAP4) or a pooled expression-vs-OS re-test (KRAS), the surfaced
        # evidence MUST reflect the channel that actually earned the tier — not a stale
        # single-cohort headline (avoids tier/evidence mismatch in the demo).
        ext = rec.get("external_replication") or rec.get("pooled_expr_os_retest")
        if ext and ext.get("pooled_HR_per_SD") is not None:
            k = ext.get("n_independent_cohorts") or ext.get("n_cohorts")
            ci = ext.get("pooled_CI") or [None, None]
            meta = (f"meta pooled HR/SD {ext['pooled_HR_per_SD']} "
                    f"(95% CI {ci[0]}-{ci[1]}, I\u00b2={ext.get('I2_pct')}%, {k} independent cohorts")
            # Surface BH-FDR-adjusted p when the block carries it (Stream B pooled re-test).
            q = ext.get("p_bh_fdr", ext.get("q_bh"))
            if q is not None:
                meta += f", q(BH)={q}"
            meta += ")"
            # Honesty guard: a pooled block whose verdict is NOT an upgrade (e.g. nominally
            # significant but FDR-n.s.) must SAY SO, so a nominally-significant CI is never
            # mistaken for validation. Only suppress the tag for genuine upgrade verdicts.
            v = str(ext.get("verdict") or "")
            if v and v not in ("COHORT_VALIDATED_RUO", "EXTERNALLY_VALIDATED_RUO"):
                meta += f" \u2014 pooled verdict: {v}"
            # For a gene whose ONLY real-outcome signal is the replication channel, replace;
            # otherwise append so the primary (validated) channel is still shown first.
            headline = f"{headline}; {meta}" if headline else meta
            cohort = f"{k} independent HGSOC cohorts (~3,000 pts, DerSimonian\u2013Laird meta)"
        # v3 (registry_version 3.0): survival outcome-validation channel. When a gene cleared
        # the outcome-validation bar (univariable OS Cox per-SD, DerSimonian-Laird meta on
        # INDEPENDENT non-TCGA cohorts, BH-FDR q<0.05), surface that result as the primary
        # evidence — this is the channel that earned EXTERNALLY_VALIDATED_RUO in v3, so the
        # demo must show the outcome statistic, not a stale single-cohort or expression line.
        so = rec.get("survival_outcome")
        outcome_validated = bool(so and str(so.get("verdict") or "").startswith("OUTCOME_VALIDATED"))
        if so and so.get("pooled_HR_per_SD") is not None:
            ci = so.get("pooled_CI") or [None, None]
            q = so.get("p_bh_fdr")
            surv = (f"OS HR/SD {so['pooled_HR_per_SD']} (95% CI {ci[0]}-{ci[1]}, "
                    f"q(BH)={q}, I\u00b2={so.get('I2_pct')}%, "
                    f"{so.get('n_independent_cohorts')} independent cohorts, C={so.get('mean_c_index')})")
            if outcome_validated:
                # Outcome-validated: lead with the survival channel.
                headline = f"{surv}" + (f"; also {headline}" if headline else "")
                cohort = (f"{so.get('n_independent_cohorts')} independent serous cohorts "
                          f"(OS Cox meta; TCGA excluded)")
            else:
                headline = f"{headline}; survival re-test {surv}" if headline else f"survival re-test {surv}"
        rows.append({
            "gene": g,
            "earned_tier": rec.get("earned_tier"),
            "cohort": cohort,
            "evidence": headline,
            "somatic_tier": rec.get("somatic_tier"),
            "outcome_validated": outcome_validated,
            "survival_outcome": so,
        })
    if not rows:
        return {}
    return {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "note": ("Real-outcome earned tiers for this patient's genes. No component is labeled "
                 "'clinically validated'; tiers are the strongest honest evidence grade."),
        "genes": rows,
    }


async def run_therapy_fit_analysis(
    profile: Dict[str, Any],
    level: str,
    is_preview: bool = False,
    efficacy_options_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run Therapy Fit analysis for a given profile and level."""
    orchestrator = EfficacyOrchestrator()
    mutations = build_mutations_for_api(profile)
    tumor_context = build_tumor_context_for_api(profile)

    # ---------------------------------------------------------------------
    # P0 FIX (Jan 2026): HGVS → GRCh38 resolution for WIWFM (receipt-backed)
    #
    # Problem: L1 profiles often contain HGVS but are missing allele-complete fields
    # (chrom/pos/ref/alt), causing SequenceProcessor to exclude variants and return
    # empty seq_scores → empty drug list (contract violation).
    #
    # Solution: Resolve missing allele-complete fields using Ensembl VEP HGVS endpoint
    # (same primitive used by SL agent). Attach receipts to provenance so UI/docs can
    # render "View receipts" without guessing.
    #
    # RUO: This resolves coordinates only; it does not assign clinical meaning.
    # ---------------------------------------------------------------------
    variant_resolution_receipts: List[Dict[str, Any]] = []
    try:
        from api.services.variant_resolution import resolve_hgvs_to_grch38, left_pad_single_base_deletion

        for m in mutations:
            if not isinstance(m, dict):
                continue
            has_allele_complete = all(m.get(k) is not None for k in ("chrom", "pos", "ref", "alt"))
            if has_allele_complete:
                continue

            gene = str(m.get("gene") or "").strip()
            hgvs_c = str(m.get("hgvs_c") or "").strip()
            if not gene or not hgvs_c:
                continue

            hgvs_used = f"{gene}:{hgvs_c}" if ":" not in hgvs_c else hgvs_c
            receipt = await resolve_hgvs_to_grch38(hgvs=hgvs_used)
            variant_resolution_receipts.append(
                {"gene": gene, "hgvs": hgvs_used, "ok": bool(receipt.get("ok")), "receipt": receipt}
            )
            if not receipt.get("ok"):
                continue

            resp = receipt.get("response") or {}
            chrom = resp.get("chrom")
            pos = resp.get("pos")
            ref = resp.get("ref")
            alt = resp.get("alt")
            asm = resp.get("assembly") or "GRCh38"
            norm = resp.get("normalization") or {}

            # Ensembl represents 1bp deletions as ALT='-' with 1bp REF; left-pad to VCF style.
            if bool(norm.get("needs_left_padding_for_deletion")) and chrom and pos and ref:
                pad = await left_pad_single_base_deletion(
                    chrom=str(chrom),
                    pos_1based=int(pos),
                    deleted_base_ref=str(ref),
                    assembly=str(asm),
                )
                variant_resolution_receipts.append(
                    {"gene": gene, "hgvs": hgvs_used, "ok": bool(pad.get("ok")), "note": "left_pad_deletion", "receipt": pad}
                )
                if pad.get("ok"):
                    nv = pad.get("new_variant") or {}
                    m["chrom"] = nv.get("chrom")
                    m["pos"] = nv.get("pos")
                    m["ref"] = nv.get("ref")
                    m["alt"] = nv.get("alt")
                    m["build"] = nv.get("assembly") or "GRCh38"
            else:
                if chrom is not None:
                    m["chrom"] = chrom
                if pos is not None:
                    m["pos"] = pos
                if ref is not None:
                    m["ref"] = ref
                if alt is not None:
                    m["alt"] = alt
                m["build"] = asm
    except Exception as _rez_e:
        # Never fail therapy-fit due to resolution; receipts remain absent and downstream
        # logic will degrade gracefully.
        logger.warning(f"Variant resolution step failed (non-fatal): {_rez_e}")
    
    from api.services.efficacy_orchestrator.models import EfficacyRequest
    base_options: Dict[str, Any] = {
        # L1 often lacks genomic coordinates; allow a conservative heuristic fallback so the UI
        # can render a best-effort ranked panel (RUO).
        "include_low_confidence": True,
        "fast": True,
        "allow_heuristic_sequence": True,
        "include_evidence": False,
        "include_insights": True,
    }
    # Additive override only (backend-controlled). Do not allow arbitrary keys to change behavior.
    if isinstance(efficacy_options_override, dict) and efficacy_options_override:
        for k in ("fast", "include_evidence", "include_insights"):
            if k in efficacy_options_override:
                base_options[k] = efficacy_options_override.get(k)

    request = EfficacyRequest(
        model_id="evo2_1b",
        mutations=mutations,
        disease=profile["disease"],
        germline_status=profile["germline_status"],
        tumor_context=tumor_context,
        options=base_options,
    )

    try:
        response = await orchestrator.predict(request)
        
        # Attach receipts for auditability (frontend can render "View receipts" drawer).
        if variant_resolution_receipts:
            try:
                prov = response.provenance or {}
                prov = dict(prov)
                prov["variant_resolution"] = {
                    "resolved_count": sum(1 for r in variant_resolution_receipts if r.get("ok")),
                    "attempted_count": len(variant_resolution_receipts),
                    "receipts": variant_resolution_receipts,
                }
                response.provenance = prov
            except Exception:
                pass

        # Attach real-outcome earned-tier provenance for the patient's genes (always on).
        try:
            _etp = enrich_with_earned_tier_provenance(mutations)
            if _etp:
                _prov2 = dict(response.provenance or {})
                _prov2["resistance_biomarker_provenance"] = _etp
                response.provenance = _prov2
        except Exception:
            pass
        
        # --- BIOHACKING LAYER REMOVED (Legacy Hallucination Purge) ---
        # Logic relying on hardcoded "MBD4 implies..." strings has been removed.
        # Decisions must be driven by EfficacyOrchestrator.

        # --- PHASE 4: CALIBRATION & WIRING ---
        
        # 1. Calibration Layer (Clinical Preference Bands)
        # Replacing raw score absolute trust with qualitative bands.
        for drug in (response.drugs or []):
            # RUO / anti-hallucination: always carry explicit label status.
            # Default to UNKNOWN unless a deterministic labeling system exists.
            if isinstance(drug, dict):
                ls = str(drug.get("label_status") or "UNKNOWN").strip().upper()
                drug["label_status"] = ls if ls in _LABEL_STATUS_ALLOWED else "UNKNOWN"  # ON_LABEL | OFF_LABEL | UNKNOWN

            # Deterministic panel visibility: expose citations_count even when upstream omits it.
            if isinstance(drug, dict) and "citations_count" not in drug:
                citations = drug.get("citations") or []
                if isinstance(citations, list):
                    drug["citations_count"] = len(citations)
                else:
                    drug["citations_count"] = 0

            # Product policy fields (RUO framing): deterministic, derived only from structured fields.
            # NOTE: This does NOT filter any drugs; it only tags them.
            if isinstance(drug, dict) and "ruo_reason" not in drug:
                label_status = str(drug.get("label_status") or "UNKNOWN").strip().upper()
                evidence_tier = str(drug.get("evidence_tier") or "unknown").strip().lower()
                citations_count = int(drug.get("citations_count") or 0)

                reasons = []
                if label_status == "OFF_LABEL":
                    reasons.append("off-label")
                elif label_status == "UNKNOWN":
                    reasons.append("unknown-label")

                if citations_count <= 0:
                    reasons.append("no-citations")

                if evidence_tier in ("insufficient", "unknown"):
                    reasons.append("low-evidence")

                # `ruo_reason` is a conservative single tag (first reason). `ruo_reasons` is the full list.
                drug["ruo_reasons"] = reasons
                drug["ruo_reason"] = reasons[0] if reasons else None

            score = drug.get("efficacy_score", 0.0)
            if evidence_tier in ["1a", "1b"]:
                drug["clinical_band"] = "A (Approved/Companion Dx)"
            elif evidence_tier in ["2a", "2b", "phase2_human"]:
                drug["clinical_band"] = "B (Standard/Emerging)"
            elif evidence_tier in ["3a", "3b", "phase1_adjacent_strong_preclinical"]:
                drug["clinical_band"] = "C (Emerging Evidence)"
            else:
                if score >= 0.60:
                    drug["clinical_band"] = "D (Low/VUS)"
                else:
                    drug["clinical_band"] = "E (Theoretical)"
        # 2. Resistance Wiring (The "Prophet" Connection)
        # Explicit check for longitudinal escape signals
        # NOTE: Resistance Prophet wiring is allowed only in explicit debug/validation mode.
        # Avoid silently injecting “escape warnings” into drug cards during normal runs.
        debug_escape = str(os.getenv("AYESHA_THERAPY_FIT_DEBUG_ESCAPE", "0")).strip().lower() in ("1", "true", "yes", "on")
        if debug_escape:
            from api.services.resistance_prophet_service import get_resistance_prophet_service

            resistance_service = get_resistance_prophet_service()

            # GAP-5 FIX: derive disease and drug_class from profile/drug — no hardcoding.
            _profile_disease = str(profile.get("disease") or "unknown")
            for drug in (response.drugs or []):
                d_name = (drug.get("name") or drug.get("drug") or "").lower()
                # Use structured drug_class field first; fall back to name-based heuristic.
                _drug_class = str(drug.get("drug_class") or drug.get("class") or "").strip()
                if not _drug_class:
                    # Heuristic fallback: infer class from name only if no structured field.
                    if any(x in d_name for x in ("olaparib", "niraparib", "rucaparib", "talazoparib")):
                        _drug_class = "PARP Inhibitor"
                    elif any(x in d_name for x in ("carboplatin", "cisplatin", "oxaliplatin")):
                        _drug_class = "Platinum"
                    elif any(x in d_name for x in ("ceralasertib", "adavosertib", "elimusertib")):
                        _drug_class = "ATR Inhibitor"
                    else:
                        _drug_class = "unknown"
                if _drug_class == "unknown":
                    continue  # Skip drugs with no identifiable class — resistance model needs a class.
                try:
                    current_features: Dict[str, Any] = {}
                    if tumor_context.get("ctdna_status") == "RISING":
                        current_features["ctdna_status_override"] = "RISING"
                    current_features.update(tumor_context)

                    pred = await resistance_service.predict_resistance(
                        patient_id="INTERNAL_CALL",
                        disease_type=_profile_disease,
                        current_sae_features=current_features,
                        baseline_sae_features={},
                        treatment_history=[{"name": "debug_bypass_history"}],
                        current_drug_class=_drug_class,
                        mutations=mutations,
                    )

                    if isinstance(pred, dict):
                        risk = pred.get("risklevel")
                        warnings = pred.get("warnings", [])
                    else:
                        risk = pred.risk_level.value
                        warnings = pred.warnings

                    if risk in ["HIGH", "MEDIUM"]:
                        if "mechanism_strip" not in drug or not drug["mechanism_strip"]:
                            drug["mechanism_strip"] = {"top_axes": [], "escape_warning": None}

                        warning_text = "Resistance Prophet (debug): escape risk predicted."
                        if warnings:
                            warning_text += f" ({warnings[0]})"
                        drug["mechanism_strip"]["escape_warning"] = warning_text
                except Exception as rez_e:
                    logger.warning(f"Resistance wiring failed for {d_name}: {rez_e}")

        # --- END PHASE 4 ---

        # Extract pathway scores for downstream explain layers (7D mechanism panel, etc.)
        pathway_scores = {}
        try:
            cb = (response.provenance or {}).get("confidence_breakdown") or {}
            pathway_scores = cb.get("pathway_disruption") or {}
        except Exception:
            pathway_scores = {}

        completeness = calculate_completeness_level(profile)

        # TF2-SLOP-001: Canonical honesty labels — surface engine/evidence status
        # so UI/consumers never have to guess whether this is a heuristic run.
        _seq_prov = (response.provenance or {}).get("sequence_scoring") or {}
        _engine_used = _seq_prov.get("engine_used", "none")
        _heuristic_used = bool(_seq_prov.get("heuristic_used", False))
        _allow_heuristic = bool(_seq_prov.get("allow_heuristic_sequence", False))
        _drugs = response.drugs or []
        _evidence_tiers = [str(d.get("evidence_tier") or "unknown").lower() for d in _drugs if isinstance(d, dict)]
        _has_strong_evidence = any(t in ("1a", "1b", "2a", "2b") for t in _evidence_tiers)
        _honesty = {
            "sequence_engine": _engine_used,
            "heuristic_sequence_used": _heuristic_used,
            "evidence_status": (
                "strong" if _has_strong_evidence
                else "heuristic_only" if _heuristic_used
                else "low_signal" if _engine_used == "none"
                else "model_scored"
            ),
            "allow_heuristic_was_set": _allow_heuristic,
            "drug_count": len(_drugs),
            "ruo_disclaimer": (
                "Heuristic scoring active — results are indicative only, not model-validated."
                if _heuristic_used
                else "Sequence engine scored — results are model-derived, RUO."
            ),
        }

        return {
            "level": level,
            "is_preview": is_preview,
            "completeness": completeness,
            "mutations_used": mutations,
            "tumor_context_used": tumor_context,
            "drugs": _drugs,
            "pathway_scores": pathway_scores,
            "provenance": response.provenance or {},
            "analysis_date": datetime.now().isoformat(),
            "honesty": _honesty,
        }
    except Exception as e:
        logger.error(f"Error running Therapy Fit for {level}: {e}", exc_info=True)
        return {"error": str(e), "level": level}

async def _run_sl_bundle(
    profile: Dict[str, Any],
    include_explanations: bool,
    rs_features: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run SL agent."""
    muts = build_mutations_for_api(profile)
    sl_muts = [
        MutationInput(
            gene=m["gene"].upper(),
            hgvs_p=m.get("hgvs_p"),
            hgvs_c=m.get("hgvs_c"),
            chrom=m.get("chrom"),
            pos=m.get("pos"),
            ref=m.get("ref"),
            alt=m.get("alt")
        ) for m in muts
    ]
    req = SyntheticLethalityRequest(
        disease=profile.get("disease") or "unknown",
        mutations=sl_muts,
        options=SLOptions(
            include_explanations=include_explanations,
            true_scoring_required=True,
            resolve_hgvs_to_grch38=True,
        ),
        rs_features=rs_features,
    )
    from api.services.synthetic_lethality import DepMapDataUnavailableError

    api_base = get_self_service_api_base()
    agent = SyntheticLethalityAgent(api_base=api_base)
    try:
        res = await agent.analyze(req)
    except DepMapDataUnavailableError as e:
        return {
            "synthetic_lethality_detected": False,
            "recommended_drugs": [],
            "essential_pathways": [],
            "broken_pathways": [],
            "error": str(e),
            "code": getattr(e, "code", "data_not_hydrated"),
            "provenance": {
                "status": "data_not_hydrated",
                "code": getattr(e, "code", "data_not_hydrated"),
                "message": str(e),
            },
        }
    out = _as_dict(res)

    # If strict "true_scoring_required" fails, rerun in degraded mode so the UI can still
    # render a structured SL panel (with explicit provenance warning).
    prov = (out.get("provenance") or {}) if isinstance(out, dict) else {}
    status = prov.get("status") if isinstance(prov, dict) else None
    if status in ("failed_true_scoring_no_variants_sent", "failed_true_scoring_missing_engine_receipts"):
        try:
            req.options.true_scoring_required = False
            res2 = await agent.analyze(req)
            out2 = _as_dict(res2)
            if isinstance(out2, dict):
                p2 = out2.get("provenance") or {}
                if isinstance(p2, dict):
                    p2["degraded_from_true_scoring"] = True
                    p2["degraded_reason"] = status
                out2["provenance"] = p2
            return out2
        except Exception:
            # If degraded rerun fails, return the original strict failure payload.
            return out

    return out

def _preview_from_efficacy_result(level_result: Dict[str, Any]) -> Dict[str, Any]:
    drugs = level_result.get("drugs") or []
    top = drugs[0] if drugs else {}

    def _best_snippet(d: Dict[str, Any]) -> Optional[str]:
        rationale = d.get("rationale") or []
        for r in rationale:
            if isinstance(r, dict) and r.get("explanation"):
                return r.get("explanation")
        if isinstance(rationale, list) and rationale:
            return str(rationale[0])
        return None

    snippet = _best_snippet(top)
    top_k = []
    for d in (drugs[:3] if isinstance(drugs, list) else []):
        if not isinstance(d, dict):
            continue
        top_k.append({
            "name": d.get("name") or d.get("drug") or "unknown",
            "efficacy_score": d.get("efficacy_score", 0.0),
            "confidence": d.get("confidence", 0.0),
            "evidence_tier": d.get("evidence_tier", "unknown"),
            "badges": d.get("badges", []),
            "clinical_band": d.get("clinical_band"),
        })
    return {
        "top_drug": top.get("name") or top.get("drug") or "unknown",
        "confidence": _format_confidence(top.get("confidence", 0.0)),
        "efficacy_score": top.get("efficacy_score", 0.0),
        "evidence_tier": top.get("evidence_tier", "unknown"),
        "rationale": snippet,
        "badges": top.get("badges", []),
        "citations_count": top.get("citations_count", 0),
        "top_k": top_k,
    }

async def compute_scenario_previews_if_needed() -> Dict[str, Any]:
    """
    Compute scenario previews by running real L2/L3 analyses and caching top-N results.
    Checks SCENARIO_VERSION_HASH for validation.
    """
    mode = _env_str("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_MODE", "lazy").lower()
    if mode == "none":
        return _SCENARIO_PREVIEW_CACHE

    ttl = _env_int("AYESHA_THERAPY_FIT_SCENARIO_PREVIEW_TTL_SECONDS", 3600)
    now = time.time()
    last = _SCENARIO_PREVIEW_CACHE.get("generated_at")
    cached_hash = _SCENARIO_PREVIEW_CACHE.get("version_hash")
    
    # Invalidate if Hash mismatch OR TTL expired
    hash_match = (cached_hash == SCENARIO_VERSION_HASH)
    ttl_valid = (last is not None and (now - float(last)) < ttl)
    
    if mode != "refresh" and hash_match and ttl_valid:
        return _SCENARIO_PREVIEW_CACHE

    logger.info(f"Refresing scenario cache. Trigger: hash_match={hash_match}, ttl={ttl_valid}")

    _SCENARIO_PREVIEW_CACHE["generated_at"] = now
    _SCENARIO_PREVIEW_CACHE["ttl_seconds"] = ttl
    _SCENARIO_PREVIEW_CACHE["version_hash"] = SCENARIO_VERSION_HASH
    _SCENARIO_PREVIEW_CACHE["errors"] = []
    _SCENARIO_PREVIEW_CACHE["l2"] = {}
    _SCENARIO_PREVIEW_CACHE["l3"] = {}

    for sid in list(L2_SCENARIOS.keys()):
        try:
            profile = build_profile_for_level("l2", scenario_id=sid)
            res = await run_therapy_fit_analysis(profile, "L2", is_preview=True)
            _SCENARIO_PREVIEW_CACHE["l2"][sid] = _preview_from_efficacy_result(res)
        except Exception as e:
            _SCENARIO_PREVIEW_CACHE["errors"].append({"level": "L2", "scenario_id": sid, "error": str(e)})

    default_l2 = "S1_HRDhigh_TMBhigh"
    for sid in list(L3_SCENARIOS.keys()):
        try:
            profile = build_profile_for_level("l3", scenario_id=default_l2, l3_scenario_id=sid)
            res = await run_therapy_fit_analysis(profile, "L3", is_preview=True)
            _SCENARIO_PREVIEW_CACHE["l3"][sid] = _preview_from_efficacy_result(res)
        except Exception as e:
            _SCENARIO_PREVIEW_CACHE["errors"].append({"level": "L3", "scenario_id": sid, "error": str(e)})

    return _SCENARIO_PREVIEW_CACHE
