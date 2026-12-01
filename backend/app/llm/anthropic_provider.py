"""Claude via the official Anthropic Python SDK (async, streaming).

* Structured outputs: ``output_format=<Pydantic model>`` - the SDK turns the model
  into a JSON schema (``output_config.format``) and the API constrains decoding to it.
  The agent still validates the final text with Pydantic.
* Tools are sent with ``strict: true`` so tool arguments always match their schema.
  Tool inputs here are a few short fields, so ``eager_input_streaming`` buys nothing
  and would switch off server-side validation; it is left off on purpose.
* Refusals: with ``LLM_REFUSAL_FALLBACK=default`` the request goes through the beta
  endpoint with server-side fallbacks, so a policy decline is retried on a fallback
  model inside the same call.
* Credentials come from the environment (``ANTHROPIC_API_KEY`` or an ``ant auth`` profile).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from app.llm.base import LLMError, ProviderEvent, T, TextDelta, TurnResult
from app.schemas import Usage

FALLBACK_BETA = "server-side-fallback-2026-07-01"
_MODEL_INTERNAL = {"thinking", "redacted_thinking", "tool_use"}


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        model: str = "claude-opus-5-5",
        effort: str = "medium",
        max_tokens: int = 16000,
        refusal_fallback: str = "default",
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.refusal_fallback = refusal_fallback
        self.client = client or anthropic.AsyncAnthropic(max_retries=3, timeout=120.0)

    def _stream_manager(self, **kwargs: Any) -> Any:
        if self.refusal_fallback == "default":
            return self.client.beta.messages.stream(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        return self.client.messages.stream(**kwargs)

    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        output_model: type[BaseModel] | None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ProviderEvent]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "system": system,
            "messages": messages,
            # Opus 5.5 always thinks (adaptive); effort is the depth/cost control.
            "output_config": {"effort": self.effort},
        }
        if tools:
            kwargs["tools"] = tools
        if output_model is not None:
            kwargs["output_format"] = output_model
        try:
            async with self._stream_manager(**kwargs) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield TextDelta(event.text)
                final = await stream.get_final_message()
        except anthropic.RateLimitError as exc:
            raise LLMError("the model provider is rate limiting requests; retry shortly") from exc
        except anthropic.APIStatusError as exc:
            raise LLMError(f"model provider error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMError("could not reach the model provider") from exc

        content = [block.to_dict() for block in final.content]
        yield TurnResult(
            content=echoable_content(content),
            stop_reason=final.stop_reason or "end_turn",
            usage=Usage(input_tokens=final.usage.input_tokens, output_tokens=final.usage.output_tokens),
            model=final.model,
        )

    async def parse(
        self, *, system: str, messages: list[dict[str, Any]], output_model: type[T], max_tokens: int | None = None
    ) -> tuple[T, Usage]:
        result: TurnResult | None = None
        async for event in self.stream_turn(
            system=system, messages=messages, tools=[], output_model=output_model, max_tokens=max_tokens
        ):
            if isinstance(event, TurnResult):
                result = event
        assert result is not None
        if result.stop_reason == "refusal":
            raise LLMError("the model declined this request")
        try:
            return output_model.model_validate_json(result.text()), result.usage
        except ValidationError as exc:
            raise LLMError(f"structured output failed validation: {exc.error_count()} errors") from exc


def echoable_content(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Make an assistant turn safe to send back after a mid-output refusal fallback.

    Blocks the declined model produced before the last ``fallback`` block are not
    part of the continued turn: drop its thinking and tool calls, keep text and the
    ``fallback`` marker in place. Without a fallback block, content is returned as is.
    """
    last = max((i for i, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
    if last < 0:
        return content
    return [b for i, b in enumerate(content) if i >= last or b.get("type") not in _MODEL_INTERNAL]
