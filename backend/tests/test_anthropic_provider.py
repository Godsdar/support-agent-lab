"""AnthropicProvider against a mocked HTTP transport (no network, no API key).

Checks the request the SDK actually sends (strict tools, structured output schema,
effort, refusal-fallback beta) and how the streamed SSE response is parsed.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2
import pytest

from app.agent.tools import Toolbox
from app.llm.anthropic_provider import FALLBACK_BETA, AnthropicProvider, echoable_content
from app.llm.base import LLMError, TextDelta, TurnResult
from app.schemas import Answer


def sse(*events: dict[str, Any]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def message_start() -> dict[str, Any]:
    return {
        "type": "message_start",
        "message": {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {"input_tokens": 321, "output_tokens": 1},
        },
    }


def text_stream(text: str) -> bytes:
    deltas = [
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text[i : i + 10]}}
        for i in range(0, len(text), 10)
    ]
    return sse(
        message_start(),
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        *deltas,
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": 42},
        },
        {"type": "message_stop"},
    )


def tool_stream() -> bytes:
    return sse(
        message_start(),
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "tool_use", "id": "toolu_01", "name": "search_knowledge_base", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": '{"query": "idempotency key retention"'},
        },
        {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": "}"}},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use", "stop_sequence": None},
            "usage": {"output_tokens": 17},
        },
        {"type": "message_stop"},
    )


class Recorder:
    def __init__(self, body: bytes, status: int = 200) -> None:
        self.body, self.status = body, status
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        headers = {"content-type": "text/event-stream"} if self.status == 200 else {"content-type": "application/json"}
        return httpx2.Response(self.status, headers=headers, content=self.body)


def provider_with(recorder: Recorder, fallback: str = "default") -> AnthropicProvider:
    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(recorder)),
    )
    return AnthropicProvider(model="claude-opus-5-5", effort="medium", refusal_fallback=fallback, client=client)


def tools() -> list[dict[str, Any]]:
    async def search(query: str, mode: str = "hybrid", top_k: int = 5) -> list:
        return []

    return Toolbox(search=search, documents=None).definitions()  # type: ignore[arg-type]


async def collect(provider: AnthropicProvider) -> list[Any]:
    return [
        e
        async for e in provider.stream_turn(
            system="sys", messages=[{"role": "user", "content": "q"}], tools=tools(), output_model=Answer
        )
    ]


async def test_request_shape_and_streamed_structured_text() -> None:
    answer = {
        "answer": "24 hours.",
        "answerable": True,
        "confidence": "high",
        "citations": [],
        "follow_up_questions": [],
    }
    recorder = Recorder(text_stream(json.dumps(answer)))
    events = await collect(provider_with(recorder))

    request = recorder.requests[0]
    body = json.loads(request.content)
    assert FALLBACK_BETA in request.headers["anthropic-beta"]
    assert body["fallbacks"] == "default"
    assert body["model"] == "claude-opus-5-5" and body["stream"] is True
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert all(t["strict"] is True for t in body["tools"])
    assert "thinking" not in body  # Opus 5.5: adaptive thinking is always on; effort controls depth

    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    result = events[-1]
    assert isinstance(result, TurnResult) and json.loads(text) == answer
    assert result.stop_reason == "end_turn" and result.usage.input_tokens == 321 and result.usage.output_tokens == 42
    assert Answer.model_validate_json(result.text()).answer == "24 hours."


async def test_tool_use_turn_is_parsed_into_plain_blocks() -> None:
    recorder = Recorder(tool_stream())
    events = await collect(provider_with(recorder, fallback="off"))
    assert "anthropic-beta" not in recorder.requests[0].headers
    result = events[-1]
    assert result.stop_reason == "tool_use"
    assert result.tool_uses() == [
        {
            "type": "tool_use",
            "id": "toolu_01",
            "name": "search_knowledge_base",
            "input": {"query": "idempotency key retention"},
        }
    ]


@pytest.mark.parametrize(("status", "message"), [(429, "rate limiting"), (500, "provider error 500")])
async def test_api_errors_become_llm_errors(status: int, message: str) -> None:
    error = json.dumps({"type": "error", "error": {"type": "api_error", "message": "nope"}}).encode()
    with pytest.raises(LLMError, match=message):
        await collect(provider_with(Recorder(error, status=status)))


def test_echoable_content_drops_declined_model_internals_before_fallback() -> None:
    content = [
        {"type": "thinking", "thinking": "", "signature": "a"},
        {"type": "text", "text": "partial"},
        {"type": "tool_use", "id": "t0", "name": "x", "input": {}},
        {"type": "fallback", "from": {"model": "claude-opus-5-5"}, "to": {"model": "claude-opus-4-8"}},
        {"type": "thinking", "thinking": "", "signature": "b"},
        {"type": "tool_use", "id": "t1", "name": "x", "input": {}},
    ]
    kept = echoable_content(content)
    assert [b["type"] for b in kept] == ["text", "fallback", "thinking", "tool_use"]
    assert echoable_content(content[:3]) == content[:3]
