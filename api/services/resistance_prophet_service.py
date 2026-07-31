"""
Resistance Prophet Service Facade
Orchestrates signal detection and prediction engine.
Refactored Jan 2026: Splits Production Heuristic (Proxy) from Research (True SAE).
"""

from typing import Dict, List, Any, Optional, Union
import logging
import asyncio
from datetime import datetime

from api.services.resistance_prophet.engine import calculate_resistance_prediction
from api.services.resistance_prophet.shim import serialize_to_legacy
from api.services.resistance_prophet.schemas import ResistancePrediction
from api.services.resistance_prophet.schemas import ResistancePrediction
from api.services.resistance_prophet.contracts import PatientRegimenFeatureTable, RegimenFeatureRow, TimingFeatures, ChemosensitivityFeatures, KelimCa125, TimingDataQuality, TimingContextProvenance, TimingContextInputsUsed, TimingContextSource
from api.services.resistance_prophet.signals import ovarian
from api.services.resistance_prophet.signals import mm
from api.services.resistance_prophet.spine import ResistanceDataSpine
from api.services.resistance_prophet.timing_engine import TimingChemosensitivityEngine

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# RES-OV-P0-006 — ctDNA/MRD bounded prior (SIMULATION_ANCHORED_PRIOR)
# ---------------------------------------------------------------------------
# Anchored to the reproduced Paracchini et al. 2026 HGSOC sWGS/fragmentomics
# cohort (n=167, B1 post-surgery): higher ctDNA tumor fraction / fragmentomics
# PF is associated with shorter PFS (TF-PFS Spearman rho=-0.241, p=0.0017;
# 3-group logrank p=0.0004). Direction: higher ctDNA -> higher resistance risk.
#
# This is a BOUNDED, PROGNOSTIC-ONLY prior. It is NOT calibrated on CrisPRO
# patient outcome data, so its contribution to the blended probability is
# capped (max +0.10) and it NEVER changes drug routing / next-line selection.
# Provenance is labeled SIMULATION_ANCHORED_PRIOR so downstream consumers can
# distinguish it from real-data-calibrated terms.
CTDNA_TIER_PRIOR_DELTA: Dict[str, float] = {
    "LOW": 0.0,        # at/below exploratory TF/PF cutoff -> no upward adjustment
    "HIGH": 0.10,      # above cutoff -> bounded positive prior (capped)
}
CTDNA_PRIOR_MAX_DELTA: float = 0.10  # hard cap on the additive prior


def _ctdna_prior_delta(ctdna_tier: Optional[str]) -> float:
    """Map a ctDNA tier to a bounded additive probability prior.

    Returns 0.0 for None/unknown tiers (no adjustment). The delta is additive
    on the blended probability and capped at CTDNA_PRIOR_MAX_DELTA.
    """
    if not ctdna_tier:
        return 0.0
    delta = CTDNA_TIER_PRIOR_DELTA.get(str(ctdna_tier).upper(), 0.0)
    return max(0.0, min(delta, CTDNA_PRIOR_MAX_DELTA))


def _apply_ctdna_prior(probability: float, ctdna_tier: Optional[str]) -> float:
    """Apply the bounded ctDNA prior to a blended probability, clipped to [0,1]."""
    delta = _ctdna_prior_delta(ctdna_tier)
    if delta == 0.0:
        return probability
    return float(max(0.0, min(1.0, probability + delta)))


def _ctdna_wired_provenance(ctdna_tier: Optional[str]) -> Dict[str, Any]:
    """Provenance block for the wired ctDNA prior (honest SIMULATION_ANCHORED label)."""
    delta = _ctdna_prior_delta(ctdna_tier)
    return {
        "ctdna_status": "WIRED_SIMULATION_ANCHORED_PRIOR",
        "ctdna_source": "Paracchini_2026_reproduced",
        "ctdna_tier": (str(ctdna_tier).upper() if ctdna_tier else None),
        "ctdna_prior_delta": delta,
        "calibration_status": "NOT_CLINICALLY_CALIBRATED",
        "ariel_bounded_check": {"cohort": "ARIEL", "n_reversion_labeled": 10, "sensitive_fraction": 0.50, "wilson95_ci": [0.237, 0.763], "verdict": "UNCALIBRATED"},
        "ctdna_note": (
            "ctDNA/MRD wired as a BOUNDED, PROGNOSTIC-ONLY prior "
            f"(+{delta:.2f} probability, capped at +{CTDNA_PRIOR_MAX_DELTA:.2f}). "
            "Anchored to reproduced Paracchini 2026 HGSOC cohort (n=167; higher "
            "ctDNA TF/PF -> shorter PFS). SIMULATION_ANCHORED_PRIOR: not calibrated "
            "on CrisPRO outcome data; never changes drug routing."
        ),
    }


