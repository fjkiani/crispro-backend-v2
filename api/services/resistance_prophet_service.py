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
from api.services.resistance_prophet.schemas import (
    ResistanceSignalData,
    ResistanceSignal,
    ResistanceRiskLevel,
    UrgencyLevel,
    AlertLevel,
)
from api.services.sae.platinum_aggregate import (
    SAE_VERDICT_SOURCE,
    explicit_grch38,
    patient_aggregate_from_variant_rows,
)
from api.services.resistance_prophet.contracts import PatientRegimenFeatureTable, RegimenFeatureRow, TimingFeatures, ChemosensitivityFeatures, KelimCa125, TimingDataQuality, TimingContextProvenance, TimingContextInputsUsed, TimingContextSource
from api.services.resistance_prophet.signals import ovarian
from api.services.resistance_prophet.signals import mm
from api.services.resistance_prophet.spine import ResistanceDataSpine
from api.services.resistance_prophet.timing_engine import TimingChemosensitivityEngine
# Research-only shadow scorers (Track B v3, S3). Additive telemetry, gated by
# ZETA_S3_RESEARCH_ENABLED (disabled by default). Never influences the clinical path.
from api.services.resistance_prophet.research import shadow as research_shadow

logger = logging.getLogger(__name__)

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
        cytogenetics: Optional[Dict[str, bool]] = None,  # LEVEL-7: MM cytogenetic panel (dark-surface wiring)
        ctdna_data: Optional[Dict[str, Any]] = None,  # LEVEL-7: MRD/ctDNA modality-gated payload
    ) -> ResistancePrediction:
        
        signals = []
        
        # 1. Detect Signals based on Disease Type
        if disease_type and "ovarian" in disease_type.lower():
            # LEVEL-7 (RES-OV-P0-006): light the dormant MRD/ctDNA surface. detect_mrd_signal
            # is modality-gated and null-safe (returns detected=False when ctdna_data is None),
            # so it is always evaluated; it only emits a signal when real ctDNA data is present.
            mrd_dict = await asyncio.to_thread(ovarian.detect_mrd_signal, ctdna_data)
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
            mrd_signal = self._mrd_dict_to_signal(mrd_dict)
            if mrd_signal is not None:
                signals.append(mrd_signal)
        elif disease_type and self._is_myeloma(disease_type):
            # LEVEL-7: light the dormant MM surfaces (previously built, never called).
            results = await asyncio.gather(
                mm.detect_mm_high_risk_genes(mutations or [], current_drug_class),
                mm.detect_mm_cytogenetics(cytogenetics or {}, current_drug_class),
            )
            signals.extend(results)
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
        # PATCH 6 — RES-OV-P0-006: Explicit ctDNA stub label (both return paths)
        prediction.provenance["ctdna_status"] = "NOT_WIRED_INTO_PROPHET"
        prediction.provenance["ctdna_note"] = (
            "ctDNA/MRD signals are accepted by Kill Chain (add_ctdna_signal) but are not "
            "wired into Prophet resistance probability. This is a known gap (RES-OV-P0-006)."
        )

        return prediction

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _is_myeloma(disease_type: str) -> bool:
        """True when the disease label denotes multiple myeloma."""
        d = (disease_type or "").lower()
        return ("myeloma" in d) or (d.strip() in {"mm", "mml"}) or d.startswith("mm_")

    @staticmethod
    def _mrd_dict_to_signal(mrd_dict: Dict[str, Any]) -> Optional[ResistanceSignalData]:
        """Convert a detect_mrd_signal() dict into a ResistanceSignalData for the engine.

        Returns None when no MRD signal was detected (keeps the signal list clean and
        preserves the prior signal_count semantics for patients without ctDNA data).
        Probability is derived from the MRD tier (monitoring-grade, NOT a locked
        clinical threshold) so a detected MRD signal contributes to, but never
        dominates, the aggregate resistance probability.
        """
        if not mrd_dict or not mrd_dict.get("detected"):
            return None
        tier = (mrd_dict.get("tier") or "").upper()
        tier_prob = {"HIGH": 0.70, "INTERMEDIATE": 0.50, "LOW": 0.30}.get(tier, 0.40)
        conf = float(mrd_dict.get("confidence", 0.5) or 0.5)
        prov = dict(mrd_dict.get("provenance") or {})
        prov["wired_by"] = "LEVEL-7_dark_surface"
        prov["actionability"] = prov.get("actionability", "monitoring_only_v1")
        return ResistanceSignalData(
            signal_type=ResistanceSignal.MRD_CTDNA,
            detected=True,
            probability=tier_prob,
            confidence=max(0.0, min(1.0, conf)),
            rationale=mrd_dict.get("rationale", "MRD/ctDNA signal detected."),
            provenance=prov,
        )


