"""Second vector store: Qdrant, used through LangChain (``langchain-qdrant``).

PostgreSQL stays the source of truth for documents and chunks; the Qdrant
collection is a search index synced from it (``QdrantIndex.sync_from_db``).
Each chunk is one point with two named vectors:

* ``dense``: the same bge-small embeddings as pgvector (cosine), produced by our
  embedder behind LangChain's ``Embeddings`` interface;
* ``bm25``: sparse BM25 term weights (fastembed ``Qdrant/bm25``); the collection
  sets Qdrant's IDF modifier, so the server completes the BM25 formula.

Searches go through LangChain's ``QdrantVectorStore``: ``vector`` uses
``RetrievalMode.DENSE``, ``keyword`` uses ``RetrievalMode.SPARSE`` (BM25), and
``hybrid`` runs both and fuses them with Reciprocal Rank Fusion in
``QdrantIndex._hybrid`` (why not on the server: see its docstring). Results come
back as the same ``SearchHit`` objects as the pgvector retriever, so the agent's
tools, the MCP server and the evals work with either store.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_qdrant import FastEmbedSparse, QdrantVectorStore
from langchain_qdrant import RetrievalMode as LangChainMode
from langchain_qdrant.sparse_embeddings import SparseEmbeddings, SparseVector
from qdrant_client import QdrantClient, models
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import Chunk
from app.retrieval.embeddings import Embedder, get_embedder
from app.schemas import RetrievalMode, SearchHit
from app.tracing import tracer

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
_MODES: dict[str, LangChainMode] = {
    "vector": LangChainMode.DENSE,
    "keyword": LangChainMode.SPARSE,
    "hybrid": LangChainMode.HYBRID,
}
_POINT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "support-agent-lab/chunks")


class LangChainEmbeddings(Embeddings):
    """Our embedder behind LangChain's ``Embeddings`` interface (sync for LangChain's executor, async natively)."""

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embedder.embed_documents_sync(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.embedder.embed_query_sync(text)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self.embedder.embed_documents(texts)

    async def aembed_query(self, text: str) -> list[float]:
        return await self.embedder.embed_query(text)


_TOKEN = re.compile(r"[a-z0-9]+")


class HashSparseEmbeddings(SparseEmbeddings):
    """Term-frequency sparse vectors from hashed tokens: no model download. For unit tests, like ``HashEmbedder``."""

    name = "hash-sparse"

    def _embed(self, text: str) -> SparseVector:
        counts = Counter(
            int.from_bytes(hashlib.blake2b(t.encode(), digest_size=4).digest(), "little")
            for t in _TOKEN.findall(text.lower())
        )
        indices = sorted(counts)
        return SparseVector(indices=indices, values=[float(counts[i]) for i in indices])

    def embed_documents(self, texts: list[str]) -> list[SparseVector]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> SparseVector:
        return self._embed(text)


def point_id(chunk_id: str) -> str:
    """Stable point id per chunk, so re-syncing upserts instead of duplicating."""
    return str(uuid.uuid5(_POINT_NAMESPACE, chunk_id))


@dataclass(frozen=True)
class SyncResult:
    points: int
    upserted: int
    deleted: int


class QdrantIndex:
    def __init__(
        self,
        client: QdrantClient,
        collection: str,
        embedder: Embedder,
        sparse: SparseEmbeddings,
        sparse_name: str,
        candidate_pool: int = 30,
        rrf_k: int = 60,
    ) -> None:
        self.client = client
        self.collection = collection
        self.embedder = embedder
        self.dense = LangChainEmbeddings(embedder)
        self.sparse = sparse
        self.sparse_name = sparse_name
        self.candidate_pool = candidate_pool
        self.rrf_k = rrf_k
        self._stores: dict[LangChainMode, QdrantVectorStore] = {}

    # ------------------------------------------------------------ collection
    def ensure_collection(self) -> None:
        if self.client.collection_exists(self.collection):
            return
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config={DENSE_VECTOR: models.VectorParams(size=self.embedder.dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={SPARSE_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )

    def store(self, mode: RetrievalMode) -> QdrantVectorStore:
        lc_mode = _MODES[mode]
        if lc_mode not in self._stores:
            self._stores[lc_mode] = QdrantVectorStore(
                client=self.client,
                collection_name=self.collection,
                embedding=self.dense,
                sparse_embedding=self.sparse,
                retrieval_mode=lc_mode,
                vector_name=DENSE_VECTOR,
                sparse_vector_name=SPARSE_VECTOR,
            )
        return self._stores[lc_mode]

    # ------------------------------------------------------------------ sync
    def _fingerprint(self, text: str) -> str:
        return hashlib.sha256(f"{self.embedder.name}|{self.sparse_name}|{text}".encode()).hexdigest()

    def _existing(self) -> dict[str, str]:
        found: dict[str, str] = {}
        offset: Any = None
        while True:
            points, offset = self.client.scroll(
                self.collection, limit=256, offset=offset, with_payload=["metadata.fingerprint"], with_vectors=False
            )
            for p in points:
                found[str(p.id)] = ((p.payload or {}).get("metadata") or {}).get("fingerprint", "")
            if offset is None:
                return found

    async def sync_from_db(self, session: AsyncSession) -> SyncResult:
        """Make the collection mirror the ``chunks`` table: upsert new or changed chunks, delete stale points."""
        with tracer.start_as_current_span("qdrant.sync") as span:
            chunks = (await session.execute(select(Chunk).order_by(Chunk.chunk_id))).scalars().all()
            await asyncio.to_thread(self.ensure_collection)
            existing = await asyncio.to_thread(self._existing)
            texts, metadatas, ids = [], [], []
            for c in chunks:
                text = f"{c.title} - {c.heading}\n{c.content}"  # same text pgvector embeds
                fingerprint = self._fingerprint(text)
                pid = point_id(c.chunk_id)
                if existing.get(pid) == fingerprint:
                    continue
                texts.append(text)
                ids.append(pid)
                metadatas.append(
                    {
                        "chunk_id": c.chunk_id,
                        "doc_id": c.doc_id,
                        "section": c.section,
                        "title": c.title,
                        "heading": c.heading,
                        "position": c.position,
                        "content": c.content,
                        "fingerprint": fingerprint,
                    }
                )
            if texts:
                # HYBRID mode makes LangChain compute and upload both the dense and the sparse vector.
                await self.store("hybrid").aadd_texts(texts, metadatas=metadatas, ids=ids)
            stale = sorted(set(existing) - {point_id(c.chunk_id) for c in chunks})
            if stale:
                await asyncio.to_thread(
                    self.client.delete, self.collection, points_selector=models.PointIdsList(points=list(stale))
                )
            result = SyncResult(points=len(chunks), upserted=len(texts), deleted=len(stale))
            span.set_attribute("qdrant.points", result.points)
            span.set_attribute("qdrant.upserted", result.upserted)
            span.set_attribute("qdrant.deleted", result.deleted)
            return result

    # ---------------------------------------------------------------- search
    async def _ranked(self, mode: RetrievalMode, query: str, k: int) -> list[tuple[Document, float]]:
        """One LangChain similarity search, ordered by score with ties broken by chunk id."""
        results = await self.store(mode).asimilarity_search_with_score(query, k=k)
        return sorted(results, key=lambda r: (-r[1], r[0].metadata["chunk_id"]))

    async def search(self, query: str, mode: RetrievalMode = "hybrid", top_k: int = 5) -> list[SearchHit]:
        with tracer.start_as_current_span("retrieval.search") as span:
            span.set_attribute("retrieval.store", "qdrant")
            span.set_attribute("retrieval.mode", mode)
            span.set_attribute("retrieval.top_k", top_k)
            if mode == "hybrid":
                hits = await self._hybrid(query, top_k)
            else:
                hits = [
                    _hit(
                        doc,
                        score,
                        similarity=score if mode == "vector" else None,
                        keyword=score if mode == "keyword" else None,
                    )
                    for doc, score in (await self._ranked(mode, query, top_k))[:top_k]
                ]
            span.set_attribute("retrieval.hits", len(hits))
            if hits:
                span.set_attribute("retrieval.top_chunk", hits[0].chunk_id)
            return hits

    async def _hybrid(self, query: str, top_k: int) -> list[SearchHit]:
        """Dense and BM25 searches through LangChain, fused here with Reciprocal Rank Fusion.

        Same formula and shape as the pgvector query: each side returns the candidate pool,
        score = sum of 1 / (k + rank), ties broken by chunk id, cut to top_k. Qdrant can fuse on
        the server (LangChain's HYBRID mode), but its order among equal RRF scores followed the
        internal point order, so the same data gave hybrid MRR between 0.85 and 0.90 depending on
        how the collection was built. A release gate needs repeatable numbers.
        """
        pool = max(self.candidate_pool, top_k)
        dense, sparse = await asyncio.gather(self._ranked("vector", query, pool), self._ranked("keyword", query, pool))
        fused: dict[str, float] = {}
        docs: dict[str, Document] = {}
        for ranked in (dense, sparse):
            for rank, (doc, _) in enumerate(ranked, start=1):
                chunk_id = doc.metadata["chunk_id"]
                fused[chunk_id] = fused.get(chunk_id, 0.0) + 1.0 / (self.rrf_k + rank)
                docs.setdefault(chunk_id, doc)
        similarity = {doc.metadata["chunk_id"]: score for doc, score in dense}
        keyword = {doc.metadata["chunk_id"]: score for doc, score in sparse}
        order = sorted(fused, key=lambda c: (-fused[c], c))[:top_k]
        return [_hit(docs[c], fused[c], similarity=similarity.get(c), keyword=keyword.get(c)) for c in order]


def _hit(doc: Document, score: float, *, similarity: float | None, keyword: float | None) -> SearchHit:
    m = doc.metadata
    return SearchHit(
        chunk_id=m["chunk_id"],
        doc_id=m["doc_id"],
        section=m["section"],
        title=m["title"],
        heading=m["heading"],
        score=round(float(score), 6),
        vector_similarity=None if similarity is None else round(float(similarity), 4),
        keyword_rank=None if keyword is None else round(float(keyword), 4),
        text=m["content"],
    )


def build_sparse_embeddings(settings: Settings) -> tuple[SparseEmbeddings, str]:
    if settings.embeddings_provider == "hash":
        return HashSparseEmbeddings(), HashSparseEmbeddings.name
    return FastEmbedSparse(model_name=settings.sparse_model, cache_dir=str(settings.embeddings_cache_dir)), (
        settings.sparse_model
    )


@lru_cache
def _cached_index(url: str, collection: str) -> QdrantIndex:
    settings = get_settings()
    sparse, sparse_name = build_sparse_embeddings(settings)
    return QdrantIndex(
        client=QdrantClient(url=url, timeout=30),
        collection=collection,
        embedder=get_embedder(settings),
        sparse=sparse,
        sparse_name=sparse_name,
        candidate_pool=settings.retrieval_candidate_pool,
        rrf_k=settings.retrieval_rrf_k,
    )


def get_qdrant_index(settings: Settings | None = None) -> QdrantIndex:
    s = settings or get_settings()
    return _cached_index(s.qdrant_url, s.qdrant_collection)
