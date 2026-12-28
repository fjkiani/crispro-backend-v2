"""
Evo2 model proxy endpoints
"""
from fastapi import APIRouter, HTTPException
from typing import Dict, Any, List, Optional, Tuple
import httpx
import os
import hashlib
import time
import json
from pathlib import Path

from ..config import (
    EVO_URL_7B,
    EVO_URL_40B,
    EVO_URL_1B,
    get_feature_flags,
    get_model_url,
    get_strict_model_url,
    DEFAULT_EVO_MODEL,
)
# Optional hard guard to force a single model (only applies if EVO_FORCE_MODEL env var is explicitly set)
FORCE_MODEL_ID = os.getenv("EVO_FORCE_MODEL", "").strip().lower()
DISABLE_EVO_FALLBACK = os.getenv("DISABLE_EVO_FALLBACK", "1") == "1"
MAX_SAFE_FLANK = int(os.getenv("MAX_FLANK", "16384"))

# Simple in-memory cache to prevent duplicate calls
_evo_cache: Dict[str, Any] = {}
_cache_ttl = 300  # 5 minutes

# Optional persistent cache (saves Modal credits across runs/restarts).
_cache_disable = os.getenv("EVO_CACHE_DISABLE", "0") in ("1", "true", "yes")
_cache_persist = os.getenv("EVO_CACHE_PERSIST", "1") in ("1", "true", "yes")
_cache_ttl_persist = int(os.getenv("EVO_CACHE_TTL_SECONDS", str(7 * 24 * 3600)))  # default 7 days
_cache_max_files = int(os.getenv("EVO_CACHE_MAX_FILES", "50000"))
_cache_dir = Path(os.getenv("EVO_CACHE_DIR", str(Path.home() / ".cache" / "oncology_evo")))


def _ensure_cache_dir() -> None:
    try:
        if _cache_persist and (not _cache_disable):
            _cache_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        # Never fail requests due to cache IO.
        pass

def _evo_url_hash(base_url: str) -> str:
    norm = str(base_url or "").strip().rstrip("/")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12] if norm else "nourl"


def _get_cache_key(
    chrom: str,
    pos: int,
    ref: str,
    alt: str,
    model_id: str,
    endpoint: str,
    assembly: str = "GRCh38",
    base_url: str = "",
    window: str = "default",
) -> str:
    """Generate SHA-256 isolated cache key keyed strictly by (resolved_model_id, method, window, url_hash)."""
    asm = "GRCh38" if str(assembly).lower() in ("grch38", "hg38") else "GRCh37"
    url_hash = _evo_url_hash(base_url)
    norm_model = str(model_id or "").strip().lower().replace("-", "_")
    key_tuple = (
        norm_model,
        str(endpoint),
        str(window),
        url_hash,
        asm,
        str(chrom).strip(),
        int(pos),
        str(ref).strip().upper(),
        str(alt).strip().upper(),
    )
    return hashlib.sha256(json.dumps(key_tuple, separators=(",", ":")).encode("utf-8")).hexdigest()

def _provenance_dict(result: Any) -> Dict[str, Any]:
    if not isinstance(result, dict):
        return {}
    prov = result.get("provenance")
    return prov if isinstance(prov, dict) else {}


def _is_poisoned_evo_cache_value(result: Any) -> bool:
    """True when a stored lookup is a failure, not a numeric score.

    Outage-era writes stored `min_delta: null` plus `provenance.fallback`
    (`no_signal`, `indel_unscorable`, `http_status_error`). Those must never
    be served as cache hits.
    """
    if not isinstance(result, dict):
        return False
    if _provenance_dict(result).get("fallback"):
        return True
    if "min_delta" in result and result.get("min_delta") is None:
        return True
    return False


def _is_successful_numeric_evo_result(result: Any) -> bool:
    """Only successful numeric scores may be written to memory or disk cache."""
    if not isinstance(result, dict):
        return False
    if _is_poisoned_evo_cache_value(result):
        return False
    for key in ("min_delta", "exon_delta", "delta", "delta_score"):
        if result.get(key) is None:
            continue
        try:
            float(result[key])
            return True
        except (TypeError, ValueError):
            continue
    return False


def _disk_cache_path(cache_key: str) -> Path:
    return _cache_dir / f"{cache_key}.json"


def _delete_disk_cache_entry(cache_key: str) -> None:
    try:
        p = _disk_cache_path(cache_key)
        if p.exists():
            p.unlink()
    except Exception:
        pass


def _get_cached_result(cache_key: str) -> Any:
    """Get cached result if still valid. Poisoned failure entries are misses."""
    if cache_key in _evo_cache:
        result, timestamp = _evo_cache[cache_key]
        if time.time() - timestamp < _cache_ttl:
            if _is_poisoned_evo_cache_value(result):
                del _evo_cache[cache_key]
                return None
            return result
        else:
            del _evo_cache[cache_key]
    return None

def _cache_result(cache_key: str, result: Any) -> None:
    """Cache a successful numeric result with timestamp. Failures are never stored."""
    if not _is_successful_numeric_evo_result(result):
        return
    _evo_cache[cache_key] = (result, time.time())


def _get_cached_result_persist(cache_key: str) -> Any:
    if _cache_disable or (not _cache_persist):
        return None
    try:
        p = _disk_cache_path(cache_key)
        if not p.exists():
            return None
        data = json.loads(p.read_text())
        ts = float(data.get("ts", 0.0))
        if (time.time() - ts) > float(_cache_ttl_persist):
            return None
        value = data.get("value")
        if _is_poisoned_evo_cache_value(value):
            _delete_disk_cache_entry(cache_key)
            return None
        return value
    except Exception:
        return None


def _cache_result_persist(cache_key: str, result: Any) -> None:
    if _cache_disable or (not _cache_persist):
        return
    if not _is_successful_numeric_evo_result(result):
        return
    try:
        _ensure_cache_dir()
        # crude safety cap
        try:
            if _cache_dir.exists():
                n = sum(1 for _ in _cache_dir.glob("*.json"))
                if n >= _cache_max_files:
                    return
        except Exception:
            pass
        _disk_cache_path(cache_key).write_text(json.dumps({"ts": time.time(), "value": result}))
    except Exception:
        return


def purge_poisoned_evo_cache() -> Dict[str, Any]:
    """Selectively delete failure cache entries. Safe and idempotent.

    Keeps every successful numeric score. Removes memory/disk values whose
    stored payload has `min_delta: null` or a `provenance.fallback` key.
    """
    removed_memory = 0
    for key, packed in list(_evo_cache.items()):
        try:
            value = packed[0] if isinstance(packed, tuple) else packed
        except Exception:
            value = packed
        if _is_poisoned_evo_cache_value(value):
            _evo_cache.pop(key, None)
            removed_memory += 1

    removed_disk = 0
    kept_disk = 0
    errors = 0
    try:
        if _cache_dir.exists():
            for path in _cache_dir.glob("*.json"):
                try:
                    data = json.loads(path.read_text())
                    value = data.get("value") if isinstance(data, dict) and "value" in data else data
                    if _is_poisoned_evo_cache_value(value):
                        path.unlink()
                        removed_disk += 1
                    else:
                        kept_disk += 1
                except Exception:
                    errors += 1
    except Exception:
        errors += 1
    return {
        "cache_dir": str(_cache_dir),
        "removed_memory": removed_memory,
        "removed_disk": removed_disk,
        "kept_disk": kept_disk,
        "errors": errors,
    }


try:
    # Process start (including Render deploy/restart) selectively drops poisoned
    # disk/memory entries. Successful numeric scores are kept.
    purge_poisoned_evo_cache()
except Exception:
    pass


def _stamp_cache_provenance(result: Any, *, layer: str) -> Any:
    """Best-effort annotation; never throws."""
    try:
        if isinstance(result, dict):
            r = dict(result)
            prov = r.get("provenance")
            if not isinstance(prov, dict):
                prov = {}
            prov = dict(prov)
            prov.update({"cache_hit": True, "cache_layer": layer})
            r["provenance"] = prov
            return r
    except Exception:
        pass
    return result

router = APIRouter(prefix="/api/evo", tags=["evo"])

def _default_evo_model_id() -> str:
    """Deployment-aware system default (prefers an operator-configured live tier)."""
    try:
        from api.config import resolve_default_evo_model

        return str(resolve_default_evo_model().get("model_id") or DEFAULT_EVO_MODEL)
    except Exception:
        return DEFAULT_EVO_MODEL


# Helper to resolve effective model id honoring EVO_FORCE_MODEL
def _effective_model_id(request_model_id: str) -> str:
    try:
        # Only force if EVO_FORCE_MODEL is explicitly set (non-empty)
        if FORCE_MODEL_ID:
            return FORCE_MODEL_ID
        # Otherwise, use request model_id or the deployment-aware default. Substituting
        # DEFAULT_EVO_MODEL blindly routed unspecified requests to a dead 40B host.
        return (request_model_id or _default_evo_model_id()).lower()
    except Exception:
        return (FORCE_MODEL_ID or DEFAULT_EVO_MODEL).lower()


