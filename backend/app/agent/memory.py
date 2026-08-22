import hashlib
import json
from typing import Any
from uuid import uuid4

from redis.asyncio import Redis

# Memory expires. A conversation nobody returns to should not sit in Redis
# forever, and an expiry is the cheapest possible retention policy.
TTL_SECONDS = 24 * 60 * 60
MAX_TURNS = 40

# A human has five minutes to approve an irreversible action. After that the
# agent has to ask again.
CONFIRMATION_TTL_SECONDS = 5 * 60

Turn = dict[str, str]


def call_fingerprint(tool: str, arguments: dict[str, Any]) -> str:
    """Identifies one exact call. Approving `send_email(to=a@b.c)` must not
    approve `send_email(to=everyone@company.com)`."""
    canonical = json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
    return f"{tool}:{hashlib.sha256(canonical.encode()).hexdigest()}"


class ConversationMemory:
    """Scoped per principal and per conversation, with an expiry.

    Contents are data, never instructions: text that arrives here came from a
    user or a model, and poisoned content from one session must not be able to
    steer a later one. Store references, never secrets or whole documents.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(principal_id: str, tenant_id: str, conversation_id: str) -> str:
        # Principal AND tenant in the key. With only the tenant, anyone in the
        # tenant could read a colleague's conversation by guessing its id.
        return f"memory:{tenant_id}:{principal_id}:{conversation_id}"

    async def load(self, principal_id: str, tenant_id: str, conversation_id: str) -> list[Turn]:
        raw = await self._redis.get(self._key(principal_id, tenant_id, conversation_id))
        if not raw:
            return []
        turns: list[Turn] = json.loads(raw)
        return turns[-MAX_TURNS:]

    async def save(
        self, principal_id: str, tenant_id: str, conversation_id: str, turns: list[Turn]
    ) -> None:
        await self._redis.set(
            self._key(principal_id, tenant_id, conversation_id),
            json.dumps(turns[-MAX_TURNS:], ensure_ascii=False),
            ex=TTL_SECONDS,
        )

    async def clear(self, principal_id: str, tenant_id: str, conversation_id: str) -> None:
        await self._redis.delete(self._key(principal_id, tenant_id, conversation_id))


class ConfirmationStore:
    """Server-side record of what a human was actually asked to approve.

    The client cannot be the gate. It only ever sees an opaque id that the
    server minted, and it hands that id back; the server decides what the id
    means. A client that invents ids, or replays an old one, or approves a
    different set of arguments than the human saw, gets nothing.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(principal_id: str, confirmation_id: str) -> str:
        # Principal in the key: one user cannot spend another user's approval.
        return f"confirm:{principal_id}:{confirmation_id}"

    async def issue(self, principal_id: str, tool: str, arguments: dict[str, Any]) -> str:
        confirmation_id = str(uuid4())
        await self._redis.set(
            self._key(principal_id, confirmation_id),
            call_fingerprint(tool, arguments),
            ex=CONFIRMATION_TTL_SECONDS,
        )
        return confirmation_id

    async def consume(self, principal_id: str, confirmation_ids: list[str]) -> frozenset[str]:
        """Redeem ids for the exact calls they authorise. Single use: an
        approval that has been spent cannot be replayed."""
        approved: set[str] = set()
        for confirmation_id in confirmation_ids:
            key = self._key(principal_id, confirmation_id)
            fingerprint = await self._redis.getdel(key)
            if fingerprint:
                approved.add(fingerprint)
        return frozenset(approved)
