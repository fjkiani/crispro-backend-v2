"""
Browser CORS allow_origins for apps that use explicit literals (not env-only).

``api.config.ALLOWED_ORIGINS`` is still used elsewhere (e.g. env-driven defaults).
For ``api.main:app`` and related entrypoints, production frontends must stay listed
here so Render dashboard env drift cannot silently drop them.

When adding a new Render frontend URL or local dev origin, update ``CORS_ALLOW_ORIGINS`` only.
"""

from typing import Final, Tuple

CORS_ALLOW_ORIGINS: Final[Tuple[str, ...]] = (
    "https://crispro-front-end.onrender.com",
    "https://crispro-front-end-22.onrender.com",
    "https://crispro-front-end-lubq.onrender.com",    # active Render deploy slug (added 2026-06-05)
    "https://crispro-frontend.onrender.com",          # Render frontend (added 2026-06-05)
    "https://crispro-frontend-demo.vercel.app",        # Vercel demo frontend (added 2026-06-04)
    "http://localhost:5173",
    "http://localhost:3000",
    "http://127.0.0.1:5173",
)
