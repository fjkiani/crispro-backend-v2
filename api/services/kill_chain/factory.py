"""
Kill Chain Factory — Build KillChainPolicy from patient data
==============================================================
Creates a hydrated KillChainPolicy object from the patient profile dict
that Ayesha's care plan assembles.

This is the MISSING LINK: the Kill Chain code exists and 3 downstream
consumers are wired (resistance_risk.py, sae_service.py, feasibility_gate.py),
but nobody ever instantiated the policy. This factory closes the gap.

Usage:
    from api.services.kill_chain.factory import build_kill_chain_from_profile
    patient_profile["kill_chain"] = build_kill_chain_from_profile(patient_data)

Authored: 2026-03-04 — Zo for Alpha
Doctrine: ENGINE_LIGHT_DASHBOARD.mdc §5
"""

import logging
from typing import Any, Dict, List, Optional

from api.services.kill_chain import KillChainPolicy
from api.services.kill_chain.vectors import GENE_TO_RESISTANCE_CLASS

logger = logging.getLogger(__name__)


def build_kill_chain_from_profile(
    patient_data: Dict[str, Any],
    patient_id: str = "ANON",
) -> Optional[KillChainPolicy]:
    """
    Hydrate a KillChainPolicy from raw patient_data/profile structure.

    Reads whatever is available:
      - germline mutations   → gene classification
      - somatic mutations    → gene classification + NRF2 check
      - tumor_context.hrd_score → HRD baseline
      - labs.ca125_values[]  → CA-125 series
      - labs.ca125_value     → single CA-125 (stored as 1-element series)
      - slfn11 methylation   → SLFN11 prior (or population prior)

    Returns:
        Hydrated KillChainPolicy or None if no data at all.
    """
    if not patient_data:
        return None

    kc = KillChainPolicy(patient_id=patient_id)
    signals_fed = 0

    # ── 1. CA-125 Series ──────────────────────────────────────────────────
    labs = patient_data.get("labs") or {}
    ca125_values = labs.get("ca125_values") or labs.get("ca125_measurements") or []
    ca125_single = labs.get("ca125_value")

    if ca125_values:
        for i, val in enumerate(ca125_values):
            if isinstance(val, (int, float)):
                kc.add_ca125(float(val), f"T{i}")
                signals_fed += 1
    elif ca125_single is not None and ca125_single != "null":
        try:
            kc.add_ca125(float(ca125_single), "T0")
            signals_fed += 1
        except (ValueError, TypeError):
            pass

    # ── 2. HRD Score (baseline) ───────────────────────────────────────────
    tumor_ctx = patient_data.get("tumor_context") or {}
    hrd_score = tumor_ctx.get("hrd_score")

    if hrd_score is not None:
        try:
            kc.set_hrd_baseline(float(hrd_score))
            signals_fed += 1
            logger.info(f"[KillChainFactory] HRD baseline set: {hrd_score}")
        except (ValueError, TypeError):
            pass

    # ── 3. Somatic Mutations → Resistance Classification + NRF2 ───────────
    somatic_muts = tumor_ctx.get("somatic_mutations") or []
    germline_muts = (patient_data.get("germline") or {}).get("mutations") or []

    all_variants = []
    nrf2_genes = {"KEAP1", "CUL3", "RBX1"}
    nrf2_hit = False

    for mut in somatic_muts:
        gene = (mut.get("gene") or "").upper()
        if gene:
            all_variants.append({"gene": gene, "source": "somatic"})
            if gene in nrf2_genes:
                nrf2_hit = True

    for mut in germline_muts:
        gene = (mut.get("gene") or "").upper()
        if gene:
            all_variants.append({"gene": gene, "source": "germline"})

    if all_variants:
        kc.get_resistance_class(all_variants)
        signals_fed += 1
        logger.info(
            f"[KillChainFactory] Classified {len(all_variants)} variants → "
            f"resistance_class={kc.current_resistance_class}"
        )

    # ── 4. NRF2 Activation Signal ─────────────────────────────────────────
    if nrf2_hit:
        kc.add_nrf2_signal(triggered=True)
        signals_fed += 1
        logger.info("[KillChainFactory] NRF2 activation signal fired")

    # ── 5. SLFN11 Prior ───────────────────────────────────────────────────
    slfn11_beta = tumor_ctx.get("slfn11_methylation_beta")
    if slfn11_beta is not None:
        try:
            kc.set_slfn11_prior(methylation_beta=float(slfn11_beta))
            signals_fed += 1
        except (ValueError, TypeError):
            pass
    else:
        # Apply population prior (33.6% of ovarian patients)
        kc.set_slfn11_prior(use_population_prior=True)
        signals_fed += 1

    # ── 6. SLC31A1 Expression ─────────────────────────────────────────────
    slc31a1_log2fc = tumor_ctx.get("slc31a1_log2fc")
    if slc31a1_log2fc is not None:
        try:
            kc.add_slc31a1_signal(log2fc=float(slc31a1_log2fc))
            signals_fed += 1
        except (ValueError, TypeError):
            pass

    # ── 7. ctDNA / MRD ────────────────────────────────────────────────────
    ctdna = tumor_ctx.get("ctdna") or {}
    if ctdna.get("detected") is not None:
        kc.add_ctdna_signal(
            detected=bool(ctdna.get("detected")),
            tier=ctdna.get("tier", "LOW"),
            trend=ctdna.get("trend", "stable"),
        )
        signals_fed += 1

    logger.info(
        f"[KillChainFactory] KillChain hydrated for {patient_id}: "
        f"{signals_fed} signals fed, state={kc.state.value}, "
        f"active_signals={sum(1 for v in kc._active_signals.values() if v)}"
    )

    return kc
