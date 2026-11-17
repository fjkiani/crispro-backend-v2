"""
SAE Model Service: Client helper for extracting SAE features from Evo2 activations.
Provides a Python interface to the SAE Modal service.
"""
import httpx
import os
from typing import Dict, Any, List, Optional
from loguru import logger

# Primary: crispro-test workspace (Modal app `sae-service`, ASGI cls SAEService → *-saeservice-api).
DEFAULT_SAE_SERVICE_URL = (
    "https://crispro-test--sae-service-saeservice-api.us-east.modal.run"
)
_SAE_URL_CANDIDATES_DEFAULT = (
    DEFAULT_SAE_SERVICE_URL,
    "https://crispro-test--sae-service-saeservice-api.modal.run",
    "https://fjkiani--sae-service-saeservice-api.us-east.modal.run",
    "https://fjkiani--sae-service-saeservice-api.modal.run",
)
SAE_TIMEOUT = 120.0
_LEGACY_DISABLED_SAE_PREFIX = "https://crispro--sae-service"


def is_legacy_disabled_sae_workspace_url(url: Optional[str]) -> bool:
    """True for the disabled `crispro--` Modal workspace (404 workspace_disabled)."""
    if not url:
        return False
    return str(url).rstrip("/").lower().startswith(_LEGACY_DISABLED_SAE_PREFIX)


def normalize_sae_service_url(url: Optional[str]) -> Optional[str]:
    """Strip placeholders and remap legacy crispro-- URLs to the live crispro-test default."""
    if not url or url == "https://your-modal-url-here.modal.run":
        return None
    base = str(url).rstrip("/")
    if is_legacy_disabled_sae_workspace_url(base):
        logger.warning(
            "SAE_SERVICE_URL targets disabled crispro-- workspace; "
            f"falling back to {DEFAULT_SAE_SERVICE_URL}"
        )
        return DEFAULT_SAE_SERVICE_URL
    return base


SAE_SERVICE_URL = (
    normalize_sae_service_url(os.getenv("SAE_SERVICE_URL")) or DEFAULT_SAE_SERVICE_URL
)


def resolve_sae_candidate_urls(primary: Optional[str] = None) -> List[str]:
    """Ordered unique Modal SAE base URLs to try (primary + env + regional mirrors)."""
    urls: List[str] = []
    for u in (
        normalize_sae_service_url(primary),
        normalize_sae_service_url(os.getenv("SAE_SERVICE_URL")),
        normalize_sae_service_url(os.getenv("SAE_SERVICE_URL_FALLBACK")),
        *_SAE_URL_CANDIDATES_DEFAULT,
    ):
        if not u:
            continue
        base = str(u).rstrip("/")
        if is_legacy_disabled_sae_workspace_url(base):
            continue
        if base and base not in urls and "your-modal-url-here" not in base:
            urls.append(base)
    if not urls:
        urls = list(_SAE_URL_CANDIDATES_DEFAULT)
    return urls


def classify_sae_http_failure(status_code: int, body: str) -> str:
    """Map Modal/HTTP failures to a stable reason code for provenance."""
    text = (body or "").lower()
    if "workspace" in text and "disabled" in text:
        return "workspace_disabled"
    if status_code == 404:
        return "route_or_app_not_found"
    if status_code in (401, 403):
        return "auth_forbidden"
    if status_code >= 500:
        return "upstream_5xx"
    return f"http_{status_code}"

DIAMOND_SAE_INDICES: List[int] = [27607, 26220, 16337, 12893, 6020, 22868, 1407, 31362, 9738]
NATURE_2026_SAE_INDICES: List[int] = [24278, 15680, 1050, 25666, 28339, 28741, 22326, 9449]
TRACKED_SAE_INDICES: List[int] = DIAMOND_SAE_INDICES + NATURE_2026_SAE_INDICES

