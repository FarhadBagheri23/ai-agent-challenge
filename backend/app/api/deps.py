import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from typing import Annotated

from arq.connections import ArqRedis
from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.agent import Principal
from app.core.config import Settings, get_settings
from app.db import runs, users
from app.db.session import session_scope
from app.llm.client import LLMClient
from app.llm.embeddings import Embedder

SettingsDep = Annotated[Settings, Depends(get_settings)]

# The login cookie. httpOnly and sameSite=strict are set where it is issued, in
# app/api/routes/auth.py; this is only the name both ends agree on.
SESSION_COOKIE = "session"


async def get_db(settings: SettingsDep) -> AsyncIterator[AsyncSession]:
    async for session in session_scope(settings):
        yield session


def get_llm(settings: SettingsDep) -> LLMClient:
    return LLMClient(settings)


def get_embedder(settings: SettingsDep) -> Embedder:
    return Embedder(settings)


def get_redis(request: Request) -> Redis:
    redis: Redis = request.app.state.redis
    return redis


def get_queue(request: Request) -> ArqRedis:
    queue: ArqRedis = request.app.state.queue
    return queue


DbDep = Annotated[AsyncSession, Depends(get_db)]
LLMDep = Annotated[LLMClient, Depends(get_llm)]
EmbedderDep = Annotated[Embedder, Depends(get_embedder)]
RedisDep = Annotated[Redis, Depends(get_redis)]
QueueDep = Annotated[ArqRedis, Depends(get_queue)]


class NotAuthenticatedError(Exception):
    code = "not_authenticated"
    message = "Sign in to continue."


class QuotaExceededError(Exception):
    """Out of questions for this window. Distinct from a rate limit: one says
    "slow down", this one says "you have spent your allowance"."""

    code = "quota_exceeded"
    message = "You have used every question in your weekly allowance."


async def get_principal(
    request: Request, session: DbDep, redis: RedisDep, settings: SettingsDep
) -> Principal:
    """The caller, resolved from an opaque cookie. Fails closed at every step.

    The cookie carries a session id and nothing else - no user id, no tenant, no
    scopes. Everything the rest of the request trusts is read from the database
    row that the id points at, so a client cannot widen its own access by
    editing what it stores. A missing, expired or revoked session is a 401.

    This is the one function the whole authorization story rests on: every query
    and every tool already takes its tenant and owner from what it returns.
    """
    session_id = request.cookies.get(SESSION_COOKIE, "")
    if not session_id:
        raise NotAuthenticatedError

    user_id = await users.SessionStore(redis).read(session_id)
    if user_id is None:
        raise NotAuthenticatedError

    user = await users.by_id(session, user_id)
    if user is None:
        # The session outlived the account. Fail closed rather than fall back to
        # anything anonymous.
        raise NotAuthenticatedError

    return Principal(
        id=str(user.id),
        tenant_id=user.tenant_id,
        scopes=frozenset({"documents:read", "documents:write"}),
    )


PrincipalDep = Annotated[Principal, Depends(get_principal)]


async def enforce_quota(principal: PrincipalDep, session: DbDep, settings: SettingsDep) -> None:
    """Applied to the endpoint that calls a model. Counted from `runs`, so there
    is no counter to drift out of step with what actually happened.

    Checked before the work, not after: a user on their last question gets it,
    and the one after that costs the provider nothing.
    """
    spent = await runs.usage(session, principal.id, settings.quota_window_days)
    if spent.used >= settings.weekly_question_limit:
        raise QuotaExceededError


# ponytail: in-process sliding window. Correct for one uvicorn worker, which is
# what a hackathon runs. Swap for Redis the day you run two.
_hits: defaultdict[str, deque[float]] = defaultdict(deque)

# Without this the dict grows one entry per source address, for ever - a slow
# memory exhaustion anyone can drive from a script.
MAX_TRACKED_CLIENTS = 10_000


def _evict_stale(now: float, window: float) -> None:
    for address in [key for key, hits in _hits.items() if not hits or now - hits[-1] > window]:
        del _hits[address]


class RateLimitedError(Exception):
    code = "rate_limited"
    message = "Too many requests. Slow down."


def _consume(client: str, allowed: int, window: float) -> None:
    now = time.monotonic()
    if len(_hits) > MAX_TRACKED_CLIENTS:
        _evict_stale(now, window)
    seen = _hits[client]

    while seen and now - seen[0] > window:
        seen.popleft()
    if len(seen) >= allowed:
        raise RateLimitedError
    seen.append(now)


def _client_of(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request, settings: SettingsDep) -> None:
    """Applied to every endpoint that spends money at a provider."""
    _consume(_client_of(request), settings.rate_limit_requests, settings.rate_limit_window_seconds)


def login_rate_limit(request: Request, settings: SettingsDep) -> None:
    """Tighter, and in its own bucket.

    Sharing the general limiter's counter would mean a few failed logins eat the
    allowance for asking questions, and - worse - that someone could exhaust the
    login budget for every user behind a shared address by asking questions.
    The `login:` prefix keeps the two from spending each other.
    """
    _consume(
        f"login:{_client_of(request)}",
        settings.login_rate_limit_requests,
        settings.rate_limit_window_seconds,
    )
