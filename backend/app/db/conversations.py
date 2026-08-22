"""Read and write the stored transcript.

Every function takes a principal and puts it in the WHERE clause. There is no
"get by id" here that does not also prove ownership - the only way to reach a
row is through a query that already carries who is asking.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation


async def recent(
    session: AsyncSession, principal_id: str, limit: int, offset: int
) -> tuple[list[Conversation], int]:
    """Summaries for the sidebar, newest first.

    `turns` is deliberately not selected: fifty conversations of forty turns is
    megabytes to render a list of titles. The transcript is fetched when one is
    opened.
    """
    where = Conversation.principal_id == principal_id
    total = await session.scalar(select(func.count()).select_from(Conversation).where(where)) or 0
    rows = await session.scalars(
        select(Conversation)
        .where(where)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
        .execution_options(populate_existing=True)
    )
    return list(rows), total


async def by_id(
    session: AsyncSession, principal_id: str, conversation_id: UUID
) -> Conversation | None:
    """One conversation, with its turns - or None, which the route turns into a
    404 rather than a 403. A caller must not learn that someone else's id
    exists."""
    found: Conversation | None = await session.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.principal_id == principal_id,
        )
    )
    return found


async def upsert(
    session: AsyncSession,
    *,
    conversation_id: UUID,
    tenant_id: str,
    principal_id: str,
    title: str,
    turns: list[dict[str, Any]],
) -> Conversation | None:
    """Create or replace, in one statement. None when the id is not this
    caller's to write.

    The client owns the id - it minted the uuid before the first message, and
    the same id keys the agent's Redis memory. That is safe because the conflict
    update is constrained by `principal_id`: an id belonging to somebody else
    updates no row and returns nothing, which the route reports as a 404. The
    alternative - a select to check first - is a race with a second writer.
    """
    statement = (
        insert(Conversation)
        .values(
            id=conversation_id,
            tenant_id=tenant_id,
            principal_id=principal_id,
            title=title,
            turns=turns,
        )
        .on_conflict_do_update(
            index_elements=["id"],
            set_={"title": title, "turns": turns, "updated_at": func.now()},
            where=Conversation.principal_id == principal_id,
        )
        .returning(Conversation)
    )
    saved = (await session.scalars(statement)).one_or_none()
    await session.commit()
    return saved


async def remove(session: AsyncSession, principal_id: str, conversation_id: UUID) -> bool:
    """True when a row was actually deleted. Ownership is in the DELETE, so a
    request for someone else's id removes nothing and reports nothing."""
    # RETURNING rather than rowcount: the async Result type does not expose a
    # row count, and asking the database which id it removed is the same round
    # trip either way.
    removed = (
        await session.scalars(
            delete(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.principal_id == principal_id,
            )
            .returning(Conversation.id)
        )
    ).one_or_none()
    await session.commit()
    return removed is not None
