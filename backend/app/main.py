"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.auth import seed_users
from app.config import Settings, get_settings
from app.db import dispose_engine, get_sessionmaker, init_db
from app.ingest.pipeline import ingest_corpus
from app.llm.base import LLMProvider
from app.llm.factory import build_provider
from app.retrieval.embeddings import get_embedder
from app.tracing import configure_tracing

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("support_agent_lab")


def create_app(settings: Settings | None = None, provider: LLMProvider | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_tracing(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await init_db()
        async with get_sessionmaker()() as session:
            await seed_users(session, settings)
            if settings.auto_ingest:
                await ingest_corpus(session, settings.kb_dir, get_embedder(settings))
            if settings.vector_store == "qdrant" or settings.qdrant_sync:
                from app.retrieval.qdrant_store import get_qdrant_index

                synced = await get_qdrant_index(settings).sync_from_db(session)
                log.info("qdrant synced: %s", synced)
        log.info("ready: provider=%s model=%s", app.state.provider.name, app.state.provider.model)
        yield
        await dispose_engine()

    app = FastAPI(
        title="Support Agent Lab API",
        version="0.2.0",
        description="Support agent on LangGraph over a synthetic handbook: Claude tool calling, structured "
        "outputs, hybrid search on pgvector or Qdrant, SSE.",
        lifespan=lifespan,
    )
    app.state.provider = provider or build_provider(settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(router)

    @app.get("/healthz", tags=["ops"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    if settings.tracing_enabled:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        # Skip the per-chunk ASGI send/receive spans: an SSE answer would otherwise add one per token.
        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz", exclude_spans=["receive", "send"])
    return app


app = create_app()
