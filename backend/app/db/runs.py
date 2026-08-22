"""Persist and aggregate what a run cost.

`app/agent/executor.py` already counts tokens, cost, tools and latency - it has
to, because the budgets are enforced from those counters. All that was missing
was somewhere for them to land after the process exits.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Run


@dataclass(frozen=True, slots=True)
class Totals:
    """Everything /metrics needs, in one pass over the table.

    Counters, not gauges: each of these only ever grows, which is what Prometheus
    expects and what makes a restart harmless - the sum is recomputed from rows
    that are still there.
    """

    runs: int = 0
    errors: int = 0
    cache_hits: int = 0
    ungrounded: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


async def record(session: AsyncSession, run: Run) -> None:
    """Never let bookkeeping break a run that already succeeded.

    The user has their answer by the time this is called. A failed insert is a
    monitoring problem and belongs in the logs, not in the response - so the
    caller catches, and this stays a plain write.
    """
    session.add(run)
    await session.commit()


async def totals(session: AsyncSession) -> Totals:
    row = (
        await session.execute(
            select(
                func.count(Run.id),
                func.count(Run.id).filter(Run.error_code != ""),
                func.count(Run.id).filter(Run.cache_hit.is_(True)),
                func.count(Run.id).filter(Run.grounded.is_(False)),
                func.coalesce(func.sum(Run.input_tokens), 0),
                func.coalesce(func.sum(Run.output_tokens), 0),
                func.coalesce(func.sum(Run.cost_usd), 0),
                func.coalesce(func.sum(Run.latency_ms), 0),
            )
        )
    ).one()
    return Totals(
        runs=row[0],
        errors=row[1],
        cache_hits=row[2],
        ungrounded=row[3],
        input_tokens=row[4],
        output_tokens=row[5],
        cost_usd=float(row[6]),  # Numeric comes back as Decimal
        latency_ms=row[7],
    )


@dataclass(frozen=True, slots=True)
class Usage:
    """What one principal has spent out of their allowance this window."""

    used: int = 0
    # When the oldest counted run ages out of the window, which in a rolling
    # window is the moment the user actually gets a question back. None when
    # they have spent nothing and there is nothing to wait for.
    resets_at: datetime | None = None


async def usage(session: AsyncSession, principal_id: str, window_days: float) -> Usage:
    """How many questions this principal has asked in the last `window_days`.

    Counted from `runs`, which already records every question with a principal
    and a timestamp - so the quota needs no table, no counter and nothing to
    keep in step with reality. It reads the same rows /metrics does.

    Cache hits are excluded on purpose. A cached answer costs no tokens and no
    provider call, so charging a question for it would be quota theatre; this
    also means the cache makes a user's allowance go further, which is the
    behaviour you want to encourage.

    Filtered in SQL by principal, never fetched and counted in Python.
    """
    window = timedelta(days=window_days)
    since = datetime.now(UTC) - window
    row = (
        await session.execute(
            select(func.count(Run.id), func.min(Run.created_at)).where(
                Run.principal_id == principal_id,
                Run.created_at > since,
                Run.cache_hit.is_(False),
            )
        )
    ).one()
    oldest: datetime | None = row[1]
    return Usage(used=row[0], resets_at=oldest + window if oldest else None)


async def recent(session: AsyncSession, limit: int, offset: int) -> tuple[list[Run], int]:
    """Deliberately not filtered by tenant: an operator watching spend and error
    rate is watching all of it, and a run row carries no question or answer text
    to leak. The tenant filter that matters is the one on `cached_answers`.
    """
    total = await session.scalar(select(func.count()).select_from(Run)) or 0
    rows = await session.scalars(
        select(Run).order_by(Run.created_at.desc()).limit(limit).offset(offset)
    )
    return list(rows), total