_DIAMOND_SUB_KEYS = (
    "diamond_features_focal",
    "diamond_features_ref_focal",
    "diamond_features_delta",
    "diamond_features_abs_delta",
    "diamond_features_peak_delta",
    "diamond_features_pre_topk",
    "diamond_features_post_topk",
    "diamond_features_downstream_100bp_alt",
    "diamond_features_downstream_100bp_ref",
    "diamond_features_downstream_100bp_delta",
    "diamond_features_downstream_100bp_abs_delta",
    "diamond_features_downstream_100bp_peak_delta",
)

_NATURE_SUB_KEYS = (
    "nature_features_focal",
    "nature_features_ref_focal",
    "nature_features_delta",
    "nature_features_abs_delta",
    "nature_features_peak_delta",
    "nature_features_pre_topk",
    "nature_features_post_topk",
    "nature_features_downstream_100bp_alt",
    "nature_features_downstream_100bp_ref",
    "nature_features_downstream_100bp_delta",
    "nature_features_downstream_100bp_abs_delta",
    "nature_features_downstream_100bp_peak_delta",
)


def normalize_sae_feature_payload(raw_sae: Any) -> Dict[str, Any]:
    """
    Normalize heterogeneous SAE payloads into a canonical dict containing:
      - "features": {str(idx): float(val), ...}
      - "diamond_features": {str(idx): float(val) for idx in DIAMOND_SAE_INDICES}
      - "nature_features": {str(idx): float(val) for idx in NATURE_2026_SAE_INDICES}
      - "top_features": [{"index": int(idx), "value": float(val)}, ...]
    while preserving any existing metadata/provenance/delta keys.

    Accepts:
      a) Modal response dict with top_features: [{"index": 27607, "value": 0.85}, ...]
      b) Modal response dict with diamond_features / nature_features / downstream_100bp readouts
      c) Dict with features: {"27607": 0.85} or [{"index": 27607, "value": 0.85}] or [{"id": "27607", "activation": 0.85}]
      d) Direct flat mapping {"27607": 0.85, ...}
      e) Multi-variant aggregated payloads {"variants": [...]} or list of variant payloads
    """
    if raw_sae is None:
        return {"features": {}, "diamond_features": {}, "nature_features": {}, "top_features": []}

    features_map: Dict[str, float] = {}
    has_sae_data = False
    aggregated_sub_dicts: Dict[str, Dict[str, float]] = {}

    def _merge_feat(idx_key: Any, val: Any) -> None:
        nonlocal has_sae_data
        if idx_key is None or val is None:
            return
        s_key = str(idx_key).strip()
        if s_key.lower().startswith("feature_"):
            s_key = s_key.split("_", 1)[1]
        elif s_key.lower().startswith("f/") and s_key[2:].isdigit():
            s_key = s_key[2:]
        elif s_key.lower().startswith("f") and s_key[1:].isdigit():
            s_key = s_key[1:]
        if not s_key.isdigit():
            return
        try:
            f_val = float(val)
        except (TypeError, ValueError):
            return
        has_sae_data = True
        prev = features_map.get(s_key)
        if prev is None or f_val > prev:
            features_map[s_key] = f_val

    def _merge_sub_dict(sub_name: str, sub_map: Dict[Any, Any]) -> None:
        bucket = aggregated_sub_dicts.setdefault(sub_name, {})
        for k, v in sub_map.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            sk = str(k).strip()
            prev = bucket.get(sk)
            if prev is None or abs(fv) > abs(prev):
                bucket[sk] = fv

    def _consume_list(items: List[Any]) -> None:
        nonlocal has_sae_data
        if not items:
            return
        # Check if dense numeric vector
        if all(isinstance(x, (int, float)) for x in items[: min(10, len(items))]):
            has_sae_data = True
            for d_idx in TRACKED_SAE_INDICES:
                if d_idx < len(items):
                    _merge_feat(d_idx, items[d_idx])
            for i, v in enumerate(items):
                if v and float(v) != 0.0:
                    _merge_feat(i, v)
            return

        for item in items:
            if not isinstance(item, dict):
                continue
            if "index" in item or "feature_index" in item or "id" in item:
                idx = (
                    item.get("index")
                    if item.get("index") is not None
                    else (
                        item.get("feature_index")
                        if item.get("feature_index") is not None
                        else item.get("id")
                    )
                )
                val = (
                    item.get("value")
                    if item.get("value") is not None
                    else (
                        item.get("activation")
                        if item.get("activation") is not None
                        else (
                            item.get("abs_delta")
                            if item.get("abs_delta") is not None
                            else (
                                item.get("peak_delta_100bp")
                                if item.get("peak_delta_100bp") is not None
                                else item.get("score")
                            )
                        )
                    )
                )
                _merge_feat(idx, val)
            else:
                # Could be a nested variant payload inside a list
                sub = normalize_sae_feature_payload(item)
                for k, v in (sub.get("features") or {}).items():
                    _merge_feat(k, v)
                for s_key in _DIAMOND_SUB_KEYS + _NATURE_SUB_KEYS:
                    if isinstance(sub.get(s_key), dict):
                        _merge_sub_dict(s_key, sub[s_key])

    def _consume_dict(d: Dict[str, Any]) -> None:
        nonlocal has_sae_data
        # 1) Multi-variant list
        if isinstance(d.get("variants"), list):
            for var_item in d["variants"]:
                if isinstance(var_item, dict):
                    sub = normalize_sae_feature_payload(var_item)
                    for k, v in (sub.get("features") or {}).items():
                        _merge_feat(k, v)
                    for s_key in _DIAMOND_SUB_KEYS + _NATURE_SUB_KEYS:
                        if isinstance(sub.get(s_key), dict):
                            _merge_sub_dict(s_key, sub[s_key])

        # 2) top_features list
        if isinstance(d.get("top_features"), list):
            if len(d["top_features"]) > 0:
                has_sae_data = True
            _consume_list(d["top_features"])

        # 3) diamond_features_* and nature_features_* readouts
        for d_field in (
            "diamond_features_focal",
            "diamond_features_abs_delta",
            "diamond_features_pre_topk",
            "diamond_features_post_topk",
            "diamond_features_downstream_100bp_alt",
            "diamond_features_downstream_100bp_abs_delta",
            "diamond_features",
            "nature_features_focal",
            "nature_features_abs_delta",
            "nature_features_pre_topk",
            "nature_features_post_topk",
            "nature_features_downstream_100bp_alt",
            "nature_features_downstream_100bp_abs_delta",
            "nature_features",
        ):
            sub_d = d.get(d_field)
            if isinstance(sub_d, dict):
                if len(sub_d) > 0:
                    has_sae_data = True
                for k, v in sub_d.items():
                    _merge_feat(k, v)
            elif isinstance(sub_d, list):
                _consume_list(sub_d)

        # 4) features / activations
        for f_field in ("features", "activations"):
            sub_f = d.get(f_field)
            if isinstance(sub_f, dict):
                if len(sub_f) > 0:
                    has_sae_data = True
                for k, v in sub_f.items():
                    _merge_feat(k, v)
            elif isinstance(sub_f, list):
                _consume_list(sub_f)

        # 5) Direct flat numeric keys on the dict itself
        skip_keys = {
            "variants",
            "top_features",
            "top_delta_features",
            "top_peak_delta_features",
            "diamond_features",
            "nature_features",
            "features",
            "activations",
            "coding_strand",
            *_DIAMOND_SUB_KEYS,
            *_NATURE_SUB_KEYS,
        }
        for k, v in d.items():
            if k in skip_keys:
                continue
            if str(k).strip().isdigit() and isinstance(v, (int, float)):
                _merge_feat(k, v)

    if isinstance(raw_sae, list):
        _consume_list(raw_sae)
        out: Dict[str, Any] = {}
    elif isinstance(raw_sae, dict):
        out = dict(raw_sae)
        _consume_dict(raw_sae)
    else:
        return {"features": {}, "diamond_features": {}, "nature_features": {}, "top_features": []}

    if not has_sae_data:
        out.setdefault("features", {})
        out.setdefault("diamond_features", {})
        out.setdefault("nature_features", {})
        return out

    diamond_features: Dict[str, float] = {
        str(idx): float(features_map.get(str(idx), 0.0))
        for idx in DIAMOND_SAE_INDICES
    }
    for d_key, d_val in diamond_features.items():
        if d_key not in features_map:
            features_map[d_key] = d_val

    nature_features: Dict[str, float] = {
        str(idx): float(features_map.get(str(idx), 0.0))
        for idx in NATURE_2026_SAE_INDICES
    }
    for n_key, n_val in nature_features.items():
        if n_key not in features_map:
            features_map[n_key] = n_val

    out["features"] = features_map
    out["diamond_features"] = diamond_features
    out["nature_features"] = nature_features

    # Normalize & preserve focal/delta/pre_topk/post_topk/downstream_100bp sub-dicts if present
    for sub_key in _DIAMOND_SUB_KEYS:
        existing_sub = out.get(sub_key) or aggregated_sub_dicts.get(sub_key)
        if isinstance(existing_sub, dict):
            out[sub_key] = {
                str(idx): float(existing_sub.get(str(idx), existing_sub.get(idx, 0.0)) or 0.0)
                for idx in DIAMOND_SAE_INDICES
            }

    for sub_key in _NATURE_SUB_KEYS:
        existing_sub = out.get(sub_key) or aggregated_sub_dicts.get(sub_key)
        if isinstance(existing_sub, dict):
            out[sub_key] = {
                str(idx): float(existing_sub.get(str(idx), existing_sub.get(idx, 0.0)) or 0.0)
                for idx in NATURE_2026_SAE_INDICES
            }

    if "weights_verified" not in out:
        prov = out.get("provenance") if isinstance(out.get("provenance"), dict) else {}
        model_label = str(prov.get("model") or "")
        out["weights_verified"] = bool(
            prov.get("weights_verified")
            or ("Goodfire/Evo-2-Layer-26-Mixed" in model_label and "random" not in model_label.lower())
        )

    if not isinstance(out.get("top_features"), list) or len(out["top_features"]) == 0:
        sorted_feats = sorted(features_map.items(), key=lambda kv: kv[1], reverse=True)[:64]
        out["top_features"] = [
            {"index": int(k), "value": float(v)}
            for k, v in sorted_feats
        ]

    return out


