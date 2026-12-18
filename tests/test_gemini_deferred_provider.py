import asyncio
import json

import httpx
import pytest

from api.services.llm_provider import (
    DeferredError,
    DeferredPending,
    GeminiDeferredClient,
    GeminiDeferredProvider,
    LLMProvider,
    get_llm_provider,
)
from api.services.llm_provider.gemini_deferred import compute_cost

BASE = "https://aiplatform.googleapis.com/v1/projects/proj-x/locations/global/interactions"


def _text_step(text):
    return [{"type": "model_output", "content": [{"type": "text", "text": text}]}]


def _make_client(handler, **kw):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GeminiDeferredClient(
        project_id="proj-x", access_token="tok", http_client=http, poll_initial_s=0.0, poll_max_s=0.0, **kw
    )


def test_create_payload_targets_global_deferred_background():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "i1", "status": "queued"})

    client = _make_client(handler)
    asyncio.run(client.create(input="hi", system_instruction="be terse", max_output_tokens=64, temperature=0.0))

    assert seen["url"] == BASE
    assert seen["auth"] == "Bearer tok"
    body = seen["body"]
    assert body["model"] == "gemini-4-carbon"
    assert body["service_tier"] == "deferred"
    assert body["background"] is True and body["store"] is True
    assert "stream" not in body
    assert body["system_instruction"] == "be terse"
    assert body["generation_config"] == {"max_output_tokens": 64, "temperature": 0.0}


def test_api_key_auth_uses_goog_header_not_bearer():
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(200, json={"id": "i1", "status": "queued"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = GeminiDeferredClient(project_id="proj-x", api_key="k123", http_client=http)
    asyncio.run(client.create(input="hi"))
    assert seen["x-goog-api-key"] == "k123"
    assert "authorization" not in seen


def test_chat_polls_until_completed_and_maps_usage():
    gets = []

    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "i1", "status": "queued"})
        gets.append(1)
        if len(gets) < 3:
            return httpx.Response(200, json={"id": "i1", "status": "in_progress"})
        return httpx.Response(
            200,
            json={
                "id": "i1",
                "status": "completed",
                "service_tier": "deferred",
                "steps": _text_step("answer"),
                "usage": {"total_input_tokens": 10, "total_output_tokens": 5, "total_tokens": 15},
            },
        )

    provider = GeminiDeferredProvider(client=_make_client(handler))
    resp = asyncio.run(provider.chat("q", max_tokens=32))

    assert len(gets) == 3
    assert resp.text == "answer"
    assert resp.provider == "gemini_deferred"
    assert resp.tokens_used == 15
    assert resp.finish_reason == "completed"
    assert resp.metadata["interaction_id"] == "i1"
    assert resp.metadata["service_tier"] == "deferred"


def test_chat_follows_continuation_without_resending_input():
    posts = []

    def handler(request):
        if request.method == "POST":
            body = json.loads(request.content)
            posts.append(body)
            return httpx.Response(200, json={"id": f"i{len(posts)}", "status": "queued"})
        iid = request.url.path.rsplit("/", 1)[-1]
        if iid == "i1":
            return httpx.Response(
                200,
                json={"id": "i1", "status": "requires_continuation", "continuation_token": "ct",
                      "steps": _text_step("part1 ")},
            )
        return httpx.Response(200, json={"id": "i2", "status": "completed", "steps": _text_step("part2"),
                                         "usage": {"total_tokens": 9}})

    provider = GeminiDeferredProvider(client=_make_client(handler))
    resp = asyncio.run(provider.chat("q", max_tokens=100))

    assert resp.text == "part1 part2"
    assert resp.metadata["continuations"] == 1
    cont = posts[1]
    assert "input" not in cont
    assert cont["previous_interaction_id"] == "i1"
    assert cont["continuation_token"] == "ct"
    assert cont["generation_config"]["max_output_tokens"] == 200


def test_compute_cost_bills_thought_tokens_at_output_rate():
    cost = compute_cost({"total_input_tokens": 1_000_000, "total_output_tokens": 500_000,
                         "total_thought_tokens": 500_000})
    assert cost["cost_usd"] == pytest.approx(2.00 + 10.00)
    assert cost["standard_equivalent_usd"] == pytest.approx(4.00 + 20.00)
    assert cost["savings_usd"] == pytest.approx(12.00)


def test_chat_sums_cost_across_continuations_and_writes_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "cost.jsonl"
    monkeypatch.setenv("GEMINI_DEFERRED_COST_LOG", str(ledger))
    posts = []

    def handler(request):
        if request.method == "POST":
            posts.append(1)
            return httpx.Response(200, json={"id": f"i{len(posts)}", "status": "queued"})
        iid = request.url.path.rsplit("/", 1)[-1]
        if iid == "i1":
            return httpx.Response(200, json={
                "id": "i1", "status": "requires_continuation", "continuation_token": "ct",
                "steps": _text_step("a"),
                "usage": {"total_input_tokens": 100, "total_output_tokens": 10, "total_thought_tokens": 40}})
        return httpx.Response(200, json={
            "id": "i2", "status": "completed", "service_tier": "deferred", "steps": _text_step("b"),
            "usage": {"total_input_tokens": 0, "total_output_tokens": 50}})

    resp = asyncio.run(GeminiDeferredProvider(client=_make_client(handler)).chat("q"))

    cost = resp.metadata["cost"]
    assert (cost["input_tokens"], cost["output_tokens"], cost["thought_tokens"]) == (100, 60, 40)
    assert cost["cost_usd"] == pytest.approx((100 * 2 + 100 * 10) / 1e6)
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["interaction_ids"] == ["i1", "i2"]
    assert rows[0]["cost_usd"] == cost["cost_usd"]


def test_failed_turn_raises():
    def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"id": "i1", "status": "queued"})
        return httpx.Response(200, json={"id": "i1", "status": "failed", "error": {"message": "boom"}})

    provider = GeminiDeferredProvider(client=_make_client(handler))
    with pytest.raises(DeferredError):
        asyncio.run(provider.chat("q"))


def test_wait_timeout_raises_pending_with_resumable_id():
    def handler(request):
        return httpx.Response(200, json={"id": "i1", "status": "queued"})

    client = _make_client(handler)
    client.poll_initial_s = client.poll_max_s = 5.0
    with pytest.raises(DeferredPending) as exc:
        asyncio.run(client.wait("i1", timeout_s=0.1))
    assert exc.value.interaction_id == "i1"


def test_http_error_surfaces():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "service_tier not supported in region"}})

    client = _make_client(handler)
    with pytest.raises(DeferredError, match="400"):
        asyncio.run(client.create(input="hi"))


def test_cancel_hits_cancel_path():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["method"] = request.method
        return httpx.Response(200, json={"id": "i1", "status": "cancelled"})

    asyncio.run(_make_client(handler).cancel("i1"))
    assert seen == {"url": f"{BASE}/i1/cancel", "method": "POST"}


def test_requesting_unavailable_deferred_does_not_fall_back(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLOUD_PROJECT", raising=False)
    monkeypatch.setenv("COHERE_API_KEY", "would-be-fallback")
    with pytest.raises(RuntimeError, match="Gemini Deferred unavailable"):
        get_llm_provider(LLMProvider.GEMINI_DEFERRED)
