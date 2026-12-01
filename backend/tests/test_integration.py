"""Integration tests against PostgreSQL + pgvector: retrieval, HTTP API (JSON and SSE), MCP, tracing."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from mcp import Client
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.agent.graph import collect
from app.agent.service import answer_question
from app.auth import create_access_token
from app.config import get_settings
from app.db import get_sessionmaker
from app.llm.mock_provider import MockProvider
from app.main import create_app
from app.mcp_server import JwtTokenVerifier, build_server
from app.retrieval.embeddings import get_embedder
from app.retrieval.search import Retriever
from app.tracing import configure_tracing

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("ingested")]


def mock() -> MockProvider:
    # Tests use the hash embedder, whose cosine scale differs from bge-small; turn off the
    # mock's similarity-based abstention so it always answers from the hits.
    return MockProvider(min_similarity=0.0)


@pytest_asyncio.fixture(loop_scope="session")
async def client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(provider=mock())
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


async def login(client: httpx.AsyncClient, admin: bool = False) -> dict[str, str]:
    s = get_settings()
    email, password = (
        (s.demo_admin_email, s.demo_admin_password) if admin else (s.demo_user_email, s.demo_user_password)
    )
    r = await client.post("/auth/token", data={"username": email, "password": password.get_secret_value()})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for frame in body.replace("\r\n", "\n").split("\n\n"):
        name = data = None
        for line in frame.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = line[5:].strip()
        if name and data is not None:
            events.append((name, json.loads(data)))
    return events


# ---------------------------------------------------------------- retrieval
@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid"])
async def test_search_modes_return_ranked_hits(mode: str) -> None:
    async with get_sessionmaker()() as session:
        hits = await Retriever(session, get_embedder()).search("What does error QK-409 mean?", mode=mode, top_k=4)
    assert 1 <= len(hits) <= 4
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    if mode != "vector":  # exact-token lookups are the keyword side's job
        assert hits[0].doc_id == "api-errors-reference"


async def test_hybrid_fuses_both_rankings() -> None:
    async with get_sessionmaker()() as session:
        hits = await Retriever(session, get_embedder()).search("webhook signature header", mode="hybrid", top_k=5)
    assert any(h.vector_similarity is not None and h.keyword_rank is not None for h in hits)


async def test_agent_end_to_end_with_mock_provider() -> None:
    async with get_sessionmaker()() as session:
        run = await collect(answer_question("What does the error code QK-409 mean?", session=session, provider=mock()))
    assert run.answer is not None and run.answer.answerable
    assert run.answer.citations and all(c.chunk_id in run.retrieved for c in run.answer.citations)


# ---------------------------------------------------------------------- API
async def test_login_rejects_bad_password(client: httpx.AsyncClient) -> None:
    r = await client.post("/auth/token", data={"username": "demo@quokka.example", "password": "wrong"})
    assert r.status_code == 401


async def test_endpoints_require_a_token(client: httpx.AsyncClient) -> None:
    assert (await client.post("/chat", json={"question": "hello there"})).status_code == 401
    assert (await client.get("/documents", headers={"Authorization": "Bearer not-a-jwt"})).status_code == 401


async def test_me_and_documents(client: httpx.AsyncClient) -> None:
    headers = await login(client)
    assert (await client.get("/auth/me", headers=headers)).json() == {"email": "demo@quokka.example", "role": "user"}
    docs = (await client.get("/documents", headers=headers)).json()
    assert len(docs) == 20 and all(d["sections"] for d in docs)
    doc = await client.get("/documents/webhooks", headers=headers)
    assert doc.status_code == 200 and "Quokka-Signature" in doc.json()["markdown"]
    assert (await client.get("/documents/nope", headers=headers)).status_code == 404


async def test_chat_json(client: httpx.AsyncClient) -> None:
    headers = await login(client)
    r = await client.post("/chat", headers=headers, json={"question": "How long are idempotency keys remembered?"})
    body = r.json()
    assert r.status_code == 200 and body["answer"]["answerable"] is True
    assert body["tool_calls"][0]["name"] == "search_knowledge_base" and body["provider"] == "mock"


async def test_chat_stream_emits_ordered_sse_events(client: httpx.AsyncClient) -> None:
    headers = await login(client)
    r = await client.post(
        "/chat/stream",
        headers=headers,
        json={"question": "Which header carries the webhook signature?", "mode": "keyword"},
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    names = [n for n, _ in events]
    assert names[0] == "tool_call" and names[1] == "tool_result" and names[-2:] == ["answer", "done"]
    assert "answer_delta" in names
    streamed = "".join(d["text"] for n, d in events if n == "answer_delta")
    final = next(d for n, d in events if n == "answer")
    assert streamed == final["answer"]
    hits = next(d for n, d in events if n == "tool_result")["hits"]
    assert hits and {"chunk_id", "doc_id", "section", "title", "score", "snippet"} <= set(hits[0])


async def test_chat_validates_input(client: httpx.AsyncClient) -> None:
    headers = await login(client)
    assert (await client.post("/chat", headers=headers, json={"question": "hi", "top_k": 99})).status_code == 422


async def test_admin_ingest_requires_admin_role(client: httpx.AsyncClient) -> None:
    assert (await client.post("/admin/ingest", headers=await login(client))).status_code == 403
    r = await client.post("/admin/ingest", headers=await login(client, admin=True))
    assert r.status_code == 200 and r.json()["documents"] == 20


# ---------------------------------------------------------------------- MCP
async def test_mcp_server_exposes_the_same_tools() -> None:
    async with Client(build_server()) as mcp:
        tools = {t.name: t for t in (await mcp.list_tools()).tools}
        assert set(tools) == {"search_knowledge_base", "get_document", "calculate_sla_credit"}
        search = await mcp.call_tool("search_knowledge_base", {"query": "QK-409 idempotency", "mode": "keyword"})
        assert not search.is_error
        assert search.structured_content["results"][0]["doc_id"] == "api-errors-reference"
        credit = await mcp.call_tool("calculate_sla_credit", {"plan": "business", "downtime_minutes": 90})
        assert credit.structured_content["credit_percent"] == 10
        missing = await mcp.call_tool("get_document", {"doc_id": "does-not-exist"})
        assert missing.is_error


async def test_mcp_http_token_verifier() -> None:
    token, _ = create_access_token("demo@quokka.example", "user")
    verified = await JwtTokenVerifier().verify_token(token)
    assert verified is not None and verified.subject == "demo@quokka.example" and "kb:read" in verified.scopes
    assert await JwtTokenVerifier().verify_token("garbage") is None


# ------------------------------------------------------------------ tracing
async def test_agent_emits_genai_spans() -> None:
    exporter = InMemorySpanExporter()
    if configure_tracing(get_settings(), exporter=exporter) is None:
        pytest.skip("a tracer provider was already configured in this process")
    async with get_sessionmaker()() as session:
        await collect(answer_question("What does QK-409 mean?", session=session, provider=mock()))
    spans = {s.name: s for s in exporter.get_finished_spans()}
    assert {"agent.run", "chat mock-extractive-v1", "execute_tool search_knowledge_base", "retrieval.search"} <= set(
        spans
    )
    chat = spans["chat mock-extractive-v1"]
    assert chat.attributes["gen_ai.operation.name"] == "chat"
    assert chat.attributes["gen_ai.usage.input_tokens"] > 0
    tool = spans["execute_tool search_knowledge_base"]
    assert tool.parent.span_id == spans["agent.run"].context.span_id
