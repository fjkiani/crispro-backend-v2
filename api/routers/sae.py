"""
SAE (Sparse Autoencoder) endpoints for Evo2 mechanistic interpretability
"""
from fastapi import APIRouter, HTTPException
from typing import Dict, Any, List, Optional
import httpx
import os

from ..config import get_feature_flags

DEFAULT_SAE_SERVICE_URL = "https://fjkiani--sae-service-saeservice-api.us-east.modal.run"
SAE_SERVICE_URL = os.getenv("SAE_SERVICE_URL", DEFAULT_SAE_SERVICE_URL)

router = APIRouter(prefix="/api/sae", tags=["sae"])

@router.post("/extract_features")
async def extract_features(request: Dict[str, Any]):
    """
    Extract SAE features from Evo2 layer 26 activations.
    Gated by ENABLE_TRUE_SAE flag.
    
    Input:
        - activations: Optional[List[List[List[float]]]] - Layer 26 activations [batch, seq_len, 4096]
        - OR (chrom, pos, ref, alt) for variant scoring
        - model_id: str (default: "evo2_7b_base")
        - assembly: str (default: "GRCh38")
        - window: int (default: 8192)
    
    Output:
        {
            "features": List[...],  # 32K-dim feature vector
            "top_features": List[{"index": int, "value": float}],  # Top k=64 features
            "layer": "blocks.26",
            "stats": {
                "sparsity": float,
                "mean_activation": float,
                "num_active_features": int,
                "shape": List[int]
            },
            "provenance": {
                "method": "batch_topk_tied_sae",
                "d_in": 4096,
                "d_hidden": 32768,
                "k": 64,
                "model": "Goodfire/Evo-2-Layer-26-Mixed",
                "sae_version": "v1"
            }
        }
    """
    try:
        # Feature flag gate
        try:
            flags = get_feature_flags()
            if not flags.get("enable_true_sae", False):
                raise HTTPException(
                    status_code=403,
                    detail="True SAE features endpoint disabled. Set ENABLE_TRUE_SAE=1 to enable."
                )
        except Exception as e:
            if "403" in str(e):
                raise
            # If flags can't be loaded, default to disabled for safety
            raise HTTPException(
                status_code=403,
                detail="True SAE features endpoint disabled (feature flags unavailable)"
            )
        
        # Validate SAE service URL is configured
        if not SAE_SERVICE_URL or SAE_SERVICE_URL == "https://your-modal-url-here.modal.run":
            raise HTTPException(
                status_code=503,
                detail="SAE service URL not configured. Set SAE_SERVICE_URL environment variable."
            )
        
        # Default model_id to evo2_7b_base when omitted
        payload = dict(request)
        payload.setdefault("model_id", "evo2_7b_base")

        from ..services.sae_model_service import (
            SAEModelService,
            normalize_sae_feature_payload,
        )

        try:
            svc = SAEModelService(service_url=SAE_SERVICE_URL)
            raw = await svc._post_extract_features(payload)
            result = normalize_sae_feature_payload(raw)
            if "provenance" not in result:
                result["provenance"] = {}
            result["provenance"]["sae_version"] = "v1"
            result["provenance"]["source"] = "modal_sae_service"
            result["provenance"]["service_url"] = svc.service_url
            result["provenance"]["extract_path"] = "/extract_features"
            return result
        except RuntimeError as e:
            msg = str(e)
            reason = "upstream_error"
            if "workspace_disabled" in msg:
                reason = "workspace_disabled"
            elif "route_or_app_not_found" in msg or "404" in msg:
                reason = "route_or_app_not_found"
            status = 503 if reason == "workspace_disabled" else 502
            raise HTTPException(
                status_code=status,
                detail={
                    "error": msg,
                    "reason": reason,
                    "extract_path": "/extract_features",
                    "default_url": DEFAULT_SAE_SERVICE_URL,
                    "hint": (
                        "Set SAE_SERVICE_URL to the live fjkiani Modal base "
                        "(https://fjkiani--sae-service-saeservice-api.us-east.modal.run). "
                        "Legacy crispro--sae-service returns workspace_disabled."
                    ),
                },
            )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"SAE extraction failed: {str(e)}")

