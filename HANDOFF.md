# Handoff prompt for a new session

Paste one of the two blocks below as the first message of the new session.

---

## English

```
I'm building a RAG/agentic chatbot for Liara (liara.ir) as a hackathon entry.
The problem: Liara's docs are large and growing, users can't find things, so
support tickets pile up. Judging is out of 300 points: answer quality 80, UI/UX
55, agentic+personalization 50, security/reliability/monitoring 50, deployment
on Liara's infra 40, cost optimisation 25.

Work directory: /home/farhad/Desktop/starcoach-hakaton/ai-agent-challenge

READ FIRST: ./PLAN.md — it is the live plan and a record of what has been
measured. Also ../CLAUDE.md, ./CLAUDE.md and ../.claude/rules/security.md.

Stack: FastAPI + Pydantic v2 + async SQLAlchemy + Postgres 17/pgvector + Redis
+ arq worker; React 19 + Vite + Tailwind v4 + shadcn frontend (en/fa). Layered
architecture enforced by `uv run lint-imports`.

## Done and verified

Phase 0 — model selection. The AvalAI key (gateway https://api.avalai.ir/v1) is
scoped per model; /v1/models lists all 385 regardless, so probe, don't read.
Enabled: gemini-2.5-flash, gemini-3.5-flash, gpt-5.4-mini,
gemini-3.1-flash-lite, gpt-5.4-nano, gemini-embedding-001.
semantic-ranker-fast-004 is still 403, so no reranker.
Benchmarked on grounded Persian doc Q&A: chose gpt-5.4-mini for answers,
gemini-3.1-flash-lite for routing/ingest, gemini-embedding-001 at 768 dims
(Matryoshka truncation works via the `dimensions` argument).
REJECTED gemini-3.5-flash: it leaks English chain-of-thought into the Persian
answer and spends 7.6x the output tokens.

Phase 1 — retrieval fixes. Migrations 0001-0003 applied. Added `source_url` and
`service` to documents and chunks, moved vectors to 768 dims, and fixed a real
bug where `Embedder` never sent `dimensions` so every ingest would have failed.
The lexical arm now ORs the query's lexemes instead of ANDing them
(`any_lexeme` in app/db/vector_store.py): `websearch_to_tsquery` ANDs every
term, so a natural Persian question made words like «چطور» and «شوم»
mandatory and matched 1 of 7 real questions; OR-ing takes it to 6 of 7.
NOTE: 'simple' vs 'english' text-search config made NO measured difference on
this corpus — the English stemmer is a no-op on Persian and both preserve
`liara.json`/`ENOENT` identically. The AND/OR bug was the real problem.

Phase 2 — ingestion, verified on 40 pages. Liara publish their whole docs site
as markdown for LLMs: index at https://docs.liara.ir/all-links-llms.txt (1143
links), each page at /llms/<service>/<path>.md with the human URL on line 1. So
citations are free and there is no HTML/MDX to parse. app/ingestion/liara.py
does index parsing, an egress allowlist (docs.liara.ir only), page cleaning and
upsert; `crawl_liara_docs` is an arq task; scripts/crawl_docs.py runs it
directly. Result: 40 documents, 241 chunks, 0 failures, 0 pollution, 9 services.
Retrieval answers correctly and the service filter works.

## Gotchas that cost real time — do not rediscover these

- EVERY Liara page starts with a UTF-8 BOM. It breaks any `^Original link:`
  anchored match. Test fixtures must include the BOM.
- SQLAlchemy renders `index_where=Column != ""` as a BIND PARAMETER, and
  Postgres cannot match that to a partial index's literal predicate. Use
  `text("source_url <> ''")`. This failed 15 of 20 pages.
- AvalAI rate limits hard. ingest_prefix_concurrency=3, llm_max_retries=5.
- 42% of Liara pages are a single chunk, so the contextual prefix is skipped
  there — there is no "where does this sit" for a one-chunk document.
- Scripts need `PYTHONPATH=.` (the app is not installed into the venv).
- Docker: the user is NOT in the docker group. If compose fails with an
  iptables "No chain/target/match by that name" error, `sudo systemctl restart
  docker`. Postgres also needs a moment after `up -d` or alembic gets a
  connection reset.

## Commands

    cd .../ai-agent-challenge && docker compose up -d db redis
    cd backend
    uv run alembic upgrade head
    uv run pytest -q            # 62 tests, all passing
    uv run ruff check . && uv run mypy app && uv run lint-imports
    PYTHONPATH=. uv run python scripts/check_persian_search.py
    PYTHONPATH=. uv run python scripts/crawl_docs.py --limit 40

## Decide first, then continue

The full 1143-page crawl has NOT been run. With contextual prefixes it is
~2900 rate-limited LLM calls and takes hours; with
CONTEXTUAL_PREFIX_ENABLED=false it is embeddings-only and takes minutes.
The prefix's value on this corpus is UNPROVEN — these pages are short and
already carry title and heading. Recommendation: crawl without prefixes first,
build the eval, then measure whether prefixes move recall before paying.
Re-ingest is idempotent, so enabling them later is a re-run.

## Next: Phase 3 — agentic layer

- `ask_clarification(question, options[])` as a real tool, so an underspecified
  question gets chips instead of a guess.
- `open_ticket(summary, stack, docs_checked[])` with requires_confirmation=True.
  The product framing is a TICKET DEFLECTOR, not a chatbot: when it cannot
  answer, it opens a pre-filled ticket instead of hallucinating.
- Service routing on the cheap model, filling the existing `service` filter.
- Grounding gate. WARNING: the plan originally said "refuse when the top RRF
  score is below a threshold". That does NOT work — every measured RRF score
  sits in 0.030-0.033 because RRF is 1/(60+rank) and encodes rank agreement,
  not relevance. Use dense cosine distance or lexical ts_rank instead, carried
  through fusion. Decide with an eval on the full corpus.
- Then Phase 4 (semantic cache, runs table, /metrics), Phase 5 (RTL frontend),
  Phase 6 (deploy on Liara — their managed Postgres DOES ship pgvector, and
  Liara's own AI gateway is OpenAI-compatible so LLM_BASE_URL can point at it).

Follow the workspace rules: smallest change that works, plan before anything
larger than one file, never commit, report what you did NOT verify.
```

