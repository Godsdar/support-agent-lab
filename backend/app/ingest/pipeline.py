"""Ingest the markdown knowledge base into Postgres: parse, chunk, embed, upsert.

Idempotent: a document is re-embedded only when its content hash or the
embedding model changed. Documents removed from disk are removed from the DB.
"""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import Chunk, Document
from app.ingest.markdown import chunk_document, load_corpus
from app.retrieval.embeddings import Embedder
from app.schemas import IngestResult
from app.tracing import tracer

log = logging.getLogger(__name__)


async def ingest_corpus(session: AsyncSession, kb_dir: Path, embedder: Embedder, force: bool = False) -> IngestResult:
    with tracer.start_as_current_span("ingest.corpus") as span:
        docs = load_corpus(kb_dir)
        existing = {d.doc_id: d for d in (await session.execute(select(Document))).scalars()}
        total_chunks = 0
        embedded_docs = 0
        for doc in docs:
            drafts = chunk_document(doc)
            total_chunks += len(drafts)
            current = existing.get(doc.doc_id)
            if (
                not force
                and current is not None
                and current.content_sha256 == doc.sha256
                and current.embedding_model == embedder.name
            ):
                continue
            vectors = await embedder.embed_documents([d.embedding_text() for d in drafts])
            if current is not None:
                await session.delete(current)
                await session.flush()
            session.add(
                Document(
                    doc_id=doc.doc_id,
                    title=doc.title,
                    category=doc.category,
                    markdown=doc.markdown,
                    content_sha256=doc.sha256,
                    embedding_model=embedder.name,
                    chunks=[
                        Chunk(
                            chunk_id=d.chunk_id,
                            doc_id=d.doc_id,
                            section=d.section,
                            heading=d.heading,
                            title=d.title,
                            position=d.position,
                            content=d.content,
                            embedding=v,
                        )
                        for d, v in zip(drafts, vectors, strict=True)
                    ],
                )
            )
            embedded_docs += 1
        stale = set(existing) - {d.doc_id for d in docs}
        if stale:
            await session.execute(delete(Document).where(Document.doc_id.in_(stale)))
        await session.commit()
        span.set_attribute("ingest.documents", len(docs))
        span.set_attribute("ingest.chunks", total_chunks)
        span.set_attribute("ingest.re_embedded_documents", embedded_docs)
        log.info("ingested %d documents (%d re-embedded), %d chunks", len(docs), embedded_docs, total_chunks)
        return IngestResult(documents=len(docs), chunks=total_chunks, embedding_model=embedder.name)
