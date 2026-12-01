"""Test configuration.

Unit tests need nothing. Tests marked ``db`` need PostgreSQL with pgvector
(``docker compose up -d db``); they use a separate ``quokka_test`` database and
the dependency-free hash embedder. Tests marked ``qdrant`` also need Qdrant
(``docker compose up -d qdrant``) and use a separate ``kb_chunks_test`` collection.
Set ``REQUIRE_DB=1`` / ``REQUIRE_QDRANT=1`` (CI) to fail instead of skip when a
service is unreachable.
"""

from __future__ import annotations

import os

# Settings are read once (lru_cache), so the environment must be set before app imports.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("LLM_PROVIDER", "mock")
os.environ.setdefault("JUDGE_PROVIDER", "mock")
os.environ.setdefault("EMBEDDINGS_PROVIDER", "hash")
os.environ.setdefault("AUTO_INGEST", "true")
os.environ.setdefault("TRACING_ENABLED", "false")
os.environ.setdefault("QDRANT_COLLECTION", "kb_chunks_test")
if os.environ.get("LANGFUSE_TESTS") != "1":  # never send test traces to a Langfuse configured in the shell
    os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
    os.environ.pop("LANGFUSE_SECRET_KEY", None)
_base_url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://quokka:quokka@localhost:5433/quokka")
_admin_url, _, _ = _base_url.rpartition("/")
os.environ["DATABASE_URL"] = f"{_admin_url}/quokka_test"

import asyncpg  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.config import get_settings  # noqa: E402


def _dsn(database: str) -> str:
    return f"{_admin_url}/{database}".replace("postgresql+asyncpg://", "postgresql://")


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def database() -> str:
    """Create the test database once per session (or skip when Postgres is not running)."""
    try:
        conn = await asyncpg.connect(_dsn("postgres"), timeout=3)
    except (OSError, asyncpg.PostgresError) as exc:
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip(f"PostgreSQL not reachable ({exc}); run `docker compose up -d db`")
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = 'quokka_test'")
        if not exists:
            await conn.execute("CREATE DATABASE quokka_test")
    finally:
        await conn.close()
    return get_settings().database_url


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def ingested(database: str) -> None:
    from app.auth import seed_users
    from app.db import get_sessionmaker, init_db
    from app.ingest.pipeline import ingest_corpus
    from app.retrieval.embeddings import get_embedder

    await init_db()
    async with get_sessionmaker()() as session:
        await seed_users(session)
        await ingest_corpus(session, get_settings().kb_dir, get_embedder())
