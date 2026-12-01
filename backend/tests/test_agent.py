"""Agent loop, tools, streaming partial JSON and guardrails (no database: in-memory search)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.agent.graph import (
    AGENT_NAME,
    AgentError,
    AnswerDelta,
    AnswerReset,
    Done,
    FinalAnswer,
    ToolCallEvent,
    ToolResultEvent,
    _AnswerStreamer,
    run_agent,
    support_agent,
)
from app.agent.tools import Toolbox
from app.llm.base import TextDelta, TurnResult
from app.llm.mock_provider import MockProvider, heuristic_verdict
from app.schemas import SearchHit, Usage

HIT = SearchHit(
    chunk_id="api-errors-reference#idempotency-keys",
    doc_id="api-errors-reference",
    section="idempotency-keys",
    title="API Errors Reference",
    heading="Idempotency Keys",
    score=0.9,
    vector_similarity=0.82,
    text="Send an Idempotency-Key header on POST requests. Keys are remembered for 24 hours.",
)


class FakeDocs:
    async def get(self, doc_id: str) -> Any:
        return None


def make_toolbox(hits: list[SearchHit] | None = None) -> Toolbox:
    async def search(query: str, mode: str = "hybrid", top_k: int = 5) -> list[SearchHit]:
        return (hits if hits is not None else [HIT])[:top_k]

    return Toolbox(search=search, documents=FakeDocs())  # type: ignore[arg-type]


class ScriptedProvider:
    """Plays back a fixed list of turns; records what it was sent."""

    name = "scripted"
    model = "scripted-1"

    def __init__(self, turns: list[TurnResult], stream_text: bool = True) -> None:
        self.turns = turns
        self.calls: list[list[dict[str, Any]]] = []
        self.stream_text = stream_text

    async def stream_turn(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        output_model: Any,
        max_tokens: int | None = None,
    ):
        self.calls.append([dict(m) for m in messages])
        turn = self.turns[len(self.calls) - 1]
        if self.stream_text:
            text = turn.text()
            for i in range(0, len(text), 7):
                yield TextDelta(text[i : i + 7])
        yield turn

    async def parse(self, **kwargs: Any):  # pragma: no cover - not used here
        raise NotImplementedError


def answer_json(**overrides: Any) -> str:
    body = {
        "answer": "Keys are remembered for 24 hours.",
        "answerable": True,
        "confidence": "high",
        "citations": [
            {
                "chunk_id": HIT.chunk_id,
                "doc_id": HIT.doc_id,
                "section": HIT.section,
                "quote": "Keys are remembered for 24 hours.",
            }
        ],
        "follow_up_questions": [],
    }
    body.update(overrides)
    return json.dumps(body)


def tool_turn(
    name: str = "search_knowledge_base", args: dict[str, Any] | None = None, preamble: str = ""
) -> TurnResult:
    content: list[dict[str, Any]] = [{"type": "text", "text": preamble}] if preamble else []
    content.append({"type": "tool_use", "id": "toolu_1", "name": name, "input": args or {"query": "idempotency"}})
    return TurnResult(content=content, stop_reason="tool_use", usage=Usage(input_tokens=10, output_tokens=5))


def final_turn(text: str) -> TurnResult:
    return TurnResult(
        content=[{"type": "text", "text": text}], stop_reason="end_turn", usage=Usage(input_tokens=20, output_tokens=15)
    )


async def events_of(provider: Any, toolbox: Toolbox | None = None, max_turns: int = 4) -> list[Any]:
    return [
        e
        async for e in run_agent(
            "How long are idempotency keys kept?",
            provider=provider,
            toolbox=toolbox or make_toolbox(),
            max_turns=max_turns,
        )
    ]


async def test_tool_call_then_streamed_structured_answer() -> None:
    provider = ScriptedProvider([tool_turn(), final_turn(answer_json())])
    events = await events_of(provider)
    kinds = [type(e) for e in events]
    assert kinds[:2] == [ToolCallEvent, ToolResultEvent]
    assert kinds[-2:] == [FinalAnswer, Done]
    streamed = "".join(e.text for e in events if isinstance(e, AnswerDelta))
    final = next(e for e in events if isinstance(e, FinalAnswer)).answer
    assert streamed == final.answer == "Keys are remembered for 24 hours."
    run = events[-1].run
    assert run.turns == 2 and run.usage.input_tokens == 30 and run.invalid_citations == []
    # tool results go back as one user message with a matching tool_use_id
    sent = provider.calls[1][-1]
    assert sent["role"] == "user" and sent["content"][0]["tool_use_id"] == "toolu_1"


async def test_hallucinated_citation_is_dropped_and_confidence_lowered() -> None:
    bogus = [{"chunk_id": "made-up#nowhere", "doc_id": "made-up", "section": "nowhere", "quote": "x"}]
    provider = ScriptedProvider([tool_turn(), final_turn(answer_json(citations=bogus))])
    run = (await events_of(provider))[-1].run
    assert run.answer.citations == [] and run.answer.confidence == "low"
    assert run.invalid_citations == ["made-up#nowhere"]


async def test_invalid_json_gets_one_repair_turn() -> None:
    provider = ScriptedProvider([tool_turn(), final_turn('{"answer": "oops"}'), final_turn(answer_json())])
    events = await events_of(provider)
    run = events[-1].run
    assert run.answer is not None and run.schema_repairs == 1 and run.turns == 3
    assert any(isinstance(e, AnswerReset) for e in events)


async def test_invalid_tool_arguments_return_error_result_to_model() -> None:
    provider = ScriptedProvider(
        [
            tool_turn("calculate_sla_credit", {"plan": "platinum", "downtime_minutes": -5}),
            final_turn(answer_json(citations=[], answerable=False)),
        ]
    )
    events = await events_of(provider)
    result = next(e for e in events if isinstance(e, ToolResultEvent))
    assert result.outcome.is_error and "invalid arguments" in result.outcome.summary
    assert provider.calls[1][-1]["content"][0]["is_error"] is True


@pytest.mark.parametrize(("stop_reason", "message"), [("refusal", "declined"), ("max_tokens", "ran out")])
async def test_refusal_and_truncation_stop_without_running_tools(stop_reason: str, message: str) -> None:
    turn = tool_turn()
    turn.stop_reason = stop_reason
    events = await events_of(ScriptedProvider([turn]))
    assert not any(isinstance(e, ToolResultEvent) for e in events)
    assert message in next(e for e in events if isinstance(e, AgentError)).message


async def test_turn_limit_produces_error() -> None:
    events = await events_of(ScriptedProvider([tool_turn(), tool_turn()]), max_turns=2)
    assert "no final answer" in next(e for e in events if isinstance(e, AgentError)).message


async def test_last_tool_turn_nudges_the_model_to_answer() -> None:
    provider = ScriptedProvider([tool_turn(), tool_turn(), final_turn(answer_json())])
    await events_of(provider, max_turns=3)
    assert provider.calls[2][-1]["content"][-1]["type"] == "text"


def test_answer_streamer_handles_split_escapes() -> None:
    streamer = _AnswerStreamer()
    text = json.dumps({"answer": 'He said "24 hours" \\ ok', "answerable": True})
    out = "".join(streamer.feed(text[i : i + 3]) for i in range(0, len(text), 3))
    assert out == 'He said "24 hours" \\ ok'


def test_tool_definitions_are_strict_json_schemas() -> None:
    defs = make_toolbox().definitions()
    assert [d["name"] for d in defs] == ["search_knowledge_base", "get_document", "calculate_sla_credit"]
    for d in defs:
        assert d["strict"] is True and d["input_schema"]["additionalProperties"] is False


async def test_unknown_tool_is_an_error_outcome() -> None:
    outcome = await make_toolbox().execute("rm_rf", {})
    assert outcome.is_error and "unknown tool" in outcome.summary


# ------------------------------------------------------------- mock provider
async def test_mock_provider_answers_from_hits_and_calls_sla_tool() -> None:
    q = "We are on Business and had 90 minutes of downtime in a 30-day month. What SLA credit do we get?"
    events = [e async for e in run_agent(q, provider=MockProvider(), toolbox=make_toolbox())]
    run = events[-1].run
    assert {t.name for t in run.tool_calls} == {"search_knowledge_base", "calculate_sla_credit"}
    assert "10%" in run.answer.answer


async def test_mock_provider_abstains_on_weak_support() -> None:
    weak = HIT.model_copy(update={"vector_similarity": 0.4})
    events = [e async for e in run_agent("Do you rent GPUs?", provider=MockProvider(), toolbox=make_toolbox([weak]))]
    answer = events[-1].run.answer
    assert answer.answerable is False and answer.citations == []


def test_heuristic_judge_rules() -> None:
    assert (
        heuristic_verdict(
            {
                "candidate_answer": "Keys last 24 hours.",
                "reference_answer": "24 hours.",
                "must_include": ["24 hours"],
                "answerable": True,
            }
        )["verdict"]
        == "pass"
    )
    assert (
        heuristic_verdict(
            {
                "candidate_answer": "Keys last 12 hours.",
                "reference_answer": "24 hours.",
                "must_include": ["24 hours"],
                "answerable": True,
            }
        )["verdict"]
        == "fail"
    )
    assert (
        heuristic_verdict(
            {"candidate_answer": "The handbook does not cover GPUs.", "reference_answer": "n/a", "answerable": False}
        )["verdict"]
        == "pass"
    )
    assert (
        heuristic_verdict({"candidate_answer": "Yes, we have A100s.", "reference_answer": "n/a", "answerable": False})[
            "verdict"
        ]
        == "fail"
    )


# ------------------------------------------------------------------ LangGraph
def test_graph_topology() -> None:
    graph = support_agent.get_graph()
    assert support_agent.name == AGENT_NAME
    assert {"agent", "tools", "finalize"} <= set(graph.nodes)
    edges = {(e.source, e.target) for e in graph.edges}
    assert {
        ("__start__", "agent"),
        ("agent", "tools"),
        ("tools", "agent"),
        ("agent", "finalize"),
        ("agent", "agent"),
        ("agent", "__end__"),
        ("finalize", "agent"),
        ("finalize", "__end__"),
    } <= edges


async def test_pause_turn_continues_with_another_model_turn() -> None:
    paused = TurnResult(content=[{"type": "text", "text": ""}], stop_reason="pause_turn")
    provider = ScriptedProvider([tool_turn(), paused, final_turn(answer_json())])
    run = (await events_of(provider))[-1].run
    assert run.answer is not None and run.turns == 3 and len(provider.calls) == 3
