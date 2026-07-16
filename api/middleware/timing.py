"""
Request-scoped timing middleware.

Emits two response headers on every request:
  X-Run-Id          — echoes caller-supplied x-run-id or generates an 8-char UUID fragment
  X-Process-Time-Ms — wall-clock time in milliseconds for the full request/response cycle

A-Z Guide §N: "Add request-scoped timing + x-run-id correlation."
"""
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request


class TimingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Honour caller-supplied run-id (e.g. from frontend performance.mark calls)
        run_id = request.headers.get("x-run-id") or str(uuid.uuid4())[:8]
        t0 = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        response.headers["X-Run-Id"] = run_id
        response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
        return response
