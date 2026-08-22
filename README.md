# StarCoach — hackathon AI agent

A document-grounded AI agent. FastAPI backend, Vite + React frontend, Postgres
with pgvector, Redis-backed worker for ingestion.

```
backend/     FastAPI. api → worker → agent → ingestion → tools → llm → db → prompts → core,
             enforced by import-linter. Nothing below the api layer may import FastAPI.
frontend/    Vite + React + TypeScript + Tailwind v4 + shadcn/ui, feature-first, en/fa.
.claude/     Rules the coding agent loads: security always, the rest by file path.
```

## Everything at once

```bash
cp backend/.env.example backend/.env && docker compose up --build
```

Put your key in `backend/.env` first. `LLM_API_KEY` is required — the app
refuses to boot without it, which is the point. Leave `LLM_BASE_URL` empty for
OpenAI, or set it to any OpenAI-compatible gateway.

Frontend on http://localhost:5173, API on http://localhost:8000, docs at `/docs`.
Migrations run automatically when the backend container starts.

## Or locally

Node 22 (`nvm use 22`), Python via `uv`, and the two data services in Docker:

```bash
docker compose up -d db redis
```

```bash
cd backend && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:app --reload
```

```bash
cd backend && uv run arq app.worker.queue.WorkerSettings
```

```bash
cd frontend && pnpm install && pnpm dev
```

Vite proxies `/api` to port 8000, so the browser never learns the backend's
address and there is no CORS preflight in dev.

## How it fits together

Upload a document → it is stored and a job is queued → the worker parses it
(structure-aware, headings and pages survive), chunks it, asks the model for a
one-sentence context prefix per chunk, embeds it, and stores it. Ask a question
→ the agent decides whether to call `search_documents` → hybrid retrieval (dense
pgvector + Postgres full-text, fused with RRF, tenant filtered inside the query)
→ the answer streams back over SSE with the tools it used.

Every run carries a budget: max steps, max tool calls, timeout, max cost. Any
tool marked `requires_confirmation` stops the run and waits for a human.

## Checks

```bash
cd backend && uv run ruff check --fix . && uv run ruff format . && uv run mypy app && uv run lint-imports && uv run pytest -q
```

```bash
cd frontend && pnpm lint && pnpm typecheck && pnpm build
```

## Known gaps

- **No auth.** `get_principal()` in `backend/app/api/deps.py` returns a fixed anonymous principal with tenant `demo`. Every query and every tool already filters by it, so adding auth is that one function — but do it before anything is reachable from the internet.
- **No reranker.** `rag.md` asks for a cross-encoder over the fused candidates. Retrieval is hybrid + RRF only; add reranking before adding anything cleverer.
- **No eval set.** Build `evals/golden.jsonl` before tuning chunking or prompts, or you are guessing.
- Rate limiting is in-process (correct for one uvicorn worker) and base images are pinned by tag, not digest.
