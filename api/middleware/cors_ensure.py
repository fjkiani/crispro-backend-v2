"""
Patch CORS headers on responses that bypassed CORSMiddleware (502 wrappers, unhandled errors).

Railway/proxy timeouts often return bodies without Access-Control-Allow-Origin; browsers
report that as a CORS failure. This middleware cannot fix proxy-level 502s, but it ensures
any response that reaches the app includes CORS when the Origin is allowed.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from api.constants.cors import is_origin_allowed


class CorsEnsureMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        origin = request.headers.get("origin")
        response = await call_next(request)

        if not origin or not is_origin_allowed(origin):
            return response

        if response.headers.get("access-control-allow-origin"):
            return response

        response.headers["access-control-allow-origin"] = origin
        response.headers["access-control-allow-credentials"] = "true"
        vary = response.headers.get("vary")
        response.headers["vary"] = "Origin" if not vary else f"{vary}, Origin"
        return response
