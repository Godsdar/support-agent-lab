"""The support agent as a LangGraph state graph, with streamed structured output.

    START -> agent --tool_use--> tools -> agent
                   --text------> finalize --schema error (one repair)--> agent
                                          --valid answer--> END
                   --refusal / max_tokens / turn limit--> END (error)

``agent`` runs one model turn through the provider-neutral ``LLMProvider``
(Claude or the offline mock). While the final turn streams, the partial JSON is
parsed incrementally (jiter) so the ``answer`` field can be shown token by
token. ``tools`` runs every requested tool concurrently and sends the results
back in one user message. ``finalize`` validates the JSON with Pydantic, asks
for one repair when it does not match the schema, and drops citations that
point at chunks no tool returned.

Nodes push UI events (tool calls, answer deltas) through LangGraph's custom
stream; ``run_agent`` turns the graph stream into the ``AgentEvent`` stream that
the API, the SSE endpoint and the eval harness consume.
"""

from __future__ import annotations

import asyncio
import json
import operator
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict, cast

import jiter
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from opentelemetry.trace import Status, StatusCode
from pydantic import ValidationError

from app.agent.prompts import FINAL_TURN_NUDGE, REPAIR_PROMPT, SYSTEM_PROMPT
from app.agent.tools import Toolbox, ToolOutcome
from app.llm.base import LLMError, LLMProvider, TextDelta, TurnResult
from app.schemas import Answer, SearchHit, ToolCallRecord, Usage
from app.tracing import current_trace_id, tracer

AGENT_NAME = "support-agent"


# ------------------------------------------------------------------- events
@dataclass(frozen=True)
class ToolCallEvent:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class ToolResultEvent:
    id: str
    name: str
    outcome: ToolOutcome


@dataclass(frozen=True)
class AnswerDelta:
    text: str


@dataclass(frozen=True)
class AnswerReset:
    pass


@dataclass
class AgentRun:
    question: str
    answer: Answer | None = None
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    retrieved: dict[str, SearchHit] = field(default_factory=dict)
    invalid_citations: list[str] = field(default_factory=list)
    schema_repairs: int = 0
    usage: Usage = field(default_factory=Usage)
    turns: int = 0
    latency_ms: float = 0.0
    trace_id: str = ""
    provider: str = ""
    model: str = ""
    error: str | None = None


@dataclass(frozen=True)
class FinalAnswer:
    answer: Answer


@dataclass(frozen=True)
class AgentError:
    message: str


@dataclass(frozen=True)
class Done:
    run: AgentRun


AgentEvent = ToolCallEvent | ToolResultEvent | AnswerDelta | AnswerReset | FinalAnswer | AgentError | Done


class _AnswerStreamer:
    """Turns streamed JSON fragments into deltas of the top-level ``answer`` string."""

    def __init__(self) -> None:
        self.buffer = ""
        self.emitted = 0

    def feed(self, fragment: str) -> str:
        self.buffer += fragment
        try:
            partial = jiter.from_json(self.buffer.encode(), partial_mode="trailing-strings")
        except ValueError:
            return ""  # e.g. the fragment ended inside an escape sequence; the next one completes it
        text = partial.get("answer") if isinstance(partial, dict) else None
        if not isinstance(text, str) or len(text) <= self.emitted:
            return ""
        delta, self.emitted = text[self.emitted :], len(text)
        return delta


# -------------------------------------------------------------------- state
@dataclass(frozen=True)
class AgentContext:
    """Per-run dependencies, passed as LangGraph runtime context rather than stored in the state."""

    provider: LLMProvider
    toolbox: Toolbox
    tools: list[dict[str, Any]]
    max_turns: int = 4
    max_tokens: int | None = None


def _first_hit_wins(left: dict[str, SearchHit], right: dict[str, SearchHit]) -> dict[str, SearchHit]:
    return {**right, **left}


def _sum_usage(left: Usage, right: Usage) -> Usage:
    return Usage(
        input_tokens=left.input_tokens + right.input_tokens, output_tokens=left.output_tokens + right.output_tokens
    )


class AgentState(TypedDict):
    question: str
    messages: Annotated[list[dict[str, Any]], operator.add]  # Anthropic Messages API shape
    turns: int
    last_turn: TurnResult | None
    streamed_answer: bool  # the last model turn already showed answer text to the user
    schema_repairs: int
    tool_calls: Annotated[list[ToolCallRecord], operator.add]
    retrieved: Annotated[dict[str, SearchHit], _first_hit_wins]
    usage: Annotated[Usage, _sum_usage]
    model: str
    answer: Answer | None
    invalid_citations: list[str]
    error: str | None


