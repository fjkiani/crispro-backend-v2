"""
Authentication Middleware for FastAPI — DUAL-MODE (Clerk + Supabase).

Tries Clerk (RS256 via JWKS) first; on 401 with an "unknown key" or
"issuer mismatch" style error, falls back to Supabase (HS256 with
SUPABASE_JWT_SECRET). This lets us migrate to Clerk without breaking
existing Supabase sessions.

Preserves the original `get_current_user()` interface consumed by 40+
endpoints, and adds `require_role(...)` and `get_optional_user(...)`.
"""
from __future__ import annotations

import os
import logging
from typing import Optional, Dict, Any, Iterable

try:
    import jwt  # PyJWT
except ImportError:  # pragma: no cover
    jwt = None  # type: ignore

from fastapi import HTTPException, Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv

from .clerk_auth import verify_clerk_token, get_current_user as _clerk_current_user, PHARMA_API_KEY

load_dotenv()
logger = logging.getLogger(__name__)

security = HTTPBearer(auto_error=False)

SUPABASE_JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET")
JWT_ALGORITHM = "HS256"
DISABLE_SUPABASE_FALLBACK = os.getenv("DISABLE_SUPABASE_FALLBACK", "false").lower() in {"1", "true", "yes"}


def _verify_supabase(token: str) -> Dict[str, Any]:
    if jwt is None:
        raise HTTPException(status_code=503, detail="PyJWT not installed on server.")
    if not SUPABASE_JWT_SECRET:
        raise HTTPException(status_code=401, detail="Supabase JWT secret not configured.")
    try:
        payload = jwt.decode(
            token,
            SUPABASE_JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            audience="authenticated",
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired.")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid token: {exc}")

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token: missing sub claim.")

    metadata = payload.get("user_metadata") or {}
    return {
        "user_id": user_id,
        "email": payload.get("email"),
        "role": metadata.get("role") or payload.get("role", "authenticated"),
        "exp": payload.get("exp"),
        "auth_provider": "supabase",
        "raw_payload": payload,
    }


def _try_clerk(token: str) -> Optional[Dict[str, Any]]:
    """Return Clerk payload on success, None if this is clearly not a Clerk token."""
    try:
        payload = verify_clerk_token(token)
        payload["auth_provider"] = "clerk"
        return payload
    except HTTPException as exc:
        # If it's an expired Clerk token, don't try Supabase — surface the 401.
        detail = str(exc.detail).lower()
        if "expired" in detail:
            raise
        # Otherwise treat as "not a Clerk token" and fall through to Supabase.
        logger.debug("Clerk verification failed, will try Supabase: %s", detail)
        return None


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Dict[str, Any]:
    """
    Authenticate the request. Priority:
      1. Pharma API-key bypass (X-Pharma-API-Key header) — if PHARMA_API_KEY env set
      2. Clerk JWT (RS256 via JWKS)
      3. Supabase JWT (HS256) — fallback for legacy sessions
    """
    # 1. Pharma API-key bypass
    if PHARMA_API_KEY:
        api_key = request.headers.get("x-pharma-api-key") or request.headers.get("X-Pharma-API-Key")
        if api_key and api_key == PHARMA_API_KEY:
            return {
                "user_id": "pharma-service",
                "email": "pharma@service.local",
                "role": "pharma",
                "exp": None,
                "auth_provider": "api-key",
                "raw_payload": {"source": "api-key"},
            }

    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=401, detail="Missing Authorization header.")
    token = credentials.credentials

    # 2. Clerk
    clerk_result = _try_clerk(token)
    if clerk_result is not None:
        return clerk_result

    # 3. Supabase fallback
    if DISABLE_SUPABASE_FALLBACK:
        raise HTTPException(status_code=401, detail="Invalid token (Clerk verification failed).")
    return _verify_supabase(token)


# Legacy alias used by some routers
async def verify_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Dict[str, Any]:
    return await get_current_user(request, credentials)


async def get_optional_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Optional[Dict[str, Any]]:
    try:
        return await get_current_user(request, credentials)
    except HTTPException:
        return None


def require_role(*allowed_roles: str):
    """Dependency factory: require the authenticated user to have one of these roles."""
    allowed = {r.lower() for r in allowed_roles}

    async def _dep(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        role = (user.get("role") or "").lower()
        if role not in allowed:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{role}' not permitted. Requires one of: {sorted(allowed)}",
            )
        return user

    return _dep
