"""Provider-neutral LLM interface.

Messages and content blocks use the Anthropic Messages API shape (plain dicts),
which is the canonical format inside this service. The agent graph talks only to
this protocol, so a provider can be swapped (or mocked) without touching it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from app.schemas import Usage

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass
class TurnResult:
    content: list[dict[str, Any]]
    stop_reason: str
    usage: Usage = field(default_factory=Usage)
    model: str = ""

    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]

    def text(self) -> str:
        return "".join(b.get("text", "") for b in self.content if b.get("type") == "text")


ProviderEvent = TextDelta | TurnResult


class LLMError(RuntimeError):
    """A provider failure the API should report to the client (not a bug)."""


class LLMProvider(Protocol):
    name: str
    model: str

    def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        output_model: type[BaseModel] | None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ProviderEvent]:
        """Run one model turn. Yields ``TextDelta``s as text streams, then exactly one ``TurnResult``."""
        ...

    async def parse(
        self, *, system: str, messages: list[dict[str, Any]], output_model: type[T], max_tokens: int | None = None
    ) -> tuple[T, Usage]:
        """One non-streaming call whose output is validated into ``output_model``."""
        ...
