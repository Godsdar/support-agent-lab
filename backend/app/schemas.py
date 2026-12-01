"""Pydantic models shared by the API, the agent and the evals.

The ``Answer`` model doubles as the JSON schema Claude must follow
(structured outputs), so every field carries a description the model reads.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.config import VectorStore as VectorStore  # re-exported for API models

RetrievalMode = Literal["hybrid", "vector", "keyword"]


# ---------------------------------------------------------------- LLM output
class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(description="chunk_id of a search hit that supports the answer")
    doc_id: str = Field(description="doc_id of that chunk")
    section: str = Field(description="section anchor of that chunk")
    quote: str = Field(description="a short verbatim quote (under 30 words) from that chunk")


class Answer(BaseModel):
    """Final answer to the customer's question, grounded in the handbook search results."""

    # Field order matters: ``answer`` comes first so it streams before the metadata.

    model_config = ConfigDict(extra="forbid")

    answer: str = Field(description="the answer for the customer, in plain prose, 1-6 sentences")
    answerable: bool = Field(
        description="false when the knowledge base does not contain the answer; then say so in `answer`"
    )
    confidence: Literal["low", "medium", "high"] = Field(description="confidence that the answer is fully supported")
    citations: list[Citation] = Field(description="sources from search results; empty only when answerable is false")
    follow_up_questions: list[str] = Field(description="up to 3 short follow-up questions the customer may ask next")


# ------------------------------------------------------------------- search
class SearchHit(BaseModel):
    chunk_id: str
    doc_id: str
    section: str
    title: str
    heading: str
    score: float
    vector_similarity: float | None = None
    keyword_rank: float | None = None
    text: str

    @property
    def snippet(self) -> str:
        return self.text if len(self.text) <= 280 else self.text[:277] + "..."


# ---------------------------------------------------------------------- API
class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    mode: RetrievalMode = "hybrid"
    store: VectorStore | None = Field(default=None, description="vector store to search; default: VECTOR_STORE")
    top_k: int = Field(default=5, ge=1, le=20)


class ToolCallRecord(BaseModel):
    id: str
    name: str
    input: dict
    is_error: bool = False
    summary: str = ""


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens


class ChatResponse(BaseModel):
    answer: Answer
    tool_calls: list[ToolCallRecord]
    trace_id: str
    provider: str
    model: str
    latency_ms: float
    usage: Usage
    turns: int


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserOut(BaseModel):
    email: str
    role: Literal["user", "admin"]


class SectionOut(BaseModel):
    anchor: str
    heading: str


class DocumentSummary(BaseModel):
    doc_id: str
    title: str
    category: str
    sections: list[SectionOut]


class DocumentOut(BaseModel):
    doc_id: str
    title: str
    category: str
    markdown: str


class IngestResult(BaseModel):
    documents: int
    chunks: int
    embedding_model: str
