"""Who the caller is: the user row, and the login session that points at one.

Two stores, one concern. The user lives in Postgres because it is durable data;
the session lives in Redis because it must be *revocable*, and deleting a key is
the whole of revocation. A signed token would need a denylist to manage the same
trick, which is a second store to get right rather than none.
"""

import secrets

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import UNKNOWN_USER_HASH, verify_password
from app.db.models import User

SESSION_PREFIX = "session:"


async def by_email(session: AsyncSession, email: str) -> User | None:
    # Normalised on the way in, so an address that differs only in case or
    # surrounding whitespace still finds the one row it should.
    found: User | None = await session.scalar(
        select(User).where(User.email == email.strip().lower())
    )
    return found


async def by_id(session: AsyncSession, user_id: str) -> User | None:
    found: User | None = await session.scalar(select(User).where(User.id == user_id))
    return found


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    """The right password for a real account, or None - and the two ways to fail
    take the same time.

    A missing email that skipped the hash would answer in well under a
    millisecond while a real one takes ~50ms, and that difference is a free
    membership oracle for anyone with a list of addresses. Verifying against a
    throwaway hash costs one comparison and closes it.
    """
    user = await by_email(session, email)
    if user is None:
        verify_password(password, UNKNOWN_USER_HASH)
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


class SessionStore:
    """Opaque login sessions in Redis.

    The cookie carries an id and nothing else - no user id, no role, no expiry
    the client could edit, nothing to forge. The server holds the mapping, so
    logging out really ends the session instead of asking the browser nicely.
    """

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(session_id: str) -> str:
        return f"{SESSION_PREFIX}{session_id}"

    async def issue(self, user_id: str, ttl_seconds: int) -> str:
        # 256 bits from a CSPRNG. uuid4 would be 122 and is fine for the
        # five-minute confirmation ids in app/agent/memory.py; a credential that
        # lives for days is worth the stronger draw.
        session_id = secrets.token_urlsafe(32)
        await self._redis.set(self._key(session_id), user_id, ex=ttl_seconds)
        return session_id

    async def read(self, session_id: str) -> str | None:
        """The user id behind a session id, or None.

        Deliberately not sliding: the expiry is set once at login and reading
        never extends it, so a stolen cookie has a hard ceiling rather than one
        that renews itself for as long as it is being used.
        """
        user_id: str | None = await self._redis.get(self._key(session_id))
        return user_id

    async def revoke(self, session_id: str) -> None:
        await self._redis.delete(self._key(session_id))
