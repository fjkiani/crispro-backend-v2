"""Kill-chain attachment for Therapy Fit `/bundle` (CA-125 / HRD / ancillary signals)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, Optional

from api.services.ayesha_fit import bundle_runtime as br

if TYPE_CHECKING:
    from api.schemas.ayesha_therapy_fit_bundle import BundleRequest

logger = logging.getLogger(__name__)


def merge_kill_chain_into_resistance_gate(
    lk: str,
    body: Optional["BundleRequest"],
    resistance_gate: Dict[str, Any],
    *,
    baseline_fallback_date: str = "2024-01-01",
) -> None:
    """
    Mutate resistance_gate with kill-chain fields when L1 + ca125_history present.

    Caller must invoke ``bundle_runtime.lazy_load_bundle_services()`` first so
    ``KillChainPolicy`` and ``normalize_ca125_series`` resolve.
    """
    if lk == "l1" and body and body.ca125_history:
        raw_series = body.ca125_history or []
        normalize = br.normalize_ca125_series
        normalized = (
            normalize(
                raw_series,
                baseline_date=body.ca125_baseline_date or baseline_fallback_date,
            )
            if normalize and raw_series
            else []
        )

        if normalized:
            kc_cls = br.KillChainPolicy
            if not kc_cls:
                logger.warning("[Bundle/KillChain] KillChainPolicy not available, skipping")
                return

            kill_chain = kc_cls(patient_id="AK")
            for pt in normalized:
                kill_chain.add_ca125(value=pt["value"], date=pt["date"])

            for hrd in body.hrd_history or []:
                if not isinstance(hrd, dict):
                    continue
                try:
                    kill_chain.add_hrd_event(
                        hrd_score=float(hrd["hrd_score"]),
                        repair_capacity=float(hrd["repair_capacity"]),
                        date=str(hrd["date"])[:10],
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    logger.warning("[Bundle/KillChain] hrd_history item skipped: %s", exc)

            if body.slfn11_methylation_beta is not None:
                kill_chain.set_slfn11_prior(methylation_beta=body.slfn11_methylation_beta)
            else:
                kill_chain.set_slfn11_prior(use_population_prior=True)

            if body.ctdna_data and isinstance(body.ctdna_data, dict):
                kill_chain.add_ctdna_signal(
                    detected=body.ctdna_data.get("detected", False),
                    tier=str(body.ctdna_data.get("tier", "LOW")),
                    trend=str(body.ctdna_data.get("trend", "stable")),
                )

            if body.variant_genes:
                rc = kill_chain.get_resistance_class(body.variant_genes)
                if rc != "UNKNOWN":
                    logger.info("[Bundle/KillChain] resistance_class=%s", rc)

            # Evo2+Gates C_PHENOCOPY / D_RESISTANT → 2-of-N genomic pathogenicity
            try:
                from api.services.ayesha_fit.constants import AYESHA_BASE_PROFILE

                ddr_genes: list = []
                for vg in body.variant_genes or []:
                    if isinstance(vg, dict) and vg.get("gene"):
                        ddr_genes.append(str(vg["gene"]).upper())
                if not ddr_genes:
                    for m in (
                        list(AYESHA_BASE_PROFILE.get("germline_mutations") or [])
                        + list(AYESHA_BASE_PROFILE.get("somatic_mutations") or [])
                    ):
                        if isinstance(m, dict) and m.get("gene"):
                            ddr_genes.append(str(m["gene"]).upper())
                hrd_sum = None
                if body.hrd_history:
                    try:
                        hrd_sum = float(body.hrd_history[-1].get("hrd_score"))
                    except (TypeError, ValueError, AttributeError, KeyError):
                        hrd_sum = None
                # AK default when no HRD series: LOH-unknown → HRD-low → D_RESISTANT
                if hrd_sum is None:
                    hrd_sum = 0.0
                evo2_result = kill_chain.apply_evo2_gate(
                    ddr_mutations=ddr_genes,
                    hrd_sum=hrd_sum,
                )
                resistance_gate["evo2_gate"] = evo2_result.get("evo2_gate")
                resistance_gate["kill_chain_active_signals"] = evo2_result.get(
                    "active_signals"
                )
                if evo2_result.get("resistance_event"):
                    resistance_gate["kill_chain_resistance_event"] = evo2_result[
                        "resistance_event"
                    ]
                logger.info(
                    "[Bundle/KillChain] evo2_gate=%s state=%s",
                    (evo2_result.get("evo2_gate") or {}).get("scenario_code"),
                    evo2_result.get("state"),
                )
            except Exception as exc:
                logger.warning("[Bundle/KillChain] apply_evo2_gate skipped: %s", exc)

            if body.nrf2_pathway_active is not None:
                kill_chain.add_nrf2_signal(triggered=body.nrf2_pathway_active)

            if body.expression_data and "SLC31A1" in body.expression_data:
                try:
                    kill_chain.add_slc31a1_signal(
                        log2fc=float(body.expression_data["SLC31A1"]),
                    )
                except (TypeError, ValueError) as exc:
                    logger.warning("[Bundle/KillChain] SLC31A1 expression skipped: %s", exc)

            for rc_entry in body.repair_capacity_history or []:
                if not isinstance(rc_entry, dict):
                    continue
                try:
                    kill_chain.add_repair_shift(
                        repair_capacity=float(rc_entry["value"]),
                        date=str(rc_entry["date"])[:10],
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    logger.warning("[Bundle/KillChain] repair_capacity item skipped: %s", exc)

            kc_state = kill_chain.state.value
            kc_score, kc_is_default, _ = kill_chain.get_resistance_risk_score()
            logger.info(
                "[Bundle/KillChain] attached — ca125_points=%s state=%s conclusion_is_default=%s",
                len(normalized),
                kc_state,
                kc_is_default,
            )
            br.attach_kill_chain_fields(
                resistance_gate,
                kc_state=kc_state,
                kc_score=kc_score,
                kc_is_default=kc_is_default,
                ca125_points=[
                    {"value": pt["value"], "date": pt["date"]} for pt in normalized
                ],
            )
        else:
            resistance_gate.setdefault("resistance_risk_policy_ran", False)
            resistance_gate.setdefault("kill_chain_state", "awaiting")
    else:
        resistance_gate.setdefault("resistance_risk_policy_ran", False)
        resistance_gate.setdefault("kill_chain_state", "awaiting")
