# Support Agent Lab

A customer-support AI agent built on **LangGraph**. It answers questions about a cloud provider's
customer handbook with **function calling** (three tools), Pydantic-validated **structured output**
and citations. Retrieval is hybrid (dense + keyword) and runs on either of two stores: **PostgreSQL +
pgvector** (one SQL query) or **Qdrant through LangChain** (`langchain-qdrant`, dense + BM25). The
same tools are served by an **MCP server**. Every run is traced with **OpenTelemetry** and can go to
**Langfuse**, where the **LLM evals** also land as dataset experiments with scores. An eval set of
reference cases runs in **GitHub Actions** and fails the build when quality drops below thresholds or
regresses against the baseline. A React/TypeScript UI sits behind a Node.js BFF, and `docker compose up`
runs all of it.

This is a personal portfolio project. **All data is synthetic**: "Quokka Cloud" is a fictional company,
and the 20 handbook documents in [`backend/data/kb/`](backend/data/kb/) and the eval sets were written
for this project.

## Screenshots

| Chat on the Qdrant store: tool call, ranked hits, streamed answer with citations | Eval dashboard: release gate and retrieval metrics for both stores |
|---|---|
| ![Chat](docs/screenshots/chat-qdrant.png) | ![Evals](docs/screenshots/evals.png) |
| **Langfuse trace of one eval case**: agent, generations with tokens, tool, retrieval; scores on top | **Langfuse experiment** on the `kb-qa-v1` dataset, compared with the previous run |
| ![Langfuse trace](docs/screenshots/langfuse-trace.png) | ![Langfuse experiment](docs/screenshots/langfuse-experiment.png) |

The answers in these screenshots come from the offline mock (no LLM), which copies sentences from the
retrieved chunks; they show the pipeline, not a model's answer quality.

## Status: what has been verified

Checked locally on macOS with Docker. "Mock" below means the deterministic offline stand-in for the LLM
([`mock_provider.py`](backend/app/llm/mock_provider.py)): it plays the agent's role (calls tools,
returns schema-valid JSON) without a model.

| Verified | When | How |
|---|---|---|
| Agent loop runs as a LangGraph `StateGraph` (nodes `agent`, `tools`, `finalize`) with streaming | 1 Dec 2026 | 16 agent tests, incl. graph topology, tool errors, schema repair, refusal, turn limit; mock provider |
| Qdrant through LangChain: collection sync (dense + BM25 with IDF), the three retrieval modes, RRF fusion, the agent answering from Qdrant | 1 Dec 2026 | 10 tests (unit + against Qdrant 1.15.5); retrieval metrics on both stores in every eval run, identical across collection rebuilds |
| Langfuse: agent traces (agent, generation with model and token usage, tool, retrieval), the `kb-qa-v1` dataset, an experiment per eval run, per-case and run-level scores | 1 Dec 2026 | Self-hosted Langfuse 4.90.0 ([`docker-compose.langfuse.yml`](docker-compose.langfuse.yml)); [`scripts/langfuse_check.py`](backend/scripts/langfuse_check.py) read them back through the Langfuse API: 30/30 traces with spans and scores, experiment with 30 items |
| Eval harness and release gate (thresholds + regression against the baseline) pass with the mock agent | 1 Dec 2026 | `make eval`; numbers below |
| 76 backend tests (unit + integration against pgvector and Qdrant), ruff, mypy; 29 web tests, typecheck, build | 1 Dec 2026 | `make test`, `make lint` |
| `docker compose up` (db, qdrant, api, mcp, web, jaeger); login, streaming chat on both stores, eval tab; API traces arriving in Langfuse | 1 Dec 2026 | Browser and the CI smoke-test commands run locally; the chat trace read back from the Langfuse API |
| GitHub Actions: lint, types, 76 tests against pgvector and Qdrant service containers, eval gate, web checks, Compose smoke test on both stores | 1 Dec 2026 | First run on GitHub passed; the gate reported the same metrics as the local run |
| Branch protection on `main`: the `backend` job (tests + eval gate) is a required status check, so a pull request that fails the gate cannot be merged | 1 Dec 2026 | Configured on GitHub; not yet exercised by a failing pull request |
| MCP server over stdio (in-process test) and streamable HTTP with a JWT | 26 Nov 2026 | [demo script](backend/scripts/mcp_http_demo.py) |

| Not verified yet | Why / what it takes |
|---|---|
| **No live LLM call.** Claude has been tested only against a mocked HTTP transport ([test](backend/tests/test_anthropic_provider.py)); the agent and the judge have run only with the mock | Needs an `ANTHROPIC_API_KEY`; then `make eval-live` (billed) |
| Langfuse Cloud and the optional Langfuse export from CI | Verified against the self-hosted instance only |

