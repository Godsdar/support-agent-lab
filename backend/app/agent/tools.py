"""The tools the LLM can call. One implementation serves the agent graph and the MCP server.

Each tool has a Pydantic argument model. The JSON schema sent to the model is
generated from it, and the model's arguments are validated against it before
anything runs; invalid arguments go back to the model as an ``is_error`` result.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from anthropic.lib._parse._transform import transform_schema
from opentelemetry.trace import Status, StatusCode
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.sla import Plan, calculate_sla_credit
from app.db import Document
from app.ingest.markdown import parse_document
from app.schemas import RetrievalMode, SearchHit
from app.tracing import tracer


# ------------------------------------------------------------------ arguments
class SearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=2, max_length=500, description="search query; rephrase the question into keywords")
    top_k: int = Field(default=5, ge=1, le=10, description="number of chunks to return (1-10)")


class GetDocumentArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_id: str = Field(description="doc_id from a search hit, e.g. 'webhooks'")
    section: str | None = Field(
        default=None, description="section anchor from a search hit; omit to get the document outline"
    )


class SlaCreditArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: Plan = Field(description="the customer's plan")
    downtime_minutes: float = Field(ge=0, description="minutes of qualifying downtime in the month")
    days_in_month: int = Field(default=30, ge=28, le=31, description="number of days in the affected month")
    monthly_fee_usd: float | None = Field(
        default=None, ge=0, description="monthly fee, if known, to get a dollar amount"
    )


# -------------------------------------------------------------------- results
@dataclass
class ToolOutcome:
    content: str  # what the model sees (JSON text)
    summary: str  # one line for humans (UI, logs)
    is_error: bool = False
    hits: list[SearchHit] | None = None
    data: dict[str, Any] = field(default_factory=dict)


class DocumentStore(Protocol):
    async def get(self, doc_id: str) -> Document | None: ...


class SqlDocumentStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, doc_id: str) -> Document | None:
        return (await self.session.execute(select(Document).where(Document.doc_id == doc_id))).scalar_one_or_none()


class SearchFn(Protocol):
    def __call__(self, query: str, mode: RetrievalMode = ..., top_k: int = ...) -> Awaitable[list[SearchHit]]: ...


@dataclass
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[Any], Awaitable[ToolOutcome]]

    def anthropic_definition(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": transform_schema(self.args_model),
            "strict": True,
        }


DESCRIPTIONS = {
    "search_knowledge_base": (
        "Search the Quokka Cloud customer handbook (hybrid semantic + keyword search). Returns chunks with "
        "chunk_id, doc_id, section, title, heading and text. Use it before answering any product, billing, "
        "policy or API question; search again with different words if the first results miss."
    ),
    "get_document": (
        "Fetch the full text of one handbook section (doc_id + section anchor from a search hit), or the outline "
        "of a whole document when section is omitted. Use it when a search snippet is not enough."
    ),
    "calculate_sla_credit": (
        "Compute uptime and the SLA service credit for a plan from downtime minutes. Always use this for credit "
        "or uptime arithmetic instead of calculating yourself."
    ),
}


class Toolbox:
    """Tools bound to one request's retrieval settings."""

    def __init__(
        self,
        search: SearchFn,
        documents: DocumentStore,
        mode: RetrievalMode = "hybrid",
        max_top_k: int = 10,
        store: str = "pgvector",
    ) -> None:
        self._search = search
        self._documents = documents
        self.mode = mode
        self.store = store
        self.max_top_k = max_top_k
        self.specs: dict[str, ToolSpec] = {
            s.name: s
            for s in (
                ToolSpec("search_knowledge_base", DESCRIPTIONS["search_knowledge_base"], SearchArgs, self.search),
                ToolSpec("get_document", DESCRIPTIONS["get_document"], GetDocumentArgs, self.get_document),
                ToolSpec("calculate_sla_credit", DESCRIPTIONS["calculate_sla_credit"], SlaCreditArgs, self.sla_credit),
            )
        }

    def definitions(self) -> list[dict[str, Any]]:
        return [spec.anthropic_definition() for spec in self.specs.values()]

    async def execute(self, name: str, raw_input: Any) -> ToolOutcome:
        with tracer.start_as_current_span(f"execute_tool {name}") as span:
            span.set_attribute("gen_ai.operation.name", "execute_tool")
            span.set_attribute("gen_ai.tool.name", name)
            spec = self.specs.get(name)
            if spec is None:
                outcome = _error(f"unknown tool {name!r}; available: {', '.join(self.specs)}")
            else:
                try:
                    args = spec.args_model.model_validate(raw_input)
                except ValidationError as exc:
                    outcome = _error(f"invalid arguments for {name}: {exc.errors(include_url=False)}")
                else:
                    try:
                        outcome = await spec.handler(args)
                    except ValueError as exc:  # domain errors the model can recover from
                        outcome = _error(str(exc))
            if outcome.is_error:
                span.set_status(Status(StatusCode.ERROR, outcome.summary))
            span.set_attribute("tool.summary", outcome.summary)
            return outcome

    # ----------------------------------------------------------------- tools
    async def search(self, args: SearchArgs) -> ToolOutcome:
        top_k = min(args.top_k, self.max_top_k)
        hits = await self._search(args.query, mode=self.mode, top_k=top_k)
        payload = [
            {
                "chunk_id": h.chunk_id,
                "doc_id": h.doc_id,
                "section": h.section,
                "title": h.title,
                "heading": h.heading,
                "score": h.score,
                "similarity": h.vector_similarity,
                "text": h.text,
            }
            for h in hits
        ]
        summary = f"{len(hits)} hits for {args.query!r} ({self.store}, {self.mode})"
        return ToolOutcome(content=json.dumps({"results": payload}), summary=summary, hits=hits)

    async def get_document(self, args: GetDocumentArgs) -> ToolOutcome:
        doc = await self._documents.get(args.doc_id)
        if doc is None:
            return _error(f"no document with doc_id {args.doc_id!r}")
        parsed = parse_document(doc.markdown, fallback_id=doc.doc_id)
        if args.section is None:
            outline = [{"section": s.anchor, "heading": s.heading} for s in parsed.sections]
            body = {"doc_id": doc.doc_id, "title": doc.title, "intro": parsed.intro, "sections": outline}
            return ToolOutcome(content=json.dumps(body), summary=f"outline of {doc.doc_id}")
        section = next((s for s in parsed.sections if s.anchor == args.section), None)
        if section is None:
            anchors = ", ".join(s.anchor for s in parsed.sections)
            return _error(f"{args.doc_id} has no section {args.section!r}; sections: {anchors}")
        body = {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "section": section.anchor,
            "heading": section.heading,
            "text": section.text,
        }
        return ToolOutcome(content=json.dumps(body), summary=f"read {doc.doc_id}#{section.anchor}")

    async def sla_credit(self, args: SlaCreditArgs) -> ToolOutcome:
        result = calculate_sla_credit(args.plan, args.downtime_minutes, args.days_in_month, args.monthly_fee_usd)
        return ToolOutcome(content=result.model_dump_json(), summary=result.explanation, data=result.model_dump())


def _error(message: str) -> ToolOutcome:
    return ToolOutcome(content=json.dumps({"error": message}), summary=message, is_error=True)
