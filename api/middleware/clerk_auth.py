"""
Clerk JWT authentication middleware.
Verifies Clerk-issued session tokens via JWKS (RS256) using PyJWT.

Environment variables:
  CLERK_ISSUER: Clerk issuer URL, e.g. https://saved-unicorn-80.clerk.accounts.dev
  CLERK_JWKS_URL: Full JWKS URL (auto-derived from CLERK_ISSUER if unset)
  PHARMA_API_KEY: Optional dev bypass shared secret for the X-Pharma-API-Key header
"""
from __future__ import annotations

import os
import time
import logging
from typing import Any, Dict, Optional

import httpx
import jwt
from jwt import PyJWKClient
from jwt.exceptions import (
    ExpiredSignatureError,
    InvalidTokenError,
    InvalidSignatureError,
    DecodeError,
)
from fastapi import HTTPException, Request, status

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

CLERK_ISSUER = os.getenv("CLERK_ISSUER", "https://saved-unicorn-80.clerk.accounts.dev").rstrip("/")
CLERK_JWKS_URL = os.getenv("CLERK_JWKS_URL") or f"{CLERK_ISSUER}/.well-known/jwks.json"
CLERK_AUDIENCE = os.getenv("CLERK_AUDIENCE")  # optional
PHARMA_API_KEY = os.getenv("PHARMA_API_KEY", "")

# JWKS cache
_JWKS_TTL_SECONDS = 3600  # 1 hour
_jwk_client: Optional[PyJWKClient] = None
_jwk_client_fetched_at: float = 0.0


def _get_jwk_client(force: bool = False) -> PyJWKClient:
    """Return a cached PyJWKClient. PyJWKClient itself caches signing keys internally."""
    global _jwk_client, _jwk_client_fetched_at
    now = time.time()
    if (
        not force
        and _jwk_client is not None
        and (now - _jwk_client_fetched_at) < _JWKS_TTL_SECONDS
    ):
        return _jwk_client
    try:
        # PyJWKClient handles fetching + parsing internally
        _jwk_client = PyJWKClient(CLERK_JWKS_URL, cache_keys=True, lifespan=_JWKS_TTL_SECONDS)
        _jwk_client_fetched_at = now
        return _jwk_client
    except Exception as exc:
        logger.error("Failed to init Clerk PyJWKClient at %s: %s", CLERK_JWKS_URL, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Auth provider (Clerk) is unreachable.",
        )


def verify_clerk_token(token: str) -> Dict[str, Any]:
    """
    Verify a Clerk-issued JWT and return the decoded payload plus normalized fields.

    Returns a dict with:
      user_id, email, role, public_metadata, exp, raw_payload
    """
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token.")

    client = _get_jwk_client()

    try:
        signing_key = client.get_signing_key_from_jwt(token)
    except Exception as exc:
        # Try one forced refresh in case Clerk rotated keys
        try:
            client = _get_jwk_client(force=True)
            signing_key = client.get_signing_key_from_jwt(token)
        except Exception as exc2:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Unable to resolve token signing key: {exc2}",
            )

    decode_kwargs: Dict[str, Any] = {
        "algorithms": ["RS256"],
        "issuer": CLERK_ISSUER,
    }
    if CLERK_AUDIENCE:
        decode_kwargs["audience"] = CLERK_AUDIENCE
    else:
        decode_kwargs["options"] = {"verify_aud": False}

    try:
        payload = jwt.decode(token, signing_key.key, **decode_kwargs)
    except ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired.")
    except (InvalidSignatureError, DecodeError, InvalidTokenError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token verification failed: {exc}",
        )

    # Normalize fields — Clerk stores role in public_metadata
    public_metadata = payload.get("public_metadata") or payload.get("metadata") or {}
    role = (
        public_metadata.get("role")
        or payload.get("role")
        or payload.get("org_role")
        or "patient"
    )
    email = payload.get("email") or payload.get("primary_email_address")
    if not email and isinstance(payload.get("email_addresses"), list) and payload["email_addresses"]:
        first = payload["email_addresses"][0]
        if isinstance(first, dict):
            email = first.get("email_address")

    user_id = payload.get("sub") or payload.get("user_id")

    return {
        "user_id": user_id,
        "email": email,
        "role": role,
        "public_metadata": public_metadata,
        "exp": payload.get("exp"),
        "raw_payload": payload,
    }


def _extract_bearer(request: Request) -> Optional[str]:
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth_header:
        return None
    parts = auth_header.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


async def get_current_user(request: Request) -> Dict[str, Any]:
    """FastAPI dependency: authenticate a Clerk-signed request."""
    # Dev bypass for pharma personas
    if PHARMA_API_KEY:
        api_key = request.headers.get("x-pharma-api-key") or request.headers.get("X-Pharma-API-Key")
        if api_key and api_key == PHARMA_API_KEY:
            return {
                "user_id": "pharma-service",
                "email": "pharma@service.local",
                "role": "pharma",
                "public_metadata": {"role": "pharma"},
                "exp": None,
                "raw_payload": {"source": "api-key"},
            }

    token = _extract_bearer(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header.",
        )
    return verify_clerk_token(token)


async def get_optional_user(request: Request) -> Optional[Dict[str, Any]]:
    """Same as get_current_user but returns None instead of raising 401 for anon."""
    try:
        return await get_current_user(request)
    except HTTPException:
        return None
