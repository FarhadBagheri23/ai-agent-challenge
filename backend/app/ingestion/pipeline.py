import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import Chunk as ChunkRow
from app.db.models import Document
from app.ingestion.chunker import Chunk, chunk_sections
from app.ingestion.parser import parse
from app.llm.client import LLMClient, LLMError
from app.llm.embeddings import Embedder
from app.prompts.loader import render

logger = logging.getLogger(__name__)

# How much of the document the context-prefix call gets to see. Enough to place
# a chunk, small enough that ingesting a book does not cost a fortune.
CONTEXT_WINDOW_CHARS = 8000

# Concurrency for the prefix calls lives in Settings.ingest_prefix_concurrency:
# serially a crawl is thousands of round trips, and too parallel it is a wall of
# 429s.


async def _context_prefix(llm: LLMClient, title: str, document: str, chunk: str) -> str:
    """Contextual retrieval: one or two sentences saying where this chunk sits,
    generated once at ingest and embedded with the content. It is the cheapest
    large win in RAG, and it is cached by virtue of never running twice."""
    prompt = render(
        "contextual_prefix",
        title=title,
        document=document[:CONTEXT_WINDOW_CHARS],
        chunk=chunk,
    )
    return await llm.complete([{"role": "user", "content": prompt}], max_tokens=120)


async def ingest(
    session: AsyncSession,
    llm: LLMClient,
    embedder: Embedder,
    settings: Settings,
    document_id: UUID,
) -> int:
    """parse → chunk → contextualise → embed → store. Returns rows written.

    `llm` is used for one thing only, the context prefix, which is classification
    rather than writing - so callers hand it a client on `router_model`.

    Idempotent: the unique index on (tenant_id, content_hash) means re-ingesting
    a document updates rather than duplicates.
    """
    document = await session.get(Document, document_id)
    if document is None:
        raise ValueError(f"document {document_id} is gone")

    # In a thread: parsing is CPU-bound and would otherwise stall every other
    # job this worker is running.
    sections = await asyncio.to_thread(parse, document.filename, document.content)
    chunks: list[Chunk] = chunk_sections(
        sections, settings.chunk_target_chars, settings.chunk_overlap_chars
    )
    if not chunks:
        document.status = "empty"
        await session.commit()
        return 0

    # Skip anything already stored for this owner with the same hash. Scoped by
    # owner as well as tenant: two users uploading the same file must each get
    # their own chunks, or the second upload silently returns nothing and their
    # document is searchable only for whoever got there first.
    hashes = [chunk.content_hash for chunk in chunks]
    known = set(
        (
            await session.scalars(
                select(ChunkRow.content_hash).where(
                    ChunkRow.tenant_id == document.tenant_id,
                    ChunkRow.owner_id == document.owner_id,
                    ChunkRow.content_hash.in_(hashes),
                )
            )
        ).all()
    )
    fresh = [chunk for chunk in chunks if chunk.content_hash not in known]
    if not fresh:
        document.status = "ready"
        await session.commit()
        return 0

    whole = "\n\n".join(section.text for section in sections)
    prefixes = [""] * len(fresh)
    # A prefix says where a chunk sits in its parent document. When the document
    # is one chunk there is nowhere else for it to sit, and 42% of Liara's pages
    # are one chunk - so this skips ~480 calls that could not have helped.
    if settings.contextual_prefix_enabled and len(fresh) > 1:
        limit = asyncio.Semaphore(settings.ingest_prefix_concurrency)

        async def prefix(text: str) -> str:
            async with limit:
                try:
                    return await _context_prefix(llm, document.title, whole, text)
                # The prefix is an enrichment, not the content. Losing a whole
                # page because one optional call was rate limited is worse than
                # storing the chunk without it. Counted below, never silent.
                except LLMError:
                    logger.warning("context prefix failed", extra={"document_id": str(document.id)})
                    return ""

        prefixes = list(await asyncio.gather(*(prefix(chunk.text) for chunk in fresh)))

    vectors = await embedder.embed(
        [f"{prefix}\n\n{chunk.text}".strip() for prefix, chunk in zip(prefixes, fresh, strict=True)]
    )

    await session.execute(
        insert(ChunkRow)
        .values(
            [
                {
                    "document_id": document.id,
                    "tenant_id": document.tenant_id,
                    # Carried down from the parent so retrieval can enforce
                    # visibility on the row it actually filters.
                    "owner_id": document.owner_id,
                    "title": document.title,
                    "section": chunk.section,
                    "page": chunk.page,
                    "source_url": document.source_url,
                    "service": document.service,
                    "content": chunk.text,
                    "context_prefix": prefix,
                    "embedding": vector,
                    "content_hash": chunk.content_hash,
                }
                for chunk, prefix, vector in zip(fresh, prefixes, vectors, strict=True)
            ]
        )
        .on_conflict_do_nothing(constraint="uq_chunks_owner_hash")
    )
    document.status = "ready"
    await session.commit()

    logger.info(
        "ingested",
        extra={
            "document_id": str(document.id),
            "tenant_id": document.tenant_id,
            "chunks": len(fresh),
            "skipped": len(chunks) - len(fresh),
        },
    )
    return len(fresh)