class SAEModelService:
    """Client for SAE feature extraction service."""
    
    def __init__(self, service_url: Optional[str] = None):
        """
        Initialize SAE model service client.
        
        Args:
            service_url: Optional custom SAE service URL. Defaults to SAE_SERVICE_URL env var.
        """
        raw = (
            service_url
            if service_url is not None
            else os.getenv("SAE_SERVICE_URL", DEFAULT_SAE_SERVICE_URL)
        )
        self.service_url = normalize_sae_service_url(raw) or DEFAULT_SAE_SERVICE_URL
        if not self.service_url or self.service_url == "https://your-modal-url-here.modal.run":
            logger.warning("SAE service URL not configured. Set SAE_SERVICE_URL environment variable.")
            self.configured = False
        else:
            self.configured = True
        self.candidate_urls = resolve_sae_candidate_urls(self.service_url)

    async def _post_extract_features(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """POST /extract_features against candidate Modal bases; fail with classified reason."""
        last_error: Optional[str] = None
        last_reason = "unknown"
        tried: List[str] = []
        async with httpx.AsyncClient(timeout=SAE_TIMEOUT) as client:
            for base in self.candidate_urls:
                url = f"{base}/extract_features"
                tried.append(url)
                try:
                    response = await client.post(
                        url,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                    )
                    if response.status_code == 200:
                        if base != self.service_url:
                            logger.info(f"SAE extract_features succeeded via fallback URL: {base}")
                            self.service_url = base
                        return response.json()
                    reason = classify_sae_http_failure(response.status_code, response.text)
                    last_reason = reason
                    last_error = f"{response.status_code} {response.text[:500]}"
                    logger.error(
                        f"SAE feature extract {response.status_code} at {url} "
                        f"(reason={reason}): {response.text[:300]}"
                    )
                    if reason in ("workspace_disabled", "route_or_app_not_found"):
                        continue
                    if reason == "auth_forbidden":
                        break
                except httpx.RequestError as e:
                    last_reason = "connection_error"
                    last_error = str(e)
                    logger.error(f"SAE service connection error at {url}: {e}")
        raise RuntimeError(
            f"SAE service error [{last_reason}]: {last_error}; "
            f"route=/extract_features tried={tried}"
        )
    
    async def extract_features_from_activations(
        self,
        activations: List[List[List[float]]],
        provenance: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Extract SAE features from pre-computed Evo2 layer 26 activations.
        """
        if not self.configured:
            raise ValueError("SAE service not configured. Set SAE_SERVICE_URL.")
        
        payload = {"activations": activations}
        result = await self._post_extract_features(payload)
        if provenance:
            if "provenance" not in result:
                result["provenance"] = {}
            result["provenance"].update(provenance)
        return normalize_sae_feature_payload(result)
    
    async def extract_features_from_variant(
        self,
        chrom: str,
        pos: int,
        ref: str,
        alt: str,
        model_id: str = "evo2_7b_base",
        assembly: str = "GRCh38",
        window: int = 8192,
        strand: Optional[int] = None,
        gene: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Extract SAE features from a genomic variant via Modal POST /extract_features.
        """
        if not self.configured:
            raise ValueError("SAE service not configured. Set SAE_SERVICE_URL.")
        
        payload: Dict[str, Any] = {
            "chrom": chrom,
            "pos": pos,
            "ref": ref,
            "alt": alt,
            "model_id": model_id,
            "assembly": assembly,
            "window": window,
        }
        if strand in (1, -1):
            payload["strand"] = int(strand)
        if gene:
            payload["gene"] = str(gene)
        
        return normalize_sae_feature_payload(await self._post_extract_features(payload))
    
    async def health_check(self) -> Dict[str, Any]:
        """
        Check if SAE service is healthy and reachable (tries candidate URLs).
        """
        if not self.configured:
            return {
                "status": "not_configured",
                "url": None,
                "message": "SAE_SERVICE_URL not set"
            }
        
        attempts: List[Dict[str, Any]] = []
        # Modal SAE OpenAPI exposes /healthz (not /health).
        health_paths = ("/healthz", "/health")
        async with httpx.AsyncClient(timeout=10.0) as client:
            for base in self.candidate_urls:
                try:
                    response = None
                    for hp in health_paths:
                        response = await client.get(f"{base}{hp}")
                        if response.status_code == 200:
                            break
                    assert response is not None
                    body = response.text
                    reason = classify_sae_http_failure(response.status_code, body) if response.status_code != 200 else "ok"
                    attempts.append({"url": base, "status_code": response.status_code, "reason": reason})
                    if response.status_code == 200:
                        self.service_url = base
                        return {
                            "status": "healthy",
                            "url": base,
                            "response": response.json(),
                            "candidates_tried": attempts,
                        }
                    if reason in ("workspace_disabled", "route_or_app_not_found"):
                        continue
                    if reason == "auth_forbidden":
                        break
                except Exception as e:
                    attempts.append({"url": base, "error": str(e), "reason": "connection_error"})
        return {
            "status": "error",
            "url": self.service_url,
            "candidates_tried": attempts,
            "error": "all SAE candidate URLs failed",
        }

# Global singleton instance
_sae_service = None

def get_sae_service() -> SAEModelService:
    """Get the global SAE model service instance."""
    global _sae_service
    if _sae_service is None:
        _sae_service = SAEModelService()
    return _sae_service



