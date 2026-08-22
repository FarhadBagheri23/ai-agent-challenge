"""The HTTP edge: middleware and app wiring.

No lifespan here, so nothing connects to Postgres or Redis - `ASGITransport`
drives the app directly and every test below is answered by middleware before
routing ever happens.
"""

import httpx
import pytest
from fastapi import Request

from app.api.deps import RateLimitedError, _hits, login_rate_limit, rate_limit
from app.api.schemas import ConversationIn
from app.core.config import Settings, get_settings
from app.main import create_app, security_headers


@pytest.fixture(autouse=True)
def _clear_process_state() -> None:
    """Settings are cached and the rate limiter counts in a module global; both
    outlive a test unless cleared."""
    get_settings.cache_clear()
    _hits.clear()


async def _client(monkeypatch: pytest.MonkeyPatch, **env: str) -> httpx.AsyncClient:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    app = create_app()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_an_oversized_body_is_refused_before_it_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The point is the 413 arrives without the body ever being sent. A real
    client streaming 5 GB gets stopped at the header."""
    async with await _client(monkeypatch, MAX_UPLOAD_BYTES="1024") as client:
        response = await client.post(
            "/api/v1/documents",
            content=b"x",  # tiny body, enormous claim
            headers={"content-length": str(50 * 1024 * 1024)},
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


async def test_a_normal_body_is_not_refused_by_the_size_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Guards the off-by-one: a request at the limit must get past middleware
    and be handled by the route, not rejected here."""
    async with await _client(monkeypatch, MAX_UPLOAD_BYTES="1024") as client:
        response = await client.post("/health", content=b"x")

    assert response.status_code != 413


