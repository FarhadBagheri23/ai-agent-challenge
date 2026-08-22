import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import PlainTextResponse

from app.api.deps import DbDep, SettingsDep, rate_limit
from app.api.schemas import RunList, RunOut
from app.db import runs

MAX_PAGE_SIZE = 100

# text/plain with this version parameter is what a Prometheus scraper expects.
EXPOSITION = "text/plain; version=0.0.4; charset=utf-8"


def require_admin(
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """404, not 403, and 404 again when no token is configured.

    An unconfigured deployment has no admin surface rather than an open one, and
    a wrong token learns nothing it did not already know. `compare_digest`
    because the comparison is against a secret and `==` returns early.
    """
    expected = settings.admin_token
    presented = (authorization or "").removeprefix("Bearer ").strip()
    if not expected or not secrets.compare_digest(presented, expected):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found.")


# Applied at the router, not per endpoint: a route added later cannot forget it.
router = APIRouter(tags=["ops"], dependencies=[Depends(require_admin), Depends(rate_limit)])


def _exposition(totals: runs.Totals) -> str:
    """Prometheus text format, rendered from one SQL aggregate.

    ponytail: no prometheus-client. These are sums over a table, so they are
    already monotonic, already correct across a restart, and already correct
    with more than one uvicorn worker - which in-process counters are not. The
    library would add a dependency to make those three things worse.
    """
    lines = [
        ("agent_runs_total", "counter", "Agent runs recorded.", totals.runs),
        ("agent_run_errors_total", "counter", "Runs that ended in an error.", totals.errors),
        (
            "agent_cache_hits_total",
            "counter",
            "Runs answered from the semantic cache, costing no tokens.",
            totals.cache_hits,
        ),
        (
            "agent_ungrounded_total",
            "counter",
            "Runs where retrieval found nothing on topic.",
            totals.ungrounded,
        ),
        (
            "agent_input_tokens_total",
            "counter",
            "Prompt tokens billed.",
            totals.input_tokens,
        ),
        (
            "agent_output_tokens_total",
            "counter",
            "Completion tokens billed.",
            totals.output_tokens,
        ),
        ("agent_cost_usd_total", "counter", "USD spent at the provider.", totals.cost_usd),
        (
            "agent_latency_ms_total",
            "counter",
            "Summed run latency; divide by agent_runs_total for the mean.",
            totals.latency_ms,
        ),
    ]
    return "".join(
        f"# HELP {name} {help_text}\n# TYPE {name} {kind}\n{name} {value}\n"
        for name, kind, help_text, value in lines
    )


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics(session: DbDep) -> PlainTextResponse:
    return PlainTextResponse(_exposition(await runs.totals(session)), media_type=EXPOSITION)


@router.get("/admin/runs", response_model=RunList)
async def list_runs(
    session: DbDep,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunList:
    rows, total = await runs.recent(session, limit, offset)
    return RunList(items=[RunOut.model_validate(row) for row in rows], total=total)
