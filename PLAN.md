# Liara Docs Agent — implementation plan

Retarget the existing scaffold in this folder to Liara's documentation.
Product framing: a **ticket deflector**, not a chatbot. It answers from the docs
with real citations, asks when the question is underspecified, and when it
genuinely cannot answer it opens a pre-filled ticket instead of hallucinating.

Source of truth: `https://docs.liara.ir/all-links-llms.txt` → ~1500 titled links →
`https://docs.liara.ir/llms/<service>/<path>.md`, plain Persian markdown with
headings intact, 1:1 mappable back to the human page URL.

---

## Phase 0 — verify before writing code

Done 2026-08-21 against the AvalAI key (`https://api.avalai.ir/v1`).

**Gateway facts**

- `/v1/models` lists all 385 models regardless of what the key can reach, so it
  is useless for capability detection. Probe, don't read.
- `gemini-embedding-001`: native 3072 dims, `dimensions=768` truncation honoured
  through the OpenAI-compatible shim → the Phase 1 storage optimisation is on.
- `semantic-ranker-fast-004` is still 403, so reranking stays out of scope.

**Model benchmark** — 5 grounded Persian questions over real doc pages, plus a
refusal case whose answer is deliberately absent from the context:

| model | score | total s | out tok | tool calls | stream |
|---|---|---|---|---|---|
| **gpt-5.4-mini** | 5/5 | **11.0** | **388** | 3/3 | ok |
| gemini-3.1-flash-lite | 5/5 | 13.6 | 294 | 3/3 | ok |
| gemini-2.5-flash | 5/5 | 15.1 | 547 | 3/3 | ok |
| gpt-5.4-nano | 5/5 | 16.7 | 729 | 3/3 | ok |
| gemini-3.5-flash | 5/5 | 16.2 | 2965 | 3/3 | **leaks reasoning** |

All five refused the unanswerable question correctly, so accuracy did not
separate them at this sample size — cost and behaviour did.

**Rejected: `gemini-3.5-flash`.** It emitted English chain-of-thought inside the
Persian answer (`"Let's use the exact title attribute if possible, but the
prompt says"`) and burned 7.6× the output tokens of the winner. Reasoning text
reaching a user is disqualifying for this product.

**Chosen**

- answers → `gpt-5.4-mini` (fastest, near-cheapest output, clean Persian, refuses correctly)
- router + ingest prefixes → `gemini-3.1-flash-lite`
- embeddings → `gemini-embedding-001` at 768 dims
- fallback if `gpt-5.4-mini` misbehaves under the real agent loop → `gemini-2.5-flash`

**Corpus facts** (`all-links-llms.txt` fetched and parsed)

- 1143 links, one regex, 11 services: `ai`, `dbaas`, `dns-management-system`,
  `email-server`, `iaas`, `mirrors`, `object-storage`, `one-click-apps`,
  `overview`, `paas`, `references`.
- Each page carries `Original link: <human url>` on line 1 → `source_url` is free.
- ✅ **Liara's managed PostgreSQL ships `pgvector`** (and PostGIS). The Phase 6
  self-hosted fallback is not needed.

✅ **pgvector verified on the real corpus** (3192 chunks, 35 MB). `vector`
extension present, `embedding` is `vector(768)`, and all eight indexes exist
including `ix_chunks_embedding_hnsw USING hnsw (embedding vector_cosine_ops)
WITH (m=16, ef_construction=64)` and the GIN index on `search`.

The HNSW index **works but is not currently chosen**: measured, a dense query
runs 3.9 ms through the index and 70 ms as a seq scan, yet the planner costs the
seq scan at 584 against HNSW's ~900 and picks it. `ANALYZE` does not change this
— the statistics are current; the planner simply undercharges 3192 × 768-dim
distance computations. Left alone on purpose: 70 ms is ~1% of a response that
already spends ~600 ms embedding and seconds in the LLM, and seq-scan cost grows
linearly while HNSW's is near-flat, so the planner flips on its own at roughly
5k chunks. Do not force it with `enable_seqscan=off`.

## Phase 1 — Persian retrieval (blocker, do first) — CODE DONE, DB CHECK PENDING