## Architecture

```mermaid
flowchart LR
  B[Browser<br/>React + TypeScript] -->|cookie session| W[Node.js BFF<br/>Fastify]
  W -->|Bearer JWT, SSE passthrough| A[FastAPI API]
  A --> G[LangGraph agent]
  G -->|tool calling,<br/>structured output| C[Claude<br/>or offline mock]
  G --> T[Tools: search_knowledge_base,<br/>get_document, calculate_sla_credit]
  T --> P[(PostgreSQL<br/>pgvector + tsvector)]
  T --> Q[(Qdrant<br/>dense + BM25)<br/>via LangChain]
  P -.sync.-> Q
  M[MCP server<br/>stdio / HTTP + JWT] --> T
  E[Eval harness<br/>+ release gate] --> G
  A -.OTLP.-> J[Jaeger]
  A -.spans.-> L[Langfuse]
  E -.dataset, experiment, scores.-> L
```

### The agent graph

```mermaid
graph TD;
  __start__([start]) --> agent;
  agent -.tool_use.-> tools;
  tools --> agent;
  agent -.final text.-> finalize;
  agent -.pause_turn.-> agent;
  agent -.refusal / max_tokens / turn limit.-> __end__([end]);
  finalize -.schema error: one repair.-> agent;
  finalize -.valid answer.-> __end__;
```

Generated from the compiled graph (`support_agent.get_graph().draw_mermaid()`), edge labels added.

