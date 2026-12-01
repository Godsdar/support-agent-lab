.PHONY: up down db test test-backend test-web lint eval eval-live mcp langfuse-up langfuse-down eval-langfuse langfuse-check

LANGFUSE_LOCAL = LANGFUSE_PUBLIC_KEY=pk-lf-local-demo LANGFUSE_SECRET_KEY=sk-lf-local-demo LANGFUSE_BASE_URL=http://localhost:3100

up:            ## full stack: web :3000, api :8000, mcp :8001, qdrant :6333, jaeger :16686
	docker compose up --build

down:
	docker compose down

db:            ## PostgreSQL + pgvector (:5433) and Qdrant (:6333) for tests and evals
	docker compose up -d --wait db qdrant

test: test-backend test-web

test-backend: db
	cd backend && uv run pytest -q

test-web:
	cd web && npm ci && npm run typecheck && npm test

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app evals

eval: db       ## offline: mock agent + heuristic judge, ci thresholds, retrieval on pgvector and Qdrant
	cd backend && LLM_PROVIDER=mock JUDGE_PROVIDER=mock uv run python -m evals.run

eval-live: db  ## Claude as agent and judge (needs ANTHROPIC_API_KEY; billed)
	cd backend && uv run python -m evals.run --agent anthropic --judge anthropic --profile live

mcp: db        ## MCP server over stdio
	cd backend && uv run python -m app.mcp_server

langfuse-up:   ## local Langfuse on http://localhost:3100 (login demo@support-agent-lab.example / local-demo-password)
	docker compose -f docker-compose.langfuse.yml up -d --wait --wait-timeout 300

langfuse-down:
	docker compose -f docker-compose.langfuse.yml down

eval-langfuse: db  ## offline eval, recorded in the local Langfuse (traces, dataset, experiment, scores)
	cd backend && $(LANGFUSE_LOCAL) LLM_PROVIDER=mock JUDGE_PROVIDER=mock uv run python -m evals.run --out evals/reports/langfuse

langfuse-check:    ## ask the Langfuse API whether the last eval-langfuse run arrived
	cd backend && $(LANGFUSE_LOCAL) uv run python scripts/langfuse_check.py evals/reports/langfuse/latest.json
