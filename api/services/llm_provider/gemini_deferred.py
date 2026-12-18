"""
Gemini Deferred tier (Interactions API) — 50% off Standard PayGo.

Gemini 4 Carbon on the global endpoint: $2.00 / $10.00 per 1M input / output tokens
(Standard is $4.00 / $20.00). Turns are queued with a 24-hour completion target, so this
is only for latency-tolerant work (batch extraction, offline evals, overnight pipelines).

Talks REST directly because google-genai < 2.34.0 has no `interactions` client.

Env:
    GOOGLE_CLOUD_PROJECT            required
    GEMINI_DEFERRED_MODEL           default "gemini-4-carbon"
    GEMINI_DEFERRED_API_KEY         do not set: the Interactions API rejects API keys (401
                                    CREDENTIALS_MISSING); kept only for endpoints that accept them
    GEMINI_DEFERRED_ACCESS_TOKEN    optional static bearer token (e.g. `gcloud auth print-access-token`);
                                    otherwise Application Default Credentials are used
    GEMINI_DEFERRED_WAIT_TIMEOUT_S  default 3600; how long chat() blocks before raising DeferredPending
    GEMINI_DEFERRED_HTTP_TIMEOUT_S  default 180; per-request timeout (creates can take 25s+ to acknowledge)
    GEMINI_DEFERRED_COST_LOG        optional JSONL path; each finished turn appends its usage + cost

Docs: https://docs.cloud.google.com/gemini/platform/models/deferred-tier
"""

import asyncio
import json
import logging
import time
import os
from typing import Any, Dict, List, Optional

import httpx

from .llm_abstract import LLMProvider, LLMProviderBase, LLMResponse

logger = logging.getLogger(__name__)

BASE_URL = "https://aiplatform.googleapis.com/v1"
PENDING_STATES = frozenset({"queued", "in_progress"})
BILLED_FINAL_STATES = frozenset({"completed", "incomplete", "requires_action", "requires_continuation"})
DEFAULT_MODEL = "gemini-4-carbon"
_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

# USD per 1M tokens on the global endpoint. Thinking tokens bill at the output rate.
DEFERRED_PRICE_PER_M = {"input": 2.00, "output": 10.00}
STANDARD_PRICE_PER_M = {"input": 4.00, "output": 20.00}


def compute_cost(usage: Dict[str, Any]) -> Dict[str, Any]:
    """Price usage at Deferred rates, with the Standard-tier equivalent for comparison."""
    input_tokens = int(usage.get("total_input_tokens") or 0)
    output_tokens = int(usage.get("total_output_tokens") or 0)
    thought_tokens = int(usage.get("total_thought_tokens") or 0)
    billed_output = output_tokens + thought_tokens

    def price(rates: Dict[str, float]) -> float:
        return (input_tokens * rates["input"] + billed_output * rates["output"]) / 1_000_000

    deferred = price(DEFERRED_PRICE_PER_M)
    standard = price(STANDARD_PRICE_PER_M)
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "thought_tokens": thought_tokens,
        "cost_usd": round(deferred, 8),
        "standard_equivalent_usd": round(standard, 8),
        "savings_usd": round(standard - deferred, 8),
        "rates_per_m": dict(DEFERRED_PRICE_PER_M),
    }


def _sum_usage(usages: List[Dict[str, Any]]) -> Dict[str, int]:
    keys = ("total_input_tokens", "total_output_tokens", "total_thought_tokens")
    return {k: sum(int(u.get(k) or 0) for u in usages) for k in keys}


def _append_cost_log(record: Dict[str, Any]) -> None:
    path = os.getenv("GEMINI_DEFERRED_COST_LOG")
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:
        logger.warning("gemini_deferred cost log write failed: %s", exc)