def _resolve_model_context(request_model_id: Optional[str]) -> Dict[str, Any]:
    """
    Strict model + URL resolution preventing cross-model cache poisoning.
    Raises HTTP 503 if requested model lacks a dedicated endpoint and EVO_ALLOW_MODEL_FALLBACK!=1.
    """
    force_id = os.getenv("EVO_FORCE_MODEL", FORCE_MODEL_ID).strip().lower()
    requested_raw = (request_model_id or _default_evo_model_id()).strip().lower().replace("-", "_")
    target_req = force_id if force_id else requested_raw
    strict = get_strict_model_url(target_req)
    if not strict["ok"]:
        raise HTTPException(status_code=503, detail=strict["error"])
    actual = str(strict["resolved_model"])
    degraded = bool(strict["degraded_from_requested_model"]) or (actual != requested_raw)
    return {
        "requested_model": requested_raw,
        "actual_model": actual,
        "model_forced": bool(force_id and actual != requested_raw) or degraded,
        "degraded_from_requested_model": degraded,
        "base_url": str(strict["base_url"]),
        "url_hash": str(strict["url_hash"]),
    }


def _is_snv_variant(ref: Optional[str], alt: Optional[str]) -> bool:
    if ref is None or alt is None:
        return False
    r, a = str(ref), str(alt)
    return len(r) == 1 and len(a) == 1


def _stamp_model_provenance(
    result: Dict[str, Any], mc: Dict[str, Any], base_url: Optional[str] = None
) -> Dict[str, Any]:
    if not isinstance(result, dict):
        return result
    prov = dict(result.get("provenance") or {})
    resolved_base = base_url or mc.get("base_url") or ""
    prov["model"] = mc.get("actual_model")
    prov["requested_model"] = mc.get("requested_model")
    prov["model_forced"] = bool(mc.get("model_forced"))
    prov["degraded_from_requested_model"] = bool(mc.get("degraded_from_requested_model"))
    if resolved_base:
        prov["evo_base_url"] = resolved_base
        prov["evo_url_hash"] = _evo_url_hash(resolved_base)
    result["provenance"] = prov
    return result


def _multiscale_v3_cache_key(
    chrom: str,
    pos: int,
    ref: str,
    alt: str,
    actual_model: str,
    win_sig: str,
    assembly: str,
    base_url: str,
) -> str:
    return _get_cache_key(
        chrom,
        pos,
        ref,
        alt,
        actual_model,
        "score_variant_multi_multiscale_v4",
        assembly,
        base_url=base_url,
        window=win_sig,
    )


def _finalize_multiscale_result(
    result: Dict[str, Any],
    mc: Dict[str, Any],
    base_url: str,
    ref: str,
    alt: str,
    cache_key: Optional[str] = None,
    *,
    persist: bool = True,
) -> Dict[str, Any]:
    enriched = _enrich_evo2_window_metrics(
        result, ref=ref, alt=alt, model_id=mc.get("actual_model")
    )
    enriched = _stamp_model_provenance(enriched, mc, base_url=base_url)
    if cache_key and persist and enriched.get("min_delta") is not None:
        _cache_result(cache_key, enriched)
        _cache_result_persist(cache_key, enriched)
    return enriched

# --- Helpers: coordinate→sequence mapping for upstream /score_delta ---
#
# Reference retrieval was a single hard runtime dependency on one third-party
# REST API. When rest.ensembl.org returned 500 - which it did, for every request
# including /info/ping - every variant in the system became unscoreable, with the
# outage surfacing as a generic "no_signal" result. A scoring pipeline that goes
# dark because someone else's web server is down is not a scoring pipeline.
#
# Three changes: a disk cache so a window is fetched at most once, a second
# independent provider (UCSC), and explicit length validation so a truncated or
# error-page response can never be mistaken for sequence.
_REF_CACHE_DIR = Path(os.getenv("EVO_REF_CACHE_DIR", str(_cache_dir / "reference_windows")))
_REF_PROVIDER_ORDER = [
    p.strip().lower()
    for p in os.getenv("EVO_REF_PROVIDERS", "ensembl,ucsc").split(",")
    if p.strip()
]
_VALID_SEQ_CHARS = set("ACGTN")
# Per-provider timeout. A degraded provider must cost seconds, not the whole
# request budget: with a 30 s timeout a single dead provider added 30 s to every
# uncached variant.
_REF_TIMEOUT_S = float(os.getenv("EVO_REF_TIMEOUT_SECONDS", "12"))


def _normalise_chrom(chrom: str, style: str) -> str:
    """Chromosome naming differs by provider: Ensembl uses 12/X/MT, UCSC uses chr12/chrX/chrM."""
    c = str(chrom or "").strip()
    if c.lower().startswith("chr"):
        c = c[3:]
    cu = c.upper()
    if cu == "23":
        cu = "X"
    elif cu == "24":
        cu = "Y"
    elif cu in ("25", "M", "MT"):
        cu = "MT" if style == "ensembl" else "M"
    if style == "ucsc":
        return "chr%s" % cu
    return cu


def _ref_cache_path(assembly: str, chrom: str, start: int, end: int) -> Path:
    key = hashlib.sha256(("ref|%s|%s|%s|%s" % (assembly, chrom, start, end)).encode()).hexdigest()
    return _REF_CACHE_DIR / ("%s.txt" % key)


def _ref_cache_get(assembly: str, chrom: str, start: int, end: int) -> str:
    try:
        p = _ref_cache_path(assembly, chrom, start, end)
        if p.exists():
            seq = p.read_text().strip().upper()
            if len(seq) == (int(end) - int(start) + 1):
                return seq
    except Exception:
        pass
    return ""


def _ref_cache_put(assembly: str, chrom: str, start: int, end: int, seq: str) -> None:
    try:
        _REF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _ref_cache_path(assembly, chrom, start, end).write_text(seq)
    except Exception:
        pass


def _validate_window(seq: str, start: int, end: int) -> str:
    """Reject anything that is not exactly the requested span of nucleotides."""
    s = (seq or "").strip().upper()
    expected = int(end) - int(start) + 1
    if len(s) != expected:
        raise ValueError("reference window length %d != expected %d" % (len(s), expected))
    bad = set(s) - _VALID_SEQ_CHARS
    if bad:
        raise ValueError("reference window contains non-nucleotide characters: %s" % sorted(bad)[:5])
    return s


async def _assert_ref_matches_reference_base(
    *, assembly: str, chrom: str, pos: int, ref: str
) -> Dict[str, Any]:
    """
    Strict fail-closed REF validation at the proxy boundary.

    Compares the caller's REF allele against the actual reference base(s) at
    (chrom, pos) for the declared assembly. Raises HTTP 422 REF_MISMATCH on
    disagreement — the proxy never silently retries against the other assembly,
    because a mismatch means the coordinates are not scoreable as given.
    Reference-lookup failure fails closed (502) rather than scoring blind.
    """
    ref_u = str(ref or "").upper()
    if not ref_u or set(ref_u) - _VALID_SEQ_CHARS:
        raise HTTPException(
            status_code=422,
            detail={"error": "REF_MISMATCH", "reason": "ref_allele_missing_or_non_nucleotide",
                    "ref": ref_u, "chrom": str(chrom), "pos": int(pos), "assembly": str(assembly)},
        )

    start = int(pos)
    end = int(pos) + len(ref_u) - 1
    try:
        observed = (await _fetch_reference_window(assembly, str(chrom), start, end)).upper()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail={"error": "REF_LOOKUP_UNAVAILABLE", "assembly": str(assembly),
                    "chrom": str(chrom), "pos": int(pos), "message": str(exc)[:200]},
        )

    if observed != ref_u:
        raise HTTPException(
            status_code=422,
            detail={
                "error": "REF_MISMATCH",
                "assembly": str(assembly),
                "chrom": str(chrom),
                "pos": int(pos),
                "ref_provided": ref_u,
                "reference_base": observed,
                "message": (
                    f"REF '{ref_u}' does not match {assembly} reference "
                    f"'{observed}' at {chrom}:{pos}. No assembly fallback is performed."
                ),
            },
        )
    return {"assembly": str(assembly), "reference_base": observed, "ref_validated": True}


async def _fetch_reference_window(assembly: str, chrom: str, start: int, end: int) -> str:
    asm = "GRCh38" if str(assembly).lower() in ("grch38", "hg38") else "GRCh37"
    ucsc_genome = "hg38" if asm == "GRCh38" else "hg19"

    cached = _ref_cache_get(asm, chrom, start, end)
    if cached:
        return cached

    errors = []
    async with httpx.AsyncClient(timeout=_REF_TIMEOUT_S) as client:
        for provider in _REF_PROVIDER_ORDER:
            try:
                if provider == "ensembl":
                    c = _normalise_chrom(chrom, "ensembl")
                    url = (
                        "https://rest.ensembl.org/sequence/region/human/%s:%s-%s:1"
                        "?content-type=text/plain;coord_system_version=%s" % (c, start, end, asm)
                    )
                    r = await client.get(url)
                    r.raise_for_status()
                    seq = _validate_window(r.text, start, end)
                elif provider == "ucsc":
                    # UCSC getData/sequence is 0-based half-open, so start-1.
                    c = _normalise_chrom(chrom, "ucsc")
                    url = (
                        "https://api.genome.ucsc.edu/getData/sequence"
                        "?genome=%s;chrom=%s;start=%d;end=%d" % (ucsc_genome, c, int(start) - 1, int(end))
                    )
                    r = await client.get(url)
                    r.raise_for_status()
                    js = r.json() or {}
                    if js.get("error"):
                        raise ValueError(str(js.get("error"))[:200])
                    seq = _validate_window(js.get("dna") or "", start, end)
                else:
                    continue
                _ref_cache_put(asm, chrom, start, end, seq)
                return seq
            except Exception as exc:
                errors.append("%s: %s: %s" % (provider, type(exc).__name__, str(exc)[:160]))
                continue

    raise ValueError(
        "reference window unavailable from all providers (%s) | %s"
        % (",".join(_REF_PROVIDER_ORDER), " | ".join(errors))
    )

