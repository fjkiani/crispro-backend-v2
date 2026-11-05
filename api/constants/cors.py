"""
Browser CORS allow_origins for apps that use explicit literals + env merges.

``api.config.ALLOWED_ORIGINS`` is still used elsewhere (e.g. env-driven defaults).
For ``api.main:app`` and related entrypoints, production frontends must stay listed
here so Render dashboard env drift cannot silently drop them.

When adding a new Render frontend URL or local dev origin, update ``_BUILTIN_ORIGINS``.
"""

from __future__ import annotations

import os
import re
from typing import Final, Optional, Tuple

_BUILTIN_ORIGINS: Final[Tuple[str, ...]] = (
    "https://crispro-front-end.onrender.com",
    "https://crispro-front-end-22.onrender.com",
    "https://crispro-front-end-lubq.onrender.com",    # active Render deploy slug (added 2026-06-05)
    "https://crispro-frontend.onrender.com",          # Render frontend (added 2026-06-05)
    "https://crispro-frontend-demo.vercel.app",        # Vercel demo frontend (added 2026-06-04)
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
)


def _build_allow_origins() -> Tuple[str, ...]:
    merged = list(_BUILTIN_ORIGINS)
    seen = set(merged)
    for env_key in ("ALLOWED_ORIGINS", "CORS_EXTRA_ORIGINS"):
        raw = os.getenv(env_key, "")
        for part in raw.split(","):
            origin = part.strip().rstrip("/")
            if origin and origin != "*" and origin not in seen:
                seen.add(origin)
                merged.append(origin)
    return tuple(merged)


CORS_ALLOW_ORIGINS: Tuple[str, ...] = _build_allow_origins()

_RENDER_PREVIEW_REGEX = r"^https://crispro-front-end(-[a-z0-9]+)?\.onrender\.com$"
CORS_ALLOW_ORIGIN_REGEX: Optional[str] = (
    None
    if os.getenv("CORS_DISABLE_RENDER_REGEX", "").lower() in ("1", "true", "yes")
    else _RENDER_PREVIEW_REGEX
)


def is_origin_allowed(origin: str) -> bool:
    if not origin:
        return False
    cleaned = origin.strip().rstrip("/")
    if cleaned in CORS_ALLOW_ORIGINS:
        return True
    if CORS_ALLOW_ORIGIN_REGEX and re.match(CORS_ALLOW_ORIGIN_REGEX, cleaned):
        return True
    return False
