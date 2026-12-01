# syntax=docker/dockerfile:1.7
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app

# Dependencies first, for layer caching.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Bake the embedding models (dense bge-small, sparse BM25 for Qdrant) into the image, so containers start
# without network access.
ENV EMBEDDINGS_CACHE_DIR=/app/.cache/fastembed
RUN python -c "from fastembed import SparseTextEmbedding, TextEmbedding; \
TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/app/.cache/fastembed'); \
SparseTextEmbedding('Qdrant/bm25', cache_dir='/app/.cache/fastembed')"

COPY app ./app
COPY evals ./evals
COPY data ./data
RUN uv sync --frozen --no-dev \
    && useradd --create-home --uid 10001 quokka && chown -R quokka /app/.cache
USER quokka
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
