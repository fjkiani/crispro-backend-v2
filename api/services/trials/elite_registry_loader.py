"""
Elite Registry Loader — load the 144-trial MoA-tagged registry for the matcher.

Loads the frozen Elite Registry (144 trials, 8D moa_vectors, Cohere / llm_only) from
Cloudflare R2, with a local-cache fallback. Cached in-process after first load so repeated
match requests do not re-fetch.

Registry object schema (per trial_id):
    {
      "moa_vector":   {ddr, mapk, pi3k, vegf, her2, io, efflux, rss},  # 8D dict
      "primary_moa":  str,
      "confidence":   float,
      "rationale":    str,
      "disease":      str,
      "title":        str,
      ...
    }

Credentials are read from the environment only (never hardcoded). R2 config falls back to
the documented tessera-embeddings bucket/prefix if env vars are unset.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# ── R2 location of the frozen registry (env-overridable) ───────────────────────
R2_ENDPOINT = os.getenv(
    "R2_ENDPOINT",
    "https://8b62be35345ae5b4251f6cb624d34f22.r2.cloudflarestorage.com",
)
R2_BUCKET = os.getenv("R2_BUCKET", "tessera-embeddings")
R2_REGISTRY_KEY = os.getenv(
    "R2_REGISTRY_KEY",
    "moa_vectors/llm_8d_v2_prod/20260708/trial_moa_full_records.json",
)
# Local cache fallback (path inside results volume or canonical repo api/resources)
_DEFAULT_REPO_REGISTRY = str(
    Path(__file__).resolve().parents[2] / "resources" / "trial_moa_vectors.REBUILT.json"
)
LOCAL_CACHE = os.getenv(
    "ELITE_REGISTRY_LOCAL",
    "/mnt/results/moa_tagging/trial_moa_full_records.json"
    if Path("/mnt/results/moa_tagging/trial_moa_full_records.json").exists()
    else _DEFAULT_REPO_REGISTRY,
)
REGISTRY_VERSION = os.getenv("ELITE_REGISTRY_VERSION", "llm_8d_v2_prod/20260708")

_CACHE: Optional[Dict[str, Any]] = None


def _load_from_r2() -> Optional[Dict[str, Any]]:
    """Fetch the registry JSON from R2. Returns None on any failure (caller falls back)."""
    key = os.getenv("R2_ACCESS_KEY_ID")
    secret = os.getenv("R2_SECRET_ACCESS_KEY")
    if not key or not secret:
        logger.info("[registry] R2 creds not in env — skipping R2, using local cache")
        return None
    try:
        import boto3  # lazy import; boto3 may not be needed if local cache hits

        s3 = boto3.client(
            "s3",
            endpoint_url=R2_ENDPOINT,
            aws_access_key_id=key,
            aws_secret_access_key=secret,
            region_name="auto",
        )
        body = s3.get_object(Bucket=R2_BUCKET, Key=R2_REGISTRY_KEY)["Body"].read()
        data = json.loads(body)
        logger.info("[registry] loaded %d trials from R2 %s/%s", len(data), R2_BUCKET, R2_REGISTRY_KEY)
        return data
    except Exception as exc:  # noqa: BLE001 — fall back to local on ANY R2 error
        logger.warning("[registry] R2 load failed (%s) — falling back to local cache", exc)
        return None


def _load_from_local() -> Optional[Dict[str, Any]]:
    p = Path(LOCAL_CACHE)
    if not p.exists():
        logger.error("[registry] local cache not found: %s", p)
        return None
    with p.open() as f:
        data = json.load(f)
    logger.info("[registry] loaded %d trials from local cache %s", len(data), p)
    return data


def load_registry(force_reload: bool = False) -> Dict[str, Any]:
    """
    Load the 144-trial Elite Registry (R2 first, local cache fallback), cached in-process.

    Returns:
        Dict[trial_id, trial_record].

    Raises:
        RuntimeError if neither R2 nor the local cache can provide the registry.
    """
    global _CACHE
    if _CACHE is not None and not force_reload:
        return _CACHE

    data = _load_from_r2()
    if data is None:
        data = _load_from_local()
    if data is None:
        raise RuntimeError(
            "Elite Registry unavailable: R2 fetch failed and local cache "
            f"'{LOCAL_CACHE}' not found."
        )
    if not isinstance(data, dict) or not data:
        raise RuntimeError("Elite Registry loaded but is empty or not a dict.")

    _CACHE = data
    return _CACHE


def registry_info() -> Dict[str, Any]:
    """Lightweight metadata about the loaded registry (for the response envelope)."""
    reg = load_registry()
    return {"n_trials": len(reg), "registry_version": REGISTRY_VERSION}