Landed: migration `0002`, `TEXT_SEARCH_CONFIG = "simple"` shared by the column
and the query, `source_url` + `service` on both tables, 768-dim vectors,
`Embedder` now sends `dimensions`, citations carry the URL, 10 new tests in
`tests/test_retrieval.py`. 50 tests pass, mypy and ruff clean, layers kept.

Not yet run: `alembic upgrade head` and
`scripts/check_persian_search.py` — both need a live Postgres, and Docker is not
reachable on this machine.


Two lines currently make Persian search near-useless. Postgres has no `persian`
text-search config, so `'english'` stems Persian tokens into noise.

- `app/db/models.py:79` — `to_tsvector('english', content)` → `'simple'`
- `app/db/vector_store.py:52` — `websearch_to_tsquery('english', …)` → `'simple'`

`simple` also preserves exact strings (`liara.json`, `ENOENT`, `503`, `DISK_FULL`),
which is what the lexical half of hybrid search exists for. Cost: English stemming.
Worth it — the corpus is Persian.

Same migration adds to `Chunk`:

- `source_url: str` — the docs.liara.ir page URL, so citations are clickable
- `service: str` — `paas` | `dbaas` | `ai` | `iaas` | `object-storage` | `dns` |
  `email-server` | `one-click-apps`, indexed, used as a retrieval pre-filter

Set `EMBEDDING_DIMENSIONS` and `Settings.embedding_dimensions` to 768 together
(they are already documented as needing to move in lockstep).

**Check:** `tests/test_ingestion.py` gains a case asserting a Persian query
matches a Persian chunk through `hybrid_search`'s lexical arm.

## Phase 2 — ingest Liara's docs — FULL CORPUS INGESTED

**Done: 1135 documents, 3192 chunks, 11 services, 0 failures.** Close to the
~3372 chunks predicted from the 40-page sample. Audited clean: every document
`ready`, 0 empty or off-host `source_url`, 0 empty `service`, 0 BOM leaks, 0
`Original link:` headers, 0 `## all links` footers, 0 null embeddings.
Distribution: paas 842, ai 391, dbaas 291, one-click-apps 245, object-storage
125, email-server 115, iaas 106, references 88, mirrors 42, plus
dns-management-system and overview.

Run without contextual prefixes (`CONTEXTUAL_PREFIX_ENABLED=false`). Their value
on this corpus is still unproven; re-ingest is idempotent, so enabling them is a
re-run whenever an eval justifies the cost.

**Rate limiting is a concurrency problem, not a credit problem.** At
`ingest_document_concurrency=8` the gateway returned `429 Rate limit reached for
requests` five hundred times and lost 237 pages. At **3**, the same remaining
pages went through with **0 failures and 0 429s**. Two fixes went in alongside:
`Embedder` was hardcoding `max_retries=2` and ignoring the `llm_max_retries=5`
setting that exists for exactly this, and `EMBEDDING_API_KEY` now allows a
second key so a crawl cannot eat the quota the live chat path needs.



40 pages ingested: 241 chunks, all documents `ready`, 0 failures, 0 header/footer
pollution, 0 empty `source_url`, 768-dim vectors, 9 services represented.
231/241 chunks carry a context prefix — the 10 without are single-chunk pages,
which is the intended skip. End-to-end retrieval answers correctly: «Agent
چیست؟» returns the Agents page, «tool calling» returns the Tools page, and the
`service` filter scopes as designed.

Three bugs the unit tests could not have found, all fixed:

- `index_where=Document.source_url != ""` rendered as a **bind parameter**, and
  Postgres cannot match a parameterised predicate to a partial index's literal
  one. 15 of 20 pages failed. Now `text("source_url <> ''")`.
- **Every page begins with a UTF-8 BOM**, so `^Original link:` never matched and
  the header was stored as content. The test fixture now carries a BOM.
- AvalAI 429s at concurrency 8 → `ingest_prefix_concurrency=3`,
  `llm_max_retries=5`, and a failed prefix degrades to empty instead of losing
  the page.

Measured: 1143 pages → ~3372 chunks, and **42% of pages are a single chunk**, so
the prefix is skipped there — it can only describe where a chunk sits inside a
larger document.

**The crawl was 33× slower than the work in it, and the cause was not the
embedding model.** Timed over 25 real pages: median document ~2s, but two of the
25 took 66.7s and 62.0s — exactly `llm_timeout_seconds`. AvalAI hangs on roughly
one embedding call in twelve and returns nothing until the timeout fires; the
retry then succeeds. `sync` ingested serially, so every stall was dead time for
the whole crawl: **1.3 docs/min, ~14 hours.**

