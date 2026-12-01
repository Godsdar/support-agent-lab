"""Qdrant through LangChain: collection sync, the three retrieval modes, and the agent on the Qdrant store."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from langchain_core.documents import Document
from qdrant_client import models
from sqlalchemy import select

from app.agent.graph import collect
from app.agent.service import answer_question, build_toolbox
from app.db import Chunk, get_sessionmaker
from app.llm.mock_provider import MockProvider
from app.retrieval.embeddings import HashEmbedder
from app.retrieval.qdrant_store import (
    DENSE_VECTOR,
    SPARSE_VECTOR,
    HashSparseEmbeddings,
    LangChainEmbeddings,
    QdrantIndex,
    get_qdrant_index,
    point_id,
)

# ----------------------------------------------------------------- unit


def test_langchain_embeddings_adapter_matches_the_embedder() -> None:
    embedder = HashEmbedder(64)
    adapter = LangChainEmbeddings(embedder)
    assert adapter.embed_query("refund policy") == embedder.embed_query_sync("refund policy")
    assert adapter.embed_documents(["a b", "c"]) == embedder.embed_documents_sync(["a b", "c"])


def test_point_ids_are_stable_uuids() -> None:
    assert point_id("webhooks#retries") == point_id("webhooks#retries") != point_id("webhooks#signing")


def test_hash_sparse_embeddings_count_terms() -> None:
    vector = HashSparseEmbeddings().embed_query("retry retry webhook")
    assert sorted(vector.values) == [1.0, 2.0] and len(set(vector.indices)) == 2


async def test_hybrid_fuses_with_rrf_and_breaks_ties_by_chunk_id() -> None:
    def doc(chunk_id: str) -> Document:
        meta = {"chunk_id": chunk_id, "doc_id": chunk_id.split("#")[0], "section": "s", "title": "t", "heading": "h"}
        return Document(page_content="", metadata={**meta, "content": chunk_id})

    ranked = {
        # b and c tie on the dense side; the chunk id decides, as in the SQL query
        "vector": [(doc("d#b"), 0.9), (doc("d#c"), 0.9), (doc("d#a"), 0.5)],
        "keyword": [(doc("d#c"), 7.0), (doc("d#z"), 3.0)],
    }

    class FakeIndex(QdrantIndex):
        async def _ranked(self, mode: str, query: str, k: int) -> list[tuple[Document, float]]:  # type: ignore[override]
            return sorted(ranked[mode], key=lambda r: (-r[1], r[0].metadata["chunk_id"]))

    index = FakeIndex(None, "c", HashEmbedder(8), HashSparseEmbeddings(), "hash", rrf_k=60)  # type: ignore[arg-type]
    hits = await index.search("q", mode="hybrid", top_k=3)
    # c: 1/62 + 1/61 (both sides); b: 1/61; z: 1/62 = a: 1/63 is lower
    assert [h.chunk_id for h in hits] == ["d#c", "d#b", "d#z"]
    assert hits[0].score == round(1 / 62 + 1 / 61, 6)
    assert hits[0].vector_similarity == 0.9 and hits[0].keyword_rank == 7.0
    assert hits[2].vector_similarity is None and hits[2].text == "d#z"


# ------------------------------------------------------------ integration


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def index(ingested: None) -> AsyncIterator[QdrantIndex]:
    idx = get_qdrant_index()
    try:
        idx.client.get_collections()
    except Exception as exc:  # connection refused, timeout
        if os.environ.get("REQUIRE_QDRANT") == "1":
            raise
        pytest.skip(f"Qdrant not reachable ({exc}); run `docker compose up -d qdrant`")
    if idx.client.collection_exists(idx.collection):
        idx.client.delete_collection(idx.collection)
    yield idx


@pytest.mark.db
@pytest.mark.qdrant
async def test_sync_creates_named_vectors_and_is_idempotent(index: QdrantIndex) -> None:
    async with get_sessionmaker()() as session:
        first = await index.sync_from_db(session)
        second = await index.sync_from_db(session)
    assert first.points > 0 and first.upserted == first.points and first.deleted == 0
    assert second.upserted == 0 and second.deleted == 0
    info = index.client.get_collection(index.collection)
    assert DENSE_VECTOR in info.config.params.vectors  # type: ignore[operator]
    sparse = info.config.params.sparse_vectors or {}
    assert sparse[SPARSE_VECTOR].modifier == models.Modifier.IDF
    assert index.client.count(index.collection).count == first.points


@pytest.mark.db
@pytest.mark.qdrant
async def test_sync_removes_points_for_deleted_chunks(index: QdrantIndex) -> None:
    async with get_sessionmaker()() as session:
        await index.sync_from_db(session)
        stray = point_id("deleted-doc#gone")
        index.client.upsert(
            index.collection,
            points=[models.PointStruct(id=stray, vector={DENSE_VECTOR: [0.1] * index.embedder.dim}, payload={})],
        )
        result = await index.sync_from_db(session)
    assert result.deleted == 1
    assert index.client.retrieve(index.collection, ids=[stray]) == []


@pytest.mark.db
@pytest.mark.qdrant
@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid"])
async def test_search_modes_return_known_chunks(index: QdrantIndex, mode: str) -> None:
    async with get_sessionmaker()() as session:
        await index.sync_from_db(session)
        known = set((await session.execute(select(Chunk.chunk_id))).scalars())
    hits = await index.search("What does the error code QK-409 mean?", mode=mode, top_k=5)  # type: ignore[arg-type]
    assert 0 < len(hits) <= 5
    assert {h.chunk_id for h in hits} <= known
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    if mode in ("vector", "hybrid"):
        assert hits[0].vector_similarity is not None
    assert hits[0].doc_id == "api-errors-reference"


@pytest.mark.db
@pytest.mark.qdrant
async def test_agent_answers_from_the_qdrant_store(index: QdrantIndex) -> None:
    async with get_sessionmaker()() as session:
        await index.sync_from_db(session)
        assert build_toolbox(session, store="qdrant").store == "qdrant"
        run = await collect(
            answer_question(
                "What does the error code QK-409 mean?",
                session=session,
                provider=MockProvider(min_similarity=0.0),
                store="qdrant",
            )
        )
    assert run.error is None and run.answer is not None
    assert run.tool_calls[0].name == "search_knowledge_base" and "qdrant" in run.tool_calls[0].summary
    assert run.answer.citations and all(c.chunk_id in run.retrieved for c in run.answer.citations)
