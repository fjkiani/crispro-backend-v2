"""
Configuration module for the oncology backend.
"""
import hashlib
import os
from typing import Any, Dict, Optional
from dotenv import load_dotenv
from httpx import Timeout
from loguru import logger

# Load environment variables from .env file
load_dotenv()

# HIPAA and Security Configuration
HIPAA_MODE = os.getenv("HIPAA_MODE", "false").lower() == "true"
AUDIT_ENABLED = os.getenv("AUDIT_ENABLED", "false").lower() == "true"
LOG_JSON = os.getenv("LOG_JSON", "false").lower() == "true"
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
# Comma-separated list; Render should set ALLOWED_ORIGINS for each production frontend hostname.
# Literal Starlette CORS for api.main lives in api/constants/cors.py (edit there first).
# Defaults include known Render frontends (add new deploy URLs here or via env).
ALLOWED_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:5173,"
        "http://127.0.0.1:3000,http://127.0.0.1:5173,"
        "https://crispro-front-end.onrender.com,"       # production frontend
        "https://crispro-front-end-22.onrender.com,"    # legacy deploy slug
        "https://crispro-front-end-lubq.onrender.com",  # legacy deploy slug
    ).split(",")
    if o.strip()
]

# Database configuration
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

# API keys
DIFFBOT_TOKEN = os.getenv("DIFFBOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# S/P/E Weight Configuration (clinical-grade defaults)
WEIGHT_SEQUENCE = float(os.getenv("WEIGHT_SEQUENCE", "0.35"))
WEIGHT_PATHWAY = float(os.getenv("WEIGHT_PATHWAY", "0.35"))
WEIGHT_EVIDENCE = float(os.getenv("WEIGHT_EVIDENCE", "0.30"))

# Evidence Gate Thresholds (conservative clinical defaults)
EVIDENCE_GATE_THRESHOLD = float(os.getenv("EVIDENCE_GATE_THRESHOLD", "0.7"))
CLINVAR_STRONG_THRESHOLD = float(os.getenv("CLINVAR_STRONG_THRESHOLD", "0.8"))
PATHWAY_ALIGNMENT_THRESHOLD = float(os.getenv("PATHWAY_ALIGNMENT_THRESHOLD", "0.2"))
INSUFFICIENT_SIGNAL_THRESHOLD = float(os.getenv("INSUFFICIENT_SIGNAL_THRESHOLD", "0.02"))

# Feature Flags
# Default massive modes to false for production safety; enable explicitly in research
ENABLE_MASSIVE_MODES = os.getenv("ENABLE_MASSIVE_MODES", "false").lower() == "true"
ENABLE_RESEARCH_MODE = os.getenv("ENABLE_RESEARCH_MODE", "false").lower() == "true"
ENABLE_CALIBRATION_PRELOAD = os.getenv("ENABLE_CALIBRATION_PRELOAD", "true").lower() == "true"
# Global Evo2 disable gate
DISABLE_EVO2 = os.getenv("DISABLE_EVO2", "false").lower() in ("true", "1", "yes")
# Global Literature disable gate
DISABLE_LITERATURE = os.getenv("DISABLE_LITERATURE", "false").lower() in ("true", "1", "yes")
# Global Fusion (AlphaMissense) disable gate
DISABLE_FUSION = os.getenv("DISABLE_FUSION", "false").lower() in ("true", "1", "yes")

# SAE (Sparse Autoencoder) feature flags
# Phase 1: Evo2 activations endpoint (disabled by default)
ENABLE_EVO2_SAE = os.getenv("ENABLE_EVO2_SAE", "false").lower() in ("true", "1", "yes")
# Phase 1: True SAE features from layer 26 (disabled by default)
ENABLE_TRUE_SAE = os.getenv("ENABLE_TRUE_SAE", "false").lower() in ("true", "1", "yes")
logger.info(f"DEBUG: ENABLE_TRUE_SAE resolved to: {ENABLE_TRUE_SAE}") # DEBUG STATEMENT
# Phase 2: True SAE pathway scores (disabled by default, requires feature→pathway mapping)
ENABLE_TRUE_SAE_PATHWAYS = os.getenv("ENABLE_TRUE_SAE_PATHWAYS", "false").lower() in ("true", "1", "yes")

# Spam-safety controls for Evo fan-out (defaults favor safety)
EVO_SPAM_SAFE = os.getenv("EVO_SPAM_SAFE", "true").lower() in ("true", "1", "yes")
EVO_MAX_MODELS = int(os.getenv("EVO_MAX_MODELS", "1" if EVO_SPAM_SAFE else "3"))
EVO_MAX_FLANKS = int(os.getenv("EVO_MAX_FLANKS", "1" if EVO_SPAM_SAFE else "5"))
EVO_DISABLE_TRANSCRIPT_SWEEP = os.getenv("EVO_DISABLE_TRANSCRIPT_SWEEP", "true" if EVO_SPAM_SAFE else "false").lower() in ("true", "1", "yes")
EVO_DISABLE_SYMMETRY = os.getenv("EVO_DISABLE_SYMMETRY", "true" if EVO_SPAM_SAFE else "false").lower() in ("true", "1", "yes")

# API Exposure Flags (enable in dev by default)
ENABLE_INSIGHTS_API = os.getenv("ENABLE_INSIGHTS_API", "true").lower() == "true"
ENABLE_DESIGN_API = os.getenv("ENABLE_DESIGN_API", "true").lower() == "true"
ENABLE_COMMAND_CENTER = os.getenv("ENABLE_COMMAND_CENTER", "true").lower() == "true"

# Operational Mode
OPERATIONAL_MODE = os.getenv("OPERATIONAL_MODE", "research")  # "clinical" or "research"

# Calibration Configuration
CALIBRATION_TTL_HOURS = int(os.getenv("CALIBRATION_TTL_HOURS", "24"))
CALIBRATION_REFRESH_INTERVAL_HOURS = int(os.getenv("CALIBRATION_REFRESH_INTERVAL_HOURS", "6"))

# Common MM genes for preloading
COMMON_MM_GENES = [
    "BRAF", "KRAS", "NRAS", "FGFR3", "TP53", "ATM", "MDM2", 
    "MYC", "CCND1", "CCND2", "CCND3", "BRCA1", "BRCA2", 
    "PSMB5", "CRBN", "IKZF1", "IKZF3", "DKK1", "NFKB1", 
    "RELA", "TRAF3", "PARP1", "RB1", "CDKN2A"
]

def get_evidence_weights():
    """Get current evidence weights configuration."""
    return {
        "sequence": WEIGHT_SEQUENCE,
        "pathway": WEIGHT_PATHWAY,
        "evidence": WEIGHT_EVIDENCE
    }

def get_evidence_gates():
    """Get current evidence gate thresholds."""
    return {
        "evidence_gate_threshold": EVIDENCE_GATE_THRESHOLD,
        "clinvar_strong_threshold": CLINVAR_STRONG_THRESHOLD,
        "pathway_alignment_threshold": PATHWAY_ALIGNMENT_THRESHOLD,
        "insufficient_signal_threshold": INSUFFICIENT_SIGNAL_THRESHOLD
    }

def get_feature_flags():
    """Get current feature flag configuration."""
    return {
        "enable_massive_modes": ENABLE_MASSIVE_MODES,
        "enable_research_mode": ENABLE_RESEARCH_MODE,
        "enable_calibration_preload": ENABLE_CALIBRATION_PRELOAD,
        "enable_insights_api": ENABLE_INSIGHTS_API,
        "enable_design_api": ENABLE_DESIGN_API,
        "enable_command_center": ENABLE_COMMAND_CENTER,
        "disable_evo2": DISABLE_EVO2,
        "disable_literature": DISABLE_LITERATURE,
        "disable_fusion": DISABLE_FUSION,
        # SAE flags
        "enable_evo2_sae": ENABLE_EVO2_SAE,
        "enable_true_sae": ENABLE_TRUE_SAE,
        "enable_true_sae_pathways": ENABLE_TRUE_SAE_PATHWAYS,
        # Evo spam-safety knobs
        "evo_spam_safe": EVO_SPAM_SAFE,
        "evo_max_models": EVO_MAX_MODELS,
        "evo_max_flanks": EVO_MAX_FLANKS,
        "evo_disable_transcript_sweep": EVO_DISABLE_TRANSCRIPT_SWEEP,
        "evo_disable_symmetry": EVO_DISABLE_SYMMETRY,
        # Default to delta-only to prevent upstream fan-out unless explicitly opted-in
        "evo_use_delta_only": os.getenv("EVO_USE_DELTA_ONLY", "true").lower() in ("true", "1", "yes"),
    }

def get_api_flags():
    """Return API exposure flags for conditional router includes and handlers."""
    return {
        "insights": ENABLE_INSIGHTS_API,
        "design": ENABLE_DESIGN_API,
        "command_center": ENABLE_COMMAND_CENTER,
    }

def is_clinical_mode():
    """Check if running in clinical mode (stricter validation)."""
    return OPERATIONAL_MODE.lower() == "clinical"

def is_research_mode():
    """Check if running in research mode (more permissive)."""
    return OPERATIONAL_MODE.lower() == "research"

# Supabase configuration
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", os.getenv("SUPABASE_ANON_KEY", "").strip()).strip()
SUPABASE_RUNS_TABLE = os.getenv("SUPABASE_RUNS_TABLE", "mdt_runs").strip()
SUPABASE_RUN_VARIANTS_TABLE = os.getenv("SUPABASE_RUN_VARIANTS_TABLE", "mdt_run_variants").strip()
SUPABASE_EVENTS_TABLE = os.getenv("SUPABASE_EVENTS_TABLE", "mdt_events").strip()
SUPABASE_DEEP_ANALYSIS_TABLE = os.getenv("SUPABASE_DEEP_ANALYSIS_TABLE", "mdt_deep_analysis").strip()
SUPABASE_JOB_RESULTS_TABLE = os.getenv("SUPABASE_JOB_RESULTS_TABLE", "mdt_job_results").strip()

# External API tokens
DIFFBOT_TOKEN = os.getenv("DIFFBOT_TOKEN", "").strip()
ENFORMER_URL = os.getenv("ENFORMER_URL", "").strip()
BORZOI_URL = os.getenv("BORZOI_URL", "").strip()

# Evo2 service configuration
EVO_SERVICE_URL = os.getenv("EVO_SERVICE_URL", "https://fjkiani--evo-service-evoservicewrapper-api.modal.run")
EVO_URL_1B = os.getenv("EVO_URL_1B", "https://fjkiani--evo-service-evoservicewrapper-api.modal.run")
# IMPORTANT: Do NOT default to a 7B URL. In many environments the 7B service is not deployed,
# and a non-empty default causes silent fallback behavior + noisy 404s that look like "Evo2 ran"
# when it didn't. Only use 7B when explicitly configured via env.
EVO_URL_7B = os.getenv("EVO_URL_7B", "")
EVO_URL_40B = os.getenv("EVO_URL_40B", "https://crispro--evo-service-evoservice-api.modal.run")
EVO_TIMEOUT = Timeout(60.0, connect=10.0)

# Default Evo2 model (can be overridden via DEFAULT_EVO_MODEL env var)
# System default must never be evo2_1b (coerce env misconfiguration to evo2_40b).
def resolve_system_default_evo_model(env_value: Optional[str] = None) -> str:
    raw = str(env_value if env_value is not None else os.getenv("DEFAULT_EVO_MODEL", "evo2_40b"))
    raw = raw.strip().lower().replace("-", "_")
    if raw in {"1b", "evo2_1b"}:
        return "evo2_40b"
    if raw in {"7b", "evo2_7b"}:
        return "evo2_7b"
    if raw in {"40b", "evo2_40b"}:
        return "evo2_40b"
    return raw or "evo2_40b"


DEFAULT_EVO_MODEL = resolve_system_default_evo_model()


def _normalize_evo_model_id(model_id: Optional[str]) -> str:
    # When the caller named no tier, resolve the default against real deployments rather
    # than trusting DEFAULT_EVO_MODEL's hardcoded URL, which may point at a dead host.
    raw = str(model_id or resolve_default_evo_model().get("model_id") or DEFAULT_EVO_MODEL)
    raw = raw.strip().lower().replace("-", "_")
    if raw in {"1b", "evo2_1b"}:
        return "evo2_1b"
    if raw in {"7b", "evo2_7b"}:
        return "evo2_7b"
    if raw in {"40b", "evo2_40b"}:
        return "evo2_40b"
    return raw


def get_strict_model_url(
    model_id: Optional[str],
    *,
    allow_fallback: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Resolve dedicated Evo2 upstream URL without silent cross-model aliasing.

    - Fails closed (ok=False) if requested `evo2_7b` or `evo2_40b` has no dedicated URL
      configured (or points to the 1B wrapper URL), unless `EVO_ALLOW_MODEL_FALLBACK=1`
      is explicitly enabled.
    - When `EVO_ALLOW_MODEL_FALLBACK=1` is set and the requested model lacks a dedicated
      endpoint, degrades transparently to `evo2_1b` with `degraded_from_requested_model=True`
      and stamps `resolved_model="evo2_1b"` so 1B scores are NEVER cached or labeled as 7B/40B.
    """
    req_norm = _normalize_evo_model_id(model_id)
    url_1b = os.getenv("EVO_URL_1B", EVO_URL_1B).strip().rstrip("/")
    url_7b = os.getenv("EVO_URL_7B", EVO_URL_7B).strip().rstrip("/")
    url_40b = os.getenv("EVO_URL_40B", EVO_URL_40B).strip().rstrip("/")

    if allow_fallback is None:
        allow_fallback = os.getenv("EVO_ALLOW_MODEL_FALLBACK", "0").strip().lower() in (
            "1",
            "true",
            "yes",
        )

    dedicated_map = {
        "evo2_1b": url_1b,
        "evo2_7b": url_7b,
        "evo2_40b": url_40b,
    }
    dedicated_url = dedicated_map.get(req_norm, "")

    # Guard against pointing EVO_URL_7B / EVO_URL_40B at the 1B wrapper URL
    aliased_to_1b = False
    if req_norm in {"evo2_7b", "evo2_40b"} and dedicated_url and url_1b and dedicated_url == url_1b:
        dedicated_url = ""
        aliased_to_1b = True

    if dedicated_url:
        url_hash = hashlib.sha256(dedicated_url.encode("utf-8")).hexdigest()[:12]
        return {
            "ok": True,
            "requested_model": req_norm,
            "resolved_model": req_norm,
            "base_url": dedicated_url,
            "url": dedicated_url,
            "url_hash": url_hash,
            "degraded_from_requested_model": False,
            "error": None,
        }

    if allow_fallback and url_1b:
        url_hash = hashlib.sha256(url_1b.encode("utf-8")).hexdigest()[:12]
        return {
            "ok": True,
            "requested_model": req_norm,
            "resolved_model": "evo2_1b",
            "base_url": url_1b,
            "url": url_1b,
            "url_hash": url_hash,
            "degraded_from_requested_model": req_norm != "evo2_1b",
            "error": None,
        }

    env_hint = f"EVO_URL_{req_norm.split('_')[-1].upper()}"
    alias_note = " (configured URL aliases the evo2_1b endpoint)" if aliased_to_1b else ""
    return {
        "ok": False,
        "requested_model": req_norm,
        "resolved_model": None,
        "base_url": "",
        "url": None,
        "url_hash": "",
        "degraded_from_requested_model": False,
        "error": (
            f"Dedicated Evo2 endpoint not configured for '{req_norm}'{alias_note}. "
            f"Configure {env_hint} or set EVO_ALLOW_MODEL_FALLBACK=1 for explicit degraded fallback."
        ),
    }


def get_model_url(model_id: str) -> str:
    """Get dedicated URL for model without silent cross-model fallback unless EVO_ALLOW_MODEL_FALLBACK=1."""
    res = get_strict_model_url(model_id)
    return str(res.get("base_url") or "")


# Map tier -> the env var an operator sets to point it at a real deployment.
_EVO_URL_ENV_VARS = {
    "evo2_1b": "EVO_URL_1B",
    "evo2_7b": "EVO_URL_7B",
    "evo2_40b": "EVO_URL_40B",
}


def evo_tier_url_source(model_id: Optional[str]) -> str:
    """
    Report WHERE a tier's URL came from: "env", "default", or "unset".

    The hardcoded URLs above are legacy conveniences, not deployment truth. EVO_URL_40B
    in particular defaults to a host that is no longer serving, so a tier backed only by
    a default must never be selected ahead of one an operator explicitly configured --
    otherwise a dead 404/429 host silently shadows the live endpoint.
    """
    tier = _normalize_evo_model_id(model_id)
    env_var = _EVO_URL_ENV_VARS.get(tier)
    if env_var and (os.getenv(env_var, "") or "").strip():
        return "env"
    if (os.getenv("EVO_SERVICE_URL", "") or "").strip() and tier == "evo2_1b":
        # EVO_SERVICE_URL is the generic wrapper endpoint; it backs the 1B tier.
        return "env"
    try:
        if get_model_url(tier):
            return "default"
    except Exception:
        return "unset"
    return "unset"


def resolve_default_evo_model() -> Dict[str, Any]:
    """
    Choose which tier to REQUEST when the caller named none.

    DEFAULT_EVO_MODEL is evo2_40b, whose URL is a hardcoded default pointing at a host
    that no longer serves. Requesting it produced `fallback: no_signal` with min_delta
    None even while an operator had explicitly configured a live endpoint. So when the
    system default is backed only by a hardcoded URL, defer to a tier the operator
    actually configured and stamp the substitution.

    This is tier SELECTION, not cross-model aliasing: get_strict_model_url still refuses
    to serve one tier's URL under another tier's name, and `model`/`requested_model` in
    the response continue to report the true upstream checkpoint.
    """
    system_default = DEFAULT_EVO_MODEL
    if evo_tier_url_source(system_default) == "env":
        return {"model_id": system_default, "source": "env",
                "degraded_from_system_default": False}

    for tier in ("evo2_7b", "evo2_40b", "evo2_1b"):
        if evo_tier_url_source(tier) == "env":
            return {
                "model_id": tier,
                "source": "env",
                "degraded_from_system_default": tier != system_default,
                "system_default": system_default,
                "reason": "SYSTEM_DEFAULT_URL_FROM_HARDCODED_DEFAULT",
            }

    return {"model_id": system_default,
            "source": evo_tier_url_source(system_default),
            "degraded_from_system_default": False}

# Legacy dictionary for backward compatibility (will use runtime lookup)
MODEL_TO_BASE = {
    "evo2_1b": lambda: get_model_url("evo2_1b"),
    "evo2_7b": lambda: get_model_url("evo2_7b"), 
    "evo2_40b": lambda: get_model_url("evo2_40b"),
}

# Use-case configuration
USE_CASES = {
    "myeloma": {
        "id": "myeloma",
        "title": "Myeloma Digital Twin",
        "default_windows": [1024, 2048, 4096, 8192],
        "default_exon_flank": 600,
        "decision_policy": {"id": "v1", "ras_threshold": 2.0},
    }
}

# Hotspot variants for myeloma analysis
HOTSPOTS = {
    ("BRAF", "p.Val600Glu"), ("KRAS", "p.Gly12Asp"), ("KRAS", "p.Gly12Val"), ("KRAS", "p.Gly12Cys"),
    ("NRAS", "p.Gln61Lys"), ("NRAS", "p.Gln61Arg"),
}