"""Pick the LLM provider from settings."""

from __future__ import annotations

from app.config import Settings, get_settings
from app.llm.base import LLMProvider


def build_provider(kind: str | None = None, model: str | None = None, settings: Settings | None = None) -> LLMProvider:
    s = settings or get_settings()
    kind = kind or s.llm_provider
    if kind == "anthropic":
        from app.llm.anthropic_provider import AnthropicProvider

        return AnthropicProvider(
            model=model or s.llm_model,
            effort=s.llm_effort,
            max_tokens=s.llm_max_tokens,
            refusal_fallback=s.llm_refusal_fallback,
        )
    if kind == "mock":
        from app.llm.mock_provider import MockProvider

        return MockProvider()
    raise ValueError(f"unknown LLM provider {kind!r}")