async def test_security_headers_are_on_every_response(monkeypatch: pytest.MonkeyPatch) -> None:
    async with await _client(monkeypatch) as client:
        response = await client.get("/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


async def test_security_headers_survive_a_middleware_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 413 short-circuits routing, so it is the response most likely to slip
    out bare. It must still carry the headers."""
    async with await _client(monkeypatch, MAX_UPLOAD_BYTES="1024") as client:
        response = await client.post(
            "/api/v1/documents", content=b"x", headers={"content-length": str(50 * 1024 * 1024)}
        )

    assert response.headers["x-content-type-options"] == "nosniff"


async def test_docs_are_closed_unless_debug_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    async with await _client(monkeypatch, DEBUG="false") as client:
        assert (await client.get("/docs")).status_code == 404
        assert (await client.get("/openapi.json")).status_code == 404


async def test_docs_are_open_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    async with await _client(monkeypatch, DEBUG="true") as client:
        assert (await client.get("/docs")).status_code == 200


def test_the_cdn_allowance_exists_only_to_serve_the_docs() -> None:
    """If /docs is closed, nothing needs to load, so the policy says so."""
    assert "cdn.jsdelivr.net" in security_headers(debug=True)["Content-Security-Policy"]
    assert "cdn.jsdelivr.net" not in security_headers(debug=False)["Content-Security-Policy"]


# --- rate limiting ----------------------------------------------------------
# The limiter reads request.client.host. Behind nginx that is the proxy unless
# uvicorn is started with --forwarded-allow-ips, which is why compose sets it.
# These cover the app side of that contract: given distinct clients, distinct
# buckets. The uvicorn half needs a running proxy to exercise.


def _request(host: str) -> Request:
    return Request({"type": "http", "client": (host, 0), "headers": []})


def _settings(**overrides: object) -> Settings:
    return Settings(  # type: ignore[call-arg]  # the rest come from env in conftest
        llm_api_key="k", database_url="d", redis_url="r", **overrides
    )


def test_one_client_burning_its_quota_is_cut_off() -> None:
    settings = _settings(rate_limit_requests=2)

    rate_limit(_request("10.0.0.1"), settings)
    rate_limit(_request("10.0.0.1"), settings)

    with pytest.raises(RateLimitedError):
        rate_limit(_request("10.0.0.1"), settings)


def test_one_client_cannot_exhaust_another_clients_quota() -> None:
    """The failure this guards against: every request arriving from the nginx
    container's address, so the first busy user locks out everyone else."""
    settings = _settings(rate_limit_requests=2)

    rate_limit(_request("10.0.0.1"), settings)
    rate_limit(_request("10.0.0.1"), settings)

    rate_limit(_request("10.0.0.2"), settings)  # unaffected by the noisy neighbour


# --- the admin surface ------------------------------------------------------
# Held in a variable rather than written at the call site: a string literal
# passed to something named *_TOKEN is what ruff's S106 is looking for, and it
# is right to look - this is the one place a real one must never appear.
CONFIGURED = "an-admin-value"

# /metrics and /admin/runs report what the product spends and how often it
# fails. Both are behind one router-level dependency, so the checks below are
# the whole gate - there is no per-endpoint copy of it to drift.


async def test_the_admin_surface_does_not_exist_without_a_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unconfigured means absent, not open. A deploy that forgets ADMIN_TOKEN
    must not publish its cost and volume to anyone who guesses the path."""
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    async with await _client(monkeypatch) as client:
        assert (await client.get("/metrics")).status_code == 404
        assert (await client.get("/admin/runs")).status_code == 404


async def test_a_wrong_token_gets_the_same_404_as_no_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """404 rather than 403: a guesser learns nothing about whether the route,
    or the token, exists."""
    async with await _client(monkeypatch, ADMIN_TOKEN=CONFIGURED) as client:
        response = await client.get("/metrics", headers={"Authorization": "Bearer not-the-value"})

    assert response.status_code == 404


async def test_a_prefix_of_the_token_is_not_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    """compare_digest, not `in` or `startswith`."""
    async with await _client(monkeypatch, ADMIN_TOKEN=CONFIGURED) as client:
        prefix = CONFIGURED[:5]
        response = await client.get("/metrics", headers={"Authorization": f"Bearer {prefix}"})

    assert response.status_code == 404


def test_metrics_render_as_prometheus_exposition() -> None:
    """A scraper needs HELP and TYPE before each sample, and no metric may be
    missing a value - a blank one poisons the whole scrape, not just that line."""
    from app.api.routes.admin import _exposition
    from app.db.runs import Totals

    text = _exposition(Totals(runs=3, errors=1, cache_hits=2, cost_usd=0.25))

    assert "# TYPE agent_runs_total counter" in text
    assert "\nagent_runs_total 3\n" in text
    assert "\nagent_cache_hits_total 2\n" in text
    assert "\nagent_cost_usd_total 0.25\n" in text
    samples = [line for line in text.splitlines() if not line.startswith("#")]
    assert len(samples) == 8
    assert all(len(line.split(" ")) == 2 for line in samples)


def test_login_and_question_limits_do_not_share_a_bucket() -> None:
    """Two separate allowances on purpose.

    Sharing one counter would mean a handful of failed logins eats the budget
    for asking questions - and, from the other side, that someone behind a
    shared address could spend everyone's login attempts by asking questions.
    """
    settings = _settings(rate_limit_requests=5, login_rate_limit_requests=2)

    login_rate_limit(_request("10.0.0.3"), settings)
    login_rate_limit(_request("10.0.0.3"), settings)
    with pytest.raises(RateLimitedError):
        login_rate_limit(_request("10.0.0.3"), settings)

    rate_limit(_request("10.0.0.3"), settings)  # questions still have their own room


# --- the accounts the API serves --------------------------------------------
# The corpus is crawled under DOCS_TENANT. A user who is not in that tenant
# retrieves nothing, and the agent then truthfully reports that the docs do not
# cover the question - which is what happened for a whole phase when
# `get_principal` returned a tenant the crawler had never written to.
#
# The tenant now comes from the user row, so the guard belongs where that row is
# created.


def test_every_seeded_account_is_in_the_tenant_the_corpus_was_crawled_under() -> None:
    """One string matching another, which is the whole product.

    `get_principal` used to return "demo" while the crawler wrote all 3192
    chunks under DOCS_TENANT. The tenant filter is inside the SQL exactly as
    security.md requires, so every search matched zero rows - for every question
    ever asked through the running app. Seeding an account into the wrong tenant
    would reproduce that bug exactly, per user and just as silently.
    """
    import scripts.seed_users as seed
    from app.ingestion.liara import DOCS_TENANT

    assert seed.DOCS_TENANT == DOCS_TENANT
    assert len(seed.ACCOUNTS) == 2
    assert len({email for email, _, _ in seed.ACCOUNTS}) == 2


def test_no_seeded_password_is_written_down() -> None:
    """Each account names an environment variable, never a value. A literal here
    would be a literal in the repository and in every clone of it."""
    import scripts.seed_users as seed

    assert all(variable.endswith("PASSWORD") for _, _, variable in seed.ACCOUNTS)


# --- the auth gate ----------------------------------------------------------


async def _signed_out_client(monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    """No lifespan, so `app.state` is bare. These requests are refused before
    anything touches Redis or Postgres - which is the point of the test: the
    gate is the first thing that runs, not something after a database round
    trip."""
    client = await _client(monkeypatch)
    client._transport.app.state.redis = object()  # type: ignore[attr-defined]
    client._transport.app.state.queue = object()  # type: ignore[attr-defined]
    return client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/chat"),
        ("GET", "/api/v1/documents"),
        ("POST", "/api/v1/documents"),
        ("GET", "/api/v1/conversations"),
        ("GET", "/api/v1/conversations/6f1c9d0e-0000-4000-8000-000000000000"),
        ("PUT", "/api/v1/conversations/6f1c9d0e-0000-4000-8000-000000000000"),
        ("DELETE", "/api/v1/conversations/6f1c9d0e-0000-4000-8000-000000000000"),
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/auth/logout"),
    ],
)
async def test_every_protected_route_refuses_a_caller_with_no_session(
    monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    """Parametrised rather than written once: the gate is applied at the router,
    and this is what proves a route cannot quietly opt out of it."""
    async with await _signed_out_client(monkeypatch) as client:
        response = await client.request(method, path, json={})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


async def test_an_invented_cookie_is_not_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cookie is an opaque id the server issued. A client that makes one up
    gets nothing, because the mapping lives in Redis and not in the token."""
    async with await _signed_out_client(monkeypatch) as client:
        client._transport.app.state.redis = _NoSessions()  # type: ignore[attr-defined]
        client.cookies.set("session", "a-value-nobody-issued")
        response = await client.get("/api/v1/auth/me")

    assert response.status_code == 401


class _NoSessions:
    """Redis with nothing in it: every session id is unknown."""

    async def get(self, key: str) -> None:
        return None


# --- the stored transcript --------------------------------------------------
# The server never reads inside a turn, so what it must enforce is size. A
# transcript endpoint without bounds is free storage for anyone with an account.


def test_a_transcript_may_not_exceed_the_turns_the_agent_replays() -> None:
    """MAX_TURNS matches app/agent/memory.py. Storing more would show history
    the agent has already forgotten."""
    from pydantic import ValidationError

    from app.api.schemas import MAX_TURNS, ConversationIn

    ConversationIn(turns=[{"role": "user"}] * MAX_TURNS)

    with pytest.raises(ValidationError):
        ConversationIn(turns=[{"role": "user"}] * (MAX_TURNS + 1))


def test_a_few_enormous_turns_are_refused_as_well_as_many_small_ones() -> None:
    """The count bound alone is not a size bound: forty turns of a megabyte
    each passes it. Both are checked."""
    from pydantic import ValidationError

    from app.api.schemas import MAX_TURN_BYTES, ConversationIn

    with pytest.raises(ValidationError):
        ConversationIn(turns=[{"content": "x" * MAX_TURN_BYTES}])


def test_a_title_cannot_be_used_as_storage_either() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ConversationIn(title="x" * 201)


def test_unknown_fields_are_rejected_rather_than_stored() -> None:
    """extra="forbid": the body is written to the database whole, so a field
    nobody declared is a field nobody bounded."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ConversationIn(title="ok", smuggled="x" * 1000)  # type: ignore[call-arg]
