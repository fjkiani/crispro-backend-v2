"""
SAE Feature Service
====================
Thin orchestration layer that wires together scoring.py functions.
Adding new computation: add a function in scoring.py, call it here.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any, Dict, List, Optional

from api.services.hotspot_detector import detect_hotspot_mutation
from api.services.pathway_to_mechanism_vector import convert_pathway_scores_to_mechanism_vector

from .constants import (
    EXON_DISRUPTION_THRESHOLD,
    MECHANISM_FIT_ALPHA,
    MECHANISM_FIT_BETA,
    PATHWAY_THRESHOLD_HIGH,
    PATHWAY_THRESHOLD_MODERATE,
    ESSENTIALITY_CONTRIBUTION_WEIGHT,
)
from .models import SAEFeatures
from .scoring import (
    build_pathway_interpretation,
    compute_cross_resistance_risk,
    compute_dna_repair_capacity,
    compute_essentiality_hrr,
    compute_exon_disruption_score,
    compute_sae_diagnostics,
    detect_resistance,
)

logger = logging.getLogger(__name__)


class SAEFeatureService:
    """
    SAE Feature Computation Service (Phase 2)

    Implements Manager's exact policy for post-NGS SAE features.
    All heavy computation lives in scoring.py — this class handles
    orchestration: extracting inputs, calling scorers, assembling output.

    Scaling: add new scoring dimensions in scoring.py, wire them here.
    """

    def __init__(self) -> None:
        self.logger = logger

    # ── Public API ─────────────────────────────────────────────────────────────

    def compute_sae_features(
        self,
        insights_bundle: Dict[str, Any],
        pathway_scores: Dict[str, float],
        tumor_context: Dict[str, Any],
        treatment_history: Optional[List[Dict]] = None,
        ca125_intelligence: Optional[Dict] = None,
        previous_hrd_score: Optional[float] = None,
        previous_dna_repair_capacity: Optional[float] = None,
        sae_features: Optional[Dict[str, Any]] = None,
    ) -> SAEFeatures:
        """
        Compute SAE Features (Post-NGS Only)

        Manager Policy: MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (C1-C10)

        Args:
            insights_bundle:           From /api/insights/predict_* (4 chips)
            pathway_scores:            From efficacy router (P scores per pathway)
            tumor_context:             TumorContext with HRD, TMB, MSI, somatic mutations
            treatment_history:         List of prior treatments
            ca125_intelligence:        From CA-125 service
            previous_hrd_score:        Previous HRD score (resistance detection)
            previous_dna_repair_capacity: Previous DNA repair capacity (resistance detection)
            sae_features:              Optional 32K true-SAE features (diagnostics flag only)

        Returns:
            SAEFeatures dataclass
        """
        somatic_mutations = tumor_context.get("somatic_mutations", [])
        genes = [m.get("gene") for m in somatic_mutations if m.get("gene")]

        # ── C3: Essentiality ───────────────────────────────────────────────────
        essentiality_hrr = compute_essentiality_hrr(insights_bundle, genes)
        self.logger.info(f"[SAE:C3] essentiality_hrr={essentiality_hrr:.3f}")

        # ── C4: Exon disruption ────────────────────────────────────────────────
        exon_disruption_score = compute_exon_disruption_score(
            insights_bundle, genes, essentiality_hrr
        )

        # ── P0 FIX #3: Hotspot detection (C2) ─────────────────────────────────
        hotspot_mutation = False
        hotspot_details: Optional[Dict[str, Any]] = None
        for mut in somatic_mutations:
            gene   = mut.get("gene")
            hgvs_p = mut.get("hgvs_p") or mut.get("protein_change")
            if gene and hgvs_p:
                result = detect_hotspot_mutation(gene, hgvs_p)
                if result.get("is_hotspot"):
                    hotspot_mutation = True
                    hotspot_details  = result
                    self.logger.info(f"[SAE] Hotspot: {gene} {result.get('mutation')}")
                    break

        # ── C1, C2: Pathway burdens ────────────────────────────────────────────
        pathway_burden_ddr  = pathway_scores.get("ddr")
        pathway_burden_mapk = pathway_scores.get("mapk")
        pathway_burden_pi3k = pathway_scores.get("pi3k")
        pathway_burden_vegf = pathway_scores.get("vegf")
        pathway_burden_her2 = pathway_scores.get("her2")

        # ── C5: DNA Repair Capacity ────────────────────────────────────────────
        dna_repair_capacity = compute_dna_repair_capacity(
            pathway_burden_ddr   if pathway_burden_ddr   is not None else 0.0,
            essentiality_hrr     if essentiality_hrr     is not None else 0.0,
            exon_disruption_score if exon_disruption_score is not None else 0.0,
        )

        # ── IO eligibility ─────────────────────────────────────────────────────
        tmb        = tumor_context.get("tmb_score")
        msi_status = tumor_context.get("msi_status")
        io_eligible = self._compute_io_eligibility(tmb, msi_status)

        # ── Cross-resistance risk ──────────────────────────────────────────────
        cross_resistance_risk = compute_cross_resistance_risk(treatment_history)

        # ── Mechanism vector (7D, canonical order) ─────────────────────────────
        mechanism_vector = self._build_mechanism_vector(
            pathway_burden_ddr, pathway_burden_mapk, pathway_burden_pi3k,
            pathway_burden_vegf, pathway_burden_her2,
            cross_resistance_risk, tumor_context, tmb, msi_status,
        )

        # ── C7: Resistance detection ───────────────────────────────────────────
        resistance_signals = detect_resistance(
            tumor_context.get("hrd_score", 0.0),
            previous_hrd_score,
            dna_repair_capacity,
            previous_dna_repair_capacity,
            ca125_intelligence,
            current_pathway_burden_ddr=pathway_burden_ddr,
        )

        # ── Provenance ─────────────────────────────────────────────────────────
        provenance = self._build_provenance(
            insights_bundle, pathway_scores, tumor_context,
            treatment_history, ca125_intelligence, tmb, msi_status,
        )

        # ── Optional: true SAE diagnostics (feature-flagged) ──────────────────
        if sae_features is not None:
            pathway_burden_ddr, pathway_burden_mapk, pathway_burden_pi3k, \
            pathway_burden_vegf, pathway_burden_her2, mechanism_vector, \
            dna_repair_capacity, provenance = self._apply_true_sae(
                sae_features, pathway_burden_ddr, pathway_burden_mapk,
                pathway_burden_pi3k, pathway_burden_vegf, pathway_burden_her2,
                essentiality_hrr, exon_disruption_score,
                tumor_context, tmb, msi_status, provenance,
            )

        # ── Pathway interpretation (Serial SAE US-SAE-01) ─────────────────────
        pathway_interpretation = build_pathway_interpretation(
            pathway_burden_ddr,
            pathway_burden_pi3k,
            pathway_scores.get("e2f"),
        )

        return SAEFeatures(
            dna_repair_capacity=dna_repair_capacity,
            pathway_burden_ddr=pathway_burden_ddr,
            pathway_burden_mapk=pathway_burden_mapk,
            pathway_burden_pi3k=pathway_burden_pi3k,
            pathway_burden_vegf=pathway_burden_vegf,
            pathway_burden_her2=pathway_burden_her2,
            io_eligible=io_eligible,
            cross_resistance_risk=cross_resistance_risk,
            essentiality_hrr_genes=essentiality_hrr,
            exon_disruption_score=exon_disruption_score,
            hotspot_mutation=hotspot_mutation,
            hotspot_details=hotspot_details,
            mechanism_vector=mechanism_vector,
            resistance_signals=resistance_signals,
            pathway_interpretation=pathway_interpretation,
            provenance=provenance,
        )

    # ── Internal Helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _compute_io_eligibility(
        tmb: Optional[float],
        msi_status: Optional[str],
    ) -> Optional[bool]:
        if tmb is None and msi_status is None:
            return None
        is_tmb_high = tmb is not None and tmb >= 20
        is_msi_high = msi_status == "MSI-High"
        if is_tmb_high or is_msi_high:
            return True
        if tmb is not None and msi_status is not None:
            return False
        return None  # One marker present but low → uncertain

    @staticmethod
    def _build_mechanism_vector(
        ddr, mapk, pi3k, vegf, her2,
        cross_resistance_risk, tumor_context, tmb, msi_status,
    ) -> List[float]:
        scores_dict = {
            "ddr":  ddr  if ddr  is not None else 0.0,
            "mapk": mapk if mapk is not None else 0.0,
            "pi3k": pi3k if pi3k is not None else 0.0,
            "vegf": vegf if vegf is not None else 0.0,
            "her2": her2 if her2 is not None else 0.0,
        }
        tumor_ctx_for_io = {
            "tmb":        tmb        if tmb        is not None else 0.0,
            "msi_status": msi_status if msi_status is not None else "",
        }
        vec, _ = convert_pathway_scores_to_mechanism_vector(
            scores_dict, tumor_context=tumor_ctx_for_io, use_7d=True
        )
        # Efflux axis (index 6) = cross-resistance risk
        while len(vec) < 7:
            vec.append(0.0)
        vec[6] = cross_resistance_risk if cross_resistance_risk is not None else 0.0
        return vec

    @staticmethod
    def _build_provenance(
        insights_bundle, pathway_scores, tumor_context,
        treatment_history, ca125_intelligence, tmb, msi_status,
    ) -> Dict[str, Any]:
        from .constants import (
            PATHWAY_THRESHOLD_HIGH, PATHWAY_THRESHOLD_MODERATE,
            ESSENTIALITY_CONTRIBUTION_WEIGHT, EXON_DISRUPTION_THRESHOLD,
            MECHANISM_FIT_ALPHA, MECHANISM_FIT_BETA,
        )
        return {
            "data_sources": {
                "insights_bundle": "Functionality, Chromatin, Essentiality, Regulatory",
                "pathway_scores":  "P from efficacy router",
                "tumor_context":   (
                    f"HRD={tumor_context.get('hrd_score')}, "
                    f"TMB={tmb}, MSI={msi_status}"
                ),
                "treatment_history": (
                    f"{len(treatment_history) if treatment_history else 0} treatments"
                ),
                "ca125_intelligence": "Included" if ca125_intelligence else "Not available",
            },
            "insights_bundle_values": {
                k: insights_bundle.get(k)
                for k in ("functionality", "chromatin", "essentiality", "regulatory")
            },
            "manager_policy": "MANAGER_ANSWERS_TO_ZO_SAE_QUESTIONS.md (C1-C10)",
            "thresholds": {
                "pathway_high":                    PATHWAY_THRESHOLD_HIGH,
                "pathway_moderate":                PATHWAY_THRESHOLD_MODERATE,
                "essentiality_contribution_weight": ESSENTIALITY_CONTRIBUTION_WEIGHT,
                "exon_disruption_threshold":        EXON_DISRUPTION_THRESHOLD,
                "mechanism_fit_alpha":              MECHANISM_FIT_ALPHA,
                "mechanism_fit_beta":               MECHANISM_FIT_BETA,
            },
            "sae": "proxy",
        }

    def _apply_true_sae(
        self,
        sae_features_raw,
        ddr, mapk, pi3k, vegf, her2,
        essentiality_hrr, exon_disruption_score,
        tumor_context, tmb, msi_status, provenance,
    ):
        """Apply true-SAE pathway scores when feature flag is enabled (diagnostics)."""
        try:
            from ..config import get_feature_flags
            flags = get_feature_flags()

            diagnostics = compute_sae_diagnostics(sae_features_raw)

            if flags.get("enable_true_sae_pathways", False):
                ddr  = diagnostics.get("ddr_sae_score",  ddr)  or ddr
                mapk = diagnostics.get("mapk_sae_score", mapk) or mapk
                pi3k = diagnostics.get("pi3k_sae_score", pi3k) or pi3k
                vegf = diagnostics.get("vegf_sae_score", vegf) or vegf
                her2 = diagnostics.get("her2_sae_score", her2) or her2
                tp53 = diagnostics.get("tp53_sae_score", 0.0) or 0.0

                scores = {
                    "ddr": ddr or 0.0, "mapk": mapk or 0.0,
                    "pi3k": pi3k or 0.0, "vegf": vegf or 0.0,
                    "her2": her2 or 0.0, "tp53": tp53,
                }
                tumor_ctx_io = {
                    "tmb": tmb or 0.0, "msi_status": msi_status or ""
                }
                vec, _ = convert_pathway_scores_to_mechanism_vector(
                    scores, tumor_context=tumor_ctx_io, use_7d=True
                )
                dna_repair = compute_dna_repair_capacity(
                    ddr or 0.0, essentiality_hrr or 0.0, exon_disruption_score or 0.0
                )
                provenance.update({
                    "sae": "true_sae",
                    "sae_diagnostics":  diagnostics,
                    "sae_version":      sae_features_raw.get("provenance", {}).get("sae_version", "unknown"),
                    "mapping_version":  diagnostics.get("mapping_version", "unknown"),
                })
                return ddr, mapk, pi3k, vegf, her2, vec, dna_repair, provenance

            if flags.get("enable_true_sae", False):
                provenance.update({
                    "sae": "proxy+true",
                    "sae_diagnostics": diagnostics,
                    "sae_version":     sae_features_raw.get("provenance", {}).get("sae_version", "unknown"),
                })

        except Exception as exc:
            self.logger.warning(f"[SAE] True SAE application failed: {exc}. Using proxy only.")

        vec = self._build_mechanism_vector(
            ddr, mapk, pi3k, vegf, her2, 0.0, tumor_context, tmb, msi_status
        )
        dna_repair = compute_dna_repair_capacity(ddr or 0.0, essentiality_hrr or 0.0, exon_disruption_score or 0.0)
        return ddr, mapk, pi3k, vegf, her2, vec, dna_repair, provenance


# ── Singleton Factory ──────────────────────────────────────────────────────────

_sae_feature_service: Optional[SAEFeatureService] = None


def get_sae_feature_service() -> SAEFeatureService:
    """Return the singleton SAEFeatureService instance."""
    global _sae_feature_service
    if _sae_feature_service is None:
        _sae_feature_service = SAEFeatureService()
    return _sae_feature_service


def compute_sae_features(
    insights_bundle: Dict[str, Any],
    pathway_scores: Dict[str, float],
    tumor_context: Dict[str, Any],
    treatment_history: Optional[List[Dict]] = None,
    ca125_intelligence: Optional[Dict] = None,
    previous_hrd_score: Optional[float] = None,
    previous_dna_repair_capacity: Optional[float] = None,
) -> Dict[str, Any]:
    """Convenience wrapper: computes SAEFeatures and returns as dict."""
    service  = get_sae_feature_service()
    features = service.compute_sae_features(
        insights_bundle=insights_bundle,
        pathway_scores=pathway_scores,
        tumor_context=tumor_context,
        treatment_history=treatment_history,
        ca125_intelligence=ca125_intelligence,
        previous_hrd_score=previous_hrd_score,
        previous_dna_repair_capacity=previous_dna_repair_capacity,
    )
    return asdict(features)
