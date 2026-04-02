"""
Cache Service - Redis-based caching with single-flight protection
"""
import json
import time
import asyncio
import sqlite3
from typing import Any, List, Optional, Callable, Dict, Awaitable
import hashlib
import os
from pathlib import Path
try:
    import redis.asyncio as redis
except ImportError:
    redis = None
from fastapi import HTTPException

# Redis connection
_redis_client = None

# In-memory fallback cache (used when REDIS_URL is not set or redis import fails).
# This dramatically reduces repeated calls in local dev without requiring Redis.
_mem_cache: Dict[str, Any] = {}
_mem_cache_exp: Dict[str, float] = {}
_mem_inflight: Dict[str, "asyncio.Task[Any]"] = {}

# ─── SQLite Persistence Cache (survives cold starts on Render) ────────────────
# Tier priority: Redis > SQLite (cache.db) > in-memory dict
_sqlite_cache_conn: Optional[sqlite3.Connection] = None

def _get_cache_db_path() -> str:
    env = os.getenv("CACHE_DB_PATH", "").strip()
    if env:
        return env
    # Default: same data/ dir as clinical_trials.db
    here = Path(__file__).resolve().parent.parent.parent
    return str(here / "data" / "cache.db")

def _get_sqlite_cache() -> Optional[sqlite3.Connection]:
    """Get or initialize SQLite cache connection."""
    global _sqlite_cache_conn
    if _sqlite_cache_conn is not None:
        return _sqlite_cache_conn
    try:
        db_path = _get_cache_db_path()
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path, check_same_thread=False)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cache_store (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                expires_at REAL NOT NULL
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_expires ON cache_store(expires_at)")
        conn.commit()
        _sqlite_cache_conn = conn
        return conn
    except Exception as e:
        print(f"[cache_service] SQLite cache init failed: {e}")
        return None

def _sqlite_get(key: str) -> Optional[Any]:
    try:
        conn = _get_sqlite_cache()
        if not conn:
            return None
        now = time.time()
        row = conn.execute(
            "SELECT value FROM cache_store WHERE key=? AND expires_at > ?",
            (key, now)
        ).fetchone()
        if row:
            return json.loads(row[0])
        # Purge expired
        conn.execute("DELETE FROM cache_store WHERE expires_at <= ?", (now,))
        conn.commit()
    except Exception as e:
        print(f"[cache_service] SQLite get error: {e}")
    return None

def _sqlite_set(key: str, value: Any, ttl: int) -> None:
    try:
        conn = _get_sqlite_cache()
        if not conn:
            return
        expires_at = time.time() + float(ttl or 3600)
        serialized = json.dumps(value)
        conn.execute(
            "INSERT OR REPLACE INTO cache_store (key, value, expires_at) VALUES (?, ?, ?)",
            (key, serialized, expires_at)
        )
        conn.commit()
    except Exception as e:
        print(f"[cache_service] SQLite set error: {e}")


def _stamp_cache_hit(value: Any, *, layer: str) -> Any:
    """Best-effort: annotate dict responses with cache provenance."""
    try:
        if isinstance(value, dict):
            v = dict(value)
            prov = v.get("provenance")
            if not isinstance(prov, dict):
                prov = {}
            prov = dict(prov)
            prov.update({"cache_hit": True, "cache_layer": layer})
            v["provenance"] = prov
            return v
    except Exception:
        pass
    return value


def _mem_get(key: str) -> Optional[Any]:
    try:
        exp = _mem_cache_exp.get(key)
        if exp is not None and time.time() > exp:
            _mem_cache.pop(key, None)
            _mem_cache_exp.pop(key, None)
            return None
        return _mem_cache.get(key)
    except Exception:
        return None


def _mem_set(key: str, value: Any, ttl: int) -> None:
    try:
        _mem_cache[key] = value
        _mem_cache_exp[key] = time.time() + float(ttl or 0)
    except Exception:
        return

def get_redis_client():
    """Get or create Redis client"""
    global _redis_client
    if _redis_client is None:
        redis_url = os.getenv("REDIS_URL")
        if redis_url and redis:
            try:
                _redis_client = redis.from_url(redis_url, decode_responses=True)
            except Exception as e:
                print(f"Warning: Redis connection failed: {e}")
                _redis_client = None
    return _redis_client

async def get_cache(key: str) -> Optional[Any]:
    """Get cached value. Priority: Redis > SQLite > memory"""
    client = get_redis_client()
    if not client:
        # Try SQLite persistence first (survives cold starts)
        v = _sqlite_get(key)
        if v is not None:
            return _stamp_cache_hit(v, layer="sqlite")
        # Fall back to in-memory
        v = _mem_get(key)
        return _stamp_cache_hit(v, layer="memory") if v is not None else None

    try:
        value = await client.get(key)
        if value:
            return _stamp_cache_hit(json.loads(value), layer="redis")
    except Exception as e:
        print(f"Cache get error: {e}")
    return None

async def set_cache(key: str, value: Any, ttl: int = 3600) -> bool:
    """Set cached value. Writes to Redis + SQLite (when Redis absent)."""
    client = get_redis_client()
    if not client:
        # Write to SQLite persistence AND in-memory
        _sqlite_set(key, value, ttl=ttl)
        _mem_set(key, value, ttl=ttl)
        return True

    try:
        serialized = json.dumps(value)
        await client.setex(key, ttl, serialized)
        return True
    except Exception as e:
        print(f"Cache set error: {e}")
        return False

def _accept_cached(
    cached: Any,
    use_cached: Optional[Callable[[Any], bool]],
) -> bool:
    if cached is None:
        return False
    if use_cached is None:
        return True
    try:
        return bool(use_cached(cached))
    except Exception:
        # Never treat predicate failures as "cache is good" — avoids serving poisoned entries.
        return False


async def with_singleflight(
    key: str,
    ttl_lock: int,
    fn: Callable[[], Awaitable[Any]],
    *,
    use_cached: Optional[Callable[[Any], bool]] = None,
    should_store: Optional[Callable[[Any], bool]] = None,
    store_ttl: int = 3600,
) -> Any:
    """Execute function with single-flight protection.

    use_cached: if set, return cached value only when this predicate is True (else treat as miss).
    should_store: if set, persist result only when predicate is True (avoids caching poisoned empties).
    """
    client = get_redis_client()
    if not client:
        # Memory-only singleflight + caching fallback
        cache_key = f"cache:{key}"
        cached = await get_cache(cache_key)
        if _accept_cached(cached, use_cached):
            return cached

        inflight = _mem_inflight.get(cache_key)
        if inflight is not None:
            return await inflight

        task = asyncio.create_task(fn())
        _mem_inflight[cache_key] = task
        try:
            result = await task
            if should_store is None or should_store(result):
                await set_cache(cache_key, result, ttl=store_ttl)
            return result
        finally:
            _mem_inflight.pop(cache_key, None)

    lock_key = f"lock:{key}"
    cache_key = f"cache:{key}"

    cached = await get_cache(cache_key)
    if _accept_cached(cached, use_cached):
        return cached

    lock_acquired = False
    try:
        lock_acquired = await client.set(lock_key, "1", nx=True, ex=ttl_lock)

        if lock_acquired:
            result = await fn()
            if should_store is None or should_store(result):
                await set_cache(cache_key, result, ttl=store_ttl)
            return result
        else:
            await asyncio.sleep(0.1)
            cached = await get_cache(cache_key)
            if _accept_cached(cached, use_cached):
                return cached
            await asyncio.sleep(0.5)
            cached = await get_cache(cache_key)
            if _accept_cached(cached, use_cached):
                return cached
            return await fn()
    finally:
        if lock_acquired:
            try:
                await client.delete(lock_key)
            except Exception:
                pass

# Cache key generators
def insights_cache_key(variant_key: str, profile: str) -> str:
    """Generate cache key for insights"""
    return f"insights:{variant_key}:{profile}"

def efficacy_cache_key(variant_key: str, profile: str) -> str:
    """Generate cache key for efficacy"""
    return f"efficacy:{variant_key}:{profile}"

def datasets_cache_key(study_hash: str, profile: str) -> str:
    """Generate cache key for datasets"""
    return f"datasets:{study_hash}:{profile}"

def literature_cache_key(
    gene: str,
    hgvs_p: str,
    disease: str,
    max_results: int,
    moa_terms: Optional[List[Any]] = None,
) -> str:
    """Generate cache key for literature searches.

    v6: bump after stricter PMID validation + nocache bypass (invalidate stale mem/sqlite rows).
    v5: require numeric PMID rows for accept/store.
    v4: bump to drop in-process memory entries from pre-reload dev servers; same semantics as v3.
    v3: include MoA / drug fingerprint — v2 keyed only gene+variant+disease so every drug
    in a panel shared one entry (first empty result poisoned paclitaxel, etc.).
    """
    moa_fp = ""
    if moa_terms:
        try:
            norm = [str(x).strip().lower() for x in moa_terms if x][:32]
            raw = "|".join(sorted(norm))
            moa_fp = hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
        except Exception:
            moa_fp = "na"
    key_parts = ["v6", gene or "", hgvs_p or "", disease or "", str(max_results), moa_fp]
    return f"literature:{':'.join(key_parts)}"

# TTL constants
INSIGHTS_TTL = int(os.getenv("CACHE_TTL_INSIGHTS", "86400"))  # 24 hours
EFFICACY_TTL = int(os.getenv("CACHE_TTL_EFFICACY", "21600"))  # 6 hours
DATASETS_TTL = int(os.getenv("CACHE_TTL_DATASETS", "86400"))  # 24 hours
LITERATURE_TTL = int(os.getenv("CACHE_TTL_LITERATURE", "86400"))  # 24 hours

# Health check
async def cache_health() -> Dict[str, Any]:
    """Check cache service health"""
    client = get_redis_client()
    if not client:
        return {"status": "disabled", "redis_available": False}
    
    try:
        await client.ping()
        return {"status": "healthy", "redis_available": True}
    except Exception as e:
        return {"status": "unhealthy", "redis_available": False, "error": str(e)}
