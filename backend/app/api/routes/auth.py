"""Sign in, sign out, and who am I.

Two routers on purpose. `router` is public because login is the one endpoint a
signed-out caller must reach; `me_router` carries the auth dependency at
construction, so an endpoint added to it later cannot forget to be protected.
That is the split `backend.md` asks for, kept honest by there being no third
option.
"""

import logging

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    SESSION_COOKIE,
    DbDep,
    NotAuthenticatedError,
    PrincipalDep,
    RedisDep,
    SettingsDep,
    login_rate_limit,
    rate_limit,
)
from app.api.schemas import LoginRequest, MeOut
from app.core.config import Settings
from app.db import runs, users
from app.db.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    # Auth at construction, not per endpoint: a route added here later is
    # protected whether or not whoever adds it remembers.
    dependencies=[Depends(rate_limit)],
)


async def _me(session: AsyncSession, user: User, settings: Settings) -> MeOut:
    spent = await runs.usage(session, str(user.id), settings.quota_window_days)
    return MeOut(
        email=user.email,
        display_name=user.display_name,
        used=spent.used,
        # Clamped: a limit lowered after someone had already spent more than the
        # new allowance would otherwise report a negative number to the UI.
        remaining=max(settings.weekly_question_limit - spent.used, 0),
        limit=settings.weekly_question_limit,
        resets_at=spent.resets_at,
    )


@router.post("/login", response_model=MeOut, dependencies=[Depends(login_rate_limit)])
async def login(
    body: LoginRequest,
    response: Response,
    session: DbDep,
    redis: RedisDep,
    settings: SettingsDep,
) -> MeOut:
    """One error for both failures.

    "No such account" and "wrong password" are the same 401 with the same
    message, because telling them apart hands over a list of who has an account.
    `users.authenticate` also makes them take the same amount of time.
    """
    user = await users.authenticate(session, body.email, body.password)
    if user is None:
        # The email is not logged. A rejected login is usually a typo'd password
        # against a real address, and that pair does not belong in a log file.
        logger.info("login rejected")
        raise NotAuthenticatedError

    ttl_seconds = int(settings.session_ttl_days * 24 * 60 * 60)
    session_id = await users.SessionStore(redis).issue(str(user.id), ttl_seconds)

    response.set_cookie(
        SESSION_COOKIE,
        session_id,
        max_age=ttl_seconds,
        httponly=True,  # unreadable from JavaScript, so XSS cannot steal it
        secure=settings.secure_cookies,
        samesite="strict",  # never sent from another site: the CSRF answer
        path="/api",  # the only path with any use for it
    )
    logger.info("login accepted", extra={"principal": str(user.id)})
    return await _me(session, user, settings)


@me_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request, response: Response, redis: RedisDep, principal: PrincipalDep
) -> None:
    """Real revocation, not just a cleared cookie.

    The session row is deleted server-side, so a cookie copied before logging
    out is already worthless. Clearing the browser's copy afterwards is
    tidiness, not the security property.

    The id is read back from the request rather than taken from the body: the
    principal was resolved from this cookie, so this is the session to end, and
    a client cannot ask us to revoke someone else's.
    """
    session_id = request.cookies.get(SESSION_COOKIE, "")
    if session_id:
        await users.SessionStore(redis).revoke(session_id)
    response.delete_cookie(SESSION_COOKIE, path="/api")
    logger.info("logout", extra={"principal": principal.id})


@me_router.get("/me", response_model=MeOut)
async def me(session: DbDep, settings: SettingsDep, principal: PrincipalDep) -> MeOut:
    """The signed-in user and their remaining allowance, in one call.

    The quota lives here rather than on an endpoint of its own because the
    header shows both together, and a second round trip to render one line
    would be a request per page load for nothing.
    """
    user = await users.by_id(session, principal.id)
    if user is None:
        raise NotAuthenticatedError
    return await _me(session, user, settings)
