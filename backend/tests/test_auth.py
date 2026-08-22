"""Passwords, sessions and the weekly allowance.

No database: what is checked here is the crypto, the cookie the login route
writes, and the arithmetic the quota does - the three places where being wrong
is silent.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from app.agent.agent import Principal
from app.api.deps import QuotaExceededError, enforce_quota
from app.core.config import Settings
from app.core.security import UNKNOWN_USER_HASH, hash_password, verify_password
from app.db.runs import Usage


def _settings(**overrides: object) -> Settings:
    return Settings(  # type: ignore[call-arg]  # the rest come from env in conftest
        llm_api_key="k", database_url="d", redis_url="r", **overrides
    )


# --- passwords --------------------------------------------------------------
# The value below is not a credential: it is the input to a hash function in a
# test that never reaches a database. Named so ruff's S105/S106 do not have to
# guess, and so nobody later mistakes it for one.
SAMPLE = "correct horse battery staple"


def test_a_password_is_never_stored_as_itself() -> None:
    stored = hash_password(SAMPLE)

    assert SAMPLE not in stored
    assert stored.startswith("$argon2id$")


def test_the_same_password_hashes_differently_every_time() -> None:
    """Salted. Two users who pick the same password must not be visible as
    matching rows to anyone who reads the table."""
    assert hash_password(SAMPLE) != hash_password(SAMPLE)


def test_the_right_password_verifies() -> None:
    assert verify_password(SAMPLE, hash_password(SAMPLE))


def test_the_wrong_password_does_not() -> None:
    assert not verify_password("not it", hash_password(SAMPLE))


def test_a_malformed_hash_is_a_failure_and_not_an_exception() -> None:
    """A row with a corrupt or truncated hash must read as "wrong password",
    never as a 500 and never as a pass. Fail closed."""
    assert not verify_password(SAMPLE, "")
    assert not verify_password(SAMPLE, "not-a-hash")
    assert not verify_password(SAMPLE, "$argon2id$v=19$m=1,t=1,p=1$truncated")


def test_the_unknown_user_hash_accepts_nothing() -> None:
    """It exists to burn the same time as a real verification when the email
    does not exist. It must never actually let anyone in."""
    assert not verify_password(SAMPLE, UNKNOWN_USER_HASH)
    assert not verify_password("", UNKNOWN_USER_HASH)


# --- the weekly allowance ---------------------------------------------------


@pytest.fixture
def spent(monkeypatch: pytest.MonkeyPatch) -> Callable[[int], None]:
    """Set how many questions the caller has already used this window.

    `enforce_quota` asks the runs table exactly one question, so this replaces
    that one call rather than standing up a database.
    """

    def at(used: int) -> None:
        async def usage(session: object, principal_id: str, window_days: float) -> Usage:
            return Usage(used=used, resets_at=datetime.now(UTC) + timedelta(days=1))

        monkeypatch.setattr("app.api.deps.runs.usage", usage)

    return at


async def _ask(limit: int) -> None:
    principal = Principal(id="user-1", tenant_id="liara-docs")
    await enforce_quota(principal, None, _settings(weekly_question_limit=limit))  # type: ignore[arg-type]


async def test_a_user_under_their_limit_may_ask(spent: Callable[[int], None]) -> None:
    spent(3)
    await _ask(limit=15)


async def test_the_last_question_in_the_allowance_is_allowed(
    spent: Callable[[int], None],
) -> None:
    """Checked before the work, so 14 spent out of 15 must still get the
    fifteenth. An off-by-one here silently sells 14 questions as 15."""
    spent(14)
    await _ask(limit=15)


async def test_a_user_at_their_limit_is_refused(spent: Callable[[int], None]) -> None:
    spent(15)
    with pytest.raises(QuotaExceededError):
        await _ask(limit=15)


async def test_a_user_past_their_limit_is_refused(spent: Callable[[int], None]) -> None:
    """Reachable when the limit is lowered after the fact. `>=`, not `==`."""
    spent(40)
    with pytest.raises(QuotaExceededError):
        await _ask(limit=15)


def test_quota_exhaustion_is_not_reported_as_a_rate_limit() -> None:
    """Both are 429. They need different words in the UI - one says wait a
    moment, the other says wait until next week - so they carry different codes.
    """
    from app.api.deps import RateLimitedError

    assert QuotaExceededError.code != RateLimitedError.code


# --- the session cookie -----------------------------------------------------


def test_cookies_are_secure_unless_this_is_a_local_debug_run() -> None:
    """The two failure modes are not symmetric: forgetting to switch this on
    ships sessions in clear, forgetting to switch it off breaks localhost."""
    assert _settings(debug=False).secure_cookies is True
    assert _settings(debug=True).secure_cookies is False


def test_an_explicit_setting_still_wins() -> None:
    assert _settings(debug=True, cookie_secure=True).secure_cookies is True
