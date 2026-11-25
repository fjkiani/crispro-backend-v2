"""Normalize pathway_scores for bundle/API contracts."""
from typing import Any, Dict, List, Optional

_CANONICAL_AXIS_KEYS: List[str] = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]
_PATHWAY_SCORES_NORMALIZATION_VERSION = "v1-null-defaults"


def normalize_pathway_scores_with_meta(scores: Any) -> Dict[str, Any]:
    """
    Return pathway_scores dict with canonical eight axis keys (+ preserved upstream keys)
    and pathway_scores_meta for coverage/provenance.
    """
    if not isinstance(scores, dict):
        upstream: Dict[str, Any] = {}
    else:
        upstream = dict(scores)

    upstream_keys_present = sorted([str(k) for k in upstream.keys()])
    defaulted_keys: List[str] = []

    def _pick(*candidates: str) -> Optional[float]:
        for k in candidates:
            if k in upstream:
                try:
                    v = upstream.get(k)
                    if v is None:
                        return None
                    return float(v)
                except Exception:
                    return None
        return None

    def _validate01(v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        try:
            vv = float(v)
            return vv if (0.0 <= vv <= 1.0) else None
        except Exception:
            return None

    out_scores: Dict[str, Any] = dict(upstream)
    canonical_map: Dict[str, Optional[float]] = {
        "ddr": _validate01(_pick("ddr", "DDR")),
        "mapk": _validate01(_pick("mapk", "MAPK", "ras_mapk")),
        "ber": _validate01(_pick("ber", "BER")),
        "hrr": _validate01(_pick("hrr", "HRR")),
        "atr_rss": _validate01(_pick("atr_rss", "ATR_RSS", "atr_replication_stress")),
        "pi3k": _validate01(_pick("pi3k", "PI3K", "Pi3k")),
        "vegf": _validate01(_pick("vegf", "VEGF")),
        "her2": _validate01(_pick("her2", "HER2")),
        "io": _validate01(_pick("io", "IO")),
        "efflux": _validate01(_pick("efflux", "Efflux", "EFFLUX")),
        "rss": _validate01(_pick("rss", "RSS")),
    }

    for k in _CANONICAL_AXIS_KEYS:
        v = canonical_map.get(k, None)
        out_scores[k] = v
        if v is None:
            defaulted_keys.append(k)

    meta = {
        "normalized": True,
        "defaulted": bool(defaulted_keys),
        "defaulted_keys": defaulted_keys,
        "upstream_keys_present": upstream_keys_present,
        "normalization_version": _PATHWAY_SCORES_NORMALIZATION_VERSION,
    }

    return {"pathway_scores": out_scores, "pathway_scores_meta": meta}


def canonical_axis_keys() -> List[str]:
    return list(_CANONICAL_AXIS_KEYS)
