# Liara Docs Agent — status

Written 2026-08-22, end of the Phases 4–6 session.
Scoring: 300 points — answers 80, UI/UX 55, agentic 50, security/reliability 50,
deploy on Liara 40, cost 25.

**Headline: four real bugs were found and fixed this session, and one of them
meant the running application could not retrieve a single document.**

---

## Done

### Phase 4 — cost and monitoring ✅

| piece | state |
|---|---|
| `cached_answers` + `runs` tables, migration `0004` | applied to the live DB |
| `app/db/answer_cache.py`, `app/db/runs.py` | verified against real Postgres |
| cache wired into `run_conversation` | verified end to end |
| `DoneEvent` gains tokens + duration | mirrored in `frontend/src/types/api.ts` |
| `/metrics` — Prometheus exposition | real aggregates, **no new dependency** |
| `/admin/runs` | real rows, no question/answer text in the response model |
| admin gate | `ADMIN_TOKEN`, `compare_digest`, 404 unset / wrong / prefix |
| `scripts/check_cache.py` | written **and run** |

**Semantic cache, measured** (60 questions, each re-asked by the cheap model as
a second user would type it):

| threshold | hit rate | wrong answer served |
|---|---|---|
| 0.03 | 25.0% | 0% |
| **0.05 (shipped)** | **60.0%** | **1.7%** |
| 0.08 | 78.3% | ~5% |

The plan guessed 30–50%; it is **60%**. The single case that misfires at 0.05 is
«تغییر نسخه برنامه» asked twice in different words — the same question, not a
different one. Same overlap shape as the grounding gate: the closest *different*
pair (0.0342) is nearer than the *median* rephrasing of the same question
(0.0452), so no threshold separates them cleanly.

End-to-end proof (real Postgres + Redis, provider faked): three questions → two
provider calls; the repeat served in **16 ms at `steps=0`** with byte-identical
text; `hits=1` recorded; other tenants and expired rows return nothing.

### Reliability ✅

`llm_timeout_seconds` 60 → **30**. One AvalAI stall used to eat half the 120 s
run budget before the SDK retried.

**Runs that produced no answer: 6/24 → 0/24.**

### Phase 5 — frontend ✅ (built and verified in a browser)

Liara's palette was **measured from the real product**, not guessed:

- `console.liara.ir` — surface `#181818`, elevated `#1F2027`/`#23252D`, brand
  `#87FCC4`, the tint `rgb(135 252 196 / 13%)` as the most-used surface (82
  uses), borders `rgb(255 255 255 / 13%)` at 2px, radii 4px and 12px
- `liara.ir` — the same brand over `#EEEEEE`, gradient
  `linear-gradient(92deg,#87FCC4,#28C1F5)`

One deliberate departure, with the numbers: `#87FCC4` is **14.16:1** on Liara's
ink and **1.08:1** on Liara's own light grey. It is a fill colour, not a text
colour. Light mode keeps the mint for fills and uses `#0B6B60` (5.51:1) wherever
the brand must be read as text. Liara's own muted `#8A8A8A` is 2.98:1 on light
and was replaced with `#5B6470` (5.17:1).

**Fonts** — Vazirmatn + JetBrains Mono, both self-hosted via `@fontsource`
(never a Google Fonts URL: a docs assistant for an Iranian provider cannot
depend on `fonts.googleapis.com` resolving). Liara use the commercial *Yekan
Bakh*, which cannot ship in a repo; Vazirmatn is the closest open equivalent.
Geist was removed.

Components, one job each: `ChatPanel`, `Message`, `Composer`, `EmptyState`,
`Citations` (chip + source list), `Markdown` (the XSS boundary), `RunActivity`
(tool trail + cost footer), `ClarifyChips`, `TicketCard`, plus `lib/sources.ts`
and `lib/preference.ts`.

Verified live in the browser: RTL + `lang=fa` applied **on load**, Vazirmatn
loaded, every token resolving, no horizontal scroll, empty state with four real
Persian questions, user bubble, live tool trail, **clarification chips rendered
and clicked through**, code blocks with language label and copy button, inline
identifiers isolated LTR inside Persian prose, run footer with duration and
tokens, numbered citations and the sources list.

---

## The four bugs

**1. The API served an empty tenant.** `get_principal()` returned `"demo"`; the
crawler wrote all 3192 chunks under `"liara-docs"`. The tenant filter is inside
the SQL exactly as `security.md` requires, so **every search through the API
matched zero rows** and the agent then truthfully reported that the docs did not
cover the question — for every question ever asked through the running app.

