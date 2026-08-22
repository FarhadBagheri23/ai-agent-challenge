"""The conversation list, stored per account rather than per browser.

What is kept here is the *rendered* transcript, so signing in on a second
device shows the same sidebar. The agent's own history is a separate thing,
lives in Redis under a TTL, and is what actually reaches a model - nothing on
these routes is ever replayed into a prompt.

Every query is scoped by principal inside the SQL, and a row that is not yours
is a 404 rather than a 403.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status

from app.agent.memory import ConversationMemory
from app.api.deps import DbDep, PrincipalDep, RedisDep, get_principal, rate_limit
from app.api.schemas import ConversationIn, ConversationList, ConversationOut, ConversationSummary
from app.db import conversations

MAX_PAGE_SIZE = 100

router = APIRouter(
    prefix="/conversations",
    tags=["conversations"],
    # Auth at construction, so a route added later cannot forget it.
    dependencies=[Depends(get_principal), Depends(rate_limit)],
)


@router.get("", response_model=ConversationList)
async def list_conversations(
    session: DbDep,
    principal: PrincipalDep,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ConversationList:
    rows, total = await conversations.recent(session, principal.id, limit, offset)
    return ConversationList(
        items=[ConversationSummary.model_validate(row) for row in rows], total=total
    )


@router.get("/{conversation_id}", response_model=ConversationOut)
async def get_conversation(
    session: DbDep,
    principal: PrincipalDep,
    conversation_id: Annotated[UUID, Path()],
) -> ConversationOut:
    found = await conversations.by_id(session, principal.id, conversation_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such conversation.")
    return ConversationOut.model_validate(found)


@router.put("/{conversation_id}", response_model=ConversationOut)
async def save_conversation(
    body: ConversationIn,
    session: DbDep,
    principal: PrincipalDep,
    conversation_id: Annotated[UUID, Path()],
) -> ConversationOut:
    """Idempotent upsert, because the client already knows the id.

    The same uuid keys the agent's memory in Redis, so letting the client mint
    it is what keeps the two halves of one conversation pointing at each other.
    An id that belongs to someone else writes nothing and reads as a 404.
    """
    saved = await conversations.upsert(
        session,
        conversation_id=conversation_id,
        tenant_id=principal.tenant_id,
        principal_id=principal.id,
        title=body.title,
        turns=body.turns,
    )
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such conversation.")
    return ConversationOut.model_validate(saved)


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    session: DbDep,
    redis: RedisDep,
    principal: PrincipalDep,
    conversation_id: Annotated[UUID, Path()],
) -> Response:
    """Deletes both halves.

    Dropping the row without clearing Redis would leave the agent still
    remembering a conversation the user believes they deleted - invisible, and
    alive until the TTL. Order matters: the row goes first, because it is what
    proves ownership, and only then is the memory cleared.
    """
    if not await conversations.remove(session, principal.id, conversation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="No such conversation.")
    await ConversationMemory(redis).clear(principal.id, principal.tenant_id, str(conversation_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
