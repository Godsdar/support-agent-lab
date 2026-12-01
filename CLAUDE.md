# Support Agent Lab - notes for AI coding assistants

Portfolio LLM application: a support agent on LangGraph. All handbook content and eval data are synthetic; "Quokka Cloud" is fictional.

## Commands
- Services for tests and local runs: `docker compose up -d --wait db qdrant` (PostgreSQL on host port 5433, Qdrant on 6333).
- Backend (in `backend/`, Python 3.12 + uv): `uv run pytest -q`, `uv run ruff check . && uv run ruff format --check .`, `uv run mypy app evals`.
- Evals + release gate: `uv run python -m evals.run` (offline; retrieval on pgvector and Qdrant). Live: `--agent anthropic --judge anthropic --profile live` costs money; only run it when asked.
- Langfuse (local): `make langfuse-up`, `make eval-langfuse`, `make langfuse-check`.
- Web (in `web/`, Node 22+, npm): `npm run typecheck`, `npm test`, `npm run build`.
- Full stack: `docker compose up --build`.

## Rules
- Run the backend checks and the offline eval after every backend change; the gate must pass.
- The Claude provider (`app/llm/anthropic_provider.py`) uses Anthropic SDK 2.x; check the installed SDK before changing request parameters, and keep `tests/test_anthropic_provider.py` in sync.
- MCP SDK is 2.x: `MCPServer` from `mcp.server.mcpserver`, not v1 `FastMCP`.
- The `Answer` schema is the model's output contract: field order matters (`answer` streams first). Changing it means updating the web types (`web/src/lib/types.ts`) and the mock provider.
- The agent is the LangGraph graph in `app/agent/graph.py` (nodes `agent`, `tools`, `finalize`); dependencies go in `AgentContext`, not in the state. Keep `run_agent`'s event stream stable: the API, SSE and evals consume it.
- Tools are defined once in `app/agent/tools.py` and shared by the agent and the MCP server.
- PostgreSQL is the source of truth for documents and chunks; Qdrant (`app/retrieval/qdrant_store.py`, via langchain-qdrant) is an index synced from it. Both stores return `SearchHit`s with the same chunk ids.
- Eval labels are section anchors (`doc_id#anchor`). If you rename a heading in `data/kb/`, update `evals/datasets/`. Never edit the dataset to make a failing case pass; bump the dataset version instead and refresh the baseline with `--update-baseline` after review.
- Synthetic data only. Never add real company data, personal data, API keys or `.env` files.
- Do not push, publish or deploy without the repository owner's explicit go-ahead.