Nothing caught it for a whole phase: `eval_retrieval.py`, `eval_answers.py` and
`check_grounding.py` each build the registry themselves and pass `DOCS_TENANT`
directly, so a full answer-quality run scored **100% "searched the docs"**
against a corpus the deployed application could not see. Regression test added.

**2. Searching in English broke the Persian corpus.** Counting Liara's
«رفع خطاهای رایج در استقرار» pages in the top 5 for «خطای ENOENT هنگام دیپلوی»:

| query | right pages @5 |
|---|---|
| the user's own Persian | **4/5** |
| `"ENOENT error during deploy Liara meaning"` | 1/5 |
| `"liara deploy ENOENT file not found error"` | **0/5** |

The last row returns exactly the five pages a real run cited, which is how the
cause was confirmed rather than guessed.

**3. The `service` enum turned rank-1 hits into refusals.** Measured at 15%
false refusals. Liara file how-tos under the service being *integrated*, not the
framework the user names — Next.js + RabbitMQ lives in `dbaas`, Django +
Imgproxy in `one-click-apps` — and the question does not contain that fact.
Unfiltered, retrieval returns all three at rank 1. Argument removed.

**4. The clarification prompt named the wrong axis.** It said "a database
question that does not say which **engine**", so «چطور به PostgreSQL وصل شوم؟»
looked fully specified and the model refused instead of asking. It now names the
platform you connect *from*, and says that five results differing only by
platform are the choices for a clarifying question, not evidence of a gap.

### Answer quality, after the eval scoring was fixed

```
                          before    after
runs with no answer         6/24     0/24
every citation real        85.7%    100.0%     <- 0 invented docs URLs
refused the unanswerable   25.0%     75.0%
refused an ANSWERABLE one     —      15.0%     <- new metric; drove fix #3
```

Two of the three "bad" numbers were **scoring bugs, not agent bugs**: `refused`
required zero citations (so refusing *while showing your work* scored as a
failure), and the hallucination check counted `console.liara.ir` — a real URL
the docs tell users to open — as invented.

---

## Left to do

### Blocking on you

- **Token prices.** `llm_input_usd_per_mtok` / `llm_output_usd_per_mtok` are
  still `0`, so every cost reported — `agent_cost_usd_total`, the `runs` rows,
  the footer under each answer — is a decorative `0.00`. You chose to supply
  AvalAI's per-million-token numbers for `gpt-5.4-mini`; they never arrived.
- **`backend/.env.example` is still permission-denied for me.** It needs
  `ADMIN_TOKEN`, `CACHE_MAX_DISTANCE`, `CACHE_TTL_HOURS`.
- **One judgement call:** the improved ENOENT answer opens by explaining what
  ENOENT means, which is general knowledge rather than retrieved text. Correct
  and clearly separated, but a step away from strict docs-only grounding. Keep
  or forbid?

### Phase 6 — deploy on Liara (40 points) — NOT STARTED

- Three `liara.json` files: backend, worker, static frontend
- Managed Postgres (confirmed to ship `pgvector`) + Redis from DBaaS
- `LLM_BASE_URL` → Liara's own AI gateway: deployed on Liara *and* consuming
  Liara AI, which is worth saying out loud
- Dockerfile is already multi-stage, non-root, `HEALTHCHECK`, no build-time
  secrets — **but the base image is not pinned by digest**, which `security.md`
  requires
- `.dockerignore` excluding `.env` and `.git` needs checking

### Should do before judging

- **Re-run `scripts/eval_answers.py`.** Every number in the table above predates
  the tenant fix, so the false-refusal rate in particular should now be very
  different. ~20 minutes. This is the 80-point axis.
- **The ticket card has never been seen live.** It is built and typed, but no
  run has reached `open_ticket`'s confirmation in the browser.
- Re-check `check_grounding.py`: it lists «خطای ENOENT» as *answerable*, and its
  0.3372 is the "worst answerable" figure the 0.38 gate rests on. The term is
  undocumented, so that label is shaky and the 0.043 margin with it.

### Deliberately not done

- Conversation list / rename / share — CRUD that buys no points against 55 for
  UI/UX when the escalation flow matters more.
- The knowledge panel was not restyled; it inherits the new tokens for free.
- Contextual prefixes — still unproven, still a 25-minute re-ingest to settle.
- Query expansion for Persian→Latin names («اپ‌رایت»→Appwrite, «دات‌نت»→.NET),
  which is 2 of the 6 remaining retrieval misses.

---

## Gates

`uv run pytest -q` → **81 passed** · ruff clean · mypy clean (42 files) ·
`lint-imports` 2 contracts kept · `pnpm typecheck` clean · `pnpm build` clean.
Nothing has been committed — every git command is yours.
