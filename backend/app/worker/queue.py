from typing import ClassVar

from arq import create_pool, func
from arq.connections import ArqRedis, RedisSettings

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.worker.tasks import crawl_liara_docs, ingest_document

QUEUE_NAME = "starcoach"


def redis_settings(url: str) -> RedisSettings:
    return RedisSettings.from_dsn(url)


async def create_queue(url: str) -> ArqRedis:
    """Used by the API to enqueue. The worker builds its own from WorkerSettings."""
    return await create_pool(redis_settings(url), default_queue_name=QUEUE_NAME)


class WorkerSettings:
    """`uv run arq app.worker.queue.WorkerSettings` runs this."""

    functions: ClassVar[list[object]] = [
        ingest_document,
        # A whole-site crawl is 1143 pages; it needs its own ceiling rather than
        # raising the default for every job.
        func(crawl_liara_docs, timeout=4 * 3600, max_tries=1),
    ]
    queue_name = QUEUE_NAME
    redis_settings = redis_settings(get_settings().redis_url)
    max_jobs = 4
    job_timeout = 900  # ingesting a large PDF is slow, but not unbounded

    @staticmethod
    async def on_startup(ctx: dict[str, object]) -> None:
        configure_logging(get_settings().debug)
