from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Every knob in one place. Required fields have no default, so a missing
    value crashes at boot instead of at 2am."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- required ---------------------------------------------------------
    llm_api_key: str
    database_url: str
    redis_url: str

    # --- model provider ---------------------------------------------------
    # Leave base_url unset for OpenAI. Set it to whatever gateway you are given
    # (AvalAI, Metis, OpenRouter, a local Ollama) - they all speak this protocol.
    llm_base_url: str | None = None
    # Benchmarked 2026-08-21 on grounded Persian doc questions - see PLAN.md.
    # gemini-2.5-flash is the fallback; gemini-3.5-flash is disqualified, it
    # leaks its reasoning into the answer.
    llm_model: str = "gpt-5.4-mini"
    # Cheap model for work that is classification, not writing: intent routing
    # and the one-off context prefix per chunk at ingest.
    router_model: str = "gemini-3.1-flash-lite"
    # Half of Budget.timeout_seconds would be too much to lose to one stall, and
    # 60 was exactly that. Measured with scripts/eval_answers.py: 6 of 24 runs
    # produced no answer at all, every one of them budget_exceeded. AvalAI hangs
    # on roughly one call in twelve and a run makes three or four, so at 60s a
    # single hang left too little of the 120s budget for the rest of the loop.
    # The SDK retries, so this only decides how long a hang costs before it does.
    # Same reasoning as embedding_timeout_seconds, which got this fix first.
    llm_timeout_seconds: float = Field(default=30.0, gt=0)
    # The SDK retries 429s with exponential backoff and honours Retry-After. A
    # whole-site crawl is thousands of calls, so it will meet the rate limit
    # whatever the concurrency; retrying is what carries it through.
    llm_max_retries: int = Field(default=5, ge=0, le=10)
    # Some gateways reject stream_options. Turn this off there: you lose cost
    # tracking, not the run.
    llm_report_usage: bool = True
    # From your provider's price page. Left at 0, cost tracking reports 0 and the
    # step/tool/time budgets are what stop a runaway agent.
    llm_input_usd_per_mtok: float = Field(default=0.0, ge=0)
    llm_output_usd_per_mtok: float = Field(default=0.0, ge=0)

    # Optional second key for embeddings only. Rate quotas are per account, and
    # a whole-site crawl is thousands of embedding calls - on one key it eats
    # the same budget the chat path needs and the demo starts returning 429s.
    # Unset, embeddings use llm_api_key and nothing changes.
    embedding_api_key: str | None = None
    embedding_model: str = "gemini-embedding-001"
    # Separate from llm_timeout_seconds, and much shorter. An embedding call is
    # ~1s; measured, AvalAI hangs on about one in twelve and returns nothing
    # until the timeout fires. At 60s that stall was also on the *query* path -
    # a user asking a question waited a minute for a call that had already
    # failed. Retries cover the hang; the timeout only decides how slowly.
    embedding_timeout_seconds: float = Field(default=15.0, gt=0)
    # Must match the Vector(...) column in the migration. Changing it means a
    # new migration and a re-index, not just an env edit.
    embedding_dimensions: int = Field(default=768, gt=0)

    # --- retrieval --------------------------------------------------------
    retrieval_candidates: int = Field(default=30, gt=0, le=200)
    retrieval_top_k: int = Field(default=5, gt=0, le=20)
    # Cosine distance above which retrieval is treated as off-topic entirely.
    #
    # This is a coarse net, NOT the grounding mechanism. Measured on the full
    # 1135-page corpus (`scripts/check_grounding.py`), the answerable and
    # unanswerable sets OVERLAP: the worst real question scores 0.337 and the
    # closest unanswerable one 0.219, because "چطور روی لیارا قرارداد هوشمند
    # سولیدیتی دیپلوی کنم؟" is a genuine Liara deployment question - the
    # embedding cannot know Liara has no Solidity support. No threshold
    # separates them.
    #
    # What distance does separate is blatantly off-topic: tomorrow's weather
    # scored 0.393 and an AWS billing question 0.451, both clear of every real
    # question. 0.38 catches those two with the worst real question 0.043 below
    # it. That margin is thin and rests on 7 samples - widen the eval before
    # trusting it further, and never lower this to catch the Solidity case.
    # Judging "these docs do not answer this" is the model's job, from the
    # system prompt, having actually read the chunks.
    grounding_max_distance: float = Field(default=0.38, ge=0, le=2)
    # --- answer cache -----------------------------------------------------
    # Cosine distance, so this is 1 - similarity: 0.05 is the "> 0.95 similar"
    # the plan asked for. Measure it with scripts/check_cache.py before moving
    # it - the number that matters is not the hit rate but the FALSE hit rate,
    # because a cache miss costs tokens and a false hit answers the wrong
    # question with no model call left to notice.
    cache_max_distance: float = Field(default=0.05, ge=0, le=2)
    # Cheaper than invalidation: the docs are re-crawled nightly, so an answer
    # older than a day may be describing a page that has changed.
    cache_ttl_hours: float = Field(default=24.0, gt=0)
    cache_enabled: bool = True

    # Contextual retrieval costs one small LLM call per chunk, once, at ingest.
    contextual_prefix_enabled: bool = True
    # Measured on this corpus: 1143 pages produce ~3372 chunks. Concurrency 8
    # trips AvalAI's rate limit hard; this is the knob to turn if the crawl logs
    # fill with 429s.
    ingest_prefix_concurrency: int = Field(default=3, gt=0, le=32)
    # How many documents the crawl embeds and stores at once. The point is not
    # raw parallelism - the median document takes ~2s - it is that AvalAI hangs
    # on roughly one embedding call in twelve until the timeout fires, and
    # serially every one of those stalls the whole crawl.
    ingest_document_concurrency: int = Field(default=8, gt=0, le=32)

    # --- ingestion --------------------------------------------------------
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    chunk_target_chars: int = Field(default=2400, gt=0)  # ~600 tokens
    chunk_overlap_chars: int = Field(default=360, ge=0)  # ~15%

    # --- http -------------------------------------------------------------
    cors_origins: list[str] = ["http://localhost:5173"]
    debug: bool = False
    rate_limit_requests: int = Field(default=20, gt=0)
    rate_limit_window_seconds: float = Field(default=60.0, gt=0)
    # Login is the one endpoint where the attacker supplies the interesting
    # value, so it gets a tighter bucket than everything else.
    login_rate_limit_requests: int = Field(default=5, gt=0)

    # --- accounts and quota -----------------------------------------------
    # How long a login lasts. Not sliding: set once, never extended by use, so a
    # stolen cookie has a ceiling. See app/db/users.py.
    session_ttl_days: float = Field(default=7.0, gt=0)
    # Leave unset. A session cookie without Secure is a session cookie on the
    # wire, so this defaults to on everywhere except a local DEBUG run - where
    # it has to be off or nobody can log in over plain http. Set it explicitly
    # only to override that. See `secure_cookies` below.
    cookie_secure: bool | None = None
    # Every LLM-backed question a user may ask per window. Answers served from
    # the semantic cache do not count - they cost nothing, so charging for them
    # would be theatre. The rolling window means the allowance returns question
    # by question rather than all at once on a Monday.
    weekly_question_limit: int = Field(default=15, gt=0)
    quota_window_days: float = Field(default=7.0, gt=0)

    # --- optional tools ---------------------------------------------------
    # Web search is registered only when a key exists. No key, no tool, no
    # outbound calls - which is also the SSRF answer.
    search_api_key: str | None = None
    search_api_url: str = "https://api.tavily.com/search"

    # --- operations -------------------------------------------------------
    # Gates /metrics and /admin/runs. Unset, both routes 404 - an unconfigured
    # deploy has no admin surface at all rather than an open one. Compared with
    # secrets.compare_digest, so a wrong token takes the same time as a right one.
    admin_token: str | None = None

    # Where a drafted ticket is told to go. Shown to the user, never posted to.
    # Verified 2026-08-21 against liara.ir, which links both /tickets and
    # /tickets/create. The create form is the one a deflected user wants.
    support_url: str = "https://console.liara.ir/tickets/create"

    @property
    def secure_cookies(self) -> bool:
        """Secure unless this is a local debug run.

        Tied to DEBUG rather than left as a bare boolean because the failure
        modes are asymmetric: forgetting to turn it *on* ships sessions in
        clear, forgetting to turn it *off* just breaks localhost. One of those
        is worth defaulting against.
        """
        return not self.debug if self.cookie_secure is None else self.cookie_secure


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from env, not args
