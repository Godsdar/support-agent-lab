"""Embedding providers.

* ``FastEmbedEmbedder``: BAAI/bge-small-en-v1.5 (384 dims) via ONNX on CPU. Real
  semantic embeddings without an API key, so CI measures real retrieval.
* ``HashEmbedder``: deterministic feature hashing; no model download. Used by
  unit tests and as an offline fallback. Lexical only, not semantic.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import math
import re
import threading
from functools import lru_cache
from typing import Protocol

from app.config import Settings, get_settings


class Embedder(Protocol):
    name: str
    dim: int

    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...

    # Blocking variants, for LangChain's synchronous ``Embeddings`` interface (see retrieval/qdrant_store.py).
    def embed_documents_sync(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query_sync(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    def __init__(self, model: str, dim: int, cache_dir: str | None = None) -> None:
        from fastembed import TextEmbedding  # heavy import, keep lazy

        self.name = model
        self.dim = dim
        self._model = TextEmbedding(model_name=model, cache_dir=cache_dir)
        # One inference at a time: calls arrive both from the event loop (via to_thread) and from
        # LangChain's executor threads, so the lock is a thread lock, not an asyncio one.
        self._lock = threading.Lock()

    def embed_documents_sync(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            return [v.tolist() for v in self._model.passage_embed(texts)]

    def embed_query_sync(self, text: str) -> list[float]:
        # bge models use a query instruction prefix; fastembed's query_embed adds it.
        with self._lock:
            return next(iter(self._model.query_embed([text]))).tolist()

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await asyncio.to_thread(self.embed_documents_sync, texts)

    async def embed_query(self, text: str) -> list[float]:
        return await asyncio.to_thread(self.embed_query_sync, text)


_TOKEN = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    def __init__(self, dim: int = 384) -> None:
        self.name = f"hash-{dim}"
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN.findall(text.lower())
        grams = tokens + [f"{a}_{b}" for a, b in itertools.pairwise(tokens)]
        for gram in grams:
            digest = hashlib.blake2b(gram.encode(), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vec[index] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents_sync(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query_sync(self, text: str) -> list[float]:
        return self._embed(text)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_documents_sync(texts)

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


@lru_cache
def _cached_embedder(provider: str, model: str, dim: int, cache_dir: str) -> Embedder:
    if provider == "hash":
        return HashEmbedder(dim)
    return FastEmbedEmbedder(model, dim, cache_dir)


def get_embedder(settings: Settings | None = None) -> Embedder:
    s = settings or get_settings()
    return _cached_embedder(s.embeddings_provider, s.embeddings_model, s.embeddings_dim, str(s.embeddings_cache_dir))