def _assemble_ref_alt(window_seq: str, pos: int, window_start: int, ref: str, alt: str) -> Dict[str, str]:
    """
    Build ref/alt sequences for Evo2 scoring from a reference window and a VCF-style variant.

    Supports SNVs and simple indels by replacing the reference segment of length len(ref)
    with alt (may be shorter/longer).

    `pos` is 1-based genomic coordinate of the FIRST base of `ref` (VCF semantics).
    """
    if not window_seq:
        raise ValueError("empty reference window")
    idx = int(pos) - int(window_start)  # 0-based offset within window
    if idx < 0 or idx >= len(window_seq):
        raise ValueError("variant position outside reference window")

    ref_u = str(ref or "").upper()
    alt_u = str(alt or "").upper()
    if not ref_u:
        raise ValueError("empty ref allele")

    seg = window_seq[idx : idx + len(ref_u)]
    observed_ref = seg[:1] if seg else window_seq[idx]

    # Strict match when possible: if ref allele doesn't match reference window segment, raise.
    # This prevents silent "mutation not applied" failure modes.
    if seg.upper() != ref_u:
        raise ValueError(f"reference allele mismatch in window: observed='{seg}' provided='{ref_u}'")

    ref_seq = window_seq
    alt_seq = window_seq[:idx] + alt_u + window_seq[idx + len(ref_u) :]
    return {"ref_sequence": ref_seq, "alt_sequence": alt_seq, "observed_ref": observed_ref}

async def _score_delta_with_flanks(
    base_url: str,
    model_id: str,
    assembly: str,
    chrom: str,
    pos: int,
    ref: str,
    alt: str,
    flanks: List[int],
    debug: bool = False,
    max_flanks_override: Optional[int] = None,
):
    attempts_info = []
    headers = {"Content-Type": "application/json", "Accept": "application/json"}

    def _revcomp(seq: str) -> str:
        table = str.maketrans("ACGTNacgtn", "TGCANtgcan")
        return (seq or "").translate(table)[::-1]

    # Spam-safety: cap number of flanks and optionally disable reverse-complement retries
    try:
        ff = get_feature_flags()
        max_flanks = int(max_flanks_override if max_flanks_override is not None else ff.get("evo_max_flanks", 1))
        disable_rc = bool(ff.get("evo_disable_symmetry", True))
    except Exception:
        max_flanks = int(max_flanks_override) if max_flanks_override is not None else 1
        disable_rc = True
    # Enforce maximum flank size and order from small to larger safe values
    safe_list = []
    for f in (flanks or []):
        try:
            iv = int(f)
            if iv > MAX_SAFE_FLANK:
                iv = MAX_SAFE_FLANK
            if iv not in safe_list:
                safe_list.append(iv)
        except Exception:
            continue
    capped_flanks = safe_list[:max_flanks]

    async with httpx.AsyncClient(timeout=180.0) as client:
        for flank in capped_flanks:
            start = max(1, pos - flank)
            end = pos + flank
            try:
                window = await _fetch_reference_window(assembly, chrom, start, end)
                seqs = _assemble_ref_alt(window, pos, start, ref, alt)
                # Provide multiple alias keys to satisfy upstream schema variants
                payload = {
                    "ref_sequence": seqs["ref_sequence"],
                    "alt_sequence": seqs["alt_sequence"],
                    "reference_sequence": seqs["ref_sequence"],
                    "alternate_sequence": seqs["alt_sequence"],
                    "model_id": model_id,
                    "task": "score_delta",
                }
                r = await client.post(f"{base_url}/score_delta", json=payload, headers=headers)
                status = r.status_code
                body_text = r.text[:500] if r.text else ""
                try:
                    js = r.json() or {}
                except Exception:
                    js = {}
                # extract candidate delta fields (include delta_score used by upstream)
                delta = None
                for key in ("delta","min_delta","exon_delta","score","delta_score"):
                    if key in js:
                        try:
                            delta = float(js.get(key))
                            break
                        except Exception:
                            pass
                attempts_info.append({"flank": flank, "status": status, "has_json": bool(js), "delta": delta, "body": body_text if debug else None})
                if status < 400 and delta is not None:
                    return {"ok": True, "delta": delta, "flank": flank, "upstream": (js if debug else None), "attempts": attempts_info if debug else None}

                # Try reverse-complement sequences if allowed and first attempt produced no usable delta
                if not disable_rc:
                    try:
                        rc_ref = _revcomp(seqs["ref_sequence"]) ; rc_alt = _revcomp(seqs["alt_sequence"])
                        rc_payload = {
                            "ref_sequence": rc_ref,
                            "alt_sequence": rc_alt,
                            "reference_sequence": rc_ref,
                            "alternate_sequence": rc_alt,
                            "model_id": model_id,
                            "task": "score_delta",
                        }
                        rr = await client.post(f"{base_url}/score_delta", json=rc_payload, headers=headers)
                        rc_status = rr.status_code
                        rc_body = rr.text[:500] if rr.text else ""
                        try:
                            rj = rr.json() or {}
                        except Exception:
                            rj = {}
                        rc_delta = None
                        for key in ("delta","min_delta","exon_delta","score","delta_score"):
                            if key in rj:
                                try:
                                    rc_delta = float(rj.get(key))
                                    break
                                except Exception:
                                    pass
                        attempts_info.append({"flank": flank, "rc": True, "status": rc_status, "has_json": bool(rj), "delta": rc_delta, "body": rc_body if debug else None})
                        if rc_status < 400 and rc_delta is not None:
                            return {"ok": True, "delta": rc_delta, "flank": flank, "upstream": (rj if debug else None), "attempts": attempts_info if debug else None}
                    except Exception as ee:
                        attempts_info.append({"flank": flank, "rc": True, "error": str(ee)})
            except Exception as e:
                attempts_info.append({"flank": flank, "error": str(e)})
                continue
    return {"ok": False, "attempts": attempts_info}

async def _try_upstream_score_variant_multi(
    *,
    base_url: str,
    payload: Dict[str, Any],
    timeout_s: float = 60.0,
) -> Dict[str, Any]:
    """
    Prefer the upstream coordinate-aware endpoint when available.

    Why:
    - Some Modal Evo services expose /score_variant_multi but NOT /score_delta.
    - Calling /score_delta against those services yields 404s, which can silently degrade
      "delta-only" mode into near-zero fallback deltas.
    """
    async with httpx.AsyncClient(timeout=timeout_s, verify=False, follow_redirects=True) as client:
        r = await client.post(f"{base_url}/score_variant_multi", json=payload, headers={"Content-Type": "application/json"})
        if r.status_code >= 400:
            body = (r.text[:800] if r.text else None)
            # Upstream 400 is often a strict REF allele mismatch against reference.
            # That is NOT "no signal" — it means the provided alleles/coords are not scoreable as-is.
            hard_fail = False
            if r.status_code == 400 and body:
                lowered = body.lower()
                if "reference allele mismatch" in lowered:
                    hard_fail = True
            return {"ok": False, "status": r.status_code, "body": body, "hard_fail": hard_fail}
        try:
            js = r.json() or {}
        except Exception:
            js = {}
        md = js.get("min_delta")
        try:
            md = float(md) if md is not None else None
        except Exception:
            md = None
        if md is None:
            # Some deployments return delta_score directly
            for k in ("delta", "delta_score"):
                if k in js:
                    try:
                        md = float(js[k])
                        break
                    except Exception:
                        pass
        if md is None:
            return {"ok": False, "status": 200, "body": js}
        return {
            "ok": True,
            "min_delta": md,
            "raw": js,
        }

