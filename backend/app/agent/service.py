"""Wire a request's dependencies (DB session, retriever, provider) into a Toolbox and an agent run."""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import AgentEvent, run_agent
from app.agent.tools import SearchFn, SqlDocumentStore, Toolbox
from app.config import Settings, get_settings
from app.llm.base import LLMProvider
from app.retrieval.embeddings import Embedder, get_embedder
from app.retrieval.search import Retriever
from app.schemas import RetrievalMode, VectorStore


def build_toolbox(
    session: AsyncSession,
    mode: RetrievalMode = "hybrid",
    top_k: int = 10,
    embedder: Embedder | None = None,
    store: VectorStore | None = None,
) -> Toolbox:
    store = store or get_settings().vector_store
    search: SearchFn
    if store == "qdrant":
        from app.retrieval.qdrant_store import get_qdrant_index

        search = get_qdrant_index().search
    else:
        search = Retriever(session, embedder or get_embedder()).search
    # Documents (get_document) always come from PostgreSQL, the source of truth for both stores.
    return Toolbox(search=search, documents=SqlDocumentStore(session), mode=mode, max_top_k=top_k, store=store)


def answer_question(
    question: str,
    *,
    session: AsyncSession,
    provider: LLMProvider,
    mode: RetrievalMode = "hybrid",
    top_k: int = 5,
    store: VectorStore | None = None,
    settings: Settings | None = None,
) -> AsyncIterator[AgentEvent]:
    s = settings or get_settings()
    toolbox = build_toolbox(session, mode=mode, top_k=max(top_k, 1), store=store)
    return run_agent(
        question, provider=provider, toolbox=toolbox, max_turns=s.llm_max_turns, max_tokens=s.llm_max_tokens
    )
