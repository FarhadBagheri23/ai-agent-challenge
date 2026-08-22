"""persian text search config, 768-dim vectors, citation source and service

Revision ID: 0002
Revises: 0001

Three changes that have to land together, because each one on its own leaves
retrieval broken:

- `to_tsvector('english', ...)` stemmed Persian into noise. Postgres has no
  Persian config; 'simple' does no stemming, which is correct here and also
  preserves exact strings like `liara.json` and `ENOENT`. A generated column's
  expression cannot be altered in place, so the column is dropped and re-added.
- The embedding column moves 1536 -> 768 (gemini-embedding-001 truncated).
  Vectors of the old width cannot be reinterpreted, so existing chunks are
  deleted and must be re-ingested. Documents survive; the worker re-chunks them.
- `source_url` and `service` carry the citation target and the retrieval filter.
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

OLD_DIMENSIONS = 1536
NEW_DIMENSIONS = 768

HNSW = {
    "postgresql_using": "hnsw",
    "postgresql_with": {"m": 16, "ef_construction": 64},
    "postgresql_ops": {"embedding": "vector_cosine_ops"},
}


def _rebuild_search(config: str) -> None:
    """Swap the generated tsvector column's configuration, index and all."""
    op.drop_index("ix_chunks_search", table_name="chunks")
    op.drop_column("chunks", "search")
    op.add_column(
        "chunks",
        sa.Column(
            "search",
            TSVECTOR(),
            sa.Computed(f"to_tsvector('{config}', content)", persisted=True),
        ),
    )
    op.create_index("ix_chunks_search", "chunks", ["search"], postgresql_using="gin")


def _resize_embedding(dimensions: int) -> None:
    # A vector column cannot change width with rows in it, and a re-widened
    # vector would be meaningless anyway - the numbers come from a different
    # model. Chunks are derived data; documents are the source and are kept.
    op.execute("DELETE FROM chunks")
    op.drop_index("ix_chunks_embedding_hnsw", table_name="chunks")
    op.alter_column("chunks", "embedding", type_=Vector(dimensions), existing_nullable=False)
    op.create_index("ix_chunks_embedding_hnsw", "chunks", ["embedding"], **HNSW)


def upgrade() -> None:
    for table in ("documents", "chunks"):
        op.add_column(
            table, sa.Column("source_url", sa.String(1000), nullable=False, server_default="")
        )
        op.add_column(table, sa.Column("service", sa.String(64), nullable=False, server_default=""))
    op.create_index("ix_documents_service", "documents", ["service"])
    op.create_index("ix_chunks_service", "chunks", ["service"])

    # Resize first: it empties the table, so the generated column is then
    # rebuilt over no rows instead of recomputing tsvectors about to be deleted.
    _resize_embedding(NEW_DIMENSIONS)
    _rebuild_search("simple")

    # Every document must be re-chunked against the new column widths.
    op.execute("UPDATE documents SET status = 'pending'")


def downgrade() -> None:
    _resize_embedding(OLD_DIMENSIONS)
    _rebuild_search("english")

    op.drop_index("ix_chunks_service", table_name="chunks")
    op.drop_index("ix_documents_service", table_name="documents")
    for table in ("documents", "chunks"):
        op.drop_column(table, "service")
        op.drop_column(table, "source_url")
