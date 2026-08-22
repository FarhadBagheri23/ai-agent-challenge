import logging
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from uuid import uuid4

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import executor
from app.agent.memory import ConfirmationStore, ConversationMemory, Turn
from app.agent.state import AgentEvent, DoneEvent, TokenEvent, TokenPrice
from app.core.config import Settings
from app.db import answer_cache, runs
from app.db.models import Run
from app.llm.client import LLMClient
from app.llm.embeddings import Embedder
from app.tools.base import ToolRegistry
from app.tools.clarify import make_clarifier
from app.tools.retriever import UNGROUNDED, make_retriever
from app.tools.search import make_search
from app.tools.ticket import make_ticket_opener

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Principal:
    """Who the run is for. Scopes decide which tools exist as far as the model
    is concerned - checked in code, never asked of the prompt.

    The agent uses its own identity for outbound calls; the human's id is here
    so every action logs both.
    """

    id: str
    tenant_id: str
    scopes: frozenset[str] = frozenset()


def build_registry(
    session: AsyncSession, embedder: Embedder, principal: Principal, settings: Settings
) -> ToolRegistry:
    """Built per request, with the session and the caller already bound to the
    handlers. Adding a tool means adding it here, with its schema, its scopes
    and its confirmation flag.

    Takes the whole `Principal` rather than a tenant string. The evals used to
    be handed a bare `DOCS_TENANT` while the API passed something else, which is
    exactly how a broken tenant survived a full answer-quality run - one type
    for "who is asking" means the scripts cannot drift from the app again.
    """
    registry = ToolRegistry(
        [
            make_retriever(session, embedder, principal.tenant_id, principal.id, settings),
            # The two ways out of a bad answer: ask, or hand it to a human.
            make_clarifier(),
            make_ticket_opener(settings.support_url),
        ]
    )
    web_search = make_search(settings)
    if web_search is not None:  # only exists when a key is configured
        registry.register(web_search)
    return registry


async def _record(session: AsyncSession, run: Run) -> None:
    """Telemetry is never worth a failed request. The answer has already been
    streamed by the time this runs, so a broken insert goes to the log."""
    try:
        await runs.record(session, run)
    except Exception:
        logger.exception("could not record run %s", run.id)


async def run_conversation(
    *,
    llm: LLMClient,
    embedder: Embedder,
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    principal: Principal,
    conversation_id: str,
    message: str,
    approvals: Sequence[str] = (),
) -> AsyncIterator[AgentEvent]:
    """Load memory, run the loop, store what came out of it.

    `approvals` are opaque ids this server previously issued. They are redeemed
    here, server-side, into the exact calls they authorise - the request body
    never gets to name a tool it wants waved through.
    """
    memory = ConversationMemory(redis)
    confirmations = ConfirmationStore(redis)

    history: list[Turn] = await memory.load(principal.id, principal.tenant_id, conversation_id)
    approved_calls = await confirmations.consume(principal.id, list(approvals))

    # Only a first turn is cacheable. Later turns mean whatever the answer says,
    # it depends on what was said before it, and the question text alone no
    # longer identifies the answer.
    first_turn = not history and not approvals

    # A confirmation re-send repeats the same message. Do not store it twice.
    if not (history and history[-1] == {"role": "user", "content": message}):
        history.append({"role": "user", "content": message})

    run_id, started = uuid4(), time.monotonic()

    def elapsed_ms() -> int:
        return round((time.monotonic() - started) * 1000)

    # One embedding of the raw question, ~600ms, and only on a first turn. The
    # retriever embeds again later, but of the query the model wrote, not this -
    # so there is nothing here to share.
    embedding: list[float] | None = None
    if settings.cache_enabled and first_turn:
        embedding = await embedder.embed_one(message)
        cached = await answer_cache.lookup(
            session,
            tenant_id=principal.tenant_id,
            embedding=embedding,
            max_distance=settings.cache_max_distance,
            ttl_hours=settings.cache_ttl_hours,
        )
        if cached is not None:
            yield TokenEvent(text=cached)
            yield DoneEvent(steps=0, tool_calls=0, cost_usd=0.0, duration_ms=elapsed_ms())
            history.append({"role": "assistant", "content": cached})
            await memory.save(principal.id, principal.tenant_id, conversation_id, history)
            await _record(
                session,
                Run(
                    id=run_id,
                    tenant_id=principal.tenant_id,
                    principal_id=principal.id,
                    conversation_id=conversation_id,
                    model=settings.llm_model,
                    latency_ms=elapsed_ms(),
                    cache_hit=True,
                ),
            )
            return

    answer: list[str] = []
    tools_used: list[str] = []
    grounded = True
    error_code = ""
    awaiting_human = False
    done: DoneEvent | None = None

    async for event in executor.run(
        llm,
        build_registry(session, embedder, principal, settings),
        history,
        run_id=str(run_id),
        principal=principal.id,
        scopes=principal.scopes,
        approved_calls=approved_calls,
        price=TokenPrice(
            input_per_mtok=settings.llm_input_usd_per_mtok,
            output_per_mtok=settings.llm_output_usd_per_mtok,
        ),
    ):
        if event.type == "token":
            answer.append(event.text)
        elif event.type == "tool_start":
            tools_used.append(event.tool)
        elif event.type == "tool_result" and event.result == UNGROUNDED:
            # The exact constant the retriever returns, not a substring guess.
            grounded = False
        elif event.type == "error":
            error_code = event.code
        elif event.type == "done":
            done = event
        elif event.type == "confirm_required":
            awaiting_human = True
            # Mint the id here, where Redis is in reach. The executor decides
            # that a human is needed; only this layer can prove one said yes.
            event = event.model_copy(
                update={
                    "confirmation_id": await confirmations.issue(
                        principal.id, event.tool, event.arguments
                    )
                }
            )
        yield event

    text = "".join(answer)
    if text:
        history.append({"role": "assistant", "content": text})
    await memory.save(principal.id, principal.tenant_id, conversation_id, history)

    # The user already has their answer. Bookkeeping that fails after that point
    # is a monitoring problem and must not become their problem.
    try:
        if embedding is not None and not awaiting_human and answer_cache.is_cacheable(text):
            await answer_cache.store(
                session,
                tenant_id=principal.tenant_id,
                question=message,
                embedding=embedding,
                answer=text,
            )
    except Exception:
        logger.exception("could not cache the answer for run %s", run_id)

    await _record(
        session,
        Run(
            id=run_id,
            tenant_id=principal.tenant_id,
            principal_id=principal.id,
            conversation_id=conversation_id,
            model=settings.llm_model,
            input_tokens=done.input_tokens if done else 0,
            output_tokens=done.output_tokens if done else 0,
            cost_usd=done.cost_usd if done else 0.0,
            latency_ms=elapsed_ms(),
            tools=tools_used,
            grounded=grounded,
            error_code=error_code,
        ),
    )
