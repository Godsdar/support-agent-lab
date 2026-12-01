"""HTTP API: auth, chat (JSON and SSE), documents, eval report, admin ingest."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sse_starlette import EventSourceResponse

from app.agent.graph import (
    AgentError,
    AnswerDelta,
    AnswerReset,
    Done,
    FinalAnswer,
    ToolCallEvent,
    ToolResultEvent,
    collect,
)
from app.agent.service import answer_question
from app.auth import AdminDep, PrincipalDep, SessionDep, authenticate, create_access_token
from app.config import get_settings
from app.db import Document, get_sessionmaker
from app.ingest.markdown import parse_document
from app.ingest.pipeline import ingest_corpus
from app.llm.base import LLMProvider
from app.retrieval.embeddings import get_embedder
from app.schemas import (
    ChatRequest,
    ChatResponse,
    DocumentOut,
    DocumentSummary,
    IngestResult,
    SectionOut,
    TokenResponse,
    UserOut,
)

router = APIRouter()


def get_provider(request: Request) -> LLMProvider:
    return request.app.state.provider


ProviderDep = Annotated[LLMProvider, Depends(get_provider)]


# --------------------------------------------------------------------- auth
@router.post("/auth/token", response_model=TokenResponse, tags=["auth"])
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], session: SessionDep) -> TokenResponse:
    user = await authenticate(session, form.username, form.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, ttl = create_access_token(user.email, user.role)  # type: ignore[arg-type]
    return TokenResponse(access_token=token, expires_in=ttl)


@router.get("/auth/me", response_model=UserOut, tags=["auth"])
async def me(principal: PrincipalDep) -> UserOut:
    return UserOut(email=principal.email, role=principal.role)


# --------------------------------------------------------------------- chat
@router.post("/chat", response_model=ChatResponse, tags=["chat"])
async def chat(body: ChatRequest, principal: PrincipalDep, provider: ProviderDep, session: SessionDep) -> ChatResponse:
    run = await collect(
        answer_question(
            body.question, session=session, provider=provider, mode=body.mode, top_k=body.top_k, store=body.store
        )
    )
    if run.answer is None:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=run.error or "no answer")
    return ChatResponse(
        answer=run.answer,
        tool_calls=run.tool_calls,
        trace_id=run.trace_id,
        provider=run.provider,
        model=run.model,
        latency_ms=run.latency_ms,
        usage=run.usage,
        turns=run.turns,
    )


@router.post("/chat/stream", tags=["chat"], response_class=EventSourceResponse)
async def chat_stream(body: ChatRequest, principal: PrincipalDep, provider: ProviderDep) -> EventSourceResponse:
    """Server-Sent Events: tool_call, tool_result, answer_delta, answer_reset, answer, done, error."""

    async def events() -> AsyncIterator[dict[str, str]]:
        # The session lives inside the generator so it stays open for the whole stream.
        async with get_sessionmaker()() as session:
            stream = answer_question(
                body.question, session=session, provider=provider, mode=body.mode, top_k=body.top_k, store=body.store
            )
            async for event in stream:
                for name, data in _to_sse(event):
                    yield {"event": name, "data": json.dumps(data)}

    return EventSourceResponse(events(), headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"})


def _to_sse(event: Any) -> list[tuple[str, dict[str, Any]]]:
    match event:
        case ToolCallEvent(id=id_, name=name, input=input_):
            return [("tool_call", {"id": id_, "name": name, "input": input_})]
        case ToolResultEvent(id=id_, name=name, outcome=outcome):
            hits = None
            if outcome.hits is not None:
                hits = [
                    {
                        "chunk_id": h.chunk_id,
                        "doc_id": h.doc_id,
                        "section": h.section,
                        "title": h.title,
                        "score": h.score,
                        "snippet": h.snippet,
                    }
                    for h in outcome.hits
                ]
            return [
                (
                    "tool_result",
                    {"id": id_, "name": name, "is_error": outcome.is_error, "summary": outcome.summary, "hits": hits},
                )
            ]
        case AnswerDelta(text=text):
            return [("answer_delta", {"text": text})]
        case AnswerReset():
            return [("answer_reset", {})]
        case FinalAnswer(answer=answer):
            return [("answer", answer.model_dump())]
        case AgentError(message=message):
            return [("error", {"message": message})]
        case Done(run=run):
            return [
                (
                    "done",
                    {
                        "trace_id": run.trace_id,
                        "provider": run.provider,
                        "model": run.model,
                        "latency_ms": run.latency_ms,
                        "usage": run.usage.model_dump(),
                        "turns": run.turns,
                    },
                )
            ]
    return []


# ---------------------------------------------------------------- documents
@router.get("/documents", response_model=list[DocumentSummary], tags=["documents"])
async def list_documents(principal: PrincipalDep, session: SessionDep) -> list[DocumentSummary]:
    docs = (await session.execute(select(Document).order_by(Document.category, Document.title))).scalars()
    out = []
    for doc in docs:
        parsed = parse_document(doc.markdown, fallback_id=doc.doc_id)
        out.append(
            DocumentSummary(
                doc_id=doc.doc_id,
                title=doc.title,
                category=doc.category,
                sections=[SectionOut(anchor=s.anchor, heading=s.heading) for s in parsed.sections],
            )
        )
    return out


@router.get("/documents/{doc_id}", response_model=DocumentOut, tags=["documents"])
async def get_document(doc_id: str, principal: PrincipalDep, session: SessionDep) -> DocumentOut:
    doc = await session.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="document not found")
    return DocumentOut(doc_id=doc.doc_id, title=doc.title, category=doc.category, markdown=doc.markdown)


# -------------------------------------------------------------------- evals
@router.get("/evals/latest", tags=["evals"])
async def latest_eval(principal: PrincipalDep) -> JSONResponse:
    path = get_settings().eval_reports_dir / "latest.json"
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no eval report yet; run `make eval`")
    return JSONResponse(json.loads(path.read_text()))


# -------------------------------------------------------------------- admin
@router.post("/admin/ingest", response_model=IngestResult, tags=["admin"])
async def reingest(admin: AdminDep, session: SessionDep, force: bool = False) -> IngestResult:
    settings = get_settings()
    result = await ingest_corpus(session, settings.kb_dir, get_embedder(), force=force)
    if settings.vector_store == "qdrant" or settings.qdrant_sync:
        from app.retrieval.qdrant_store import get_qdrant_index

        await get_qdrant_index(settings).sync_from_db(session)
    return result