def _extract_coordinate_variants(
    mutations: Optional[List[Dict[str, Any]]] = None,
    tumor_context: Optional[Dict[str, Any]] = None,
    patient_profile: Optional[Dict[str, Any]] = None,
    default_assembly: str = "GRCh38",
) -> List[Dict[str, Any]]:
    """
    Extract and normalize coordinate-bearing variants (chrom, pos, ref, alt)
    from mutations list, tumor_context, and/or patient_profile.
    """
    raw_candidates: List[Dict[str, Any]] = []
    if isinstance(mutations, list):
        raw_candidates.extend(m for m in mutations if isinstance(m, dict))
    if isinstance(tumor_context, dict):
        for key in ("somatic_mutations", "mutations", "variants", "germline_mutations"):
            sub = tumor_context.get(key)
            if isinstance(sub, list):
                raw_candidates.extend(m for m in sub if isinstance(m, dict))
    if isinstance(patient_profile, dict):
        for key in ("somatic_mutations", "germline_mutations", "mutations", "variants"):
            sub = patient_profile.get(key)
            if isinstance(sub, list):
                raw_candidates.extend(m for m in sub if isinstance(m, dict))
        tc = patient_profile.get("tumor_context")
        if isinstance(tc, dict):
            for key in ("somatic_mutations", "mutations", "variants"):
                sub = tc.get(key)
                if isinstance(sub, list):
                    raw_candidates.extend(m for m in sub if isinstance(m, dict))

    context_asm = (
        (tumor_context or {}).get("genome_build")
        or (tumor_context or {}).get("assembly")
        or (patient_profile or {}).get("assembly")
        or default_assembly
        or "GRCh38"
    )

    valid_alleles = set("ACGTN")
    seen = set()
    extracted: List[Dict[str, Any]] = []

    for m in raw_candidates:
        chrom_raw = m.get("chrom") if m.get("chrom") is not None else m.get("chromosome")
        pos_raw = m.get("pos") if m.get("pos") is not None else m.get("position")
        ref_raw = m.get("ref") or m.get("reference") or m.get("ref_allele")
        alt_raw = m.get("alt") or m.get("alternate") or m.get("alt_allele")

        if chrom_raw is None or pos_raw is None or not ref_raw or not alt_raw:
            continue

        chrom = str(chrom_raw).strip()
        if chrom.lower().startswith("chr"):
            chrom = chrom[3:]
        if chrom == "23":
            chrom = "X"
        elif chrom == "24":
            chrom = "Y"
        elif chrom.upper() in ("M", "MT") or chrom == "25":
            chrom = "MT"

        try:
            pos = int(pos_raw)
        except (TypeError, ValueError):
            continue

        ref = str(ref_raw).strip().upper()
        alt = str(alt_raw).strip().upper()
        if not ref or not alt or ref == "-" or alt == "-":
            continue
        if not (set(ref) <= valid_alleles and set(alt) <= valid_alleles):
            continue

        variant_asm = m.get("build") or m.get("assembly")
        context_explicit = (
            (tumor_context or {}).get("genome_build")
            or (tumor_context or {}).get("assembly")
            or (patient_profile or {}).get("assembly")
            or (patient_profile or {}).get("genome_build")
        )
        assembly_explicit = bool(variant_asm or context_explicit)
        asm = str(variant_asm or context_explicit or context_asm or "GRCh38")
        dedup_key = (chrom, pos, ref, alt)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        extracted.append({
            "gene": m.get("gene"),
            "hgvs_p": m.get("hgvs_p") or m.get("protein_change"),
            "hgvs_c": m.get("hgvs_c"),
            "chrom": chrom,
            "pos": pos,
            "ref": ref,
            "alt": alt,
            "assembly": asm,
            "assembly_explicit": assembly_explicit,
        })

    return extracted