class ClinicalHeuristicEngine:
    """
    PRODUCTION ENGINE (FORMERLY 'PROXY SAE').
    Uses deterministic heuristics (MFAP4, Pathway rules) to predict resistance.
    Status: OPERATIONAL (Day 1 Mars Plan).
    """
    async def run(
        self,
        patient_id: str,
        disease_type: str,
        current_sae_features: Optional[Dict[str, Any]],
        baseline_sae_features: Optional[Dict[str, Any]],
        treatment_history: List[Dict[str, Any]],
        current_drug_class: str,
        mutations: Optional[List[Dict[str, Any]]] = None,
        is_post_treatment: bool = False,
        timing_context: Optional[PatientRegimenFeatureTable] = None,
        ca125_series: Optional[List[Dict[str, Any]]] = None,  # RES-OV-P0-001: raw series for kinetics
        ctdna_tier: Optional[str] = None,  # RES-OV-P0-006: bounded ctDNA prior (LOW/HIGH)
        ctdna_data: Optional[Dict[str, Any]] = None,  # RES-OV-P0-007: raw ctDNA for MRD signal
    ) -> ResistancePrediction:
        
        signals = []
        
        # 1. Detect Signals based on Disease Type
        if disease_type and "ovarian" in disease_type.lower():
            results = await asyncio.gather(
                ovarian.detect_restoration(current_sae_features, baseline_sae_features),
                ovarian.detect_escape(current_sae_features, baseline_sae_features, current_drug_class),
                ovarian.detect_genomic_resistance(mutations or [], current_drug_class),
                ovarian.detect_ca125_kinetics(ca125_series or [], timing_context=timing_context), 
                ovarian.detect_kelim_genotype_convergence(mutations or [], timing_context=timing_context),
                ovarian.detect_diamond_features(current_sae_features or {}),
                ovarian.detect_transcriptomic_risk(current_sae_features or {}),
                ovarian.detect_engine_pfi(timing_context)
            )
            signals.extend(results)
        elif disease_type and ("myeloma" in disease_type.lower() or disease_type.lower() in ("mm", "multiple_myeloma")):
            mm_results = await asyncio.gather(
                mm.detect_mm_high_risk_genes(mutations or [], current_drug_class),
                mm.detect_mm_cytogenetics((current_sae_features or {}).get("cytogenetics") or {}, current_drug_class),
            )
            signals.extend(mm_results)
        else:
            logger.warning(f"No signal detectors found for disease: {disease_type}")

        # 2. Run Engine (Pure Logic)
        baseline_source = "unknown"
        if baseline_sae_features:
            baseline_source = baseline_sae_features.get("source", "unknown")

        molecular_context = {}
        if current_sae_features and "sig7_exposure" in current_sae_features:
            molecular_context["sig7_exposure"] = current_sae_features["sig7_exposure"]
            
        prediction = calculate_resistance_prediction(
            signals=signals,
            treatment_history=treatment_history,
            baseline_source=baseline_source,
            baseline_penalty=False, 
            molecular_context=molecular_context,
            is_post_treatment=is_post_treatment
        )
        
        # Enforce Truth Contract: Provenance
        if prediction.provenance is None:
            prediction.provenance = {}
            
        prediction.provenance["sae_mode"] = "heuristic"
        prediction.provenance["engine"] = "ClinicalHeuristicEngine"
        prediction.provenance["certified_by"] = "Zo_Audit_2026_01_29"
        prediction.provenance.setdefault("calibration_status", "NOT_CLINICALLY_CALIBRATED")

        # RES-OV-P0-006 — wire ctDNA as a bounded, prognostic-only prior.
        # Applied to the blended probability AFTER the deterministic engine runs;
        # never changes drug routing / next-line selection.
        if ctdna_tier is not None:
            base_prob = prediction.probability
            prediction.probability = _apply_ctdna_prior(base_prob, ctdna_tier)
            prediction.provenance.setdefault("probability_components", {})
            prediction.provenance["probability_components"]["ctdna_prior"] = round(
                _ctdna_prior_delta(ctdna_tier), 2
            )
            prediction.provenance["probability_components"]["blended_pre_ctdna"] = round(base_prob, 2)
            prediction.provenance.update(_ctdna_wired_provenance(ctdna_tier))

        else:
            # No ctdna_tier input provided -> honest not-wired label.
            prediction.provenance["ctdna_status"] = "NOT_WIRED_INTO_PROPHET"
            prediction.provenance["ctdna_note"] = (
                "ctDNA/MRD signals are accepted by Kill Chain (add_ctdna_signal). "
                "No ctdna_tier input was provided to predict_resistance, so no ctDNA "
                "prior was applied. Pass ctdna_tier=LOW/HIGH to wire the bounded "
                "SIMULATION_ANCHORED_PRIOR (RES-OV-P0-006)."
            )

        # RES-OV-P0-007 — wire the dormant detect_mrd_signal as a PROGNOSTIC-ONLY
        # sub-signal. It does NOT add to probability: the bounded +0.10 ctDNA prior
        # (above) is the sole probability contribution, so MRD and the prior never
        # double-count. MRD record is attached to provenance for monitoring/display.
        if ctdna_data:
            try:
                mrd_result = ovarian.detect_mrd_signal(ctdna_data)
                prediction.provenance["mrd_signal"] = {
                    "detected": mrd_result.get("detected", False),
                    "tier": mrd_result.get("tier"),
                    "severity": mrd_result.get("severity"),
                    "confidence": mrd_result.get("confidence"),
                    "rationale": mrd_result.get("rationale"),
                    "actionability": mrd_result.get("actionability"),
                    "probability_contribution": 0.0,
                    "note": "MRD_CTDNA prognostic-only; prior carries probability.",
                }
            except Exception as e:
                prediction.provenance["mrd_signal"] = {"detected": False, "error": str(e)}

        return prediction