# -------------------------------------------------------------------- nodes
async def call_model(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx = runtime.context
    if state["turns"] >= ctx.max_turns:
        return {"error": f"no final answer after {ctx.max_turns} turns"}
    turn = state["turns"] + 1
    streamer = _AnswerStreamer()
    result: TurnResult | None = None
    with tracer.start_as_current_span(f"chat {ctx.provider.model}") as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.provider.name", ctx.provider.name)
        span.set_attribute("gen_ai.request.model", ctx.provider.model)
        span.set_attribute("agent.turn", turn)
        try:
            async for event in ctx.provider.stream_turn(
                system=SYSTEM_PROMPT,
                messages=state["messages"],
                tools=ctx.tools,
                output_model=Answer,
                max_tokens=ctx.max_tokens,
            ):
                if isinstance(event, TextDelta):
                    delta = streamer.feed(event.text)
                    if delta:
                        runtime.stream_writer(AnswerDelta(delta))
                else:
                    result = event
        except LLMError as exc:
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            return {"turns": turn, "error": str(exc)}
        assert result is not None, "provider ended a turn without a TurnResult"
        model = result.model or state["model"]
        span.set_attribute("gen_ai.response.model", model)
        span.set_attribute("gen_ai.response.finish_reasons", [result.stop_reason])
        span.set_attribute("gen_ai.usage.input_tokens", result.usage.input_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", result.usage.output_tokens)

    update: dict[str, Any] = {
        "turns": turn,
        "messages": [{"role": "assistant", "content": result.content}],
        "last_turn": result,
        "streamed_answer": streamer.emitted > 0,
        "usage": result.usage,
        "model": model,
    }
    if result.stop_reason == "refusal":
        update["error"] = "the model declined to answer this request"
    elif result.stop_reason == "max_tokens":
        update["error"] = "the model ran out of output tokens before finishing"
    return update


def route_after_model(state: AgentState) -> str:
    last = state["last_turn"]
    if state["error"] is not None or last is None:
        return END
    if last.stop_reason == "pause_turn":
        return "agent"
    return "tools" if last.tool_uses() else "finalize"


async def run_tools(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx, write = runtime.context, runtime.stream_writer
    assert state["last_turn"] is not None
    tool_uses = state["last_turn"].tool_uses()
    if state["streamed_answer"]:
        write(AnswerReset())  # text streamed before the tool call was a preamble, not the answer
    for use in tool_uses:
        write(ToolCallEvent(use["id"], use["name"], use.get("input") or {}))
    outcomes = await asyncio.gather(*(ctx.toolbox.execute(u["name"], u.get("input")) for u in tool_uses))

    records: list[ToolCallRecord] = []
    retrieved: dict[str, SearchHit] = {}
    results: list[dict[str, Any]] = []
    for use, outcome in zip(tool_uses, outcomes, strict=True):
        records.append(
            ToolCallRecord(
                id=use["id"],
                name=use["name"],
                input=use.get("input") or {},
                is_error=outcome.is_error,
                summary=outcome.summary,
            )
        )
        for hit in outcome.hits or []:
            retrieved.setdefault(hit.chunk_id, hit)
        results.append(
            {"type": "tool_result", "tool_use_id": use["id"], "content": outcome.content, "is_error": outcome.is_error}
        )
        write(ToolResultEvent(use["id"], use["name"], outcome))
    if state["turns"] == ctx.max_turns - 1:
        results.append({"type": "text", "text": FINAL_TURN_NUDGE})
    return {"messages": [{"role": "user", "content": results}], "tool_calls": records, "retrieved": retrieved}


async def finalize(state: AgentState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    ctx, write = runtime.context, runtime.stream_writer
    assert state["last_turn"] is not None
    try:
        answer = Answer.model_validate_json(state["last_turn"].text())
    except ValidationError as exc:
        repairs = state["schema_repairs"] + 1
        if repairs > 1 or state["turns"] >= ctx.max_turns:
            return {"schema_repairs": repairs, "error": "the model's answer did not match the response schema"}
        if state["streamed_answer"]:
            write(AnswerReset())
        repair = {"role": "user", "content": REPAIR_PROMPT.format(error=f"{exc.error_count()} errors")}
        return {"schema_repairs": repairs, "messages": [repair]}
    answer, invalid = _guard_citations(answer, state["retrieved"])
    write(FinalAnswer(answer))
    return {"answer": answer, "invalid_citations": invalid}


def route_after_finalize(state: AgentState) -> str:
    return END if state["answer"] is not None or state["error"] is not None else "agent"


def _guard_citations(answer: Answer, retrieved: dict[str, SearchHit]) -> tuple[Answer, list[str]]:
    """Drop citations that point at chunks the tools never returned (hallucinated sources)."""
    valid = [c for c in answer.citations if c.chunk_id in retrieved]
    invalid = [c.chunk_id for c in answer.citations if c.chunk_id not in retrieved]
    if not invalid:
        return answer, []
    confidence = "low" if answer.answerable and not valid else answer.confidence
    return answer.model_copy(update={"citations": valid, "confidence": confidence}), invalid


def build_graph() -> CompiledStateGraph[AgentState, AgentContext, AgentState, AgentState]:
    graph = StateGraph(AgentState, context_schema=AgentContext)
    graph.add_node("agent", call_model)
    graph.add_node("tools", run_tools)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route_after_model, ["agent", "tools", "finalize", END])
    graph.add_edge("tools", "agent")
    graph.add_conditional_edges("finalize", route_after_finalize, ["agent", END])
    return graph.compile(name=AGENT_NAME)


support_agent = build_graph()


# ---------------------------------------------------------------------- run
async def run_agent(
    question: str,
    *,
    provider: LLMProvider,
    toolbox: Toolbox,
    max_turns: int = 4,
    max_tokens: int | None = None,
) -> AsyncIterator[AgentEvent]:
    """Run the graph for one question and stream ``AgentEvent``s, ending with ``Done``."""
    started = time.perf_counter()
    context = AgentContext(
        provider=provider, toolbox=toolbox, tools=toolbox.definitions(), max_turns=max_turns, max_tokens=max_tokens
    )
    state: AgentState = {
        "question": question,
        "messages": [{"role": "user", "content": question}],
        "turns": 0,
        "last_turn": None,
        "streamed_answer": False,
        "schema_repairs": 0,
        "tool_calls": [],
        "retrieved": {},
        "usage": Usage(),
        "model": provider.model,
        "answer": None,
        "invalid_citations": [],
        "error": None,
    }
    final: dict[str, Any] = dict(state)
    with tracer.start_as_current_span("agent.run") as span:
        span.set_attribute("gen_ai.operation.name", "invoke_agent")
        span.set_attribute("gen_ai.agent.name", AGENT_NAME)
        span.set_attribute("gen_ai.provider.name", provider.name)
        span.set_attribute("gen_ai.request.model", provider.model)
        span.set_attribute("retrieval.mode", toolbox.mode)
        span.set_attribute("retrieval.store", toolbox.store)
        span.set_attribute("langfuse.observation.input", question)
        trace_id = current_trace_id()
        # A turn is at most three graph steps (agent, then tools or finalize). call_model enforces the turn
        # limit; the recursion limit is only a backstop.
        config: RunnableConfig = {"recursion_limit": 3 * max_turns + 5}
        try:
            async for mode, chunk in support_agent.astream(
                state, config=config, context=context, stream_mode=["custom", "values"]
            ):
                if mode == "custom":
                    yield cast(AgentEvent, chunk)
                else:
                    final = cast(dict[str, Any], chunk)
        except LLMError as exc:  # raised outside a model turn, e.g. by a tool's dependency
            final["error"] = str(exc)
        run = AgentRun(
            question=question,
            answer=final["answer"],
            tool_calls=final["tool_calls"],
            retrieved=final["retrieved"],
            invalid_citations=final["invalid_citations"],
            schema_repairs=final["schema_repairs"],
            usage=final["usage"],
            turns=final["turns"],
            trace_id=trace_id,
            provider=provider.name,
            model=final["model"],
            error=final["error"],
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        if run.error is not None:
            span.set_status(Status(StatusCode.ERROR, run.error))
            yield AgentError(run.error)
        elif run.answer is not None:
            span.set_attribute("langfuse.observation.output", json.dumps(run.answer.model_dump()))
        span.set_attribute("agent.turns", run.turns)
        span.set_attribute("agent.tool_calls", len(run.tool_calls))
        span.set_attribute("gen_ai.usage.input_tokens", run.usage.input_tokens)
        span.set_attribute("gen_ai.usage.output_tokens", run.usage.output_tokens)
        span.set_attribute("agent.invalid_citations", len(run.invalid_citations))
    yield Done(run)


async def collect(events: AsyncIterator[AgentEvent]) -> AgentRun:
    """Drain the event stream and return the finished run (non-streaming callers, evals)."""
    run: AgentRun | None = None
    async for event in events:
        if isinstance(event, Done):
            run = event.run
    assert run is not None
    return run