Ruled out on the way: a long-lived session is *not* the problem. 25 documents
through one shared session, first-5 mean 2.57s vs last-5 mean 2.35s — flat, no
identity-map degradation. The process sat at 3% CPU throughout, which is what
said "blocked on I/O" and pointed at the stall.

Fixed by making the ingest half concurrent (`ingest_document_concurrency=8`,
a session per document) so stalls overlap with other pages' work, and by giving
embeddings their own much shorter `embedding_timeout_seconds=15`. That timeout
was also on the **query** path — a user asking a question waited 60s on a call
that had already failed. **Now 43 docs/min: the full crawl is ~25 minutes.**


Landed: `app/ingestion/liara.py` (index parsing, egress allowlist, page cleaning,
upsert + ingest), `crawl_liara_docs` arq task with its own 4h timeout,
`scripts/crawl_docs.py --limit N`, migration `0003` (partial unique index so a
re-crawl updates instead of duplicating), and 10 tests in
`tests/test_liara_crawl.py`. Context-prefix generation is now concurrent —
serially it was thousands of round trips per crawl.

Not yet run: the crawl itself. Needs Postgres.


New `app/ingestion/liara.py` + an arq task in `app/worker/tasks.py`:

1. `GET all-links-llms.txt` → parse `- [title](url)` lines
2. fetch each `.md` (bounded concurrency, egress allowlist = `docs.liara.ir` only)
3. derive `service` from the path segment, `source_url` from the `.md` URL
4. feed into the existing `parse` → `chunk_sections` → context prefix → embed → store
   pipeline, which already dedupes on `(tenant_id, content_hash)`

`tenant_id` is a fixed `"liara-docs"` for the public corpus. The tenant column
stays — it is what keeps a user's own uploaded files separate from the public docs.

Re-run nightly. Unchanged pages cost nothing (hash match), so the LLM contextual
prefix runs once per page, ever.

**Check:** a test parses a fixture `all-links-llms.txt` and asserts the path →
`(service, source_url)` mapping, no network.

## Phase 3 — agentic layer — CODE DONE, THRESHOLD NOT MEASURED

Landed: `app/tools/clarify.py`, `app/tools/ticket.py`, the `Service` enum and
grounding gate in `app/tools/retriever.py`, `distance` carried through
`fuse`, both tools registered in `build_registry`, a rewritten system prompt,
and 6 new tests. 68 tests pass; ruff, mypy and lint-imports clean.

The system prompt was still addressing the user as "the StarCoach assistant" and
telling the model to cite `[title — section]` while the retriever tool told it
`[title](url)` — two contradictory citation formats in one context. Rewritten
around the ticket-deflector framing, one citation format, and reply-in-the-
user's-language.

**No router call.** The plan wanted a cheap model to pick the service on the
first turn. `service` is an enum argument on `search_documents` instead, filled
by the answering model as it writes the query. Same filter, one fewer round trip
per conversation, nothing to carry in memory. `router_model` still does ingest
prefixes.

**MEASURED, and the gate's premise is wrong.** `scripts/check_grounding.py` on
the full 1135-page corpus, 7 answerable vs 6 unanswerable questions:

| | best-hit cosine distance |
|---|---|
| worst *answerable* — «خطای ENOENT هنگام دیپلوی یعنی چه؟» | **0.3372** |
| closest *unanswerable* — «قرارداد هوشمند سولیدیتی روی لیارا» | **0.2188** |

The sets **overlap**, so no threshold separates them. The Solidity question is
phrased exactly like every real deploy question — «چطور روی لیارا … دیپلوی
کنم» — and the embedding has no way to know Liara does not support Solidity.
This is the second time the plan's grounding signal has failed: first RRF
(rank agreement, not relevance), now cosine distance (topicality, not
answerability).

What distance *does* separate is blatantly off-topic: tomorrow's weather 0.393,
an AWS billing question 0.451, both clear of every real question. So the gate is
kept as a coarse net at **0.38** and is explicitly no longer the grounding
mechanism — judging "these pages do not answer this" is the model's job, from
the system prompt, having read the chunks. The margin is 0.043 on 7 samples;
widen the eval before trusting it further, and never lower it to try to catch
the Solidity case — 0.2188 is below every real question.

