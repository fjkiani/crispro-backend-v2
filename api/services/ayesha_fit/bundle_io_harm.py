"""IO harm prevention section for Therapy Fit bundle (IO engine + SPE gates)."""

import logging
from typing import Any, Dict, Optional

from api.services.ayesha_fit import bundle_runtime as br

logger = logging.getLogger(__name__)


def compute_io_harm_prevention(
    profile: Dict[str, Any],
    efficacy: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """
    Compute IO harm prevention for the bundle.

    Frontend reads: bundle.io_harm_prevention with decision_result,
    biomarker_drivers, io_profile_card, safety_gate. Returns None if IO modules missing.
    """
    br.lazy_load_bundle_services()

    io_gate = br.io_risk_benefit_gate
    spe_score_patient = br.spe_score_patient
    spe_ctx_cls = br.SPEContext
    io_profile_card = br.io_profile_card

    if not io_gate:
        return None

    tumor_ctx = profile.get("tumor_context") or {}
    cancer_type = tumor_ctx.get("cancer_type", "").lower()
    tmb = tumor_ctx.get("tmb")
    msi_status = tumor_ctx.get("msi_status")

    tmb_h = tmb is not None and float(tmb) >= 20
    msi_h = msi_status and str(msi_status).upper() in ("MSI-H", "MSI-HIGH")

    pathway_scores = efficacy.get("pathway_scores") or {}
    io_score = pathway_scores.get("io") or pathway_scores.get("IO")
    p_resp = float(io_score) if io_score is not None else None

    regimen_key = "neopembrov_nactp"
    if "melanoma" in cancer_type:
        regimen_key = "nivo_monotherapy_melanoma"
    elif "ovarian" in cancer_type or "hgsoc" in cancer_type:
        regimen_key = "pembro_monotherapy_ovarian"

    if p_resp is None:
        return {
            "decision_result": {
                "decision": "AWAITING_DATA",
                "p_resp": None,
                "rationale": (
                    "Insufficient data for IO response prediction. RNA sequencing data required."
                ),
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
                "reason": (
                    "Conservative gating active — IO boost requires "
                    "TMB-H (≥20 mut/Mb) or MSI-H."
                ),
            },
        }

    try:
        spe_ctx = None
        if spe_score_patient and spe_ctx_cls:
            try:
                germline = profile.get("germline") or {}
                germline_mutations = germline.get("mutations") or []
                mbd4_silent = any(
                    m.get("gene", "").upper() == "MBD4"
                    and m.get("classification", "").lower() == "pathogenic"
                    for m in germline_mutations
                )
                ccne1_amp = False

                expr_data = profile.get("expression_data")
                expr_units_for_spe = (profile.get("expression_units") or "").upper()
                spe_io_units = {"TPM", "LOG2_TPM_PLUS1"}
                expr_ok_for_spe = (
                    expr_data
                    and isinstance(expr_data, dict)
                    and (not expr_units_for_spe or expr_units_for_spe in spe_io_units)
                )
                if expr_data and not expr_ok_for_spe and expr_units_for_spe:
                    logger.warning(
                        "[IO/SPE] expression_units=%r incompatible with SPE; running without expression",
                        expr_units_for_spe,
                    )
                if expr_ok_for_spe:
                    spe_result = spe_score_patient(
                        expr=expr_data,
                        ccne1_amp=ccne1_amp,
                        mbd4_silent=mbd4_silent,
                    )
                else:
                    spe_result = spe_score_patient(
                        expr=None,
                        ccne1_amp=ccne1_amp,
                        mbd4_silent=mbd4_silent,
                    )

                spe_ctx = spe_ctx_cls(
                    spe_tier=spe_result.tier,
                    spe_composite=spe_result.spe_composite,
                    m2_risk_score=spe_result.m2_risk_score,
                    metformin_score=spe_result.metformin_score,
                    mbd4_silent=spe_result.mbd4_silent,
                    ccne1_amp=spe_result.ccne1_amp,
                    gate_status=spe_result.gate_status,
                )
                logger.info(
                    "[IO/SPE] tier=%s composite=%.3f gate=%s",
                    spe_result.tier,
                    spe_result.spe_composite,
                    spe_result.gate_status,
                )
            except Exception as spe_e:
                logger.warning("[IO/SPE] SPE scoring failed: %s", spe_e)

        decision = io_gate(
            p_resp=p_resp,
            regimen_key=regimen_key,
            spe_context=spe_ctx,
        )
        decision_dict = {
            "decision": decision.decision,
            "p_resp": decision.p_resp,
            "p_resp_ci": decision.p_resp_ci,
            "ncb_score": decision.ncb_score,
            "regimen_name": decision.regimen,
            "thresholds_used": decision.thresholds_used,
            "rationale": decision.rationale,
            "provenance": decision.provenance,
            "spe_tier": decision.spe_tier,
            "spe_gate_status": decision.spe_gate_status,
            "tme_explanation": decision.tme_explanation,
            "combination_hypothesis": decision.combination_hypothesis,
        }
    except Exception as e:
        logger.warning("[IO/Gate] evaluate_io_risk_benefit failed: %s", e)
        decision_dict = {
            "decision": "ERROR",
            "p_resp": p_resp,
            "rationale": f"Gate computation failed: {str(e)}",
            "regimen_name": regimen_key,
        }

    io_profile = None
    expression_data = profile.get("expression_data")
    io_expr_units = (profile.get("expression_units") or "").upper()
    io_units_ok = not io_expr_units or io_expr_units in {"TPM", "LOG2_TPM_PLUS1"}
    if io_profile_card and expression_data and isinstance(expression_data, dict) and io_units_ok:
        try:
            ct_label = tumor_ctx.get("cancer_type", "Unknown")
            io_profile = io_profile_card(expr_data=expression_data, cancer_type=ct_label)
        except Exception as e:
            logger.warning("[IO/ProfileCard] generate_io_profile_card failed: %s", e)

    biomarker_drivers = None
    if p_resp is not None:
        biomarker_drivers = {
            "io_pathway_score": {
                "value": p_resp,
                "label": "IO Pathway Composite",
                "description": (
                    "Composite score from tumor immune microenvironment profiling"
                ),
            },
        }

    out: Dict[str, Any] = {
        "decision_result": decision_dict,
        "biomarker_drivers": biomarker_drivers,
        "checkpoint_expression": None,
        "io_profile_card": io_profile,
        "safety_gate": {
            "active": True,
            "tmb_h": tmb_h,
            "msi_h": msi_h,
            "io_boost_allowed": tmb_h or msi_h,
            "reason": (
                "IO boost unlocked — TMB-H detected."
                if tmb_h
                else "IO boost unlocked — MSI-H detected."
                if msi_h
                else (
                    "Conservative gating active — IO boost requires "
                    "TMB-H (≥20 mut/Mb) or MSI-H."
                )
            ),
        },
    }

    # v12 expression block (contract-backed ICI bulk when io_v12_context set)
    if expression_data and isinstance(expression_data, dict):
        try:
            from api.services.ayesha_fit.io_harm_v12 import compute_io_v12_expression_block

            v12 = compute_io_v12_expression_block(profile, expression_data)
            out["io_harm_v12"] = v12
            out["e_effector_hobit_gnly"] = v12.get("e_effector_hobit_gnly")
            out["s_triad_helper_treg"] = v12.get("s_triad_helper_treg")
            out["post_nact_cxcl10_mfap4_barrier"] = v12.get(
                "post_nact_cxcl10_mfap4_barrier"
            )
            if v12.get("io_monotherapy_risk_flag"):
                out["io_monotherapy_risk_flag"] = v12["io_monotherapy_risk_flag"]
                out["nominated_regimens"] = v12.get("nominated_regimens", [])
                dr = out.get("decision_result") or {}
                dr["v12_risk_flag"] = v12["io_monotherapy_risk_flag"]
                out["decision_result"] = dr
        except Exception as v12_e:
            logger.warning("[IO/v12] expression block failed: %s", v12_e)

    return out