class Evo2SAEExtractor_RUO:
    """
    RESEARCH USE ONLY ENGINE (TRUE GOODFIRE 32K SAE).
    Deep learning extraction path via SAEModelService (Goodfire/Evo-2-Layer-26-Mixed on Evo2 7B).
    """
    async def run(
        self,
        mutations: Optional[List[Dict[str, Any]]] = None,
        tumor_context: Optional[Dict[str, Any]] = None,
        patient_profile: Optional[Dict[str, Any]] = None,
        current_sae_features: Optional[Dict[str, Any]] = None,
        model_id: str = "evo2_7b_base",
        assembly: str = "GRCh38",
        window: int = 8192,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        from api.services.sae_model_service import (
            get_sae_service,
            normalize_sae_feature_payload,
        )

        if patient_profile is None and isinstance(kwargs.get("profile"), dict):
            patient_profile = kwargs["profile"]
        extra_variants = kwargs.get("variants")
        combined_mutations = list(mutations or [])
        if isinstance(extra_variants, list):
            combined_mutations.extend(v for v in extra_variants if isinstance(v, dict))

        coord_variants = _extract_coordinate_variants(
            mutations=combined_mutations,
            tumor_context=tumor_context,
            patient_profile=patient_profile,
            default_assembly=assembly,
        )

        if not coord_variants:
            fallback_norm = normalize_sae_feature_payload(current_sae_features or {})
            diamond_sig = await ovarian.detect_diamond_features(fallback_norm)
            return {
                "status": "fallback",
                "sae_mode": "heuristic_fallback_only",
                "reason": "no_coordinate_variants",
                "features": fallback_norm.get("features", {}),
                "diamond_features": fallback_norm.get("diamond_features", {}),
                "top_features": fallback_norm.get("top_features", []),
                "diamond_signal": diamond_sig,
                "provenance": {
                    "sae_mode": "heuristic_fallback_only",
                    "engine": "Evo2SAEExtractor_RUO",
                    "model_id": model_id,
                    "sae_repo": "Goodfire/Evo-2-Layer-26-Mixed",
                    "sae_layer": "blocks.26",
                    "variant_extractions": [],
                    "variants_extracted_count": 0,
                    "fallback_reason": "no_coordinate_variants",
                },
            }

        from api.services.sae.platinum_aggregate import NATURE8_INDICES, strand_for

        sae_service = get_sae_service()
        successful_payloads: List[Dict[str, Any]] = []
        variant_extractions: List[Dict[str, Any]] = []
        variant_rows: List[Dict[str, Any]] = []
        errors: List[str] = []

        for var in coord_variants:
            if str(var["ref"]).upper() == str(var["alt"]).upper():
                variant_rows.append({
                    "gene": var.get("gene"),
                    "chrom": var["chrom"],
                    "pos": var["pos"],
                    "ref": var["ref"],
                    "alt": var["alt"],
                    "assembly": var["assembly"],
                    "assembly_explicit": bool(var.get("assembly_explicit")),
                    "wt_identity": True,
                    "nature_features_downstream_100bp_abs_delta": {
                        str(idx): 0.0 for idx in NATURE8_INDICES
                    },
                })
                variant_extractions.append({
                    "gene": var.get("gene"),
                    "chrom": var["chrom"],
                    "pos": var["pos"],
                    "ref": var["ref"],
                    "alt": var["alt"],
                    "assembly": var["assembly"],
                    "model_id": model_id,
                    "status": "wt_identity",
                    "wt_identity": True,
                })
                continue
            try:
                raw_resp = await sae_service.extract_features_from_variant(
                    chrom=var["chrom"],
                    pos=var["pos"],
                    ref=var["ref"],
                    alt=var["alt"],
                    model_id=model_id,
                    assembly=var["assembly"],
                    window=window,
                    gene=var.get("gene"),
                    strand=strand_for(var.get("gene")),
                )
                norm_resp = normalize_sae_feature_payload(raw_resp)
                successful_payloads.append(norm_resp)
                variant_rows.append({
                    "gene": var.get("gene"),
                    "chrom": var["chrom"],
                    "pos": var["pos"],
                    "ref": var["ref"],
                    "alt": var["alt"],
                    "assembly": var["assembly"],
                    "assembly_explicit": bool(var.get("assembly_explicit")),
                    "wt_identity": False,
                    "nature_features_downstream_100bp_abs_delta": dict(
                        norm_resp.get("nature_features_downstream_100bp_abs_delta") or {}
                    ),
                    "weights_verified": bool(norm_resp.get("weights_verified")),
                })
                variant_extractions.append({
                    "gene": var.get("gene"),
                    "chrom": var["chrom"],
                    "pos": var["pos"],
                    "ref": var["ref"],
                    "alt": var["alt"],
                    "assembly": var["assembly"],
                    "model_id": model_id,
                    "status": "ok",
                    "top_features_count": len(norm_resp.get("top_features") or []),
                    "diamond_features": norm_resp.get("diamond_features", {}),
                    "provenance": norm_resp.get("provenance", {}),
                })
            except Exception as e:
                err_str = str(e)
                errors.append(f"{var['chrom']}:{var['pos']} {var['ref']}>{var['alt']}: {err_str}")
                variant_extractions.append({
                    "gene": var.get("gene"),
                    "chrom": var["chrom"],
                    "pos": var["pos"],
                    "ref": var["ref"],
                    "alt": var["alt"],
                    "assembly": var["assembly"],
                    "model_id": model_id,
                    "status": "error",
                    "error": err_str,
                })

        if not successful_payloads and not variant_rows:
            fallback_norm = normalize_sae_feature_payload(current_sae_features or {})
            diamond_sig = await ovarian.detect_diamond_features(fallback_norm)
            reason_str = f"modal_extraction_failed: {'; '.join(errors)}"
            return {
                "status": "fallback",
                "sae_mode": "heuristic_fallback_only",
                "reason": reason_str,
                "features": fallback_norm.get("features", {}),
                "diamond_features": fallback_norm.get("diamond_features", {}),
                "top_features": fallback_norm.get("top_features", []),
                "diamond_signal": diamond_sig,
                "provenance": {
                    "sae_mode": "heuristic_fallback_only",
                    "engine": "Evo2SAEExtractor_RUO",
                    "model_id": model_id,
                    "sae_repo": "Goodfire/Evo-2-Layer-26-Mixed",
                    "sae_layer": "blocks.26",
                    "variant_extractions": variant_extractions,
                    "variants_extracted_count": 0,
                    "fallback_reason": reason_str,
                },
            }

        aggregated = (
            normalize_sae_feature_payload({"variants": successful_payloads})
            if successful_payloads
            else normalize_sae_feature_payload({})
        )
        diamond_sig = await ovarian.detect_diamond_features(aggregated) if successful_payloads else None

        return {
            "status": "ok",
            "sae_mode": "true_goodfire_32k_ruo",
            "features": aggregated.get("features", {}),
            "diamond_features": aggregated.get("diamond_features", {}),
            "top_features": aggregated.get("top_features", []),
            "diamond_signal": diamond_sig,
            "variant_rows": variant_rows,
            "provenance": {
                "sae_mode": "true_goodfire_32k_ruo",
                "engine": "Evo2SAEExtractor_RUO",
                "model_id": model_id,
                "sae_repo": "Goodfire/Evo-2-Layer-26-Mixed",
                "sae_layer": "blocks.26",
                "variant_extractions": variant_extractions,
                "variants_extracted_count": len(successful_payloads),
                "wt_identity_count": sum(1 for row in variant_rows if row.get("wt_identity")),
                "fallback_reason": None,
            },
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
        # RESEARCH SHADOW ONLY (ZETA_S3_RESEARCH_ENABLED, default off).
        # These inputs feed research telemetry exclusively. They are NOT read by the
        # heuristic engine, signal aggregation, stratification or routing.
        expression_features: Optional[Dict[str, Any]] = None,
        precomputed_s3: Optional[Dict[str, Any]] = None,
        tumor_context: Optional[Dict[str, Any]] = None,
        sae_mode: Optional[str] = None,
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
        
        coord_variants = _extract_coordinate_variants(
            mutations=mutations,
            tumor_context=tumor_context,
            patient_profile=current_sae_features if isinstance(current_sae_features, dict) else None,
        )
        requested_mode = str(sae_mode or mode or "heuristic").strip().lower()
        should_run_ruo = requested_mode in ("ruo", "true_goodfire_32k_ruo") or bool(coord_variants)

        effective_sae_features = dict(current_sae_features) if isinstance(current_sae_features, dict) else current_sae_features
        resolved_sae_mode = "heuristic"
        resolved_engine = "ClinicalHeuristicEngine"
        ruo_result: Optional[Dict[str, Any]] = None

        if should_run_ruo:
            ruo_result = await self.ruo_engine.run(
                mutations=mutations,
                tumor_context=tumor_context,
                current_sae_features=effective_sae_features if isinstance(effective_sae_features, dict) else None,
                model_id="evo2_7b_base",
            )
            if effective_sae_features is None:
                effective_sae_features = {}
            if ruo_result.get("status") == "ok":
                merged_features = dict(effective_sae_features.get("features") or {})
                for fk, fv in (ruo_result.get("features") or {}).items():
                    prev_v = merged_features.get(fk)
                    if prev_v is None or float(fv) > float(prev_v):
                        merged_features[fk] = float(fv)
                effective_sae_features["features"] = merged_features
                effective_sae_features["diamond_features"] = dict(ruo_result.get("diamond_features") or {})
                effective_sae_features["top_features"] = list(ruo_result.get("top_features") or [])
                effective_sae_features["sae_mode"] = "true_goodfire_32k_ruo"
                resolved_sae_mode = "true_goodfire_32k_ruo"
                resolved_engine = "Evo2SAEExtractor_RUO"
            else:
                resolved_sae_mode = "heuristic_fallback_only"
                resolved_engine = "ClinicalHeuristicEngine"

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

        # SAE verdict replaces the heuristic number only when extract succeeded
        # AND the patient supplied explicit GRCh38 coordinates.
        # ClinicalHeuristicEngine runs only when extract fails or coords are missing.
        sae_verdict = None
        use_sae_verdict = (
            ruo_result is not None
            and ruo_result.get("status") == "ok"
            and explicit_grch38(coord_variants)
        )
        if use_sae_verdict:
            sae_verdict = patient_aggregate_from_variant_rows(ruo_result.get("variant_rows") or [])
            fired = sae_verdict["status"] == "scored" and sae_verdict["aggregate"] > 1e-12
            aggregate = float(sae_verdict["aggregate"]) if fired else 0.0
            signal = ResistanceSignalData(
                signal_type=ResistanceSignal.GENE_LEVEL_RESISTANCE,
                detected=fired,
                probability=min(1.0, aggregate) if fired else 0.0,
                confidence=1.0 if fired else 0.0,
                rationale=(
                    f"SAE patient aggregate={aggregate:.6f} "
                    "(Nature-8 coding-strand [0:+100] |delta| sum). "
                    "Higher aggregate is the pre-registered platinum-sensitivity direction. "
                    "WT ref==alt is |delta|==0 and does not fire."
                ),
                provenance={
                    "sae_verdict_source": SAE_VERDICT_SOURCE,
                    "sae_patient_aggregate": aggregate,
                    "aggregate_detail": sae_verdict,
                },
            )
            prediction = ResistancePrediction(
                risk_level=ResistanceRiskLevel.LOW,
                probability=aggregate,
                confidence=1.0 if fired else 0.0,
                signals_detected=[signal] if fired else [],
                signal_count=1 if fired else 0,
                urgency=UrgencyLevel.ROUTINE,
                recommended_actions=[],
                next_line_options=[],
                rationale=[signal.rationale],
                provenance={},
                warnings=[] if fired else ["unscored_no_positive_nature8_downstream_abs_delta"],
                baseline_source="nature8_downstream_100bp_abs_delta",
                baseline_penalty_applied=False,
                alert_level=AlertLevel.NONE,
            )
            resolved_sae_mode = "true_goodfire_32k_ruo"
            resolved_engine = "Evo2SAEExtractor_RUO"
            resolved_verdict_source = SAE_VERDICT_SOURCE
        else:
            prediction = await self.heuristic_engine.run(
                patient_id, disease_type, effective_sae_features,
                baseline_sae_features, treatment_history, current_drug_class,
                mutations, is_post_treatment,
                timing_context=validated_timing_context,
                ca125_series=_raw_ca125_series,
            )
            resolved_sae_mode = "heuristic_fallback_only"
            resolved_engine = "ClinicalHeuristicEngine"
            resolved_verdict_source = "heuristic_fallback_only"

        if prediction.provenance is None:
            prediction.provenance = {}
        prediction.provenance["sae_mode"] = resolved_sae_mode
        prediction.provenance["engine"] = resolved_engine
        prediction.provenance["sae_verdict_source"] = resolved_verdict_source
        if sae_verdict is not None:
            prediction.provenance["sae_patient_aggregate"] = sae_verdict["aggregate"] if (
                sae_verdict["status"] == "scored" and sae_verdict["aggregate"] > 1e-12
            ) else 0.0
            prediction.provenance["sae_aggregate_detail"] = sae_verdict
        if ruo_result is not None:
            prediction.provenance["ruo_extraction"] = ruo_result.get("provenance")
            prediction.provenance["diamond_features"] = ruo_result.get("diamond_features", {})
            if ruo_result.get("reason"):
                prediction.provenance["fallback_reason"] = ruo_result.get("reason")

        if return_object:
            return prediction 
            
        # Serialized path (Legacy/Frontend)
        data = serialize_to_legacy(prediction)
        
        # INJECT PROVENANCE
        if "provenance" not in data:
            data["provenance"] = {}
        
        data["provenance"]["sae_mode"] = resolved_sae_mode
        data["provenance"]["engine"] = resolved_engine
        data["provenance"]["sae_verdict_source"] = resolved_verdict_source
        if sae_verdict is not None:
            data["provenance"]["sae_patient_aggregate"] = prediction.provenance.get("sae_patient_aggregate")
            data["provenance"]["sae_aggregate_detail"] = sae_verdict
        data["provenance"]["certified_by"] = "Zo_Audit_2026_01_29"
        if ruo_result is not None:
            data["provenance"]["ruo_extraction"] = ruo_result.get("provenance")
            data["provenance"]["diamond_features"] = ruo_result.get("diamond_features", {})
            if ruo_result.get("reason"):
                data["provenance"]["fallback_reason"] = ruo_result.get("reason")
        # PATCH 6 — RES-OV-P0-006: Explicit ctDNA stub label
        # ctDNA/MRD signals are accepted by Kill Chain (add_ctdna_signal) but are NOT
        # wired into Prophet resistance probability. This is a known gap.
        data["provenance"]["ctdna_status"] = "NOT_WIRED_INTO_PROPHET"
        data["provenance"]["ctdna_note"] = (
            "ctDNA/MRD signals are accepted by Kill Chain (add_ctdna_signal) but are not "
            "wired into Prophet resistance probability. This is a known gap (RES-OV-P0-006)."
        )
        # MRD/ctDNA remains prognostic-only with EXACTLY zero contribution to the
        # resistance probability. Asserted by the research invariant tests.
        data["provenance"]["mrd_contribution_to_probability"] = 0.0

        # LEGACY COMPATIBILITY BLOCK (clearly labeled, read-only mirror).
        # The clinical/legacy score stays exactly where consumers already read it.
        # This block only *names* it so a reader can never mistake a research
        # shadow score for the operative one. Added unconditionally, so it is
        # identical with the research flag on and off.
        data["legacy_compatibility"] = {
            "label": "LEGACY_CLINICAL_SCORE__AUTHORITATIVE_FOR_THIS_ENDPOINT",
            "engine": resolved_engine,
            "probability": data.get("probability"),
            "risk_level": data.get("risk_level"),
            "confidence": data.get("confidence"),
            "source_fields": ["probability", "risk_level", "confidence"],
            "note": (
                "Research shadow scorers are reported separately under "
                "'research_shadow' and contribute nothing to these values."
            ),
        }

        # RESEARCH SHADOW ATTACHMENT (last, additive only).
        # attach() snapshots the protected clinical keys, adds the "research_shadow"
        # block, then asserts those keys are unchanged. With ZETA_S3_RESEARCH_ENABLED
        # unset it performs no model computation at all.
        data = research_shadow.attach(
            data,
            expression=expression_features,
            precomputed_s3=precomputed_s3,
        )

        return data

def get_resistance_prophet_service() -> ResistanceProphetService:
    return ResistanceProphetService()

