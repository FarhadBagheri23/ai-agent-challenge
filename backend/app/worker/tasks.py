import logging
from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.db.models import Document
from app.db.session import get_sessionmaker
from app.ingestion.liara import sync
from app.ingestion.pipeline import ingest
from app.llm.client import LLMClient
from app.llm.embeddings import Embedder

logger = logging.getLogger(__name__)


async def ingest_document(ctx: dict[str, Any], document_id: str) -> int:
    """Parsing, embedding and storing a document takes minutes and costs money.
    It does not belong in a request thread."""
    settings = get_settings()
    factory = get_sessionmaker(settings.database_url, settings.debug)
    identifier = UUID(document_id)

    async with factory() as session:
        try:
            return await ingest(
                session,
                LLMClient(settings, settings.router_model),
                Embedder(settings),
                settings,
                identifier,
            )
        except Exception as exc:
            logger.exception("ingestion failed", extra={"document_id": document_id})
            await session.rollback()
            # A failed ingest must be visible in the UI, not just in the logs.
            document = await session.get(Document, identifier)
            if document is not None:
                document.status = "failed"
                document.error = str(exc)[:500]
                await session.commit()
            raise


async def crawl_liara_docs(ctx: dict[str, Any], limit: int | None = None) -> dict[str, int]:
    """Re-read docs.liara.ir. Unchanged pages hash the same and cost nothing, so
    this is cheap to repeat and is the thing a nightly schedule would call.

    `limit` exists so a first run can prove the pipeline on twenty pages before
    committing to eleven hundred.
    """
    settings = get_settings()
    factory = get_sessionmaker(settings.database_url, settings.debug)

    # The factory, not a session: sync opens one per document so a stalled
    # embedding does not hold a transaction open across the whole crawl.
    return await sync(
        factory,
        LLMClient(settings, settings.router_model),
        Embedder(settings),
        settings,
        limit=limit,
    )