@router.post("/warmup")
async def warmup_evo_model(request: Dict[str, Any]):
    """Warmup an Evo2 model.
    Input: { model_id: "evo2_1b" | "evo2_7b" | "evo2_40b" }
    """
    try:
        model_id = _effective_model_id(request.get("model_id"))
        
        # Use the new get_model_url function with fallback logic
        target_url = get_model_url(model_id)
        
        if not target_url:
            raise HTTPException(status_code=503, detail=f"No Evo service URL configured for {model_id}")
        
        async def _try_warmup(base_url: str, model_choice: str) -> Dict[str, Any]:
            attempts = []
            async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                # Prefer coordinate-aware /score_variant_multi as warmup (available on many deployments)
                try:
                    payload = {"assembly": "GRCh38", "chrom": "1", "pos": 1000000, "ref": "A", "alt": "C", "model_id": model_choice}
                    r = await client.post(f"{base_url}/score_variant_multi", json=payload, headers={"Content-Type": "application/json"})
                    if r.status_code < 400:
                        js = r.json() if (r.headers.get("content-type") or "").startswith("application/json") else {"message": r.text}
                        return {"ok": True, "path": "/score_variant_multi", "response": js}
                    attempts.append({"path": "/score_variant_multi", "status": r.status_code, "body": r.text})
                except Exception as e:
                    attempts.append({"path": "/score_variant_multi", "error": str(e)})
                # Fallback: /score_delta (not guaranteed to exist on all deployments)
                try:
                    payload = {"ref_sequence": "AAAAAA", "alt_sequence": "AAACAA", "model_id": model_choice}
                    r = await client.post(f"{base_url}/score_delta", json=payload, headers={"Content-Type": "application/json"})
                    if r.status_code < 400:
                        js = r.json() if (r.headers.get("content-type") or "").startswith("application/json") else {"message": r.text}
                        return {"ok": True, "path": "/score_delta", "response": js}
                    attempts.append({"path": "/score_delta", "status": r.status_code, "body": r.text})
                except Exception as e:
                    attempts.append({"path": "/score_delta", "error": str(e)})
                # Fallback to /score minimal
                try:
                    payload = {"sequence": "AAAAAA", "model_id": model_choice}
                    r = await client.post(f"{base_url}/score", json=payload, headers={"Content-Type": "application/json"})
                    if r.status_code < 400:
                        js = r.json() if (r.headers.get("content-type") or "").startswith("application/json") else {"message": r.text}
                        return {"ok": True, "path": "/score", "response": js}
                    attempts.append({"path": "/score", "status": r.status_code, "body": r.text})
                except Exception as e:
                    attempts.append({"path": "/score", "error": str(e)})
            return {"ok": False, "attempts": attempts}
        
        # Try requested model
        result = await _try_warmup(target_url, model_id)
        if result.get("ok"):
            out = {"status": "warmed", "model": model_id, "via": result.get("path")}
            if result.get("response"):
                out["response"] = result["response"]
            return out
        
        # Fallback to 40B if allowed (disabled by default)
        if (not DISABLE_EVO_FALLBACK) and model_id in ["evo2_1b", "evo2_7b"] and EVO_URL_40B:
            fb = await _try_warmup(EVO_URL_40B, "evo2_40b")
            if fb.get("ok"):
                out = {"status": "warmed", "model": "evo2_40b", "via": fb.get("path"), "warning": f"Requested {model_id} unavailable, fell back to evo2_40b"}
                if fb.get("response"):
                    out["response"] = fb["response"]
                return out
        
        # Nothing worked: return 502 with details
        detail = {"error": "All warmup attempts failed", "model": model_id, "requested_attempts": result.get("attempts")}
        raise HTTPException(status_code=502, detail=detail)
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evo warmup failed: {str(e)}")

@router.post("/score")
async def score_variant(request: Dict[str, Any]):
    """Score a variant using Evo2.
    Input: { sequence: str, model_id?: "evo2_1b" | "evo2_7b" | "evo2_40b" }
    """
    try:
        model_id = _effective_model_id(request.get("model_id"))
        
        # Use the new get_model_url function with fallback logic
        target_url = get_model_url(model_id)
        
        if not target_url:
            raise HTTPException(status_code=503, detail=f"No Evo service URL configured for {model_id}")
        
        # Try to score with the requested model
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{target_url}/score",
                    json=request,
                    headers={"Content-Type": "application/json"}
                )
                response.raise_for_status()
                return response.json()
        
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            # If 1B or 7B fails, try falling back to 40B (if allowed)
            if (not DISABLE_EVO_FALLBACK) and model_id in ["evo2_1b", "evo2_7b"] and EVO_URL_40B:
                try:
                    fallback_request = {**request, "model_id": "evo2_40b"}
                    async with httpx.AsyncClient(timeout=120.0) as client:
                        response = await client.post(
                            f"{EVO_URL_40B}/score",
                            json=fallback_request,
                            headers={"Content-Type": "application/json"}
                        )
                        response.raise_for_status()
                        result = response.json()
                        # Add a warning about the fallback
                        result["warning"] = f"Requested {model_id} failed, fell back to evo2_40b"
                        result["actual_model"] = "evo2_40b"
                        return result
                except Exception:
                    pass
            
            # If all else fails, raise the original error
            if isinstance(e, httpx.HTTPStatusError):
                raise HTTPException(status_code=e.response.status_code, detail=f"Evo service error: {e.response.text}")
            else:
                raise HTTPException(status_code=503, detail=f"Failed to connect to Evo service: {str(e)}")
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evo score failed: {str(e)}")

@router.post("/generate")
async def generate_sequence(request: Dict[str, Any]):
    """Generate sequence using Evo2.
    Input: { prompt: str, max_tokens?: int, model_id?: "evo2_1b" | "evo2_7b" | "evo2_40b" }
    """
    try:
        # Basic safety gate: block viral content prompts
        try:
            text = (request.get("prompt") or "") + " " + (request.get("sequence") or "")
            up = str(text).upper()
            for forbidden in ["HIV","SARS","EBOLA","INFLUENZA"]:
                if forbidden in up:
                    raise HTTPException(status_code=400, detail="forbidden content in request")
        except HTTPException:
            raise
        except Exception:
            pass
        model_id = _effective_model_id(request.get("model_id"))
        
        # Use the new get_model_url function with fallback logic
        target_url = get_model_url(model_id)
        
        if not target_url:
            raise HTTPException(status_code=503, detail=f"No Evo service URL configured for {model_id}")
        
        # Try to generate with the requested model
        try:
            async with httpx.AsyncClient(timeout=180.0) as client:
                response = await client.post(
                    f"{target_url}/generate",
                    json=request,
                    headers={"Content-Type": "application/json"}
                )
                response.raise_for_status()
                return response.json()
        
        except (httpx.HTTPStatusError, httpx.RequestError) as e:
            # If 1B or 7B fails, try falling back to 40B (if allowed)
            if (not DISABLE_EVO_FALLBACK) and model_id in ["evo2_1b", "evo2_7b"] and EVO_URL_40B:
                try:
                    fallback_request = {**request, "model_id": "evo2_40b"}
                    async with httpx.AsyncClient(timeout=180.0) as client:
                        response = await client.post(
                            f"{EVO_URL_40B}/generate",
                            json=fallback_request,
                            headers={"Content-Type": "application/json"}
                        )
                        response.raise_for_status()
                        result = response.json()
                        # Add a warning about the fallback
                        result["warning"] = f"Requested {model_id} failed, fell back to evo2_40b"
                        result["actual_model"] = "evo2_40b"
                        return result
                except Exception:
                    pass
            
            # If all else fails, raise the original error
            if isinstance(e, httpx.HTTPStatusError):
                raise HTTPException(status_code=e.response.status_code, detail=f"Evo service error: {e.response.text}")
            else:
                raise HTTPException(status_code=503, detail=f"Failed to connect to Evo service: {str(e)}")
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evo generate failed: {str(e)}")

# 7B OpenAPI exposes /score_delta, /score_variant, /score_variant_multi,
# /score_variant_exon — and no /health route. Probe GET {base}/openapi.json:
# it is cheap, does not enqueue a GPU scoring job, and 200 + a paths object
# proves the process that serves scoring is reachable.
_EVO_HEALTH_PROBE_PATH = "/openapi.json"
_EVO_HEALTH_TIMEOUT_S = 8.0
_EVO_SCORE_ROUTES = ("/score_variant_multi", "/score_variant", "/score_delta", "/score_variant_exon")


def _aggregate_evo_health_status(models: Dict[str, Any]) -> str:
    """Top-level health: operational / degraded / unavailable.

    operational  — every configured model is healthy
    degraded     — at least one configured model is healthy, at least one is not
    unavailable  — no configured model is healthy
    """
    configured = [
        str((row or {}).get("status") or "")
        for row in (models or {}).values()
        if str((row or {}).get("status") or "") != "not_configured"
    ]
    if not configured:
        return "unavailable"
    healthy_n = sum(1 for status in configured if status == "healthy")
    if healthy_n == 0:
        return "unavailable"
    if healthy_n < len(configured):
        return "degraded"
    return "operational"


async def _probe_evo_model_openapi(client: httpx.AsyncClient, base_url: str) -> Dict[str, Any]:
    probe_url = f"{str(base_url).rstrip('/')}{_EVO_HEALTH_PROBE_PATH}"
    response = await client.get(probe_url)
    payload: Any
    try:
        payload = response.json()
    except Exception:
        payload = response.text
    paths = payload.get("paths") if isinstance(payload, dict) else None
    has_score_route = isinstance(paths, dict) and any(route in paths for route in _EVO_SCORE_ROUTES)
    healthy = response.status_code == 200 and has_score_route
    return {
        "status": "healthy" if healthy else "unhealthy",
        "url": base_url,
        "probe": probe_url,
        "http_status": response.status_code,
        "response": payload if healthy else (payload if not isinstance(payload, dict) else {"paths": list(paths.keys()) if isinstance(paths, dict) else None}),
    }


async def _check_one_evo_model(client: httpx.AsyncClient, url: Optional[str]) -> Dict[str, Any]:
    if not url:
        return {"status": "not_configured", "url": None}
    try:
        return await _probe_evo_model_openapi(client, url)
    except Exception as e:
        return {"status": "error", "url": url, "error": str(e)}


