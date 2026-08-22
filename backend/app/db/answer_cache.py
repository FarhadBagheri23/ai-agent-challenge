"""Serve a repeated question from the last answer instead of the model.

The whole mechanism is two queries against a table that reuses the pgvector
column type already in this schema. There is no cache server, no serialisation
format and no eviction policy: an expiry in the WHERE clause is all three.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import Select, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CachedAnswer

# Only answers that cite the documentation are worth keeping. This excludes the
# three things that must never be replayed: a clarification question (the reply
# depends on what the user picks), a ticket draft (it quotes this user's words),
# and a refusal or an error (both are cheap to produce again, and one of them
# may stop being true after the next crawl).
DOCS_HOST = "docs.liara.ir"


def is_cacheable(answer: str) -> bool:
    return DOCS_HOST in answer


def nearest_statement(
    tenant_id: str, embedding: list[float], max_distance: float, cutoff: datetime
) -> Select[tuple[UUID, str]]:
    """The nearest previously answered question, if it is near enough.

    Tenant and expiry are both in the SQL. Filtering either in Python would mean
    fetching another tenant's row first, and the whole point of the distance
    bound is that the near-miss it rejects would be a wrong answer served with
    full confidence and no model call left to catch it.

    Separate from the execution so a test can read the SQL without a database,
    the same way `lexical_statement` is in app/db/vector_store.py.
    """
    distance = CachedAnswer.embedding.cosine_distance(embedding)
    return (
        select(CachedAnswer.id, CachedAnswer.answer)
        .where(
            CachedAnswer.tenant_id == tenant_id,
            CachedAnswer.created_at > cutoff,
            distance <= max_distance,
        )
        .order_by(distance)
        .limit(1)
    )


async def lookup(
    session: AsyncSession,
    *,
    tenant_id: str,
    embedding: list[float],
    max_distance: float,
    ttl_hours: float,
) -> str | None:
    cutoff = datetime.now(UTC) - timedelta(hours=ttl_hours)
    row = (
        await session.execute(nearest_statement(tenant_id, embedding, max_distance, cutoff))
    ).first()
    if row is None:
        return None

    # What makes the hit rate measurable later instead of asserted now.
    await session.execute(
        update(CachedAnswer).where(CachedAnswer.id == row.id).values(hits=CachedAnswer.hits + 1)
    )
    await session.commit()
    answer: str = row.answer
    return answer


async def store(
    session: AsyncSession,
    *,
    tenant_id: str,
    question: str,
    embedding: list[float],
    answer: str,
) -> None:
    """No deduplication: `lookup` runs first, so anything close enough to an
    existing row was served from it and never reaches here."""
    session.add(
        CachedAnswer(tenant_id=tenant_id, question=question, embedding=embedding, answer=answer)
    )
    await session.commit()
