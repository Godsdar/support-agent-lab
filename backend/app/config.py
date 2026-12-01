"""Runtime configuration, read from environment variables (12-factor style)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent

VectorStore = Literal["pgvector", "qdrant"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    # --- service ---
    service_name: str = "support-agent-lab"
    environment: Literal["dev", "test", "ci", "prod"] = "dev"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"])

    # --- database ---
    database_url: str = "postgresql+asyncpg://quokka:quokka@localhost:5433/quokka"

    # --- auth (JWT) ---
    jwt_secret: SecretStr = SecretStr("dev-only-insecure-secret-change-me-0123456789")
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "support-agent-lab"
    jwt_audience: str = "support-agent-lab-api"
    jwt_ttl_seconds: int = 3600
    # Seed accounts for local demos. Override in any shared environment.
    demo_user_email: str = "demo@quokka.example"
    demo_user_password: SecretStr = SecretStr("demo-password")
    demo_admin_email: str = "admin@quokka.example"
    demo_admin_password: SecretStr = SecretStr("admin-password")

    # --- LLM provider ---
    # "mock" is a deterministic, offline stand-in used by tests and CI.
    llm_provider: Literal["anthropic", "mock"] = "mock"
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = 16000
    llm_max_turns: int = 4
    # Server-side refusal fallback (beta). "default" lets the API route a refused
    # request to a fallback model; "off" sends a plain Messages API request.
    llm_refusal_fallback: Literal["default", "off"] = "default"
    judge_provider: Literal["anthropic", "mock"] = "mock"
    judge_model: str = "claude-opus-5-5"

    # --- embeddings / retrieval ---
    # "fastembed" runs BAAI/bge-small-en-v1.5 locally (ONNX, CPU); "hash" is a
    # dependency-free deterministic embedder for unit tests.
    embeddings_provider: Literal["fastembed", "hash"] = "fastembed"
    embeddings_model: str = "BAAI/bge-small-en-v1.5"
    embeddings_dim: int = 384
    embeddings_cache_dir: Path = BACKEND_ROOT / ".cache" / "fastembed"
    sparse_model: str = "Qdrant/bm25"  # BM25 term weights for the Qdrant keyword side (fastembed)
    retrieval_candidate_pool: int = 30
    retrieval_rrf_k: int = 60
    kb_dir: Path = BACKEND_ROOT / "data" / "kb"
    auto_ingest: bool = True  # ingest the knowledge base at startup (skips unchanged documents)
    # Where the agent's search tool looks by default: "pgvector" (PostgreSQL, hybrid SQL) or "qdrant" (via
    # LangChain); a chat request can pick either. Startup syncs the Qdrant collection from the chunks table when
    # the default is "qdrant" or QDRANT_SYNC is true.
    vector_store: VectorStore = "pgvector"
    qdrant_sync: bool = False
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "kb_chunks"

    # --- MCP ---
    mcp_issuer_url: str = "http://localhost:8000"  # where clients get tokens (POST /auth/token)

    # --- evals ---
    eval_reports_dir: Path = BACKEND_ROOT / "evals" / "reports"

    # --- tracing (OpenTelemetry) ---
    # Standard OTEL_* variables (OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_EXPORTER_OTLP_HEADERS)
    # are read by the exporter itself; this flag only switches tracing on.
    tracing_enabled: bool = False
    tracing_console: bool = False
    # Langfuse: set both keys to send traces (and eval experiments) to Langfuse. Same variable names as the
    # Langfuse SDK. docker-compose.langfuse.yml runs a local instance on http://localhost:3100.
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "http://localhost:3100"

    @property
    def langfuse_enabled(self) -> bool:
        return bool(
            self.langfuse_public_key and self.langfuse_secret_key and self.langfuse_secret_key.get_secret_value()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