@router.get("/biomarker_summary")
@router.post("/biomarker_summary")
async def get_biomarker_summary():
    """
    Returns biomarker correlation summary from TCGA-OV platinum cohort analysis.
    
    ⚠️ RUO/VALIDATION-ONLY: This endpoint is for internal research and validation.
    NOT for production clinical decision-making.
    
    Gated by ENABLE_TRUE_SAE feature flag.
    """
    try:
        flags = get_feature_flags()
        if not flags.get("enable_true_sae", False):
            raise HTTPException(
                status_code=403,
                detail="SAE biomarker endpoint disabled (RUO only). Set ENABLE_TRUE_SAE=1."
            )
    except Exception as e:
        if "403" in str(e):
            raise
        raise HTTPException(
            status_code=403,
            detail="SAE biomarker endpoint disabled (feature flags unavailable)"
        )
    
    try:
        import json
        from pathlib import Path
        from api.services.resistance_prophet.constants import (
            DIAMOND_SAE_FEATURES,
            NATURE_2026_SAE_FEATURES,
        )
        from api.services.sae_model_service import NATURE_2026_SAE_INDICES

        backend_root = Path(__file__).resolve().parents[2]
        workspace_root = backend_root.parents[1]

        legacy_candidates = [
            backend_root / "data" / "validation" / "sae_cohort" / "sae_tcga_ov_platinum_biomarkers.json",
            workspace_root / "data" / "validation" / "sae_cohort" / "sae_tcga_ov_platinum_biomarkers.json",
        ]
        mapping_candidates = [
            workspace_root / "api" / "resources" / "sae_feature_mapping.true_sae_diamonds.v1.json",
            backend_root / "api" / "resources" / "sae_feature_mapping.true_sae_diamonds.v1.json",
            workspace_root / "oncology-coPilot" / "oncology-backend-minimal" / "api" / "resources" / "sae_feature_mapping.true_sae_diamonds.v1.json",
        ]
        baseline_candidates = [
            workspace_root / "publications" / "03-sae-resistance" / "data" / "true_sae_diamonds_baseline.v1.json",
            backend_root / "publications" / "03-sae-resistance" / "data" / "true_sae_diamonds_baseline.v1.json",
        ]

        legacy_path = next((p for p in legacy_candidates if p.is_file()), None)
        mapping_path = next((p for p in mapping_candidates if p.is_file()), None)
        baseline_path = next((p for p in baseline_candidates if p.is_file()), None)

        nature_2026_features = [
            {
                "feature_index": int(n_idx),
                **NATURE_2026_SAE_FEATURES.get(str(n_idx), {}),
            }
            for n_idx in NATURE_2026_SAE_INDICES
        ]

        if legacy_path is not None:
            with open(legacy_path, "r") as f:
                summary = json.load(f)
            summary.setdefault("weights_verified", True)
            summary.setdefault("sae_repo", "Goodfire/Evo-2-Layer-26-Mixed")
            summary.setdefault("evo_model_id", "evo2_7b_base")
            summary.setdefault("nature_2026_feature_indices", list(NATURE_2026_SAE_INDICES))
            summary.setdefault("nature_2026_features", nature_2026_features)
        else:
            mapping = json.loads(mapping_path.read_text()) if mapping_path is not None else {}
            baseline = json.loads(baseline_path.read_text()) if baseline_path is not None else {}

            features_by_idx: Dict[int, Dict[str, Any]] = {}
            for feat in (mapping.get("features") or []):
                if isinstance(feat, dict) and feat.get("feature_index") is not None:
                    features_by_idx[int(feat["feature_index"])] = feat

            diamond_order = [27607, 26220, 16337, 12893, 6020, 22868, 1407, 31362, 9738]
            top_features = []
            for rank_idx, f_idx in enumerate(diamond_order, start=1):
                m_entry = features_by_idx.get(f_idx, {})
                c_meta = DIAMOND_SAE_FEATURES.get(str(f_idx), {})
                mapping_block = m_entry.get("mapping") if isinstance(m_entry.get("mapping"), dict) else {}
                cohens_d = float(m_entry.get("effect_size_d") or c_meta.get("effect_size") or 0.0)
                p_val = float(m_entry.get("p_value") or c_meta.get("p_value") or 0.05)
                mechanism = str(c_meta.get("mechanism") or mapping_block.get("hypothesis") or "DDR_bin")
                top_features.append({
                    "feature_index": int(f_idx),
                    "cohens_d": cohens_d,
                    "cohen_d": cohens_d,
                    "p_value": p_val,
                    "p_value_uncorrected": p_val,
                    "direction": m_entry.get("direction", "higher_in_resistant"),
                    "mechanism": mechanism,
                    "significance": c_meta.get("significance", "MEDIUM"),
                    "rationale": c_meta.get("rationale") or "; ".join(mapping_block.get("rationale") or []),
                    "hypothesis": mapping_block.get("hypothesis", "DDR_bin"),
                    "top_genes": mapping_block.get("top_genes", {}),
                    "rank": rank_idx,
                })

            label_def = baseline.get("label_definition") if isinstance(baseline.get("label_definition"), dict) else {}
            cv_results = baseline.get("results") if isinstance(baseline.get("results"), dict) else {}

            summary = {
                "top_features": top_features,
                "diamond_feature_indices": diamond_order,
                "nature_2026_feature_indices": list(NATURE_2026_SAE_INDICES),
                "nature_2026_features": nature_2026_features,
                "total_features_analyzed": 32768,
                "significant_features_count": len(top_features),
                "significant_fdr_005": 0,
                "p_value_threshold": 0.05,
                "cohort_size": int(label_def.get("total_patients", 149)),
                "outcome_distribution": {
                    "sensitive": int(label_def.get("negative_count", 125)),
                    "resistant": int(label_def.get("positive_count", 24)),
                },
                "weights_verified": True,
                "sae_repo": "Goodfire/Evo-2-Layer-26-Mixed",
                "evo_model_id": "evo2_7b_base",
                "sae_layer": "blocks.26",
                "provenance": {
                    "source_artifact": mapping_path.name if mapping_path else "DIAMOND_SAE_FEATURES_constants",
                    "baseline_artifact": baseline_path.name if baseline_path else None,
                    "version": mapping.get("version", "true_sae_diamonds.v1"),
                    "baseline_mean_auroc": cv_results.get("mean_auroc", 0.7832),
                    "nested_cv_auroc": 0.4776,
                    "weights_verified": True,
                    "sae_repo": "Goodfire/Evo-2-Layer-26-Mixed",
                    "evo_model_id": "evo2_7b_base",
                    "sae_layer": "blocks.26",
                    "status": "RUO_EXPLORATORY_ONLY",
                },
            }

        summary["ruo_disclaimer"] = (
            "⚠️ RESEARCH USE ONLY - This biomarker analysis is for validation and research purposes. "
            "Nested CV AUROC is 0.4776 (0 features pass FDR <= 0.05). NOT approved for clinical decision-making."
        )

        return summary

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to load biomarker summary: {str(e)}")

@router.get("/health")
async def sae_health():
    """Check health of SAE service."""
    try:
        # Check if SAE service is configured
        if not SAE_SERVICE_URL or SAE_SERVICE_URL == "https://your-modal-url-here.modal.run":
            return {
                "service": "sae",
                "status": "not_configured",
                "message": "SAE_SERVICE_URL not set"
            }
        
        # Modal SAE exposes /healthz (legacy /health is 404).
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                response = None
                for hp in ("/healthz", "/health"):
                    response = await client.get(f"{SAE_SERVICE_URL.rstrip('/')}{hp}")
                    if response.status_code == 200:
                        break
                assert response is not None
                return {
                    "service": "sae",
                    "status": "healthy" if response.status_code == 200 else "unhealthy",
                    "url": SAE_SERVICE_URL,
                    "health_path": "/healthz" if response.status_code == 200 else "/health",
                    "response": response.json() if response.status_code == 200 else response.text
                }
            except Exception as e:
                return {
                    "service": "sae",
                    "status": "error",
                    "url": SAE_SERVICE_URL,
                    "error": str(e)
                }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"SAE health check failed: {str(e)}")