class DeferredError(RuntimeError):
    """A deferred turn ended as failed/cancelled, or the API rejected the call."""

    def __init__(self, message: str, interaction: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.interaction = interaction or {}


class DeferredPending(TimeoutError):
    """The turn is still queued/in_progress after the wait budget; resume with wait(interaction_id)."""

    def __init__(self, interaction_id: str, status: str):
        super().__init__(f"Deferred interaction {interaction_id} still {status}")
        self.interaction_id = interaction_id
        self.status = status


def extract_output_text(interaction: Dict[str, Any]) -> str:
    """REST returns text under steps[].content[]; SDK objects expose output_text."""
    if interaction.get("output_text"):
        return interaction["output_text"]
    parts: List[str] = []
    for step in interaction.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for block in step.get("content") or []:
            if block.get("type") == "text" and block.get("text"):
                parts.append(block["text"])
    return "".join(parts)


class GeminiDeferredClient:
    """Thin async REST client for interactions.create / get / cancel on locations/global."""

    def __init__(
        self,
        project_id: Optional[str] = None,
        access_token: Optional[str] = None,
        http_client: Optional[httpx.AsyncClient] = None,
        poll_initial_s: float = 5.0,
        poll_max_s: float = 30.0,
        api_key: Optional[str] = None,
    ):
        self.project_id = project_id or os.getenv("GOOGLE_CLOUD_PROJECT")
        self._api_key = api_key or os.getenv("GEMINI_DEFERRED_API_KEY")
        self._static_token = access_token or os.getenv("GEMINI_DEFERRED_ACCESS_TOKEN")
        self._credentials = None
        self._http = http_client
        self.poll_initial_s = poll_initial_s
        self.poll_max_s = poll_max_s

    @property
    def interactions_url(self) -> str:
        # Deferred only works on the global endpoint; regional/us/eu return HTTP 400.
        return f"{BASE_URL}/projects/{self.project_id}/locations/global/interactions"

    def has_credentials(self) -> bool:
        if self._api_key or self._static_token:
            return True
        try:
            import google.auth

            self._credentials, _ = google.auth.default(scopes=_SCOPES)
            return True
        except Exception:
            return False

    async def _token(self) -> str:
        if self._static_token:
            return self._static_token
        if self._credentials is None and not self.has_credentials():
            raise DeferredError("No Google credentials: set GEMINI_DEFERRED_ACCESS_TOKEN or configure ADC.")
        if not self._credentials.valid:
            from google.auth.transport.requests import Request

            await asyncio.to_thread(self._credentials.refresh, Request())
        return self._credentials.token

    async def _request(self, method: str, url: str, json: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["x-goog-api-key"] = self._api_key
        else:
            headers["Authorization"] = f"Bearer {await self._token()}"
        # Deferred creates can take 25s+ to acknowledge even with background=true.
        timeout = float(os.getenv("GEMINI_DEFERRED_HTTP_TIMEOUT_S", "180"))
        client = self._http or httpx.AsyncClient(timeout=timeout)
        try:
            resp = await client.request(method, url, headers=headers, json=json)
        finally:
            if self._http is None:
                await client.aclose()
        if resp.status_code >= 400:
            raise DeferredError(f"Interactions API {method} {resp.status_code}: {resp.text[:500]}")
        return resp.json() if resp.content else {}

    async def create(
        self,
        input: Optional[str] = None,
        model: Optional[str] = None,
        system_instruction: Optional[str] = None,
        max_output_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        previous_interaction_id: Optional[str] = None,
        continuation_token: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not self.project_id:
            raise DeferredError("GOOGLE_CLOUD_PROJECT is not set.")
        body: Dict[str, Any] = {
            "model": model or os.getenv("GEMINI_DEFERRED_MODEL", DEFAULT_MODEL),
            "service_tier": "deferred",
            "background": True,
            "store": True,
        }
        # On requires_continuation the API rejects `input`; it must be omitted.
        if input is not None and continuation_token is None:
            body["input"] = input
        if previous_interaction_id:
            body["previous_interaction_id"] = previous_interaction_id
        if continuation_token:
            body["continuation_token"] = continuation_token
        if system_instruction:
            body["system_instruction"] = system_instruction
        generation_config: Dict[str, Any] = {}
        if max_output_tokens is not None:
            generation_config["max_output_tokens"] = max_output_tokens
        if temperature is not None:
            generation_config["temperature"] = temperature
        if generation_config:
            body["generation_config"] = generation_config
        if extra:
            body.update(extra)
        return await self._request("POST", self.interactions_url, json=body)

    async def get(self, interaction_id: str) -> Dict[str, Any]:
        return await self._request("GET", f"{self.interactions_url}/{interaction_id}")

    async def cancel(self, interaction_id: str) -> Dict[str, Any]:
        # Free while queued; model calls already started are billed if in_progress.
        return await self._request("POST", f"{self.interactions_url}/{interaction_id}/cancel")

    async def wait(self, interaction_id: str, timeout_s: Optional[float] = None) -> Dict[str, Any]:
        """Poll with exponential backoff until a final status; raise DeferredPending on timeout."""
        loop = asyncio.get_running_loop()
        deadline = None if timeout_s is None else loop.time() + timeout_s
        delay = self.poll_initial_s
        current = await self.get(interaction_id)
        while current.get("status") in PENDING_STATES:
            if deadline is not None and loop.time() + delay > deadline:
                raise DeferredPending(interaction_id, current.get("status", "unknown"))
            await asyncio.sleep(delay)
            delay = min(delay * 2.0, self.poll_max_s)
            current = await self.get(interaction_id)
        status = current.get("status")
        if status in ("failed", "cancelled"):
            raise DeferredError(f"Deferred turn {interaction_id} {status}: {current.get('error')}", current)
        return current


class GeminiDeferredProvider(LLMProviderBase):
    """
    LLMProviderBase adapter for the Deferred tier. Opt-in only (never auto-detected):
    get_llm_provider(LLMProvider.GEMINI_DEFERRED). chat() blocks until the turn finishes
    or the wait budget runs out, so keep it off interactive request paths.
    """

    def __init__(self, client: Optional[GeminiDeferredClient] = None):
        self.client = client or GeminiDeferredClient()
        self.default_model = os.getenv("GEMINI_DEFERRED_MODEL", DEFAULT_MODEL)
        self.wait_timeout_s = float(os.getenv("GEMINI_DEFERRED_WAIT_TIMEOUT_S", "3600"))
        self.max_continuations = 3

    def is_available(self) -> bool:
        return bool(self.client.project_id) and self.client.has_credentials()

    def get_default_model(self) -> str:
        return self.default_model

    async def chat(
        self,
        message: str,
        model: Optional[str] = None,
        max_tokens: int = 500,
        temperature: float = 0.0,
        system_message: Optional[str] = None,
        **kwargs,
    ) -> LLMResponse:
        model_name = model or self.default_model
        timeout_s = kwargs.pop("wait_timeout_s", self.wait_timeout_s)
        started = time.time()
        created = await self.client.create(
            input=message,
            model=model_name,
            system_instruction=system_message,
            max_output_tokens=max_tokens,
            temperature=temperature,
            extra=kwargs or None,
        )
        result = await self.client.wait(created["id"], timeout_s=timeout_s)

        text = extract_output_text(result)
        turns = [result]
        continuations = 0
        while result.get("status") == "requires_continuation" and continuations < self.max_continuations:
            continuations += 1
            max_tokens *= 2
            created = await self.client.create(
                model=model_name,
                previous_interaction_id=result["id"],
                continuation_token=result.get("continuation_token"),
                max_output_tokens=max_tokens,
            )
            result = await self.client.wait(created["id"], timeout_s=timeout_s)
            turns.append(result)
            text += extract_output_text(result)

        usage = result.get("usage") or {}
        cost = compute_cost(_sum_usage([t.get("usage") or {} for t in turns]))
        _append_cost_log({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "model": model_name,
            "service_tier": result.get("service_tier", "deferred"),
            "status": result.get("status"),
            "interaction_ids": [t.get("id") for t in turns],
            "wall_s": round(time.time() - started, 1),
            **cost,
        })
        return LLMResponse(
            text=text.strip(),
            model=model_name,
            provider=LLMProvider.GEMINI_DEFERRED.value,
            tokens_used=usage.get("total_tokens"),
            finish_reason=result.get("status"),
            metadata={
                "interaction_id": result.get("id"),
                "service_tier": result.get("service_tier", "deferred"),
                "usage": usage,
                "cost": cost,
                "continuations": continuations,
            },
        )

    async def vision_chat(self, *args, **kwargs) -> LLMResponse:
        raise NotImplementedError("Deferred vision input (gs:// URIs) is not wired yet.")

    async def embed(self, *args, **kwargs) -> List[float]:
        raise NotImplementedError("The Deferred tier does not serve embeddings.")
