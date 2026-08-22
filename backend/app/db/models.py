from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Keep in step with Settings.embedding_dimensions. Changing it is a migration
# and a re-index, never just an env edit.
#
# 768 is gemini-embedding-001 truncated from its native 3072 (Matryoshka), which
# the gateway honours via the `dimensions` argument. A quarter of the storage and
# of the HNSW index for a small recall cost.
EMBEDDING_DIMENSIONS = 768

# Postgres has no Persian text-search configuration. 'simple' lowercases and
# splits without stemming.
#
# Measured 2026-08-21 against the real corpus: 'simple' and 'english' produce
# *identical* matches and identical ranks on every Persian query tried, because
# the English snowball stemmer is a no-op on non-ASCII, and both preserve exact
# strings like `liara.json` and `ENOENT` unchanged. So this choice is close to
# arbitrary on this corpus.
#
# 'english' has one theoretical edge - it stems English technical terms, so
# `deployments` would match `deploy` - but that difference did not appear in any
# real query tested. Kept at 'simple' because it is the honest default for text
# Postgres cannot analyse. Revisit if an eval ever shows English-term recall is
# the bottleneck; it is one migration.
#
# What actually broke the lexical arm was AND-vs-OR query semantics, not this.
# See `any_lexeme` in app/db/vector_store.py.
TEXT_SEARCH_CONFIG = "simple"


class Base(DeclarativeBase):
    pass


# Content everyone in the tenant may read: the crawled Liara documentation. An
# upload carries its uploader's id instead, so `owner_id IN ('', me)` is the
# whole visibility rule and it lives inside every query that reads content.
SHARED = ""


class User(Base):
    """Someone who can log in. Two rows in the demo, and the shape does not
    change when there are two thousand.

    No plaintext password ever reaches this table - `app/core/security.py` is
    the only thing that produces `password_hash`, and it only ever produces
    argon2id.
    """

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(80))
    # Which corpus this user reads. Both demo accounts sit in the Liara docs
    # tenant - they are clients of the same public documentation. What separates
    # them is `owner_id` on their uploads and the principal in their memory key.
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Conversation(Base):
    """A conversation as the reader sees it, so the list follows the account
    rather than the browser it was typed in.

    Note what this is not. The agent's own memory still lives in Redis under a
    TTL (app/agent/memory.py) and is the only thing ever replayed to a model -
    nothing here is read back into a prompt. This is the rendered transcript,
    stored so a second device shows the same sidebar.

    `turns` is opaque JSON on purpose: the server never interprets it, it only
    bounds it and hands it back to the same principal who wrote it. That keeps
    the frontend free to change what a turn looks like without a migration, and
    it keeps the server from growing opinions about markdown.
    """

    __tablename__ = "conversations"
    __table_args__ = (
        # The list query: this principal's conversations, newest first.
        Index("ix_conversations_principal_updated", "principal_id", "updated_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    principal_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    turns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    # Who uploaded this, or SHARED for the crawled corpus. Two users in one
    # tenant would otherwise read each other's files.
    owner_id: Mapped[str] = mapped_column(String(64), default=SHARED, index=True)
    title: Mapped[str] = mapped_column(String(500))
    filename: Mapped[str] = mapped_column(String(500))
    # Where a reader can go to see this themselves. Empty for uploads, the
    # docs.liara.ir page for anything crawled.
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    # Which Liara service this belongs to (paas, dbaas, ai, iaas, ...). Empty for
    # uploads. Retrieval narrows by it so a Postgres question cannot pull object
    # storage docs.
    service: Mapped[str] = mapped_column(String(64), default="", index=True)
    # ponytail: bytes in the row. Fine to tens of MB; move to object storage the
    # day someone uploads a video.
    content: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    chunks: Mapped[list["Chunk"]] = relationship(back_populates="document", cascade="all, delete")


class Chunk(Base):
    __tablename__ = "chunks"
    __table_args__ = (
        # Re-ingesting a document must not duplicate vectors. Owner is part of
        # the key: without it, the second user to upload an identical file
        # silently stores nothing and the document is searchable only for
        # whoever uploaded it first.
        UniqueConstraint("tenant_id", "owner_id", "content_hash", name="uq_chunks_owner_hash"),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_chunks_search", "search", postgresql_using="gin"),
        Index("ix_chunks_service", "service"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    # Copied from the parent document, like title and source_url. Retrieval
    # reads chunks and never joins, so the visibility rule has to be on the row
    # it actually filters - a check on `documents` would not run at all.
    owner_id: Mapped[str] = mapped_column(String(64), default=SHARED, index=True)
    title: Mapped[str] = mapped_column(String(500))
    section: Mapped[str] = mapped_column(String(500), default="")
    page: Mapped[int | None] = mapped_column(Integer, default=None)
    # Copied from the parent document at ingest, like title: retrieval reads
    # chunks and must be able to cite without a join.
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    service: Mapped[str] = mapped_column(String(64), default="")
    content: Mapped[str] = mapped_column(Text)
    # One or two sentences saying where this chunk sits in its parent document,
    # generated once at ingest and embedded together with the content.
    context_prefix: Mapped[str] = mapped_column(Text, default="")
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Lexical half of hybrid search. Maintained by Postgres, never by us.
    search: Mapped[str] = mapped_column(
        TSVECTOR, Computed(f"to_tsvector('{TEXT_SEARCH_CONFIG}', content)", persisted=True)
    )

    document: Mapped[Document] = relationship(back_populates="chunks")


class CachedAnswer(Base):
    """A question that has already been paid for.

    The same twenty questions arrive over and over in a docs assistant, so the
    cheapest token is the one not spent. Keyed by the embedding of the question,
    not its text, because «چطور جنگو دیپلوی کنم؟» and «دیپلوی برنامه جنگو در
    لیارا» are the same question and a string key would miss that.

    Same 768-dim column as `Chunk`, same index type - this is the vector store
    already here doing a second job, not a second store.
    """

    __tablename__ = "cached_answers"
    __table_args__ = (
        Index(
            "ix_cached_answers_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    question: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    answer: Mapped[str] = mapped_column(Text)
    # How often this row was served instead of a model call. The hit rate is a
    # measurement, not a claim, and this column is where it comes from.
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Run(Base):
    """One agent run, after the fact.

    Everything here was already computed and logged by app/agent/executor.py;
    this is where it stops disappearing when the process restarts. It is what
    /metrics aggregates and what /admin/runs lists.

    No question or answer text: a run row is operational data and reading it
    must not mean reading someone's conversation. The transcript already lives
    in Redis under a TTL, which is the right place for it.
    """

    __tablename__ = "runs"

    id: Mapped[UUID] = mapped_column(primary_key=True)  # the run_id the logs carry
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    principal_id: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    # Numeric, not float: these are summed over every run ever to report spend,
    # and binary floats drift when you add a million values of 0.000012.
    cost_usd: Mapped[float] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    tools: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    # False when the retriever returned its ungrounded marker, so the share of
    # runs that found nothing is visible without reading logs.
    grounded: Mapped[bool] = mapped_column(Boolean, default=True)
    error_code: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
