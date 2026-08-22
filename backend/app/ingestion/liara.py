"""Crawl the Liara documentation.

Liara publish their whole docs site as plain markdown for LLMs: an index at
`all-links-llms.txt` and one `.md` per page, each carrying the human page URL on
its first line. So there is no HTML to scrape and no MDX to parse, and the
citation URL comes free with the content.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from urllib.parse import urlparse
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Document
from app.ingestion.pipeline import ingest
from app.llm.client import LLMClient
from app.llm.embeddings import Embedder

logger = logging.getLogger(__name__)

INDEX_URL = "https://docs.liara.ir/all-links-llms.txt"

# Egress allowlist. Every URL here comes out of a document we did not write, so
# without this the crawler follows whatever a page tells it to and becomes an
# SSRF machine pointed at the metadata endpoint.
ALLOWED_HOST = "docs.liara.ir"

# `- [عنوان](https://docs.liara.ir/llms/paas/about.md)`
INDEX_LINE = re.compile(r"^-\s*\[(?P<title>.+?)\]\((?P<url>https://[^\s)]+\.md)\)\s*$")

# Line 1 of every page: `Original link: https://docs.liara.ir/paas/about/`
ORIGINAL_LINK = re.compile(r"^Original link:\s*(?P<url>\S+)\s*$", re.MULTILINE)

# Boilerplate footer repeated on all ~1143 pages. Left in, it becomes a chunk of
# pure noise on every document and pollutes every retrieval.
FOOTER = re.compile(r"\n##\s*all links\s*\n.*\Z", re.DOTALL | re.IGNORECASE)

PAGE_BYTE_LIMIT = 2 * 1024 * 1024

# Their docs server is doing us a favour. Fetch politely.
FETCH_CONCURRENCY = 8

# The public corpus. Uploads live under the uploading user's own tenant, so this
# is what keeps "the Liara docs" and "my file" apart in every retrieval.
DOCS_TENANT = "liara-docs"


class CrawlError(Exception):
    code = "crawl_failed"
    message = "Could not read the Liara documentation index."


@dataclass(frozen=True, slots=True)
class DocPage:
    title: str
    markdown_url: str
    path: str
    service: str


def _allowed(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == ALLOWED_HOST


def parse_index(body: str) -> list[DocPage]:
    """`- [title](url)` lines into pages, ignoring prose and anything off-host.

    The path segment after `/llms/` names the service (`paas`, `dbaas`, `ai`,
    ...), which is what retrieval later narrows on.
    """
    pages: dict[str, DocPage] = {}
    for line in body.splitlines():
        match = INDEX_LINE.match(line.strip())
        if match is None:
            continue
        url = match["url"]
        if not _allowed(url):
            logger.warning("skipping off-host index entry", extra={"url": url})
            continue
        path = urlparse(url).path.removeprefix("/llms/").removesuffix(".md")
        if not path:
            continue
        # The index lists some pages twice under different titles.
        pages.setdefault(path, DocPage(match["title"].strip(), url, path, path.split("/")[0]))
    return list(pages.values())


def clean_page(body: str) -> tuple[str, str]:
    """Strip the three pieces of scaffolding every page carries.

    Returns the human page URL and the markdown with the `Original link:` header
    and the `## all links` footer removed.

    The BOM is not cosmetic: every page Liara serve begins with one, and it sits
    between the start of the string and `Original link:`, so an anchored match
    silently fails and the header ends up embedded in the first chunk of all
    1143 documents.
    """
    body = body.lstrip("﻿")
    source_url = ""
    match = ORIGINAL_LINK.search(body)
    if match is not None and _allowed(match["url"]):
        source_url = match["url"]
        body = body[: match.start()] + body[match.end() :]
    return source_url, FOOTER.sub("", body).strip()


async def fetch_index(client: httpx.AsyncClient) -> list[DocPage]:
    try:
        response = await client.get(INDEX_URL)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.exception("could not fetch the docs index")
        raise CrawlError from exc
    pages = parse_index(response.text)
    if not pages:
        raise CrawlError("index parsed to zero pages")
    return pages


async def fetch_page(client: httpx.AsyncClient, page: DocPage) -> tuple[str, str] | None:
    """The page's own URL and its cleaned markdown, or None if it is unusable.

    One bad page must not end a 1143-page crawl, so failures are logged and
    skipped rather than raised.
    """
    if not _allowed(page.markdown_url):
        return None
    try:
        response = await client.get(page.markdown_url)
        response.raise_for_status()
    except httpx.HTTPError:
        logger.warning("page fetch failed", extra={"url": page.markdown_url})
        return None
    if len(response.content) > PAGE_BYTE_LIMIT:
        logger.warning("page too large", extra={"url": page.markdown_url})
        return None

    source_url, body = clean_page(response.text)
    if not body:
        return None
    return source_url or f"https://{ALLOWED_HOST}/{page.path}/", body


async def _store(session: AsyncSession, page: DocPage, source_url: str, body: str) -> UUID:
    """Upsert on (tenant, source_url). A re-crawl updates the page in place; the
    chunk-level content hash then decides whether anything is re-embedded."""
    statement = (
        insert(Document)
        .values(
            id=uuid4(),
            tenant_id=DOCS_TENANT,
            title=page.title,
            filename=f"{page.path}.md",  # the .md is what picks the markdown parser
            source_url=source_url,
            service=page.service,
            content=body.encode("utf-8"),
            status="pending",
        )
        .on_conflict_do_update(
            # A literal, not `Document.source_url != ""`. That renders the
            # predicate as a bind parameter, and Postgres cannot prove a
            # parameterised predicate matches the partial index's literal one -
            # every insert fails with "no unique or exclusion constraint
            # matching the ON CONFLICT specification".
            index_where=text("source_url <> ''"),
            index_elements=["tenant_id", "source_url"],
            set_={"title": page.title, "content": body.encode("utf-8"), "status": "pending"},
        )
        .returning(Document.id)
    )
    return (await session.scalars(statement)).one()


async def sync(
    factory: async_sessionmaker[AsyncSession],
    llm: LLMClient,
    embedder: Embedder,
    settings: Settings,
    *,
    limit: int | None = None,
) -> dict[str, int]:
    """Fetch every documentation page and run it through the normal pipeline.

    Both halves are concurrent. The ingest half used to be a serial loop, which
    made the crawl four times slower than the work in it: measured over 25 real
    pages the median document takes ~2s, but AvalAI hangs on roughly one call in
    twelve and that call burns the full `embedding_timeout_seconds` before the
    retry succeeds. Serially every stall is dead time for the whole crawl - 1143
    pages came to ~2.3 hours. Overlapping them hides the stalls behind other
    pages' work.

    A session per document, not one shared across the crawl: sessions are
    cheap, and a stall inside one document must not hold a transaction open
    across the other 1142. `ingest` still commits per document, so a crawl that
    dies halfway keeps everything it finished.
    """
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
        pages = await fetch_index(client)
        if limit is not None:
            pages = pages[:limit]
        logger.info("crawling", extra={"pages": len(pages)})

        gate = asyncio.Semaphore(FETCH_CONCURRENCY)

        async def get(page: DocPage) -> tuple[DocPage, tuple[str, str] | None]:
            async with gate:
                return page, await fetch_page(client, page)

        fetched = await asyncio.gather(*(get(page) for page in pages))

    usable = [(page, result) for page, result in fetched if result is not None]
    slots = asyncio.Semaphore(settings.ingest_document_concurrency)

    async def store_one(page: DocPage, result: tuple[str, str]) -> int | None:
        """Chunks written, or None if this page failed."""
        async with slots, factory() as session:
            try:
                document_id = await _store(session, page, *result)
                return await ingest(session, llm, embedder, settings, document_id)
            # Broad on purpose: one malformed page, one embedding hiccup or one
            # constraint violation must not throw away the other 1142. The page
            # is counted as failed, the transaction is rolled back, and the
            # crawl continues - a re-run picks it up.
            except Exception:
                logger.exception("ingest failed", extra={"path": page.path})
                await session.rollback()
                return None

    written = await asyncio.gather(*(store_one(page, result) for page, result in usable))

    counts = {
        "pages": len(pages),
        "fetched": len(usable),
        "chunks": sum(n for n in written if n is not None),
        # Pages that would not fetch, plus pages that would not ingest.
        "failed": len(pages) - len(usable) + sum(1 for n in written if n is None),
    }
    logger.info("crawl finished", extra=counts)
    return counts
