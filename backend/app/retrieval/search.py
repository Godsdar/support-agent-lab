"""Hybrid retrieval over pgvector (semantic) and Postgres full-text search (keyword).

``hybrid`` fuses both rankings with Reciprocal Rank Fusion, computed in one SQL
statement: score = sum over rankings of 1 / (k + rank). RRF needs no score
normalisation, which matters because cosine similarity and ``ts_rank_cd`` live
on unrelated scales.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.retrieval.embeddings import Embedder
from app.schemas import RetrievalMode, SearchHit
from app.tracing import tracer

# OR-semantics full-text query: plainto_tsquery() ANDs every word, which makes long
# natural-language questions match nothing; swapping '&' for '|' keeps stemming and
# stop-word removal but matches any term, and ts_rank_cd rewards documents with more.
_TSQUERY = "to_tsquery('english', replace(plainto_tsquery('english', :q)::text, '&', '|'))"

_VECTOR_CTE = """
vec AS (
    SELECT chunk_id, 1 - dist AS sim, row_number() OVER (ORDER BY dist) AS rnk
    FROM (
        SELECT chunk_id, embedding <=> CAST(:qvec AS vector) AS dist
        FROM chunks
        ORDER BY embedding <=> CAST(:qvec AS vector)
        LIMIT :pool
    ) nearest
)"""

# SQL is assembled only from the constant fragments in this module; every value is a bound parameter.
_KEYWORD_CTE = f"""
kw AS (
    SELECT chunk_id, kscore, row_number() OVER (ORDER BY kscore DESC) AS rnk
    FROM (
        SELECT c.chunk_id, ts_rank_cd(c.tsv, q.query, 32) AS kscore
        FROM chunks c, (SELECT {_TSQUERY} AS query) q
        WHERE c.tsv @@ q.query
        ORDER BY kscore DESC
        LIMIT :pool
    ) matched
)"""

_SELECT = """
SELECT c.chunk_id, c.doc_id, c.section, c.title, c.heading, c.content,
       {score} AS score, {sim} AS sim, {kscore} AS kscore
FROM chunks c {joins}
ORDER BY score DESC, c.chunk_id
LIMIT :top_k"""

_SQL: dict[str, str] = {
    "vector": "WITH"
    + _VECTOR_CTE
    + _SELECT.format(score="vec.sim", sim="vec.sim", kscore="NULL::float", joins="JOIN vec USING (chunk_id)"),
    "keyword": "WITH"
    + _KEYWORD_CTE
    + _SELECT.format(score="kw.kscore", sim="NULL::float", kscore="kw.kscore", joins="JOIN kw USING (chunk_id)"),
    "hybrid": "WITH"
    + _VECTOR_CTE
    + ","
    + _KEYWORD_CTE
    + _SELECT.format(
        score="COALESCE(CAST(:wv AS float8) / (CAST(:rrf_k AS float8) + vec.rnk), 0)"
        " + COALESCE(CAST(:wk AS float8) / (CAST(:rrf_k AS float8) + kw.rnk), 0)",
        sim="vec.sim",
        kscore="kw.kscore",
        joins="LEFT JOIN vec USING (chunk_id) LEFT JOIN kw USING (chunk_id) "
        "WHERE vec.chunk_id IS NOT NULL OR kw.chunk_id IS NOT NULL",
    ),
}


def _vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in vector) + "]"


class Retriever:
    def __init__(
        self,
        session: AsyncSession,
        embedder: Embedder,
        settings: Settings | None = None,
        vector_weight: float = 1.0,
        keyword_weight: float = 1.0,
    ) -> None:
        self.session = session
        self.embedder = embedder
        self.settings = settings or get_settings()
        self.vector_weight = vector_weight
        self.keyword_weight = keyword_weight

    async def search(self, query: str, mode: RetrievalMode = "hybrid", top_k: int = 5) -> list[SearchHit]:
        with tracer.start_as_current_span("retrieval.search") as span:
            span.set_attribute("retrieval.mode", mode)
            span.set_attribute("retrieval.top_k", top_k)
            params: dict = {"q": query, "top_k": top_k, "pool": max(self.settings.retrieval_candidate_pool, top_k)}
            if mode in ("vector", "hybrid"):
                params["qvec"] = _vector_literal(await self.embedder.embed_query(query))
            if mode == "hybrid":
                params.update(rrf_k=float(self.settings.retrieval_rrf_k), wv=self.vector_weight, wk=self.keyword_weight)
            rows = (await self.session.execute(text(_SQL[mode]), params)).mappings().all()
            hits = [
                SearchHit(
                    chunk_id=r["chunk_id"],
                    doc_id=r["doc_id"],
                    section=r["section"],
                    title=r["title"],
                    heading=r["heading"],
                    score=round(float(r["score"]), 6),
                    vector_similarity=None if r["sim"] is None else round(float(r["sim"]), 4),
                    keyword_rank=None if r["kscore"] is None else round(float(r["kscore"]), 4),
                    text=r["content"],
                )
                for r in rows
            ]
            span.set_attribute("retrieval.hits", len(hits))
            if hits:
                span.set_attribute("retrieval.top_chunk", hits[0].chunk_id)
            return hits
