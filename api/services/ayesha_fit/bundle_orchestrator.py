"""Orchestrate POST /api/ayesha/therapy-fit/bundle (level loop + response assembly)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from api.schemas.ayesha_therapy_fit_bundle import BundleRequest
from api.services.ayesha_fit import bundle_runtime as br
from api.services.ayesha_fit.builder import (
    build_profile_for_level,
    calculate_completeness_level,
    build_mutations_for_api,
    build_tumor_context_for_api,
    determine_required_tests,
)
from api.services.ayesha_fit.bundle_adjustment import apply_therapy_fit_adjustment
from api.services.ayesha_fit.bundle_io_harm import compute_io_harm_prevention
from api.services.ayesha_fit.bundle_kill_chain import merge_kill_chain_into_resistance_gate
from api.services.ayesha_fit.bundle_pathway import normalize_pathway_scores_with_meta
from api.services.ayesha_fit.bundle_resistance_gate import compute_resistance_gate
from api.services.ayesha_fit.service import _run_sl_bundle, run_therapy_fit_analysis
from api.services.ayesha_fit.utils import _infer_effective_assembly

logger = logging.getLogger(__name__)


def _env_truthy(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


_PROFILE_VARIANT_KEYS = ("germline_mutations", "somatic_mutations")


def _hgvs_for_resolution(m: Dict[str, Any]) -> Optional[str]:
    """Build the VEP HGVS query string for a mutation, preferring hgvs_c."""
    gene = str(m.get("gene") or "").strip()
    for key in ("hgvs_c", "hgvs_p"):
        val = str(m.get(key) or "").strip()
        if not val or not gene:
            continue
        if ":" in val:
            return val
        return f"{gene}:{val}"
    return None


async def normalize_profile_variants_grch38(profile: Dict[str, Any]) -> Dict[str, Any]:
    """
    Single upfront HGVS -> GRCh38 normalization at /bundle ingress.

    Runs ONCE so `efficacy` and `synthetic_lethality` consume the same allele-complete
    variant list, instead of each re-resolving (or silently dropping HGVS-only genes
    such as MBD4 / PDGFRA) further downstream.

    Gene-locus guard: when a caller supplies BOTH an HGVS change AND explicit
    (chrom, pos), a disagreement between the gene's real locus and the supplied
    coordinates fails closed with HTTP 422 LOCUS_MISMATCH. A coordinate is never
    scored just because the base at that position happens to match the supplied REF.
    """
    from fastapi import HTTPException

    from api.services.variant_resolution.vep_resolver import resolve_hgvs_to_grch38

    receipts: List[Dict[str, Any]] = []

    for bucket in _PROFILE_VARIANT_KEYS:
        for m in list(profile.get(bucket) or []):
            if not isinstance(m, dict):
                continue
            hgvs = _hgvs_for_resolution(m)
            if not hgvs:
                continue

            supplied_chrom = str(m.get("chrom") or "").replace("chr", "").strip()
            supplied_pos = m.get("pos")
            has_supplied_locus = bool(supplied_chrom) and supplied_pos is not None

            try:
                res = await resolve_hgvs_to_grch38(hgvs=hgvs)
            except Exception as exc:  # resolution is enrichment; never 500 the bundle
                receipts.append({"gene": m.get("gene"), "hgvs": hgvs, "ok": False,
                                 "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
                continue

            if not res.get("ok"):
                receipts.append({"gene": m.get("gene"), "hgvs": hgvs, "ok": False,
                                 "status": res.get("status"), "error": str(res.get("error"))[:200]})
                continue

            # resolve_hgvs_to_grch38 nests the resolved locus under "response".
            resolved = res.get("response") or {}
            r_chrom = str(resolved.get("chrom") or "").replace("chr", "").strip()
            r_pos = resolved.get("pos")
            r_ref = resolved.get("ref")
            r_alt = resolved.get("alt")
            norm_meta = resolved.get("normalization") or {}

            # Ensembl reports 1bp deletions as ALT='-'; convert to VCF style or the
            # downstream allele-completeness filter drops it as non-SNV.
            if norm_meta.get("needs_left_padding_for_deletion") and r_chrom and r_pos:
                try:
                    from api.services.variant_resolution.vep_resolver import (
                        left_pad_single_base_deletion,
                    )

                    pad = await left_pad_single_base_deletion(
                        chrom=r_chrom,
                        pos_1based=int(r_pos),
                        deleted_base_ref=str(r_ref or ""),
                        assembly="GRCh38",
                    )
                    if pad.get("ok"):
                        nv = pad.get("new_variant") or {}
                        r_pos = nv.get("pos", r_pos)
                        r_ref = nv.get("ref", r_ref)
                        r_alt = nv.get("alt", r_alt)
                except Exception as exc:
                    receipts.append({"gene": m.get("gene"), "hgvs": hgvs, "ok": False,
                                     "error": f"left_pad_failed: {str(exc)[:140]}"})
                    continue

            # --- gene-locus guard (fail closed, no off-target scoring) ---
            if has_supplied_locus and r_chrom and r_pos is not None:
                if r_chrom != supplied_chrom or int(r_pos) != int(supplied_pos):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": "LOCUS_MISMATCH",
                            "gene": m.get("gene"),
                            "hgvs": hgvs,
                            "supplied": {"chrom": supplied_chrom, "pos": int(supplied_pos)},
                            "resolved_grch38": {"chrom": r_chrom, "pos": int(r_pos)},
                            "message": (
                                f"{m.get('gene')} {hgvs} resolves to GRCh38 {r_chrom}:{r_pos}, "
                                f"not the supplied {supplied_chrom}:{supplied_pos}. "
                                "Refusing to score an off-target locus."
                            ),
                        },
                    )

            if not has_supplied_locus:
                m["chrom"] = r_chrom
                m["pos"] = r_pos
                m["ref"] = r_ref
                m["alt"] = r_alt
                m["build"] = "GRCh38"

            receipts.append({
                "gene": m.get("gene"), "hgvs": hgvs, "ok": True,
                "resolved_grch38": {"chrom": r_chrom, "pos": r_pos,
                                    "ref": r_ref, "alt": r_alt},
                "locus_guard": "verified" if has_supplied_locus else "populated",
            })

    return {
        "resolver": "ensembl_vep_hgvs",
        "assembly": "GRCh38",
        "attempted_count": len(receipts),
        "resolved_count": sum(1 for r in receipts if r.get("ok")),
        "receipts": receipts,
    }


def _bundle_skip_spe_efficacy(mode: str) -> bool:
    """Skip legacy S/P/E WIWFM when v4 will supply bedside drugs (avoids double artifact load)."""
    if _env_truthy("AYESHA_BUNDLE_V4_PRIMARY"):
        return True
    if _env_truthy("AYESHA_BUNDLE_SKIP_SPE_EFFICACY"):
        return True
    if _env_truthy("RENDER") and mode == "fast" and not _env_truthy("AYESHA_BUNDLE_ENABLE_SPE_EFFICACY"):
        return True
    return False


def _minimal_efficacy_for_bundle(profile: Dict[str, Any], level_key: str) -> Dict[str, Any]:
    comp = calculate_completeness_level(profile)
    return {
        "level": level_key,
        "drugs": [],
        "mutations_used": build_mutations_for_api(profile),
        "tumor_context_used": build_tumor_context_for_api(profile),
        "completeness": comp,
        "pathway_scores": {},
        "provenance": {
            "status": "v4_primary_skip_spe",
            "spe_efficacy_skipped": True,
        },
        "analysis_date": datetime.now().isoformat(),
    }


def _build_three_compartment_from_body(body: BundleRequest) -> Optional[Dict[str, Any]]:
    """Attach unified arbiter when requested and at least one compartment payload is present."""
    if not body.include_three_compartment:
        return None
    has_any = any(
        getattr(body, f, None) is not None
        for f in (
            "three_compartment_c1_payload",
            "three_compartment_c2_payload",
            "three_compartment_c3_biopsy_payload",
            "three_compartment_c3_bulk_expression_by_patient",
        )
    )
    if not has_any:
        return {
            "ruo": True,
            "skipped": True,
            "reason": "include_three_compartment=true but no compartment payloads supplied",
        }
    from api.services.io_engine.three_compartment_cart_ici_arbiter import run_unified_three_compartment_arbiter

    return run_unified_three_compartment_arbiter(
        c1_payload=body.three_compartment_c1_payload,
        c2_payload=body.three_compartment_c2_payload,
        c2_week4_case=body.three_compartment_c2_week4_case,
        c3_biopsy_payload=body.three_compartment_c3_biopsy_payload,
        c3_bulk_expression_by_patient=body.three_compartment_c3_bulk_expression_by_patient,
        c3_response_labels=body.three_compartment_c3_response_labels,
    )


def _load_sae_next_hit_trajectory() -> Dict[str, Any]:
    """Attach MBD4 CpG→TpG escape raytracer + ctDNA interceptor summary for Therapy Fit.

    Source of truth: docs/proofs/mbd4_next_pathway_sae_trajectory_receipt.json
    (RUO; never invents scores — serves locked receipt payload).
    """
    candidates = [
        Path(__file__).resolve().parents[5] / "docs" / "proofs" / "mbd4_next_pathway_sae_trajectory_receipt.json",
        Path(__file__).resolve().parents[4] / "docs" / "proofs" / "mbd4_next_pathway_sae_trajectory_receipt.json",
        Path.cwd() / "docs" / "proofs" / "mbd4_next_pathway_sae_trajectory_receipt.json",
    ]
    # Walk up from backend root toward monorepo root.
    here = Path(__file__).resolve()
    for up in range(2, 8):
        candidates.append(here.parents[up] / "docs" / "proofs" / "mbd4_next_pathway_sae_trajectory_receipt.json")
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        return {
            "available": False,
            "error": "mbd4_next_pathway_sae_trajectory_receipt.json not found",
            "ruo": True,
        }
    try:
        raw = json.loads(path.read_text())
    except Exception as exc:
        logger.warning("sae_next_hit_trajectory receipt unreadable: %s", exc)
        return {"available": False, "error": str(exc), "ruo": True}

    ranking = raw.get("door_hazard_ranking") or []
    top = ranking[0] if ranking else None
    ctdna = raw.get("ctdna_subclonal_evaluation") or {}
    return {
        "available": True,
        "ruo": True,
        "receipt_path": str(path),
        "generated_at": raw.get("generated_at"),
        "status": raw.get("status"),
        "modal_workspace_profile": raw.get("modal_workspace_profile"),
        "modal_healthz_check": raw.get("modal_healthz_check"),
        "n_variants_scored_live": raw.get("n_variants_scored_live"),
        "n_synonymous_cpg_scored": raw.get("n_synonymous_cpg_scored"),
        "n_pathogenic_cpg_scored": raw.get("n_pathogenic_cpg_scored"),
        "pathogenic_vs_synonymous_discrimination": raw.get("pathogenic_vs_synonymous_discrimination"),
        "synonymous_noise_floor": raw.get("synonymous_noise_floor"),
        "door_hazard_ranking": ranking,
        "top_escape_hazard": top,
        "therapy_switch_map": (ctdna.get("therapy_switch_map") or raw.get("therapy_switch_map")),
        "ctdna_subclonal_evaluation": ctdna,
        "evaluate_subclonal_ctdna_variants": {
            "passenger_threshold_peak": ctdna.get("passenger_threshold_peak", 0.45),
            "monitor_threshold_peak": ctdna.get("monitor_threshold_peak", 1.0),
            "preemptive_threshold_peak": ctdna.get("preemptive_threshold_peak", 1.0),
            "classification_labels": ctdna.get("classification_labels")
            or [
                "PASSENGER_DRIFT_FILTERED",
                "MONITOR_LOW_IMPACT",
                "EMERGING_ESCAPE_DRIVER_INTERCEPT",
            ],
            "emerging_ctdna": ctdna.get("emerging_ctdna"),
            "baseline": ctdna.get("baseline"),
        },
        "scientific_requirements": raw.get("scientific_requirements"),
        "manager_gold_commit": raw.get("manager_gold_commit") or "8b2f48ae",
    }


def _rss_fields(res: Any) -> tuple:
    """Support RSS results as attrs object or plain dict."""
    if res is None:
        return (None, None, "NONE", [])
    if isinstance(res, dict):
        return (
            res.get("rss"),
            res.get("rs_high"),
            res.get("confidence") or "NONE",
            list(res.get("triggers") or []),
        )
    rss = getattr(res, "rss", None)
    rs_high = getattr(res, "rs_high", None)
    conf = getattr(res, "confidence", None)
    trig = getattr(res, "triggers", None)
    return (
        rss,
        rs_high,
        (conf if conf not in (None, "") else "NONE"),
        list(trig or []),
    )




def _compute_bundle_therapy_fit_v4(body: Optional[BundleRequest], l1_data: Dict[str, Any]) -> Dict[str, Any]:
    """Compute unified Therapy Fit v4 (Two-Door Arbiter + Signed 8D Bilinear Decoder) for /bundle."""
    from api.services.therapy_fit_v4.schemas import (
        TherapyFitV4Request,
        Tier1GenomicInput,
        Tier2TranscriptomicInput,
        Tier3KineticsInput,
        PGxProfile,
    )
    from api.services.therapy_fit_v4.engine import score_therapy_fit_v4

    if body and getattr(body, "therapy_fit_v4_request", None):
        req_v4 = TherapyFitV4Request(**body.therapy_fit_v4_request)
        return score_therapy_fit_v4(req_v4).model_dump()

    expr = (getattr(body, "expression_data", None) or {}) if body else {}
    post_h = getattr(body, "post_H_clean", None) if body else None
    if post_h is None and isinstance(expr, dict) and "post_H_clean" in expr:
        post_h = float(expr["post_H_clean"])
    post_s_sen = getattr(body, "post_S_sen", None) if body else None
    if post_s_sen is None and isinstance(expr, dict) and "post_S_sen" in expr:
        post_s_sen = float(expr["post_S_sen"])
    post_ddr = getattr(body, "post_DDR", None) if body else None
    if post_ddr is None and isinstance(expr, dict) and "post_DDR" in expr:
        post_ddr = float(expr["post_DDR"])
    post_bcl2a1 = getattr(body, "post_BCL2A1_z", None) if body else None
    delta_mcl1 = getattr(body, "delta_MCL1_z", None) if body else None
    post_emt = getattr(body, "post_EMT_z", None) if body else None
    parp1_z = getattr(body, "parp1_rna_z", None) if body else None
    if parp1_z is None and isinstance(expr, dict) and "PARP1" in expr:
        parp1_z = float(expr["PARP1"])

    ca125_hist = (getattr(body, "ca125_history", None) or []) if body else []
    kelim_k = getattr(body, "kelim_k", None) if body else None
    ca125_base = getattr(body, "ca125_baseline", None) if body else None
    if ca125_base is None and ca125_hist and isinstance(ca125_hist[0], dict) and ca125_hist[0].get("value") is not None:
        ca125_base = float(ca125_hist[0]["value"])
    kelim_cat: str = "unknown"
    if kelim_k is not None:
        kelim_cat = "unfavorable" if float(kelim_k) < 1.0 else "favorable"

    s3_score = getattr(body, "s3_score", None) if body else None
    cancer_type = (getattr(body, "cancer_type", None) if body else None) or "hgsoc"

    def _z_field(attr_name: str, gene_key: str) -> Optional[float]:
        val = getattr(body, attr_name, None) if body else None
        if val is not None:
            return float(val)
        if isinstance(expr, dict):
            if attr_name in expr and expr[attr_name] is not None:
                return float(expr[attr_name])
            if gene_key in expr and expr[gene_key] is not None and getattr(body, "expression_transform", None) == "zscore":
                return float(expr[gene_key])
        return None

    is_post_nact = post_h is not None or (post_s_sen is not None and post_s_sen > 0.8242)
    from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE

    l1_muts_raw = ((l1_data.get("inputs_used") or {}).get("mutations")) or []
    ayesha_muts = [
        dict(m)
        for m in list(AYESHA_BASE_PROFILE.get("germline_mutations") or [])
        + list(AYESHA_BASE_PROFILE.get("somatic_mutations") or [])
        if isinstance(m, dict)
    ]
    t1_mutations: List[Dict[str, Any]] = (
        [dict(m) for m in l1_muts_raw if isinstance(m, dict)]
        if isinstance(l1_muts_raw, list) and l1_muts_raw
        else ayesha_muts
    )
    prior_platinum_cycles = 0
    for hx in AYESHA_BASE_PROFILE.get("treatment_history") or []:
        if not isinstance(hx, dict):
            continue
        blob = f"{hx.get('regimen') or ''} {hx.get('cycle') or ''}".lower()
        if "carboplatin" in blob or "cisplatin" in blob or "platinum" in blob:
            if "4" in str(hx.get("cycle") or ""):
                prior_platinum_cycles = max(prior_platinum_cycles, 4)
    ayesha_tc = AYESHA_BASE_PROFILE.get("tumor_context") or {}
    eff_seq_scoring = (((l1_data.get("efficacy") or {}).get("provenance") or {}).get("sequence_scoring")) or {}
    live_seq_scores: List[Dict[str, Any]] = [
        dict(s) for s in (eff_seq_scoring.get("scored_variants") or []) if isinstance(s, dict)
    ]
    if not live_seq_scores:
        mut_by_gene = {
            str(m.get("gene") or "").strip().upper(): m
            for m in t1_mutations
            if isinstance(m, dict) and m.get("gene")
        }
        for es in ((l1_data.get("synthetic_lethality") or {}).get("essentiality_scores") or []):
            if not isinstance(es, dict):
                continue
            g_sym = str(es.get("gene") or "").strip().upper()
            fl = es.get("flags") or {}
            cal_pct = fl.get("evo2_calibrated_disruption")
            if cal_pct is None:
                cal_pct = es.get("sequence_disruption")
            t_nats = fl.get("evo2_delta_nats")
            if g_sym and (cal_pct is not None or t_nats is not None):
                live_seq_scores.append(
                    {
                        "gene": g_sym,
                        "variant": dict(mut_by_gene.get(g_sym) or {"gene": g_sym}),
                        "sequence_disruption": float(es.get("sequence_disruption") or cal_pct or 0.0),
                        "calibrated_seq_percentile": float(cal_pct) if cal_pct is not None else None,
                        "total_delta_nats": float(t_nats) if t_nats is not None else None,
                        "scoring_strategy": {"total_delta_nats": float(t_nats) if t_nats is not None else None},
                    }
                )
    req_v4 = TherapyFitV4Request(
        patient_id="AK",
        cancer_type=cancer_type,
        stage="IVB",
        patient_country=AYESHA_BASE_PROFILE.get("country"),
        patient_location=AYESHA_BASE_PROFILE.get("location"),
        tier1_dna=Tier1GenomicInput(
            mutations=t1_mutations,
            seq_scores=live_seq_scores,
            mbd4_lof=True,
            mbd4_hgvs_c="c.1293delA",
            tp53_mut=True,
            tp53_variant="p.R175H",
            brca_wt=True,
            s3_score=s3_score,
            msi_status=str(ayesha_tc.get("msi_status") or "MSS"),
            pdl1_status=ayesha_tc.get("pd_l1_status"),
            pdl1_cps=ayesha_tc.get("pd_l1_cps"),
            folr1_ihc_status=ayesha_tc.get("folr1_ihc_status"),
            folr1_ihc_pct=ayesha_tc.get("folr1_ihc_pct"),
            pgx=PGxProfile(dpyd="WT", ugt1a1="*1/*1"),
        ),
        tier2_rna=Tier2TranscriptomicInput(
            timepoint="post_nact" if is_post_nact else "pre_treatment",
            post_H_clean=post_h,
            post_S_sen=post_s_sen,
            post_DDR=post_ddr,
            post_BCL2A1_z=post_bcl2a1,
            delta_MCL1_z=delta_mcl1,
            post_EMT_z=post_emt,
            z_BCL2L1=_z_field("z_BCL2L1", "BCL2L1"),
            z_MCL1=_z_field("z_MCL1", "MCL1"),
            z_PMAIP1=_z_field("z_PMAIP1", "PMAIP1"),
            z_VDR=_z_field("z_VDR", "VDR"),
            z_RXRA=_z_field("z_RXRA", "RXRA"),
            z_EPHA2=_z_field("z_EPHA2", "EPHA2"),
            z_SRC=_z_field("z_SRC", "SRC"),
            z_FERMT2=_z_field("z_FERMT2", "FERMT2"),
            z_PTK2=_z_field("z_PTK2", "PTK2"),
            z_YES1=_z_field("z_YES1", "YES1"),
            z_WWTR1=_z_field("z_WWTR1", "WWTR1"),
            z_RICTOR=_z_field("z_RICTOR", "RICTOR"),
            z_TUBB3=_z_field("z_TUBB3", "TUBB3"),
            z_FOLR1=_z_field("z_FOLR1", "FOLR1"),
            z_CDH6=_z_field("z_CDH6", "CDH6"),
            z_TACSTD2=_z_field("z_TACSTD2", "TACSTD2"),
            z_SLFN11=_z_field("z_SLFN11", "SLFN11"),
            z_TOP1=_z_field("z_TOP1", "TOP1"),
            z_ABCB1=_z_field("z_ABCB1", "ABCB1"),
            z_FAP=_z_field("z_FAP", "FAP"),
            z_CXCL10=_z_field("z_CXCL10", "CXCL10"),
            parp1_rna_z=parp1_z,
            hobit_gnly_score=getattr(body, "hobit_gnly_score", None) if body else None,
            ceacam5_expr=getattr(body, "ceacam5_expr", None) if body else None,
            top1_slfn11_score=getattr(body, "top1_slfn11_score", None) if body else None,
        ),
        tier3_kinetics=Tier3KineticsInput(
            ca125_baseline=ca125_base,
            kelim_k=kelim_k,
            kelim_category=kelim_cat,
            ca125_series=ca125_hist,
            bevacizumab_contraindicated_reason=AYESHA_BASE_PROFILE.get("bevacizumab_contraindicated_reason"),
            prior_platinum_cycles=prior_platinum_cycles or None,
            folr1_ihc_status=ayesha_tc.get("folr1_ihc_status"),
            folr1_ihc_pct=ayesha_tc.get("folr1_ihc_pct"),
        ),
    )
    return score_therapy_fit_v4(req_v4).model_dump()


async def build_therapy_fit_bundle_response(
    *,
    level: str,
    scenario_id: Optional[str],
    l3_scenario_id: Optional[str],
    include_synthetic_lethality: bool,
    ctdna_status_override: Optional[str],
    efficacy_mode: str,
    body: BundleRequest,
) -> Dict[str, Any]:
    """Build the full `/bundle` dict (levels + top-level legacy fields)."""

    br.lazy_load_bundle_services()

    lvl = (level or "all").lower()
    mode = str(efficacy_mode or "fast").strip().lower()
    efficacy_options_override: Dict[str, Any] = {}
    if mode == "comprehensive":
        efficacy_options_override = {
            "fast": False,
            "include_evidence": True,
            "include_insights": True,
        }

    levels = ["l1", "l2", "l3"] if lvl == "all" else [lvl]
    out: Dict[str, Any] = {}

    try:
        bundle_tf_timeout = float(os.getenv("AYESHA_BUNDLE_THERAPY_FIT_TIMEOUT_SECONDS", "22"))
    except Exception:
        bundle_tf_timeout = 22.0
    try:
        bundle_sl_timeout = float(os.getenv("AYESHA_BUNDLE_SL_TIMEOUT_SECONDS", "120"))
    except Exception:
        bundle_sl_timeout = 120.0

    for lk in levels:
        try:
            profile = build_profile_for_level(lk, scenario_id=scenario_id, l3_scenario_id=l3_scenario_id)

            # Single upfront VEP normalization: one resolution pass feeding BOTH
            # efficacy and synthetic_lethality. Raises 422 LOCUS_MISMATCH.
            variant_normalization_receipt = await normalize_profile_variants_grch38(profile)

            if ctdna_status_override and profile.get("tumor_context"):
                profile["tumor_context"]["ctdna_status"] = ctdna_status_override

            expression_contract = None
            if body and body.expression_data:
                units = (body.expression_units or "").upper().strip() or None
                transform = (body.expression_transform or "raw").lower().strip()
                spe_io_compatible = {"TPM", "LOG2_TPM_PLUS1"}
                units_ok_for_spe_io = units in spe_io_compatible if units else False

                profile["expression_data"] = body.expression_data
                profile["expression_units"] = units
                profile["expression_transform"] = transform
                if profile.get("tumor_context") is not None:
                    profile["tumor_context"]["expression"] = body.expression_data
                    profile["tumor_context"]["expression_units"] = units

                if units is None:
                    expr_status = "PRESENT_UNITS_UNKNOWN"
                elif units_ok_for_spe_io:
                    expr_status = "OK"
                else:
                    expr_status = "PRESENT_UNUSABLE_UNITS"

                expression_contract = {
                    "status": expr_status,
                    "units": units,
                    "transform": transform,
                    "gene_count": len(body.expression_data),
                    "intended_consumers": ["kill_chain_slc31a1"],
                    "spe_io_eligible": units_ok_for_spe_io,
                    "note": (
                        "SPE and IO profile card require TPM or LOG2_TPM_PLUS1. "
                        "Kill-chain single-gene hooks (SLC31A1) accept LOG2FC. "
                        "Provide expression_units to enable SPE/IO consumers."
                    )
                    if not units_ok_for_spe_io
                    else "Expression wired into SPE and IO profile card consumers.",
                }
                logger.info(
                    "[Bundle/Expression] status=%s units=%s transform=%s genes=%s",
                    expr_status,
                    units,
                    transform,
                    len(body.expression_data),
                )

            if _bundle_skip_spe_efficacy(mode):
                efficacy = _minimal_efficacy_for_bundle(profile, lk.upper())
                logger.info("[Bundle] skipped SPE/WIWFM (v4-primary) level=%s mode=%s", lk, mode)
            else:
                try:
                    efficacy = await asyncio.wait_for(
                        run_therapy_fit_analysis(
                            profile,
                            lk.upper(),
                            is_preview=(lk != "l1"),
                            efficacy_options_override=efficacy_options_override,
                        ),
                        timeout=bundle_tf_timeout,
                    )
                except asyncio.TimeoutError:
                    logger.warning(
                        "[Bundle] therapy_fit timeout level=%s after %.1fs — returning degraded efficacy",
                        lk,
                        bundle_tf_timeout,
                    )
                    comp = calculate_completeness_level(profile)
                    efficacy = {
                        "error": f"therapy_fit_timeout_after_{int(bundle_tf_timeout)}s",
                        "level": lk.upper(),
                        "drugs": [],
                        "mutations_used": build_mutations_for_api(profile),
                        "tumor_context_used": build_tumor_context_for_api(profile),
                        "completeness": comp,
                        "pathway_scores": {},
                        "provenance": {
                            "status": "degraded_timeout",
                            "timeout_seconds": bundle_tf_timeout,
                        },
                        "analysis_date": datetime.now().isoformat(),
                    }

            sl_payload = None
            if include_synthetic_lethality:
                try:
                    sl_payload = await asyncio.wait_for(
                        _run_sl_bundle(
                            profile,
                            include_explanations=False,
                            rs_features=(getattr(body, "rs_features", None) if body else None),
                        ),
                        timeout=bundle_sl_timeout,
                    )
                except asyncio.TimeoutError:
                    logger.warning(
                        "[Bundle] SL timeout level=%s after %.1fs",
                        lk,
                        bundle_sl_timeout,
                    )
                    sl_payload = {
                        "error": f"synthetic_lethality_timeout_after_{int(bundle_sl_timeout)}s",
                        "provenance": {"status": "timeout"},
                    }
                except Exception as exc:
                    sl_payload = {"error": str(exc), "provenance": {"status": "failed"}}

            ca125_for_gate = (body.ca125_history or []) if body else []
            resistance_gate = await compute_resistance_gate(
                profile,
                ca125_history=ca125_for_gate,
            )
            merge_kill_chain_into_resistance_gate(lk, body, resistance_gate)

            rss_result = None
            if body and body.rss_inputs:
                rs = br.rss_service
                try:
                    rss_result = rs.compute_rss(**body.rss_inputs) if rs else None
                    rss_val, rss_high, _rss_conf, rss_triggers = _rss_fields(rss_result)
                    if rss_val is not None:
                        mech_vec = profile.get("sae_mechanism_vector") or {}
                        mech_vec["rss"] = rss_val
                        profile["sae_mechanism_vector"] = mech_vec
                        logger.info(
                            "[Bundle/RSS] rss=%s rs_high=%s triggers=%s",
                            rss_val,
                            rss_high,
                            rss_triggers,
                        )
                except TypeError as exc:
                    logger.warning("[Bundle/RSS] compute_rss failed (bad inputs): %s", exc)

            io_harm_data = None
            if lk == "l1":
                try:
                    io_harm_data = compute_io_harm_prevention(profile, efficacy)
                    if io_harm_data:
                        logger.info(
                            "[Bundle/IO] decision=%s",
                            (io_harm_data.get("decision_result") or {}).get("decision", "N/A"),
                        )
                except Exception as exc:
                    logger.warning("[Bundle/IO] io_harm_prevention failed: %s", exc)

            raw_drugs = efficacy.get("drugs") or []
            drugs_with_fit = apply_therapy_fit_adjustment(raw_drugs, resistance_gate)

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
                except Exception as exc:
                    sl_bridge_payload = {"error": str(exc), "bridge_version": "v3.0"}

            treatment_ranking = None
            try:
                from api.services.ayesha_fit.treatment_ranking import build_treatment_ranking

                treatment_ranking = build_treatment_ranking(
                    efficacy_drugs=drugs_with_fit,
                    sl_payload=sl_payload if isinstance(sl_payload, dict) else None,
                    profile=profile,
                    include_excluded_details=False,
                )
            except Exception as exc:
                logger.warning("[Bundle] treatment_ranking projection failed: %s", exc)
                treatment_ranking = {
                    "contract_version": "treatment_ranking_v1",
                    "error": str(exc),
                    "recommended": [],
                    "contextual": [],
                    "manuscript_candidate_axes": [],
                    "excluded_summary": {"total": 0, "counts_by_reason": {}},
                    "provenance": {"raw_efficacy_unchanged": True, "status": "failed"},
                }

            mutations_used = efficacy.get("mutations_used") or []
            tumor_context_used = efficacy.get("tumor_context_used") or {}
            germline_status_used = str(profile.get("germline_status") or "unknown")

            efficacy_wire: Dict[str, Any] = {
                "drugs": drugs_with_fit,
                **normalize_pathway_scores_with_meta(efficacy.get("pathway_scores", {})),
                "provenance": efficacy.get("provenance", {}) or {},
                "honesty": efficacy.get("honesty"),
            }
            if efficacy.get("error"):
                efficacy_wire["error"] = efficacy.get("error")

            level_out: Dict[str, Any] = {
                "is_preview": bool(lk != "l1"),
                "effective_assembly": _infer_effective_assembly(
                    profile, mutations_used, tumor_context_used
                ),
                "inputs_used": {
                    "mutations": mutations_used,
                    "tumor_context": tumor_context_used,
                    "germline_status": germline_status_used,
                    "variant_normalization": variant_normalization_receipt,
                },
                "efficacy": efficacy_wire,
                "treatment_ranking": treatment_ranking,
                "resistance_gate": resistance_gate,
                "synthetic_lethality": sl_payload,
                "sl_therapy_bridge": sl_bridge_payload,
                "completeness": efficacy.get("completeness"),
                "expression_contract": expression_contract,
                "rss": (
                    dict(
                        zip(
                            ("rss", "rs_high", "confidence", "triggers"),
                            _rss_fields(rss_result),
                        )
                    )
                    if lk == "l1"
                    else None
                ),
            }
            if io_harm_data is not None:
                level_out["io_harm_prevention"] = io_harm_data
            out[lk.upper()] = level_out
        except HTTPException:
            # LOCUS_MISMATCH / REF_MISMATCH are hard stops — never degrade them into a
            # silently skipped level.
            raise
        except Exception as exc:
            logger.error("Bundle level %s failed: %s", lk, exc)
            continue

    l1_data = out.get("L1", {})
    tc = l1_data.get("inputs_used", {}).get("tumor_context") or {}
    patient_context: Dict[str, Any] = dict(tc) if isinstance(tc, dict) else {}
    gs_l1 = l1_data.get("inputs_used", {}).get("germline_status")
    if gs_l1:
        patient_context["germline_status"] = gs_l1
    if "completeness_score" not in patient_context:
        comp_obj = l1_data.get("completeness")
        if isinstance(comp_obj, dict):
            patient_context["completeness_score"] = comp_obj.get("completeness_score")

    from api.services.tumor_marker_kinetics.models import (
        TUMOR_MARKER_KINETICS_CONTRACT_VERSION as _TMK_VERSION,
    )
    from api.services.tumor_marker_kinetics.serializer import (
        serialize_axis_contract as _tmk_serialize_axis_contract,
    )

    tf_v4 = _compute_bundle_therapy_fit_v4(body, l1_data)
    v4_ranked = tf_v4.get("bedside_clinical_drugs") or []
    if out.get("L1"):
        eff = out["L1"].setdefault("efficacy", {})
        eff_drugs: List[Dict[str, Any]] = []
        for row in v4_ranked:
            if not isinstance(row, dict):
                continue
            name = row.get("drug_name") or row.get("drug") or row.get("name") or row.get("compound")
            if not name:
                continue
            receipts = row.get("statistical_receipts") if isinstance(row.get("statistical_receipts"), dict) else {}
            q_val = receipts.get("bh_q") or receipts.get("q") or row.get("q_value")
            eff_drugs.append(
                {
                    "name": str(name),
                    "drug_name": str(name),
                    "drug_class": row.get("drug_class"),
                    "door": row.get("door"),
                    "fda_approved": row.get("fda_approved"),
                    "efficacy_score": float(
                        row.get("composite_score") or row.get("score") or row.get("efficacy_score") or 0.0
                    ),
                    "bilinear_8d_score": float(row.get("bilinear_8d_score") or 0.0),
                    "confidence": float(
                        row.get("confidence")
                        or ((1.0 - float(q_val)) if q_val is not None and float(q_val) <= 1.0 else 0.85)
                    ),
                    "bh_q": q_val,
                    "evidence_tier": row.get("gate_status") or row.get("evidence_tier") or row.get("tier") or "pillar_e_v14",
                    "evidence_summary": row.get("evidence_summary"),
                    "badges": row.get("badges") or [row.get("door") or "DOOR_1", row.get("gate_status") or "PILLAR_E_V14"],
                    "statistical_receipts": receipts,
                    "provenance": {
                        "source": "therapy_fit_v4.pillar_e_v14",
                        **(row.get("provenance") if isinstance(row.get("provenance"), dict) else {}),
                    },
                }
            )
        if eff.get("drugs"):
            eff["spe_drugs"] = list(eff["drugs"])
        eff["drugs"] = eff_drugs
        prov = eff.setdefault("provenance", {})
        if isinstance(prov, dict):
            prov["drugs_source"] = "therapy_fit_v4.bedside_clinical_drugs"
            prov["pillar_e_v14"] = True
    sae_next_hit = _load_sae_next_hit_trajectory()
    three_compartment = _build_three_compartment_from_body(body)
    payload: Dict[str, Any] = {
        "contract_version": "v2.0",
        "therapy_fit_v4": tf_v4,
        "door_state": tf_v4.get("active_door"),
        "ranked_drugs": tf_v4.get("ranked_drugs", []),
        "bedside_clinical_drugs": tf_v4.get("bedside_clinical_drugs", []),
        "preclinical_mechanistic_probes": tf_v4.get("preclinical_mechanistic_probes", []),
        "exploratory_fdr_failed_drugs": tf_v4.get("exploratory_fdr_failed_drugs", []),
        "hammer_and_anvil_protocol": tf_v4.get("hammer_and_anvil_protocol"),
        "bevacizumab_add_on_gate": (tf_v4.get("pan_cancer_routing") or {}).get("bevacizumab_add_on_gate"),
        "ranked_trials_8d": tf_v4.get("ranked_trials_8d", []),
        "contraindicated_blacklist": tf_v4.get("blacklisted_drugs", []),
        "not_assessable_drugs": tf_v4.get("not_assessable_drugs", []),
        "tumor_marker_kinetics": _tmk_serialize_axis_contract(),
        "tumor_marker_kinetics_contract_version": _TMK_VERSION,
        "patient_id": "AK",
        "requested_levels": [k.upper() for k in levels],
        "generated_at": datetime.now().isoformat(),
        "levels": out,
        "tests_needed": determine_required_tests(build_profile_for_level("l1")),
        "patient_context": patient_context,
        "synthetic_lethality": l1_data.get("synthetic_lethality"),
        "sl_status": (
            "deferred" if not include_synthetic_lethality
            else "error" if isinstance(l1_data.get("synthetic_lethality"), dict) and l1_data["synthetic_lethality"].get("error")
            else "computed" if l1_data.get("synthetic_lethality")
            else "unavailable"
        ),
        # MBD4 CpG→TpG forward trajectory + ctDNA subclonal interceptor (RUO)
        "sae_next_hit_trajectory": sae_next_hit,
    }
    if three_compartment is not None:
        payload["three_compartment"] = three_compartment

    if _env_truthy("AYESHA_BUNDLE_SKIP_UNIFIED_ML"):
        payload["unified_ml"] = {
            "skipped": True,
            "reason": "AYESHA_BUNDLE_SKIP_UNIFIED_ML",
            "ruo": True,
        }
    else:
        from api.ml.unified_ml_bundle_stages import build_unified_ml_bundle_stages

        cn_segments = getattr(body, "cn_segments", None) if body else None
        cn_timing = getattr(body, "cn_specimen_timing", None) if body else None
        include_tc = bool(getattr(body, "include_three_compartment", False)) if body else False
        payload["unified_ml"] = build_unified_ml_bundle_stages(
            cn_segments=cn_segments,
            cn_specimen_timing=cn_timing,
            therapy_fit_v4=tf_v4,
            three_compartment=three_compartment,
            include_three_compartment=include_tc,
        )
    return payload
