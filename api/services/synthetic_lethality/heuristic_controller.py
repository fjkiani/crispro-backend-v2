"""
Heuristic Controller (HC) / Consistency Gate for Synthetic Lethality outputs.

This module runs as the LAST step before returning SyntheticLethalityResult.

Goals:
1) Make the contract explicit (e.g., detection_method="rules_lof_hotspot")
2) Prevent mixed-source fields from being misread as Evo2-derived
3) Enforce cross-field sanity caps and invariants

RUO: research support tooling; not clinical decision-making.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Dict, List, Optional

from .constants import HOTSPOT_MUTATIONS
from .models import GeneEssentialityScore, PathwayAnalysis, PathwayStatus, DrugRecommendation, SyntheticLethalityResult


class HeuristicController:
    VERSION = "hc_v1"

    def apply(
        self,
        *,
        result: SyntheticLethalityResult,
        essentiality_scores: List[GeneEssentialityScore],
        broken_pathways: List[PathwayAnalysis],
        essential_pathways: List[PathwayAnalysis],
        recommended_drugs: List[DrugRecommendation],
    ) -> SyntheticLethalityResult:
        hc: Dict[str, Any] = {
            "version": self.VERSION,
            "flags": [],
            "actions_applied": [],
            "inferred_detection_method": "mixed",
        }

        # -------------------------
        # H2: Evo2 usage integrity
        # -------------------------
        # Derive evo2_used from an explicit boolean (flags.evo2_called),
        # rather than inferring from numeric fields.
        evo2_used = any(bool((s.flags or {}).get("evo2_called")) for s in essentiality_scores)

        # Force a single, centrally-controlled evo2_used truth.
        if getattr(result, "evo2_used", None) != evo2_used:
            hc["actions_applied"].append(
                {"id": "SET_EVO2_USED", "effect": f"evo2_used={evo2_used} (from flags.evo2_called)"}
            )
        result.evo2_used = evo2_used

        # ---------------------------------------------------
        # H1: Detection-method declaration (contract guard)
        # ---------------------------------------------------
        has_lof = any(bool((s.flags or {}).get("truncation") or (s.flags or {}).get("frameshift")) for s in essentiality_scores)
        has_hotspot = any(bool((s.flags or {}).get("hotspot")) for s in essentiality_scores)

        pathway_nonfunctional = any(p.status == PathwayStatus.NON_FUNCTIONAL for p in broken_pathways)
        pathway_compromised = any(p.status == PathwayStatus.COMPROMISED for p in broken_pathways)

        evo2_scored_genes = [s for s in essentiality_scores if bool((s.flags or {}).get("evo2_called"))]
        max_calibrated_disruption = max(
            (float(getattr(s, "sequence_disruption", 0.0) or 0.0) for s in evo2_scored_genes),
            default=0.0,
        )
        max_delta_nats = max(
            (float((s.flags or {}).get("evo2_delta_nats", 0.0) or 0.0) for s in evo2_scored_genes),
            default=0.0,
        )

        # -------------------------------------------------------------------
        # Three-band disruption verdict (model- and window-aware)
        # -------------------------------------------------------------------
        # The 12.0-nat gate was calibrated on evo2_1b. On evo2_7b @ 4096bp a pilot
        # panel (n=6 ClinVar pathogenic vs n=6 gnomAD AF>1% benign) put two true
        # pathogenics BELOW it -- DNMT3A p.R882H at 7.51 and IDH2 p.R140Q at 11.84 --
        # while no benign exceeded 6.57. So on the wide tiers a MODERATE_PROVISIONAL
        # band promotes 7.0-12.0 rather than discarding it, and every such result is
        # stamped PROVISIONAL because n=12 cannot validate a clinical cutpoint.
        # evo2_1b keeps the single 12.0 edge untouched.
        from api.services.sequence_scorers.utils import (
            BAND_HIGH_CONFIDENCE,
            BAND_LOW_OR_BENIGN,
            BAND_MODERATE_PROVISIONAL,
            EVO2_7B_CALIBRATION_STATUS,
            evo2_disruption_band,
        )

        _BAND_RANK = {
            BAND_LOW_OR_BENIGN: 0,
            BAND_MODERATE_PROVISIONAL: 1,
            BAND_HIGH_CONFIDENCE: 2,
        }
        bands = []
        provisional_genes = []
        for s in evo2_scored_genes:
            f = s.flags or {}
            band = f.get("evo2_disruption_band") or evo2_disruption_band(
                f.get("evo2_delta_nats"),
                model_id=f.get("evo2_model"),
                window_bp=f.get("evo2_window_used"),
            )
            bands.append(band)
            if band == BAND_MODERATE_PROVISIONAL:
                provisional_genes.append(s.gene)
        disruption_band = max(bands, key=lambda b: _BAND_RANK.get(b, 0)) if bands else BAND_LOW_OR_BENIGN

        result.provenance = result.provenance or {}
        if evo2_scored_genes:
            result.provenance["disruption_band"] = disruption_band
            # Disclose the provisional calibration whenever ANY gene rests on it, not
            # only when it happens to be the top band. Otherwise a case carried to
            # HIGH_CONFIDENCE by one gene would hide that a second gene was promoted
            # on an n=12 pilot edge.
            if provisional_genes:
                result.provenance["calibration_status"] = EVO2_7B_CALIBRATION_STATUS
                result.provenance["provisional_band_genes"] = sorted(provisional_genes)

        band_promotes = disruption_band in (BAND_HIGH_CONFIDENCE, BAND_MODERATE_PROVISIONAL)
        if evo2_used and (max_calibrated_disruption >= 0.70 or max_delta_nats >= 12.0 or band_promotes):
            hc["inferred_detection_method"] = "evo2_sequence_disruption"
            result.provenance["detection_method"] = "evo2_sequence_disruption"
            signals = ["evo2_multiscale_delta_nats", "pathway_mapper", "SYNTHETIC_LETHALITY_MAP"]
            if has_lof:
                signals.append("lof_corroborated")
            if has_hotspot:
                signals.append("hotspot_corroborated")
            result.provenance["signals_used"] = signals
            result.provenance["delta_role"] = "primary_quantitative_driver"
        elif (pathway_nonfunctional and has_lof) or (pathway_compromised and has_hotspot):
            hc["inferred_detection_method"] = "rules_lof_hotspot"
            result.provenance["detection_method"] = "rules_lof_hotspot"
            result.provenance["signals_used"] = [
                "truncation",
                "frameshift",
                "hotspot",
                "pathway_mapper",
                "SYNTHETIC_LETHALITY_MAP",
            ]
            result.provenance["delta_role"] = "diagnostic_only_not_primary_sl_trigger"
        else:
            hc["inferred_detection_method"] = "model_delta" if evo2_used else "mixed"
            if evo2_used:
                result.provenance["detection_method"] = "evo2_negative_or_subthreshold"
                result.provenance["delta_role"] = "quantitative_negative_gate"
            elif any(bool((s.flags or {}).get("evo2_disabled")) for s in essentiality_scores):
                hc["inferred_detection_method"] = "evo2_disabled"
                result.provenance["detection_method"] = "evo2_disabled"
                result.provenance["delta_role"] = "evo2_disabled_no_sequence_gate"

        # -------------------------------------------------------------------
        # H3: Scale check on calibrated disruption / total_delta_nats
        # -------------------------------------------------------------------
        # Per-token mean deltas across 1024-2048bp windows are naturally ~0.01-0.06 nats/token
        # (= 15-55 total nats). Only emit EVO2_DELTA_DIAGNOSTIC_ONLY if BOTH total_delta_nats
        # is missing/tiny (<2.0 nats) AND calibrated disruption is tiny (<0.05) while rules fired.
        if evo2_scored_genes:
            deltas = [abs(float(getattr(s, "evo2_raw_delta", 0.0) or 0.0)) for s in evo2_scored_genes]
            max_delta = max(deltas) if deltas else 0.0
            if max_delta_nats == 0.0 and max_calibrated_disruption < 0.05 and max_delta < 0.05:
                hc["flags"].append(
                    {
                        "id": "EVO2_DELTA_DIAGNOSTIC_ONLY",
                        "severity": "info",
                        "message": f"Evo2 uncalibrated delta magnitudes are tiny (max={max_delta:.6f}) without window-length nats; treat as diagnostic only.",
                    }
                )

        # ------------------------------------------------
        # H4: Rule/score consistency (sanity invariants)
        # ------------------------------------------------
        # H4.a: If any gene in a pathway has truncation/frameshift, pathway must be NON_FUNCTIONAL.
        gene_by_symbol: Dict[str, GeneEssentialityScore] = {s.gene.upper(): s for s in essentiality_scores if s.gene}
        for p in broken_pathways:
            p_genes = [g.upper() for g in (p.genes_affected or []) if g]
            relevant = [gene_by_symbol[g] for g in p_genes if g in gene_by_symbol]
            if any(bool((s.flags or {}).get("truncation") or (s.flags or {}).get("frameshift")) for s in relevant):
                if p.status != PathwayStatus.NON_FUNCTIONAL:
                    hc["flags"].append(
                        {
                            "id": "PATHWAY_STATUS_INCONSISTENT_WITH_LOF",
                            "severity": "warning",
                            "message": f"{p.pathway_id} had LoF gene(s) but status={p.status.value}; forcing NON_FUNCTIONAL.",
                        }
                    )
                    p.status = PathwayStatus.NON_FUNCTIONAL
                    p.disruption_score = max(float(p.disruption_score or 0.0), 0.8)
                    p.description = f"{p.pathway_name} is NON-FUNCTIONAL due to {', '.join(p_genes)} mutations"
                    hc["actions_applied"].append({"id": "FORCE_PATHWAY_NON_FUNCTIONAL", "effect": f"{p.pathway_id}→NON_FUNCTIONAL"})

        # H4.b: Hotspot flag should not exist for genes without a hotspot catalog.
        for s in essentiality_scores:
            if bool((s.flags or {}).get("hotspot")) and s.gene.upper() not in HOTSPOT_MUTATIONS:
                hc["flags"].append(
                    {
                        "id": "HOTSPOT_FLAG_WITHOUT_CATALOG",
                        "severity": "warning",
                        "message": f"{s.gene} hotspot flag set but gene not in hotspot catalog; clearing hotspot flag.",
                    }
                )
                s.flags["hotspot"] = False
                hc["actions_applied"].append({"id": "CLEAR_HOTSPOT_FLAG", "effect": f"{s.gene}.flags.hotspot=false"})

        # ---------------------------------------------------------
        # H2 continued: if evo2_used == false, enforce labels/caps
        # ---------------------------------------------------------
        if not evo2_used:
            for rec in recommended_drugs:
                original_conf = float(rec.confidence or 0.0)
                if original_conf > 0.6:
                    rec.confidence = 0.6
                    hc["actions_applied"].append(
                        {"id": "CAPPED_CONFIDENCE_TO_0P6", "effect": f"{rec.drug_name}: {original_conf:.3f}→0.600"}
                    )
                # Enforce computational-only tier
                if (rec.evidence_tier or "").lower() not in ("computational",):
                    rec.evidence_tier = "Computational"
                    hc["actions_applied"].append(
                        {"id": "FORCED_TIER_COMPUTATIONAL", "effect": f"{rec.drug_name}: evidence_tier→Computational"}
                    )
                # Ensure rationale carries computational-only warning
                if rec.rationale is None:
                    rec.rationale = []
                if not any("computational only" in (r or "").lower() for r in rec.rationale):
                    rec.rationale.append("⚠️ Computational only (Evo2 unavailable)")

        # ---------------------------------------------------
        # H5: Mixed-source firewall (functionality stub guard)
        # ---------------------------------------------------
        # If upstream ever injects stub/heuristic "functionality" values into an Evo2-branded namespace,
        # block that by moving it under provenance.hc.heuristics and nulling the original.
        #
        # (This is a defensive hook; current SL output objects should not contain such fields.)
        try:
            prov = result.provenance or {}
            maybe_insights = prov.get("insights")
            if isinstance(maybe_insights, dict):
                method = str(maybe_insights.get("method") or "").lower()
                if "stub" in method or "heuristic" in method:
                    hc.setdefault("heuristics", {})
                    hc["heuristics"]["functionality_stub_score"] = maybe_insights.get("functionality")
                    maybe_insights["functionality"] = None
                    hc["actions_applied"].append(
                        {"id": "MOVED_FUNCTIONALITY_STUB", "effect": "provenance.insights.functionality→null; moved to hc.heuristics.functionality_stub_score"}
                    )
        except Exception:
            pass

        # Attach HC block (machine-readable audit trail)
        result.provenance = result.provenance or {}
        result.provenance["hc"] = hc

        return result

