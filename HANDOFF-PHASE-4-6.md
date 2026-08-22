# Handoff — Liara Docs Agent, Phases 4–6

Paste this as the first message of the new session.

---

```
I'm building a RAG/agentic chatbot for Liara (liara.ir) as a hackathon entry.
Phases 0–3 are done. This session is Phases 4–6.

Work directory: /home/farhad/Desktop/starcoach-hakaton/ai-agent-challenge

READ FIRST: ./PLAN.md — the live plan and the record of everything measured.
Then ../CLAUDE.md, ./CLAUDE.md, ../.claude/rules/security.md.

Judging is 300 points: answer quality 80, UI/UX 55, agentic+personalization 50,
security/reliability/monitoring 50, deployment on Liara 40, cost 25.

Stack: FastAPI + Pydantic v2 + async SQLAlchemy + Postgres 17/pgvector + Redis
+ arq; React 19 + Vite + Tailwind v4 + shadcn (en/fa). Layers enforced by
`uv run lint-imports`.

## State — all verified, not assumed

Corpus: 1135 documents, 3192 chunks, 11 services, 0 failures. Audited clean:
0 empty/off-host source_url, 0 BOM leaks, 0 header/footer pollution, 0 null
embeddings. Ingested WITHOUT contextual prefixes.

pgvector: `vector` ext, `vector(768)`, HNSW index built
(m=16, ef_construction=64) plus GIN on the tsvector. NOTE the HNSW index is
built but the planner picks a seq scan at this corpus size — 3.9ms vs 70ms
measured, but seq-scan cost (584) is below HNSW's (~900) so it wins. ANALYZE
does not change it. Leave it: 70ms is ~1% of a response, and the planner flips
on its own near 5k chunks. Do NOT force it with enable_seqscan=off.

Retrieval, measured on 60 generated Persian questions (recall@5):
  routed (shipping)      90.0%     <- dense, plus lexical ONLY on literals
  dense only             90.0%
  all-terms lexical      78.3%     <- what used to ship
Tools: ask_clarification, open_ticket (requires_confirmation), search_documents
with a `service` enum. Grounding gate at 0.38, coarse only — see below.

Gates: `uv run pytest -q` (73), ruff, mypy, lint-imports — all clean.

## Hard-won facts — do not rediscover these

- AvalAI 429s are a per-account REQUEST-RATE tier, not credit. Recharging does
  nothing. `ingest_document_concurrency=8` → 500×429 and 237 lost pages;
  at 3 → 0 failures. Throttle, don't top up.
- AvalAI also HANGS on ~1 call in 12 until the client timeout. With a serial
  loop each hang stalls everything: the crawl ran at 1.3 docs/min (14 hours)
  until ingest was made concurrent — then 43 docs/min. Embeddings have their
  own `embedding_timeout_seconds=15`; never put a 60s timeout on a query path.
- Long-lived sessions were NOT the crawl's problem. 25 docs through one shared
  session: first-5 mean 2.57s, last-5 2.35s. Flat. 3% CPU is what said
  "blocked on I/O" and found the real cause.
- Every Liara page starts with a UTF-8 BOM. Test fixtures must include it.
- SQLAlchemy renders `index_where=Column != ""` as a BIND PARAMETER and
  Postgres cannot match it to a partial index. Use `text("source_url <> ''")`.
- Scripts need `PYTHONPATH=.`. Docker needs sudo here, but Postgres and Redis
  are usually already up on 5432/6379 — check before touching compose.
- Liara publish the SAME how-to under every framework (identical content,
  different URLs). Any eval scoring exact URLs understates recall by ~8 points.
  eval_retrieval.py groups by title to handle this.

## Two things that are wrong, and must not be quietly "fixed"

1. THE GROUNDING GATE CANNOT DETECT UNGROUNDEDNESS. Measured on the full
   corpus: worst answerable question 0.3372 cosine distance, closest
   UNANSWERABLE 0.2188. The sets OVERLAP. «چطور روی لیارا قرارداد هوشمند
   سولیدیتی دیپلوی کنم؟» is a real Liara deploy question in form, and the
   embedding cannot know Liara has no Solidity support. The gate is now a
   coarse off-topic net only (weather 0.393, AWS billing 0.451 are caught).
   NEVER lower the 0.38 to catch the Solidity case — 0.2188 is below every
   real question, so you would refuse everything. If hallucination shows up,
   the fix is a cheap LLM grounding check, not a tuned threshold.

2. ANSWER QUALITY IS BARELY MEASURED. scripts/eval_answers.py exists and runs
   the real ReAct loop, checking mechanically: did it search, did it cite, are
   all cited URLs ones retrieval actually returned (hallucination), was a
   Persian question answered in Persian, was an unanswerable question refused.
   It has only been run on small samples and the gateway stalls poison runs —
   the script now excludes runs that produced no answer and reports them
   separately, so read that line first. RUN IT PROPERLY BEFORE PHASE 4.
   This is the 80-point axis and it is the biggest open risk.

## Commands

    cd .../ai-agent-challenge && docker compose up -d db redis   # if not up
    cd backend
    uv run alembic upgrade head
    uv run pytest -q && uv run ruff check . && uv run mypy app && uv run lint-imports
    PYTHONPATH=. uv run python scripts/eval_retrieval.py           # recall@k
    PYTHONPATH=. uv run python scripts/eval_answers.py             # answer quality
    PYTHONPATH=. uv run python scripts/check_grounding.py          # threshold
    PYTHONPATH=. uv run python scripts/crawl_docs.py               # idempotent
    INGEST_DOCUMENT_CONCURRENCY=3 CONTEXTUAL_PREFIX_ENABLED=false  # crawl env

## Phase 4 — cost and monitoring (25 + part of 50)

- Semantic cache: `cached_answers` (question, embedding, answer, citations).
  Cosine > 0.95 → return, zero tokens. Reuses pgvector, ~40 lines. Docs Q&A
  repeats heavily. MEASURE the hit rate rather than claiming 30–50%.
- `runs` table: tokens in/out, USD, latency, tools used, cache hit, grounded,
  correlation id. `TokenPrice` in app/agent/state.py already computes cost and
  the executor already logs all of it — this is persistence, not new plumbing.
- `/metrics` Prometheus endpoint; `/admin/runs` behind an admin scope.
- Cheap win already banked: top_k=5 and candidates=30 are measured optimal —
  recall is flat from @5 to @10, so nobody should raise them "for quality".

## Phase 5 — frontend (55)

- RTL-first, Vazirmatn, dark/light.
- Citations as numbered inline chips → hover shows the excerpt, click opens
  docs.liara.ir. Sanitise model output before rendering — LLM output is an XSS
  vector and `open_ticket` echoes user text back.
- ask_clarification renders as CHIPS. No backend work needed: ToolStartEvent
  already streams `{question, options}` over SSE. Event shapes are in
  app/agent/state.py, mirrored in frontend/src/types/api.ts — change both.
- open_ticket renders as a confirmation card; the client sends the
  `confirmation_id` back in `approvals`. The server mints and redeems it; the
  client can never name a tool to wave through.
- Ticket card should show which docs were checked — that is the product story.

## Phase 6 — deploy on Liara (40)

- Backend + worker as Docker apps, frontend static, three liara.json files.
- Managed Postgres DOES ship pgvector (confirmed) — no self-hosted fallback.
- Redis from Liara DBaaS.
- Point LLM_BASE_URL at Liara's own AI gateway: OpenAI-compatible, so it is one
  env var. Deployed on Liara AND consuming Liara AI is worth saying out loud.
- Multi-stage build, non-root USER, pinned digest, .dockerignore excluding .env
  and .git, HEALTHCHECK. Secrets only at runtime.
- EMBEDDING_API_KEY exists so a nightly crawl cannot eat the demo's rate quota.

## Worth doing if time allows

- 6 of 60 questions still miss; 2 are Persian→Latin transliteration («اپ‌رایت»
  →Appwrite, «دات‌نت»→.NET). Query expansion would help, measurable with
  eval_retrieval.py.
- Contextual prefixes were never proven worth it. Re-ingest with
  CONTEXTUAL_PREFIX_ENABLED=true is ~25 min at concurrency 3 plus LLM calls;
  eval_retrieval.py can now settle it. Do not enable them on faith.

Follow the workspace rules: smallest change that works, plan before anything
larger than one file, never commit, report what you did NOT verify.
```