- **`agent`** ([`graph.py:167`](backend/app/agent/graph.py#L167)) runs one model turn through a
  provider-neutral interface (Claude or the mock). While the final turn streams, the partial JSON is
  parsed incrementally, so the `answer` field reaches the browser token by token.
- **`tools`** ([`graph.py:227`](backend/app/agent/graph.py#L227)) runs every requested tool
  concurrently and returns the results in one message; arguments are validated by Pydantic first.
- **`finalize`** ([`graph.py:261`](backend/app/agent/graph.py#L261)) validates the `Answer` schema,
  asks for one repair if it does not match, and drops citations of chunks that no tool returned.
- Dependencies (provider, toolbox, limits) are LangGraph runtime **context**, not state; the state holds
  messages, tool calls, retrieved chunks and token usage, with reducers for the accumulating fields.
  Nodes push UI events through LangGraph's custom stream, which the SSE endpoint forwards.

## Quick start

Requirements: Docker. For local development also Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node 22+.

```bash
docker compose up --build
```

- Web UI: http://localhost:3000, sign in as `demo@quokka.example` / `demo-password` (local demo seed, set in [`docker-compose.yml`](docker-compose.yml); override `DEMO_USER_PASSWORD` anywhere shared). The chat lets you pick the store (pgvector or Qdrant) and the retrieval mode.
- API docs (OpenAPI): http://localhost:8000/docs
- MCP server (streamable HTTP, JWT): http://localhost:8001/mcp
- Qdrant dashboard: http://localhost:6333/dashboard
- Traces (Jaeger): http://localhost:16686

By default the stack runs fully offline with the mock LLM. To use Claude:

```bash
LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... docker compose up --build
```

Common tasks (see [`Makefile`](Makefile)):

```bash
make test           # backend + web tests (starts PostgreSQL and Qdrant)
make eval           # offline eval + release gate
make eval-live      # Claude as agent and judge; needs ANTHROPIC_API_KEY and costs money
make langfuse-up    # local Langfuse on http://localhost:3100
make eval-langfuse  # offline eval recorded in the local Langfuse
make langfuse-check # read the run back from the Langfuse API
```

### Langfuse

[`docker-compose.langfuse.yml`](docker-compose.langfuse.yml) runs a self-hosted Langfuse (web, worker,
Postgres, ClickHouse, Redis, MinIO) on http://localhost:3100. Headless init creates the project, its API
keys (`pk-lf-local-demo` / `sk-lf-local-demo`) and a login (`demo@support-agent-lab.example` /
`local-demo-password`); all of these are local-only demo values.

- **Tracing.** With `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` set, the Langfuse SDK attaches its
  span processor to the service's OpenTelemetry provider ([`tracing.py:52`](backend/app/tracing.py#L52)),
  so the same spans go to Jaeger and Langfuse. Langfuse maps the GenAI attributes: `agent.run` becomes an
  agent observation, each `chat` turn a generation with model and token usage, each tool call a tool
  observation. To trace the Docker stack: `LANGFUSE_PUBLIC_KEY=pk-lf-local-demo LANGFUSE_SECRET_KEY=sk-lf-local-demo docker compose up`.
- **Evals.** [`evals/langfuse_export.py`](backend/evals/langfuse_export.py) records each eval run: the
  eval set becomes the `kb-qa-v1` dataset, the run an experiment on it (`Langfuse.run_experiment`) with
  per-case scores (LLM-judge verdict and score, key facts, citation validity, abstention, tool selection,
  schema validity) and run-level scores (averages, retrieval metrics for both stores, gate result). The
  per-case scores are also attached to each case's agent trace, so a low score opens the trace that
  produced it. The gate itself is computed by the harness and does not depend on Langfuse.

### Use the tools from Claude Code (MCP)

[`.mcp.json`](.mcp.json) registers the MCP server over stdio for Claude Code in this repository
(it needs the database: `docker compose up -d db`). Over HTTP, get a token from `POST /auth/token`
and send it as a bearer token; [`scripts/mcp_http_demo.py`](backend/scripts/mcp_http_demo.py) does exactly that.

## Features and where they live

| Feature | Code | Checked by |
|---|---|---|
| **Agent on LangGraph** | `StateGraph` with typed state, reducers, runtime context, conditional edges, custom streaming: [`agent/graph.py:293`](backend/app/agent/graph.py#L293), runner: [`graph.py:309`](backend/app/agent/graph.py#L309) | [`tests/test_agent.py`](backend/tests/test_agent.py) |
| **Function calling** (3 tools) | Tool definitions generated from Pydantic argument models, sent with `strict: true`: [`agent/tools.py:86`](backend/app/agent/tools.py#L86); [`Toolbox.execute`](backend/app/agent/tools.py#L140) validates arguments and returns errors to the model | Agent tests; eval metric `tool_selection_accuracy` |
| **Structured outputs validated by Pydantic** | `Answer` schema: [`schemas.py:28`](backend/app/schemas.py#L28), sent as `output_format` (constrained decoding): [`llm/anthropic_provider.py:72`](backend/app/llm/anthropic_provider.py#L72); validation, one repair turn, citation guard: [`graph.py:261`](backend/app/agent/graph.py#L261) | `structured_output_valid`, `citation_validity` in the gate; request-shape test in [`test_anthropic_provider.py`](backend/tests/test_anthropic_provider.py) |
| **Claude API (Anthropic SDK)** | Async streaming client, `claude-opus-5-5`, effort control, server-side refusal fallback (beta), typed error handling: [`llm/anthropic_provider.py`](backend/app/llm/anthropic_provider.py) | Mocked-transport tests only (see Status) |
| **RAG on PostgreSQL + pgvector** | `vector(384)` + HNSW index and a generated weighted `tsvector` + GIN index: [`db.py:47`](backend/app/db.py#L47); structure-aware chunking: [`ingest/markdown.py:96`](backend/app/ingest/markdown.py#L96); idempotent ingest: [`ingest/pipeline.py:24`](backend/app/ingest/pipeline.py#L24); local embeddings (bge-small, ONNX): [`retrieval/embeddings.py:37`](backend/app/retrieval/embeddings.py#L37) | Integration tests against pgvector |
| **Hybrid search in one SQL query** | pgvector cosine ranking and full-text ranking fused with Reciprocal Rank Fusion: [`retrieval/search.py:62`](backend/app/retrieval/search.py#L62) | recall@k, MRR, nDCG@k per mode in every eval run |
| **RAG on Qdrant through LangChain** | `QdrantVectorStore` over one collection with a dense and a BM25 sparse vector (IDF modifier), `RetrievalMode.DENSE` / `SPARSE` searches fused with RRF, our embedder behind LangChain's `Embeddings`, idempotent sync from PostgreSQL: [`retrieval/qdrant_store.py`](backend/app/retrieval/qdrant_store.py) | [`tests/test_qdrant.py`](backend/tests/test_qdrant.py); Qdrant retrieval metrics in the gate |
| **Streaming over SSE** | [`api/routes.py:95`](backend/app/api/routes.py#L95); browser-side SSE parser: [`web/src/lib/sse.ts`](web/src/lib/sse.ts) | API test checks event order and that streamed text equals the final answer |
| **MCP server** | Same three tools over stdio and streamable HTTP, JWT-verified: [`mcp_server.py:64`](backend/app/mcp_server.py#L64), [`JwtTokenVerifier`](backend/app/mcp_server.py#L38) | In-process MCP client test; HTTP demo script |
| **LLM evals: dataset, retrieval metrics, LLM-as-judge, CI release gate** | Versioned dataset (30 cases, sha256 recorded per run): [`evals/datasets/kb-qa/v1.jsonl`](backend/evals/datasets/kb-qa/v1.jsonl); retrieval metrics: [`evals/metrics.py`](backend/evals/metrics.py); judge prompt and schema: [`evals/judge.py`](backend/evals/judge.py); judge calibration against 12 human labels: [`evals/run.py:203`](backend/evals/run.py#L203); thresholds + regression gate: [`evals/thresholds.yaml`](backend/evals/thresholds.yaml), [`evals/run.py:239`](backend/evals/run.py#L239) | [`ci.yml`](.github/workflows/ci.yml) fails the build when the gate fails; report in [`evals/reports/latest.md`](backend/evals/reports/latest.md) |
| **Tracing and evals in Langfuse** | OpenTelemetry with GenAI conventions, Langfuse span processor on the same provider: [`tracing.py`](backend/app/tracing.py); eval export: [`evals/langfuse_export.py`](backend/evals/langfuse_export.py) | Span test in [`test_integration.py`](backend/tests/test_integration.py); export test against a fake client; live check against self-hosted Langfuse (see Status) |
| **TypeScript + React** | SPA: [`web/src/`](web/src/) (chat with live tool timeline and store/mode switch, knowledge base browser, eval dashboard) | 29 Vitest tests, `tsc` typecheck |
| **Node.js (BFF)** | Fastify BFF: login exchanges credentials for a JWT kept in an httpOnly SameSite=Strict cookie, CSRF header on writes, streaming proxy that aborts upstream when the client leaves: [`web/server/app.ts:59`](web/server/app.ts#L59) | [`web/server/bff.test.ts`](web/server/bff.test.ts) against a stub backend |
| **JWT auth + roles** | HS256 with pinned algorithm, issuer, audience, expiry; bcrypt passwords; `user`/`admin` roles: [`auth.py:47`](backend/app/auth.py#L47), [`auth.py:64`](backend/app/auth.py#L64) | Tests for expired, wrong-audience, `alg: none`, tampered and bad-role tokens; admin-only endpoint test |
| **Docker Compose, GitHub Actions** | [`docker-compose.yml`](docker-compose.yml), [`backend/Dockerfile`](backend/Dockerfile) (embedding models baked in, non-root), [`web/Dockerfile`](web/Dockerfile); [`ci.yml`](.github/workflows/ci.yml): lint, types, tests against pgvector and Qdrant service containers, eval gate with the mock provider, web checks, Compose smoke test on both stores, opt-in live eval | Runs on every push and pull request (see Status) |

## Eval results

Latest offline run ([full report](backend/evals/reports/latest.md)), dataset `kb-qa/v1`, 30 cases
(17 single-hop, 6 multi-hop, 3 calculation, 4 unanswerable), k = 5, embeddings `bge-small-en-v1.5`:

| Store | Mode | Recall@5 | MRR | Hit rate | nDCG@5 |
|---|---|---|---|---|---|
| pgvector | vector | 0.923 | 0.837 | 0.962 | 0.838 |
| pgvector | keyword (Postgres full-text) | 0.904 | 0.776 | 0.923 | 0.783 |
| pgvector | **hybrid (RRF in SQL)** | **0.923** | **0.875** | **0.962** | **0.858** |
| Qdrant | vector | 0.923 | 0.837 | 0.962 | 0.838 |
| Qdrant | keyword (BM25) | 0.872 | 0.809 | 0.923 | 0.787 |
| Qdrant | **hybrid (RRF, k = 60)** | **0.929** | **0.885** | **0.962** | **0.871** |

These retrieval numbers are real: real embeddings, real Postgres and Qdrant queries, human-written
labels. Dense results are identical on both stores (same vectors, cosine). The keyword sides differ:
Postgres full-text weights titles and headings above body text, BM25 ranks by term statistics; on this
set BM25 has the better MRR, Postgres the better recall. Both hybrids use the same RRF formula, and on
both stores hybrid ranks the right section higher than either side alone; with BM25 as its keyword side,
Qdrant's hybrid comes out slightly ahead (MRR 0.885 against 0.875), a difference of about one ranking
position over 26 questions.

Answer metrics from the same run come from the **offline mock**, an extractive baseline with no
LLM, graded by a **heuristic stand-in judge**. They test the pipeline, not a model: structured output
valid 100%, citation validity 100%, tool selection 100%, abstention 97%, key facts present 50%,
judge pass rate 53%. The heuristic judge agrees with the human labels on 9 of 12 calibration
answers (Cohen's kappa 0.50); it misses correct answers that paraphrase the numbers. The calibration
set exists to show this kind of gap before trusting any judge, the LLM judge included.

Two threshold profiles in [`thresholds.yaml`](backend/evals/thresholds.yaml): `ci` (mock provider,
set just under the measured baseline so it catches regressions) and `live` (Claude; stricter answer
quality targets). Every run is also compared with [`baseline.json`](backend/evals/baseline.json),
and a drop of more than 0.03 on a tracked metric fails the gate. Example: running the agent on the Qdrant
store (`--agent-store qdrant`) lowers the mock's abstention accuracy from 0.967 to 0.933 (one case), and
the gate fails it as a regression against the pgvector baseline.

Run with Claude:

```bash
cd backend && uv run python -m evals.run --agent anthropic --judge anthropic --profile live
```

## Design notes

- **Why LangGraph here.** The agent is a small state machine: model turn, tools, validation, with three
  ways to stop. As a graph each transition is a named, testable edge, the turn limit and the repair rule
  live in one place, and the state is explicit. Dependencies go through runtime context, so the graph is
  compiled once and shared by all requests.
- **Two stores, one source of truth.** PostgreSQL holds documents and chunks; Qdrant is an index synced
  from it (stable point ids from chunk ids, a content fingerprint per point, stale points deleted). Both
  return the same `SearchHit` objects, so tools, MCP and evals do not care which store answered.
- **Qdrant hybrid is fused in our code, not on the server.** LangChain's HYBRID mode lets Qdrant fuse
  dense and BM25 results with RRF, but Qdrant ordered equal RRF scores by its internal point order: the
  same data gave hybrid MRR 0.846, 0.885 and 0.904 depending on how the collection had been built. The
  search now runs the dense and BM25 queries through LangChain and fuses them with the same RRF as the
  SQL query (k = 60, ties broken by chunk id), which is repeatable and also keeps each hit's cosine
  similarity and BM25 score for the tool output: [`qdrant_store.py:240`](backend/app/retrieval/qdrant_store.py#L240).
- **Tool arguments are validated twice.** `strict: true` makes Claude's arguments match the schema;
  the same Pydantic model validates them again before anything runs, because the MCP server and the
  mock call the tools too. Invalid arguments go back to the model as an `is_error` tool result.
- **Arithmetic lives in code.** SLA credits come from `calculate_sla_credit`, not from the model.
- **Abstention is part of the schema.** `answerable: false` is how the model says the handbook does
  not cover a question; the eval set has unanswerable cases to check it.
- **Hybrid retrieval in one SQL query.** Both rankings are CTEs in a single statement; RRF needs no
  score normalisation between cosine similarity and `ts_rank_cd`. The keyword side ORs query terms,
  because `plainto_tsquery` ANDs them and long questions then match nothing.
- **Stable eval labels.** Relevance is labelled per section (`doc_id#anchor`), and chunk ids map back
  to sections, so changing the chunker does not invalidate the dataset.
- **The gate does not depend on Langfuse.** The harness computes every metric itself, so CI works
  without Langfuse; Langfuse gets a copy for browsing, comparing runs and opening traces.
- **The token never reaches the browser.** The BFF holds the JWT in an httpOnly cookie, so page
  JavaScript cannot read it.

## Development workflow

Built in Claude Code with project rules in [`CLAUDE.md`](CLAUDE.md) ([`AGENTS.md`](AGENTS.md) for
Codex): commands, invariants and boundaries. Every change went through ruff, mypy, pytest and the eval
gate; the full stack was checked with Docker Compose and in a browser. The agent loop was moved to
LangGraph without changing the existing agent tests.

## Project layout

```
backend/
  app/            FastAPI service: agent/ (LangGraph graph, tools), llm/, retrieval/ (pgvector, Qdrant),
                  ingest/, api/, auth, MCP server, tracing
  data/kb/        synthetic handbook (20 markdown documents)
  evals/          datasets, harness, judge, thresholds, baseline, Langfuse export, reports
  scripts/        MCP HTTP demo, Langfuse check
  tests/          unit + integration tests
web/
  src/            React SPA
  server/         Fastify BFF
docker-compose.yml, docker-compose.langfuse.yml, Makefile, .github/workflows/ci.yml
```

## Limitations and next steps

- Run the live eval with Claude and record the numbers; tune the `live` thresholds from them.
- Single-turn questions only; conversation memory (a LangGraph checkpointer) is not implemented.
- The schema is created with `create_all`; a real deployment would use migrations (Alembic).
- The eval set has 30 cases, so differences of a few points are noise.
- No rate limiting on the API.
