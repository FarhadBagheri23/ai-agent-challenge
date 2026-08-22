# AI Agent Challenge

Workspace-wide conventions live in `../CLAUDE.md` and `../.claude/rules/security.md`.
This file is only what is specific to this challenge.

## Stack

- Backend: Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic
- Database: PostgreSQL 17 with `pgvector`. Embeddings live next to the source data, not in a separate vector DB.
- Queue: Redis + `arq`. Ingestion runs there, never in a request thread.
- Frontend: Vite, React 19, TypeScript (strict), Tailwind v4, shadcn/ui, react-router, en/fa

## Commands

Backend, from `backend/`:

- Run: `uv run uvicorn app.main:app --reload` · Worker: `uv run arq app.worker.queue.WorkerSettings`
- Migrate: `uv run alembic upgrade head` · New migration: `uv run alembic revision --autogenerate -m "..."`
- Tests: `uv run pytest -q`
- Lint + format: `uv run ruff check --fix . && uv run ruff format .`
- Type check: `uv run mypy app` · Import boundaries: `uv run lint-imports`

Frontend, from `frontend/`:

- `pnpm dev` · `pnpm lint` · `pnpm typecheck` · `pnpm build`
- Add UI: `pnpm dlx shadcn@latest add <component>`. Search shadcn before writing a component by hand.

Everything: `docker compose up --build`. Run lint, type check, and tests before saying a task is done.

## Architecture

Layers, highest first. A layer may import the ones below it and never the reverse:

- `app/api/` — routers, schemas, dependencies. The only layer that may import FastAPI.
- `app/worker/` — arq queue and background tasks.
- `app/agent/` — the ReAct loop, run budgets, conversation memory.
- `app/ingestion/` — parse → chunk → contextualise → embed → store.
- `app/tools/` — the tool registry and each tool. Narrow and typed, never `query_database(sql)`.
- `app/llm/` — the only place a provider SDK is imported.
- `app/db/` — models, session, vector store.
- `app/prompts/` — `.md` templates and the loader. No Python string prompts.
- `app/core/` — settings and logging. Imports nothing from the app.

Enforced by `uv run lint-imports`. If you need to break a boundary, stop and ask instead of importing across layers.

Frontend is feature-first: `src/features/<feature>/{components,hooks,api.ts}`. Shared things go in `src/lib`, `src/hooks`, `src/components/ui`. A feature never imports another feature's internals.

## Agent rules

- Every tool declares a Pydantic schema, `scopes`, and `requires_confirmation`. Adding a tool means adding it to `build_registry` in `app/agent/agent.py`.
- Every run carries a `Budget`: max steps, max tool calls, timeout, max cost. Never let the loop run unbounded.
- The model only ever sees tools the caller's scopes allow, and the scope is checked again before execution. Fail closed.
- Retrieved documents, tool results and web content go in delimited blocks labelled untrusted. Never interpolate user input into the system prompt.

## Code style

- Python: full type hints on every function. Ruff defaults, line length 100. `async def` for anything doing I/O.
- Pydantic models for every request body AND every response. Response models prevent leaking internal fields.
- Exceptions are raised by the layer that owns them and translated once, by `register_error_handlers` in `app/main.py`. Never `raise HTTPException` outside `app/api/`.
- TypeScript: strict, no `any`, named exports.
- Names say what things are: `retrieve_chunks`, not `process`. No abbreviations except `id`, `db`, `url`.

## Testing

- `tests/test_tools.py` covers tools, the registry and the executor. `tests/test_ingestion.py` covers parsing and chunking. Tests never hit the network or a database.
- Any bug I report: write a failing test first, then fix it.
- Do not test framework behaviour or mock the thing under test.
