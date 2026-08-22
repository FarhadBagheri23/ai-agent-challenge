---
paths:
  - "backend/**/*.py"
---

# FastAPI backend rules

## Endpoints

- Routers in `app/api/routes/`, one module per resource. Register with a prefix and tags.
- Every route declares `response_model`. Never return an ORM object directly.
- Auth dependency applied at router construction, not per endpoint.
- Path/query params validated with `Annotated[..., Path/Query(...)]` including bounds.
- Long or expensive work goes to a background worker, not the request thread.

## Database

- Async SQLAlchemy 2.0 with `async_sessionmaker`. Session injected via a `Depends` that closes it.
- All schema changes go through an Alembic migration. Never `create_all` outside tests.
- Repositories in `app/db/` return domain objects, not ORM rows.
- Index anything you filter or sort on. Every list endpoint is paginated with a hard max page size.
- No N+1 queries: use `selectinload`/`joinedload` explicitly.

## Config

- One `Settings` class using `pydantic-settings`, instantiated once and injected. No `os.getenv` anywhere else.
- Required settings have no default, so a missing value crashes at boot rather than at 2am.

## Errors

- Domain code raises domain exceptions from the module that owns them.
- One set of handlers in `app/main.py` maps them to status codes and a consistent error body: `{"error": {"code", "message", "correlation_id"}}`.
- Never let a raw exception reach the client.

## Async correctness

- Never call blocking I/O inside `async def`. Use the async client, or `run_in_threadpool`.
- LLM and embedding calls get an explicit timeout and a retry with exponential backoff and a cap.

## Tests

- `pytest-asyncio`, `httpx.AsyncClient` against the app, a throwaway Postgres via testcontainers or a dedicated compose service.
- Fixtures build domain objects with factories, not raw dicts.