If hallucination on unsupported-feature questions shows up in eval, the fix is a
cheap LLM grounding check after retrieval (one `gemini-3.1-flash-lite` call),
not a tuned distance. Phase 4's semantic cache would absorb the repeats.

Also unverified: `settings.support_url` defaults to
`https://console.liara.ir/tickets`, which appears nowhere in the crawled docs.

New tools, each registered in `build_registry` with a Pydantic schema and scopes:

- **`ask_clarification(question, options[])`** — the model calls this instead of
  guessing. "می‌خوام دیپلوی کنم" → Node / Django / Laravel / Docker as chips.
  No new event type: `ToolStartEvent` already streams `arguments` over SSE, so
  the chips render from the event the frontend already receives.
- **`open_ticket(summary, stack, docs_checked[])`** — `requires_confirmation=True`,
  so the server issues the confirmation id and the user clicks yes. Fires only
  when retrieval is ungrounded. Returns a formatted draft; nothing is posted
  anywhere.
- `search_documents` gains an optional `service` enum argument.

Behaviour changes in `app/agent/`:

- **Grounding gate:** ⚠️ the plan said "top RRF score below threshold". That will
  not work. Measured on real queries, every RRF score sits in 0.030–0.033,
  because RRF is `1/(60+rank)` — it encodes *rank agreement between the two
  arms*, not relevance, and a top-of-both-lists hit scores 0.0328 whether it is
  a perfect answer or the least-bad of thirty poor ones.
  Done: `_dense` now selects the cosine distance instead of only ordering by it,
  `fuse` carries it through untouched as `RetrievedChunk.distance`, and
  `is_grounded` reads that. It **fails open** when every chunk's distance is
  `None` — that means only the lexical arm matched, which is the exact-string
  case (`ENOENT`, `liara.json`) the gate must not throw away.
- **Profile in memory:** `{stack, service, plan}` accumulated across turns,
  injected into the prompt so answers use the user's stack, not a generic one.
- **Multi-step:** "دیپلوی جنگو با پستگرس" chains platform doc → DBaaS doc →
  emits a personalised `liara.json` and an ordered step list. No new machinery —
  the ReAct loop and budgets already handle it.
- **Next steps:** 2–3 follow-up chips taken from the sibling pages of the cited
  docs. Zero LLM calls.

**Check:** `tests/test_tools.py` covers the clarification tool's schema, the
ticket tool's confirmation requirement, and that a below-threshold retrieval
produces the ungrounded response.

## Retrieval eval — BUILT AND ACTED ON

`scripts/eval_retrieval.py` + `scripts/eval_questions.json`. `--build N` samples
N pages and has the cheap model write the question a user would arrive with; the
page it came from is the gold answer, so nothing is hand labelled. Re-run any
time — it is the thing that turns "seems better" into a number.

**The hybrid search was worse than deleting the lexical arm.** 60 generated
Persian questions, recall@5:

| strategy | natural language | exact strings |
|---|---|---|
| dense only | **83.3%** | 63.3% |
| lexical only | 20.0% | **100%** |
| both arms, all terms (what we shipped) | 70.0% | 86.7% |
| both arms, dense weighted ×6 | 80.0% | 73.3% |
| **routed: lexical gets only the literals** | **83.3%** | **86.7%** |

Cause, visible on «چطور برنامه جنگو را روی لیارا دیپلوی کنم؟»: `any_lexeme` ORs
every term, so «چطور», «برنامه», «دیپلوی» matched every quick-start page equally
and RRF promoted Go, Angular and Vue **above** the Django page the dense arm had
found. Compounding it, «جنگو» can never match «Django» — users write framework
names in Persian script, the docs write them in Latin.