@router.get("/health")
async def evo_health():
    """Check health of Evo2 services via OpenAPI, not a nonexistent /health route."""
    try:
        results = {}
        async with httpx.AsyncClient(timeout=_EVO_HEALTH_TIMEOUT_S) as client:
            results["evo2_1b"] = await _check_one_evo_model(client, EVO_URL_1B)
            results["evo2_7b"] = await _check_one_evo_model(client, EVO_URL_7B)
            results["evo2_40b"] = await _check_one_evo_model(client, EVO_URL_40B)

        return {
            "service": "evo_proxy",
            "status": _aggregate_evo_health_status(results),
            "models": results,
            "probe": _EVO_HEALTH_PROBE_PATH,
            "fallback_info": "1B and 7B models will fallback to 40B if unavailable"
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Evo health check failed: {str(e)}") 

# --------------------------------------------------------------------------- #
# MyVariant.info dynamic coordinate resolution
#
# Evo2 scores genomic sequence. A "naked" protein string such as
# {"gene": "KRAS", "hgvs_p": "p.G12D"} has no chromosome, position or alleles, so
# it cannot be scored and is dropped upstream, producing a run with zero drugs
# and engine_used="none". This helper intercepts those payloads and resolves the
# protein change to GRCh38 coordinates (KRAS p.G12D -> chr12:25245350 C>T) before
# anything is sent to the Evo2 endpoint.
#
# It fails closed. An unresolvable or ambiguous protein change is returned
# unchanged with a recorded failure code; no coordinate is ever guessed and a
# caller-supplied coordinate is never overwritten.
#
# PLACEMENT NOTE. This is the mandated interception point and it is the correct
# one for direct callers of /api/evo/*. It is NOT sufficient on its own for the
# efficacy pipeline: EfficacyOrchestrator drops coordinate-free mutations inside
# SequenceProcessor.score_sequences() before any Evo router call is made, so the
# same resolver is also invoked there. Both call sites share this one module, so
# there is one resolution rule, not two.
# --------------------------------------------------------------------------- #
from ..services.variant_resolution import (  # noqa: E402
    resolve_hgvs_p as _mv_resolve_hgvs_p,
    resolve_mutations as _mv_resolve_mutations,
)


async def resolve_naked_hgvs_p(payload: Dict[str, Any]) -> tuple:
    """
    Resolve coordinate-free protein-level mutations in an Evo request payload.

    Handles both shapes this router receives:
      1. a mutations array:  {"mutations": [{"gene": "KRAS", "hgvs_p": "p.G12D"}]}
      2. a flat single variant: {"gene": "KRAS", "hgvs_p": "p.G12D"} with no
         chrom/pos/ref/alt

    Returns (payload_out, receipt). payload_out is a copy; the input is not
    mutated. When nothing needed resolving the receipt records that and the
    payload is returned unchanged.
    """
    receipt: Dict[str, Any] = {"resolver": "myvariant.info", "n_attempted": 0}
    if not isinstance(payload, dict):
        return payload, receipt

    assembly = str(payload.get("assembly") or "GRCh38")
    out = dict(payload)

    muts = payload.get("mutations")
    if isinstance(muts, list) and muts:
        resolved, receipt = await _mv_resolve_mutations(muts, assembly=assembly)
        out["mutations"] = resolved
        return out, receipt

    has_coords = bool(payload.get("chrom")) and payload.get("pos") not in (None, "")
    prot = payload.get("hgvs_p") or payload.get("protein_change") or payload.get("aa_change")
    if (not has_coords) and prot:
        res = await _mv_resolve_hgvs_p(payload.get("gene"), prot, assembly=assembly)
        receipt = {
            "resolver": "myvariant.info",
            "shape": "flat_single_variant",
            "n_attempted": 1,
            "n_resolved": 1 if res.get("resolved") else 0,
            "n_failed": 0 if res.get("resolved") else 1,
            "detail": res,
            "policy": "fail closed; coordinates are never guessed",
        }
        if res.get("resolved"):
            out["chrom"] = res["chrom"]
            out["pos"] = res["pos"]
            out["ref"] = res["ref"]
            out["alt"] = res["alt"]
            out["assembly"] = res["assembly"]
    return out, receipt


@router.post("/resolve_variant")
async def resolve_variant_coordinates(request: Dict[str, Any]):
    """
    Resolve gene + hgvs_p to genomic coordinates without scoring anything.

    Exposed so coordinate resolution can be verified independently of Evo2:
    a scoring failure and a resolution failure are different defects and must be
    separately observable.
    """
    resolved, receipt = await resolve_naked_hgvs_p(request or {})
    return {"resolved_payload": resolved, "coordinate_resolution": receipt}


@router.post("/score_variant_multi")
async def score_variant_multi(request: Dict[str, Any]):
    """
    Score a variant, resolving a naked protein change to coordinates first.

    Thin wrapper: resolution happens before any upstream Evo2 call, and the
    resolution receipt is stamped into the response provenance so a reader can
    tell a supplied coordinate from a resolved one.
    """
    resolved_request, receipt = await resolve_naked_hgvs_p(request or {})
    result = await _score_variant_multi_core(resolved_request)
    try:
        if isinstance(result, dict) and int(receipt.get("n_attempted") or 0) > 0:
            prov = result.get("provenance")
            if not isinstance(prov, dict):
                prov = {}
                result["provenance"] = prov
            prov["coordinate_resolution"] = receipt
    except Exception:
        pass
    return result


DEFAULT_MULTISCALE_WINDOWS = [128, 256, 512, 1024, 2048]

# evo2_7b/40b score disruption at 4096bp (see _enrich_evo2_window_metrics). Requesting
# the 1B ladder on a wide tier left 4096 absent, so every SNV call tripped
# window_fallback and reported the smallest window instead. 8192 is deliberately
# omitted: it adds latency without improving separation in the pilot panel.
WIDE_TIER_MULTISCALE_WINDOWS = [1024, 2048, 4096]


def _default_windows_for_model(model_id: Optional[str]) -> List[int]:
    from api.services.sequence_scorers.utils import is_wide_window_tier

    return list(
        WIDE_TIER_MULTISCALE_WINDOWS if is_wide_window_tier(model_id)
        else DEFAULT_MULTISCALE_WINDOWS
    )


async def _score_indel_multiscale_windows(
    *,
    base_url: str,
    model_id: str,
    assembly: str,
    chrom: str,
    pos: int,
    ref: str,
    alt: str,
    windows: List[int],
    debug: bool = False,
) -> Dict[str, Any]:
    """Score indels at each multiscale window (flank = w//2) for audit + focal total."""
    rows: List[Dict[str, Any]] = []
    best_delta: Optional[float] = None
    best_nats = -1.0
    best_w: Optional[int] = None
    for w in windows or DEFAULT_MULTISCALE_WINDOWS:
        try:
            w_int = int(w)
        except Exception:
            continue
        flank = max(1, w_int // 2)
        hit = await _score_delta_with_flanks(
            base_url=base_url,
            model_id=model_id,
            assembly=assembly,
            chrom=chrom,
            pos=pos,
            ref=ref,
            alt=alt,
            flanks=[flank],
            debug=debug,
            max_flanks_override=1,
        )
        if hit.get("ok") and hit.get("delta") is not None:
            d = float(hit["delta"])
            rows.append({"window": w_int, "delta": d})
            nats = float(w_int) * abs(d)
            if nats > best_nats:
                best_nats = nats
                best_delta = d
                best_w = w_int
    return {
        "min_delta": best_delta,
        "window_used": best_w,
        "deltas": rows,
        "provenance": {
            "method": "mapped_score_delta_indel_multiscale",
            "flank_used": (best_w // 2) if best_w else None,
            "deltas": rows,
        },
    }


def _enrich_evo2_window_metrics(
    result: Dict[str, Any],
    ref: Optional[str] = None,
    alt: Optional[str] = None,
    model_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Attach un-averaged sequence log-likelihood shock (total_delta_nats),
    effective window length (effective_length_bp), and focal exon/codon delta
    (focal_delta) from Evo2 mean per-token log-likelihood deltas.

    Physics:
      Evo2 score_sequences(reduce_method='mean') computes:
        delta_mean(L) = mean_t log P(x_alt_t) - mean_t log P(x_ref_t)
      Therefore total log-likelihood ratio across window L is:
        Delta_LL_nats(L) = L * max(0, -delta_mean(L))

    Direction gate: only a NEGATIVE delta (alt less likely than ref) is sequence
    disruption. A positive delta means the alt allele is *more* likely than ref; taking
    its absolute value would convert a stabilizing variant into a fake disruption score.
    Positive deltas contribute 0.0 nats and are recorded signed in provenance.
    """
    if not isinstance(result, dict):
        return result
    md = result.get("min_delta")
    if md is None:
        return result
    try:
        md_f = float(md)
    except Exception:
        return result

    prov = dict(result.get("provenance") or {})
    deltas = prov.get("deltas") or result.get("deltas")
    window_used = result.get("window_used") or prov.get("window_used")
    flank_used = prov.get("flank_used") or prov.get("flank")

    total_nats = 0.0
    focal_delta = None
    best_eff_len = None
    # The signed delta of the window that actually produced total_delta_nats. Kept
    # separate from the upstream cross-window minimum so provenance stays arithmetically
    # self-consistent (see the invariants stamped at the end of this function).
    selected_signed_delta: Optional[float] = None
    upstream_min_delta_window: Optional[int] = None
    is_snv = _is_snv_variant(ref, alt)
    # evo2_1b was only ever validated on focal windows (SNV <=512, indel <=2048).
    # evo2_7b/40b measure disruption that those caps discard outright: BRCA1 p.C61G
    # reads 0.47 nats at 512bp and 71.10 at 4096bp on the live 7B endpoint, i.e. the
    # focal cap would report a known pathogenic as benign. Raise the cap to 4096 for
    # the wide tiers only, leaving 1B byte-identical.
    from api.services.sequence_scorers.utils import is_wide_window_tier

    wide_tier = is_wide_window_tier(model_id)
    if wide_tier:
        max_w_for_total = 4096
    else:
        max_w_for_total = 512 if is_snv else 2048

    if isinstance(deltas, list) and deltas:
        parsed: List[Tuple[int, float]] = []
        for item in deltas:
            if not isinstance(item, dict):
                continue
            try:
                w = int(item.get("window") or 0)
                d = float(item.get("delta"))
            except Exception:
                continue
            if w <= 0:
                continue
            parsed.append((w, d))

        # Upstream deployments differ in the window ladder they return. When every
        # returned window exceeds max_w_for_total (e.g. the [1024..8192] ladder), the
        # old filter discarded the whole response and reported no shock at all. Fall
        # back to the smallest window actually returned rather than dropping signal.
        eligible = [(w, d) for (w, d) in parsed if w <= max_w_for_total]
        window_fallback = None
        if not eligible and parsed:
            smallest = min(parsed, key=lambda wd: wd[0])
            eligible = [smallest]
            window_fallback = {
                "reason": "no_window_at_or_below_max",
                "max_w_for_total": max_w_for_total,
                "windows_returned": sorted(w for w, _ in parsed),
                "window_used_for_total": smallest[0],
            }

        by_window = {w: d for w, d in parsed}
        # Which window did the upstream cross-window minimum come from? Reported
        # separately; it is NOT assumed to be the window used for the total.
        for w, d in parsed:
            if abs(d - md_f) <= 1e-12:
                upstream_min_delta_window = w
                break

        focal_candidates = []
        signed_rows: List[Dict[str, Any]] = []
        widest_shock_nats = -1.0
        widest_shock_len = None
        for w, d in eligible:
            signed_rows.append({"window": w, "delta": round(float(d), 6)})
            nats_w = float(w) * max(0.0, -d)
            if nats_w > total_nats:
                total_nats = nats_w
                best_eff_len = w
            shock_nats = float(w) * abs(d)
            if shock_nats > widest_shock_nats:
                widest_shock_nats = shock_nats
                widest_shock_len = w
            if w <= 512 or window_fallback is not None:
                focal_candidates.append(max(0.0, -d))
        if focal_candidates:
            focal_delta = max(focal_candidates)
        prov["signed_deltas"] = signed_rows
        if best_eff_len is None:
            # No negative delta anywhere: keep the window that carried the largest
            # |delta| so provenance still names the measured window, with 0.0 nats.
            best_eff_len = widest_shock_len

        # Pin the wide tiers to 4096bp rather than maximising across the ladder. The
        # provisional 7B bands were measured at a FIXED 4096bp window; picking the
        # best-scoring window per variant would inflate every row against a benign
        # ceiling that was never measured that way.
        if wide_tier and 4096 in by_window and any(w == 4096 for w, _ in eligible):
            d4096 = by_window[4096]
            total_nats = 4096.0 * max(0.0, -d4096)
            best_eff_len = 4096
            prov["window_selection"] = "pinned_4096_wide_tier"

        if best_eff_len is not None:
            window_used = best_eff_len
            selected_signed_delta = by_window.get(best_eff_len)
        if window_fallback is not None:
            prov["window_fallback"] = window_fallback
    elif flank_used is not None:
        try:
            eff_len = 2 * int(flank_used)
            if eff_len > 0:
                total_nats = float(eff_len) * max(0.0, -md_f)
                best_eff_len = eff_len
                selected_signed_delta = md_f
                if window_used is None:
                    window_used = eff_len
        except Exception:
            pass
    elif window_used is not None:
        try:
            eff_len = int(window_used)
            if eff_len > 0:
                total_nats = float(eff_len) * max(0.0, -md_f)
                best_eff_len = eff_len
                selected_signed_delta = md_f
        except Exception:
            pass

    out = dict(result)
    if window_used is not None:
        try:
            out["window_used"] = int(window_used)
            prov["window_used"] = int(window_used)
        except Exception:
            pass
    # The upstream multiscale selector picks min_delta by max w*|d| across the whole
    # ladder, which is frequently NOT the window this function used for the total. It
    # is reported under its own name so no consumer can multiply it by
    # effective_length_bp and get a number that means nothing.
    prov["upstream_min_delta"] = round(md_f, 6)
    if upstream_min_delta_window is not None:
        prov["upstream_min_delta_window"] = int(upstream_min_delta_window)

    # selected_window_signed_delta is the delta OF effective_length_bp, so the pair is
    # arithmetically closed. signed_min_delta is kept as an alias of it (not of the
    # upstream minimum) because downstream consumers already read that key.
    if selected_signed_delta is None:
        selected_signed_delta = md_f
    # Deliberately NOT rounded: rounding to 6dp breaks invariant 1 (4096 * 0.002037
    # = 8.3436 vs the true 8.3423). Rounded values live in signed_deltas for display.
    prov["selected_window_signed_delta"] = float(selected_signed_delta)
    prov["signed_min_delta"] = prov["selected_window_signed_delta"]
    prov["disruption_direction_gate"] = "negative_delta_only"
    out["total_delta_nats"] = round(total_nats, 6)
    prov["total_delta_nats"] = round(total_nats, 6)
    if total_nats <= 0.0:
        prov["positive_delta_no_disruption"] = True
        # Invariant 2: a no-disruption verdict must never be stamped with a negative
        # selected delta. If the measured window was positive this already holds; the
        # guard exists so a future ladder change cannot silently reintroduce the
        # sign-flipped provenance this field was created to fix.
        if prov["selected_window_signed_delta"] < 0.0:
            prov["selected_window_signed_delta"] = 0.0
            prov["signed_min_delta"] = 0.0
            prov["selected_delta_clamped_to_zero"] = True

    from api.services.sequence_scorers.utils import (
        EVO2_7B_CALIBRATION_STATUS,
        BAND_MODERATE_PROVISIONAL,
        evo2_disruption_band,
    )

    band = evo2_disruption_band(total_nats, model_id=model_id, window_bp=best_eff_len)
    prov["disruption_band"] = band
    if band == BAND_MODERATE_PROVISIONAL:
        prov["calibration_status"] = EVO2_7B_CALIBRATION_STATUS
    if best_eff_len is not None:
        out["effective_length_bp"] = int(best_eff_len)
        prov["effective_length_bp"] = int(best_eff_len)
    if focal_delta is not None:
        out["focal_delta"] = round(focal_delta, 6)
        prov["focal_delta"] = round(focal_delta, 6)
    out["provenance"] = prov
    return out


async def _score_variant_multi_core(request: Dict[str, Any]):
    try:
        # Strict fail-closed REF validation at the proxy boundary (no assembly flipping).
        _ref_receipt = await _assert_ref_matches_reference_base(
            assembly=request.get("assembly", "GRCh38"),
            chrom=str(request.get("chrom")),
            pos=int(request.get("pos")),
            ref=str(request.get("ref", "")),
        )

        # Delta-only fast path (single upstream multi-window call) to avoid multiple HTTP round-trips when configured
        try:
            if get_feature_flags().get("evo_use_delta_only", False):
                assembly = request.get("assembly", "GRCh38")
                chrom = str(request.get("chrom"))
                pos = int(request.get("pos"))
                ref = str(request.get("ref", "")).upper()
                alt = str(request.get("alt", "")).upper()
                # Delta-only upstream fast-path is only safe for SNVs.
                # Indels require ref/alt-aware window assembly (handled in /score_delta fallback).
                if len(ref) != 1 or len(alt) != 1:
                    raise ValueError("delta_only_fast_path_disabled_for_indels")
                mc = _resolve_model_context(request.get("model_id"))
                actual_model = mc["actual_model"]
                base = mc["base_url"]
                req_windows = request.get("windows") or _default_windows_for_model(actual_model)
                win_sig = ",".join(str(int(w)) for w in req_windows)
                cache_key = _multiscale_v3_cache_key(
                    chrom, pos, ref, alt, actual_model, win_sig, assembly, base
                )
                cached = _get_cached_result(cache_key)
                if cached is not None:
                    return _stamp_cache_provenance(
                        _finalize_multiscale_result(cached, mc, base, ref, alt, persist=False),
                        layer="memory",
                    )
                cached_p = _get_cached_result_persist(cache_key)
                if cached_p is not None:
                    out_p = _finalize_multiscale_result(cached_p, mc, base, ref, alt, cache_key)
                    return _stamp_cache_provenance(out_p, layer="disk")
                payload = {
                    "assembly": assembly,
                    "chrom": chrom,
                    "pos": pos,
                    "ref": ref,
                    "alt": alt,
                    "model_id": actual_model,
                    "windows": req_windows,
                }
                upstream = await _try_upstream_score_variant_multi(base_url=base, payload=payload, timeout_s=60.0)
                if upstream.get("ok") and upstream.get("min_delta") is not None:
                    u_raw = upstream.get("raw") or {}
                    raw_result = {
                        "min_delta": float(upstream["min_delta"]),
                        "window_used": u_raw.get("window_used"),
                        "provenance": {
                            "method": "delta_only_upstream",
                            "window_used": u_raw.get("window_used"),
                            "deltas": u_raw.get("deltas"),
                        },
                    }
                    return _finalize_multiscale_result(
                        raw_result, mc, base, ref, alt, cache_key
                    )
                # REF was already validated against the declared assembly at the proxy
                # boundary. An upstream REF rejection is therefore a hard failure — never
                # retry against the other assembly.
                if upstream.get("hard_fail") and int(upstream.get("status") or 0) == 400:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": "REF_MISMATCH",
                            "source": "upstream",
                            "assembly": assembly,
                            "chrom": chrom,
                            "pos": pos,
                            "ref_provided": ref,
                            "body": upstream.get("body"),
                            "message": "Upstream rejected REF allele; no assembly fallback is performed.",
                        },
                    )
        except HTTPException:
            raise
        except Exception:
            pass
        chrom = str(request.get("chrom"))
        pos = int(request.get("pos"))
        ref = str(request.get("ref", "")).upper()
        alt = str(request.get("alt", "")).upper()
        assembly = request.get("assembly", "GRCh38")
        mc = _resolve_model_context(request.get("model_id"))
        actual_model = mc["actual_model"]
        req_windows = request.get("windows") or _default_windows_for_model(actual_model)
        win_sig = ",".join(str(int(w)) for w in req_windows)

        import logging
        logger = logging.getLogger(__name__)
        logger.info(
            "score_variant_multi requested=%s actual=%s forced=%s",
            mc.get("requested_model"),
            actual_model,
            mc.get("model_forced"),
        )

        base = mc["base_url"]
        cache_key = _multiscale_v3_cache_key(
            chrom, pos, ref, alt, actual_model, win_sig, assembly, base
        )
        cached = _get_cached_result(cache_key)
        if cached is not None:
            return _stamp_cache_provenance(
                _finalize_multiscale_result(cached, mc, base, ref, alt, persist=False),
                layer="memory",
            )
        cached_p = _get_cached_result_persist(cache_key)
        if cached_p is not None:
            out_p = _finalize_multiscale_result(cached_p, mc, base, ref, alt, cache_key)
            return _stamp_cache_provenance(out_p, layer="disk")

        logger.info("Using base URL for %s: %s", actual_model, base)
        if not base:
            raise HTTPException(status_code=503, detail=f"Evo service URL not configured for {actual_model}")

        payload = {
            "assembly": assembly,
            "chrom": chrom,
            "pos": pos,
            "ref": ref,
            "alt": alt,
            "model_id": actual_model,
            "windows": req_windows,
        }

        if not _is_snv_variant(ref, alt):
            mapped = await _score_indel_multiscale_windows(
                base_url=base,
                model_id=actual_model,
                assembly=assembly,
                chrom=chrom,
                pos=pos,
                ref=ref,
                alt=alt,
                windows=req_windows,
            )
            if mapped.get("min_delta") is not None:
                raw = {
                    "min_delta": float(mapped["min_delta"]),
                    "window_used": mapped.get("window_used"),
                    "provenance": {
                        "method": "mapped_score_delta_indel_multiscale",
                        "assembly": assembly,
                        "flank_used": (mapped.get("provenance") or {}).get("flank_used"),
                        "deltas": mapped.get("deltas") or (mapped.get("provenance") or {}).get("deltas"),
                    },
                }
                return _finalize_multiscale_result(raw, mc, base, ref, alt, cache_key)

            # No assembly-flip retry: REF is validated against the declared assembly at the
            # proxy boundary, so an unscorable indel stays unscorable (fail closed).
            return _stamp_model_provenance(
                {
                    "min_delta": None,
                    "provenance": {
                        "fallback": "indel_unscorable",
                        "assembly": assembly,
                    },
                },
                mc,
                base_url=base,
            )
        
        async with httpx.AsyncClient(timeout=60.0, verify=False, follow_redirects=True) as client:
            try:
                # Try /score_variant_multi first (for 7B/40B services)
                r = await client.post(f"{base}/score_variant_multi", json=payload, headers={"Content-Type": "application/json"})
                if r.status_code < 400:
                    js = r.json() or {}
                    md = js.get("min_delta")
                    try:
                        md = float(md) if md is not None else None
                    except Exception:
                        md = None
                    if md is not None:
                        raw = {
                            "min_delta": md,
                            "window_used": js.get("window_used"),
                            "provenance": {
                                "method": "upstream_score_variant_multi",
                                "window_used": js.get("window_used"),
                                "deltas": js.get("deltas"),
                            },
                        }
                        return _finalize_multiscale_result(raw, mc, base, ref, alt, cache_key)
                    for k in ("delta", "delta_score"):
                        if k in js:
                            try:
                                raw = {
                                    "min_delta": float(js[k]),
                                    "provenance": {"method": "upstream_score_variant_multi_alt"},
                                }
                                return _finalize_multiscale_result(raw, mc, base, ref, alt, cache_key)
                            except Exception:
                                pass
                elif r.status_code == 404:
                    # 1B service might not have /score_variant_multi, fall through to /score_delta
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.info(f"⚠️ /score_variant_multi not found on {base}, falling back to /score_delta")
                elif r.status_code == 400:
                    # REF was validated against the declared assembly at the proxy boundary,
                    # so an upstream REF rejection is a hard 422 — never flip the assembly.
                    body = (r.text or "")[:500]
                    if "reference allele mismatch" in body.lower():
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": "REF_MISMATCH",
                                "source": "upstream",
                                "assembly": payload.get("assembly", "GRCh38"),
                                "chrom": chrom,
                                "pos": pos,
                                "ref_provided": ref,
                                "upstream_status": 400,
                                "body": body,
                                "message": "Upstream rejected REF allele; no assembly fallback is performed.",
                            },
                        )
            except HTTPException:
                # REF_MISMATCH is a hard stop — must not degrade into the /score_delta fallback.
                raise
            except Exception as e:
                import logging
                logger = logging.getLogger(__name__)
                logger.warning(f"⚠️ /score_variant_multi failed: {e}, falling back to /score_delta")
                pass
        # Fallback to /score_delta mapping with multi-flank attempts
        assembly = payload["assembly"] ; chrom = payload["chrom"] ; pos = payload["pos"] ; ref = payload["ref"] ; alt = payload["alt"]
        try:
            ff = get_feature_flags()
            max_flanks = int(ff.get("evo_max_flanks", 1))
        except Exception:
            max_flanks = 1
        rows: List[Dict[str, Any]] = []
        best_delta: Optional[float] = None
        best_w: Optional[int] = None
        best_nats = -1.0
        for w in req_windows:
            try:
                w_int = int(w)
            except Exception:
                continue
            flank = max(1, w_int // 2)
            res = await _score_delta_with_flanks(
                base,
                actual_model,
                assembly,
                chrom,
                pos,
                ref,
                alt,
                [flank],
                debug=False,
                max_flanks_override=1,
            )
            if res.get("ok") and res.get("delta") is not None:
                d = float(res["delta"])
                rows.append({"window": w_int, "delta": d})
                nats = float(w_int) * abs(d)
                if nats > best_nats:
                    best_nats = nats
                    best_delta = d
                    best_w = w_int
        if best_delta is not None:
            raw = {
                "min_delta": best_delta,
                "window_used": best_w,
                "provenance": {
                    "method": "mapped_score_delta_multiscale",
                    "deltas": rows,
                    "flank_used": (best_w // 2) if best_w else None,
                },
            }
            return _finalize_multiscale_result(raw, mc, base, ref, alt, cache_key)

        fail = _stamp_model_provenance(
            {"min_delta": None, "provenance": {"fallback": "no_signal"}},
            mc,
            base_url=base,
        )
        # Failures must not be cached: a later healthy GPU lookup would keep
        # serving min_delta=null from disk/memory after the outage ends.
        return fail
    except httpx.HTTPStatusError as e:
        fail = _stamp_model_provenance(
            {
                "min_delta": None,
                "provenance": {
                    "fallback": "http_status_error",
                    "status": getattr(e.response, "status_code", None),
                },
            },
            mc,
            base_url=base,
        )
        return fail
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"score_variant_multi failed: {e}")

@router.post("/score_variant_exon")
async def score_variant_exon(request: Dict[str, Any]):
    try:
        mc = _resolve_model_context(request.get("model_id"))
        model_id = mc["actual_model"]
        base = mc["base_url"]
        chrom = str(request.get("chrom"))
        pos = int(request.get("pos"))
        ref = str(request.get("ref", "")).upper()
        alt = str(request.get("alt", "")).upper()
        flank = int(request.get("flank", 4096))
        assembly = request.get("assembly", "GRCh38")

        # Delta-only fast path to avoid upstream exon endpoint when configured
        try:
            if get_feature_flags().get("evo_use_delta_only", False):
                cache_key = _get_cache_key(
                    chrom,
                    pos,
                    ref,
                    alt,
                    model_id,
                    "score_variant_exon_delta_only_v4",
                    assembly,
                    base_url=base,
                    window=str(flank),
                )
                cached = _get_cached_result(cache_key)
                if cached is not None:
                    return _stamp_cache_provenance(_stamp_model_provenance(cached, mc, base_url=base), layer="memory")
                cached_p = _get_cached_result_persist(cache_key)
                if cached_p is not None:
                    stamped_p = _stamp_model_provenance(cached_p, mc, base_url=base)
                    _cache_result(cache_key, stamped_p)
                    return _stamp_cache_provenance(stamped_p, layer="disk")
                res = await _score_delta_with_flanks(base, model_id, assembly, chrom, pos, ref, alt, [min(flank,MAX_SAFE_FLANK),8192,16384], debug=False)
                if res.get("ok"):
                    result = _stamp_model_provenance(
                        {"exon_delta": float(res.get("delta") or 0.0), "provenance": {"method": "delta_only", "model": model_id, "flank": res.get("flank")}},
                        mc,
                        base_url=base,
                    )
                    _cache_result(cache_key, result)
                    _cache_result_persist(cache_key, result)
                    return result
        except HTTPException:
            raise
        except Exception:
            pass

        # Check cache first (include flank + url_hash in isolated cache key)
        cache_key = _get_cache_key(
            chrom,
            pos,
            ref,
            alt,
            model_id,
            "score_variant_exon_v4",
            assembly,
            base_url=base,
            window=str(flank),
        )
        cached = _get_cached_result(cache_key)
        if cached is not None:
            return _stamp_cache_provenance(_stamp_model_provenance(cached, mc, base_url=base), layer="memory")
        cached_p = _get_cached_result_persist(cache_key)
        if cached_p is not None:
            stamped_p = _stamp_model_provenance(cached_p, mc, base_url=base)
            _cache_result(cache_key, stamped_p)
            return _stamp_cache_provenance(stamped_p, layer="disk")

        if not base:
            raise HTTPException(status_code=503, detail=f"Evo service URL not configured for {model_id}")
        
        payload = {
            "assembly": assembly,
            "chrom": chrom,
            "pos": pos,
            "ref": ref,
            "alt": alt,
            "flank": flank,
            "model_id": model_id,
        }
        async with httpx.AsyncClient(timeout=60.0, verify=False, follow_redirects=True) as client:
            try:
                r = await client.post(f"{base}/score_variant_exon", json=payload, headers={"Content-Type": "application/json"})
                if r.status_code < 400:
                    js = r.json() or {}
                    ed = js.get("exon_delta")
                    try:
                        ed = float(ed) if ed is not None else None
                    except Exception:
                        ed = None
                    if ed is not None:
                        result = _stamp_model_provenance(
                            {"exon_delta": ed, "provenance": {"method": "upstream_score_variant_exon", "model": model_id, "flank": flank}},
                            mc,
                            base_url=base,
                        )
                        _cache_result(cache_key, result)
                        _cache_result_persist(cache_key, result)
                        return result
                    for k in ("delta","delta_score"):
                        if k in js:
                            try:
                                result = _stamp_model_provenance(
                                    {"exon_delta": float(js[k]), "provenance": {"method": "upstream_score_variant_exon_alt", "model": model_id, "flank": flank}},
                                    mc,
                                    base_url=base,
                                )
                                _cache_result(cache_key, result)
                                _cache_result_persist(cache_key, result)
                                return result
                            except Exception:
                                pass
            except Exception:
                pass
        # Fallback to mapped /score_delta multi-flank attempts
        try:
            ff = get_feature_flags()
            max_flanks = int(ff.get("evo_max_flanks", 1))
        except Exception:
            max_flanks = 1
        res = await _score_delta_with_flanks(base, model_id, payload["assembly"], payload["chrom"], payload["pos"], payload["ref"], payload["alt"], [min(payload["flank"],MAX_SAFE_FLANK),8192,16384][:max_flanks], debug=False)
        if res.get("ok"):
            result = _stamp_model_provenance(
                {"exon_delta": float(res.get("delta") or 0.0), "provenance": {"method": "mapped_score_delta", "model": model_id, "flank": res.get("flank")}},
                mc,
                base_url=base,
            )
            _cache_result(cache_key, result)
            _cache_result_persist(cache_key, result)
            return result
        
        result = _stamp_model_provenance(
            {"exon_delta": 0.0, "provenance": {"fallback": "no_signal", "model": model_id}},
            mc,
            base_url=base,
        )
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as e:
        result = _stamp_model_provenance(
            {"exon_delta": 0.0, "provenance": {"fallback": "http_status_error", "status": getattr(e.response, 'status_code', None)}},
            mc,
            base_url=base,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"score_variant_exon failed: {e}")

@router.post("/score_variant_profile")
async def score_variant_profile(request: Dict[str, Any]):
    try:
        # Fast guard: if coords are missing, skip upstream call and return empty profile
        chrom = request.get("chrom")
        pos = request.get("pos")
        ref = request.get("ref")
        alt = request.get("alt")
        if not (chrom and pos and ref and alt):
            return {"profiles": [], "provenance": {"fallback": "missing_coords"}}

        model_id = request.get("model_id") or os.getenv("DEFAULT_EVO_MODEL")
        base = get_model_url(model_id)
        if not base:
            raise HTTPException(status_code=503, detail=f"Evo service URL not configured for {model_id}")
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                r = await client.post(f"{base}/score_variant_profile", json=request, headers={"Content-Type": "application/json"})
                if r.status_code < 400:
                    return r.json()
                return {"profiles": [], "provenance": {"fallback": "upstream_error", "status": r.status_code}}
            except Exception as e:
                return {"profiles": [], "provenance": {"fallback": "exception", "error": str(e)}}
    except HTTPException:
        raise
    except httpx.HTTPStatusError as e:
        return {"profiles": [], "provenance": {"fallback": "http_status_error", "status": getattr(e.response, 'status_code', None)}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"score_variant_profile failed: {e}")

@router.post("/score_variant_probe")
async def score_variant_probe(request: Dict[str, Any]):
    try:
        model_id = request.get("model_id")
        base = get_model_url(model_id)
        if not base:
            raise HTTPException(status_code=503, detail=f"Evo service URL not configured for {model_id}")
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(f"{base}/score_variant_probe", json=request, headers={"Content-Type": "application/json"})
            r.raise_for_status()
            return r.json()
    except HTTPException:
        raise
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"score_variant_probe failed: {e}")

@router.post("/score_batch")
async def score_batch(request: Dict[str, Any]):
    """Batch delta scoring. Fallback to per-pair if upstream lacks /score_batch."""
    try:
        model_id = request.get("model_id")
        base = get_model_url(model_id)
        pairs = request.get("pairs") or []
        if not base:
            raise HTTPException(status_code=503, detail=f"Evo service URL not configured for {model_id}")
        async with httpx.AsyncClient(timeout=180.0) as client:
            try:
                r = await client.post(f"{base}/score_batch", json=request, headers={"Content-Type": "application/json"})
                if r.status_code < 400:
                    return r.json()
            except Exception:
                pass
            # Fallback: loop pairs with /score_delta
            results = []
            for p in pairs:
                try:
                    rr = await client.post(f"{base}/score_delta", json=p, headers={"Content-Type": "application/json"})
                    if rr.status_code < 400:
                        results.append(rr.json())
                    else:
                        results.append({"error": rr.text})
                except Exception as ee:
                    results.append({"error": str(ee)})
            return {"results": results}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"score_batch failed: {e}")

@router.post("/score_variant_with_activations")
async def score_variant_with_activations(request: Dict[str, Any]):
    """
    Score a variant AND return layer 26 activations for SAE extraction.
    Gated by ENABLE_EVO2_SAE flag.
    Request: { assembly, chrom, pos, ref, alt, window?: int, return_activations?: bool, model_id?: str }
    Response: { ref_likelihood, alt_likelihood, delta_score, layer_26_activations?: {...}, window_start, window_end, provenance }
    """
    try:
        # Feature flag gate
        try:
            flags = get_feature_flags()
            if not flags.get("enable_evo2_sae", False):
                raise HTTPException(
                    status_code=403, 
                    detail="SAE activations endpoint disabled. Set ENABLE_EVO2_SAE=1 to enable."
                )
        except Exception as e:
            if "403" in str(e):
                raise
            # If flags can't be loaded, default to disabled for safety
            raise HTTPException(
                status_code=403,
                detail="SAE activations endpoint disabled (feature flags unavailable)"
            )
        
        model_id = _effective_model_id(request.get("model_id"))
        base = get_model_url(model_id)
        
        if not base:
            raise HTTPException(status_code=503, detail=f"Evo service URL not configured for {model_id}")
        
        # Add model_id to request payload
        payload = {**request, "model_id": model_id}
        
        async with httpx.AsyncClient(timeout=120.0) as client:
            try:
                r = await client.post(
                    f"{base}/score_variant_with_activations",
                    json=payload,
                    headers={"Content-Type": "application/json"}
                )
                r.raise_for_status()
                result = r.json()
                
                # Add provenance
                result["provenance"] = {
                    "method": "evo2_activations",
                    "model": model_id,
                    "layer": "blocks.26",
                    "sae_ready": True
                }
                
                return result
            
            except httpx.HTTPStatusError as e:
                raise HTTPException(
                    status_code=e.response.status_code,
                    detail=f"Evo service error: {e.response.text}"
                )
            except httpx.RequestError as e:
                raise HTTPException(
                    status_code=503,
                    detail=f"Failed to connect to Evo service: {str(e)}"
                )
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"score_variant_with_activations failed: {str(e)}") 