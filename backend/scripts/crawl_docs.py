"""Ingest the Liara documentation.

    PYTHONPATH=. uv run python scripts/crawl_docs.py --limit 20   # prove it first
    PYTHONPATH=. uv run python scripts/crawl_docs.py              # all ~1143

Runs the crawl in this process rather than enqueuing it, so you watch it happen
and Ctrl-C stops it. `ingest` commits per page, so stopping early keeps whatever
finished. The worker registers the same function for scheduled runs.
"""

import argparse
import asyncio

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_sessionmaker
from app.ingestion.liara import sync
from app.llm.client import LLMClient
from app.llm.embeddings import Embedder


async def main(limit: int | None) -> None:
    settings = get_settings()
    configure_logging(settings.debug)
    factory = get_sessionmaker(settings.database_url, settings.debug)

    counts = await sync(
        factory,
        LLMClient(settings, settings.router_model),
        Embedder(settings),
        settings,
        limit=limit,
    )

    for name, value in counts.items():
        print(f"{name:>8}: {value}")


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--limit", type=int, default=None, help="stop after N pages")
asyncio.run(main(parser.parse_args().limit))