---

## فارسی

```
دارم یک چت‌بات RAG/agentic برای لیارا (liara.ir) به‌عنوان پروژه هکاتون می‌سازم.
صورت مسئله: مستندات لیارا زیاد و در حال رشد است، کاربرها چیزی را که می‌خواهند
پیدا نمی‌کنند و در نتیجه تعداد تیکت‌ها بالا می‌رود. داوری ۳۰۰ امتیاز است:
کیفیت و صحت پاسخ ۸۰، طراحی UI/UX ۵۵، قابلیت‌های Agentic و شخصی‌سازی ۵۰،
امنیت و پایداری و Monitoring ۵۰، استقرار روی زیرساخت لیارا ۴۰، بهینه‌سازی
هزینه ۲۵.

مسیر پروژه: /home/farhad/Desktop/starcoach-hakaton/ai-agent-challenge

اول این‌ها را بخوان: ./PLAN.md که برنامه زنده پروژه و ثبت همه چیزهایی است که
اندازه‌گیری شده. همچنین ../CLAUDE.md و ./CLAUDE.md و ../.claude/rules/security.md

استک: FastAPI + Pydantic v2 + SQLAlchemy async + Postgres 17 با pgvector +
Redis + arq worker؛ فرانت‌اند React 19 + Vite + Tailwind v4 + shadcn (en/fa).
معماری لایه‌ای است و با `uv run lint-imports` اجباری شده.

## چیزهایی که انجام و تأیید شده

فاز ۰ — انتخاب مدل. کلید AvalAI (گیت‌وی https://api.avalai.ir/v1) روی هر مدل
جداگانه محدود می‌شود و /v1/models هر ۳۸۵ مدل را نشان می‌دهد فارغ از دسترسی
واقعی؛ پس باید تست کرد، نه اینکه به لیست اعتماد کرد.
مدل‌های فعال: gemini-2.5-flash، gemini-3.5-flash، gpt-5.4-mini،
gemini-3.1-flash-lite، gpt-5.4-nano، gemini-embedding-001.
مدل semantic-ranker-fast-004 هنوز 403 می‌دهد، پس reranker نداریم.
با بنچمارک روی سؤالات واقعی فارسی از مستندات: gpt-5.4-mini برای پاسخ،
gemini-3.1-flash-lite برای routing و ingest، و gemini-embedding-001 با ۷۶۸ بعد
(کوتاه‌سازی Matryoshka با آرگومان `dimensions` کار می‌کند).
مدل gemini-3.5-flash رد شد: استدلال انگلیسی‌اش را داخل پاسخ فارسی می‌ریزد و
۷.۶ برابر توکن خروجی مصرف می‌کند.

فاز ۱ — اصلاح retrieval. مایگریشن‌های 0001 تا 0003 اعمال شده. ستون‌های
`source_url` و `service` به documents و chunks اضافه شد، بردارها به ۷۶۸ بعد
رفت، و یک باگ واقعی رفع شد که `Embedder` هیچ‌وقت `dimensions` نمی‌فرستاد و
عملاً هر ingest شکست می‌خورد.
حالا بازوی lexical به‌جای AND کردن کلمات، آن‌ها را OR می‌کند
(تابع `any_lexeme` در app/db/vector_store.py): چون `websearch_to_tsquery` همه
کلمات را AND می‌کند، در یک سؤال طبیعی فارسی کلماتی مثل «چطور» و «شوم» اجباری
می‌شدند و فقط ۱ سؤال از ۷ سؤال واقعی جواب می‌گرفت؛ با OR شد ۶ از ۷.
توجه: تفاوت 'simple' و 'english' روی این مجموعه هیچ اثر اندازه‌گیری‌شده‌ای
نداشت — استمر انگلیسی روی فارسی بی‌اثر است و هر دو `liara.json` و `ENOENT` را
یکسان نگه می‌دارند. مشکل اصلی همان AND/OR بود.

فاز ۲ — ingestion، روی ۴۰ صفحه تأیید شد. لیارا کل سایت مستنداتش را به شکل
markdown مخصوص LLM منتشر می‌کند: ایندکس در
https://docs.liara.ir/all-links-llms.txt با ۱۱۴۳ لینک، و هر صفحه در
‎/llms/<service>/<path>.md که در خط اول آدرس صفحه انسانی را دارد. پس citation
مجانی به دست می‌آید و هیچ HTML یا MDX ای برای پارس کردن نیست.
فایل app/ingestion/liara.py کار پارس ایندکس، allowlist خروجی (فقط
docs.liara.ir)، تمیزکاری صفحه و upsert را انجام می‌دهد؛ `crawl_liara_docs` یک
تسک arq است و scripts/crawl_docs.py مستقیم اجرایش می‌کند.
نتیجه: ۴۰ سند، ۲۴۱ chunk، بدون خطا، بدون آلودگی، ۹ سرویس. retrieval درست جواب
می‌دهد و فیلتر service کار می‌کند.

## نکته‌هایی که وقت واقعی گرفتند — دوباره کشفشان نکن

- هر صفحه لیارا با UTF-8 BOM شروع می‌شود و هر regex لنگرزده به
  `^Original link:` را خراب می‌کند. fixture تست هم باید BOM داشته باشد.
- SQLAlchemy عبارت `index_where=Column != ""` را به‌صورت BIND PARAMETER رندر
  می‌کند و Postgres نمی‌تواند آن را با predicate ثابتِ یک partial index تطبیق
  دهد. باید `text("source_url <> ''")` نوشت. همین ۱۵ صفحه از ۲۰ را خراب کرد.
- AvalAI محدودیت نرخ سختی دارد. ingest_prefix_concurrency=3 و
  llm_max_retries=5.
- ۴۲٪ صفحات لیارا فقط یک chunk هستند، پس context prefix برایشان رد می‌شود —
  وقتی سند یک chunk است، «کجا قرار گرفته» معنایی ندارد.
- اسکریپت‌ها به `PYTHONPATH=.` نیاز دارند (پکیج در venv نصب نشده).
- داکر: کاربر عضو گروه docker نیست. اگر compose با خطای iptables
  «No chain/target/match by that name» شکست خورد، `sudo systemctl restart
  docker`. ضمناً بعد از `up -d` باید کمی صبر کرد وگرنه alembic خطای
  connection reset می‌گیرد.

## دستورها

    cd .../ai-agent-challenge && docker compose up -d db redis
    cd backend
    uv run alembic upgrade head
    uv run pytest -q            # ۶۲ تست، همه پاس
    uv run ruff check . && uv run mypy app && uv run lint-imports
    PYTHONPATH=. uv run python scripts/check_persian_search.py
    PYTHONPATH=. uv run python scripts/crawl_docs.py --limit 40

## اول این تصمیم، بعد ادامه

کرال کامل ۱۱۴۳ صفحه هنوز اجرا نشده. با context prefix حدود ۲۹۰۰ فراخوانی
محدودشده به نرخ است و ساعت‌ها طول می‌کشد؛ با CONTEXTUAL_PREFIX_ENABLED=false
فقط embedding است و چند دقیقه طول می‌کشد.
ارزش prefix روی این مجموعه هنوز اثبات نشده — صفحات کوتاه‌اند و از قبل عنوان و
heading دارند. پیشنهاد: اول بدون prefix کرال کن، eval را بساز، بعد اندازه بگیر
که prefix واقعاً recall را بهتر می‌کند یا نه. ingest مجدد idempotent است، پس
روشن کردنش بعداً فقط یک اجرای دوباره است.

## بعدی: فاز ۳ — لایه Agentic

- ابزار واقعی `ask_clarification(question, options[])` تا وقتی سؤال مبهم است
  به‌جای حدس زدن، گزینه‌ها را به کاربر نشان دهد.
- ابزار `open_ticket(summary, stack, docs_checked[])` با
  requires_confirmation=True. قاب محصول «کاهش‌دهنده تیکت» است نه چت‌بات: وقتی
  نمی‌تواند جواب دهد، به‌جای توهم‌زدن یک تیکت از پیش پرشده باز می‌کند.
- routing سرویس با مدل ارزان، که فیلتر `service` موجود را پر کند.
- دروازه grounding. هشدار: در برنامه اولیه نوشته شده بود «اگر بالاترین امتیاز
  RRF زیر آستانه بود رد کن». این کار نمی‌کند — همه امتیازهای اندازه‌گیری‌شده
  بین ۰.۰۳۰ تا ۰.۰۳۳ بودند، چون RRF برابر 1/(60+rank) است و توافق رتبه را
  نشان می‌دهد نه ربط را. به‌جایش از فاصله کسینوسی dense یا ts_rank لغوی
  استفاده کن که از fusion عبور داده شود. با eval روی کل مجموعه تصمیم بگیر.
- بعد فاز ۴ (کش معنایی، جدول runs، ‎/metrics)، فاز ۵ (فرانت‌اند RTL)، فاز ۶
  (استقرار روی لیارا — Postgres مدیریت‌شده‌شان pgvector دارد، و گیت‌وی AI خود
  لیارا با OpenAI سازگار است پس LLM_BASE_URL می‌تواند به آن اشاره کند).

قوانین ورک‌اسپیس را رعایت کن: کوچک‌ترین تغییری که کار می‌کند، برای هر کاری
بزرگ‌تر از یک فایل اول پلن بده، هیچ‌وقت commit نکن، و آخرش بگو چه چیزهایی را
تأیید نکرده‌ای.
```