The arm could not simply be deleted either: on exact strings it is the only one
that works (100% vs dense's 63.3%) — an embedding of `HEADER_X_FORWARDED_HOST`
is nowhere near the page documenting it. So `literal_tokens()` extracts
filenames, SCREAMING_CASE, `--flags` and 4xx/5xx codes, and the lexical arm runs
on those alone, or not at all. Prose goes to dense only, which also saves a
query on most questions.

**`top_k=5` and `candidates=30` are confirmed correct, not just inherited.**
Recall is 83.3% at @5 and still 83.3% at @10, reaching 85.0% only at @15;
`candidates=60` is no better than 30. So the remaining 16.7% is not a depth
problem — the right page is not in the top 30 at all. Raising `top_k` buys
nothing and costs tokens. Fixing that 16.7% means better embeddings, query
expansion for Persian→Latin names («جنگو»→Django), or contextual prefixes —
and the eval now exists to tell you which of those actually pays.

**Scoring bug found and fixed, and it mattered.** Liara publish the same how-to
under every framework — «تنظیم هدرهای امنیتی HTTP» exists under `/paas/vue/`,
`/paas/react/`, `/paas/nextjs/` with identical content and different URLs.
Scoring on the exact URL called those a miss, understating recall by ~8 points.
The eval now groups pages by title. Corrected numbers, recall@5: **routed 90.0%,
dense only 90.0%, all-terms lexical 78.3%** — so the routing fix is worth
**+11.7 points recall@5 and +20 points recall@1** over what was shipping, and
the true miss rate is 6 of 60, not 10. Two of those six are Persian→Latin
transliteration («اپ‌رایت»→Appwrite, «دات‌نت»→.NET).

**Answer quality — script written, NEVER SUCCESSFULLY RUN.**
`scripts/eval_answers.py` drives the real ReAct loop and checks mechanically
(no LLM judge): did it search, did it cite, is every cited URL one retrieval
actually returned, was a Persian question answered in Persian, was an
unanswerable question refused. Two attempts produced no usable numbers — the
first hit AvalAI stalls and the 120s budget, the second ran with Postgres down.
It also had a bug worth keeping in mind: a run that produced no answer was
counted as "did not refuse", turning a gateway outage into a quality metric.
Failed runs are now excluded and reported on their own line. **Run this before
Phase 4 — it is the 80-point axis and the largest unmeasured risk in the
project.**

**Prior claim retracted:** Phase 1 said the AND→OR change took Persian search
from 1/7 to 6/7. That was measured against a single page with no competitors.
On the full 1135-page corpus OR-ing is what made the lexical arm harmful for
prose. Both facts are real; the small test could not see the second.

## Answer eval — RUN PROPERLY, AND IT MOVED

`scripts/eval_answers.py`, 20 answerable + 4 unanswerable, the real ReAct loop.

|  | before | after |
|---|---|---|
| runs that produced no answer | **6/24** | **0/24** |
| searched the docs | 100% | 100% |
| produced a citation | 100% | 100% |
| every citation real | 85.7% | **100%** |
| answered in Persian | 100% | 100% |
| refused the unanswerable | 25.0% | **75.0%** |
| refused an *answerable* one | not measured | **15.0%** |

**The no-answer rate was `llm_timeout_seconds`, and it is fixed.** 60s against a
120s `Budget.timeout_seconds` meant one AvalAI stall — about one call in twelve,
and a run makes three or four — ate half the run's budget before the SDK
retried. At **30s**, zero of 24 runs failed. Same reasoning that already gave
embeddings their own 15s; the chat path had simply never had it applied.

**Two of the three "bad" numbers were scoring bugs, not agent bugs.**

- `refused` required *zero* citations, so the Solidity case — the one
  `check_grounding.py` proved no distance threshold can catch — was scored as a
  failure for answering «مستندات … ندارند» *while linking the pages it checked*.
  Refusing and showing your work is the behaviour we want. Now any explicit
  "the docs do not cover this" counts, cited or not.
- "every citation real" counted `https://console.liara.ir` — the real console,
  which the docs themselves tell users to open — as an invented citation,
  because it compared every link against `url=` attributes that only ever hold
  `docs.liara.ir` pages. Invented **docs** URLs across both runs: **zero**.
  Off-host links are now listed separately instead of scored as hallucinations.
- `refused an answerable one` is new, and exists to keep the refusal phrase list
  honest: widen it carelessly and real answers start reading as refusals.

The remaining unrefused case (ArgoCD) does refuse in prose, using «وجود نداشت»
— the past tense of a phrase the list has in the present. Left as measured
rather than fitted to the data after the fact.

## THE `service` ENUM IS COSTING MORE THAN IT BUYS

The 15% false-refusal rate is not retrieval and not the prompt. Measured, all
three cases:

| question | model passed | page actually lives in |
|---|---|---|
| Next.js + RabbitMQ | `one-click-apps` | `dbaas` |
| تغییر سطح کاربری | `overview` | `references` |
| Django + Imgproxy | `paas` | `one-click-apps` |

Unfiltered, `hybrid_search` returns the gold page at **rank 1 for all three**.
With the service the model chose, all three drop out of the top 5 entirely and
the model correctly reports that the docs do not cover it. On the RabbitMQ
question it searched **twice**, rewording the query both times and keeping the
same wrong filter.

This was invisible until now because `eval_retrieval.py` calls `_dense` and
`_lexical` directly — the 90% recall@5 was **always measured with no service
filter**. The filter's cost only appears on the answer path.

The tool description already says "Leave it out when unsure - a wrong service
finds nothing". The model does not consider itself unsure. Prompt wording is the
weakest available lever; the argument has never been measured to help; and Liara
file how-tos under the *service being integrated*, not the framework the user
names, which is exactly the inference a model cannot make from the question.

**Nothing about the failure mode is subtle: it converts a rank-1 hit into a
refusal, silently.** Do not "improve the prompt" and call it fixed — measure it
with `eval_answers.py`, where the 15% line is.

## THE API WAS SERVING AN EMPTY TENANT — every answer through the UI was a refusal

`get_principal()` returned `tenant_id="demo"`. The crawler wrote all 3192 chunks
under `DOCS_TENANT` = `"liara-docs"`. The tenant filter is inside the SQL exactly
as `security.md` requires, so **every search through the API matched zero rows**,
and the agent then truthfully reported that the documentation did not cover the
question. For every question ever asked through the running app.

Nothing caught it for an entire phase, and the reason is worth keeping:
`eval_retrieval.py`, `eval_answers.py` and `check_grounding.py` each construct
the registry themselves and pass `DOCS_TENANT` directly. A full answer-quality
run scored **100% "searched the docs"** against a corpus the deployed
application could not see. The evals were measuring a code path the product does
not use.

Fixed in `app/api/deps.py`, with `test_the_api_serves_the_tenant_the_corpus_was_
ingested_under` as the regression. That test is one assertion and would have
saved the whole phase.

## SEARCHING IN ENGLISH BREAKS A PERSIAN CORPUS

The model was translating Persian questions into English before searching.
Measured on «خطای ENOENT هنگام دیپلوی یعنی چه؟», counting Liara's
«رفع خطاهای رایج در استقرار» pages in the top 5:

| query | right pages @5 |
|---|---|
| the user's own Persian | **4/5** |
| "ENOENT error during deploy Liara meaning" | 1/5 |
| "liara deploy ENOENT file not found error" | **0/5** |

The last row returns exactly the five pages a real run cited — `paas/update`,
`references/cli/deploy-app`, Static HTML Export, Strapi, BlitzJS — which is how
the cause was confirmed rather than guessed.

`RetrieveArgs.query` said "in the user's own words" and that was not enough. It
now says so in the language the model actually needs to hear it, and the system
prompt says it too. After the change the model searches
`'خطای ENOENT هنگام دیپلوی یعنی چه؟'` verbatim and gets 4/5.

**Also settled: ENOENT is genuinely undocumented.** 0 of 3192 chunks and 0 of
1135 documents contain the string, so refusing it is correct. What was wrong was
refusing it *emptily* - Liara publish per-platform «رفع خطاهای رایج در استقرار»
pages, and "we do not document this term, here is the closest thing we do
publish" is a different and much better answer than "nothing found". The prompt
now asks for that explicitly.

⚠️ One consequence to watch: the improved answer opens with what ENOENT means
("فایل یا مسیر پیدا نشده است"), which is general knowledge and not in the
retrieved pages. It is correct and clearly separated from the cited part, but it
is a step away from strict docs-only grounding. Decide deliberately; do not let
it drift further.

⚠️ `scripts/check_grounding.py` lists this question under *answerable*, and its
0.3372 is the "worst answerable" number the 0.38 gate was justified against. The
term is undocumented, so that label is questionable and the 0.043 margin rests
on it. Re-check before touching the threshold.

## Phase 4 — cost and monitoring — DONE

Landed: `cached_answers` and `runs` tables (migration `0004`),
`app/db/answer_cache.py`, `app/db/runs.py`, cache and run recording wired into
`run_conversation`, `DoneEvent` carrying tokens and duration (mirrored in
`frontend/src/types/api.ts`), `/metrics` and `/admin/runs`, and
`scripts/check_cache.py`. 80 tests pass; ruff, mypy and lint-imports clean.

**The cache threshold is measured, and 0.05 is right.** 60 questions, each
re-asked by the cheap model as a second user would type it:

| threshold | hit | wrong answer served |
|---|---|---|
| 0.03 | 25.0% | 0% |
| **0.05 (shipped)** | **60.0%** | **1.7%** |
| 0.08 | 78.3% | ~5% |
| 0.15 | 91.7% | — |

The plan guessed 30–50%; it is **60%**. The number that decides the threshold is
the other column: a miss costs what an answer already costs, a false hit serves
a confident cited answer to a question nobody asked, with no model call left in
the loop to notice. The one case that would misfire at 0.05 is «تغییر نسخه
برنامه» asked twice in different words — the same question, not a different one.

Same overlap as the grounding gate, for the same reason: the closest *different*
pair (0.0342) is nearer than the *median* rephrasing of the same question
(0.0452). No threshold separates them cleanly. 0.05 sits where the hit rate is
worth the risk, and `check_cache.py` re-settles it any time.

Verified end to end against real Postgres and Redis with the provider faked:
three questions → two provider calls, the repeat served in 16 ms at `steps=0`
with byte-identical text, `hits=1` recorded, other tenants and expired rows
returning nothing.

- `/metrics` renders Prometheus exposition from one SQL aggregate over `runs`.
  **No `prometheus-client` dependency**: these are sums over a table, so they
  are already monotonic, already survive a restart, and are already correct with
  more than one uvicorn worker — none of which in-process counters manage.
- `/metrics` and `/admin/runs` are both behind one router-level dependency
  keyed on `ADMIN_TOKEN`, compared with `compare_digest`. **Unset, both 404** —
  an unconfigured deploy has no admin surface rather than an open one. A run row
  carries no question or answer text, so `/admin/runs` cannot leak a conversation.
- Only answers citing `docs.liara.ir` are cached, which excludes the three
  things that must never be replayed: a clarification put to *this* user, a
  ticket draft quoting their words, and a refusal the next crawl may falsify.
- **Not done: token prices.** `llm_input_usd_per_mtok` and
  `llm_output_usd_per_mtok` are still 0, so every cost reported anywhere —
  `agent_cost_usd_total`, the `runs` rows, the `DoneEvent` — is 0.00. The
  plumbing is real; the price is missing.
- Not doing: the model swap this section used to propose. Phase 0 benchmarked
  `gpt-5.4-mini` as both faster and lighter on output tokens than
  `gemini-2.5-flash`; moving answers to the slower, wordier model to save money
  would cost money.

## Phase 5 — frontend

Existing `features/chat` + `features/knowledge` stay. Additions:

- RTL-first layout, Vazirmatn, dark/light.
- Citations as numbered inline chips → hover shows the excerpt, click opens
  docs.liara.ir with the section anchor.
- Code blocks: language tag + copy button. `liara.json` rendered as a config block.
- Clarification options and next-step suggestions render as clickable chips.
- Conversation list, rename, share a resolved thread.
- Ticket escalation card showing which docs were checked before giving up.

## Phase 6 — deploy on Liara

- Backend + worker as Docker apps, frontend as a static app, three `liara.json`s.
- Redis from Liara DBaaS. Postgres: use managed if it ships `pgvector`, otherwise
  deploy `pgvector/pgvector:pg17` as a Docker app — same day, no design change.
- Point `LLM_BASE_URL` at **Liara's own AI gateway** for the demo. It is
  OpenAI-compatible, so it is one env var on the existing `LLMClient`.
  Deployed on Liara *and* consuming Liara AI.
- Health checks, zero-downtime, `.dockerignore` excluding `.env` and `.git`,
  secrets only at runtime.

---

## Not doing

- No separate vector DB. pgvector is already here and the corpus is ~1500 pages.
- No reranker model. RRF over dense + lexical, plus the service pre-filter, is
  enough at this corpus size. Add a reranker only if eval shows recall@5 is the
  bottleneck.
- No fine-tuning. No knowledge graph. No multi-agent orchestration.
- No auth system beyond what exists. Public docs, per-session tenant.