class Evo2SAEExtractor_RUO:
    """
    RESEARCH USE ONLY ENGINE (FORMERLY 'TRUE SAE').
    Deep learning extraction path. 
    Status: PLACEHOLDER / BLOCKED.
    """
    async def run(self, *args, **kwargs):
        return {
            "status": "not_implemented",
            "reason": "Research Use Only - Pending Validation (Tier-3 Postmortem)",
            "provenance": None
        }


class ResistanceProphetService:
    """
    Facade that routes to the correct engine based on mode.
    Defaults to ClinicalHeuristicEngine (Proxy).
    """
    def __init__(self):
        self.heuristic_engine = ClinicalHeuristicEngine()
        self.ruo_engine = Evo2SAEExtractor_RUO()

    def _adapt_timing_context(self, raw_context: Dict[str, Any]) -> Optional[PatientRegimenFeatureTable]:
        """
        Adapt raw Timing Engine output (flat list, days) to Prophet Contract (nested, months).
        """
        try:
            # Handle already valid
            if "regimens" in raw_context:
                return PatientRegimenFeatureTable(**raw_context)

            # Handle Bundle Format: { "ca125_series": [...], "source": "bundle_ca125_history" }
            # This format is produced by _compute_resistance_gate when ca125_history is passed
            # from the bundle endpoint. Build a synthetic PatientRegimenFeatureTable so that
            # detect_ca125_kinetics, detect_kelim_genotype_convergence, and detect_engine_pfi
            # all receive a valid timing_context (has_ca125_data=True, no KELIM computed yet).
            ca125_series = raw_context.get("ca125_series")
            if ca125_series is not None:
                _n = len(ca125_series)
                _dq = TimingDataQuality(
                    has_regimen_history=False,
                    has_ca125_data=_n > 0,
                    warnings=["raw_ca125_series_no_kelim_computed"] if _n > 0 else ["empty_ca125_series"],
                )
                _chemo = ChemosensitivityFeatures(
                    kelim_ca125=None,
                    ca125_measurements_used=_n,
                )
                _tf = TimingFeatures()
                _reg = RegimenFeatureRow(
                    regimen_id="bundle_ca125_synthetic",
                    regimen_class="bundle_raw_series",
                    timing_features=_tf,
                    chemosensitivity_features=_chemo,
                    data_quality=_dq,
                )
                _prov = TimingContextProvenance(
                    computed_at=datetime.now(),
                    engine="bundle_ca125_adapter",
                    ruo_disclaimer="Synthetic table from raw CA-125 series; no KELIM computed",
                    inputs_used=TimingContextInputsUsed(
                        source=TimingContextSource.RAW_MEASUREMENTS,
                        ca125_measurements_schema_hint="[{value: float, date: str}]",
                    ),
                )
                return PatientRegimenFeatureTable(
                    schema_version="patient_regimen_feature_table.v1",
                    patient_id=raw_context.get("patient_id", "unknown"),
                    disease_type="ovarian_cancer",
                    regimens=[_reg],
                    provenance=_prov,
                )

            # Handle Endpoint Format: { "timing_features_table": [...], "provenance": ... }
            rows = raw_context.get("timing_features_table")
            if not rows:
                return None
                
            regimens = []
            for r in rows:
                pfi_days = r.get("PFI_days")
                
                # Create TimingFeatures (Convert Days -> Months)
                tf = TimingFeatures(
                    pfi_months=float(pfi_days)/30.44 if pfi_days is not None else None,
                    ptpi_months=float(r.get("PTPI_days"))/30.44 if r.get("PTPI_days") is not None else None,
                    tfi_months=float(r.get("TFI_days"))/30.44 if r.get("TFI_days") is not None else None,
                    pfs_months=float(r.get("PFS_from_regimen_days"))/30.44 if r.get("PFS_from_regimen_days") is not None else None,
                    os_months=float(r.get("OS_from_regimen_days"))/30.44 if r.get("OS_from_regimen_days") is not None else None,
                    platinum_sensitivity_category=r.get("PFI_category")
                )
                
                # Create KELIM Features
                kelim = None
                if r.get("kelim") is not None or r.get("k") is not None:
                     kelim = KelimCa125(
                         k=r.get("k"),
                         kelim=r.get("kelim"),
                         category=r.get("category"),
                         modeling_approach=r.get("modeling_approach"),
                         time_window_days=r.get("time_window_days")
                     )
                     
                chemo = ChemosensitivityFeatures(
                    kelim_ca125=kelim,
                    ca125_measurements_used=r.get("measurements_used_count")
                )
                
                dq = TimingDataQuality(
                    has_regimen_history=True,
                    has_ca125_data=r.get("has_ca125_data", False),
                    warnings=[]
                )
                
                reg_row = RegimenFeatureRow(
                    regimen_id=r.get("regimen_id"),
                    regimen_name=None,
                    regimen_class=r.get("regimen_type"), # Map if needed
                    start_date=None, # Optional in contract
                    end_date=None,
                    timing_features=tf,
                    chemosensitivity_features=chemo,
                    data_quality=dq
                )
                regimens.append(reg_row)

            # Reconstruct Provenance
            raw_prov = raw_context.get("provenance", {})
            prov = TimingContextProvenance(
                computed_at=raw_prov.get("computed_at") or datetime.now(),
                engine="timing_chemosensitivity_engine",
                ruo_disclaimer=raw_prov.get("ruo_disclaimer", "Adapted from V1"),
                inputs_used=TimingContextInputsUsed(source="precomputed_ca125_features")
            )
            
            return PatientRegimenFeatureTable(
                schema_version="patient_regimen_feature_table.v1",
                patient_id=rows[0].get("patient_id", "unknown"),
                disease_type="ovarian_cancer",
                regimens=regimens,
                provenance=prov
            )
            
        except Exception as e:
            logger.warning(f"Failed to adapt timing context: {e}")
            return None

    async def predict_resistance(
        self,
        patient_id: str,
        disease_type: str,
        current_sae_features: Optional[Dict[str, Any]],
        baseline_sae_features: Optional[Dict[str, Any]],
        treatment_history: List[Dict[str, Any]],
        current_drug_class: str,
        mutations: Optional[List[Dict[str, Any]]] = None,
        return_object: bool = False,
        is_post_treatment: bool = False,
        mode: str = "heuristic", # Options: 'heuristic' (default), 'ruo'
        timing_context: Optional[Dict[str, Any]] = None, # Input Contract
        spine: Optional[ResistanceDataSpine] = None, # NEW: V1 Spine
        ctdna_tier: Optional[str] = None # RES-OV-P0-006: bounded ctDNA prior (LOW/HIGH)
    ) -> Union[Dict[str, Any], ResistancePrediction]:
        
        # 0. Shim: Convert Spine -> Timing Context (if provided)
        if spine:
            try:
                engine_v1 = TimingChemosensitivityEngine()
                # Process spine to object, then dump to dict for downstream adapter compatibility
                timing_context = engine_v1.process(spine).dict()
                logger.info(f"Prophet: Hydrated timing context from Verified Spine (Patient: {spine.patient_id})")
            except Exception as e:
                logger.error(f"Prophet: Failed to hydrate from Spine: {e}")
        
        if mode == "ruo":
            # TRUTH CONTRACT: RUO path MUST return placeholder or explict failure
            return await self.ruo_engine.run()
            

        # Validate Timing Context Contract (with Adaptation)
        validated_timing_context = None
        # RES-OV-P0-001: extract raw ca125_series BEFORE adaptation so it can be
        # passed directly to detect_ca125_kinetics (first positional arg).
        # _adapt_timing_context builds a synthetic PatientRegimenFeatureTable from
        # the series, but detect_ca125_kinetics also needs the raw measurements list.
        _raw_ca125_series: list = []
        if timing_context:
            try:
                # Extract raw series before adaptation (bundle_ca125_history format)
                if isinstance(timing_context, dict) and "ca125_series" in timing_context:
                    _raw_ca125_series = timing_context.get("ca125_series") or []
                    logger.info(
                        f"Prophet: extracted {len(_raw_ca125_series)} raw CA-125 points "
                        f"from timing_context for detect_ca125_kinetics"
                    )
                # Try direct match
                # validated_timing_context = PatientRegimenFeatureTable(**timing_context)
                # Fallback to Adapter
                validated_timing_context = self._adapt_timing_context(timing_context)
            except Exception as e:
                logger.warning(f"Timing context validation/adaptation failed (Prophet will ignore): {e}")
        else:
             logger.warning("Timing Engine unavailable, falling back to heuristic PFI")

        # Default: Production Heuristic
        prediction = await self.heuristic_engine.run(
            patient_id, disease_type, current_sae_features, 
            baseline_sae_features, treatment_history, current_drug_class, 
            mutations, is_post_treatment,
            timing_context=validated_timing_context,
            ca125_series=_raw_ca125_series,
            ctdna_tier=ctdna_tier,
        )
        
        # TRUTH CONTRACT: Add Provenance
        # We need to inject 'provenance.sae_mode' = 'heuristic'
        # Since prediction is a Pydantic model (ResistancePrediction), we might need to modify it or the serialized dict.
        
        if return_object:
            # If the Pydantic model supports extra fields, good. If not, we might need to wrap it.
            # Assuming standard Pydantic behavior or dict compatibility is handled downstream.
            # Ideally, we add a field to the schema, but for now, we'll rely on the caller/serializer to handle the 'extra' info if it's a dict.
            # If it's an object, we can't easily add attributes unless defined.
            # Let's check schemas.py later. For now, we return as is, but we ensure the *Wrapper* (shim) handles it if serialized.
            return prediction 
            
        # Serialized path (Legacy/Frontend)
        data = serialize_to_legacy(prediction)
        
        # INJECT PROVENANCE
        if "provenance" not in data:
            data["provenance"] = {}
        
        data["provenance"]["sae_mode"] = "heuristic"
        data["provenance"]["engine"] = "ClinicalHeuristicEngine"
        data["provenance"]["certified_by"] = "Zo_Audit_2026_01_29"
        # RES-OV-P0-006 — ctDNA provenance is set by the engine (wired prior when
        # ctdna_tier is provided, else honest NOT_WIRED label). Preserve it here;
        # do NOT overwrite. serialize_to_legacy already propagates prediction.provenance
        # and the ctDNA-adjusted prediction.probability.
        if "ctdna_status" not in data["provenance"]:
            data["provenance"]["ctdna_status"] = "NOT_WIRED_INTO_PROPHET"
            data["provenance"]["ctdna_note"] = (
                "ctDNA/MRD signals are accepted by Kill Chain (add_ctdna_signal). "
                "No ctdna_tier input was provided to predict_resistance, so no ctDNA "
                "prior was applied (RES-OV-P0-006)."
            )
        
        return data

def get_resistance_prophet_service() -> ResistanceProphetService:
    return ResistanceProphetService()

